"""Exercise report restart and installed Word with a disposable lab."""

from base64 import b64decode
from hashlib import sha256
from io import BytesIO
import json
import logging
from pathlib import Path
import re
import subprocess
import sys
from unittest.mock import patch
from uuid import uuid4
from xml.etree import ElementTree
from zipfile import ZipFile

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt
from fastapi.testclient import TestClient
from openpyxl import load_workbook
import pdfplumber
import pytest

from backend.api.dependencies import get_session, get_settings
from backend.api.main import app
from backend.domain import ApplicationForm, FileAsset, FileAssetType, LtrRecord, LtrStatus
from backend.infrastructure.files.report_authoring_assets import readable_word_bytes
from backend.infrastructure.office.report_authoring.chapters import WordChapters
from backend.infrastructure.office.report_authoring.temperature_chart import insert_temperature_chart
from backend.infrastructure.office.report_authoring.visual_preview import WordReportPreview
from backend.infrastructure.storage.database import create_database_engine, create_session_factory
from backend.infrastructure.storage.repositories.intake import ApplicationFormRepository
from backend.infrastructure.storage.repositories.records import FileAssetRepository, LtrRecordRepository
from backend.shared.config import Settings
from tests.integration.test_internal_authoring import action, enter
from tests.integration.test_live_report import edit as chapter_edit
from tests.integration.test_report_preview_api import PREVIEW, request
from tests.integration.test_results_worksheet import PLAN
from tests.integration.test_worksheet_adoption import empty, lab, ok, original
from tests.fixtures.real_style_application_forms import build_real_style_application_form
from tests.unit.report_authoring.test_batch_document import picture
from tests.unit.report_authoring.test_temperature_chart import analysis


PURPOSE = "One way report restart verification"
UPDATED = "Verified after removing the ordinary output"
APPENDIX = "Appendix X Native Measurement Evidence"
PHOTO = picture('green')
RESULT = "No visible damage after test"
COMMENT = "Observed by the engineer"
CHART_TITLE = "Temperature Rise vs Applied Current"
SAMPLE_NAME = 'Acceptance sample connector'
PART_NUMBER = 'VALID-CUSTOMER-PN-1'
PRIVATE_MARKER = 'ConfidentialFixtureMarker'
BASE = PREVIEW.removesuffix('/preview')
APPLICATION = '/api/projects/P1/project-folder/application-form/write-back'


def test_adopted_historical_purpose_survives_cancelling_other_content_and_losing_source(lab):
    empty(lab)
    client = lab["client"]
    state = enter(client)
    reference = lab["root"] / "earlier-report.docx"
    report = Document(lab["template"])
    reports = WordChapters()
    purpose = next(chapter for chapter in reports.inspect(lab["template"]) if chapter["number"] == 1)
    reports.apply(lab["template"], reference, purpose["id"],
                  [{"id": purpose["blocks"][0]["id"], "text": "Selected historical project purpose"}])
    report = Document(reference)
    report.add_paragraph("Unselected last page")
    report.save(reference)
    raw = reference.read_bytes()
    base = PREVIEW.removesuffix("/preview")

    def choose():
        return ok(client.post(base + "/reference-review", data={"expected_revision": state["revision"]},
                              files={"file": (reference.name, raw)}))["source_id"]

    def request_fields(source_id):
        return {"mode": "import", "source_id": source_id, "expected_revision": state["revision"],
                "output_id": state["outputs"][-1]["output_id"]}

    first = choose()
    assert client.delete(f"{base}/reference-review/{first}").is_success
    assert client.post(base + "/project-information/preview", json=request_fields(first)).status_code == 404
    chosen = choose()
    fields = request_fields(chosen)
    preview = ok(client.post(base + "/project-information/preview", json=fields))
    assert any(item["id"] == "reuse.purpose" for item in preview["changes"])
    saved = ok(client.post(base + "/project-information/apply", json={
        **fields, "preview_sha256": preview["preview_sha256"], "selected": ["reuse.purpose"],
    }))
    reference.unlink()
    with TestClient(app) as restarted:
        current = enter(restarted)
        assert current["revision"] == saved["revision"]
        output = current["outputs"][-1]
        result = Document(BytesIO(restarted.get(output["download_url"]).content))
        assert "Selected historical project purpose" in result._element.xml
        assert "Unselected last page" not in result._element.xml
    assert not list((lab["settings"].data_dir / "report_authoring_assets").rglob("*.docx"))


