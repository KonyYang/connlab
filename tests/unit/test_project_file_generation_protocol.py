from pathlib import Path
from types import SimpleNamespace
import os

import pytest

from backend.infrastructure.files.project_file_generation_journal import ProjectFileGenerationJournal
from backend.infrastructure.files.recoverable_project_file_publisher import RecoverableProjectFilePublisher


def operation(journal):
    state = journal.create("p1", "request-1", "signature", "workspace", [])
    return state


def test_replacement_retains_verified_history_and_never_overwrites_new_target(tmp_path):
    journal = ProjectFileGenerationJournal(tmp_path / "journal")
    state = operation(journal)
    stage = tmp_path / "stage.xlsx"
    target = tmp_path / "work" / "form.xlsx"
    history = tmp_path / "History" / "Files" / "form.xlsx"
    target.parent.mkdir()
    stage.write_bytes(b"new workbook")
    target.write_bytes(b"operator workbook")
    publisher = RecoverableProjectFilePublisher(journal, state)
    effect = publisher.prepare(stage, target, history)
    publisher.publish(effect)
    assert target.read_bytes() == b"new workbook"
    assert history.read_bytes() == b"operator workbook"
    assert effect["phase"] == "published"
    target.unlink()
    target.write_bytes(b"manual replacement")
    with pytest.raises(ValueError, match="changed|reappeared"):
        publisher.publish(effect)
    assert target.read_bytes() == b"manual replacement"
    assert history.read_bytes() == b"operator workbook"


def test_new_file_publication_refuses_target_that_appeared_after_preview(tmp_path):
    journal = ProjectFileGenerationJournal(tmp_path / "journal")
    state = operation(journal)
    stage, target = tmp_path / "stage", tmp_path / "target"
    stage.write_bytes(b"generated")
    publisher = RecoverableProjectFilePublisher(journal, state)
    effect = publisher.prepare(stage, target, None)
    target.write_bytes(b"manual")
    with pytest.raises(ValueError, match="changed|reappeared"):
        publisher.publish(effect)
    assert target.read_bytes() == b"manual"


@pytest.mark.parametrize("with_previous", [True, False])
def test_failed_form_verification_can_resume_after_unlink(tmp_path, monkeypatch, with_previous):
    from backend.infrastructure.files import recoverable_project_file_publisher as files
    journal = ProjectFileGenerationJournal(tmp_path / "journal")
    state = operation(journal)
    stage, target = tmp_path / "stage.docx", tmp_path / "form.docx"
    backup = tmp_path / "History" / "form.docx" if with_previous else None
    stage.write_bytes(b"new")
    if with_previous:
        target.write_bytes(b"old")
    publisher = RecoverableProjectFilePublisher(journal, state)
    effect = publisher.prepare(stage, target, backup)
    state["effects"]["application_form"] = effect
    publisher.publish(effect)
    effect["application_verification"] = "rollback_pending"
    real_remove = files._remove_overwrite_original

    def stop_after_remove(*args):
        real_remove(*args)
        raise SystemExit("simulated process loss")

    monkeypatch.setattr(files, "_remove_overwrite_original", stop_after_remove)
    with pytest.raises(SystemExit):
        publisher.rollback_application_publication(effect)
    monkeypatch.setattr(files, "_remove_overwrite_original", real_remove)
    publisher.rollback_application_publication(effect)
    publisher.rollback_application_publication(effect)
    if with_previous:
        assert target.read_bytes() == backup.read_bytes() == b"old"
        target.write_bytes(b"later edit")
        assert backup.read_bytes() == b"old"
    else:
        assert not target.exists()


def test_failed_form_verification_protects_concurrent_edit(tmp_path):
    journal = ProjectFileGenerationJournal(tmp_path / "journal")
    state = operation(journal)
    stage, target, backup = tmp_path / "stage.docx", tmp_path / "target.docx", tmp_path / "History" / "form.docx"
    stage.write_bytes(b"new")
    target.write_bytes(b"old")
    publisher = RecoverableProjectFilePublisher(journal, state)
    effect = publisher.prepare(stage, target, backup)
    state["effects"]["application_form"] = effect
    publisher.publish(effect)
    effect["application_verification"] = "rollback_pending"
    target.write_bytes(b"manual edit")
    with pytest.raises(ValueError, match="changed"):
        publisher.rollback_application_publication(effect)
    assert target.read_bytes() == b"manual edit"
    assert backup.read_bytes() == b"old"


@pytest.mark.skipif(os.name != "nt", reason="NTFS alternate streams")
def test_restoring_application_form_preserves_native_file_streams(tmp_path):
    journal = ProjectFileGenerationJournal(tmp_path / "journal")
    state = operation(journal)
    stage, target, backup = tmp_path / "stage.docx", tmp_path / "target.docx", tmp_path / "History" / "form.docx"
    stage.write_bytes(b"new")
    target.write_bytes(b"old")
    Path(str(target) + ":ConnLabTestMetadata").write_bytes(b"original metadata")
    publisher = RecoverableProjectFilePublisher(journal, state)
    effect = publisher.prepare(stage, target, backup)
    state["effects"]["application_form"] = effect
    publisher.publish(effect)
    effect["application_verification"] = "rollback_pending"
    publisher.rollback_application_publication(effect)
    assert Path(str(target) + ":ConnLabTestMetadata").read_bytes() == b"original metadata"
    assert Path(str(backup) + ":ConnLabTestMetadata").read_bytes() == b"original metadata"


