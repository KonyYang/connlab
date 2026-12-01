"""Local folder open gateway for operator workstation actions."""

from __future__ import annotations

import logging
import ntpath
import os
import time
from pathlib import Path, PureWindowsPath
from typing import Callable

from backend.application.project_folder_open_service import ProjectFolderOpenResult


logger = logging.getLogger(__name__)


class LocalFolderOpenGateway:
    """Open an existing directory without creating or modifying files."""

    def __init__(self, *, launcher: Callable[[str], None] | None = None) -> None:
        """Create the gateway with an optional launcher for tests."""
        self._launcher = launcher or _windows_startfile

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


def _windows_startfile(path: str) -> None:
    open_explorer_folder(path)


def open_explorer_folder(path: str, *, launch_path: str | None = None) -> None:
    """Open a directory using its shell spelling and focus its displayed path."""
    launcher = getattr(os, "startfile", None)
    if launcher is None:
        raise RuntimeError("Open folder is only available on the local Windows workstation.")
    shell_path = launch_path if launch_path is not None else path
    launcher(shell_path)
    try:
        _show_explorer_folder(path, shell_path)
    except Exception:
        # Once the shell accepts the launch, desktop/COM failures are best effort.
        logger.debug("Could not bring the opened Explorer folder forward", exc_info=True)


def _show_explorer_folder(path: str, shell_path: str) -> None:
    import pythoncom
    import win32com.client

    targets = set()
    for candidate in (path, shell_path):
        absolute = candidate if ntpath.isabs(candidate) else ntpath.abspath(candidate)
        targets.add(_explorer_path_key(absolute))
    # HTTP workers initialize and release Shell.Application on their own thread.
    pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
    try:
        shell = win32com.client.Dispatch("Shell.Application")
        deadline = time.monotonic() + 3.0
        while True:
            hwnd = _find_explorer_window(shell, targets)
            if hwnd is not None:
                _activate_explorer_window(hwnd)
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


def _find_explorer_window(shell, targets: set[str]) -> int | None:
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
            path = window.Document.Folder.Self.Path
        except (AttributeError, pywintypes.com_error):
            path = None
        normalized = _explorer_path_key(path) if path else None
        paths_by_window.setdefault(hwnd, set()).add(normalized)

    # Multiple tabs can expose the same top-level HWND. Raising it cannot select a tab.
    return next((hwnd for hwnd, paths in paths_by_window.items() if paths.issubset(targets)), None)


def _activate_explorer_window(hwnd: int) -> None:
    import win32api
    import win32gui
    import win32process

    foreground = win32gui.GetForegroundWindow()
    minimized = win32gui.IsIconic(hwnd)
    if foreground == hwnd and not minimized:
        return

    current_thread = win32api.GetCurrentThreadId()
    attached = []
    try:
        for window in (foreground, hwnd):
            if not window:
                continue
            try:
                thread, _ = win32process.GetWindowThreadProcessId(window)
                if thread and thread != current_thread and thread not in attached:
                    win32process.AttachThreadInput(current_thread, thread, True)
                    attached.append(thread)
            except win32process.error:
                logger.debug("Could not attach Explorer input thread", exc_info=True)

        if minimized:
            _restore_minimized_window(hwnd)
        try:
            win32gui.BringWindowToTop(hwnd)
        except win32gui.error:
            logger.debug("Could not raise Explorer window", exc_info=True)
        try:
            win32gui.SetForegroundWindow(hwnd)
        except win32gui.error:
            logger.debug("Could not activate Explorer window", exc_info=True)
    finally:
        for thread in reversed(attached):
            try:
                win32process.AttachThreadInput(current_thread, thread, False)
            except win32process.error:
                logger.warning("Could not detach Explorer input thread %s", thread, exc_info=True)

    if win32gui.GetForegroundWindow() != hwnd:
        # Windows may complete activation after the requesting thread resumes.
        time.sleep(0.05)
        if win32gui.GetForegroundWindow() != hwnd:
            logger.debug("Opened Explorer folder did not become the foreground window")


def _restore_minimized_window(hwnd: int) -> None:
    from ctypes import c_int, windll, wintypes

    import win32con

    # Request restoration without waiting for the Explorer UI thread to process it.
    show_window_async = windll.user32.ShowWindowAsync
    show_window_async.argtypes = [wintypes.HWND, c_int]
    show_window_async.restype = wintypes.BOOL
    if not show_window_async(hwnd, win32con.SW_RESTORE):
        logger.debug("Could not request restoration of the minimized Explorer window")
