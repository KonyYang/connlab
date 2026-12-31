from pathlib import PureWindowsPath

import pytest

from backend.infrastructure.files.windows_io_path import extended_windows_path, ordinary_path_errors, public_path_error


@pytest.mark.parametrize(("input_path", "expected"), [
    (r"\\server\share\Unicode 資料\request.docx", r"\\?\UNC\server\share\Unicode 資料\request.docx"),
    ("\\\\server\\share\\", "\\\\?\\UNC\\server\\share\\"),
    (r"D:\Workspace\History\draft.docx", r"\\?\D:\Workspace\History\draft.docx"),
    (r"\\?\D:\Workspace\History\draft.docx", r"\\?\D:\Workspace\History\draft.docx"),
    (r"\\?\UNC\server\share\request.docx", r"\\?\UNC\server\share\request.docx"),
    (r"Workspace\request.docx", r"Workspace\request.docx"),
    (r"D:request.docx", r"D:request.docx"),
])
def test_convert_windows_path_at_filesystem_boundary(input_path, expected):
    native = extended_windows_path(PureWindowsPath(input_path))
    assert str(native) == expected
    assert extended_windows_path(native) == native


@pytest.mark.parametrize("input_path", [
    r"\\server\share\..\other\request.docx",
    r"\\server\share\directory.\request.docx",
    r"\\?\UNC\server\share\directory \request.docx",
    r"\\?\D:\project\NUL.txt",
    r"\\server\share\report.docx:alternate",
    r"\\?\GLOBALROOT\Device\Harddisk0\request.docx",
    r"\\.\PhysicalDrive0",
    r"\\server",
    r"\server",
    r"\folder\request.docx",
    r"\\server\..\request.docx",
])
def test_refuse_paths_where_verbatim_could_change_win32_meaning(input_path):
    with pytest.raises(ValueError):
        extended_windows_path(PureWindowsPath(input_path))


@pytest.mark.parametrize("path_kind", [str, PureWindowsPath])
@pytest.mark.parametrize("native", [r"\\?\UNC\server\share\request.docx", r"\\server\share\request.docx"])
def test_show_ordinary_path_in_filesystem_error(path_kind, native):
    error = OSError(2, "Cannot find the path", path_kind(native))
    message = public_path_error(error)
    assert r"'\\server\share\request.docx'" in message
    assert "UNC" not in message
    assert error.filename == path_kind(native)


def test_gateway_can_normalize_filenames_without_replacing_the_os_error():
    source = PureWindowsPath(r"\\?\UNC\server\share\source.docx")
    destination = PureWindowsPath(r"\\?\D:\target.docx")
    error = PermissionError(13, "Access denied", source, None, destination)
    cause = RuntimeError("Prior operation")
    with pytest.raises(PermissionError) as caught:
        with ordinary_path_errors():
            raise error from cause

    assert caught.value is error
    assert caught.value.errno == 13
    assert caught.value.__cause__ is cause
    assert caught.value.filename == r"\\server\share\source.docx"
    assert caught.value.filename2 == r"D:\target.docx"
