from __future__ import annotations

import os
from pathlib import Path

import pytest

from backend.application.project_file_encryption_service import (
    ProjectFileEncryptionPlanItem,
    project_file_encryption_fingerprint,
)
from backend.infrastructure.files.project_file_encryption_gateway import LocalProjectFileEncryptionGateway


class OfficeFiles:
    """Expose Office interference and verify exactly the bytes placed on disk."""

    def __init__(self, on_encrypt=None, on_verify=None):
        self.on_encrypt = on_encrypt
        self.on_verify = on_verify

    def is_encrypted(self, path):
        return path.read_bytes().startswith(b"encrypted|")

    def encrypt_and_verify(self, *, source_path, output_path, password, office_kind):
        content = source_path.read_bytes()
        if self.on_encrypt:
            self.on_encrypt(source_path, output_path)
        output_path.write_bytes(b"encrypted|" + content)

    def verify_workbench_output(self, path, password):
        if self.on_verify:
            self.on_verify(path)
        assert self.is_encrypted(path)


def run(source, book, *, office=None, overwrite=False, stamp="20261201090000000000", item=None):
    root_file = source.parent.name != "Test results"
    target = source if root_file else source.with_stem(source.stem + "_Secured")
    if item is None:
        conflict = not root_file and target.is_file()
        item = ProjectFileEncryptionPlanItem(
            source_path=source, target_path=target, file_name=source.name,
            location="official_root" if root_file else "test_results",
            office_kind="word", mode="replace_in_place" if root_file else "secured_copy",
            conflict=conflict, source_fingerprint=project_file_encryption_fingerprint(source),
            target_fingerprint=project_file_encryption_fingerprint(target) if conflict else None,
        )
    return LocalProjectFileEncryptionGateway(office or OfficeFiles()).encrypt(
        item=item, password="password", history_root=book.parent / "History" / "Encryption" / stamp / "Test results",
        overwrite=overwrite, source_book=book,
    )


@pytest.fixture
def folders(tmp_path):
    official = tmp_path / "official"
    (official / "Test results").mkdir(parents=True)
    book = tmp_path / "Source Book"
    book.mkdir()
    return official, book


@pytest.mark.parametrize("in_results", [False, True])
def test_verified_output_and_original_bytes_survive_office_editing_input(folders, in_results):
    official, book = folders
    folder = official / "Test results" if in_results else official
    source = folder / "report.docx"
    source.write_bytes(b"plain")

    def office_edits_its_input(working, output):
        assert not working.is_relative_to(official)
        assert not output.is_relative_to(official)
        working.write_bytes(b"changed Office metadata")

    target = run(source, book, office=OfficeFiles(on_encrypt=office_edits_its_input))
    expected = "report_Secured.docx" if in_results else "report.docx"
    assert target == folder / expected
    assert target.read_bytes() == b"encrypted|plain"
    archive = book / "Test results" if in_results else book
    assert (archive / source.name).read_bytes() == b"plain"
    assert set(archive.rglob("*.docx")) == {archive / source.name}
    assert [file for file in folder.iterdir() if file.is_file()] == [target]


def test_new_archive_versions_preserve_names_and_reuse_identical_bytes_across_batches(folders):
    official, book = folders
    source = official / "record.docx"
    versions = [b"first", b"second", b"third", b"second", b"first"]
    for index, content in enumerate(versions):
        source.write_bytes(content)
        os.utime(source, (1700000000 + index, 1700000000 + index))
        stamp = "20261201111111000000" if index <= 2 else "20261202111111000000"
        run(source, book, stamp=stamp)
        assert source.read_bytes() == b"encrypted|" + content
    assert (book / source.name).read_bytes() == b"first"
    archived = list(book.rglob("*.docx"))
    assert len(archived) == 3
    assert {path.name for path in archived} == {source.name}
    assert {path.read_bytes() for path in archived} == set(versions)


