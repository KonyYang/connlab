from pathlib import Path
"""Publish only to the reviewed project path. All files here are disposable fixtures."""
from hashlib import sha256
import os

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


@pytest.mark.parametrize("archive_previous", [False, True])
def test_racing_rename_preserves_unseen_word_edit(files, monkeypatch, archive_previous):
    from backend.infrastructure.office.report_authoring import live_files

    adapter, path, history = files
    path.write_bytes(b'old')
    other = path.with_name('Word save in progress.docx')
    other.write_bytes(b'last-second Word edit')
    swap = live_files._swap

    def race(target, stage, displaced):
        if other.exists():
            # Windows can move a share-delete file aside even when replacing it directly is denied.
            target.rename(path.parent.parent / 'moved-away.docx')
            other.rename(target)
        swap(target, stage, displaced)

    monkeypatch.setattr(live_files, '_swap', race)
    with pytest.raises(ReportAuthoringConflict):
        adapter.publish(path, b'ConnLab', digest(b'old'), history if archive_previous else None)
    assert path.read_bytes() == b'last-second Word edit'
    assert list(path.parent.iterdir()) == [path]
    if archive_previous:
        assert {b'old', b'last-second Word edit'} <= {p.read_bytes() for p in history.glob('*.docx')}
    else:
        assert not history.exists()


def test_failed_swap_after_displacing_report_restores_old_path_without_overwriting(files, monkeypatch):
    from backend.infrastructure.office.report_authoring import live_files

    adapter, path, history = files
    path.write_bytes(b'old')

    def failure(target, stage, displaced):
        target.rename(displaced)
        raise OSError('the filesystem could not install the replacement')

    monkeypatch.setattr(live_files, '_swap', failure)
    with pytest.raises((OSError, ReportAuthoringConflict)):
        adapter.publish(path, b'ConnLab', digest(b'old'), history)
    assert path.read_bytes() == b'old'
    assert list(path.parent.iterdir()) == [path]


def test_unavailable_project_is_never_recreated_by_the_report_writer(files):
    adapter, path, history = files
    path.parent.rename(path.parent.with_name('project offline'))
    with pytest.raises(FileNotFoundError):
        adapter.publish(path, b'ConnLab', None, history)
    assert not path.parent.exists()


def test_change_after_swap_is_not_reported_as_a_successful_connlab_save(files, monkeypatch):
    from backend.infrastructure.office.report_authoring import live_files

    adapter, path, history = files
    path.write_bytes(b'old')
    swap = live_files._swap

    def race(target, stage, displaced):
        swap(target, stage, displaced)
        target.write_bytes(b'more manual edits')

    monkeypatch.setattr(live_files, '_swap', race)
    with pytest.raises(ReportAuthoringConflict):
        adapter.publish(path, b'ConnLab', digest(b'old'), history)
    assert path.read_bytes() == b'more manual edits'
    assert list(path.parent.iterdir()) == [path]


def test_failed_exchange_does_not_remove_foreign_files_at_the_staging_name(files, monkeypatch):
    from backend.infrastructure.office.report_authoring import live_files

    adapter, path, history = files
    path.write_bytes(b'old')

    def failure(target, stage, displaced):
        stage.rename(stage.with_suffix('.moved'))
        stage.write_bytes(b'unrelated file')
        raise OSError('disconnected')

    monkeypatch.setattr(live_files, '_swap', failure)
    with pytest.raises((OSError, ReportAuthoringConflict)):
        adapter.publish(path, b'ConnLab', digest(b'old'), history)
    assert path.read_bytes() == b'old'
    assert any(p.read_bytes() == b'unrelated file' for p in path.parent.iterdir())


def test_hardlinked_report_is_rejected(files):
    adapter, path, history = files
    other = history.parent / 'independent.docx'
    other.parent.mkdir(parents=True)
    other.write_bytes(b'other')
    os.link(other, path)
    with pytest.raises(ReportAuthoringConflict):
        adapter.publish(path, b'ConnLab', digest(b'other'), history)
    assert other.read_bytes() == b'other'


def test_customer_writer_refuses_directory_replacement_while_reading_staged_output(tmp_path, monkeypatch):
    from backend.infrastructure.files.customer_report_destination import CustomerReportDestination

    folder = tmp_path / "checked"
    folder.mkdir()
    destination = CustomerReportDestination.inspect(folder, "Customer.docx")
    staged = tmp_path / "staged.docx"
    staged.write_bytes(b"new report")
    moved = tmp_path / "renamed"
    read_bytes = Path.read_bytes

    def read_with_folder_replacement(path):
        if path == staged:
            folder.rename(moved)
            folder.mkdir()
        return read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", read_with_folder_replacement)
    with pytest.raises(ReportAuthoringConflict, match="folder changed"):
        destination.publish(staged)
    assert not list(folder.iterdir()) and not list(moved.iterdir())


@pytest.mark.skipif(os.name != "nt", reason="Windows directory handles protect the destination against rename")
def test_customer_writer_pins_destination_ancestors_until_publication(tmp_path, monkeypatch):
    from backend.infrastructure.files.customer_report_destination import CustomerReportDestination

    ancestor = tmp_path / "checked"
    folder = ancestor / "nested"
    folder.mkdir(parents=True)
    destination = CustomerReportDestination.inspect(folder, "Customer.docx")
    staged = tmp_path / "staged.docx"
    staged.write_bytes(b"new report")
    publish = LiveReportFiles.publish

    def publish_after_rename_attempt(files, *args, **kwargs):
        with pytest.raises(PermissionError):
            folder.rename(ancestor / "renamed-child")
        with pytest.raises(PermissionError):
            ancestor.rename(tmp_path / "renamed-parent")
        return publish(files, *args, **kwargs)

    monkeypatch.setattr(LiveReportFiles, "publish", publish_after_rename_attempt)
    saved, _ = destination.publish(staged)
    assert Path(saved).read_bytes() == b"new report"
    assert ancestor.rename(tmp_path / "movable-after-save").is_dir()


def test_long_project_path_retains_full_business_name(files):
    adapter, path, history = files
    path = path.parent / ('项目' * 60) / ('project-' * 13 + path.name)
    path.parent.mkdir()
    assert len(str(path)) > 260
    adapter.publish(path, b'first', None, history)
    adapter.publish(path, b'next', digest(b'first'), history)
    assert adapter.read(path) == b'next'
    assert list(path.parent.iterdir()) == [path]
