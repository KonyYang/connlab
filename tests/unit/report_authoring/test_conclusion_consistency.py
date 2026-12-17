"""The retained claim must be supported by evidence in the supplied report scope."""
from types import SimpleNamespace

import pytest

from backend.application.report_authoring.wording_scope import check_review, conclusion_facts
from docx import Document
from docx.oxml import OxmlElement
from backend.application.report_authoring.chapters import conclusion_status
from backend.domain.report_authoring import ReportAuthoringState
from backend.infrastructure.office.report_authoring.chapters import WordChapters
from backend.application.report_authoring.wording import purpose_facts, seed_templates
from backend.application.report_authoring.wording_scope import conclusion_options
from backend.application.report_authoring.conclusion_consistency import conflict, result_issues
from tests.unit.report_authoring.test_wording import report
from tests.unit.report_authoring.test_wording_scenarios import row, draft


@pytest.mark.parametrize("text", [
    "The samples met the requirements.", "全部测试项目均符合要求。", "全部测试通过。"
])
def test_no_blanket_approval_for_missing_evidence_or_unresolved_mapping(text):
    passed = row("1", "pass")
    for coverage in (
        dict(rows=[], pending_mappings=[]),
        dict(rows=[passed], pending_mappings=[dict(label="IR", row_id="1")]),
        dict(rows=[row("1", "pending")]),
    ):
        with pytest.raises(ValueError):
            check_review(text, coverage, coverage["rows"], {}, SimpleNamespace(results=[]), {})


def test_unresolved_mapping_blocks_only_relevant_scope():
    rows = [row("1", "pass"), row("2", "pass")]
    scope = dict(rows=rows, pending_mappings=[dict(row_id="2", label="IR")])
    basis = dict(values={"product": "Widget"}, scenario="qualification")
    state = SimpleNamespace(results=[])
    assert conclusion_facts(state, {}, scope, basis)["reason"]
    assert conclusion_facts(state, {}, scope, basis, scope=rows[:1])["scenario"] == "tested_pass"


def test_a_scoped_success_must_be_distinguishable_in_the_actual_word_sentence():
    passed, missing = row("2(a)", "pass"), row("2(b)", "pending")
    coverage = dict(rows=[passed, missing])
    state = SimpleNamespace(results=[])
    with pytest.raises(ValueError):
        check_review("The samples met the requirements.", coverage, [passed], {}, state, {})
    text = draft(coverage["rows"], scope=[passed])["suggestion"]
    check_review(text, coverage, [passed], {}, state, {})
    check_review("The samples did not meet the requirements.", coverage, [passed], {}, state, {})

def thermal_project():
    info = SimpleNamespace(report=report(product_name="CPI-500 Rec", test_description="Thermal Shock",
                           applicable_specification="GS-12-2226 (Rev.1, 2025/12/18)"),
                           basic_confirmed=True, basis_review="")
    rows = []
    for number, test in enumerate(("Visual Examination", "Thermal Shock", "Visual Examination"), 1):
        key = f"worksheet:{number}"
        ev = dict(result_id=key, component="observation", outcome="pass", status="applied")
        rows.append(dict(row(str(number), "pass"), test_item=test, evidence=[ev], applied_result_ids=[key]))
    return SimpleNamespace(results=[]), info, dict(rows=rows)


def test_three_written_worksheet_receipts_support_the_named_test_only():
    state, info, coverage = thermal_project()
    view = conclusion_options(state, {}, info, coverage, seed_templates(2))
    text = view["suggestion"]
    assert text == ("The CPI-500 Rec successfully completed the Thermal Shock test item and met the specified "
                    "requirements of AFCI product specification GS-12-2226 (Rev.1, 2025/12/18).")
    assert not conflict(text, coverage, state, {}, info, dict(status="unreviewed"))
    assert not list(result_issues(coverage, state, info, None))
    basis = purpose_facts(info.report)
    check_review(text, coverage, coverage["rows"], {}, state, {}, basis=basis)
    with pytest.raises(ValueError, match="specification"):
        check_review(text.replace("2025/12/18", "2025/11/18"), coverage, coverage["rows"], {}, state, {}, basis=basis)


@pytest.mark.parametrize("outcome", ["fail", "pending", "accept", "not_applicable"])
def test_actual_claim_and_confirmed_scope_require_the_same_evidence(outcome):
    state, info, coverage = thermal_project()
    text = "All test items passed."
    coverage["rows"][1]["evidence"][0]["outcome"] = outcome
    assert conflict(text, coverage, state, {}, info, dict(status="current", scope=coverage["rows"]))
    issue, = result_issues(coverage, state, info, None)
    assert issue["step_token"] == "2"
    if outcome == "fail":
        assert not conflict("The test did not pass.", coverage, state, {}, info, dict(status="unreviewed"))
        assert not conflict("本次测试不合格。", coverage, state, {}, info, dict(status="unreviewed"))
    if outcome in ("accept", "pending"):
        assert not conclusion_options(state, {}, info, coverage, seed_templates(2)).get("suggestion")