def _queued_form_replacement(tmp_path, monkeypatch, matches):
    from backend.application.project_application_form_write_back_service import ProjectApplicationFormFieldsError
    from backend.application.project_file_generation_types import StagedApplicationForm
    from tests.unit.test_project_file_generation_service import build

    service, components, queue = build(tmp_path)
    generate = components.generate
    target = tmp_path / "official" / "application_form.xlsx"
    target.write_bytes(b"old")
    rows = [{"field": field, "confirmed_value": value, "saved_value": value} for field, value in (
        ("Lab Performing the Tests", "Dongguan"), ("Lab Personnel Assigned", "Tester"),
        ("Date Lab Received Samples", "2026-12-16"), ("Estimated Completion Date", None),
        ("Condition of Samples when Received", None),
    )]

    def stage(*args):
        path = generate(*args)
        return StagedApplicationForm(path, (), {"updated": 1, "unchanged": 2, "needs_review": 0}, (),
                                     {"section2": rows}, service.files.hash(path), {"received_date": "2026-12-16"})

    def read(path, expected):
        assert path == target and expected["received_date"] == "2026-12-16"
        if not matches:
            raise ProjectApplicationFormFieldsError("Incorrect date", [{"field": "Date Lab Received Samples"}],
                                                   details={"section2": []})
        return rows

    monkeypatch.setattr(components, "generate", stage)
    components.application = SimpleNamespace(verify_published_lab_fields=read)
    choice = next(i for i in service.preview("p1")["items"] if i["key"] == "application_form")
    operation = service.start("p1", {"request_id": "r", "workspace_token": "trusted", "items": [
        {"key": "application_form", "source_token": choice["source_token"], "action": "overwrite"}]})
    return service, components, queue, operation["operation_id"], target


@pytest.mark.parametrize("matches", [True, False])
def test_final_journal_flush_error_never_republishes_completed_or_rolled_back_form(tmp_path, monkeypatch, matches):
    service, components, queue, operation_id, target = _queued_form_replacement(tmp_path, monkeypatch, matches)
    save = service.journal.save
    expected_status = "completed" if matches else "failed"

    def fail_final_save_once(state):
        if state["items"][0]["status"] == expected_status:
            monkeypatch.setattr(service.journal, "save", save)
            raise OSError("one-time journal write failure")
        save(state)

    monkeypatch.setattr(service.journal, "save", fail_final_save_once)
    run, args = queue.pop()
    run(*args)
    assert service.read("p1", operation_id)["status"] == "interrupted"
    service.resume("p1", operation_id)
    run, args = queue.pop()
    run(*args)
    after = service.read("p1", operation_id)
    assert after["status"] == "completed" and after["items"][0]["status"] == expected_status
    assert target.read_bytes() == (b"application_form" if matches else b"old")
    assert components.records == (["application_form"] if matches else [])
    assert components.calls == ["application_form"]


@pytest.mark.parametrize("registered,has_confirmation", [(False, True), (True, True), (True, False)])
def test_interrupted_legacy_form_respects_confirmation_and_existing_registration(
    tmp_path, monkeypatch, registered, has_confirmation,
):
    service, components, queue, operation_id, target = _queued_form_replacement(tmp_path, monkeypatch, False)
    publish = service.files.publish

    def interrupt_after_publication(*args):
        publish(*args)
        raise SystemExit("older process stopped")

    monkeypatch.setattr(service.files, "publish", interrupt_after_publication)
    run, args = queue.pop()
    with pytest.raises(SystemExit):
        run(*args)
    state = service.journal.read("p1")
    del state["effects"]["application_form"]["confirmed_lab_fields"]
    if not has_confirmation:
        state["items"][0].pop("application_details")
    service.journal.save(state)
    components.registered_output_id = lambda *_: "previously-committed" if registered else None
    monkeypatch.setattr(service.files, "publish", publish)
    service.resume("p1", operation_id)
    run, args = queue.pop()
    run(*args)
    result = service.read("p1", operation_id)
    assert result["status"] == "completed"
    item, = result["items"]
    assert item["status"] == "failed" and "application_backfill" not in item
    if not has_confirmation:
        assert item["application_details"]["section2"] == []
    assert target.read_bytes() == (b"application_form" if registered else b"old")
    assert components.records == []


def test_dedicated_journal_retains_request_identity_after_new_operation(tmp_path):
    journal = ProjectFileGenerationJournal(tmp_path)
    first = operation(journal)
    first["status"] = "completed"
    journal.save(first)
    journal.create("p1", "request-2", "signature-2", "workspace", [])
    assert journal.find_request("p1", "request-1")["operation_id"] == first["operation_id"]
    path = journal.project_path("p1") / "operation.json"
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="journal"):
        journal.read("p1")


