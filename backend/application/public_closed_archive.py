"""Inspect the configured Closed hierarchy and verify complete approval packages."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import stat
from typing import Callable, Literal

from backend.application.public_folder_path_resolver import project_saved_public_path
from backend.infrastructure.files.generation_journal import fingerprint
from backend.infrastructure.files.recoverable_output_publisher import file_identity
from backend.modules.ltr import parse_ltr_number


def folder_ltr(path: Path) -> str | None:
    try:
        return parse_ltr_number(path.name.split(maxsplit=1)[0]).normalized
    except (ValueError, IndexError):
        return None


def _checked_stat(path: Path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError(f"Closed verification cannot follow a redirected path: {path}")
    return info


def _directory_present(path: Path) -> bool:
    try:
        info = _checked_stat(path)
    except FileNotFoundError:
        return False
    if not stat.S_ISDIR(info.st_mode):
        raise ValueError(f"Expected a directory while checking Closed: {path}")
    return True


@dataclass(frozen=True)
class ClosedArchiveLocation:
    status: Literal["found", "missing", "blocked"]
    paths: tuple[Path, ...]
    message: str
    path: Path | None = None

    def response(self) -> dict:
        return {"status": self.status, "paths": [str(path) for path in self.paths],
                "message": self.message, "target_path": str(self.path) if self.path else None}


def find_closed_archive(paths, number: str, project_id: str, state, binding: dict | None) -> ClosedArchiveLocation:
    """Search exact full LTR in the configured and previous year layouts."""
    matches: list[Path] = []
    try:
        if not _directory_present(paths.public_root):
            raise ValueError(f"The configured public drive is unavailable: {paths.public_root}")
        for year in (paths.closed_year_path, paths.previous_year_path(closed=True)):
            if not _directory_present(year.parent) or not _directory_present(year):
                continue
            before = file_identity(year)
            for entry in sorted(year.iterdir(), key=lambda item: item.name.casefold()):
                if folder_ltr(entry) == number:
                    matches.append(entry)
                    if not _directory_present(entry):
                        raise ValueError(f"Same-LTR Closed directory changed during lookup: {entry}. Retry the lookup.")
            if file_identity(year) != before:
                raise ValueError(f"Closed year directory changed during lookup: {year}. Retry the lookup.")
        if len(matches) > 1:
            names = ", ".join(map(str, matches))
            raise ValueError(f"Multiple Closed folders match {number}: {names}. Ask the project administrator to verify them.")
        pending = (binding or {}).get("pending_submit")
        if pending:
            raise ValueError("An approval move is unfinished. Resume the retained move before using Closed.")
        locked = state.sync_locked or bool(state.submitted_at or state.submit_operation_id)
        if locked or (binding or {}).get("location") == "closed":
            if not binding or binding["location"] != "closed" or not same_approval_scope(binding, paths, number, project_id):
                raise ValueError("Saved approval identity cannot be verified. Ask the project administrator to review the Closed association.")
            saved = project_saved_public_path(binding["path"], binding.get("root"), paths.public_root)
            assert saved is not None
            if matches:
                candidate = matches[0]
                if (file_identity(candidate) != binding["identity"]
                        or file_identity(candidate.parent) != binding.get("year_identity")
                        or (saved != candidate and _directory_present(saved))):
                    raise ValueError(f"The Closed folder does not match the saved approval identity: {candidate}. Review its association.")
            elif _directory_present(saved):
                raise ValueError(f"The saved Closed path is outside the verified matching locations: {saved}.")
        if matches:
            return ClosedArchiveLocation("found", tuple(matches), "A matching package is already in Closed.", matches[0])
        return ClosedArchiveLocation("missing", (), f"No Closed archive was found for {number}.")
    except (OSError, ValueError) as exc:
        return ClosedArchiveLocation("blocked", tuple(matches), str(exc))


def same_approval_scope(binding: dict, paths, number: str, project_id: str) -> bool:
    saved = project_saved_public_path(binding["path"], binding.get("root"), paths.public_root)
    return (saved is not None and not binding.get("requires_review")
            and binding.get("project_id") == project_id
            and binding.get("full_ltr_number") == number
            and binding.get("year") == paths.year
            and folder_ltr(saved) == number
            and saved.parent in {paths.closed_year_path, paths.previous_year_path(closed=True)})


def published_recovery_preview(location: ClosedArchiveLocation, *, paths, number: str, project_id: str,
                               binding: dict, file_fingerprint: Callable[[Path], str]) -> dict:
    """Reconcile a previous recovery only when the published directory is the exact owned stage."""
    result = location.response()
    pending = binding.get("pending_closed_restore")
    if not isinstance(pending, dict) or len(location.paths) != 1:
        return result
    target, = location.paths
    try:
        saved = project_saved_public_path(pending.get("target"), pending.get("root"), paths.public_root)
        if (not same_approval_scope(binding, paths, number, project_id)
                or saved != target or target.parent != paths.closed_year_path
                or file_identity(target.parent) != binding.get("year_identity")
                or file_identity(target) != pending.get("identity")):
            return result
        verify_approved_manifest(target, binding["approved_manifest"], file_fingerprint)
        return {**result, "status": "recoverable", "resume": True, "source_path": pending["source"],
                "target_path": str(target), "preview_hash": fingerprint([binding, str(target)]),
                "message": "The verified archive is already in Closed. Confirm to finish recording the recovery."}
    except (OSError, ValueError, KeyError, TypeError):
        return result


def approved_manifest(root: Path, file_fingerprint: Callable[[Path], str]) -> dict:
    """Fingerprint every approved file and directory, including empty directories."""
    if not _directory_present(root):
        raise ValueError(f"The approval package is unavailable: {root}")
    directories: list[str] = []
    files: dict[str, str] = {}

    def visit(directory: Path) -> None:
        before = _checked_stat(directory)
        for entry in directory.iterdir():
            info = _checked_stat(entry)
            relative = entry.relative_to(root).as_posix()
            if stat.S_ISDIR(info.st_mode):
                directories.append(relative)
                visit(entry)
            elif stat.S_ISREG(info.st_mode):
                files[relative] = file_fingerprint(entry)
                after = _checked_stat(entry)
                if (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns) != (
                        after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns):
                    raise ValueError(f"Approval file changed during verification: {entry}")
            else:
                raise ValueError(f"Approval package contains an unsupported entry: {entry}")
        after = _checked_stat(directory)
        if (before.st_dev, before.st_ino, before.st_mtime_ns) != (after.st_dev, after.st_ino, after.st_mtime_ns):
            raise ValueError(f"Approval directory changed during verification: {directory}")

    visit(root)
    return {"version": 1, "directories": sorted(directories), "files": files}


def verify_approved_manifest(root: Path, expected: dict, file_fingerprint: Callable[[Path], str]) -> None:
    if approved_manifest(root, file_fingerprint) != expected:
        raise ValueError(f"The package differs from the approved file manifest: {root}.")


def recovery_preview(location: ClosedArchiveLocation, *, paths, binding: dict | None, workspace,
                     file_fingerprint: Callable[[Path], str], backup: Path | None) -> dict:
    """Allow recovery from a retained local Closed copy after proving all approved bytes."""
    result = location.response()
    if location.status != "missing" or not binding or binding["location"] != "closed":
        return result
    try:
        target = paths.closed_year_path / Path(binding["path"]).name
        result["target_path"] = str(target)
        if (not _directory_present(target.parent) or file_identity(target.parent) != binding.get("year_identity")):
            raise ValueError(f"The saved Closed year directory is missing or changed: {target.parent}. Contact the project administrator.")
        if not binding.get("approved_manifest") or backup is None:
            raise ValueError("Closed is missing. No verified local Closed backup is recorded. Ask the project administrator to restore the approved archive.")
        source = backup
        if (source.parent != workspace.official_folder_path.parent
                or source == workspace.official_folder_path or not _directory_present(source)):
            raise ValueError(f"The recorded local Closed backup is missing or changed: {source}.")
        verify_approved_manifest(source, binding["approved_manifest"], file_fingerprint)
        revision = fingerprint([binding, str(target), file_identity(target.parent), str(source), file_identity(source)])
        return {**result, "status": "recoverable", "source_path": str(source), "preview_hash": revision,
                "message": "Restore the verified local Closed backup to the public archive."}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return {**result, "status": "blocked", "message": str(exc)}
