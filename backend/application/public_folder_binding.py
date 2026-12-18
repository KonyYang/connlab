"""Confirmed full-LTR public directory associations, independent of file sync."""

import json
from dataclasses import replace
from pathlib import Path
from uuid import uuid4
from datetime import UTC, datetime

from backend.application.public_closed_archive import ClosedArchiveLocation, find_closed_archive, folder_ltr
from backend.application.public_folder_path_resolver import project_saved_public_path
from backend.infrastructure.files.generation_journal import fingerprint
from backend.infrastructure.files.recoverable_output_publisher import file_identity, require_safe_output_path
from backend.modules.ltr import parse_ltr_number


def _matches_saved_path(saved: object, expected: Path) -> bool:
    """Compare persisted paths using native path semantics without following aliases."""
    return isinstance(saved, str) and Path(saved) == expected


class PublicFolderBinding:
    def __init__(self, *, repository, workspaces, year_resolver, path_resolver, public_root, commit):
        self.repository, self.workspaces = repository, workspaces
        self.years, self.paths, self.root, self.commit = year_resolver, path_resolver, public_root, commit

    def _inputs(self, project_id):
        workspace = self.workspaces.get_by_project(project_id)
        if workspace is None:
            raise ValueError("Create the local project folder before choosing its public folder.")
        number = parse_ltr_number(workspace.dl_number).normalized
        year = self.years.resolve(project_id)
        if year.blockers:
            raise ValueError(year.blockers[0])
        paths = self.paths.resolve(public_root=self.root, year=year.year,
            project_folder_name=workspace.official_folder_path.name, check_open=False, check_closed=False)
        require_safe_output_path(paths.public_root)
        return workspace, number, paths

    @staticmethod
    def _read(state):
        if not state.binding_json:
            return None
        try:
            value = json.loads(state.binding_json)
            if (not isinstance(value, dict) or value.get("version") != 1
                    or value.get("location") not in {"open", "closed"}
                    or not isinstance(value.get("path"), str)
                    or not isinstance(value.get("identity"), list) or len(value["identity"]) != 2
                    or not all(isinstance(i, int) for i in value["identity"])
                    or (value.get("pending_submit") is not None and not isinstance(value["pending_submit"], dict))):
                raise ValueError()
            return value
        except (TypeError, KeyError, ValueError) as exc:
            raise ValueError("Saved public folder association is unreadable. Review it before syncing.") from exc

    _number = staticmethod(folder_ltr)

    def closed_location(self, project_id, *, inputs=None, state=None, binding=None, ignore_pending=False):
        try:
            _, number, paths = inputs or self._inputs(project_id)
            state = state or self.repository.get_state(project_id)
            if binding is None:
                try:
                    binding = self._read(state)
                except ValueError:
                    if state.sync_locked or state.submitted_at or state.submit_operation_id:
                        raise
                    # A malformed Open association stays untrusted but can be explicitly rebound.
                    binding = None
            if ignore_pending and binding:
                binding = {key: value for key, value in binding.items() if key != "pending_submit"}
            return find_closed_archive(paths, number, project_id, state, binding)
        except (OSError, ValueError) as exc:
            return ClosedArchiveLocation("blocked", (), str(exc))

    def require_clear_closed(self, project_id, *, inputs=None, state=None, binding=None, ignore_pending=False):
        location = self.closed_location(project_id, inputs=inputs, state=state, binding=binding,
                                        ignore_pending=ignore_pending)
        if location.status == "found":
            raise ValueError(f"{location.message} {location.path}")
        if location.status == "blocked":
            raise ValueError(location.message)

    @staticmethod
    def _require_year(year):
        for path in (year.parent, year):
            require_safe_output_path(path)
            if not path.is_dir():
                raise ValueError(f"Required public directory is missing or not a folder: {path}. Check or create it manually.")

    @staticmethod
    def _unverified_approval(paths):
        old = paths.previous_year_path(closed=True) / paths.project_folder_name
        return ValueError(f"The submitted project has no verifiable saved folder identity. Ask the project administrator "
                          f"to check {old} and {paths.public_closed_path} before retrieving the approved package.")

    def _previous_layout_path(self, binding, paths, path, parent, locked):
        """Accept a renamed approved hierarchy for reading only when both recorded identities match."""
        expected = parent / path.name
        legacy_parent = paths.previous_year_path(closed=binding["location"] == "closed")
        if path.parent != legacy_parent:
            raise ValueError("Public folder settings or project identity changed. Review the public folder association.")
        pending = binding.get("pending_submit")
        if pending:
            raise ValueError(
                f"An approval move is unfinished. Keep the recorded source {path} and destination "
                f"{pending.get('target')}. Ask the project administrator to verify where the move stopped "
                f"before using {paths.closed_year_path / path.name}."
            )
        if binding["location"] == "open":
            raise ValueError(f"Previously linked to {path}. Review and confirm the working folder at {expected} before syncing.")
        detail = (f"Cannot verify the previously approved package at {path} as {expected}. "
                  "Check both locations with the project administrator before retrieving it.")
        if not locked:
            raise ValueError(detail)
        try:
            require_safe_output_path(path)
            try:
                path.lstat()
            except FileNotFoundError:
                pass
            else:
                raise ValueError(detail)
            self._require_year(parent)
            require_safe_output_path(expected)
            if not expected.is_dir() or file_identity(expected) != binding["identity"] or file_identity(parent) != binding.get("year_identity"):
                raise ValueError(detail)
        except (OSError, ValueError) as exc:
            raise ValueError(detail) from exc
        return expected

    def verified(self, project_id, paths, *, browse_location=None):
        state = self.repository.get_state(project_id)
        binding = self._read(state)
        if binding is None:
            if state.sync_locked:
                raise self._unverified_approval(paths)
            raise ValueError("Choose and confirm the public project folder before syncing.")
        if browse_location is not None:
            if binding.get("pending_submit"):
                raise ValueError("Finish the interrupted approval move before opening the package folder.")
            if binding["location"] != browse_location:
                raise ValueError("The saved folder and approval status disagree. Review the public folder association.")
        if binding.get("requires_review"):
            raise ValueError("Imported public folder association requires confirmation on this installation.")
        workspace = self.workspaces.get_by_project(project_id)
        number = parse_ltr_number(workspace.dl_number).normalized
        path = project_saved_public_path(binding["path"], binding.get("root"), paths.public_root)
        parent = paths.closed_year_path if binding["location"] == "closed" else paths.open_year_path
        if (path is None or binding.get("project_id") != project_id or binding.get("full_ltr_number") != number
                or binding.get("year") != paths.year or self._number(path) != number):
            raise ValueError("Public folder settings or project identity changed. Review the public folder association.")
        if binding["location"] == "closed":
            location = self.closed_location(project_id, inputs=(workspace, number, paths), state=state, binding=binding)
            if location.status != "found":
                raise ValueError(location.message)
            path = location.path
            assert path is not None
            return replace(paths, project_folder_name=path.name, closed_year_path=path.parent,
                           public_open_path=paths.open_year_path / path.name, public_closed_path=path)
        if path.parent != parent:
            path = self._previous_layout_path(binding, paths, path, parent, state.sync_locked)
        if binding.get("pending_submit") and self.pending_moved(project_id, paths=paths):
            return replace(paths, project_folder_name=path.name,
                           public_open_path=paths.open_year_path / path.name,
                           public_closed_path=paths.closed_year_path / path.name)
        self._require_year(parent)
        require_safe_output_path(path)
        if (not path.is_dir() or file_identity(path) != binding["identity"]
                or file_identity(parent) != binding.get("year_identity")):
            raise ValueError("The associated public folder is missing or changed. Review its association.")
        return replace(paths, project_folder_name=path.name,
                       public_open_path=paths.open_year_path / path.name,
                       public_closed_path=paths.closed_year_path / path.name)

    def preview(self, project_id):
        state = self.repository.get_state(project_id)
        result = dict(project_id=project_id, status="review_required", public_folder_year=None,
                      has_previous_binding=state.binding_json is not None,
                      full_ltr_number=None, current_path=None, proposed_path=None,
                      candidates=[], can_create=False, blockers=[])
        try:
            workspace, number, paths = self._inputs(project_id)
            result.update(public_folder_year=paths.year, full_ltr_number=number,
                          proposed_path=str(paths.public_open_path))
            saved = None
            try:
                saved = self._read(state)
                if saved:
                    result["current_path"] = saved["path"]
                    verified = self.verified(project_id, paths)
                    if saved["location"] == "open" and not saved.get("pending_submit"):
                        self.require_clear_closed(project_id, inputs=(workspace, number, paths), state=state, binding=saved)
                    current = str(verified.public_closed_path if saved["location"] == "closed" or self.pending_moved(project_id, paths=paths) else verified.public_open_path)
                    result.update(status="bound", current_path=current, proposed_path=str(verified.public_open_path))
                    return {**result, "expected_context": fingerprint(result)}
            except ValueError:
                if saved and (saved.get("pending_submit") or saved["location"] == "closed" or state.sync_locked):
                    raise
                # Discovery is evidence for a new explicit review, never silent repair.
                pass
            if saved and saved.get("pending_submit"):
                raise ValueError("An approval move needs recovery. Retain both public locations and resume Submit before uploading.")
            if state.sync_locked:
                if saved is None:
                    raise self._unverified_approval(paths)
                raise ValueError("Sync is locked after Submit. Review the retained Closed folder association before further work.")
            self.require_clear_closed(project_id, inputs=(workspace, number, paths), state=state, binding=saved)
            self._require_year(paths.open_year_path)
            result["year_identity"] = file_identity(paths.open_year_path)
            # Do not use exists()/glob() to treat an inaccessible share as an empty result.
            for path in sorted(paths.open_year_path.iterdir(), key=lambda item: item.name.casefold()):
                path.stat(follow_symlinks=False)
                if self._number(path) != number:
                    continue
                require_safe_output_path(path)
                if not path.is_dir():
                    raise ValueError(f"Same-LTR public path is not a directory: {path}")
                identity = file_identity(path)
                result["candidates"].append({"candidate_id": fingerprint([str(path), identity]),
                                             "path": str(path), "identity": identity})
            result["can_create"] = not result["candidates"]
        except (OSError, ValueError) as exc:
            result.update(status="blocked", can_create=False, candidates=[], blockers=[str(exc)])
        return {**result, "expected_context": fingerprint(result)}

    def confirm(self, project_id, expected_context, candidate_id):
        preview = self.preview(project_id)
        if preview["expected_context"] != expected_context or preview["status"] != "review_required":
            raise ValueError("Public folder choices changed. Review them again before confirming.")
        workspace, number, paths = self._inputs(project_id)
        self.require_clear_closed(project_id, inputs=(workspace, number, paths))
        self._require_year(paths.open_year_path)
        if file_identity(paths.open_year_path) != preview["year_identity"]:
            raise ValueError("The public year directory changed. Review the destination again.")
        if candidate_id == "create" and preview["can_create"]:
            target = paths.public_open_path
            require_safe_output_path(target)
            # A failed database commit retains this folder for explicit candidate review.
            target.mkdir(exist_ok=False)
            identity = file_identity(target)
        else:
            choice = next((item for item in preview["candidates"] if item["candidate_id"] == candidate_id), None)
            if choice is None:
                raise ValueError("Select a reviewed public project folder.")
            target, identity = Path(choice["path"]), choice["identity"]
        require_safe_output_path(target)
        if not target.is_dir() or file_identity(target) != identity:
            raise ValueError("The selected public directory changed before confirmation.")
        state = self.repository.get_state(project_id)
        try:
            previous = self._read(state)
        except ValueError:
            previous = None
        binding = dict(version=1, project_id=project_id, full_ltr_number=number,
                       root=str(paths.public_root), year=paths.year, location="open", path=str(target),
                       identity=identity, year_identity=file_identity(paths.open_year_path))
        same_folder = (previous and not previous.get("requires_review") and candidate_id != "create"
                       and previous.get("location") == "open" and previous.get("project_id") == project_id
                       and previous.get("full_ltr_number") == number and previous.get("identity") == identity
                       and _matches_saved_path(previous.get("root"), paths.public_root) and previous.get("year") == paths.year
                       and previous.get("year_identity") == binding["year_identity"])
        if not same_folder:
            # A path or imported record cannot grant write authority over a different directory.
            self.repository.forget_files(project_id)
        elif not _matches_saved_path(previous["path"], target):
            self.repository.rebase_files(project_id=project_id, old_root=Path(previous["path"]),
                new_root=target, operation_id=uuid4().hex, updated_at=datetime.now(UTC).isoformat())
        self.repository.save_state(replace(state, binding_json=json.dumps(binding, ensure_ascii=False)))
        self.commit()  # Must complete before returning authority for any later file copy.
        return self.preview(project_id)

    def after_submit(self, project_id, closed_path):
        state = self.repository.get_state(project_id)
        binding = self._read(state)
        if binding is None:
            raise ValueError("Public folder association is missing after Submit.")
        _, _, paths = self._inputs(project_id)
        binding.update(location="closed", root=str(paths.public_root), path=str(closed_path),
                       identity=file_identity(closed_path), year_identity=file_identity(closed_path.parent))
        pending = binding.pop("pending_submit", None) or {}
        if pending.get("reports"):
            binding["approved_reports"] = pending["reports"]
        if pending.get("manifest"):
            binding["approved_manifest"] = pending["manifest"]
        return json.dumps(binding, ensure_ascii=False)

    def pending_moved(self, project_id, *, paths=None):
        binding = self._read(self.repository.get_state(project_id))
        if not binding or not binding.get("pending_submit"):
            return False
        if paths is None:
            _, _, paths = self._inputs(project_id)
        intent = binding["pending_submit"]
        source = project_saved_public_path(binding["path"], binding.get("root"), paths.public_root)
        target = paths.closed_year_path / Path(binding["path"]).name
        if (source is None or binding.get("year") != paths.year
                or project_saved_public_path(intent.get("target"), binding.get("root"), paths.public_root) != target):
            raise ValueError("Pending approval destination changed; retain files and review recovery.")
        self._require_year(paths.closed_year_path)
        if file_identity(paths.closed_year_path) != intent.get("year_identity"):
            raise ValueError("Pending approval year directory changed; review recovery.")
        require_safe_output_path(source)
        require_safe_output_path(target)
        if target.exists():
            if source.exists() or not target.is_dir() or file_identity(target) != binding["identity"]:
                raise ValueError("Pending approval folder identity changed; review recovery.")
            return True
        if not source.is_dir() or file_identity(source) != binding["identity"]:
            raise ValueError("Pending approval source is missing or changed; review recovery.")
        return False

    def can_resume_submit(self, project_id):
        binding = self._read(self.repository.get_state(project_id))
        if not binding or not binding.get("pending_submit"):
            return False
        _, _, paths = self._inputs(project_id)
        moved = self.pending_moved(project_id, paths=paths)
        lookup = self.closed_location(project_id, ignore_pending=True)
        if not moved:
            return lookup.status == "missing"
        target = paths.closed_year_path / Path(binding["path"]).name
        return lookup.status == "found" and lookup.path == target

    def pending_manifest(self, project_id):
        binding = self._read(self.repository.get_state(project_id)) or {}
        return (binding.get("pending_submit") or {}).get("manifest")

    def pending_reports(self, project_id):
        binding = self._read(self.repository.get_state(project_id)) or {}
        return (binding.get("pending_submit") or {}).get("reports")

    def release_unmoved_reports(self, project_id):
        state = self.repository.get_state(project_id)
        binding = self._read(state)
        if not binding or not binding.get("pending_submit") or self.pending_moved(project_id):
            return
        binding.pop("pending_submit")
        self.repository.save_state(replace(state, binding_json=json.dumps(binding, ensure_ascii=False)))
        self.commit()

    def prepare_submit(self, project_id, closed_path, reports=None, manifest=None):
        _, _, paths = self._inputs(project_id)
        resolved = self.verified(project_id, paths)
        if resolved.public_closed_path != closed_path:
            raise ValueError("Approval target changed before moving the folder.")
        self._require_year(paths.closed_year_path)
        state = self.repository.get_state(project_id)
        binding = self._read(state)
        if binding is None or binding["location"] != "open":
            raise ValueError("A confirmed Open folder association is required before Submit.")
        binding["pending_submit"] = {"target": str(closed_path), "year_identity": file_identity(paths.closed_year_path)}
        if reports:
            binding["pending_submit"]["reports"] = reports
        if manifest:
            binding["pending_submit"]["manifest"] = manifest
        self.repository.save_state(replace(state, binding_json=json.dumps(binding, ensure_ascii=False)))
        self.commit()
