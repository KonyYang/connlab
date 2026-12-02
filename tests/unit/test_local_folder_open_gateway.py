from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from backend.infrastructure.files import local_folder_open_gateway
from backend.infrastructure.files.local_folder_open_gateway import LocalFolderOpenGateway


def test_local_folder_open_gateway_opens_existing_directory(tmp_path: Path) -> None:
    opened_paths: list[str] = []
    gateway = LocalFolderOpenGateway(launcher=opened_paths.append)

    result = gateway.open_directory(tmp_path)

    assert result.status == "opened"
    assert result.local_official_folder_path == tmp_path
    assert opened_paths == [str(tmp_path)]


def test_local_folder_open_gateway_blocks_missing_directory(tmp_path: Path) -> None:
    opened_paths: list[str] = []
    missing_path = tmp_path / "missing"
    gateway = LocalFolderOpenGateway(launcher=opened_paths.append)

    result = gateway.open_directory(missing_path)

    assert result.status == "blocked"
    assert result.local_official_folder_path == missing_path
    assert opened_paths == []


@pytest.fixture
def desktop(monkeypatch: pytest.MonkeyPatch):
    import ctypes

    win32gui = pytest.importorskip("win32gui")
    import win32api
    import win32com.client
    import win32process

    # Replace the desktop boundary so these tests never move real windows.
    api = Mock()
    windows = []
    foreground = 100

    def activate(hwnd):
        nonlocal foreground
        foreground = hwnd

    api.GetForegroundWindow.side_effect = lambda: foreground
    api.SetForegroundWindow.side_effect = activate
    api.GetClassName.side_effect = lambda hwnd: "OtherClass" if hwnd == 11 else "CabinetWClass"
    api.IsIconic.return_value = False
    api.IsWindow.return_value = True
    api.GetCurrentThreadId.return_value = 1
    api.GetWindowThreadProcessId.side_effect = {100: (2, 200), 20: (3, 300)}.__getitem__
    for module, names in [
        (win32api, ["GetCurrentThreadId"]),
        (win32process, ["GetWindowThreadProcessId", "AttachThreadInput"]),
        (win32gui, ["GetClassName", "GetForegroundWindow", "IsIconic", "IsWindow",
                    "BringWindowToTop", "SetForegroundWindow"]),
    ]:
        for name in names:
            monkeypatch.setattr(module, name, getattr(api, name))
    monkeypatch.setattr(ctypes.windll.user32, "ShowWindowAsync", api.ShowWindowAsync)
    monkeypatch.setattr(local_folder_open_gateway, "launch_shell_path", api.open)
    monkeypatch.setattr(win32com.client, "Dispatch", lambda _: SimpleNamespace(Windows=lambda: windows))

    def add_window(hwnd, path, *, selected_items=()):
        windows.append(SimpleNamespace(HWND=hwnd, Document=SimpleNamespace(
            Folder=SimpleNamespace(Self=SimpleNamespace(Path=str(path))),
            SelectedItems=lambda: [SimpleNamespace(Path=str(item)) for item in selected_items],
        )))

    return api, add_window


@pytest.mark.parametrize("unc", [False, True])
def test_windows_open_raises_only_the_matching_explorer_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, desktop, unc: bool,
) -> None:
    api, add_window = desktop
    target = tmp_path / "中文 folder"
    if unc:
        target = Path(r"\\host\share\中文 folder")
        monkeypatch.setattr(Path, "exists", lambda path: path == target)
        monkeypatch.setattr(Path, "is_dir", lambda path: path == target)
    else:
        target.mkdir()
    add_window(10, target.parent / "other" / target.name)
    add_window(11, target)
    add_window(20, str(target).upper())

    gateway = LocalFolderOpenGateway()
    assert gateway.open_directory(target).status == "opened"

    assert api.AttachThreadInput.call_args_list[:2] == [call(1, 2, True), call(1, 3, True)]
    api.BringWindowToTop.assert_called_once_with(20)
    api.SetForegroundWindow.assert_called_once_with(20)
    assert api.AttachThreadInput.call_args_list[-2:] == [call(1, 3, False), call(1, 2, False)]
    activation = api.method_calls.index(call.SetForegroundWindow(20))
    assert call.GetForegroundWindow() in api.method_calls[activation + 1:]
    api.ShowWindowAsync.assert_not_called()

    api.reset_mock()
    assert gateway.open_directory(target).status == "opened"
    api.open.assert_called_once_with(str(target))
    api.ShowWindowAsync.assert_not_called()
    assert api.GetForegroundWindow() == 20


