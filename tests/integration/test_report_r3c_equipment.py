"""Chapter 7 project equipment review uses isolated Word and catalog copies."""
from io import BytesIO
import json
from types import SimpleNamespace

from docx import Document
import pytest

from backend.api import dependencies as deps
from backend.infrastructure.office.test_report_document_gateway import TestReportDocumentGateway
from tests.integration.test_report_working_copy_api import BASE, adopt, official_report, section_lab, lab
from tests.unit.report_authoring.test_word_headers import form


@pytest.fixture
def equipment(section_lab, monkeypatch):
    source, folder = official_report(section_lab)
    doc = Document()
    section = doc.sections[0]
    section.footer.paragraphs[0].text = "E-3707"
    section.different_first_page_header_footer = True
    form(section.first_page_header, "DL-2026-05-001").cell(1, 2).text = "08/Dec/2026 to 14/Dec/2026"
    doc.add_paragraph("7. EQUIPMENTS")
    table = doc.add_table(rows=1, cols=5)
    for cell, value in zip(table.rows[0].cells, ("Item", "Manufacturer", "ID Number", "Last Cal.", "Cal. Due")):
        cell.text = value
    for cell, value in zip(table.add_row().cells, ("Microscope", "Manual brand", "DG-L-0002", "Not calibrated", "Not applicable")):
        cell.text = value
    doc.save(source)
    before = source.read_bytes()
    selection = Document()
    selection.add_paragraph("DG-Q-0190")
    selection.save(folder / "EquipmentID.docx")
    book = section_lab["root"] / "calibration.xlsx"
    book.write_bytes(b"test catalog identity")
    rows = [
        SimpleNamespace(equipment_id="DG-L-0002", equipment_name="Stereo Microscope", manufacturer="Nikon",
            last_calibration_date="Not calibrated", calibration_due_date="Not applicable", source_sheet="Equipment"),
        SimpleNamespace(equipment_id="DG-Q-0190", equipment_name="Thermal shock chamber", manufacturer="Votsch",
            last_calibration_date="2025-12-29", calibration_due_date="2026-12-28", source_sheet="Equipment"),
    ]
    reader = SimpleNamespace(read_equipment_calibrations=lambda: SimpleNamespace(resource_path=book, rows=rows))
    monkeypatch.setattr(deps, "ExternalExcelReadService", lambda resources: reader)
    monkeypatch.setattr(section_lab["writer"], "synchronize_equipment_list",
                        TestReportDocumentGateway().synchronize_equipment_list, raising=False)
    state = adopt(section_lab)
    client = section_lab["client"]
    url = BASE + "/working-copy/equipment"

    def preview():
        response = client.get(url, params={"expected_revision": state["revision"], "review": True})
        assert response.status_code == 200, response.text
        assert client.get(BASE).json() == state
        return response.json()

    def update(**kwargs):
        return client.post(url, data={
            "expected_revision": state["revision"], "expected_sha256": state["outputs"][-1]["artifact"]["sha256"],
            "report_ids": json.dumps(["L-0002", "DG-Q-0190", "q-0190"]), **kwargs,
        })

    def contents(response):
        assert response.status_code == 200, response.text
        output = response.json()["outputs"][-1]
        assert source.read_bytes() == before
        table = Document(BytesIO(client.get(output["download_url"]).content)).tables[-1]
        return [[cell.text for cell in row.cells] for row in table.rows[1:]]

    return preview, update, contents, rows, book


def test_keeps_manual_word_while_adding_equipment_in_a_single_project_update(equipment):
    _, update, contents, _, _ = equipment
    saved = contents(update())
    assert saved[0][1] == "Manual brand"
    assert saved[1] == ["Thermal shock chamber", "Votsch", "DG-Q-0190", "29-Dec-2025", "28-Dec-2026"]
    assert len(saved) == 2


def test_new_calibration_cycle_cannot_backfill_a_past_test(equipment):
    _, update, contents, rows, _ = equipment
    rows[1].last_calibration_date = "2026-12-29"
    rows[1].calibration_due_date = "2027-12-28"
    assert contents(update())[1][3:] == ["", ""]


def test_reviewed_catalog_changes_only_replace_after_explicit_selection(equipment):
    preview, update, contents, _, book = equipment
    choice = preview()
    assert choice["period"] == "08/Dec/2026 to 14/Dec/2026"
    assert choice["changes"][0]["id"] == "DG-L-0002"
    book.write_bytes(b"catalog changed")
    assert update(catalog_sha256=choice["catalog_sha256"], replace_reviewed=True).status_code == 409
    current = preview()
    saved = contents(update(catalog_sha256=current["catalog_sha256"], replace_reviewed=True))
    assert saved[0][1] == "Nikon"


def test_same_instrument_resolves_only_the_unique_cycle_that_covers_testing(equipment):
    _, update, contents, rows, _ = equipment
    later = SimpleNamespace(**vars(rows[1]))
    later.equipment_id = "Q-0190"
    later.last_calibration_date = "2026-12-29"
    later.calibration_due_date = "2027-12-28"
    rows.insert(0, later)
    assert contents(update())[1][3:] == ["29-Dec-2025", "28-Dec-2026"]


@pytest.mark.parametrize("attribute,value", [("manufacturer", "Other"), ("calibration_due_date", "2026-12-24")])
def test_conflicting_duplicate_id_cannot_choose_first_catalog_entry(equipment, attribute, value):
    _, update, _, rows, _ = equipment
    other = SimpleNamespace(**vars(rows[1]))
    setattr(other, attribute, value)
    rows.append(other)
    response = update()
    assert response.status_code == 409
    assert "DG-Q-0190" in response.json()["detail"]
