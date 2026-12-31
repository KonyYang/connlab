"""Translate ordinary Windows drive and UNC paths at filesystem calls."""

from contextlib import contextmanager
import ntpath
import os
from pathlib import Path, PureWindowsPath

_EXTENDED = "\\\\?\\"
_EXTENDED_UNC = _EXTENDED + "UNC\\"
_DEVICE = "\\\\.\\"


def extended_windows_path(path: PureWindowsPath) -> PureWindowsPath:
    """Add the Win32 extended-length namespace without changing the path's meaning."""
    name = str(path)
    ordinary = PureWindowsPath(_ordinary_name(name))
    if not ordinary.is_absolute():
        # Python 3.11 normalizes a server without a share to a drive-less root.
        # Never let that resolve against the process's current drive.
        if name.startswith("\\\\") or (ordinary.root and not ordinary.drive):
            raise ValueError("Use an absolute Windows drive or UNC share path.")
        return path
    if name.startswith(_DEVICE) or (name.startswith(_EXTENDED) and ordinary == path):
        raise ValueError("Use an ordinary Windows drive or UNC share path.")
    if ordinary.drive.startswith("\\\\"):
        network = ordinary.drive[2:].split("\\")
        if len(network) != 2 or not all(network) or network[0] in {".", "..", "?"} or _unsafe_component(network[1]):
            raise ValueError("Use an absolute Windows drive or UNC share path.")
    if any(_unsafe_component(component) for component in ordinary.parts[1:]):
        raise ValueError(f"Windows path has an invalid component: {ordinary}")
    if name.startswith(_EXTENDED):
        return path
    if ordinary.drive.startswith("\\\\"):
        return PureWindowsPath(_EXTENDED_UNC + name[2:])
    return PureWindowsPath(_EXTENDED + name)


def _unsafe_component(component: str) -> bool:
    if component.endswith((".", " ")) or any(c in '<>:"|?*' or ord(c) < 32 for c in component):
        return True
    is_reserved = getattr(ntpath, "isreserved", None)
    return is_reserved(component) if is_reserved else PureWindowsPath(component).is_reserved()


def _ordinary_name(name: str) -> str:
    if name[:len(_EXTENDED_UNC)].upper() == _EXTENDED_UNC:
        return "\\\\" + name[len(_EXTENDED_UNC):]
    if name.startswith(_EXTENDED) and len(name) >= 7 and name[4].isascii() and name[4].isalpha() and name[5:7] == ":\\":
        return name[len(_EXTENDED):]
    return name


def windows_io_path(path: Path) -> Path:
    """Use extended Windows paths only for filesystem I/O."""
    if os.name != "nt":
        return path
    return Path(extended_windows_path(PureWindowsPath(path)))


def ordinary_io_path(path: Path) -> Path:
    """Convert an OS-returned path back to its ordinary spelling."""
    return Path(_ordinary_name(str(path))) if os.name == "nt" else path


@contextmanager
def ordinary_path_errors():
    """Keep filesystem failures and their ordinary filenames intact for gateway callers."""
    try:
        yield
    except OSError as exc:
        for field in ("filename", "filename2"):
            name = _filename_text(getattr(exc, field))
            if name is not None and (ordinary := _ordinary_name(name)) != name:
                setattr(exc, field, ordinary)
        raise


def _filename_text(path: object) -> str | None:
    if isinstance(path, (str, os.PathLike)):
        name = os.fspath(path)
        if isinstance(name, str):
            return name
    return None


def public_path_error(exc: BaseException) -> str:
    """Keep OS codes and ordinary Windows paths readable in operator diagnostics."""
    result = str(exc)
    if isinstance(exc, OSError):
        for path in (exc.filename, exc.filename2):
            name = _filename_text(path)
            if name is None:
                continue
            ordinary = _ordinary_name(name)
            if PureWindowsPath(ordinary).is_absolute() and not ordinary.startswith((_EXTENDED, _DEVICE)):
                quote = '"' if "'" in ordinary else "'"
                result = result.replace(repr(path), f"{quote}{ordinary}{quote}")
    return result
