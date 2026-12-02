"""Best-effort activation of a window whose identity is supplied by the caller."""

from __future__ import annotations

import logging
import time

logger = logging.getLogger(__name__)


def activate_window_foreground(hwnd: int) -> bool:
    """Restore an identified target if minimized and verify its foreground HWND."""
    import win32api
    import win32gui
    import win32process

    if not hwnd or not win32gui.IsWindow(hwnd):
        return False
    foreground = win32gui.GetForegroundWindow()
    minimized = win32gui.IsIconic(hwnd)
    if foreground == hwnd and not minimized:
        return True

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
                logger.debug("Could not attach window input thread", exc_info=True)

        if minimized:
            _restore_minimized_window(hwnd)
        try:
            win32gui.BringWindowToTop(hwnd)
        except win32gui.error:
            logger.debug("Could not raise target window", exc_info=True)
        try:
            win32gui.SetForegroundWindow(hwnd)
        except win32gui.error:
            logger.debug("Could not activate target window", exc_info=True)
    finally:
        for thread in reversed(attached):
            try:
                win32process.AttachThreadInput(current_thread, thread, False)
            except win32process.error:
                logger.warning("Could not detach window input thread %s", thread, exc_info=True)

    if win32gui.GetForegroundWindow() == hwnd:
        return True
    # Windows may complete activation after the requesting thread resumes.
    time.sleep(0.05)
    return win32gui.GetForegroundWindow() == hwnd


def _restore_minimized_window(hwnd: int) -> None:
    from ctypes import c_int, windll, wintypes

    import win32con

    # Request restoration without waiting for the Explorer UI thread to process it.
    show_window_async = windll.user32.ShowWindowAsync
    show_window_async.argtypes = [wintypes.HWND, c_int]
    show_window_async.restype = wintypes.BOOL
    if not show_window_async(hwnd, win32con.SW_RESTORE):
        logger.debug("Could not request restoration of the minimized target window")
