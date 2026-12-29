from dataclasses import replace
from types import SimpleNamespace

from docx import Document
import pytest

from backend.application.project_application_form_write_back_service import ProjectApplicationFormWriteBackService
from backend.application.project_basic_information_output import ConfirmedBasicInformationSnapshot
from backend.domain import ApplicationForm, FileAsset, FileAssetType, Project, SampleInfo
from backend.domain.test_requirement import TestRequirementRow as RequirementRow
from backend.infrastructure.files.project_folder_required_forms_gateway import ProjectFolderRequiredFormsFileGateway
from tests.fixtures.real_style_application_forms import build_real_style_application_form


def service(root):
    submitted = root / "Submitted Material"
    submitted.mkdir()
    target = build_real_style_application_form(submitted / "Engineer renamed the request.docx", tester_modified=True)
    form = ApplicationForm("F1", "P1", "E-3718", "H", "Alice Requestor", project_number="PRJ-038-T")
    project = Project("P1", "PRJ-038-T", "Synthetic Connector", "Alice Requestor")
    document = Document(target)
    document.add_paragraph("Engineering accommodation entered in Word.")
    ltr = document.add_table(rows=1, cols=2)
    ltr.cell(0, 0).text = "Lab Test Request Number"
    ltr.cell(0, 1).text = "DL-001"
    document.save(target)
    workspace = SimpleNamespace(
        project_id="P1", official_folder_path=root, local_workspace_path=root, dl_number="DL-001",
    )
    state = {"basic": ConfirmedBasicInformationSnapshot("P1", 1, {
        "dl_number": "DL-001", "lab_performing_tests": "Connector Lab", "project_leader": "Another Engineer",
        "date_lab_received_samples": "28 Apr 2026", "condition_of_samples_when_received": "Normal",
    }, "basic-r1", None, None)}
    registrations = []

    def unexpected():
        raise AssertionError("The missing template or retired original cannot participate in current work.")

    write_back = ProjectApplicationFormWriteBackService(
        project_store=SimpleNamespace(get=lambda _: project),
        workspace_store=SimpleNamespace(get_by_project=lambda _: workspace),
        application_form_store=SimpleNamespace(
            list_by_project=lambda _: [form], current_original=lambda _: unexpected(),
        ),
        file_asset_store=SimpleNamespace(list_by_project=lambda _: []),
        basic_information_reader=SimpleNamespace(get_latest_confirmed=lambda _: state["basic"]),
        project_schedule_reader=SimpleNamespace(get_latest_confirmed=lambda _: SimpleNamespace(
            context_signature="schedule-r1", estimated_completion_date="15 May 2026",
        )),
        output_record_service=SimpleNamespace(get_status_summary=lambda _: SimpleNamespace(items=()),
                                             register_output=lambda command: registrations.append(command)),
        file_gateway=ProjectFolderRequiredFormsFileGateway(), template_path=unexpected,
    )
    return write_back, target, state, registrations


def test_reviewed_working_file_backfills_only_selected_values_without_internal_copy(tmp_path):
    from base64 import b64decode
    from io import BytesIO
    import zipfile

    write_back, path, _, registrations = service(tmp_path)
    document = Document(path)
    picture = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+XG1sAAAAASUVORK5CYII=")
    document.add_picture(BytesIO(picture))
    next(paragraph for paragraph in document.paragraphs if paragraph.text.startswith("Engineering accommodation")).runs[0].bold = True
    document.save(path)
    previous = path.read_bytes()
    review = write_back.review_working_request("P1")
    fields = {row["key"]: row for row in review["rows"]}
    assert fields["received_date"]["state"] == "same"
    assert fields["project_leader"]["word"] == "Charlie Tester"
    assert fields["sample_condition"]["word"] == "Good, tester reviewed"
    assert path.read_bytes() == previous
    assert not (tmp_path / "History").exists()

    saved = write_back.write_back("P1", review_approval={"token": review["token"], "fields": ["project_leader"]})
    assert saved.status == "needs_review"
    after = Document(path)
    assert "Another Engineer" in after.tables[2].cell(0, 3).text
    assert "Good, tester reviewed" in after.tables[2].cell(2, 1).text
    assert "PN-038-T" in after.tables[1].cell(1, 1).text
    manual = next(paragraph for paragraph in after.paragraphs if paragraph.text == "Engineering accommodation entered in Word.")
    assert manual.runs[0].bold
    with zipfile.ZipFile(path) as package:
        assert package.read("word/media/image1.png") == picture
    assert saved.backup_path.read_bytes() == previous
    assert registrations[0].status.value == "stale"


