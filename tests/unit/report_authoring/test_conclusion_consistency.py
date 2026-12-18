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


@pytest.mark.parametrize("claim", [
    "All tests passed.",
    "All tests were successful.",
    "The Thermal Shock test was successful.",
    "All requirements were fulfilled.",
    "The specified requirements have been fully satisfied.",
    "The product fulfils the specified requirements.",
    "Testing was completed successfully.",
])
@pytest.mark.parametrize("missing", ["unconfirmed", "not_written", "withdrawn", "fail", "accept"])
def test_claims_rely_on_current_written_evidence(claim, missing):
    state, info, coverage = thermal_project()
    rows = coverage["rows"]
    step = rows[1]
    if missing == "unconfirmed":
        step.update(status="missing", evidence=[], applied_result_ids=[])
    elif missing == "not_written":
        step["applied_result_ids"] = []
    elif missing == "withdrawn":
        step["evidence"][0]["status"] = "stale"
    else:
        step["evidence"][0]["outcome"] = missing
    assert conflict(claim, coverage, state, {}, info, dict(status="unreviewed"))
    with pytest.raises(ValueError):
        check_review(claim, coverage, rows, {}, state, {}, basis=purpose_facts(info.report))
    issue, = result_issues(coverage, state, info, None)
    assert issue["step_token"] == "2"


@pytest.mark.parametrize("claim", [
    "The Thermal Shock test passed.",
    "The Thermal Shock test met the requirements.",
    "The Thermal Shock test was passed.",
    "Thermal Shock testing has been successful.",
    "Thermal Shock: compliant.",
    "Thermal Shock and Visual Examination were successful.",
    "The requirements for Thermal Shock were fulfilled.",
    "The samples passed the Thermal Shock test.",
    "Visual Examination passed. Thermal Shock was also successful.",
    "Step 2 has been successful.",
    "All requirements were fulfilled.",
])
def test_other_written_results_cannot_replace_a_named_test(claim):
    state, info, coverage = thermal_project()
    rows = coverage["rows"]
    assert not conflict(claim, coverage, state, {}, info, dict(status="unreviewed"))
    rows[1]["status"] = rows[1]["evidence"][0]["outcome"] = "not_applicable"
    assert conflict(claim, coverage, state, {}, info, dict(status="unreviewed"))
    with pytest.raises(ValueError):
        check_review(claim, coverage, rows, {}, state, {}, basis=purpose_facts(info.report))


@pytest.mark.parametrize("text", [
    "The Thermal Shock test was not successful.",
    "The Thermal Shock test was not passed.",
    "The requirements have not been fully met.",
    "Not all tests were successful.",
    "Not all tests passed. Visual Examination passed. Thermal Shock is pending.",
    "The requirements were not fulfilled.",
    "No test passed.",
    "The Thermal Shock test was unsuccessful.",
    "The test did not meet the requirements.",
    "Thermal Shock is pending. Group A / Step 1 was successful.",
])
def test_non_success_and_explicit_scoped_pass_do_not_claim_pending_test(text):
    state, info, coverage = thermal_project()
    coverage["rows"][1].update(status="missing", evidence=[], applied_result_ids=[])
    review = dict(status="unreviewed")
    assert not conflict(text, coverage, state, {}, info, review)
    assert conflict(text + " All tests were successful.", coverage, state, {}, info, review)


def test_interim_cannot_assign_a_pass_to_an_unselected_test():
    state, info, coverage = thermal_project()
    first, _, last = coverage["rows"]
    interim = dict(status="current", scope=[first, last], details=dict(kind="interim", cutoff_date="2026-12-16"))
    for claim in ("Thermal Shock met the requirements.", "The Salt Spray test was successful.",
                  "Group A / Step 2 passed.", "All tests were successful."):
        assert conflict("Interim report. " + claim, coverage, state, {}, info, interim)
    assert not conflict("Interim report. Visual Examination was successful.", coverage, state, {}, info, interim)
    assert not conflict("Group A / Step 1 met the requirements.", coverage, state, {}, info, interim)


@pytest.mark.parametrize("claim", [
    "The samples successfully completed the Thermal Shock test.",
    "The Thermal Shock test requirements were met.",
    "The samples met the requirements for the Thermal Shock test.",
    "The samples met the Thermal Shock requirements.",
    "The samples met the requirements specified for Thermal Shock.",
    "The Thermal Shock test was a success.",
    "The Thermal Shock test succeeded.",
    "Thermal Shock (Group A) passed.",
    "Thermal Shock did not fail.",
])
def test_named_subject_or_object_is_not_a_general_pass(claim):
    state, info, coverage = thermal_project()
    review = dict(status="unreviewed")
    assert not conflict(claim, coverage, state, {}, info, review)
    step = coverage["rows"][1]
    step["status"] = step["evidence"][0]["outcome"] = "not_applicable"
    assert conflict(claim, coverage, state, {}, info, review)