def test_existing_secured_target_requires_overwrite_then_moves_to_history(folders):
    official, book = folders
    folder = official / "Test results"
    source = folder / "record.docx"
    target = folder / "record_Secured.docx"
    source.write_bytes(b"new")
    target.write_bytes(b"old secured")
    with pytest.raises(RuntimeError):
        run(source, book)
    assert source.read_bytes() == b"new"
    assert target.read_bytes() == b"old secured"
    assert not list(book.iterdir())
    run(source, book, overwrite=True)
    assert not source.exists()
    assert target.read_bytes() == b"encrypted|new"
    assert (book / "Test results" / source.name).read_bytes() == b"new"
    history = list((book.parent / "History").rglob("*.docx"))
    assert len(history) == 1 and history[0].name == target.name
    assert history[0].read_bytes() == b"old secured"


@pytest.mark.parametrize("kind", ["office", "verification", "source_edit", "target_edit", "new_target"])
def test_failure_or_changed_file_during_office_preserves_current_files(folders, kind):
    official, book = folders
    folder = official / "Test results"
    source = folder / "record.docx"
    target = folder / "record_Secured.docx"
    source.write_bytes(b"plain")
    if kind != "new_target":
        target.write_bytes(b"old secured")

    def while_open(working, output):
        if kind == "office":
            raise RuntimeError("Office failed")
        if kind == "source_edit":
            source.write_bytes(b"manual edit")
        if kind in {"target_edit", "new_target"}:
            target.write_bytes(b"new target")

    def verify(path):
        if kind == "verification":
            raise ValueError("could not reopen with password")

    with pytest.raises((ValueError, RuntimeError)):
        run(source, book, overwrite=True, office=OfficeFiles(while_open, verify))
    assert source.read_bytes() == (b"manual edit" if kind == "source_edit" else b"plain")
    assert target.read_bytes() == (b"new target" if kind in {"target_edit", "new_target"} else b"old secured")
    assert not list(book.rglob("*.docx"))


def test_version_is_stored_under_its_own_batch_with_full_long_original_name(folders):
    official, book = folders
    prior_batch = book / "Versions" / "20261130000000000000"
    prior_batch.mkdir(parents=True)
    source = official / (("a" * 216) + ".docx")
    (book / source.name).write_bytes(b"previous")
    source.write_bytes(b"current")
    run(source, book)
    assert (book / "Versions" / "20261201090000000000" / source.name).read_bytes() == b"current"
    assert list(prior_batch.iterdir()) == []


def test_archive_created_during_publication_preserved_and_new_original_versioned(folders, monkeypatch):
    official, book = folders
    source = official / "record.docx"
    source.write_bytes(b"plain")
    real_rename = os.rename

    def simultaneous_archive(src, dst):
        if dst == book / source.name:
            dst.write_bytes(b"concurrent archived content")
        return real_rename(src, dst)

    if os.name != "nt":
        pytest.skip("Fault injection at the Windows atomic rename boundary")
    monkeypatch.setattr(os, "rename", simultaneous_archive)
    run(source, book)
    assert (book / source.name).read_bytes() == b"concurrent archived content"
    assert [p.read_bytes() for p in (book / "Versions").rglob(source.name)] == [b"plain"]


@pytest.mark.parametrize("occupied", [False, True])
def test_failed_final_publish_restores_or_retains_each_original_without_overwrite(folders, monkeypatch, occupied):
    official, book = folders
    folder = official / "Test results"
    source = folder / "record.docx"
    target = folder / "record_Secured.docx"
    source.write_bytes(b"plain")
    target.write_bytes(b"previous")
    real_rename = os.rename

    def failed_publish(src, dst):
        if dst == target and src.parent.is_relative_to(book):
            if occupied:
                target.write_bytes(b"new independent output")
            raise PermissionError("publish interrupted")
        return real_rename(src, dst)

    if os.name != "nt":
        pytest.skip("Fault injection at the Windows atomic rename boundary")
    monkeypatch.setattr(os, "rename", failed_publish)
    with pytest.raises((OSError, RuntimeError)):
        run(source, book, overwrite=True)
    assert source.read_bytes() == b"plain"
    assert target.read_bytes() == (b"new independent output" if occupied else b"previous")
    older = list((book.parent / "History").rglob(target.name))
    assert [p.read_bytes() for p in older] == ([b"previous"] if occupied else [])
    assert (book / "Test results" / source.name).read_bytes() == b"plain"


