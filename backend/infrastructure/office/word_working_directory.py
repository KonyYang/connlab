"""Private Word workspaces. The process temp directory belongs to the runtime."""
import ctypes
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory, gettempdir

from backend.shared.office_trace import event, phase, policy

_BUSINESS = object()


def _user_temp() -> Path:
    folder = Path(os.environ.get("LOCALAPPDATA", "")) / "Temp"
    if (not folder.is_absolute() or ".." in folder.parts or len(folder.drive) != 2
            or any(part.endswith((" ", ".")) or ":" in part for part in folder.parts[1:])
            or ctypes.windll.kernel32.GetDriveTypeW(folder.anchor) != 3):  # DRIVE_FIXED
        raise ValueError("Expected a fixed local drive.")
    # Check ancestors first, before following a junction into a different location.
    for part in (*reversed(folder.parents), folder):
        info = part.lstat()
        if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT or not stat.S_ISDIR(info.st_mode):
            raise ValueError("Expected an existing local directory without redirection.")
    return folder


def comparison_root() -> Path | None:
    """Offer a second diagnostic location only when it is distinct and safe."""
    if os.name == "nt":
        try:
            folder = _user_temp()
            if not folder.samefile(gettempdir()):
                return folder
        except (OSError, ValueError):
            pass  # Optional comparison unavailable. The baseline remains independent.
    return None


def word_directory_policy() -> str:
    # Diagnostics explicitly pass None for the old process-temp baseline.
    root = policy("work_root", None if policy("diagnostic_run_id") else _BUSINESS)
    if root is _BUSINESS:
        return "user_temp" if os.name == "nt" else "default"
    if root is None:
        return "default"
    return "user_temp" if policy("diagnostic_run_id") else "isolated"


def _root(strategy: str) -> Path:
    if strategy == "default":
        return Path(gettempdir())
    if strategy == "isolated":
        return Path(policy("work_root"))
    folder = _user_temp()
    if policy("diagnostic_run_id") and (folder != policy("work_root") or folder.samefile(gettempdir())):
        raise ValueError("The comparison directory changed.")
    return folder


def new_word_directory(prefix: str) -> TemporaryDirectory:
    """The caller retains ownership through verification and existing cleanup."""
    strategy = word_directory_policy()
    with phase("working_directory", working_dir_policy=strategy):
        root = _root(strategy)
        event("working_root", working=root, working_dir_policy=strategy)
        return TemporaryDirectory(prefix=prefix, dir=root)
