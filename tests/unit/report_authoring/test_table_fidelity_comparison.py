"""Shared comparison behavior at chapter projection, Matrix sync and upload boundaries."""
from io import BytesIO
from types import SimpleNamespace

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from fastapi import UploadFile
import pytest

from backend.api.routes_report_chapters import inspect_patterns
from backend.application.report_authoring.table_comparison import compare_tables, retained_wording
from backend.infrastructure.office.report_authoring.chapters import WordChapters
from backend.infrastructure.office.report_authoring.matrix_sync import sync_matrix
from tests.unit.test_report_matrix_sync import apply_defaults, results
from tests.unit.test_test_report_document_gateway import _build_template, _report


@pytest.fixture
def working(tmp_path):
    template = Document(_build_template(tmp_path / "template.docx"))
    doc = Document(_build_template(tmp_path / "report.docx"))
    report = _report()
    apply_defaults(doc, template, report, initial=True)
    return doc, template, report


def _compare(tmp_path, doc, report):
    path = tmp_path / "word.docx"
    doc.save(path)
    chapters = WordChapters().inspect(path, table_objects=True)
    stamps = compare_tables(chapters, report.groups, "matrix", set())
    return {c["number"]: c for c in chapters}, stamps


def test_linked_method_keeps_the_same_field_and_review_identity_on_both_paths(working, tmp_path):
    doc, template, report = working
    table = doc.tables[2]
    table.cell(1, 3).text = "No detrimental condition *"
    table._tbl.addnext(doc.add_paragraph("*. Only for group 1.")._p)
    chapters, _ = _compare(tmp_path, doc, report)
    block = next(b for b in chapters[5]["blocks"] if b["kind"] == "table")
    assert "differences" not in block
    table.cell(1, 3).text = "No detrimental condition. *"
    chapters, stamps = _compare(tmp_path, doc, report)
    block = next(b for b in chapters[5]["blocks"] if b["kind"] == "table")
    difference, = block["differences"]
    assert difference["proposed"] == "No detrimental condition *"
    assert "impact" not in difference
    changes, _ = sync_matrix(doc, template, report)
    field, = changes[0]["fields"]
    assert difference["proposed"] == field["proposed"]
    assert retained_wording({**field, "chapter": 5}, "matrix", set(stamps.values()))
    table.cell(1, 3).text = "0.2 N*"
    chapters, _ = _compare(tmp_path, doc, report)
    difference, = chapters[5]["blocks"][0]["differences"]
    assert difference["proposed"] == "No detrimental condition*" and difference["impact"]


def test_missing_sample_quantity_row_has_a_structure_notice_and_matrix_comparison(working, tmp_path):
    doc, template, report = working
    table = doc.tables[1]._tbl
    table.remove(table.tr_lst[-1])
    chapters, _ = _compare(tmp_path, doc, report)
    assert "sample quantity" in chapters[4]["table_notice"].lower()
    changes, _ = sync_matrix(doc, template, report)
    assert any(c["id"] == "matrix:4" and c["blocking"] for c in changes)


@pytest.mark.parametrize("sample, test", [
    ("Sample quantity", "Contact Resistance Low Level (LLCR)"),
    ("Samples Qty. (sets)", "Low-level contact resistance"),
    ("Sample Size", "Low Level Contact Resistance (LLCR)"),
])
def test_unambiguous_aliases_preserve_report_names_and_evidence(working, tmp_path, sample, test):
    doc, template, report = working
    doc.tables[1].cell(-1, 0).text = sample
    doc.tables[1].cell(3, 0).text = test
    doc.tables[2].cell(2, 0).text = test
    results(doc)[0].cell(2, 4).text = "Retain"
    chapters, _ = _compare(tmp_path, doc, report)
    for number in (4, 5):
        assert "table_notice" not in chapters[number]
        assert not any(b.get("differences") for b in chapters[number]["blocks"])
    assert sync_matrix(doc, template, report) == ([], [])
    doc.tables[1].cell(-1, 1).text = "99"
    changes, _ = sync_matrix(doc, template, report)
    field, = changes[0]["fields"]
    sync_matrix(doc, template, report, {field["id"]})
    assert doc.tables[1].cell(-1, 0).text == sample
    assert doc.tables[1].cell(3, 0).text == test
    assert doc.tables[2].cell(2, 0).text == test
    assert results(doc)[0].cell(2, 4).text == "Retain"


def test_history_picker_hides_truncated_symbol_but_keeps_final_insertions(working):
    doc, _, _ = working
    table = doc.tables[2]
    condition = table.cell(1, 2).paragraphs[0]
    inserted = OxmlElement("w:ins")
    inserted.append(condition.runs[0]._r)
    condition._p.append(inserted)
    limit = table.cell(1, 3).paragraphs[0]
    limit.clear()
    symbol = OxmlElement("w:sym")
    symbol.set(qn("w:font"), "Symbol")
    symbol.set(qn("w:char"), "F0A3")
    limit.add_run()._r.append(symbol)
    limit.add_run("0.2 N")
    stream = BytesIO()
    doc.save(stream)
    stream.seek(0)
    history = UploadFile(filename="history.docx", file=stream)
    found = inspect_patterns("current", 5, [history], SimpleNamespace(project_context=lambda project: None))
    item, = [f for f in found if f.get("kind") == "method_table"]
    assert item["rows"][1][2:] == ["10x", ""]
    assert "0.2 N" not in str(item)
