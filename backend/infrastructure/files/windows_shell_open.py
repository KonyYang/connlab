"""Windows Shell launch and associated-application window detection."""

from __future__ import annotations

import logging
import ntpath
import os
import re
from contextlib import contextmanager
from dataclasses import dataclass
from time import monotonic, sleep

from .windows_window_activation import activate_window_foreground


logger = logging.getLogger(__name__)
_MAX_WAIT_SECONDS = 5.0
_POLL_SECONDS = 0.05
# Leave time for launchers to hand off to a reused app and replace generic captions.
_INITIAL_SETTLE_SECONDS = 0.35
_EXCLUDED_CLASSES = {
    "cabinetwclass", "explorewclass", "progman", "workerw", "shell_traywnd", "shell_secondarytraywnd",
}


@dataclass(frozen=True)
class _Window:
    hwnd: int
    pid: int
    title: str
    class_name: str


@dataclass(frozen=True)
class _Association:
    executable: str | None = None
    app_id: str | None = None

    def matches(self, process: _Association) -> bool:
        return bool(
            (self.executable and self.executable == process.executable)
            or (self.app_id and self.app_id == process.app_id)
        )


def launch_shell_path(path: str) -> None:
    """Launch a directory before its Explorer path is matched."""
    if os.name != "nt":
        raise RuntimeError("Open folder is only available on the local Windows workstation.")
    _shell_execute(path, keep_process=False)


def launch_shell_parent_with_selection(child: str) -> None:
    """Open the item's containing folder and select the item in Explorer."""
    if os.name != "nt":
        raise RuntimeError("Open folder is only available on the local Windows workstation.")
    import pywintypes
    from win32com.shell import shell

    try:
        with _shell_apartment():
            item, _ = shell.SHParseDisplayName(child, 0)
            # No child PIDLs tells the Shell to select the given absolute PIDL.
            shell.SHOpenFolderAndSelectItems(item, [], 0)
    except (pywintypes.com_error, pywintypes.error) as exc:
        raise OSError("Windows Explorer could not open the selected backup folder.") from exc


def open_associated_file(path: str, *, launch_path: str | None = None) -> None:
    """Open a document and raise its associated window when Windows can identify it."""
    if os.name != "nt":
        raise ValueError("Opening files requires the local Windows workstation.")
    target = path if launch_path is None else launch_path
    try:
        before = {window.hwnd: window for window in _visible_windows()}
    except Exception:
        logger.debug("Could not inspect the desktop before opening a document", exc_info=True)
        _shell_execute(target, keep_process=False)
        return

    handle = _shell_execute(target, keep_process=True)
    started = monotonic()
    try:
        hwnd = _wait_for_document_window(path, target, before, handle, started)
        foreground = hwnd is not None and activate_window_foreground(hwnd)
        logger.debug(
            "Document window identified=%s foreground_confirmed=%s elapsed_ms=%d",
            hwnd is not None, foreground, round((monotonic() - started) * 1000),
        )
    except Exception:
        # A failed window lookup or focus request must not undo a successful open.
        logger.debug("Could not check or raise the opened document window", exc_info=True)
    finally:
        if handle is not None:
            try:
                handle.Close()
            except Exception:
                logger.debug("Could not close the shell process handle", exc_info=True)


def _shell_execute(path: str, *, keep_process: bool):
    from ctypes import WinError

    import pywintypes
    import win32con
    from win32com.shell import shell, shellcon

    # The desktop may activate the application through DDE or a Shell extension.
    # Complete the launch before releasing this request thread's COM apartment.
    flags = shellcon.SEE_MASK_FLAG_DDEWAIT | shellcon.SEE_MASK_FLAG_NO_UI
    if keep_process:
        flags |= shellcon.SEE_MASK_NOCLOSEPROCESS
    try:
        with _shell_apartment():
            info = shell.ShellExecuteEx(fMask=flags, lpFile=path, nShow=win32con.SW_SHOWNORMAL)
            return info.get("hProcess") or None
    except pywintypes.error as exc:
        # Existing gateways translate ordinary OSError, including long-path error 206.
        raise WinError(exc.winerror) from exc


@contextmanager
def _shell_apartment():
    import pythoncom
    import pywintypes

    initialized = False
    try:
        try:
            pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
            initialized = True
        except pywintypes.com_error as exc:
            if exc.hresult != -2147417850:  # RPC_E_CHANGED_MODE: caller already owns another apartment.
                raise
        yield
    finally:
        if initialized:
            pythoncom.CoUninitialize()


def _visible_windows() -> tuple[_Window, ...]:
    import pywintypes
    import win32con
    import win32gui
    import win32process

    windows = []

    def visit(hwnd, _):
        try:
            if not win32gui.IsWindowVisible(hwnd) or win32gui.GetWindow(hwnd, win32con.GW_OWNER):
                return
            if win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE) & win32con.WS_EX_TOOLWINDOW:
                return
            class_name = win32gui.GetClassName(hwnd)
            title = win32gui.GetWindowText(hwnd).strip()
            if title and class_name.casefold() not in _EXCLUDED_CLASSES:
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                windows.append(_Window(hwnd, pid, title, class_name))
        except pywintypes.error:
            pass  # Windows may close between enumeration and inspection.

    win32gui.EnumWindows(visit, None)
    return tuple(windows)