def test_unrestorable_root_original_remains_recoverable_with_its_full_name(folders, monkeypatch):
    official, book = folders
    source = official / "report.docx"
    source.write_bytes(b"plain")
    real_rename = os.rename

    def simultaneous_user_file(src, dst):
        if dst == source and not source.exists():
            source.write_bytes(b"new manual edit")
        return real_rename(src, dst)

    if os.name != "nt":
        pytest.skip("Fault injection at the Windows atomic rename boundary")
    monkeypatch.setattr(os, "rename", simultaneous_user_file)
    with pytest.raises(RuntimeError):
        run(source, book)
    assert source.read_bytes() == b"new manual edit"
    assert (book / source.name).read_bytes() == b"plain"
    held = [f for f in book.rglob(source.name) if f != book / source.name]
    assert len(held) == 1 and held[0].read_bytes() == b"plain"


def test_redirected_archive_rejected_and_external_files_untouched(folders):
    official, book = folders
    folder = official / "Test results"
    source = folder / "record.docx"
    source.write_bytes(b"plain")
    elsewhere = book.parent / "unrelated"
    elsewhere.mkdir()
    archive = book / "Test results"
    try:
        archive.symlink_to(elsewhere, target_is_directory=True)
    except OSError:
        if os.name != "nt":
            raise
        import _winapi
        _winapi.CreateJunction(str(elsewhere), str(archive))
    try:
        with pytest.raises((ValueError, RuntimeError)):
            run(source, book)
        assert source.read_bytes() == b"plain"
        assert not (folder / "record_Secured.docx").exists()
        assert list(elsewhere.iterdir()) == []
    finally:
        if archive.is_symlink():
            archive.unlink()
        else:
            archive.rmdir()


@pytest.mark.skipif(os.name != "nt", reason="The native rename interruption boundary is Windows-specific.")
@pytest.mark.parametrize("overwrite", [False, True])
def test_interruption_after_claim_has_complete_permanent_source_book_copy(folders, overwrite):
    import subprocess
    import sys

    official, book = folders
    folder = official / "Test results" if overwrite else official
    source = folder / "report.docx"
    target = folder / "report_Secured.docx" if overwrite else source
    if overwrite:
        target.write_bytes(b"previous secured output")
    source.write_bytes(b"plain until confirmed")
    script = """
import os, runpy, sys
from pathlib import Path
run = runpy.run_path(sys.argv[1])['run']
source, book, target = map(Path, sys.argv[2:])
rename = os.rename
def stop_after_claim(src, dst):
    rename(src, dst)
    if src == target:
        os._exit(71)
os.rename = stop_after_claim
run(source, book, overwrite=source != target)
"""
    result = subprocess.run([sys.executable, "-c", script, __file__, str(source), str(book), str(target)],
                            cwd=Path(__file__).resolve().parents[2], timeout=30)
    assert result.returncode == 71
    archive = (book / "Test results" if overwrite else book) / source.name
    assert archive.read_bytes() == b"plain until confirmed"
    checker = LocalProjectFileEncryptionGateway(OfficeFiles())
    blockers = checker.recovery_blockers(source_book=book, official=official)
    assert len(blockers) == 1
    assert archive.relative_to(book.parent).as_posix() in blockers[0]
    assert source.relative_to(book.parent).as_posix() in blockers[0]
    if overwrite:
        backup = next((book.parent / "History").rglob(target.name))
        assert backup.relative_to(book.parent).as_posix() in blockers[0]
        assert target.relative_to(book.parent).as_posix() in blockers[0]
    assert "Copy" in blockers[0] and "outside Source Book" in blockers[0]
    assert not source.exists()
    assert checker.recovery_blockers(source_book=book, official=official) == blockers
    from types import SimpleNamespace
    from backend.application.project_file_encryption_service import ProjectFileEncryptionService
    record = SimpleNamespace(project_id="project", workspace_id="workspace", dl_number="DL-2026-12-001",
                             local_workspace_path=book.parent, source_book_path=book, official_folder_path=official)
    service = ProjectFileEncryptionService(
        workspace_repository=SimpleNamespace(get_by_project=lambda project_id: record),
        gateway=checker, is_encrypted=OfficeFiles().is_encrypted, verify_registration=lambda *_: None,
    )
    preview = service.preview("project")
    assert preview.status == "blocked" and preview.blockers == blockers
    assert not source.exists() and not target.exists()
    import shutil
    shutil.copyfile(archive, source)
    if overwrite:
        shutil.copyfile(backup, target)
    transaction = next(book.glob(".connlab-encryption-*"))
    transaction.rename(book.parent / "recovered transaction")
    assert service.preview("project").status == ("conflict" if overwrite else "ready")




