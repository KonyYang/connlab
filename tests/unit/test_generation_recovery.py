"""Durable publication is exercised only against temporary fixtures."""

import os
from pathlib import Path

import pytest

from backend.infrastructure.files.generation_journal import GenerationJournal
from backend.infrastructure.files.recoverable_output_publisher import (
    RecoverableOutputPublisher,
    file_hash,
    file_identity,
)


class PowerLoss(BaseException):
    pass


def test_publication_recovers_file_before_record_without_rewriting(tmp_path):
    journal = GenerationJournal(tmp_path / "jobs")
    state = journal.create("project", None, "inputs")
    source = tmp_path / "source.docx"
    source.write_bytes(b"complete document")
    target = tmp_path / "final.docx"
    publisher = RecoverableOutputPublisher(journal, state, "forms")
    publisher.publish_file("form", source, target, None, {"kind": "form"})
    before = target.stat().st_mtime_ns
    reloaded = journal.read("project")
    recovered = RecoverableOutputPublisher(GenerationJournal(tmp_path / "jobs"), reloaded, "forms")
    records = []
    recovered.recover_files(records.append)
    assert target.read_bytes() == b"complete document"
    assert target.stat().st_mtime_ns == before
    assert records == [{"kind": "form"}]
    assert not list(tmp_path.glob(".connlab-*.docx"))


@pytest.mark.parametrize("prior_exists", [False, True])
def test_recovery_retires_uninstalled_legacy_word_before_generating_printable_form(tmp_path, prior_exists):
    journal = GenerationJournal(tmp_path / "jobs")
    state = journal.create("project", None, "inputs")
    target = tmp_path / "Test Record.docx"
    if prior_exists:
        target.write_bytes(b"engineer original")
    staged = tmp_path / "old-candidate.docx"
    staged.write_bytes(b"legacy measured results")
    effect_key = "test_record:test_record"
    legacy = _test_record_effect(staged, target)
    state["effects"][effect_key] = legacy
    journal.save(state)
    publisher = RecoverableOutputPublisher(journal, journal.read("project"), "test_record")
    records = []

    publisher.recover_files(records.append)

    retired = journal.read("project")
    assert effect_key not in retired["effects"]
    assert retired["retired_test_record_stages"] == [legacy]
    assert staged.read_bytes() == b"legacy measured results"
    assert records == []
    if prior_exists:
        assert target.read_bytes() == b"engineer original"
        assert file_identity(target) == legacy["prior_identity"]
    else:
        assert not target.exists()
        source = tmp_path / "printable.docx"
        source.write_bytes(b"blank printable Test Record")
        publisher = RecoverableOutputPublisher(journal, retired, "test_record")
        publisher.publish_file("test_record", source, target, None, test_record_plan_only=True)
        assert target.read_bytes() == b"blank printable Test Record"
        assert journal.read("project")["effects"][effect_key]["test_record_plan_only"] is True
        assert journal.read("project")["retired_test_record_stages"] == [legacy]


def test_recovery_reconciles_already_installed_legacy_word_without_rewriting(tmp_path):
    journal = GenerationJournal(tmp_path / "jobs")
    state = journal.create("project", None, "inputs")
    stage, target = tmp_path / "old-candidate.docx", tmp_path / "Test Record.docx"
    stage.write_bytes(b"legacy measured results")
    effect_key = "test_record:test_record"
    state["effects"][effect_key] = _test_record_effect(stage, target)
    os.link(stage, target)
    previous_identity = file_identity(target)
    previous_mtime = target.stat().st_mtime_ns
    journal.save(state)

    publisher = RecoverableOutputPublisher(journal, journal.read("project"), "test_record")
    publisher.recover_files(lambda record: None)

    assert target.read_bytes() == b"legacy measured results"
    assert file_identity(target) == previous_identity
    assert target.stat().st_mtime_ns == previous_mtime
    assert not stage.exists()
    recovered = journal.read("project")
    assert effect_key in recovered["effects"]
    assert "retired_test_record_stages" not in recovered


def test_recovery_rejects_missing_completed_legacy_word_even_if_stage_survived(tmp_path):
    journal = GenerationJournal(tmp_path / "jobs")
    state = journal.create("project", None, "inputs")
    stage, target = tmp_path / "old-candidate.docx", tmp_path / "Test Record.docx"
    stage.write_bytes(b"legacy measured results")
    state["effects"]["test_record:test_record"] = _test_record_effect(stage, target)
    state["completed_steps"].append("test_record")
    journal.save(state)
    publisher = RecoverableOutputPublisher(journal, journal.read("project"), "test_record")

    with pytest.raises(ValueError, match="completed generation target changed"):
        publisher.verify_completed_files()
    with pytest.raises(ValueError, match="completed Test Record target changed"):
        publisher.recover_files(lambda record: None)

    assert not target.exists()
    assert stage.read_bytes() == b"legacy measured results"
    assert "retired_test_record_stages" not in journal.read("project")


def _test_record_effect(staged, target):
    return {
        "type": "file",
        "step": "test_record",
        "target": str(target),
        "stage": str(staged),
        "prior": file_hash(target),
        "sha": file_hash(staged),
        "prior_identity": file_identity(target) if target.exists() else None,
        "identity": file_identity(staged),
        "record": None,
        "preparing": False,
    }


def test_recovery_refuses_foreign_target_and_damaged_journal(tmp_path):
    journal = GenerationJournal(tmp_path / "jobs")
    state = journal.create("project", None, "inputs")
    source = tmp_path / "source"
    source.write_bytes(b"ours")
    target = tmp_path / "final"
    publisher = RecoverableOutputPublisher(journal, state, "forms")
    publisher.publish_file("form", source, target, None)
    target.write_bytes(b"foreign edit")
    with pytest.raises(ValueError, match="changed"):
        publisher.recover_files(lambda _: None)
    assert target.read_bytes() == b"foreign edit"
    (journal.project_path("project") / "operation.json").write_text("{broken", encoding="utf-8")
    with pytest.raises(ValueError, match="damaged"):
        GenerationJournal(tmp_path / "jobs").read("project")


def test_project_lock_is_shared_between_instances_and_released(tmp_path):
    first, second = GenerationJournal(tmp_path), GenerationJournal(tmp_path)
    with first.lock("p"):
        with pytest.raises(ValueError, match="already running"):
            with second.lock("p"):
                pass
    with second.lock("p"):
        assert second.read("p") is None


def test_matching_bytes_without_owned_file_identity_are_not_claimed(tmp_path):
    journal = GenerationJournal(tmp_path / "jobs")
    state = journal.create("p", None, "inputs")
    source, target = tmp_path / "source", tmp_path / "target"
    source.write_bytes(b"same bytes")
    publisher = RecoverableOutputPublisher(journal, state, "forms")
    publisher.publish_file("form", source, target, None)
    foreign = tmp_path / "foreign"
    foreign.write_bytes(b"same bytes")
    foreign.replace(target)
    with pytest.raises(ValueError, match="changed"):
        publisher.recover_files(lambda _: None)
    assert target.read_bytes() == b"same bytes"