def _file_association(path: str) -> _Association:
    from ctypes import POINTER, WinDLL, byref, c_int, c_long, create_unicode_buffer, wintypes

    extension = ntpath.splitext(path)[1]
    if not extension:
        return _Association()
    query = WinDLL("shlwapi").AssocQueryStringW
    query.argtypes = [
        wintypes.DWORD, c_int, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPWSTR, POINTER(wintypes.DWORD),
    ]
    query.restype = c_long

    def value(kind: int) -> str | None:
        name = create_unicode_buffer(4096)
        count = wintypes.DWORD(len(name))
        return name.value if query(0, kind, extension, None, name, byref(count)) == 0 else None

    executable = value(2)  # ASSOCSTR_EXECUTABLE
    app_id = value(21)  # ASSOCSTR_APPID, for packaged defaults such as Windows Photos.
    return _Association(ntpath.normcase(executable) if executable else None, app_id.casefold() if app_id else None)


def _process_id(handle) -> int | None:
    import pywintypes
    import win32event
    import win32process

    try:
        pid = win32process.GetProcessId(handle)
    except pywintypes.error:
        return None
    try:
        win32event.WaitForInputIdle(handle, 100)
    except pywintypes.error:
        pass  # A broker or a non-GUI process need not have an input queue.
    return pid


def _process_identity(pid: int) -> _Association:
    from ctypes import POINTER, WinDLL, byref, c_long, create_unicode_buffer, wintypes

    import pywintypes
    import win32api
    import win32con

    try:
        handle = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    except pywintypes.error:
        return _Association()
    try:
        kernel = WinDLL("kernel32")
        query_image = kernel.QueryFullProcessImageNameW
        query_image.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, POINTER(wintypes.DWORD)]
        query_image.restype = wintypes.BOOL
        image = create_unicode_buffer(32768)
        image_length = wintypes.DWORD(len(image))
        executable = ntpath.normcase(image.value) if query_image(int(handle), 0, image, byref(image_length)) else None

        query_id = kernel.GetApplicationUserModelId
        query_id.argtypes = [wintypes.HANDLE, POINTER(wintypes.UINT), wintypes.LPWSTR]
        query_id.restype = c_long
        app = create_unicode_buffer(256)
        app_length = wintypes.UINT(len(app))
        app_id = app.value.casefold() if query_id(int(handle), byref(app_length), app) == 0 else None
        return _Association(executable, app_id)
    finally:
        handle.Close()


def _matches_hosted_window(window: _Window, association: _Association, identity_for) -> bool:
    if window.class_name.casefold() != "applicationframewindow" or association.app_id is None:
        return False

    import pywintypes
    import win32gui
    import win32process

    matching = []

    def visit(hwnd, _):
        try:
            if win32gui.GetClassName(hwnd) == "Windows.UI.Core.CoreWindow":
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                if association.matches(identity_for(pid)):
                    matching.append(hwnd)
        except pywintypes.error:
            pass  # A hosted app may replace its child while it initializes.

    try:
        win32gui.EnumChildWindows(window.hwnd, visit, None)
    except pywintypes.error:
        return False  # The host can close while filtering the snapshot.
    return bool(matching)


def _document_caption(path: str, target: str) -> tuple[re.Pattern, re.Pattern]:
    names = {ntpath.basename(item).casefold() for item in (path, target)}

    def compile_names(options):
        escaped = "|".join(re.escape(name) for name in sorted(options, key=len, reverse=True))
        return re.compile(rf"(?<![\w.-])(?:{escaped})(?![\w.-])")

    return compile_names(names), compile_names({ntpath.splitext(name)[0] for name in names})


def _wait_for_document_window(path, target, before, handle, started) -> int | None:
    pid = _process_id(handle) if handle is not None else None
    association = _file_association(path)
    has_association = association.executable is not None or association.app_id is not None
    full_name, stem = _document_caption(path, target)
    identities = {}

    def identity_for(pid):
        if pid not in identities:
            identities[pid] = _process_identity(pid)
        return identities[pid]

    while True:
        elapsed = monotonic() - started
        settled = elapsed >= _INITIAL_SETTLE_SECONDS
        expired = elapsed >= _MAX_WAIT_SECONDS
        ranked = []
        for window in _visible_windows():
            previous = before.get(window.hwnd)
            new_window = previous is None or window.pid != previous.pid
            changed = new_window or window.title != previous.title
            process_match = window.pid == pid
            app_match = has_association and (
                association.matches(identity_for(window.pid))
                or _matches_hosted_window(window, association, identity_for)
            )
            title = window.title.casefold()
            caption = 2 if full_name.search(title) else 1 if stem.search(title) else 0
            if changed and caption and (process_match or app_match):
                ranked.append((30 + 2 * caption + process_match, window.hwnd))
            elif changed and caption == 2 and not has_association:
                ranked.append((25, window.hwnd))
            elif settled and (new_window and (process_match or app_match) or changed and process_match):
                ranked.append((20 + process_match, window.hwnd))
            elif expired and caption and (process_match or app_match):
                # Slow launches can open a different file with the same basename.
                # Give a new or retitled window the full discovery interval to appear.
                ranked.append((10 + 2 * caption + process_match, window.hwnd))

        if ranked:
            ranked.sort(reverse=True)
            if len(ranked) == 1 or ranked[0][0] > ranked[1][0]:
                return ranked[0][1]
        remaining = started + _MAX_WAIT_SECONDS - monotonic()
        if remaining <= 0:
            return None
        sleep(min(_POLL_SECONDS, remaining))