@pytest.mark.parametrize("shared_thread", [1, 2])
def test_minimized_explorer_restores_and_skips_self_or_duplicate_input_threads(
    tmp_path: Path, desktop, shared_thread: int,
) -> None:
    import win32con

    api, add_window = desktop
    add_window(20, tmp_path)
    api.IsIconic.return_value = True
    api.GetWindowThreadProcessId.side_effect = lambda _: (shared_thread, 200)

    assert LocalFolderOpenGateway().open_directory(tmp_path).status == "opened"

    assert api.AttachThreadInput.call_args_list == (
        [] if shared_thread == 1 else [call(1, 2, True), call(1, 2, False)]
    )
    api.ShowWindowAsync.assert_called_once_with(20, win32con.SW_RESTORE)
    restore = api.method_calls.index(call.ShowWindowAsync(20, win32con.SW_RESTORE))
    assert restore < api.method_calls.index(call.BringWindowToTop(20))
    api.SetForegroundWindow.assert_called_once_with(20)


@pytest.mark.parametrize("failure", ["attach", "activate", "detach", "silent_denial"])
def test_optional_focus_failure_preserves_open_result_and_releases_input(
    tmp_path: Path, desktop, failure: str,
) -> None:
    import win32gui

    api, add_window = desktop
    add_window(20, tmp_path)

    def attach(_current, thread, attaching):
        operation = "attach" if attaching else "detach"
        if thread == 3 and failure == operation:
            raise win32gui.error(5, "AttachThreadInput", "Denied")

    api.AttachThreadInput.side_effect = attach
    if failure == "activate":
        api.SetForegroundWindow.side_effect = win32gui.error(5, "SetForegroundWindow", "Denied")
    elif failure == "silent_denial":
        api.SetForegroundWindow.side_effect = lambda _: None

    assert LocalFolderOpenGateway().open_directory(tmp_path).status == "opened"
    expected = [call(1, 2, True), call(1, 3, True)]
    if failure != "attach":
        expected.append(call(1, 3, False))
    assert api.AttachThreadInput.call_args_list == expected + [call(1, 2, False)]
    api.BringWindowToTop.assert_called_once_with(20)
    api.SetForegroundWindow.assert_called_once_with(20)
    if failure == "silent_denial":
        activation = api.method_calls.index(call.SetForegroundWindow(20))
        assert call.GetForegroundWindow() in api.method_calls[activation + 1:]


def test_failed_shell_launch_is_reported_without_trying_to_activate(tmp_path: Path, desktop) -> None:
    api, _ = desktop
    api.open.side_effect = OSError("Shell could not open folder")

    result = LocalFolderOpenGateway().open_directory(tmp_path)

    assert result.status == "blocked"
    assert "Shell could not open folder" in result.message
    api.GetForegroundWindow.assert_not_called()


def test_library_opens_folder_and_associated_document(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, desktop,
) -> None:
    from backend.infrastructure.project_library import search_files

    api, add_window = desktop
    folder = tmp_path / "folder with spaces"
    folder.mkdir()
    document = folder / "report.docx"
    document.touch()
    alias = str(tmp_path / "FOLDER~1")
    monkeypatch.setattr(search_files, "shell_path", lambda path: alias if path == folder else str(path))
    associate = Mock()
    monkeypatch.setattr(search_files, "open_associated_file", associate)
    add_window(20, folder)

    search_files.open_document(folder)
    search_files.open_document(document)

    api.open.assert_called_once_with(alias)
    associate.assert_called_once_with(str(document), launch_path=str(document))
    api.SetForegroundWindow.assert_called_once_with(20)


def test_explorer_with_ambiguous_tabs_is_skipped(tmp_path: Path, desktop) -> None:
    api, add_window = desktop
    add_window(12, tmp_path)
    add_window(12, tmp_path / "a different tab")
    add_window(20, tmp_path)

    assert LocalFolderOpenGateway().open_directory(tmp_path).status == "opened"

    api.SetForegroundWindow.assert_called_once_with(20)