def publish(client, state):
    target = ok(action(client, "inspect-output", state))
    assert not target["exists"]
    ok(action(client, "generate", state, request_id=str(uuid4()), target_review=target["target_review"]))
    return target["file_name"]


def configure_customer_test_templates(internal, templates):
    section = internal.sections[0]
    section.different_first_page_header_footer = True
    table = section.first_page_header.add_table(rows=5, cols=4, width=Pt(430))
    table.cell(0, 1).text = 'LABORATORY TEST REPORT'
    table.cell(2, 0).text = 'DL-2026-05-001'
    table.cell(2, 1).text = '2026-06-11'
    table.cell(2, 2).text = '2026-06-01 to 2026-06-10'
    table.cell(4, 1).text = 'Connector qualification'
    section.first_page_footer.paragraphs[0].text = 'E-3707'
    first = next(item for item in internal.paragraphs if item.text == '6. TEST RESULTS')
    heading = first.insert_paragraph_before('3. SAMPLE DESCRIPTION', style='Heading 1')
    sample = internal.add_table(rows=2, cols=4)
    for row, values in zip(sample.rows, [
        ('Description', 'Part No.', 'Base Material', 'Housing Material'),
        (SAMPLE_NAME, PART_NUMBER, 'Copper Alloy', 'High Temperature Resin'),
    ], strict=True):
        for cell, value in zip(row.cells, values, strict=True):
            cell.text = value
    heading._p.addnext(sample._tbl)
    first.insert_paragraph_before('4. TEST DESCRIPTION', style='Heading 1')
    first.insert_paragraph_before('Visual inspection of the product')
    first.insert_paragraph_before('5. TEST METHODS/REQUIREMENTS', style='Heading 1')
    first.insert_paragraph_before('Inspect against the approved specification')
    internal.add_paragraph('8. REVISION RECORD', style='Heading 1')
    internal.add_paragraph('Note: Each new revision replaces/supersedes all previous revisions.')

    customer = Document()
    customer.add_paragraph('Customer qualification cover')
    customer.add_section()
    section = customer.sections[0]
    section.different_first_page_header_footer = True
    cover = section.first_page_header.add_table(rows=5, cols=3, width=Pt(430))
    cover.cell(0, 1).text = 'CUSTOMER TEST REPORT'
    cover.cell(2, 0).text = 'WW-XXXX-YY-ZZZ'
    continuation = section.header.add_table(rows=1, cols=1, width=Pt(430))
    continuation.cell(0, 0).text = 'Report No. XX-YY-ZZZ'
    section.footer.paragraphs[0].text = 'E-4515'
    customer.save(templates / 'E-4515_F Customer Test Report.docx')


def migrate_report_with_measurements(lab, *, for_customer=False):
    earlier = original(lab)
    document = Document(earlier)
    lead = document.paragraphs[0]
    lead.insert_paragraph_before('1. PURPOSE', style='Heading 1')
    lead.insert_paragraph_before('Approved starting purpose')
    lead.insert_paragraph_before('2. CONCLUSIONS', style='Heading 1')
    lead.insert_paragraph_before('Engineering assessment')
    if for_customer:
        lead.text = 'Test observations are recorded in Section 6.'
        configure_customer_test_templates(document, lab['template'].parent)
    result = next(table for table in document.tables if len(table.columns) == 6)
    if for_customer:
        for row in result.rows:
            row._tr.get_or_add_trPr().append(OxmlElement('w:cantSplit'))
    document.save(lab['template'])
    result.cell(1, 4).text = RESULT
    result.cell(1, 5).text = COMMENT
    document.add_heading(APPENDIX, level=1)
    document.add_picture(BytesIO(PHOTO))
    photograph = document.paragraphs[-1]._p
    region = OxmlElement('w:sdt')
    properties = OxmlElement('w:sdtPr')
    tag = OxmlElement('w:tag')
    tag.set(qn('w:val'), 'connlab-report-result:temperature-1')
    properties.append(tag)
    region.append(properties)
    content = OxmlElement('w:sdtContent')
    content.append(OxmlElement('w:p'))
    region.append(content)
    document._element.body.insert(-1, region)
    if for_customer:
        equipment = next(item for item in document.paragraphs if item.text == '7. TEST EQUIPMENT')
        text_note = equipment.insert_paragraph_before(f'#. Internal use only {PRIVATE_MARKER}')
        text_note._p.addprevious(photograph)
        equipment._p.addprevious(region)
    draft = lab['root'] / 'with-native-chart.docx'
    document.save(draft)
    assembled = lab['root'] / 'assembled-migration-input.docx'
    insert_temperature_chart(draft, assembled, analysis(), 'connlab-report-result:temperature-1')
    earlier.write_bytes(assembled.read_bytes())
    client = lab['client']
    state = enter(client)
    choice = dict(choice='project', file_name=earlier.name, sha256=sha256(earlier.read_bytes()).hexdigest())
    preview = ok(action(client, 'migration-preview', state, **choice))
    state = ok(action(client, 'adopt-internal', state, **choice, review=preview['review']))
    assert state['live']['structured_content']
    earlier.unlink()
    draft.unlink()
    assembled.unlink()
    return earlier.parent, state


