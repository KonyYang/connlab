"""Resolve public Open/Closed folder paths under the configured public root."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path

from backend.infrastructure.files.windows_io_path import ordinary_io_path, windows_io_path


class PublicFolderPathError(ValueError):
    """Raised when public-folder paths cannot be safely resolved."""


@dataclass(frozen=True, slots=True)
class PublicFolderPaths:
    """Resolved public-folder workflow paths."""

    public_root: Path
    public_root_class: str
    year: int
    project_folder_name: str
    open_year_path: Path
    closed_year_path: Path
    public_open_path: Path
    public_closed_path: Path
    missing_directories: tuple[Path, ...]

    def previous_year_path(self, *, closed: bool) -> Path:
        """Return the alternate layout only for reviewing a previously saved association."""
        if self.open_year_path.parent.name == "Open":
            name = "Closed projects" if closed else "Open projects"
        else:
            name = "Closed" if closed else "Open"
        return self.public_root / name / str(self.year)


class PublicFolderPathResolver:
    """Resolve workflow paths and keep them inside the configured root."""

    def resolve(
        self,
        *,
        public_root: Path | None,
        year: int | None,
        project_folder_name: str,
        check_open: bool = True,
        check_closed: bool = True,
    ) -> PublicFolderPaths:
        """Return Open/Closed paths or raise a business-safe path error."""
        if public_root is None:
            raise PublicFolderPathError("Public Project locations is not configured.")
        if not windows_io_path(public_root).is_dir():
            raise PublicFolderPathError(
                f"Public Project locations must be an existing directory: {public_root}. Check or create it manually."
            )
        if year is None:
            raise PublicFolderPathError("Public folder year is unresolved.")
        name = project_folder_name.strip()
        if not name:
            raise PublicFolderPathError("Project folder name is unavailable.")

        root = ordinary_io_path(windows_io_path(public_root).resolve())
        if _is_lab_projects_folder(public_root) or _is_lab_projects_folder(root):
            open_name, closed_name = "Open projects", "Closed Projects"
        else:
            open_name, closed_name = "Open", "Closed"
        open_year = root / open_name / str(year)
        closed_year = root / closed_name / str(year)
        public_open = open_year / name
        public_closed = closed_year / name
        candidates = ((open_year, public_open) if check_open else ()) + (
            (closed_year, public_closed) if check_closed else ()
        )
        for candidate in candidates:
            _ensure_under_root(root, candidate)
        directories = ((open_year.parent, open_year) if check_open else ()) + (
            (closed_year.parent, closed_year) if check_closed else ()
        )
        missing = tuple(path for path in directories if not windows_io_path(path).exists())
        return PublicFolderPaths(
            public_root=root,
            public_root_class=_classify_root(root),
            year=year,
            project_folder_name=name,
            open_year_path=open_year,
            closed_year_path=closed_year,
            public_open_path=public_open,
            public_closed_path=public_closed,
            missing_directories=missing,
        )


def _is_lab_projects_folder(path: Path) -> bool:
    # At a UNC share root pathlib puts the share name in the drive, leaving name empty.
    leaf = path.name or path.drive.rsplit("\\", 1)[-1]
    return leaf.casefold() == "lab projects folder"


def _ensure_under_root(root: Path, candidate: Path) -> None:
    try:
        candidate.relative_to(root)
        ordinary_io_path(windows_io_path(candidate).resolve()).relative_to(root)
    except ValueError as exc:
        raise PublicFolderPathError(f"Resolved path escapes Public Project locations: {candidate}") from exc


def equivalent_public_root(saved: Path, configured: Path) -> bool:
    """Accept Windows drive/UNC spelling only when the OS resolves both roots to the same share path."""
    if saved == configured:
        return True
    if os.name != "nt" or not saved.is_absolute() or not configured.is_absolute():
        return False
    try:
        first, second = _network_path(saved), _network_path(configured)
        return first.is_absolute() and first.drive.startswith("\\\\") and first == second
    except OSError:
        return False


def _network_path(path: Path) -> Path:
    if str(path).startswith("\\\\?\\UNC\\"):
        return Path("\\\\" + str(path)[8:])
    if path.drive.startswith("\\\\"):
        return path
    from ctypes import POINTER, WinError, byref, cast, create_string_buffer, windll
    from ctypes.wintypes import DWORD, LPCWSTR, LPVOID, LPWSTR

    # WNetGetUniversalNameW resolves only a currently connected drive mapping.
    size = DWORD(0)
    more_data = 234
    translate = windll.mpr.WNetGetUniversalNameW
    translate.argtypes = [LPCWSTR, DWORD, LPVOID, POINTER(DWORD)]
    translate.restype = DWORD
    result = translate(str(path), 1, None, byref(size))
    if result != more_data:
        raise WinError(result)
    value = create_string_buffer(size.value)
    result = translate(str(path), 1, value, byref(size))
    if result:
        raise WinError(result)
    universal_name = cast(value, POINTER(LPWSTR))[0]
    return Path(universal_name)


def project_saved_public_path(value: object, saved_root: object, configured: Path) -> Path | None:
    if not isinstance(value, str) or not isinstance(saved_root, str):
        return None
    root = Path(saved_root)
    if not equivalent_public_root(root, configured):
        return None
    try:
        return configured / Path(value).relative_to(root)
    except ValueError:
        return None


def _classify_root(root: Path) -> str:
    text = str(root).lower()
    if str(root).startswith("\\\\"):
        return "public_like_root"
    if "publicproject" in text or "public project" in text:
        return "local_development_root"
    return "ambiguous_local_root"