def test_review_receipt_correlates_redacted_differences_without_affecting_approval(tmp_path, caplog):
    import json
    import logging

    write_back, _, _, _ = service(tmp_path)
    caplog.set_level(logging.INFO, logger="connlab.office")
    first = write_back.review_working_request("P1")
    second = write_back.review_working_request("P1")
    assert first["operation_id"] != second["operation_id"]
    assert first["token"] == second["token"]
    evidence = [json.loads(record.getMessage()) for record in caplog.records if record.name == "connlab.office"]
    assert any(item["phase"] == "identified_differences" and item["operation_id"] == first["operation_id"]
               and item["source_mode"] == "current" and item["count"] > 0 for item in evidence)
    assert "Charlie Tester" not in caplog.text
    assert "alice.requestor@example.com" not in caplog.text
    assert str(tmp_path) not in caplog.text


@pytest.mark.parametrize("changed_side", ("word", "project", "none"))
def test_review_fences_both_inputs_and_does_not_publish_empty_updates(tmp_path, changed_side):
    write_back, path, state, registrations = service(tmp_path)
    review = write_back.review_working_request("P1")
    if changed_side == "word":
        changed = Document(path)
        changed.add_paragraph("Edited after review")
        changed.save(path)
    if changed_side == "project":
        basic = state["basic"]
        state["basic"] = replace(basic, version=2, values={**basic.values, "project_leader": "Third Engineer"})
    before = path.read_bytes(), path.stat().st_mtime_ns
    if changed_side == "none":
        result = write_back.write_back("P1", review_approval={"token": review["token"], "fields": []})
        assert result.output_record_id is None
    else:
        with pytest.raises(ValueError, match="changed"):
            write_back.write_back("P1", review_approval={"token": review["token"], "fields": ["project_leader"]})
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    assert not (tmp_path / "History").exists()
    assert registrations == []


def test_multiple_working_files_need_selection_and_foreign_ltr_cannot_be_overwritten(tmp_path):
    write_back, path, _, _ = service(tmp_path)
    other = path.parent / "Alternate request.docx"
    other.write_bytes(path.read_bytes())
    review = write_back.review_working_request("P1")
    assert sorted(review["candidates"]) == sorted([other.name, path.name])
    assert write_back.review_working_request("P1", candidate=other.name)["file_name"] == other.name
    document = Document(other)
    document.tables[-1].cell(0, 1).text = "DL-999"
    document.save(other)
    with pytest.raises(ValueError, match="different project"):
        write_back.review_working_request("P1", candidate=other.name)


def test_recovers_only_from_registered_intake_after_current_file_is_missing(tmp_path):
    from hashlib import sha256

    write_back, path, _, _ = service(tmp_path)
    source = tmp_path / "original.docx"
    original = path.read_bytes()
    source.write_bytes(original)
    asset = FileAsset("A1", "P1", FileAssetType.APPLICATION_FORM, source, original_name=path.name,
                      sha256=sha256(original).hexdigest(), source_role="selected_application_form")
    write_back._assets = SimpleNamespace(list_by_project=lambda _: [asset])
    assert write_back.review_working_request("P1")["source"] == "current"
    path.unlink()
    review = write_back.review_working_request("P1")
    assert review["source"] == "recovery"
    result = write_back.write_back("P1", review_approval={"token": review["token"], "fields": [], "create": True})
    assert result.target_path == path
    assert path.read_bytes() == source.read_bytes() == original


def test_reextracts_same_registered_attachment_from_preserved_email(tmp_path):
    from base64 import b64encode
    from hashlib import sha256

    write_back, path, _, _ = service(tmp_path)
    request = path.read_bytes()
    path.unlink()
    digest = sha256(request).hexdigest()
    original = tmp_path / "Original request.msg"
    payload = ("Subject: Request for testing\nFrom: Alice <alice@example.com>\n"
               f"Attachment: request.docx; content=base64:{b64encode(request).decode()}\n")
    original.write_text(payload, encoding="utf-8")
    asset = FileAsset("A1", "P1", FileAssetType.APPLICATION_FORM, tmp_path / "missing.docx",
                      original_name="request.docx", sha256=digest, source_package_id="pkg",
                      source_role="selected_application_form")
    mail = FileAsset("mail", "P1", FileAssetType.ATTACHMENT, original, source_package_id="pkg",
                     source_role="email_source")
    write_back._assets = SimpleNamespace(list_by_project=lambda _: [asset, mail])
    review = write_back.review_working_request("P1")
    assert review["source"] == "recovery"
    assert review["file_name"] == "request.docx"
    saved = write_back.write_back("P1", review_approval={"token": review["token"], "fields": [], "create": True})
    assert saved.target_path.read_bytes() == request
    assert original.read_text(encoding="utf-8") == payload
    assert not asset.path.exists()


