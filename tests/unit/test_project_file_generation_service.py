from dataclasses import replace
from pathlib import Path

import pytest

from backend.application.project_application_form_write_back_service import ProjectApplicationFormFieldsError
from backend.application.project_file_generation_service import ProjectFileGenerationService
from backend.application.project_file_generation_types import ProjectFileSource, FILE_DEFINITIONS, ProjectFileTargetLockedError
from backend.infrastructure.files.generation_journal import GenerationJournal
from backend.infrastructure.files.project_file_generation_journal import ProjectFileGenerationJournal
from backend.infrastructure.files.recoverable_project_file_publisher import ProjectFilePublicationGateway


class Components:
    def __init__(self, root):
        self.root = root
        self.calls = []
        self.records = []
        (root / "official").mkdir()

    def workspace(self, project_id):
        return {"token": "trusted", "official": str(self.root / "official"),
                "local": str(self.root), "stage_parent": str(self.root / "stage")}

    def source(self, project_id, key):
        label, kind = next((label, kind) for value, label, kind in FILE_DEFINITIONS if value == key)
        ready = key != "fee_form"
        return ProjectFileSource(key, label, self.root / "official" / (key + ".xlsx"),
                                 key + "-v1" if ready else None, kind,
                                 "ready" if ready else "blocked", "Ready" if ready else "Confirm Fee")

    def generate(self, project_id, key, stage_dir, target_name, **_):
        self.calls.append(key)
        result = stage_dir / target_name
        result.write_bytes(key.encode())
        return result

    def register(self, state, item, effect):
        self.records.append(item["key"])
        return "record-" + item["key"]

    def registration(self, project_id, key):
        return {"output_kind": key, "adapter_token": self.source(project_id, key).source_token}


def build(tmp_path):
    components = Components(tmp_path)
    journal = ProjectFileGenerationJournal(tmp_path / "journal")
    queue = []
    service = ProjectFileGenerationService(journal=journal,
        shared=GenerationJournal(tmp_path / "shared"), components=lambda: components,
        submit=lambda fn, *args: queue.append((fn, args)), check_other_writes=lambda _: None,
        files=ProjectFilePublicationGateway())
    return service, components, queue


def test_independent_readiness_partial_failure_and_idempotent_replay(tmp_path):
    service, components, queue = build(tmp_path)
    preview = service.preview("p1")
    request = {"request_id": "request-1", "workspace_token": preview["workspace_token"],
               "items": [{"key": item["key"], "source_token": item["source_token"], "action": item["default_action"]}
                         for item in preview["items"]]}
    first = service.start("p1", request)
    assert first["status"] == "queued"
    fn, args = queue.pop()
    fn(*args)
    result = service.read("p1", first["operation_id"])
    assert result["status"] == "completed"
    assert result["outcome"] == "partial"
    assert len(components.calls) == 7
    assert next(item for item in result["items"] if item["key"] == "fee_form")["status"] == "needs_input"
    assert service.start("p1", request)["operation_id"] == first["operation_id"]
    assert queue == []
    assert set(components.records) == {"application_form", "customer_feedback_form", "test_status"}
    changed = {**request, "items": request["items"][:-1]}
    with pytest.raises(ValueError, match="request"):
        service.start("p1", changed)


def test_existing_targets_default_skip_even_when_source_unavailable(tmp_path):
    service, components, queue = build(tmp_path)
    existing = tmp_path / "official" / "fee_form.xlsx"
    existing.write_bytes(b"manual")
    preview = service.preview("p1")
    item = next(item for item in preview["items"] if item["key"] == "fee_form")
    assert item["default_action"] == "skip"
    service.start("p1", {"request_id": "r", "workspace_token": preview["workspace_token"],
        "items": [{"key": "fee_form", "source_token": None, "action": "skip"}]})
    fn, args = queue.pop()
    fn(*args)
    assert existing.read_bytes() == b"manual"
    assert components.calls == []
    assert not (tmp_path / "History").exists()
    assert service.preview("p1")["backup_available"] is False


def test_missing_ordinary_output_can_be_rebuilt_without_output_registration(tmp_path):
    service, components, queue = build(tmp_path)
    target = tmp_path / "official" / "test_record.xlsx"

    def generate(request_id):
        preview = service.preview("p1")
        current = next(item for item in preview["items"] if item["key"] == "test_record")
        opened = service.start("p1", {
            "request_id": request_id, "workspace_token": preview["workspace_token"],
            "items": [{"key": current["key"], "source_token": current["source_token"],
                       "action": current["default_action"]}],
        })
        fn, args = queue.pop()
        fn(*args)
        item = service.read("p1", opened["operation_id"])["items"][0]
        assert item["status"] == "completed" and item["output_record_id"] is None

    generate("first")
    target.write_bytes(b"operator modifications")
    moved = target.with_name("operator record.xlsx")
    target.rename(moved)

    generate("again")

    assert target.read_bytes() == b"test_record"
    assert moved.read_bytes() == b"operator modifications"
    assert components.records == []