def verify_measurements(path):
    document = Document(path)
    assert APPENDIX in document._element.xml
    assert RESULT == next(table for table in document.tables if len(table.columns) == 6).cell(1, 4).text
    with ZipFile(path) as package:
        assert PHOTO in [package.read(name) for name in package.namelist() if name.startswith('word/media/')]
        chart = next(name for name in package.namelist() if name.startswith('word/charts/') and name.endswith('.xml'))
        namespace = 'http://schemas.openxmlformats.org/drawingml/2006/chart'
        assert ElementTree.fromstring(package.read(chart)).find(f'{{{namespace}}}externalData') is not None
        workbook = next(name for name in package.namelist() if name.endswith('.xlsx'))
        with BytesIO(package.read(workbook)) as data:
            book = load_workbook(data, data_only=True)
            try:
                assert book.active['A3'].value == 10
                assert book.active['D4'].value == pytest.approx(8)
            finally:
                book.close()


def register_request_for_recovery(lab, folder):
    (folder / 'Submitted Material').mkdir()
    original = build_real_style_application_form(lab['root'] / 'registered-request.docx')
    document = Document(original)
    registered = document.add_table(rows=1, cols=2)
    registered.cell(0, 0).text = 'Lab Test Request Number'
    registered.cell(0, 1).text = 'DL-2026-05-001'
    document.save(original)
    with lab['factory'].begin() as session:
        LtrRecordRepository(session).create(LtrRecord('request-ltr', 'P1', 'DL-2026-05-001', LtrStatus.REGISTERED))
        ApplicationFormRepository(session).create(ApplicationForm('request-1', 'P1', 'E-3718', 'H',
            'Alice Requestor', project_number='PRJ-038-A'))
        FileAssetRepository(session).create(FileAsset('request-asset', 'P1', FileAssetType.APPLICATION_FORM,
            original, original_name=original.name, source_role='selected_application_form',
            sha256=sha256(original.read_bytes()).hexdigest()))


def ordinary_customer_request(state):
    source = state['outputs'][-1]
    return dict(expected_revision=state['revision'], output_id=source['output_id'],
                output_sha256=source['artifact']['sha256'], select_samples=True, temperature_result_ids=[])


def generate_customer_without_internal_output(client, state, folder):
    internal = folder / state['outputs'][-1]['file_name']
    assert not internal.exists()
    identity = ordinary_customer_request(state)
    review = ok(client.post(BASE + '/customer/inspect', json=identity))
    target = review['customer_destination']
    assert not target['existing_sha256']
    assert any(field.get('part_number') == PART_NUMBER for field in review['fields'])
    saved = ok(client.post(BASE + '/customer/generate', json={**identity,
        'customer_decisions': review['decisions'], 'customer_destination_token': target['token']}))
    customer = saved['customer_outputs'][-1]
    output = folder / customer['file_name']
    assert output.name == target['file_name'] and not internal.exists()
    assert sha256(output.read_bytes()).hexdigest() == customer['artifact']['sha256']
    assert client.get(customer['download_url']).content == output.read_bytes()
    assert not ok(client.get(BASE + '/delivery'))['can_save']
    return saved, customer, output