def test_registration_failure_restores_the_reviewed_file(tmp_path):
    write_back, path, _, _ = service(tmp_path)
    prior = path.read_bytes()
    review = write_back.review_working_request("P1")

    def unavailable():
        raise ValueError("The database cannot commit the output record.")

    write_back._commit_output = unavailable
    with pytest.raises(ValueError, match="cannot commit"):
        write_back.write_back("P1", review_approval={"token": review["token"], "fields": ["project_leader"]})
    assert path.read_bytes() == prior
    backup = list((tmp_path / "History").rglob("*.docx"))
    assert len(backup) == 1 and backup[0].read_bytes() == prior


def test_last_second_save_is_restored_instead_of_overwritten(tmp_path, monkeypatch):
    from backend.infrastructure.office.report_authoring import live_files

    write_back, path, _, registrations = service(tmp_path)
    review = write_back.review_working_request("P1")
    racing = tmp_path / "Last-second Word save.docx"
    document = Document(path)
    document.add_paragraph("Word user saved again during replacement")
    document.save(racing)
    expected = racing.read_bytes()
    swap = live_files._swap

    def race(target, stage, displaced):
        if racing.exists():
            target.rename(tmp_path / "Earlier working inode.docx")
            racing.rename(target)
        swap(target, stage, displaced)

    monkeypatch.setattr(live_files, "_swap", race)
    with pytest.raises(ValueError, match="changed"):
        write_back.write_back("P1", review_approval={"token": review["token"], "fields": ["project_leader"]})
    assert path.read_bytes() == expected
    assert registrations == []


def test_creates_identified_request_from_template_without_complete_lab_inputs(tmp_path):
    write_back, path, state, _ = service(tmp_path)
    path.unlink()
    template = tmp_path / "E-3718 H.docx"
    document = Document()
    document.sections[0].footer.paragraphs[0].text = "Form No. E-3718 Rev H"
    request = document.add_table(rows=3, cols=2)
    for index, label in enumerate(("Requested By", "Project #", "Lab Test Request Number")):
        request.cell(index, 0).text = label
    document.add_paragraph("SECTION 2 TO BE COMPLETED BY THE TESTING LABORATORY")
    lab = document.add_table(rows=5, cols=2)
    for index, label in enumerate(("Lab", "Assigned Personnel", "Received Date", "Estimated Completion Date", "Sample Condition")):
        lab.cell(index, 0).text = label
    document.save(template)
    write_back._template_path = lambda: template
    write_back._manual_intake = lambda _: True
    state["basic"] = None
    write_back._project_schedule = None
    before = template.read_bytes()
    review = write_back.review_working_request("P1")
    assert review["source"] == "template"
    assert review["can_create"]
    result = write_back.write_back("P1", review_approval={"token": review["token"], "create": True,
        "fields": [row["key"] for row in review["rows"] if row["recommended"]]})
    assert result.status == "needs_review"
    assert result.target_path.name == "DL-001 Application Form (Created from project data).docx"
    assert template.read_bytes() == before
    generated = Document(result.target_path)
    assert generated.tables[0].cell(0, 1).text == "Alice Requestor"
    assert generated.tables[0].cell(1, 1).text == "PRJ-038-T"
    assert generated.tables[0].cell(2, 1).text == "DL-001"
    assert all(not row.cells[1].text for row in generated.tables[1].rows)


def _add_known_table_differences(write_back, path, state):
    document = Document(path)
    document.add_paragraph("Requested laboratory tests")
    rows = document.add_table(rows=4, cols=2)
    for index, values in enumerate([
        ("Tests to Be Performed", "Applicable Specifications"),
        ("Contact Resistance", "Original specification"),
        ("Duplicate fatigue", "Preserve first"),
        ("Duplicate fatigue", "Preserve second"),
    ]):
        for column, text in enumerate(values):
            rows.cell(index, column).text = text
    document.save(path)
    state["basic"] = replace(state["basic"], test_requirement_rows=(
        RequirementRow("Contact Resistance", "New confirmed specification"),
        RequirementRow("Duplicate fatigue", "Do not guess"),
    ))
    write_back._samples = lambda _: [SampleInfo(
        "S1", "P1", "Synthetic Connector", "PN-038-T", material="Current confirmed material", quantity=30,
    )]