@pytest.mark.skipif(os.name != "nt", reason="Windows read-only attribute protects deletion.")
def test_read_only_original_does_not_produce_a_partially_committed_failure(folders):
    import stat

    official, book = folders
    source = official / "report.docx"
    source.write_bytes(b"read only")
    source.chmod(stat.S_IREAD)
    try:
        with pytest.raises(PermissionError):
            run(source, book)
        assert source.read_bytes() == b"read only"
        assert list(book.iterdir()) == []
    finally:
        source.chmod(stat.S_IWRITE)

def test_untrusted_receipt_cannot_choose_a_recovery_path(folders):
    import json

    official, book = folders
    stage = book / ".connlab-encryption-interrupted"
    stage.mkdir()
    receipt = stage / "recovery.json"
    receipt.write_text(json.dumps({"location": "official_root", "file_name": "../unsafe"}), encoding="utf-8")
    checker = LocalProjectFileEncryptionGateway(OfficeFiles())
    messages = checker.recovery_blockers(source_book=book, official=official)
    assert len(messages) == 1 and "cannot verify" in messages[0].lower()
    assert "../unsafe" not in messages[0] and str(book) not in messages[0]
    assert receipt.is_file()

@pytest.mark.skipif(os.name != "nt", reason="Inject a simultaneous user save at native rename.")
def test_reappeared_result_source_is_preserved_and_reported_after_publish(folders, monkeypatch):
    official, book = folders
    folder = official / "Test results"
    source = folder / "A1 原始记录.docx"
    target = folder / "A1 原始记录_Secured.docx"
    source.write_bytes(b"approved")
    real_rename = os.rename

    def resave(src, dst):
        if dst == target:
            source.write_bytes(b"new manual work")
        return real_rename(src, dst)

    monkeypatch.setattr(os, "rename", resave)
    with pytest.raises(RuntimeError):
        run(source, book)
    assert source.read_bytes() == b"new manual work"
    assert target.read_bytes() == b"encrypted|approved"
    message, = LocalProjectFileEncryptionGateway(OfficeFiles()).recovery_blockers(source_book=book, official=official)
    assert source.relative_to(book.parent).as_posix() in message
    assert "public sync" in message

def test_interrupted_office_working_copies_are_visible_in_recovery_without_mutation(folders):
    import subprocess
    import sys

    official, book = folders
    source = official / "report.docx"
    source.write_bytes(b"intact")
    script = """
import os, runpy, sys
from pathlib import Path
test = runpy.run_path(sys.argv[1])
office = test["OfficeFiles"](on_encrypt=lambda *_: os._exit(73))
test["run"](Path(sys.argv[2]), Path(sys.argv[3]), office=office)
"""
    result = subprocess.run([sys.executable, "-c", script, __file__, str(source), str(book)],
                            cwd=Path(__file__).resolve().parents[2], timeout=30)
    assert result.returncode == 73
    stage, = book.iterdir()
    staged = {f.name: f.read_bytes() for f in stage.iterdir()}
    message, = LocalProjectFileEncryptionGateway(OfficeFiles()).recovery_blockers(source_book=book, official=official)
    assert stage.relative_to(book.parent).as_posix() in message and "History/Encryption" in message
    assert source.read_bytes() == b"intact"
    assert {f.name: f.read_bytes() for f in stage.iterdir()} == staged
