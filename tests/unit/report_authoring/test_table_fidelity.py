"""Word table fidelity through the public chapter adapter."""
from copy import deepcopy
from zipfile import ZipFile

import pytest
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from backend.infrastructure.office.report_authoring.chapters import WordChapters


def _revision(name):
    node = OxmlElement("w:" + name)
    node.set(qn("w:author"), "Original author")
    node.set(qn("w:id"), "1")
    return node


def _inserted(paragraph, value):
    run = paragraph.add_run(value)
    ins = _revision("ins")
    ins.append(run._r)
    paragraph._p.append(ins)


def test_final_cells_skip_deleted_rows_and_tables_and_join_deleted_marks(tmp_path):
    source = tmp_path / "history.docx"
    doc = Document()
    doc.add_heading("5. TEST METHODS/REQUIREMENTS", 1)
    table = doc.add_table(3, 1)
    _inserted(table.cell(0, 0).paragraphs[0], "Item")
    table.cell(1, 0).text = "Hidden"
    table.rows[1]._tr.get_or_add_trPr().append(_revision("del"))
    p = table.cell(2, 0).paragraphs[0]
    p.add_run("Visual ")
    props = OxmlElement("w:rPr")
    props.append(_revision("del"))
    p._p.get_or_add_pPr().append(props)
    table.cell(2, 0).add_paragraph("inspection")
    deleted = doc.add_table(1, 1)
    deleted.cell(0, 0).text = "Old table"
    deleted.rows[0]._tr.get_or_add_trPr().append(_revision("del"))
    doc.save(source)
    chapter, = WordChapters().inspect(source)
    block, = chapter["blocks"]
    assert block["rows"] == [["Item"], ["Visual inspection"]]
    assert block["editable_cells"] == [[False], [False]]
    assert block["protection"] == [["revision"], ["revision"]]


def test_method_cells_retain_scripts_breaks_multiple_paragraphs_and_revisions(tmp_path):
    source, target = tmp_path / "original.docx", tmp_path / "saved.docx"
    doc = Document()
    doc.add_heading("5. TEST METHODS/REQUIREMENTS", 1)
    table = doc.add_table(1, 2)
    cell = table.cell(0, 0)
    p = cell.paragraphs[0]
    _inserted(p, "N")
    p.add_run("o leakage > 0.1×10").bold = True
    p.add_run("6").font.superscript = True
    p.add_run("nA").add_break()
    p.add_run("H")
    p.add_run("2").font.subscript = True
    p.add_run("O")
    cell.add_paragraph("Initial ≤ 0.25 mΩ", style="Caption")
    cell.add_paragraph("After ≤ 0.45 mΩ")
    table.cell(0, 1).paragraphs[0]._p.append(OxmlElement("w:fldSimple"))
    doc.add_heading("6. TEST RESULTS", 1)
    doc.add_paragraph("Unchanged result")
    doc.save(source)
    service = WordChapters()
    chapter, other = service.inspect(source)
    block, = chapter["blocks"]
    expected = "No leakage > 0.1×10⁶nA\u2028H₂O\nInitial ≤ 0.25 mΩ\nAfter ≤ 0.45 mΩ"
    assert block["rows"] == [[expected, ""]]
    assert block["editable_cells"] == [[True, False]]
    edit = {"id": block["id"], "rows": deepcopy(block["rows"])}
    assert not service.apply(source, target, chapter["id"], [edit])
    with ZipFile(source) as original, ZipFile(target) as saved:
        assert original.read("word/document.xml") == saved.read("word/document.xml")
    value = expected.replace("leakage", "current").replace("⁶", "⁷").replace("0.45", "0.40")
    edit["rows"][0][0] = value
    assert service.apply(source, target, chapter["id"], [edit])
    updated, retained = service.inspect(target)
    assert updated["blocks"][0]["rows"] == [[value, ""]]
    assert retained == other
    reopened = Document(target).tables[0].cell(0, 0)
    assert len(reopened.paragraphs) == 3
    assert reopened.paragraphs[1].style.name == "Caption"
    assert reopened._tc.xpath(".//w:ins/w:r/w:t/text()") == ["N"]
    assert reopened._tc.xpath('.//w:r[w:rPr/w:vertAlign[@w:val="superscript"]]/w:t/text()') == ["7"]
    assert reopened._tc.xpath('.//w:r[w:rPr/w:vertAlign[@w:val="subscript"]]/w:t/text()') == ["2"]
    assert len(reopened._tc.xpath(".//w:br")) == 1
    assert reopened.paragraphs[0].runs[0].bold
    edit["rows"][0][1] = "Overwrite"
    with pytest.raises(ValueError, match="protected"):
        service.apply(source, target, chapter["id"], [edit])


