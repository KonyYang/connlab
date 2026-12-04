"""Publish only to the reviewed project path. All files here are disposable fixtures."""
from hashlib import sha256
import os
from pathlib import Path

import pytest

from backend.domain.report_authoring import ReportAuthoringConflict
from backend.infrastructure.office.report_authoring.live_files import LiveReportFiles


@pytest.fixture
def files(tmp_path):
    project = tmp_path / 'Project'
    project.mkdir()
    return LiveReportFiles(), project / 'DL-2026-12-008 项目 Report_Rev_A.docx', tmp_path / 'Local' / 'History' / 'Report'


def digest(content):
    return sha256(content).hexdigest()


def test_publish_and_restore_leave_one_project_file_and_reuse_identical_backups(files):
    adapter, path, history = files
    assert adapter.publish(path, b'original', None, history) is None
    assert adapter.read(path) == b'original'
    assert not adapter.busy(path)
    saved = adapter.backup(path, digest(b'original'), history)
    assert saved.is_relative_to(history)
    assert saved.read_bytes() == b'original'
    assert adapter.publish(path, b'edited', digest(b'original'), history) == saved
    previous = adapter.publish(path, saved.read_bytes(), digest(b'edited'), history)
    assert previous.read_bytes() == b'edited'
    assert path.read_bytes() == b'original'
    assert list(path.parent.iterdir()) == [path]


def test_never_overwrite_a_new_renamed_or_changed_file(files):
    adapter, path, history = files
    path.write_bytes(b'Word')
    for expected in (None, digest(b'old')):
        with pytest.raises(ReportAuthoringConflict):
            adapter.publish(path, b'ConnLab', expected, history)
        assert path.read_bytes() == b'Word'
    with pytest.raises(ReportAuthoringConflict):
        adapter.backup(path, digest(b'old'), history)
    moved = path.rename(path.with_name('Renamed.docx'))
    with pytest.raises(FileNotFoundError):
        adapter.publish(path, b'ConnLab', digest(b'Word'), history)
    assert list(path.parent.iterdir()) == [moved]


def test_corrupt_backup_and_history_inside_project_block_publication(files):
    adapter, path, history = files
    path.write_bytes(b'Word')
    saved = adapter.backup(path, digest(b'Word'), history)
    saved.write_bytes(b'altered backup')
    for root in (history, path.parent / 'History'):
        with pytest.raises(ReportAuthoringConflict):
            adapter.publish(path, b'ConnLab', digest(b'Word'), root)
    assert path.read_bytes() == b'Word'
    assert list(path.parent.iterdir()) == [path]
    assert saved.read_bytes() == b'altered backup'


@pytest.mark.skipif(os.name != 'nt', reason='Windows sharing semantics')
def test_open_writer_allows_read_but_prevents_update_until_closed(files):
    import win32con
    import win32file

    adapter, path, history = files
    path.write_bytes(b'Word')
    handle = win32file.CreateFile(str(path), win32con.GENERIC_WRITE, win32con.FILE_SHARE_READ,
                                  None, win32con.OPEN_EXISTING, 0, None)
    try:
        assert adapter.read(path) == b'Word'
        assert adapter.busy(path)
        with pytest.raises(ReportAuthoringConflict, match='Word'):
            adapter.publish(path, b'ConnLab', digest(b'Word'), history)
        assert path.read_bytes() == b'Word'
        assert list(path.parent.iterdir()) == [path]
    finally:
        handle.Close()
    adapter.publish(path, b'ConnLab', digest(b'Word'), history)
    assert path.read_bytes() == b'ConnLab'