def verify_customer_report(path, purpose, pdf_path):
    raw = path.read_bytes()
    with readable_word_bytes(raw) as readable:
        document = Document(BytesIO(readable))
        assert len(document.sections) == 2
        assert PRIVATE_MARKER not in document._element.xml
        assert any(table.cell(2, 0).text == 'DL-2026-05-001-CR' for table in document.sections[0].first_page_header.tables)
        assert any(RESULT in cell.text and COMMENT in row.cells[-1].text
                   for table in document.tables for row in table.rows for cell in row.cells)
    opened = WordReportPreview().render(raw, review={'changed_text_anchors': [purpose]})
    assert opened['changed_locations'][0]['pages']
    pdf_data = opened['content']
    pdf_path.write_bytes(pdf_data)
    with pdfplumber.open(BytesIO(pdf_data)) as pdf:
        visible = ' '.join(' '.join((page.extract_text(use_text_flow=True) or '').split()) for page in pdf.pages)
        visible = re.sub(r'(?<=-)\s+(?=[A-Z0-9])', '', visible)
        absent = [value for value in (purpose, SAMPLE_NAME, PART_NUMBER, RESULT, CHART_TITLE, 'DL-2026-05-001-CR')
                  if value not in visible]
        assert not absent, f'Customer report did not show {absent}. Visible text: {visible}'
        assert PRIVATE_MARKER not in visible and '7. TEST EQUIPMENT' not in visible
        assert any(page.images for page in pdf.pages)


def test_migrated_measurements_no_longer_use_earlier_assets(lab, caplog, monkeypatch):
    caplog.set_level(logging.INFO, logger='connlab.office')
    folder, state = migrate_report_with_measurements(lab)
    assets = lab['settings'].data_dir / 'report_authoring_assets'
    assert list(assets.rglob('*.docx'))
    assets.rename(assets.with_name('old-assets'))
    output = folder / publish(lab['client'], state)
    verify_measurements(output)
    assert not list(assets.rglob('*.docx'))

    blocked = action(lab['client'], 'migration-preview', state, choice='project',
                     file_name='Sensitive historical filename.docx', sha256='1' * 64)
    assert blocked.status_code == 409
    logs = lab['root'] / 'support-logs'
    logs.mkdir()
    (logs / 'connlab.log').write_text(caplog.text, encoding='utf-8')
    monkeypatch.setattr('backend.api.routes_diagnostics.log_destination', lambda: (logs, None))
    result = lab['client'].get('/api/support/diagnostics')
    assert result.is_success
    with ZipFile(BytesIO(result.content)) as archive:
        def read_trace(name):
            raw = archive.read(f'{name}-trace.jsonl').decode()
            assert APPENDIX not in raw and RESULT not in raw and 'Sensitive historical filename' not in raw
            return [json.loads(line) for line in raw.splitlines()]

        migration = read_trace('report-migration')
        assert any(row['phase'] == 'report_content_extraction' and row['status'] == 'passed' for row in migration)
        failure = next(row for row in migration if row['phase'] == 'report_content_transfer' and row['status'] == 'failed')
        assert failure['operation_id'] and failure['source_mode'] == 'project' and failure.get('error')
        generation = read_trace('report-generation')
        assert any(row['phase'] == 'report_output_generation' and row['status'] == 'passed' and row['operation_id']
                   for row in generation)