def test_confirmed_pass_requires_an_applicable_named_test_and_an_unambiguous_location():
    state, info, coverage = thermal_project()
    review = dict(status="unreviewed")
    rows = coverage["rows"]
    named = conclusion_options(state, {}, info, coverage, seed_templates(2))["suggestion"]
    for statement in ("Group 9 / Step 1 passed.", "Step 4 passed.", "Group 9 Step 2 passed."):
        assert conflict(statement, coverage, state, {}, info, review)
    rows[1]["status"] = "not_applicable"
    rows[1]["evidence"][0]["outcome"] = "not_applicable"
    assert conflict(named, coverage, state, {}, info, review)
    for claim in ("Step 2 passed.", "Step 2: Pass", "Thermal Shock passed."):
        assert conflict(claim, coverage, state, {}, info, review)
    assert not conflict("Group A / Step 1 passed.", coverage, state, {}, info, review)
    tested = conclusion_options(state, {}, info, coverage, seed_templates(2))["suggestion"]
    assert "tested items" in tested and not conflict(tested, coverage, state, {}, info, review)

@pytest.mark.parametrize("control", ["row", "cell"])
def test_contradictory_claim_in_a_protected_conclusion_table_is_visible_and_read_only(tmp_path, control):
    source = tmp_path / "retained.docx"
    doc = Document()
    doc.add_paragraph("2. CONCLUSIONS")
    doc.add_paragraph("Step 2 failed.")
    table = doc.add_table(rows=2, cols=1)
    table.cell(0, 0).text = "All test items passed."
    table.cell(1, 0).text = "Retained note"
    target = table.rows[0]._tr if control == "row" else table.cell(0, 0)._tc
    wrapper = OxmlElement("w:sdt")
    content = OxmlElement("w:sdtContent")
    wrapper.append(content)
    target.addprevious(wrapper)
    content.append(target)
    doc.save(source)
    original = source.read_bytes()
    office = WordChapters()
    chapter, = office.inspect(source)
    _, info, coverage = thermal_project()
    coverage["rows"][1]["evidence"][0]["outcome"] = "fail"
    service = SimpleNamespace(working_coverage=lambda *_: coverage, read_information=None)
    output = dict(output_id="w", operation="chapter_update")
    state = ReportAuthoringState("p", outputs=(output,))
    assert conclusion_status(service, state, {}, output, chapter, info=info)["conflict"]
    body, protected = chapter["blocks"]
    assert not protected["editable"] and protected["rows"] == [["All test items passed."], ["Retained note"]]
    with pytest.raises(ValueError, match="protected"):
        office.apply(source, tmp_path / "denied.docx", chapter["id"],
                     [dict(id=protected["id"], rows=[["Changed"], ["Retained note"]])])
    updated = tmp_path / "edited.docx"
    office.apply(source, updated, chapter["id"], [dict(id=body["id"], text="Step 2 failed inspection.")])
    assert office.inspect(updated)[0]["blocks"][1] == protected
    assert source.read_bytes() == original


@pytest.mark.parametrize('title,step,comment,conflict_expected', [
    ('Group 1 Test Results', '2(a)', 'Pass', False),
    ('Group 1 Test Results', '2', 'All steps passed.', True),
    ('Group 1 Test Results', 'Overall', 'Pass', True),
    ('Conclusion notes', '2', 'Pass', True),
])
def test_unlabelled_results_after_chapter_two_distinguish_verdict_from_claim(
        tmp_path, title, step, comment, conflict_expected):
    doc = Document()
    doc.add_paragraph('2. Conclusions')
    doc.add_paragraph('Tests completed.')
    doc.add_paragraph(title)
    table = doc.add_table(rows=2, cols=6)
    requirement = 'No damage' if conflict_expected else 'Approved test requirement'
    for cells, texts in zip(table.rows, [('Step', 'Test', 'Requirement', 'Step Description', 'Result', 'Comment'),
                                         (step, 'Thermal Shock', requirement, 'Thermal Shock', 'No damage', comment)]):
        for cell, value in zip(cells.cells, texts):
            cell.text = value
    source = tmp_path / 'legacy.docx'
    doc.save(source)
    chapter, = WordChapters().inspect(source)
    _, info, coverage = thermal_project()
    coverage['rows'][1]['evidence'][0]['outcome'] = 'fail'
    service = SimpleNamespace(working_coverage=lambda *_: coverage, read_information=None)
    output = dict(output_id='w', operation='chapter_update')
    state = ReportAuthoringState('p', outputs=(output,))
    status = conclusion_status(service, state, {}, output, chapter, info=info)
    assert bool(status['conflict']) == conflict_expected