def test_add_remove_ordinary_cell_paragraphs_and_keep_styles(tmp_path):
    source, target = tmp_path / "original.docx", tmp_path / "saved.docx"
    doc = Document()
    doc.add_heading("4. TEST DESCRIPTION", 1)
    cell = doc.add_table(1, 1).cell(0, 0)
    cell.text = "Visual"
    cell.add_paragraph("Ω ≤ 5", style="Caption")
    doc.save(source)
    service = WordChapters()
    chapter, = service.inspect(source)
    block, = chapter["blocks"]
    edit = {"id": block["id"], "rows": [["Sample\nVisual\nΩ ≤ 5\nAfter\u2028test"]]}
    assert service.apply(source, target, chapter["id"], [edit])
    paragraphs = Document(target).tables[0].cell(0, 0).paragraphs
    assert [p.text for p in paragraphs] == ["Sample", "Visual", "Ω ≤ 5", "After\ntest"]
    assert paragraphs[2].style.name == "Caption"
    chapter, = service.inspect(target)
    block, = chapter["blocks"]
    assert service.apply(target, tmp_path / "short.docx", chapter["id"], [
        {"id": block["id"], "rows": [["Ω ≤ 5"]]},
    ])
    assert Document(tmp_path / "short.docx").tables[0].cell(0, 0).paragraphs[0].style.name == "Caption"


def test_historical_method_preview_reads_final_native_scripts_and_never_adopts_the_old_limit(tmp_path):
    from backend.infrastructure.office.report_authoring.project_word import prepare_word
    from tests.unit.report_authoring.test_project_word import apply
    from tests.unit.test_test_report_document_gateway import _build_template, _report

    template = _build_template(tmp_path / "approved.docx")
    source, target = tmp_path / "history.docx", tmp_path / "draft.docx"
    report = _report()
    apply(template, template, source, report, "standard")
    historical = Document(source)
    methods = historical.tables[2]
    method = methods.cell(1, 1)
    method.text = ""
    _inserted(method.paragraphs[0], "Reviewed method")
    method.add_paragraph("Procedure B")
    limit = methods.cell(1, 3)
    limit.text = "0.1×10"
    limit.paragraphs[0].add_run("6").font.superscript = True
    limit.paragraphs[0].add_run(" nA")
    historical.save(source)

    preview = prepare_word(source, template, None, report, "similar", None, {})
    choice, = [item for item in preview["changes"] if item["id"].startswith("reuse.method.")]
    assert choice["proposed"] == "Reviewed method\nProcedure B" and not choice["default"]
    assert "0.1×10⁶ nA" in choice["label"]
    apply(source, template, target, report, "similar", choices=lambda item: item == choice)
    saved = Document(target).tables[2]
    assert [p.text for p in saved.cell(1, 1).paragraphs] == ["Reviewed method", "Procedure B"]
    assert saved.cell(1, 3).text == report.groups[0].steps[0].requirement