def test_published_but_unregistered_recovery_does_not_read_sources_or_regenerate(tmp_path):
    service, components, queue = build(tmp_path)
    preview = service.preview("p1")
    choice = next(item for item in preview["items"] if item["key"] == "test_status")
    operation = service.start("p1", {"request_id": "r", "workspace_token": "trusted", "items": [
        {"key": "test_status", "source_token": choice["source_token"], "action": "generate_missing"}]})
    original_register = components.register
    components.register = lambda *args: (_ for _ in ()).throw(RuntimeError("database unavailable"))
    fn, args = queue.pop()
    fn(*args)
    interrupted = service.read("p1", operation["operation_id"])
    assert interrupted["status"] == "interrupted"
    assert (tmp_path / "official" / "test_status.xlsx").read_bytes() == b"test_status"
    components.register = original_register
    components.source = lambda *args: (_ for _ in ()).throw(AssertionError("Recovery reread changing source"))
    service.resume("p1", operation["operation_id"])
    fn, args = queue.pop()
    fn(*args)
    result = service.read("p1", operation["operation_id"])
    assert result["status"] == "completed"
    assert components.calls == ["test_status"]
    assert components.records == ["test_status"]


def test_unknown_stage_after_process_loss_retains_fence(tmp_path):
    service, components, queue = build(tmp_path)
    preview = service.preview("p1")
    choice = next(item for item in preview["items"] if item["key"] == "test_status")
    operation = service.start("p1", {"request_id": "r", "workspace_token": "trusted", "items": [
        {"key": "test_status", "source_token": choice["source_token"], "action": "generate_missing"}]})
    state = service.journal.read("p1")
    stage = tmp_path / "unknown-stage"
    stage.mkdir()
    (stage / "unproven.xlsx").write_bytes(b"preserve")
    state["items"][0].update(stage=str(stage), stage_identity=None, status="generating")
    service.journal.save(state)
    fn, args = queue.pop()
    fn(*args)
    assert service.read("p1", operation["operation_id"])["status"] == "interrupted"
    assert (stage / "unproven.xlsx").read_bytes() == b"preserve"
    assert components.calls == []


def test_lost_worker_status_projects_interrupted_without_mutating_receipt(tmp_path):
    service, components, queue = build(tmp_path)
    preview = service.preview("p1")
    operation = service.start("p1", {"request_id": "r", "workspace_token": "trusted", "items": [
        {"key": "fee_form", "source_token": None, "action": "skip"}]})
    path = service.journal.project_path("p1") / "operation.json"
    before = path.read_bytes()
    service.owner = "new-process-owner"
    result = service.read("p1", operation["operation_id"])
    assert result["status"] == "interrupted"
    assert result["can_resume"]
    assert path.read_bytes() == before


def test_completed_request_replay_after_next_batch_returns_its_own_history(tmp_path):
    service, components, queue = build(tmp_path)
    request = {"request_id": "first", "workspace_token": "trusted", "items": [
        {"key": "test_status", "source_token": None, "action": "skip"}]}
    first = service.start("p1", request)
    fn, args = queue.pop()
    fn(*args)
    second = service.start("p1", {**request, "request_id": "second"})
    assert second["operation_id"] != first["operation_id"]
    replay = service.start("p1", request)
    assert replay["operation_id"] == first["operation_id"]
    assert replay["status"] == "completed"
    assert len(queue) == 1


def test_generator_failure_does_not_block_independent_selected_file(tmp_path):
    service, components, queue = build(tmp_path)
    original = components.generate
    def generate(project_id, key, stage, name):
        if key == "test_record":
            raise OSError("Template unavailable")
        return original(project_id, key, stage, name)
    components.generate = generate
    preview = service.preview("p1")
    choices = [{"key": item["key"], "source_token": item["source_token"], "action": "generate_missing"}
               for item in preview["items"] if item["key"] in {"test_record", "test_status"}]
    operation = service.start("p1", {"request_id": "r", "workspace_token": "trusted", "items": choices})
    fn, args = queue.pop()
    fn(*args)
    result = service.read("p1", operation["operation_id"])
    assert result["status"] == "completed"
    assert result["summary"] == {"generated": 1, "replaced": 0, "skipped": 0, "needs_input": 0, "failed": 1}
    assert components.calls == ["test_status"]