def test_explicit_group_step_and_test_must_identify_the_same_applied_results():
    state, info, coverage = thermal_project()
    rows = coverage["rows"]
    review = dict(status="unreviewed")
    for claim in ("Thermal Shock: Step 1 passed.", "Group A / Step 1 passed the Thermal Shock test.",
                  "Group B Thermal Shock test passed."):
        assert conflict(claim, coverage, state, {}, info, review)
    other = dict(rows[1], group_id="B", group_label="Group B",
                 evidence=[rows[1]["evidence"][0].copy()])
    rows.append(other)
    rows[1]["status"] = rows[1]["evidence"][0]["outcome"] = "not_applicable"
    for claim in ("Group A Thermal Shock test passed.", "Thermal Shock (Group A) passed.",
                  "Thermal Shock passed.", "Step 2 passed."):
        assert conflict(claim, coverage, state, {}, info, review)
    for claim in ("Group B Thermal Shock test passed.", "Thermal Shock (Group B) met the requirements.",
                  "Group B / Step 2 passed the Thermal Shock test."):
        assert not conflict(claim, coverage, state, {}, info, review)


@pytest.mark.parametrize("denial", [
    "The Thermal Shock test failed to meet the requirements.",
    "The test was not performed successfully.",
    "No success was reported.",
    "There is no evidence of successful completion.",
    "No Thermal Shock test passed.",
])
def test_denials_do_not_suppress_independent_affirmative_clauses(denial):
    state, info, coverage = thermal_project()
    coverage["rows"][1]["evidence"][0]["outcome"] = "fail"
    review = dict(status="unreviewed")
    assert not conflict(denial, coverage, state, {}, info, review)
    assert conflict(denial + " However, the Thermal Shock test succeeded.", coverage, state, {}, info, review)


@pytest.mark.parametrize("name", ["Polarisation and Coding", "Mating and Withdraw Force"])
def test_matrix_name_with_conjunction_is_one_subject(name):
    state, info, coverage = thermal_project()
    step = coverage["rows"][1]
    step["test_item"] = name
    # A force test needs both directions. This assertion isolates subject binding.
    from backend.application.report_authoring.conclusion_claims import claim_scopes
    claim = f"The {name} test was successful."
    for outcome, expected in (("pass", "cited"), ("not_applicable", "invalid_name")):
        assert list(claim_scopes(claim, [step], [outcome], coverage["rows"])) == [expected]


def test_disclosing_one_failure_does_not_turn_its_neighbour_into_a_blanket_claim():
    state, info, coverage = thermal_project()
    coverage["rows"][1]["evidence"][0]["outcome"] = "fail"
    review = dict(status="unreviewed")
    text = "Visual Examination passed and the Thermal Shock test failed."
    assert not conflict(text, coverage, state, {}, info, review)
    assert conflict(text.replace("failed", "was successful"), coverage, state, {}, info, review)
    assert conflict("Thermal Shock passed and Visual Examination failed.", coverage, state, {}, info, review)


@pytest.mark.parametrize("citation", [
    "Thermal Shock (Step 2) passed.", "Step 2 (Thermal Shock) passed.",
    "The Thermal Shock test (Step 2) met the requirements.", "The samples passed Step 2.",
])
def test_parentheses_do_not_hide_an_explicit_step_or_strip_its_suffix(citation):
    state, info, coverage = thermal_project()
    step = coverage["rows"][1]
    review = dict(status="unreviewed")
    assert not conflict(citation, coverage, state, {}, info, review)
    step["step_token"] = "2(a)"
    assert conflict(citation, coverage, state, {}, info, review)
    assert not conflict(citation.replace("Step 2", "Step 2(a)"), coverage, state, {}, info, review)
    step["status"] = step["evidence"][0]["outcome"] = "not_applicable"
    assert conflict(citation.replace("Step 2", "Step 2(a)"), coverage, state, {}, info, review)
    assert not conflict("Step 1 (Visual Examination) was successful.", coverage, state, {}, info, review)


@pytest.mark.parametrize("claim", [
    "Thermal Shock test results met the requirements.",
    "The Thermal Shock test results were satisfactory.",
    "Thermal Shock results were successful.",
    "Step 2 results were successful.",
    "The results of the Thermal Shock test were satisfactory.",
])
def test_results_noun_preserves_the_test_it_refers_to(claim):
    state, info, coverage = thermal_project()
    review = dict(status="unreviewed")
    assert not conflict(claim, coverage, state, {}, info, review)
    step = coverage["rows"][1]
    step["status"] = step["evidence"][0]["outcome"] = "not_applicable"
    assert conflict(claim, coverage, state, {}, info, review)
    assert not conflict("Visual Examination results were successful.", coverage, state, {}, info, review)