def test_editing_revision_author_text_rejected_and_no_reassigned_authorship(tmp_path):
    doc = Document()
    doc.add_heading("5. TEST METHODS/REQUIREMENTS", 1)
    cell = doc.add_table(1, 1).cell(0, 0)
    p = cell.paragraphs[0]
    p.add_run("Applied to ")
    _inserted(p, "all contacts")
    source, target = tmp_path / "history.docx", tmp_path / "draft.docx"
    doc.save(source)
    service = WordChapters()
    chapter, = service.inspect(source)
    block, = chapter["blocks"]
    with pytest.raises(ValueError, match="tracked change"):
        service.apply(source, target, chapter["id"],
                      [{"id": block["id"], "rows": [["Applied to some contacts"]]}])
    assert service.inspect(source) == [chapter]


def test_import_method_selects_the_visible_row_and_round_trips_scripts_and_paragraphs(tmp_path):
    from backend.infrastructure.office.report_authoring.project_word import prepare_word
    from tests.unit.report_authoring.test_project_word import apply
    from tests.unit.test_test_report_document_gateway import _build_template, _report

    template = _build_template(tmp_path / "approved.docx")
    source, reference, target = tmp_path / "current.docx", tmp_path / "history.docx", tmp_path / "updated.docx"
    report = _report()
    apply(template, template, source, report, "standard")
    history = Document(source)
    methods = history.tables[2]
    # A visible row now has a different index from its physical XML row.
    old = deepcopy(methods.rows[1]._tr)
    old.get_or_add_trPr().append(_revision("del"))
    methods.rows[1]._tr.addprevious(old)
    p = methods.cell(1, 1).paragraphs[0]
    p.clear().add_run("Do not copy")
    method = methods.cell(2, 1)
    method.text = ""
    _inserted(method.paragraphs[0], "Inspect according to Procedure B")
    method._tc.tcPr.append(_revision("tcPrChange"))
    method.add_paragraph("After preconditioning")
    methods.cell(2, 2).text = "Old project condition"
    limit = methods.cell(2, 3)
    limit.text = "Leakage ≤ 0.1×10"
    limit.paragraphs[0].add_run("6").font.superscript = True
    limit.paragraphs[0].add_run(" nA")
    history.save(reference)
    preview = prepare_word(source, template, None, report, "import", None, {}, reference=reference)
    fields = {f["id"]: f for f in preview["changes"] if f["id"].startswith("reuse.method.")}
    assert all(not f["default"] for f in fields.values())
    assert fields["reuse.method.1.3"]["proposed"] == "Leakage ≤ 0.1×10⁶ nA"
    assert fields["reuse.method.1.1"]["proposed"] == "Inspect according to Procedure B\nAfter preconditioning"
    prepare_word(source, template, target, report, "import", {"reuse.method.1.1"}, {}, reference=reference)
    row = Document(target).tables[2].rows[1]
    assert len(row.cells[1].paragraphs) == 2
    assert row.cells[1].text == fields["reuse.method.1.1"]["proposed"]
    assert [cell.text for cell in row.cells[2:]] == [cell.text for cell in Document(source).tables[2].rows[1].cells[2:]]


def test_protection_feedback_follows_the_native_word_cell_decision(tmp_path):
    source = tmp_path / "mixed.docx"
    doc = Document()
    doc.add_heading("5. TEST METHODS", 1)
    table = doc.add_table(1, 5)
    cells = table.rows[0].cells
    cells[0].text = "Plain"
    cells[1].paragraphs[0].add_run()._r.append(OxmlElement("w:sym"))
    cells[2].paragraphs[0].add_run()._r.append(OxmlElement("w:fldChar"))
    cells[3].paragraphs[0].add_run("ABC").font.superscript = True
    cells[4].add_table(1, 1)
    doc.add_table(1, 1).cell(0, 0).text = "No warnings"
    doc.save(source)
    first, second = WordChapters().inspect(source)[0]["blocks"]
    assert first["editable_cells"] == [[True, False, False, False, False]]
    assert first["protection"] == [[None, "symbol", "field", "script", "nested"]]
    assert "protection" not in second