@pytest.mark.office_integration
def test_installed_word_rebuilds_after_disabling_old_storage_and_process_restart(lab):
    folder, migrated = migrate_report_with_measurements(lab, for_customer=True)
    register_request_for_recovery(lab, folder)
    client = lab["client"]
    state = ok(chapter_edit(client, migrated, PURPOSE))
    state, _, old_customer = generate_customer_without_internal_output(client, state, folder)
    old_output = folder / publish(client, state)
    assert PURPOSE in Document(old_output)._element.xml
    verify_measurements(old_output)
    old_pdf = old_output.with_suffix('.pdf')
    preview = ok(client.post(PREVIEW, json=request(lab)))
    old_pdf.write_bytes(b64decode(preview['content_base64']))
    with pdfplumber.open(old_pdf) as document:
        assert len(document.pages) == preview['page_count']
        assert any(PURPOSE in page.extract_text() for page in document.pages)
    old_output.unlink()
    old_pdf.unlink()
    old_customer.unlink()
    assert not any(folder.glob('*.docx')) and not any(folder.glob('*.pdf'))
    authority = lab["settings"].data_dir / "report_authoring_assets"
    assert list(authority.rglob('*.docx'))
    authority.rename(authority.with_name("disabled_report_authoring_assets"))
    client.close()
    lab["factory"].kw["bind"].dispose()

    reopened = subprocess.run(
        [sys.executable, "-m", "tests.integration.test_word_one_way_output", str(lab["root"]), str(folder)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=360,
    )
    assert reopened.returncode == 0, reopened.stdout + reopened.stderr
    assert (lab["root"] / "after-restart.pdf").read_bytes().startswith(b"%PDF-")
    assert (lab['root'] / 'customer-after-restart.pdf').read_bytes().startswith(b'%PDF-')
    assert UPDATED in Document(old_output)._element.xml
    assert not list(authority.rglob("*.docx"))


def reopen(root: Path, folder: Path):
    settings = Settings(root / "data", root / "projects", root / "templates", root / "connlab.sqlite3",
                        output_root=root)
    engine = create_database_engine(settings)
    factory = create_session_factory(engine)

    def session():
        with factory() as db:
            try:
                yield db
                db.commit()
            except Exception:
                db.rollback()
                raise

    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_settings] = lambda: settings
    try:
        with patch("backend.infrastructure.files.downloaded_internal_report_source.user_downloads_directory",
                   return_value=root / "downloads"), TestClient(app) as client:
            matrix = ok(client.get(PLAN))
            assert matrix["matrix_id"] == "cmv-1" and matrix["groups"]
            state = enter(client)
            url, body = chapter_edit(client, state, UPDATED, send=False)
            outline = ok(client.get(url, params={"expected_revision": state["revision"]}))
            assert PURPOSE in str(outline)
            state = ok(client.post(url, json=body))
            state, customer, path = generate_customer_without_internal_output(client, state, folder)
            verified = ok(client.post(BASE + '/customer/check', json={
                'expected_revision': state['revision'], 'output_id': customer['output_id'],
                'output_sha256': customer['artifact']['sha256'], 'content_review_sha256': state['outputs'][-1]['artifact']['sha256'],
                'sensitive_terms': [PRIVATE_MARKER], 'disclosure_scope_confirmed': True,
            }))
            assert not any(item['code'] in {'missing_current_project_identity', 'sensitive_text'}
                           for item in verified['customer_outputs'][-1]['audit']['issues'])
            state = verified
            verify_customer_report(path, UPDATED, root / 'customer-after-restart.pdf')
            form_review = ok(client.post(APPLICATION + '/review', json={}))
            assert form_review['source'] == 'recovery' and form_review['can_create']
            recovered = ok(client.post(APPLICATION, json={'create': True, 'token': form_review['token'], 'fields': []}))
            assert Path(recovered['target_path']).read_bytes() == (root / 'registered-request.docx').read_bytes()
            preview = ok(client.post(PREVIEW, json=request({"factory": factory})))
            assert preview["page_count"] >= 1
            content = b64decode(preview["content_base64"])
            (root / "after-restart.pdf").write_bytes(content)
            with pdfplumber.open(BytesIO(content)) as pdf:
                assert len(pdf.pages) == preview["page_count"]
                visible = " ".join(" ".join(page.extract_text(use_text_flow=True).split()) for page in pdf.pages)
                missing = [text for text in (UPDATED, APPENDIX, RESULT, COMMENT, CHART_TITLE) if text not in visible]
                assert not missing, f'PDF did not show {missing}. Visible text: {visible}'
                assert any(page.images for page in pdf.pages)
            output = folder / publish(client, state)
            verify_measurements(output)
            reopened = WordReportPreview().render(output.read_bytes(), review={"changed_text_anchors": [UPDATED, APPENDIX]})
            assert reopened["changed_locations"][0]["pages"]
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


if __name__ == "__main__":
    reopen(Path(sys.argv[1]), Path(sys.argv[2]))