def test_updates_only_cells_resolved_by_unique_part_and_test_identity(tmp_path):
    write_back, path, state, _ = service(tmp_path)
    _add_known_table_differences(write_back, path, state)
    review = write_back.review_working_request("P1")
    rows = [row for row in review["rows"] if row["selectable"]]
    assert not any("Do not guess" == row["connlab"] for row in rows)
    approved = [row["key"] for row in rows if row["label"] in {"Sample row 1 · Quantity", "Test row 1 · Applicable specification"}]
    assert len(approved) == 2
    result = write_back.write_back("P1", review_approval={"token": review["token"], "fields": approved})
    assert {field.field_key for field in result.changed_fields} == set(approved)
    saved = Document(path)
    assert saved.tables[1].cell(1, 7).text == "30"
    assert saved.tables[1].cell(1, 4).text == "Copper Alloy"
    assert saved.tables[-1].cell(1, 1).text == "New confirmed specification"
    assert saved.tables[-1].cell(2, 1).text == "Preserve first"
    assert saved.tables[-1].cell(3, 1).text == "Preserve second"
    assert Document(result.backup_path).tables[-1].cell(1, 1).text == "Original specification"


@pytest.mark.parametrize("behavior", (
    "candidate_selected", "changed_after_confirmation", "no_selected_changes",
    "after_backup_move", "after_removed", "publication_intent", "after_link", "target_reappeared",
))
def test_batch_review_respects_candidate_and_keeps_independent_output_available(tmp_path, monkeypatch, behavior):
    import os
    from pathlib import Path

    from backend.application.project_application_form_review import selected_fields
    from backend.application.project_file_generation_types import ProjectFileSource
    from backend.infrastructure.files.recoverable_output_publisher import require_safe_output_path
    from backend.infrastructure.files.recoverable_project_file_publisher import RecoverableProjectFilePublisher
    from tests.unit.test_project_file_generation_service import build

    batch_root = tmp_path / "batch"
    batch_root.mkdir()
    operation, component, queue = build(batch_root)
    workspace = batch_root / "official"
    application, original, inputs, _ = service(workspace)
    chosen = original.with_name("Chosen working copy.docx")
    chosen.write_bytes(original.read_bytes())
    component.application = application
    source, generate, register = component.source, component.generate, component.registration

    def context(review):
        return application.prepare_staging("P1", path_guard=require_safe_output_path,
                                           candidate=(review or {}).get("candidate"))

    def reviewed_source(project, key, *, application_review=None):
        if key != "application_form":
            return source(project, key)
        # The original facade does the same digest and target fencing using the prepared source.
        current = context(application_review)
        return ProjectFileSource(key, "Application Form", current["target"], operation.files.fingerprint(current),
                                 "section2_write_back", "ready", "")

    def reviewed_generate(project, key, stage, name, *, application_review=None):
        if key != "application_form":
            return generate(project, key, stage, name)
        return application.generate_staged(context(application_review), stage_dir=stage, target_name=name,
                                          path_guard=require_safe_output_path, review_approval=application_review)

    def reviewed_register(project, key, *, application_review=None):
        if key != "application_form":
            return register(project, key)
        return {"output_kind": key, "adapter_token": reviewed_source(project, key, application_review=application_review).source_token}

    def validate(project, approval):
        review = application.review_working_request("P1", candidate=approval.get("candidate"))
        changed, unmet = selected_fields(review, approval)
        return bool(changed), bool(unmet)

    component.source = reviewed_source
    component.generate = reviewed_generate
    component.registration = reviewed_register
    component.validate_application_review = validate
    current = application.review_working_request("P1", candidate=chosen.name)
    choices = [
        {"key": "application_form", "action": "replace_with_backup", "application_review": {
            "token": current["token"], "candidate": chosen.name,
            "fields": [] if behavior == "no_selected_changes" else ["project_leader"],
        }},
    ]
    preview = next(item for item in operation.preview("P1")["items"] if item["key"] == "test_status")
    choices.append({"key": "test_status", "action": "generate_missing", "source_token": preview["source_token"]})
    receipt = operation.start("P1", {"request_id": "reviewed", "workspace_token": "trusted", "items": choices})
    if behavior == "changed_after_confirmation":
        updated = Document(chosen)
        updated.add_paragraph("A new manual edit")
        updated.save(chosen)
    original_bytes, current_bytes = original.read_bytes(), chosen.read_bytes()
    run, args = queue.pop()
    stopped = behavior in {"after_backup_move", "after_removed", "publication_intent", "after_link", "target_reappeared"}
    if stopped:
        with monkeypatch.context() as patch:
            if behavior == "after_backup_move":
                move_original = RecoverableProjectFilePublisher._archive_original

                def archive_then_crash(publisher, target, backup, effect):
                    move_original(publisher, target, backup, effect)
                    raise SystemExit("Stop after moving the reviewed original")

                patch.setattr(RecoverableProjectFilePublisher, "_archive_original", archive_then_crash)
            elif behavior == "after_link":
                link = os.link

                def link_then_crash(source_path, destination):
                    link(source_path, destination)
                    if Path(destination) == chosen:
                        raise SystemExit("Stop after installing the exact reviewed candidate")

                patch.setattr(os, "link", link_then_crash)
            else:
                save = operation.journal.save
                crash_phase = "removed" if behavior == "after_removed" else "publication_intent"

                def save_then_crash(state):
                    save(state)
                    if state["effects"].get("application_form", {}).get("phase") == crash_phase:
                        raise SystemExit("Stop before candidate installation")

                patch.setattr(operation.journal, "save", save_then_crash)
            with pytest.raises(SystemExit):
                run(*args)
        basic = inputs["basic"]
        if behavior == "publication_intent":
            application._samples = lambda _: [SampleInfo("S1", "P1", "Synthetic Connector", "PN-NEW", quantity=1)]
        else:
            inputs["basic"] = replace(basic, version=2, values={**basic.values, "project_leader": "Later Engineer"})
        if behavior == "target_reappeared":
            assert not chosen.exists()
            chosen.write_bytes(b"A different user-owned file")
        operation.resume("P1", receipt["operation_id"])
        run, args = queue.pop()
    run(*args)
    result = operation.read("P1", receipt["operation_id"])
    saved = next(item for item in result["items"] if item["key"] == "application_form")
    assert (workspace / "test_status.xlsx").is_file()
    assert original.read_bytes() == original_bytes
    if behavior in {"candidate_selected", "after_link"}:
        assert saved["status"] == "completed"
        assert Document(chosen).tables[2].cell(0, 3).text == "Another Engineer"
    elif behavior in {"after_backup_move", "after_removed", "publication_intent"}:
        assert saved["status"] == "failed"
        assert "restored" in saved["message"]
        assert chosen.read_bytes() == current_bytes
    elif behavior == "target_reappeared":
        assert result["status"] == "interrupted"
        assert chosen.read_bytes() == b"A different user-owned file"
        assert "Recovery is pending" in saved["message"]
    else:
        assert saved["status"] == ("failed" if behavior == "changed_after_confirmation" else "needs_input")
        assert chosen.read_bytes() == current_bytes


