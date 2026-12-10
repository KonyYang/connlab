"""Use retained test Word documents, temporary project registration and a substitute Word converter."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from docx import Document
from docx.enum.text import WD_COLOR_INDEX
from fastapi.testclient import TestClient
import pytest

from backend.api import dependencies as deps
from backend.api.main import app
from backend.application.tools_customer_report_job_service import ToolsCustomerReportJobService
from backend.application.tools_service import ToolsService
from backend.infrastructure.office.customer_report_notices import read_customer_notices
from tests.integration.test_internal_report_generation_api import lab, official_report
from tests.integration.test_report_authoring_api import BASE, upload


TOOLS = "/api/tools/customer-report"
INSPECT_PROJECT = "/api/projects/P1/report-workspace/customer-download/inspect"
NOTICE = "7. EQUIPMENT: check the source heading against the template."


@pytest.mark.parametrize("title", ["Ordinary Word document", "CUSTOMER TEST REPORT"])
def test_tools_rejects_non_internal_word_at_upload(lab, title):
    word = Document()
    word.sections[0].header.paragraphs[0].text = title
    word.add_paragraph("3. SAMPLE DESCRIPTION")
    # Even a document that quotes the internal report title is not an internal report.
    if title == "CUSTOMER TEST REPORT":
        word.add_paragraph("LABORATORY TEST REPORT")
    buffer = BytesIO()
    word.save(buffer)
    response = lab["client"].post(TOOLS + "/inspect", files={"file": ("DL-2026-05-001 Report.docx", buffer.getvalue())})
    assert response.status_code == 422
    assert "Choose an internal" in response.json()["detail"]
    assert not list(lab["settings"].data_dir.glob("cr-out-*"))


def internal_report():
    document = Document()
    document.sections[0].header.paragraphs[0].text = "DL-2026-05-001"
    document.sections[0].footer.paragraphs[0].text = "E-3707"
    document.add_paragraph("LABORATORY TEST REPORT")
    document.add_paragraph("3. SAMPLE DESCRIPTION")
    table = document.add_table(rows=0, cols=3)
    for row in (("Description", "Part #", "Contact Base Material"), ("Fixture PCB", "PCB-19", "C11000")):
        for cell, value in zip(table.add_row().cells, row):
            cell.text = value
    stream = BytesIO()
    document.save(stream)
    return stream.getvalue()


@pytest.mark.parametrize("protected", [False, True])
def test_local_save_selects_every_chapter_3_row_and_requires_reviewed_replacement(lab, monkeypatch, protected):
    from backend.api import routes_customer_download as route
    import msoffcrypto
    from backend.infrastructure.office.office_protected_document_gateway import ProtectedWordPackageGateway
    from backend.infrastructure.office.report_authoring.live_files import LiveReportFiles
    from backend.shared.office_document_password import OFFICE_DOCUMENT_PASSWORD

    folder = lab["root"] / "Downloads"
    folder.mkdir()
    monkeypatch.setattr(route, "user_downloads_directory", lambda: folder)
    (lab["settings"].templates_dir / "E-4515 Customer Report.docx").write_bytes(b"Word boundary")
    pending = []
    jobs = ToolsCustomerReportJobService(
        generator=ToolsService(customer_report_writer=WordBoundary(), office_protector=None),
        dispatch=pending.append,
    )
    app.dependency_overrides[deps.get_tools_customer_report_job_service] = lambda: jobs
    original = Document(BytesIO(internal_report()))
    cells = original.tables[0].add_row().cells
    for cell, value in zip(cells, ("Board connector", "DUT-01", "C11000")):
        cell.text = value
    buffer = BytesIO()
    original.save(buffer)
    content = buffer.getvalue()
    decryptions = []
    decrypt = ProtectedWordPackageGateway._materialize_decrypted

    def count_decryptions(gateway, source, output):
        decryptions.append(None)
        return decrypt(gateway, source, output)

    monkeypatch.setattr(ProtectedWordPackageGateway, "_materialize_decrypted", count_decryptions)
    if protected:
        encrypted = BytesIO()
        msoffcrypto.OfficeFile(BytesIO(content)).encrypt(OFFICE_DOCUMENT_PASSWORD, encrypted)
        content = encrypted.getvalue()
    digest = sha256(content).hexdigest()
    opened = []
    monkeypatch.setattr(LiveReportFiles, "open_editable", lambda _, path: opened.append(("report", path)))
    monkeypatch.setattr(LiveReportFiles, "show_in_folder", lambda _, path: opened.append(("folder", path)))
    headers = {"Origin": "http://127.0.0.1", "X-ConnLab-Customer-Save": "1"}
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 49000)) as client:
        files = {"file": ("DL-2026-05-001 Report.docx", content)}
        assert client.post(TOOLS + "/inspect-local", files=files).status_code == 403
        inspected = client.post(TOOLS + "/inspect-local", files=files, headers=headers)
        assert inspected.status_code == 200, inspected.text
        view = inspected.json()
        assert view["source_sha256"] == digest
        assert len(decryptions) == int(protected)
        assert [s["description"] for s in view["samples"]] == ["Fixture PCB", "Board connector"]
        fixture, connector = [s["decision_id"] for s in view["samples"]]
        assert view["decisions"] == {fixture: "keep", connector: "keep"}
        base = TOOLS + "/inputs/" + view["input_id"]
        target = folder / "DL-2026-05-001-CR Report.docx"
        old = b"previous customer copy"
        target.write_bytes(old)
        destination = client.post(base + "/destination", headers=headers, json={"choose_folder": False}).json()
        assert destination["exists"] and destination["path"] == str(target)
        payload = {"decisions": {fixture: "keep", connector: "omit"}, "destination_id": destination["id"]}
        assert client.post(base + "/generate", headers=headers, json=payload).status_code == 409
        assert client.post(base + "/generate", json={**payload, "replace": True}).status_code == 403
        assert not pending and target.read_bytes() == old
        target.write_bytes(b"an edit after preview")
        assert client.post(base + "/generate", headers=headers, json={**payload, "replace": True}).status_code == 409
        assert not pending and target.read_bytes() == b"an edit after preview"
        target.write_bytes(old)
        accepted = client.post(base + "/generate", headers=headers, json={**payload, "replace": True})
        assert accepted.status_code == 202, accepted.text
        pending.pop()()
        job_url = TOOLS + "/jobs/" + accepted.json()["operation_id"]
        saved = client.get(job_url).json()
        assert saved["saved_path"] == str(target)
        assert saved["backup_path"] and list((folder / "History").rglob("*.docx"))[0].read_bytes() == old
        saved_document = Document(target)
        assert saved_document.core_properties.identifier == digest
        assert len(decryptions) == int(protected)
        rows = saved_document.tables[0].rows
        assert [[c.text for c in row.cells] for row in rows[1:]] == [["Fixture PCB", "PCB-19", "Copper Alloy"]]
        for action in ("report", "folder"):
            assert client.post(job_url + "/open/" + action, headers=headers).status_code == 204
        assert [(action, path.name) for action, path in opened] == [(action, target.name) for action in ("report", "folder")]
        next_view = client.post(TOOLS + "/inspect-local", files=files, headers=headers).json()
        next_base = TOOLS + "/inputs/" + next_view["input_id"]
        dest = client.post(next_base + "/destination", headers=headers, json={}).json()
        accepted = client.post(next_base + "/generate", headers=headers,
                               json={**payload, "destination_id": dest["id"], "replace": True})
        assert accepted.status_code == 202
        target.write_bytes(b"edit made while Word was running")
        pending.pop()()
        failure = client.get(TOOLS + "/jobs/" + accepted.json()["operation_id"]).json()
        assert failure["status"] == "failed" and not failure["saved_path"]
        assert target.read_bytes() == b"edit made while Word was running"
        assert len(list((folder / "History").rglob("*.docx"))) == 1
        assert len(decryptions) == 2 * int(protected)


@pytest.mark.parametrize("archive_previous", [None, False, True], ids=["new", "direct", "archive"])
def test_native_customer_copy_saves_beside_selected_report_with_explicit_replacement(lab, monkeypatch, archive_previous):
    from backend.api import routes_customer_download as route

    folder = lab["root"] / "native-input"
    folder.mkdir()
    source = folder / "DL-2026-05-001 Report.docx"
    original = internal_report()
    source.write_bytes(original)
    target = folder / "DL-2026-05-001-CR Report.docx"
    prior = b"operator's previous customer report"
    if archive_previous is not None:
        target.write_bytes(prior)
    picker_calls = []
    monkeypatch.setattr(route, "pick_customer_report_source", lambda: picker_calls.append(True) or source, raising=False)
    (lab["settings"].templates_dir / "E-4515 Customer Report.docx").write_bytes(b"Word boundary")
    pending = []
    jobs = ToolsCustomerReportJobService(
        generator=ToolsService(customer_report_writer=WordBoundary(), office_protector=None),
        dispatch=pending.append,
    )
    app.dependency_overrides[deps.get_tools_customer_report_job_service] = lambda: jobs
    headers = {"Origin": "http://127.0.0.1", "X-ConnLab-Customer-Save": "1"}
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 49000)) as client:
        select = TOOLS + "/select-local"
        assert client.post(select).status_code == 403
        assert not picker_calls
        inspected = client.post(select, headers=headers)
        assert inspected.status_code == 200, inspected.text
        view = inspected.json()
        assert view["source_sha256"] == sha256(original).hexdigest()
        assert list(view["decisions"].values()) == ["keep"]
        base = TOOLS + "/inputs/" + view["input_id"]
        assert client.post(base + "/destination", headers=headers, json={"choose_folder": True}).status_code == 422
        response = client.post(base + "/destination", headers=headers, json={})
        assert response.status_code == 200, response.text
        destination = response.json()
        assert destination["exists"] == (archive_previous is not None)
        assert destination["path"] == str(target)
        payload = {"decisions": view["decisions"], "destination_id": destination["id"]}
        if archive_previous is None:
            assert client.post(base + "/generate", headers=headers, json={
                **payload, "replace": True, "archive_previous": False,
            }).status_code == 409
            assert not target.exists() and not pending
        else:
            assert client.post(base + "/generate", headers=headers, json=payload).status_code == 409
            payload.update(replace=True, archive_previous=archive_previous)
            target.write_bytes(b"changed after review")
            assert client.post(base + "/generate", headers=headers, json=payload).status_code == 409
            assert target.read_bytes() == b"changed after review" and not pending
            target.write_bytes(prior)

        accepted = client.post(base + "/generate", headers=headers, json=payload)
        assert accepted.status_code == 202, accepted.text
        again = client.post(base + "/generate", headers=headers, json=payload)
        assert again.json()["operation_id"] == accepted.json()["operation_id"]
        assert len(pending) == 1
        pending.pop()()
        result = client.get(TOOLS + "/jobs/" + accepted.json()["operation_id"]).json()
        assert result["saved_path"] == str(target)
        assert source.read_bytes() == original
        assert Document(target).core_properties.identifier == view["source_sha256"]
        if archive_previous:
            assert Path(result["backup_path"]).read_bytes() == prior
        else:
            assert result["backup_path"] is None
            assert not (folder / "History").exists()
        assert not list(folder.glob(".cl-*.tmp"))


def test_native_selection_cancellation_and_same_source_target_are_safe(lab, monkeypatch):
    from backend.api import routes_customer_download as route

    original = internal_report()
    source = lab["root"] / "DL-2026-05-001-CR Report.docx"
    source.write_bytes(original)
    selections = iter((None, source))
    monkeypatch.setattr(route, "pick_customer_report_source", lambda: next(selections), raising=False)
    headers = {"Origin": "http://127.0.0.1", "X-ConnLab-Customer-Save": "1"}
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 49000)) as client:
        cancelled = client.post(TOOLS + "/select-local", headers=headers)
        assert cancelled.status_code == 200 and cancelled.json() is None
        refused = client.post(TOOLS + "/select-local", headers=headers)
        assert refused.status_code == 422
        assert source.read_bytes() == original
    assert not list(lab["settings"].data_dir.glob("cr-out-*"))


def test_native_destination_does_not_follow_a_replaced_source_folder(lab, monkeypatch):
    from backend.api import routes_customer_download as route

    folder = lab["root"] / "native-input"
    folder.mkdir()
    name = "DL-2026-05-001 Report.docx"
    source = folder / name
    original = internal_report()
    source.write_bytes(original)
    monkeypatch.setattr(route, "pick_customer_report_source", lambda: source)
    headers = {"Origin": "http://127.0.0.1", "X-ConnLab-Customer-Save": "1"}
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 49000)) as client:
        inspected = client.post(TOOLS + "/select-local", headers=headers)
        assert inspected.status_code == 200, inspected.text
        base = TOOLS + "/inputs/" + inspected.json()["input_id"]
        moved = folder.rename(folder.with_name("renamed source folder"))
        folder.mkdir()
        target = folder / "DL-2026-05-001-CR Report.docx"
        target.write_bytes(b"unrelated existing report")
        assert client.post(base + "/destination", headers=headers, json={}).status_code == 422
        assert target.read_bytes() == b"unrelated existing report"
        assert (moved / name).read_bytes() == original


def test_direct_overwrite_refuses_an_identified_internal_document_at_the_customer_name(lab, monkeypatch):
    from backend.api import routes_customer_download as route

    folder = lab["root"] / "native-input"
    folder.mkdir()
    source = folder / "DL-2026-05-001 Report.docx"
    target = folder / "DL-2026-05-001-CR Report.docx"
    original = internal_report()
    source.write_bytes(original)
    target.write_bytes(original)
    monkeypatch.setattr(route, "pick_customer_report_source", lambda: source)
    (lab["settings"].templates_dir / "E-4515 Customer Report.docx").write_bytes(b"Word boundary")
    pending = []
    jobs = ToolsCustomerReportJobService(
        generator=ToolsService(customer_report_writer=WordBoundary(), office_protector=None),
        dispatch=pending.append,
    )
    app.dependency_overrides[deps.get_tools_customer_report_job_service] = lambda: jobs
    headers = {"Origin": "http://127.0.0.1", "X-ConnLab-Customer-Save": "1"}
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 49000)) as client:
        view = client.post(TOOLS + "/select-local", headers=headers).json()
        base = TOOLS + "/inputs/" + view["input_id"]
        destination = client.post(base + "/destination", headers=headers, json={}).json()
        assert destination["exists"]
        refused = client.post(base + "/generate", headers=headers, json={
            "decisions": view["decisions"], "destination_id": destination["id"],
            "replace": True, "archive_previous": False,
        })
        assert refused.status_code == 422, refused.text
        assert "internal report" in refused.json()["detail"].lower()
        assert not pending
        assert target.read_bytes() == original and source.read_bytes() == original


class WordBoundary:
    def generate_customer_report(self, *, source_path, template_path, output_path, lineage_sha256, progress=None):
        assert len(lineage_sha256) == 64
        document = Document(source_path)
        document.core_properties.identifier = lineage_sha256
        document.paragraphs[0].insert_paragraph_before("Draft review required before use")
        document.paragraphs[1].insert_paragraph_before().add_run(NOTICE).font.highlight_color = WD_COLOR_INDEX.YELLOW
        document.save(output_path)
        return output_path


@pytest.mark.parametrize("registered", [False, True])
def test_one_click_download_keeps_source_and_registered_folder_and_reuses_only_its_own_choices(lab, registered):
    (lab["settings"].templates_dir / "E-4515 Customer Report.docx").write_bytes(b"Word boundary")
    pending = []
    converter = ToolsService(customer_report_writer=WordBoundary(), office_protector=None)
    jobs = ToolsCustomerReportJobService(generator=converter, dispatch=pending.append, read_notices=read_customer_notices)
    app.dependency_overrides[deps.get_tools_customer_report_job_service] = lambda: jobs
    content = internal_report()
    digest = sha256(content).hexdigest()
    client = lab["client"]
    if registered:
        source, _ = official_report(lab)
        source.write_bytes(content)
        def inspect():
            return client.post(INSPECT_PROJECT, json={"source_sha256": digest})
    else:
        def inspect():
            return client.post(TOOLS + "/inspect", files={"file": ("DL-2026-05-001 Report.docx", content)})
    response = inspect()
    assert response.status_code == 200, response.text
    view = response.json()
    assert view["source_sha256"] == digest and view["decisions"] == {}
    sample = next(field for field in view["fields"] if field["kind"] == "sample")
    confirmation = TOOLS + "/inputs/" + view["input_id"] + "/generate"
    assert client.post(confirmation, json={"decisions": {}}).status_code == 422
    assert not pending
    decisions = {sample["id"]: "keep"}
    started = client.post(confirmation, json={"decisions": decisions})
    assert started.status_code == 202, started.text
    assert client.post(confirmation, json={"decisions": decisions}).json()["operation_id"] == started.json()["operation_id"]
    assert len(pending) == 1
    pending.pop()()
    url = TOOLS + "/jobs/" + started.json()["operation_id"]
    status = client.get(url).json()
    assert status["status"] == "completed" and status["notices"] == [NOTICE], status
    assert not list(lab["settings"].data_dir.glob("cr-input-*"))
    assert not list(lab["settings"].data_dir.glob("cr-out-*/prepared.docx"))
    for _ in range(2):
        result = client.get(url + "/download")
        assert result.status_code == 200
        assert "-CR" in result.headers["content-disposition"]
        downloaded = Document(BytesIO(result.content))
        assert downloaded.core_properties.identifier == digest
        row = downloaded.tables[0].rows[1]
        assert [c.text for c in row.cells] == ["Fixture PCB", "PCB-19", "Copper Alloy"]
    repeated = inspect()
    assert repeated.json()["decisions"] == decisions
    cancel = TOOLS + "/inputs/" + repeated.json()["input_id"]
    assert client.delete(cancel).status_code == 204
    assert client.post(cancel + "/generate", json={"decisions": decisions}).status_code == 410
    assert not list(lab["settings"].data_dir.glob("cr-input-*"))
    if registered:
        assert list(source.parent.glob("*.docx")) == [source]
        assert source.read_bytes() == content
        # Another application or operator edited the registered source after inspection.
        next_input = inspect().json()["input_id"]
        extra = Document(source)
        extra.add_paragraph("new revision")
        extra.save(source)
        changed = client.post(TOOLS + "/inputs/" + next_input + "/generate", json={"decisions": decisions})
        assert changed.status_code == 409
        assert not pending


def test_working_copy_returns_source_scoped_choices_and_actual_review_notices(lab, monkeypatch):
    monkeypatch.setattr(deps, "CustomerReportDocumentGateway", WordBoundary)
    (lab["settings"].templates_dir / "E-4515 Customer Report.docx").write_bytes(internal_report())
    source = upload(lab, content=internal_report()).json()["sources"][0]
    client = lab["client"]
    working = client.post(BASE + "/base", json={"source_id": source["source_id"], "expected_revision": 1}).json()
    output = working["outputs"][-1]
    request = {"expected_revision": working["revision"], "output_id": output["output_id"],
               "output_sha256": output["artifact"]["sha256"]}
    inspected = client.post(BASE + "/customer/inspect", json=request)
    assert inspected.status_code == 200, inspected.text
    view = inspected.json()
    assert view["decisions"] == {}
    key = next(item["id"] for item in view["fields"] if item["kind"] == "sample")
    decisions = {key: "omit"}
    generated = client.post(BASE + "/customer/generate", json={**request, "customer_decisions": decisions})
    assert generated.status_code == 200, generated.text
    new_state = generated.json()
    customer = new_state["customer_outputs"][-1]
    assert customer["parent_output_id"] == output["output_id"] and customer["review_notices"] == [NOTICE]
    assert len(Document(BytesIO(client.get(customer["download_url"]).content)).tables[0].rows) == 1
    assert len(Document(BytesIO(client.get(output["download_url"]).content)).tables[0].rows) == 2
    assert client.post(BASE + "/customer/inspect", json={**request, "expected_revision": new_state["revision"]}).json()["decisions"] == decisions
    assert client.post(BASE + "/customer/inspect", json={**request, "output_sha256": "0" * 64}).status_code == 409


def test_project_customer_review_keeps_existing_short_filename(lab):
    internal, _ = official_report(lab)
    original = internal_report()
    internal.write_bytes(original)
    legacy = internal.with_name("DL-2026-05-001-CR Customer Report.docx")
    existing = b"existing customer report"
    legacy.write_bytes(existing)

    client = lab["client"]
    synchronized = client.post(BASE + "/live/sync", json={})
    assert synchronized.status_code == 200, synchronized.text
    state = synchronized.json()
    output = state["outputs"][-1]
    inspected = client.post(BASE + "/customer/inspect", json={
        "expected_revision": state["revision"], "output_id": output["output_id"],
        "output_sha256": output["artifact"]["sha256"], "select_samples": True,
    })

    assert inspected.status_code == 200, inspected.text
    destination = inspected.json()["customer_destination"]
    assert destination["file_name"] == legacy.name
    assert destination["existing_sha256"] == sha256(existing).hexdigest()
    assert set(internal.parent.glob("*.docx")) == {internal, legacy}
    assert internal.read_bytes() == original
    assert legacy.read_bytes() == existing


@pytest.mark.parametrize("archive_previous", [True, False], ids=["archive", "direct"])
def test_project_sample_review_binds_each_save_to_the_checked_customer_file(lab, monkeypatch, archive_previous):
    monkeypatch.setattr(deps, "CustomerReportDocumentGateway", WordBoundary)
    (lab["settings"].templates_dir / "E-4515 Customer Report.docx").write_bytes(internal_report())
    internal, local = official_report(lab)
    document = Document(BytesIO(internal_report()))
    for cell, value in zip(document.tables[0].add_row().cells, ("Board connector", "DUT-01", "C11000")):
        cell.text = value
    document.save(internal)
    original = internal.read_bytes()
    client = lab["client"]
    synchronized = client.post(BASE + "/live/sync", json={})
    assert synchronized.status_code == 200, synchronized.text
    state = synchronized.json()
    output = state["outputs"][-1]
    request = {"expected_revision": state["revision"], "output_id": output["output_id"],
               "output_sha256": output["artifact"]["sha256"], "select_samples": True}

    def inspect():
        checked = client.post(BASE + "/customer/inspect", json=request)
        assert checked.status_code == 200, checked.text
        return checked.json()

    view = inspect()
    destination = view["customer_destination"]
    assert destination["file_name"] == "DL-2026-05-001-CR Old Connector Qualification Testing Report_Rev_A.docx"
    assert destination["existing_sha256"] is None
    assert [row["description"] for row in view["samples"]] == ["Fixture PCB", "Board connector"]
    fixture, board = [row["decision_id"] for row in view["samples"]]
    assert view["decisions"] == {fixture: "keep", board: "keep"}
    target = internal.parent / destination["file_name"]
    assert not target.exists()
    decisions = {fixture: "omit", board: "keep"}
    save = {"customer_decisions": decisions, "customer_destination_token": destination["token"]}
    assert client.post(BASE + "/customer/generate", json={**request, **save, "archive_previous": False}).status_code == 409
    assert not target.exists()
    generated = client.post(BASE + "/customer/generate", json={**request, **save})
    assert generated.status_code == 200, generated.text
    first = generated.json()
    assert first["customer_outputs"][-1]["artifact"]["file_name"] == target.name
    assert first["live"]["customer_target"]["file_name"] == target.name
    assert [row.cells[0].text for row in Document(target).tables[0].rows] == ["Description", "Board connector"]
    assert internal.read_bytes() == original

    request["expected_revision"] = first["revision"]
    repeated = inspect()
    assert repeated["decisions"] == decisions
    before = repeated["customer_destination"]
    old = b"operator changes after review"
    target.write_bytes(old)
    replace = {"customer_decisions": decisions, "customer_destination_token": before["token"],
               "replace_customer_sha256": before["existing_sha256"]}
    if not archive_previous:
        replace["archive_previous"] = False
    stale = client.post(BASE + "/customer/generate", json={**request, **replace})
    assert stale.status_code == 409 and target.read_bytes() == old
    refreshed = inspect()["customer_destination"]
    assert refreshed["token"] != before["token"]
    replace["replace_customer_sha256"] = refreshed["existing_sha256"]
    assert client.post(BASE + "/customer/generate", json={**request, **replace}).status_code == 409
    assert target.read_bytes() == old
    replace["customer_destination_token"] = refreshed["token"]

    if not archive_previous:
        for incomplete in (
            {"customer_destination_token": None},
            {"replace_customer_sha256": None},
            {"select_samples": False},
        ):
            assert client.post(BASE + "/customer/generate", json={**request, **replace, **incomplete}).status_code == 409
            assert target.read_bytes() == old

        target.write_bytes(original)
        internal_at_target = inspect()["customer_destination"]
        blocked = client.post(BASE + "/customer/generate", json={
            **request, **replace, "customer_destination_token": internal_at_target["token"],
            "replace_customer_sha256": internal_at_target["existing_sha256"],
        })
        assert blocked.status_code == 422, blocked.text
        assert target.read_bytes() == original
        target.write_bytes(old)
        refreshed = inspect()["customer_destination"]
        replace.update(customer_destination_token=refreshed["token"], replace_customer_sha256=refreshed["existing_sha256"])

    history = local / "History" / "Report"
    before_history = {item: item.read_bytes() for item in history.rglob("*.docx")}
    saved = client.post(BASE + "/customer/generate", json={**request, **replace})
    assert saved.status_code == 200, saved.text
    assert [row.cells[0].text for row in Document(target).tables[0].rows] == ["Description", "Board connector"]
    after_history = {item: item.read_bytes() for item in history.rglob("*.docx")}
    assert all(after_history[item] == content for item, content in before_history.items())
    assert [content for item, content in after_history.items() if item not in before_history] == ([old] if archive_previous else [])
    assert internal.read_bytes() == original
