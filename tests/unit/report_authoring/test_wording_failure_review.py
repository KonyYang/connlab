"""A confirmed conclusion must disclose failures, including in an Interim scope."""
from types import SimpleNamespace

import pytest

from backend.application.report_authoring.wording_scope import check_review
from tests.unit.report_authoring.test_wording_scenarios import draft, row


@pytest.mark.parametrize('text', [
    'No failed steps were found.',
    'None of the test items failed.',
    'No sample failed during this test.',
    'There was not a single failure.',
    'There were zero failures.',
])
def test_an_absent_failure_claim_cannot_cover_a_recorded_failure(text):
    with pytest.raises(ValueError, match='failed steps'):
        review(text, [row('1','pass'),row('2','fail')])


@pytest.mark.parametrize('details', [{}, {'kind':'interim','cutoff_date':'2026-12-12'}])
def test_exception_citations_require_the_same_step_outcomes(details):
    rows = [row('1','pass'),row('2','fail')]
    text = draft(rows, details=details)['suggestion']
    review(text, rows)
    with pytest.raises(ValueError, match='cited'):
        review(text, [row('1','fail'),row('2','pass')])
    with pytest.raises(ValueError, match='cited'):
        review(text, [row('1','pass'),row('3','fail')])


@pytest.mark.parametrize('steps', [('2', '4'), ('10(a)', '10(b)')])
def test_scoped_word_sentence_follows_the_adopted_steps(steps):
    left, right = [row(step, 'pass') for step in steps]
    rows = [left, right]
    text = draft(rows, scope=[left])['suggestion']
    state = SimpleNamespace(results=[])
    check_review(text, dict(rows=rows), [left], {}, state, {})
    for new_scope in ([right], rows):
        with pytest.raises(ValueError, match='scope'):
            check_review(text, dict(rows=rows), new_scope, {}, state, {})


def review(text, rows):
    return check_review(text, dict(rows=rows), rows, {}, SimpleNamespace(results=[]), {})


@pytest.mark.parametrize('text', [
    'The available results are reported in Section 6.',
    'As of 2026-12-12, qualification testing was in progress.',
    'No failures were detected.',
    'The test did not fail.',
    'All tested items passed. Step 2 is still under review.',
    'Step 1 passed. No exception was observed.',
    'There were no test failures.',
    'All tests passed. Step 2 failed.',
    'All tested items passed. No evidence of failure was found.',
    'No samples have failed.',
    'No evidence of failure was observed.',
    'All tested items passed. Step 2 failed.',
])
def test_cannot_confirm_a_summary_that_omits_or_denies_a_failure(text):
    with pytest.raises(ValueError, match='failed steps'):
        review(text, [row('1','pass'),row('2','fail')])


@pytest.mark.parametrize('text', [
    'Contact resistance did not meet the specification.',
    'The contact resistance test failed.',
    'The specification was not met for Step 2.',
    'Step 1 passed. Step 2 exceeded the upper limit.',
    'The results for Step 2 were non-compliant.',
    'Step 2 did not pass.',
    'Step 1 passed. Step 2 did not meet requirements. No deviations from test procedures were recorded.',
    '接触电阻测试不合格。',
])
def test_explicit_manual_failure_wording_is_kept(text):
    review(text, [row('1','pass'),row('2','fail')])


@pytest.mark.parametrize('details', [
    {}, {'kind':'interim','cutoff_date':'2026-12-12'},
    {'kind':'retest','retest_scope':'A','change':'contact replacement'},
])
def test_generated_exception_can_still_be_reviewed(details):
    rows = [row('1','pass'),row('2','fail'),row('3','pending')]
    review(draft(rows, details=details)['suggestion'],rows)