@pytest.mark.office_integration
def test_installed_word_reopens_selected_working_request_fields(tmp_path):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from backend.infrastructure.office.application_form_word_session import ApplicationFormWordSession

    write_back, path, state, _ = service(tmp_path)
    _add_known_table_differences(write_back, path, state)
    document = Document(path)
    for table in document.tables:
        # Word coalesces adjacent table packages without intervening paragraphs.
        table._tbl.addprevious(OxmlElement("w:p"))
    paragraph = document.tables[2].cell(0, 3).paragraphs[0]
    run, = paragraph.runs
    control, props, content = (OxmlElement(name) for name in ("w:sdt", "w:sdtPr", "w:sdtContent"))
    identifier = OxmlElement("w:id")
    identifier.set(qn("w:val"), "91823")
    props.append(identifier)
    props.append(OxmlElement("w:text"))
    control.append(props)
    control.append(content)
    content.append(run._r)
    paragraph._p.append(control)
    document.save(path)
    from backend.infrastructure.office.application_form_word_gateway import application_form_requires_com
    assert application_form_requires_com(path)

    review = write_back.review_working_request("P1")
    approved = [row["key"] for row in review["rows"] if row["label"] in {
        "Lab personnel assigned", "Test row 1 · Applicable specification",
    } and row["selectable"]]
    assert "project_leader" in approved and len(approved) == 2
    result = write_back.write_back("P1", review_approval={"token": review["token"], "fields": approved})
    assert result.backup_path
    assert Document(path).tables[-1].cell(1, 1).text == "New confirmed specification"
    with ApplicationFormWordSession() as session:
        visible = session.open_document(path, read_only=True)
        assert "Another Engineer" in visible.Content.Text
        assert "New confirmed specification" in visible.Content.Text
        assert "Good, tester reviewed" in visible.Content.Text
        assert "Preserve first" in visible.Content.Text
