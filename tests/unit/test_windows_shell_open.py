import os
from types import SimpleNamespace

import pytest

from backend.infrastructure.files import windows_shell_open as opener


@pytest.fixture
def desktop(monkeypatch):
    clock = [0.0]
    observed = SimpleNamespace(
        elapsed=clock,
        native_snapshot=opener._visible_windows,
        launched=[],
        activated=[],
        handles_closed=[],
        association=opener._Association(executable="c:\\program files\\viewer\\viewer.exe", app_id=None),
        identities={},
        before=(),
        after=(),
        launched_pid=None,
        activation_success=True,
    )

    def snapshot():
        windows = observed.after if observed.launched else observed.before
        return windows() if callable(windows) else windows

    def launch(path, *, keep_process):
        observed.launched.append((path, keep_process))
        if keep_process and observed.launched_pid is not None:
            return SimpleNamespace(Close=lambda: observed.handles_closed.append(True))
        return None

    def activate(hwnd):
        observed.activated.append(hwnd)
        return observed.activation_success

    monkeypatch.setattr(opener, "_shell_execute", launch)
    monkeypatch.setattr(opener, "_visible_windows", snapshot)
    monkeypatch.setattr(opener, "_process_id", lambda _: observed.launched_pid)
    monkeypatch.setattr(opener, "_file_association", lambda _: observed.association)
    monkeypatch.setattr(opener, "_process_identity", lambda pid: observed.identities.get(pid, opener._Association()))
    monkeypatch.setattr(opener, "activate_window_foreground", activate)
    monkeypatch.setattr(opener, "monotonic", lambda: clock[0])
    monkeypatch.setattr(opener, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    return observed


@pytest.mark.skipif(os.name != "nt", reason="The public entry points require a Windows workstation")
def test_new_associated_window_uses_process_identity_and_closes_launch_handle(desktop):
    desktop.launched_pid = 20
    desktop.before = (opener._Window(1, 11, "ConnLab", "Chrome_WidgetWin_1"),)
    desktop.after = (*desktop.before, opener._Window(99, 20, "Viewer", "Viewer"),
                    opener._Window(100, 40, "Unrelated", "Viewer"))

    opener.open_associated_file(r"D:\documents\report.pdf", launch_path=r"D:\DOCUME~1\REPORT.PDF")

    assert desktop.launched == [(r"D:\DOCUME~1\REPORT.PDF", True)]
    assert desktop.activated == [99]
    assert desktop.handles_closed == [True]


@pytest.mark.skipif(os.name != "nt", reason="The public entry points require a Windows workstation")
def test_reused_window_with_matching_document_title_wins_over_unrelated_new_window(desktop):
    desktop.before = (opener._Window(11, 101, "old.pdf - Viewer", "Viewer"),)
    desktop.after = (opener._Window(11, 101, "报告.pdf - Viewer", "Viewer"),
                     opener._Window(20, 202, "Unrelated", "Chat"))
    desktop.identities = {101: desktop.association}

    opener.open_associated_file(r"D:\Project\报告.pdf")

    assert desktop.activated == [11]


@pytest.mark.skipif(os.name != "nt", reason="The public entry points require a Windows workstation")
def test_packaged_default_app_with_no_shell_process_can_be_identified(desktop):
    desktop.association = opener._Association(app_id="vendor.photos!app")
    desktop.before = ()
    desktop.after = (opener._Window(11, 101, "Photos", "Photos"),
                     opener._Window(20, 202, "Unrelated", "Chat"))
    desktop.identities = {101: desktop.association}

    opener.open_associated_file(r"D:\Project\report.png")

    assert desktop.activated == [11]


@pytest.mark.skipif(os.name != "nt", reason="The public entry points require a Windows workstation")
def test_unique_matching_reused_window_can_be_raised_again(desktop):
    desktop.before = desktop.after = (opener._Window(11, 101, "report - Viewer", "Viewer"),)
    desktop.identities = {101: desktop.association}

    opener.open_associated_file(r"D:\Project\report.pdf")

    assert desktop.activated == [11]


@pytest.mark.skipif(os.name != "nt", reason="The public entry points require a Windows workstation")
def test_ambiguous_or_unverified_window_does_not_grab_focus(desktop):
    desktop.before = (opener._Window(1, 11, "ConnLab", "Chrome_WidgetWin_1"),)
    desktop.after = (*desktop.before, opener._Window(20, 20, "Viewer", "Viewer"),
                     opener._Window(25, 25, "Viewer", "Viewer"),
                     opener._Window(30, 30, "report urgent.pdf - Chat", "Chat"))
    desktop.identities = {20: desktop.association, 25: desktop.association}

    opener.open_associated_file(r"D:\Project\report.pdf")

    assert desktop.activated == []
    assert desktop.elapsed[0] <= 5


@pytest.mark.skipif(os.name != "nt", reason="The public entry points require a Windows workstation")
def test_desktop_inspection_failure_still_launches_once_and_launch_errors_propagate(desktop, monkeypatch):
    def denied():
        raise RuntimeError("desktop unavailable")

    monkeypatch.setattr(opener, "_visible_windows", denied)
    opener.open_associated_file(r"D:\Project\report.pdf")
    assert desktop.launched == [(r"D:\Project\report.pdf", False)]
    assert not desktop.activated

    def inaccessible(path, *, keep_process):
        raise OSError("no association")

    monkeypatch.setattr(opener, "_shell_execute", inaccessible)
    with pytest.raises(OSError, match="no association"):
        opener.open_associated_file(r"D:\Project\report.pdf")


@pytest.mark.skipif(os.name != "nt", reason="The public entry points require a Windows workstation")
def test_folder_launch_uses_same_shell_without_document_window_lookup(desktop):
    opener.launch_shell_path(r"\\server\share\项目\材料 01")

    assert desktop.launched == [(r"\\server\share\项目\材料 01", False)]
    assert not desktop.activated


@pytest.mark.skipif(os.name != "nt", reason="The public entry points require a Windows workstation")
def test_waits_for_new_target_instead_of_raising_open_document_with_the_same_name(desktop):
    existing = opener._Window(11, 101, "report.pdf - Viewer", "Viewer")
    opened = opener._Window(20, 101, "report.pdf - Viewer", "Viewer")
    desktop.before = (existing,)
    desktop.after = lambda: (existing, opened) if desktop.elapsed[0] >= 1.2 else (existing,)
    desktop.identities = {101: desktop.association}

    opener.open_associated_file(r"D:\different-project\report.pdf")

    assert desktop.activated == [20]


@pytest.mark.skipif(os.name != "nt", reason="The public entry points require a Windows workstation")
@pytest.mark.parametrize(("extension", "caption", "expected_explorer", "selected"), [
    (".zip", "QA archive.zip - File Explorer", True, [25]),
    (".7z", "QA archive - File Explorer", True, [25]),
    (".zip", "Downloads - File Explorer", True, []),
    (".pdf", "QA archive.pdf - File Explorer", False, []),
])
def test_explorer_can_only_raise_the_associated_archive(desktop, monkeypatch, extension, caption, expected_explorer, selected):
    import win32gui
    import win32process

    explorer = opener._Association(executable=r"c:\windows\explorer.exe", app_id="microsoft.windows.explorer")
    explorer_pid = 20
    desktop.identities[explorer_pid] = explorer
    if expected_explorer:
        desktop.association = explorer
    if not selected:
        desktop.launched_pid = explorer_pid

    hwnd = 25

    def enumerate_windows(visit, context):
        if desktop.launched:
            visit(hwnd, context)

    monkeypatch.setattr(opener, "_visible_windows", desktop.native_snapshot)
    monkeypatch.setattr(win32gui, "EnumWindows", enumerate_windows)
    monkeypatch.setattr(win32gui, "IsWindowVisible", lambda _: True)
    monkeypatch.setattr(win32gui, "GetWindow", lambda *_: 0)
    monkeypatch.setattr(win32gui, "GetWindowLong", lambda *_: 0)
    monkeypatch.setattr(win32gui, "GetClassName", lambda _: "CabinetWClass")
    monkeypatch.setattr(win32gui, "GetWindowText", lambda _: caption)
    monkeypatch.setattr(win32process, "GetWindowThreadProcessId", lambda _: (5, explorer_pid))

    opener.open_associated_file(r"D:\Project\QA archive" + extension)

    assert desktop.activated == selected
