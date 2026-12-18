from datetime import date
from types import SimpleNamespace

import pytest


def sections(rows, period="08/Dec/2026 to 14/Dec/2026"):
    return [
        {"number": 0, "blocks": [{"field_key": "dates_tested", "header_area": "first", "text": period}]},
        {"number": 7, "blocks": [{"kind": "table", "rows": [
            ["Item", "Manufacturer", "ID Number", "Last Cal.", "Cal. Due"], *rows]}]},
    ]


MICROSCOPE = ["Stereo Microscope", "Nikon (SMZ645)", "DG-L-0002", "Not calibrated", "Not applicable"]
CHAMBER = ["Thermal shock chamber", "Votsch (VT 7012 S2)", "DG-Q-0190", "29-Dec-2025", "28-Dec-2026"]


@pytest.mark.parametrize("period", ["08/Dec/2026 to 14/Dec/2026", "8/Dec/2026~14/Dec/2026",
                                     "8/Dec/2026-28/Dec/2026", "2026-12-28", "28-Dec-2026"])
def test_003_equipment_if_due_on_last_day_can_be_released_even_when_expired_today(period):
    from backend.application.report_authoring.equipment_review import release_issues
    assert release_issues(sections([MICROSCOPE, CHAMBER], period)) == []


@pytest.mark.parametrize("rows", [
    [], [MICROSCOPE, [*MICROSCOPE[:2], "l-0002", *MICROSCOPE[3:]]],
    [[*CHAMBER[:3], "Not calibrated", "Not applicable"]],
    [[*CHAMBER[:3], "2024-12-01", "2025-12-02"]],
    [[*CHAMBER[:3], "2027-01-01", "2027-12-31"]],
    [[*CHAMBER[:3], "2026-12", "2027-01"]],
    [[*CHAMBER[:3], "2026-12-28", "2026-12-14"]],
    [["", *CHAMBER[1:]]],
])
def test_missing_duplicate_and_unsupported_dates_require_correction(rows):
    from backend.application.report_authoring.equipment_review import release_issues
    assert any(i["blocking"] and i["chapter"] == 7 for i in release_issues(sections(rows)))


def test_coverage_uses_test_period_and_flags_unknown_dates():
    from backend.application.report_authoring.equipment_review import release_issues
    assert release_issues(sections([CHAMBER], "TBD"))
    assert release_issues(sections([CHAMBER], "2026-12-23 to 2026-12-18"))
    assert release_issues(sections([CHAMBER], "25/Dec/2026 to 31/Dec/2026"))
    assert not release_issues([])


def test_equipment_recommendations_use_current_matrix_and_catalog_only():
    from backend.application.report_authoring.equipment_review import catalog_preview
    def catalog(row):
        return SimpleNamespace(equipment_name=row[0], manufacturer=row[1], equipment_id=row[2],
                               last_calibration_date=row[3], calibration_due_date=row[4], source_sheet="Equipment")
    rows = (catalog(MICROSCOPE), catalog(CHAMBER), catalog(["Signal generator", "Other", "Q-0909", "", ""]))
    context = {"steps": [{"test_item": name} for name in ("Visual Examination", "Thermal Shock", "Visual Examination")]}
    result = catalog_preview(context, sections([]), [], rows, today=date(2027, 3, 4))
    assert [i["id"] for i in result["candidates"]] == ["DG-L-0002", "DG-Q-0190"]
    assert "expired" in result["candidates"][1]["notice"].lower()
    assert "during" in result["candidates"][1]["notice"].lower()
    assert catalog_preview({"steps": []}, sections([]), [], rows, today=date.today())["candidates"] == []


def test_preserves_manual_runs_and_protects_rich_equipment_cells():
    from docx import Document
    from docx.oxml import OxmlElement
    from backend.infrastructure.office.equipment_report_table import replace_equipment_rows

    table = Document().add_table(rows=2, cols=5)
    for cell, value in zip(table.rows[1].cells, MICROSCOPE):
        cell.text = value
    table.cell(1, 1).paragraphs[0].add_run(" · verified").bold = True
    actual = tuple(cell.text for cell in table.rows[1].cells)
    replace_equipment_rows(table, (actual, tuple(CHAMBER)))
    assert table.cell(1, 1).paragraphs[0].runs[-1].bold
    table.cell(1, 0).paragraphs[0]._p.append(OxmlElement("w:fldSimple"))
    before = table._tbl.xml
    with pytest.raises(ValueError, match="protected Word content"):
        replace_equipment_rows(table, ())
    assert table._tbl.xml == before


@pytest.mark.parametrize("action", ["remove", "reorder", "prepend"])
def test_device_keeps_its_manual_runs_when_row_position_changes(action):
    from io import BytesIO
    from docx import Document
    from backend.infrastructure.office.equipment_report_table import replace_equipment_rows

    document = Document()
    table = document.add_table(rows=1, cols=5)
    for fields in (MICROSCOPE, CHAMBER):
        for cell, value in zip(table.add_row().cells, fields):
            cell.text = value
    table.cell(2, 1).paragraphs[0].add_run(" · verified").bold = True
    chamber = tuple(cell.text for cell in table.rows[2].cells)
    if action == "prepend":
        other = (*MICROSCOPE[:2], "DG-L-0003", *MICROSCOPE[3:])
        values = (other, tuple(MICROSCOPE), chamber)
    else:
        values = (chamber,) if action == "remove" else (chamber, tuple(MICROSCOPE))
    replace_equipment_rows(table, values)
    out = BytesIO()
    document.save(out)
    saved = Document(out).tables[0]
    assert tuple(tuple(c.text for c in row.cells) for row in saved.rows[1:]) == values
    maker = saved.cell(values.index(chamber) + 1, 1)
    assert [(r.text, r.bold) for r in maker.paragraphs[0].runs] == [(CHAMBER[1], None), (" · verified", True)]