def test_locked_target_effect_stays_pending_while_independent_file_completes(tmp_path):
    from backend.application.project_file_generation_guard import require_project_file_generation_clear
    service, components, queue = build(tmp_path)
    original = service.files.publish
    def publish(journal, state, effect, verify, **options):
        if effect["target"].endswith("test_record.xlsx"):
            raise ProjectFileTargetLockedError("Target is open in Word")
        return original(journal, state, effect, verify, **options)
    service.files.publish = publish
    preview = service.preview("p1")
    choices = [{"key": item["key"], "source_token": item["source_token"], "action": "generate_missing"}
               for item in preview["items"] if item["key"] in {"test_record", "test_status"}]
    operation = service.start("p1", {"request_id": "r", "workspace_token": "trusted", "items": choices})
    fn, args = queue.pop()
    fn(*args)
    result = service.read("p1", operation["operation_id"])
    assert result["status"] == "interrupted"
    assert result["summary"]["generated"] == 1
    assert components.records == ["test_status"]
    with pytest.raises(ValueError, match="unfinished"):
        require_project_file_generation_clear(service.journal, "p1")


def test_resuming_outdated_record_restores_archived_original_and_retains_old_candidate(tmp_path, monkeypatch):
    from backend.infrastructure.files import recoverable_project_file_publisher as publisher

    service, components, queue = build(tmp_path)
    target = tmp_path / "official" / "cr_record.xlsx"
    target.write_bytes(b"engineer measurement workbook")
    preview = service.preview("p1")
    item = next(item for item in preview["items"] if item["key"] == "cr_record")
    operation = service.start("p1", {"request_id": "expired-record", "workspace_token": "trusted", "items": [
        {"key": "cr_record", "source_token": item["source_token"], "action": "replace_with_backup"}]})
    link = publisher.os.link

    def lost_worker(source, destination, *args, **kwargs):
        if destination == target:
            raise SystemExit("crash after archive")
        return link(source, destination, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(publisher.os, "link", lost_worker)
        run, args = queue.pop()
        with pytest.raises(SystemExit, match="after archive"):
            run(*args)
    effect = service.journal.read("p1")["effects"]["cr_record"]
    assert not target.exists() and Path(effect["backup"]).read_bytes() == b"engineer measurement workbook"

    source = components.source
    components.source = lambda project, key: replace(source(project, key), source_token="current-plan")
    service.resume("p1", operation["operation_id"])
    run, args = queue.pop()
    run(*args)
    item = service.read("p1", operation["operation_id"])["items"][0]
    assert item["status"] == "failed" and "previous file was restored" in item["message"]
    assert target.read_bytes() == Path(effect["backup"]).read_bytes() == b"engineer measurement workbook"
    assert Path(effect["stage"]).read_bytes() == b"cr_record"
    assert components.calls == ["cr_record"]


def test_generator_returning_unowned_file_retains_unsafe_operation(tmp_path):
    service, components, queue = build(tmp_path)
    outside = tmp_path / "unexpected.xlsx"
    def generate(*args):
        outside.write_bytes(b"unproven output")
        return outside
    components.generate = generate
    preview = service.preview("p1")
    item = next(item for item in preview["items"] if item["key"] == "test_status")
    operation = service.start("p1", {"request_id": "r", "workspace_token": "trusted", "items": [
        {"key": "test_status", "source_token": item["source_token"], "action": "generate_missing"}]})
    fn, args = queue.pop()
    fn(*args)
    assert service.read("p1", operation["operation_id"])["status"] == "interrupted"
    assert service.journal.read("p1")["items"][0]["unverified_generated_path"] == str(outside)
    assert outside.read_bytes() == b"unproven output"


def test_two_selected_kinds_cannot_share_the_same_publication_target(tmp_path):
    service, components, queue = build(tmp_path)
    original_source = components.source
    components.source = lambda project_id, key: replace(original_source(project_id, key), target=tmp_path / "official" / "shared.docx")
    preview = service.preview("p1")
    choices = [{"key": item["key"], "source_token": item["source_token"], "action": "generate_missing"}
               for item in preview["items"] if item["key"] in {"test_record", "application_form"}]
    with pytest.raises(ValueError, match="share.*target"):
        service.start("p1", {"request_id": "r", "workspace_token": "trusted", "items": choices})
    assert queue == []
    assert components.calls == []


def test_resume_locked_frozen_effect_still_generates_later_unstarted_file(tmp_path):
    service, components, queue = build(tmp_path)
    original = service.files.publish
    service.files.publish = lambda *args, **kwargs: (_ for _ in ()).throw(SystemExit("process loss"))
    preview = service.preview("p1")
    choices = [{"key": item["key"], "source_token": item["source_token"], "action": "generate_missing"}
               for item in preview["items"] if item["key"] in {"test_record", "test_status"}]
    operation = service.start("p1", {"request_id": "r", "workspace_token": "trusted", "items": choices})
    fn, args = queue.pop()
    with pytest.raises(SystemExit):
        fn(*args)
    assert components.calls == ["test_record"]
    def publish(journal, state, effect, verify, **options):
        if effect["target"].endswith("test_record.xlsx"):
            raise ProjectFileTargetLockedError("Target is open in Word")
        return original(journal, state, effect, verify, **options)
    service.files.publish = publish
    service.resume("p1", operation["operation_id"])
    fn, args = queue.pop()
    fn(*args)
    result = service.read("p1", operation["operation_id"])
    assert result["status"] == "interrupted"
    assert components.records == ["test_status"]
    assert components.calls == ["test_record", "test_status"]


def test_process_loss_after_output_bytes_before_identity_keeps_stage_unresolved(tmp_path):
    from backend.infrastructure.files.recoverable_output_publisher import file_identity
    service, components, queue = build(tmp_path)
    operation = service.start("p1", {"request_id": "r", "workspace_token": "trusted", "items": [
        {"key": "test_status", "source_token": None, "action": "skip"}]})
    state = service.journal.read("p1")
    stage = tmp_path / "owned-directory"
    stage.mkdir()
    (stage / "not-yet-journaled.xlsx").write_bytes(b"possibly partial")
    state["items"][0].update(stage=str(stage), stage_identity=file_identity(stage), status="generating", action="generate_missing")
    service.journal.save(state)
    fn, args = queue.pop()
    fn(*args)
    assert service.read("p1", operation["operation_id"])["status"] == "interrupted"
    assert (stage / "not-yet-journaled.xlsx").read_bytes() == b"possibly partial"


def test_explicit_skip_of_unreadable_target_does_not_block_other_selected_file(tmp_path):
    service, components, queue = build(tmp_path)
    original_facts = service.files.facts
    def facts(path):
        if path and str(path).endswith("test_record.xlsx"):
            raise PermissionError("Word has locked this file")
        return original_facts(path)
    service.files.facts = facts
    preview = service.preview("p1")
    selected = next(item for item in preview["items"] if item["key"] == "test_status")
    operation = service.start("p1", {"request_id": "r", "workspace_token": "trusted", "items": [
        {"key": "test_record", "source_token": None, "action": "skip"},
        {"key": "test_status", "source_token": selected["source_token"], "action": "generate_missing"}]})
    fn, args = queue.pop()
    fn(*args)
    assert service.read("p1", operation["operation_id"])["status"] == "completed"
    assert components.calls == ["test_status"]


def test_queued_worker_that_failed_to_acquire_lock_becomes_explicitly_resumable(tmp_path):
    service, components, queue = build(tmp_path)
    operation = service.start("p1", {"request_id": "r", "workspace_token": "trusted", "items": [
        {"key": "fee_form", "source_token": None, "action": "skip"}]})
    assert operation["status"] == "queued"
    fn, args = queue.pop()
    with service.shared.lock("p1"):
        fn(*args)
    before = (service.journal.project_path("p1") / "operation.json").read_bytes()
    result = service.read("p1", operation["operation_id"])
    assert result["status"] == "interrupted"
    assert result["can_resume"]
    assert (service.journal.project_path("p1") / "operation.json").read_bytes() == before
    assert components.calls == []


def test_application_preview_and_successful_result_omit_lab_values(tmp_path):
    service, components, queue = build(tmp_path)
    preview = service.preview("p1")
    item = next(item for item in preview["items"] if item["key"] == "application_form")
    assert item["status"] == "ready"
    assert "application_fields" not in item
    assert "application_issues" not in item

    operation = service.start("p1", {"request_id": "r", "workspace_token": "trusted", "items": [
        {"key": item["key"], "source_token": item["source_token"], "action": "generate_missing"}]})
    fn, args = queue.pop()
    fn(*args)

    result, = service.read("p1", operation["operation_id"])["items"]
    assert result["outcome"] == "generated"
    assert "application_fields" not in result
    assert "application_issues" not in result


@pytest.mark.parametrize("gap_seen_during_registration", [False, True])
def test_application_input_gap_is_reported_only_on_its_preview_and_operation_rows(tmp_path, gap_seen_during_registration):
    service, components, queue = build(tmp_path)
    preview = service.preview("p1")
    item = next(item for item in preview["items"] if item["key"] == "application_form")
    operation = service.start("p1", {"request_id": "r", "workspace_token": "trusted", "items": [
        {"key": item["key"], "source_token": item["source_token"], "action": "generate_missing"}]})
    original_source = components.source
    issue = {
        "field": "Estimated Completion Date",
        "reason": "The confirmed Matrix schedule has no estimated completion date.",
        "next_step": "Confirm the plan dates in Matrix Editor.",
    }

    def source(project_id, key):
        item_source = original_source(project_id, key)
        if key == "application_form":
            return replace(item_source, status="blocked", source_token=None, application_issues=(issue,))
        return item_source

    components.source = source
    preview = service.preview("p1")
    item = next(item for item in preview["items"] if item["key"] == "application_form")
    assert item["status"] == "blocked"
    assert item["application_issues"] == [issue]
    assert all("application_issues" not in other for other in preview["items"] if other is not item)
    if gap_seen_during_registration:
        components.source = original_source

        def registration(project_id, key):
            raise ProjectApplicationFormFieldsError("Complete the required Application Form fields", [issue])

        components.registration = registration

    fn, args = queue.pop()
    fn(*args)
    result, = service.read("p1", operation["operation_id"])["items"]
    assert result["status"] == "needs_input"
    assert result["application_issues"] == [issue]
    assert components.calls == []


def test_application_word_failure_survives_operation_read_and_other_files_generate(tmp_path):
    service, components, queue = build(tmp_path)
    preview = service.preview("p1")
    selected = {"application_form", "test_status"}
    operation = service.start("p1", {"request_id": "r", "workspace_token": "trusted", "items": [
        {"key": item["key"], "source_token": item["source_token"], "action": "generate_missing"}
        for item in preview["items"] if item["key"] in selected]})
    original_generate = components.generate
    issue = {
        "field": "Lab Personnel Assigned",
        "reason": "This field is locked in Word.",
        "expected_value": "Test Engineer",
        "next_step": "Fill this field in an editable copy.",
    }

    def generate(project_id, key, stage_dir, target_name, **options):
        if key == "application_form":
            raise ProjectApplicationFormFieldsError("Word could not fill the requested field", [issue])
        return original_generate(project_id, key, stage_dir, target_name, **options)

    components.generate = generate
    fn, args = queue.pop()
    fn(*args)

    result = service.read("p1", operation["operation_id"])
    assert result["summary"]["failed"] == 1
    assert result["summary"]["generated"] == 1
    rows = {item["key"]: item for item in result["items"]}
    assert rows["application_form"]["application_issues"] == [issue]
    assert "application_issues" not in rows["test_status"]
    assert not (tmp_path / "official" / "application_form.xlsx").exists()


def test_replacements_keep_same_names_and_same_second_batches_without_overwrite(tmp_path, monkeypatch):
    from backend.infrastructure.files import recoverable_project_file_publisher as publisher

    stamp = "2026-12-02_14-30-25"
    monkeypatch.setattr(publisher, "_backup_timestamp", lambda: stamp, raising=False)
    service, components, queue = build(tmp_path)
    existing = tmp_path / "History" / stamp
    existing.mkdir(parents=True)
    (existing / "keep.xlsx").write_bytes(b"existing history")
    legacy = tmp_path / "History" / "Files" / "legacy-batch"
    legacy.mkdir(parents=True)
    (legacy / "keep.xlsx").write_bytes(b"legacy")

    original_source = components.source
    targets = {"test_status": tmp_path / "official" / "Same.xlsx",
               "test_record": tmp_path / "official" / "Submitted" / "same.xlsx"}
    targets["test_record"].parent.mkdir()
    targets["test_status"].write_bytes(b"status original")
    targets["test_record"].write_bytes(b"record original")
    def source_with_same_names(project_id, key):
        source = original_source(project_id, key)
        return replace(source, target=targets[key]) if key in targets else source

    components.source = source_with_same_names

    preview = service.preview("p1")
    selected = [dict(key=item["key"], source_token=item["source_token"], action="replace_with_backup")
                for item in preview["items"] if item["key"] in targets]
    operation = service.start("p1", {"request_id": "collision", "workspace_token": "trusted", "items": selected})
    assert not (existing.parent / (stamp + "_02")).exists()
    run, args = queue.pop()
    run(*args)

    batch = existing.parent / (stamp + "_02")
    assert sorted(path.read_bytes() for path in batch.iterdir()) == [b"record original", b"status original"]
    assert {path.name.casefold() for path in batch.iterdir()} == {"same.xlsx", "same_02.xlsx"}
    assert (existing / "keep.xlsx").read_bytes() == b"existing history"
    assert (legacy / "keep.xlsx").read_bytes() == b"legacy"
    result = service.read("p1", operation["operation_id"])
    assert result["status"] == "completed"
    assert result["backup_available"] is True
    assert service.preview("p1")["backup_available"] is True


@pytest.mark.parametrize("interruption", ["locked_first_move", "moved_original", "moved_directory"])
def test_timestamp_backup_reuses_saved_path_after_interruption(tmp_path, monkeypatch, interruption):
    from backend.infrastructure.files import recoverable_project_file_publisher as publisher

    stamp = "2026-12-02_14-30-25"
    monkeypatch.setattr(publisher, "_backup_timestamp", lambda: stamp)
    service, components, queue = build(tmp_path)
    target = tmp_path / "official" / "test_status.xlsx"
    target.write_bytes(b"operator original")
    preview = service.preview("p1")
    item = next(item for item in preview["items"] if item["key"] == "test_status")
    operation = service.start("p1", {"request_id": "interrupted", "workspace_token": "trusted", "items": [
        {"key": item["key"], "source_token": item["source_token"], "action": "replace_with_backup"}]})
    batch = tmp_path / "History" / stamp
    move = publisher._move_without_replace

    def interrupt(source, destination):
        if source == target and interruption == "locked_first_move":
            raise PermissionError("fixture simulates a Word lock")
        directory_publication = destination == batch
        move(source, destination)
        if (source == target and interruption == "moved_original"
                or directory_publication and interruption == "moved_directory"):
            raise RuntimeError("fixture stops the worker after the move")

    monkeypatch.setattr(publisher, "_move_without_replace", interrupt)
    run, args = queue.pop()
    run(*args)
    result = service.read("p1", operation["operation_id"])
    assert result["status"] == "interrupted"
    assert batch.is_dir() is (interruption == "moved_directory")
    assert result["backup_available"] is (interruption == "moved_directory")
    if interruption == "locked_first_move":
        assert target.read_bytes() == b"operator original"

    monkeypatch.setattr(publisher, "_move_without_replace", move)
    monkeypatch.setattr(publisher, "_backup_timestamp", lambda: "2026-12-02_14-45-00")
    restarted = ProjectFileGenerationService(journal=service.journal, shared=service.shared,
        components=lambda: components, submit=lambda fn, *args: queue.append((fn, args)),
        check_other_writes=lambda _: None, files=ProjectFilePublicationGateway())
    restarted.resume("p1", operation["operation_id"])
    run, args = queue.pop()
    run(*args)
    result = restarted.read("p1", operation["operation_id"])
    assert result["status"] == "completed"
    assert result["backup_available"] is True
    assert list(batch.parent.iterdir()) == [batch]
    assert (batch / target.name).read_bytes() == b"operator original"
    assert target.read_bytes() == b"test_status"
    assert components.calls == ["test_status"]
    assert restarted.backup_location("p1", operation["operation_id"]) == (batch.parent, batch)


@pytest.mark.parametrize("swap", ["replacement_before_archive", "target_parent_before_link", "stage_parent_before_link"])
def test_replacement_revalidates_files_after_saving_intent(tmp_path, monkeypatch, swap):
    service, _, queue = build(tmp_path)
    target = tmp_path / "official" / "test_status.xlsx"
    target.write_bytes(b"original file")
    preview = service.preview("p1")
    item = next(item for item in preview["items"] if item["key"] == "test_status")
    operation = service.start("p1", {"request_id": swap, "workspace_token": "trusted", "items": [
        {"key": item["key"], "source_token": item["source_token"], "action": "replace_with_backup"}]})
    real_save = service.journal.save
    triggered = False
    retained_directory = tmp_path / "retained"
    archive_race = swap == "replacement_before_archive"

    def save_with_operator_change(state):
        nonlocal triggered
        real_save(state)
        effect = state["effects"].get("test_status")
        if triggered or not effect:
            return
        phase = "backup_intent" if archive_race else "publication_intent"
        if effect["phase"] != phase:
            return
        triggered = True
        if archive_race:
            target.write_bytes(b"operator edit after intent")
        else:
            parent = target.parent if swap.startswith("target") else Path(effect["stage"]).parent
            parent.rename(retained_directory)
            parent.mkdir()
            if swap.startswith("stage"):
                (parent / target.name).write_bytes(b"unowned staged file")

    monkeypatch.setattr(service.journal, "save", save_with_operator_change)
    run, args = queue.pop()
    run(*args)

    assert triggered
    result = service.read("p1", operation["operation_id"])
    assert result["status"] == "interrupted"
    history = tmp_path / "History"
    if archive_race:
        assert target.read_bytes() == b"operator edit after intent"
        assert list(history.iterdir()) == []
    else:
        assert not target.exists()
        backup = next(history.glob("*/test_status.xlsx"))
        assert backup.read_bytes() == b"original file"
        if swap.startswith("stage"):
            assert (retained_directory / target.name).read_bytes() == b"test_status"


def test_legacy_backup_operation_and_browsing_keep_files_in_place(tmp_path):
    service, _, queue = build(tmp_path)
    official = tmp_path / "official" / "test_status.xlsx"
    official.write_bytes(b"older operator original")
    preview = service.preview("p1")
    item = next(item for item in preview["items"] if item["key"] == "test_status")
    operation = service.start("p1", {"request_id": "prior-release", "workspace_token": "trusted", "items": [
        {"key": item["key"], "source_token": item["source_token"], "action": "replace_with_backup"}]})
    saved_by_prior_release = service.journal.read("p1")
    saved_by_prior_release.pop("backup_layout")
    service.journal.save(saved_by_prior_release)
    run, args = queue.pop()
    run(*args)
    history = tmp_path / "History"
    assert (history / "Files" / operation["operation_id"] / official.name).read_bytes() == b"older operator original"
    assert service.read("p1", operation["operation_id"])["backup_available"] is True
    assert service.preview("p1")["backup_available"] is True
    assert service.backup_location("p1", operation["operation_id"]) == (history, None)



def test_legacy_application_form_overwrite_now_keeps_both_backups_in_a_mixed_batch(tmp_path):
    service, _, queue = build(tmp_path)
    form = tmp_path / "official" / "application_form.xlsx"
    test_status = tmp_path / "official" / "test_status.xlsx"
    form.write_bytes(b"prior application form")
    test_status.write_bytes(b"prior test status")
    preview = service.preview("p1")
    choices = [{"key": item["key"], "source_token": item["source_token"],
                "action": "overwrite" if item["key"] == "application_form" else "replace_with_backup"}
               for item in preview["items"] if item["key"] in {"application_form", "test_status"}]
    operation = service.start("p1", {"request_id": "mixed", "workspace_token": "trusted", "items": choices})
    execute, args = queue.pop()
    execute(*args)
    result = service.read("p1", operation["operation_id"])
    rows = {item["key"]: item for item in result["items"]}
    assert result["status"] == "completed", result
    assert result["summary"]["replaced"] == 2
    assert form.read_bytes() == b"application_form"
    assert (tmp_path / rows["application_form"]["backup_path"]).read_bytes() == b"prior application form"
    assert (tmp_path / rows["test_status"]["backup_path"]).read_bytes() == b"prior test status"
    assert rows["application_form"]["action"] == "replace_with_backup"
    original = tmp_path / "stage" / operation["operation_id"] / "application_form" / ".overwrite-original" / form.name
    assert not original.exists()
    history, selected = service.backup_location("p1", operation["operation_id"])
    assert selected == (tmp_path / rows["test_status"]["backup_path"]).parent
    assert selected.parent == history


def _simulate_legacy_queued_overwrite(service):
    # Old, durable operations remain replayable as originally authorized.
    state = service.journal.read("p1")
    state["items"][0]["action"] = "overwrite"
    service.journal.save(state)


@pytest.mark.parametrize("interruption", ["register", "after_discard"])
def test_application_form_overwrite_resumes_without_losing_the_uncommitted_original(tmp_path, monkeypatch, interruption):
    from backend.infrastructure.files import recoverable_project_file_publisher as publisher

    service, components, queue = build(tmp_path)
    form = tmp_path / "official" / "application_form.xlsx"
    form.write_bytes(b"prior application form")
    preview = service.preview("p1")
    item = next(row for row in preview["items"] if row["key"] == "application_form")
    operation = service.start("p1", {"request_id": "interrupted-overwrite", "workspace_token": "trusted", "items": [
        {"key": "application_form", "source_token": item["source_token"], "action": "overwrite"}]})
    _simulate_legacy_queued_overwrite(service)
    original = tmp_path / "stage" / operation["operation_id"] / "application_form" / ".overwrite-original" / form.name
    register = components.register
    remove = publisher._remove_overwrite_original

    def fail_registration(*args):
        assert original.read_bytes() == b"prior application form"
        raise RuntimeError("registration could not commit")

    def discard_then_interrupt(path, *args):
        assert components.records == ["application_form"]
        remove(path, *args)
        if path == original:
            raise RuntimeError("interrupted after discarding the original")

    if interruption == "register":
        components.register = fail_registration
    else:
        monkeypatch.setattr(publisher, "_remove_overwrite_original", discard_then_interrupt)
    execute, args = queue.pop()
    execute(*args)
    interrupted = service.read("p1", operation["operation_id"])
    assert interrupted["status"] == "interrupted", interrupted
    assert interrupted["backup_available"] is False
    assert original.is_file() is (interruption == "register")

    components.register = register
    monkeypatch.setattr(publisher, "_remove_overwrite_original", remove)
    service.resume("p1", operation["operation_id"])
    execute, args = queue.pop()
    execute(*args)
    resumed = service.read("p1", operation["operation_id"])
    assert resumed["status"] == "completed", resumed
    assert resumed["summary"]["replaced"] == 1
    assert resumed["backup_available"] is False
    assert components.calls == components.records == ["application_form"]
    assert form.read_bytes() == b"application_form"
    assert not original.exists()
    assert not (tmp_path / "History").exists()


def test_application_form_overwrite_does_not_discard_a_changed_retained_file(tmp_path):
    service, components, queue = build(tmp_path)
    form = tmp_path / "official" / "application_form.xlsx"
    form.write_bytes(b"prior application form")
    preview = service.preview("p1")
    item = next(row for row in preview["items"] if row["key"] == "application_form")
    operation = service.start("p1", {"request_id": "changed-original", "workspace_token": "trusted", "items": [
        {"key": "application_form", "source_token": item["source_token"], "action": "overwrite"}]})
    _simulate_legacy_queued_overwrite(service)
    original = tmp_path / "stage" / operation["operation_id"] / "application_form" / ".overwrite-original" / form.name
    register = components.register

    def replace_after_registration(*args):
        record_id = register(*args)
        original.write_bytes(b"external edit")
        return record_id

    components.register = replace_after_registration
    execute, args = queue.pop()
    execute(*args)
    interrupted = service.read("p1", operation["operation_id"])
    assert interrupted["status"] == "interrupted", interrupted
    assert form.read_bytes() == b"application_form"
    assert original.read_bytes() == b"external edit"


def test_overwrite_rejects_other_file_kinds_and_stale_or_ineligible_form(tmp_path):
    service, components, queue = build(tmp_path)
    form = tmp_path / "official" / "application_form.xlsx"
    form.write_bytes(b"verified old bytes")
    preview = service.preview("p1")
    items = {item["key"]: item for item in preview["items"]}

    def overwrite(key, token):
        return service.start("p1", {"request_id": "overwrite", "workspace_token": "trusted", "items": [
            {"key": key, "source_token": token, "action": "overwrite"}]})

    with pytest.raises(ValueError, match="only for the Application Form"):
        overwrite("test_status", items["test_status"]["source_token"])
    form.write_bytes(b"external edit")
    with pytest.raises(ValueError, match="sources or target changed"):
        overwrite("application_form", items["application_form"]["source_token"])
    original_source = components.source
    components.source = lambda project_id, key: replace(original_source(project_id, key),
        status="blocked", source_token=None, message="Keep the edited copy.")
    with pytest.raises(ValueError, match="Keep the edited copy"):
        overwrite("application_form", None)
    assert queue == []
    assert form.read_bytes() == b"external edit"



@pytest.mark.parametrize("refresh_manifest", [False, True])
def test_overwrite_removes_the_legacy_stage_alias_but_keeps_history(tmp_path, refresh_manifest):
    import os

    service, components, queue = build(tmp_path)
    form = tmp_path / "official" / "application_form.xlsx"
    form.write_bytes(b"original request")
    manifest = tmp_path / "manifest.json"
    manifest.write_bytes(b'{"schema_version": 1}')
    original_workspace = components.workspace

    def workspace(project_id):
        return {**original_workspace(project_id), "manifest": str(manifest),
                "token": service.files.fingerprint({"manifest_identity": service.files.identity(manifest),
                                                   "manifest_hash": service.files.hash(manifest)})}

    components.workspace = workspace

    def generate_with_current_value(project_id, key, stage_dir, target_name, **_):
        result = stage_dir / target_name
        result.write_bytes(generated_content)
        return result

    components.generate = generate_with_current_value

    def generate(action):
        preview = service.preview("p1")
        item = next(row for row in preview["items"] if row["key"] == "application_form")
        operation = service.start("p1", {"request_id": action, "workspace_token": preview["workspace_token"], "items": [
            {"key": "application_form", "source_token": item["source_token"], "action": action}]})
        if action == "overwrite":
            _simulate_legacy_queued_overwrite(service)
        execute, args = queue.pop()
        execute(*args)
        result = service.read("p1", operation["operation_id"])
        assert result["status"] == "completed", result
        return result

    generated_content = b"old generated form"
    archived = generate("replace_with_backup")
    history_copy = tmp_path / archived["items"][0]["backup_path"]
    state = service.journal.read("p1")
    effect = state["effects"]["application_form"]
    stage = Path(effect["stage"])
    assert not stage.exists()
    # Recreate the old release's receipt and retained hardlink without changing the source inode.
    effect.pop("application_cleanup")
    service.journal.save(state)
    os.link(form, stage)
    unrelated = stage.parent / "operator.txt"
    unrelated.write_text("keep", encoding="utf-8")

    if refresh_manifest:
        refreshed = manifest.with_suffix(".new")
        refreshed.write_bytes(b'{"schema_version": 2}')
        refreshed.replace(manifest)
        assert workspace("p1")["token"] != state["workspace_token"]

    generated_content = b"new generated form"
    overwritten = generate("overwrite")
    current_stage = Path(service.journal.read("p1")["effects"]["application_form"]["stage"])
    assert overwritten["items"][0]["backup_path"] is None
    assert form.read_bytes() == b"new generated form"
    assert history_copy.read_bytes() == b"original request"
    assert unrelated.read_text(encoding="utf-8") == "keep"
    assert not stage.exists()
    assert not current_stage.exists()
