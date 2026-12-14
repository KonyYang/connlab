"""A position in the plan must not decide the measured quantity or the verdict."""
from dataclasses import replace

import pytest
from docx import Document
from openpyxl import load_workbook

from backend.application.matrix_result_intent import llcr_dataset_issue, llcr_intents, resistance_issue
from backend.application.report_authoring.plan_review import specification_review
from backend.domain.result_dataset_models import LlcrDatasetPayload
from backend.infrastructure.office.llcr_cr_specialized_record_workbook_gateway import (
    LlcrCrSpecializedRecordWorkbookGateway,
)
from backend.infrastructure.office.llcr_result_workbook_gateway import LlcrResultWorkbookGateway
from backend.infrastructure.office.test_report_document_gateway import TestReportDocumentGateway as ReportGateway
from tests.unit.test_confirmed_matrix_test_record_preview_service import _snapshot
from tests.unit.test_llcr_result_workbook_gateway import _projection
from tests.unit.test_test_report_document_gateway import (
    _appendix_a_table, _build_template, _llcr_dataset, _report, _result_tables, _step,
)


@pytest.mark.parametrize("follow,verdict,result", [
    ("After ≤ 0.35mΩ", "Fail", "Final ≤0.400mΩ"),
    ("ΔR ≤ 0.35mΩ", "Pass", "∆R ≤0.220mΩ"),
])
def test_quantity_survives_excel_to_word_and_appendix(tmp_path, follow, verdict, result):
    initial = "Initial ≤ 0.20mΩ"
    projection = _projection(initial_requirement=initial, final_requirement=follow)
    source = tmp_path / "record.xlsx"
    LlcrCrSpecializedRecordWorkbookGateway().write(output_path=source, projection=projection)
    book = load_workbook(source)
    sheet = book["SIG"]
    sheet["B2"], sheet["B3"], sheet["B4"] = 0.05, 0.05, 0.05
    for index, value in enumerate([0.23, 0.23, 0.45, 0.45], start=10):
        sheet[f"D{index}"] = value
    book.save(source)
    book.close()
    inspected = LlcrResultWorkbookGateway().inspect(source_path=source, projection=projection)
    assert not [d for d in inspected.diagnostics if d.severity == "blocked"]
    entries = tuple(replace(e, confirmed_outcome=e.provisional_outcome) for e in inspected.entries)
    assert [e.confirmed_outcome for e in entries] == ["pass", verdict.lower()]
    dataset = replace(_llcr_dataset(), parser_profile_version=inspected.parser_profile_version,
                      payload=LlcrDatasetPayload(entries, inspected.summary_rows))
    base = _report()
    group = replace(base.groups[0], steps=(_step(2, "LLCR", initial), _step(4, "LLCR", follow)))
    draft = tmp_path / "draft.docx"
    gateway = ReportGateway()
    gateway.generate(template_path=_build_template(tmp_path / "template.docx"), output_path=draft,
                     report=replace(base, groups=(group,)))
    original = draft.read_bytes()
    output = tmp_path / "confirmed.docx"
    gateway.synchronize_llcr_results(source_path=draft, output_path=output, dataset=dataset)
    assert original == draft.read_bytes()
    document = Document(output)
    assert [c.text for c in _result_tables(document)[0].rows[2].cells[4:]] == [result, verdict]
    appendix = [c.text for c in _appendix_a_table(document).rows[-1].cells]
    assert f"{entries[1].summary_max:.3f}" in appendix
    assert any("ΔR" in c or "∆R" in c for c in appendix) == (verdict == "Pass")


def test_old_result_and_manual_mapping_cannot_replace_after_with_delta():
    base = _snapshot()
    matrix = replace(base, groups=base.groups[:1],
                     rows=(replace(base.rows[1], requirement="Initial ≤ 0.20mΩ; After ≤ 0.35mΩ"),),
                     cells=(replace(base.cells[1], cell_value="2,4"),))
    intents = llcr_intents(matrix)
    target = dict(group_id="cmg-1", row_id="cmr-2", step_token="4")
    context = dict(llcr_intents=intents)
    assert resistance_issue(context, target, dict(rows=[dict(quantity="absolute")])) is None
    assert "quantity" in resistance_issue(context, target, dict(rows=[dict(quantity="delta")]))
    assert resistance_issue(context, target, dict(quantity="delta", rows=[dict(delta_mohm="0.1")]))
    original = _llcr_dataset()
    legacy = replace(original.payload.entries[0], confirmed_group_id="cmg-1", confirmed_row_id="cmr-2",
                     matrix_step_token="4", stage="delta", stage_label="Final ΔR")
    old = replace(original, payload=LlcrDatasetPayload((legacy,), ()))
    assert "Reimport" in llcr_dataset_issue(matrix, old)


def test_explicit_change_without_an_initial_still_rejects_absolute_results():
    base = _snapshot()
    matrix = replace(base, groups=base.groups[:1],
                     rows=(replace(base.rows[1], requirement="ΔR ≤ 0.35mΩ"),),
                     cells=(replace(base.cells[1], cell_value="4"),))
    target = dict(group_id="cmg-1", row_id="cmr-2", step_token="4")
    context = dict(llcr_intents=llcr_intents(matrix))
    assert resistance_issue(context, target, dict(rows=[dict(quantity="absolute")]))
    assert not resistance_issue(context, target, dict(rows=[dict(quantity="delta")]))
    old = _llcr_dataset()
    absolute = replace(old.payload.entries[0], confirmed_group_id="cmg-1", confirmed_row_id="cmr-2",
                       matrix_step_token="4")
    assert llcr_dataset_issue(matrix, replace(old, payload=LlcrDatasetPayload((absolute,), ())))


@pytest.mark.parametrize("version", ["connlab-llcr-macro-v1", "connlab-llcr-macro-v2"])
def test_legacy_cached_summary_must_match_the_report_readings(version):
    old = replace(_llcr_dataset(), parser_profile_version=version)
    entry = old.payload.entries[0]
    stale = replace(old.payload.summary_rows[0], summary_max=entry.summary_max + 1)
    assert "Summary" in llcr_dataset_issue(None, replace(old, payload=LlcrDatasetPayload((entry,), (stale,))))
    matched = replace(stale, group_label="Group 1", summary_max=entry.summary_max, summary_min=entry.summary_min,
                      summary_average=entry.summary_average)
    assert not llcr_dataset_issue(None, replace(old, payload=LlcrDatasetPayload((entry,), (matched,))))


def test_test_basis_review_never_chooses_an_attachment_as_authority():
    assert not specification_review("GS-12-1234 Rev. 2", "GS-12-1234", "2", [])
    assert "Matrix source" in specification_review("GS-12-2113_Rev3", "GS-12-2113", "5", [])
    assert not specification_review("GS-12-2113_Rev3", "GS-12-2113", "Rev 3", [])
    assert not specification_review("GS-12-2113 Rev.1.6", "GS-12-2113", "1.6", [])
    assert "Matrix source" in specification_review("GS-12-2113 Rev.1.6", "GS-12-2113", "Rev.1.7", [])
    assert not specification_review("GS-12-2113 (Revision A.1)", "GS-12-2113", "A.1", [])
    assert "Matrix source" in specification_review("GS-12-1234 Rev. 1", "GS-12-1234", "Rev. 2", [])
    assert "Matrix source" in specification_review("ABC-12", "ABC-1", "", [])
    assert "GS-12-1234" in specification_review("Other basis", "", "", ["GS-12-1234 Rev. 2.pdf"])
    assert not specification_review("GS-12-1234", "", "", ["GS-12-1234.pdf", "Other.pdf"])