def test_archive_move_race_retains_the_racing_file_and_refuses_publication(tmp_path, monkeypatch):
    import backend.infrastructure.files.recoverable_project_file_publisher as module
    journal = ProjectFileGenerationJournal(tmp_path / "journal")
    state = operation(journal)
    stage, target, backup = tmp_path / "stage", tmp_path / "target", tmp_path / "History" / "backup"
    stage.write_bytes(b"generated")
    target.write_bytes(b"reviewed")
    publisher = RecoverableProjectFilePublisher(journal, state)
    effect = publisher.prepare(stage, target, backup)
    real_move = module._move_without_replace

    def race(source, destination):
        source.unlink()
        source.write_bytes(b"colleague revision")
        real_move(source, destination)

    monkeypatch.setattr(module, "_move_without_replace", race)
    with pytest.raises(ValueError, match="backup changed"):
        publisher.publish(effect)
    assert backup.read_bytes() == b"colleague revision"
    assert stage.read_bytes() == b"generated"
    assert not target.exists()


def test_published_recovery_still_verifies_history_backup(tmp_path):
    journal = ProjectFileGenerationJournal(tmp_path / "journal")
    state = operation(journal)
    stage, target, backup = tmp_path / "stage", tmp_path / "target", tmp_path / "History" / "backup"
    stage.write_bytes(b"new")
    target.write_bytes(b"old")
    publisher = RecoverableProjectFilePublisher(journal, state)
    effect = publisher.prepare(stage, target, backup)
    publisher.publish(effect)
    backup.write_bytes(b"modified history")
    with pytest.raises(ValueError, match="backup changed"):
        publisher.publish(effect)
    assert target.read_bytes() == b"new"


def test_same_bytes_replaced_inode_does_not_satisfy_replacement_review(tmp_path):
    from backend.infrastructure.files.recoverable_output_publisher import file_identity, file_hash
    journal = ProjectFileGenerationJournal(tmp_path / "journal")
    state = operation(journal)
    stage, target, backup = tmp_path / "stage", tmp_path / "target", tmp_path / "backup"
    stage.write_bytes(b"new")
    target.write_bytes(b"old")
    reviewed_identity, reviewed_hash = file_identity(target), file_hash(target)
    target.rename(tmp_path / "retained-old")
    target.write_bytes(b"old")
    with pytest.raises(ValueError, match="identity|changed"):
        RecoverableProjectFilePublisher(journal, state).prepare(stage, target, backup,
            expected_prior=reviewed_hash, expected_identity=reviewed_identity)
    assert target.read_bytes() == b"old"


@pytest.mark.parametrize("replaced", ["stage", "target", "history"])
def test_parent_directory_replacement_stops_publication_without_touching_files(tmp_path, replaced):
    journal = ProjectFileGenerationJournal(tmp_path / "journal")
    state = operation(journal)
    for name in ("stage", "target", "history"):
        (tmp_path / name).mkdir()
    stage, target, backup = tmp_path / "stage" / "new", tmp_path / "target" / "old", tmp_path / "history" / "backup"
    stage.write_bytes(b"new")
    target.write_bytes(b"old")
    publisher = RecoverableProjectFilePublisher(journal, state)
    effect = publisher.prepare(stage, target, backup)
    directory = tmp_path / replaced
    retained = tmp_path / (replaced + "-retained")
    directory.rename(retained)
    directory.mkdir()
    with pytest.raises((ValueError, OSError)):
        publisher.publish(effect)
    if replaced == "stage":
        assert (retained / "new").read_bytes() == b"new"
    elif replaced == "target":
        assert (retained / "old").read_bytes() == b"old"
    else:
        assert target.read_bytes() == b"old"
    assert not backup.exists()


def test_recovery_flushes_verified_history_before_publishing_replacement(tmp_path, monkeypatch):
    import backend.infrastructure.files.recoverable_project_file_publisher as module
    journal = ProjectFileGenerationJournal(tmp_path / "journal")
    state = operation(journal)
    stage, target, backup = tmp_path / "stage", tmp_path / "target", tmp_path / "History" / "backup"
    stage.write_bytes(b"new")
    target.write_bytes(b"old")
    publisher = RecoverableProjectFilePublisher(journal, state)
    effect = publisher.prepare(stage, target, backup)
    real_sync = module.sync_file
    def lose_process(path):
        if Path(path) == backup:
            raise SystemExit("process lost after archive move before flush")
        real_sync(path)
    monkeypatch.setattr(module, "sync_file", lose_process)
    with pytest.raises(SystemExit):
        publisher.publish(effect)
    assert backup.read_bytes() == b"old"
    assert not target.exists()
    flushed = []
    def sync(path):
        flushed.append(Path(path))
        real_sync(path)
    monkeypatch.setattr(module, "sync_file", sync)
    publisher.publish(effect)
    assert flushed.index(backup) < flushed.index(target)
    assert target.read_bytes() == b"new"