def test_explorer_can_register_after_a_slow_folder_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, desktop,
) -> None:
    import time

    api, add_window = desktop
    clock = iter([0.0, 2.2])
    with monkeypatch.context() as timer:
        timer.setattr(time, "monotonic", lambda: next(clock))
        timer.setattr(time, "sleep", lambda _: add_window(20, tmp_path))
        result = LocalFolderOpenGateway().open_directory(tmp_path)

    assert result.status == "opened"
    api.SetForegroundWindow.assert_called_once_with(20)


@pytest.mark.parametrize(("requested", "launch_alias", "tabs"), [
    ("\\\\files\\projects\\", None, [r"\\files\projects"]),
    (r"\\files\projects", None, [r"\\?\UNC\files\projects" + "\\"]),
    (r"C:\project records", r"C:\PROJEC~1", [r"C:\PROJEC~1"]),
    (r"C:\project records", r"C:\PROJEC~1", [r"C:\project records", r"\\?\C:\PROJEC~1"]),
    (r"\\files\shared folder", r"\\?\UNC\files\shared folder", [
        r"\\?\UNC\files\shared folder", r"\\files\shared folder",
    ]),
    (r"\\?\C:\project records", None, [r"C:\project records"]),
])
def test_explorer_accepts_equivalent_roots_and_the_actual_launch_alias(
    desktop, requested, launch_alias, tabs,
) -> None:
    from backend.infrastructure.files.local_folder_open_gateway import open_explorer_folder

    api, add_window = desktop
    for path in tabs:
        add_window(20, path)

    open_explorer_folder(requested, launch_path=launch_alias)

    api.open.assert_called_once_with(launch_alias or requested)
    api.SetForegroundWindow.assert_called_once_with(20)


@pytest.mark.parametrize("other_tab", [
    r"C:\another\records",
    r"C:\RECORD~3",
    r"\\?\C:\records.",
    r"\\?\C:\other\..\records",
    r"\\?\C:\.\records",
])
def test_unverified_tab_paths_disqualify_a_shared_window(desktop, other_tab) -> None:
    from backend.infrastructure.files.local_folder_open_gateway import open_explorer_folder

    api, add_window = desktop
    add_window(12, r"C:\records")
    add_window(12, other_tab)
    add_window(20, r"C:\RECORD~1")

    open_explorer_folder(r"C:\records", launch_path=r"C:\RECORD~1")

    api.SetForegroundWindow.assert_called_once_with(20)


@pytest.mark.parametrize(("display", "verbatim"), [
    (r"C:\records", r"\\?\C:\records"),
    (r"\\files\NUL\records", r"\\?\UNC\files\NUL\records"),
])
def test_modern_windows_path_check_accepts_drive_and_share_anchors(
    desktop, monkeypatch: pytest.MonkeyPatch, display: str, verbatim: str,
) -> None:
    import ntpath
    from pathlib import PureWindowsPath

    from backend.infrastructure.files.local_folder_open_gateway import open_explorer_folder

    # The newer Windows path API treats a colon and a DOS device name as reserved.
    monkeypatch.setattr(ntpath, "isreserved", lambda part: ":" in part or part.lower() == "nul", raising=False)
    monkeypatch.setattr(PureWindowsPath, "is_reserved", None, raising=False)
    api, add_window = desktop
    add_window(20, verbatim)

    open_explorer_folder(display)

    api.SetForegroundWindow.assert_called_once_with(20)


def test_open_history_selects_child_and_activates_parent(tmp_path, monkeypatch, desktop):
    from win32com.shell import shell

    api, add_window = desktop
    history = tmp_path / "History"
    batch = history / "2026-12-02_14-30-25"
    batch.mkdir(parents=True)
    add_window(10, history)
    add_window(20, history, selected_items=[batch])
    parsed = [b"shell pidl"]
    parse = Mock(return_value=(parsed, 0))
    select = Mock()
    monkeypatch.setattr(shell, "SHParseDisplayName", parse)
    monkeypatch.setattr(shell, "SHOpenFolderAndSelectItems", select)

    local_folder_open_gateway.open_explorer_folder(str(history), select=str(batch))
    parse.assert_called_once_with(str(batch), 0)
    select.assert_called_once_with(parsed, [], 0)
    api.open.assert_not_called()
    assert api.GetForegroundWindow() == 20

    with pytest.raises(ValueError, match="direct child"):
        local_folder_open_gateway.open_explorer_folder(str(history), select=str(tmp_path / "other"))
    select.assert_called_once()
