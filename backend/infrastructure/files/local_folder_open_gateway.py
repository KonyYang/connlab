"""Local folder open gateway for operator workstation actions."""

from __future__ import annotations

import logging
import ntpath
import time
from pathlib import Path, PureWindowsPath
from typing import Callable

from backend.application.project_folder_open_service import ProjectFolderOpenResult
from backend.infrastructure.files.windows_shell_open import launch_shell_path, launch_shell_parent_with_selection
from backend.infrastructure.files.windows_window_activation import activate_window_foreground


logger = logging.getLogger(__name__)


class LocalFolderOpenGateway:
    """Open an existing directory without creating or modifying files."""

    def __init__(self, *, launcher: Callable[[str], None] | None = None) -> None:
        """Create the gateway with an optional launcher for tests."""
        self._launcher = launcher or open_explorer_folder

    def open_directory(self, path: Path) -> ProjectFolderOpenResult:
        """Open an existing local directory if the environment supports it."""
        if not path.exists() or not path.is_dir():
            return ProjectFolderOpenResult(
                project_id="",
                status="blocked",
                message="Project folder is not available yet.",
                local_official_folder_path=path,
            )
        try:
            self._launcher(str(path))
        except RuntimeError as exc:
            return ProjectFolderOpenResult(
                project_id="",
                status="unsupported",
                message=str(exc),
                local_official_folder_path=path,
            )
        except OSError as exc:
            return ProjectFolderOpenResult(
                project_id="",
                status="blocked",
                message=str(exc),
                local_official_folder_path=path,
            )
        return ProjectFolderOpenResult(
            project_id="",
            status="opened",
            message="Project folder opened.",
            local_official_folder_path=path,
        )


def open_explorer_folder(path: str, *, launch_path: str | None = None, select: str | None = None) -> None:
    """Open an Explorer folder, optionally selecting a direct child."""
    shell_path = launch_path if launch_path is not None else path
    if select is None:
        launch_shell_path(shell_path)
    else:
        if PureWindowsPath(select).parent != PureWindowsPath(path):
            raise ValueError("Explorer selection must be a direct child of the opened folder.")
        launch_shell_parent_with_selection(select)
    try:
        _show_explorer_folder(path, shell_path, select=select)
    except Exception:
        # Once the shell accepts the launch, desktop/COM failures are best effort.
        logger.debug("Could not bring the opened Explorer folder forward", exc_info=True)


def _show_explorer_folder(path: str, shell_path: str, *, select: str | None = None) -> None:
    import pythoncom
    import win32com.client

    targets = set()
    for candidate in (path, shell_path):
        absolute = candidate if ntpath.isabs(candidate) else ntpath.abspath(candidate)
        targets.add(_explorer_path_key(absolute))
    selected_path = _explorer_path_key(select) if select is not None else None
    # HTTP workers initialize and release Shell.Application on their own thread.
    pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
    try:
        shell = win32com.client.Dispatch("Shell.Application")
        deadline = time.monotonic() + 3.0
        while True:
            hwnd = _find_explorer_window(shell, targets, selected_path)
            if hwnd is not None:
                if not activate_window_foreground(hwnd):
                    logger.debug("Opened Explorer folder did not become the foreground window")
                return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                logger.debug("No matching Explorer window appeared after opening a folder")
                return
            time.sleep(min(0.05, remaining))
    finally:
        shell = None
        pythoncom.CoUninitialize()


def _explorer_path_key(path: str) -> str:
    name = ntpath.normcase(path)
    if name.startswith("\\\\?\\"):
        # A verbatim-only name may address a different folder from its ordinary spelling.
        tail = name[4:]
        if tail.startswith("unc\\"):
            ordinary = "\\\\" + tail[4:]
        elif tail[:1].isascii() and tail[:1].isalpha() and tail[1:3] == ":\\":
            ordinary = tail
        else:
            return name
        # Inspect the raw components below the drive/share; parsing them as a Path drops ".".
        _, relative = ntpath.splitdrive(ordinary)
        for part in relative.split("\\"):
            reserved = (ntpath.isreserved(part) if hasattr(ntpath, "isreserved")
                        else PureWindowsPath(part).is_reserved())
            if reserved or part.endswith((".", " ")):
                return name
        name = ordinary

    # PureWindowsPath gives a UNC share root a consistent trailing separator.
    return str(PureWindowsPath(ntpath.normpath(name)))


def _find_explorer_window(shell, targets: set[str], selected_path: str | None = None) -> int | None:
    import pywintypes
    import win32gui

    paths_by_window: dict[int, set[str | None]] = {}
    for window in shell.Windows():
        try:
            hwnd = window.HWND
            if win32gui.GetClassName(hwnd) != "CabinetWClass":
                continue
        except (AttributeError, pywintypes.com_error, win32gui.error):
            continue  # Explorer can close a window during enumeration.
        try:
            document = window.Document
            path = document.Folder.Self.Path
            normalized = _explorer_path_key(path) if path else None
            if selected_path is not None and normalized in targets:
                selected_items = [_explorer_path_key(item.Path) for item in document.SelectedItems()]
                if selected_items != [selected_path]:
                    normalized = None
        except (AttributeError, pywintypes.com_error):
            normalized = None
        paths_by_window.setdefault(hwnd, set()).add(normalized)

    # Multiple tabs can expose the same top-level HWND. Raising it cannot select a tab.
    return next((hwnd for hwnd, paths in paths_by_window.items() if paths.issubset(targets)), None)
