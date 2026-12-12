import pytest

from backend.application.report_authoring.conclusion_draft import conclusion_draft


def row(token, status, outcome, applied=True):
    return dict(group_id='g', group_label='1', row_id='r' + token, step_token=token, test_item='IR',
                status=status, applied_result_ids=['m'] if applied else [],
                evidence=[dict(result_id='m', status='applied' if applied else 'available', outcome=outcome)])


def test_draft_limits_statements_to_selected_applied_evidence():
    rows = [row('10','ready','pass'), row('10(a)','ready','fail'), row('10(b)','ready','pass',False),
            row('11','not_applicable','not_applicable'), row('12','needs_review','pass'), row('13','ready','pass')]
    draft = conclusion_draft(rows, rows[:-1])
    assert 'met the requirements' in draft and 'Step 10.' in draft
    assert 'did not meet' in draft and 'Step 10(a).' in draft
    assert 'not applicable' in draft and 'Step 11.' in draft
    assert 'awaiting' in draft and '10(b)' in draft and 'Step 12' in draft
    assert '13' not in draft
    for invalid in ([rows[0],rows[0]], [dict(rows[0], row_id='removed')], []):
        with pytest.raises(ValueError):
            conclusion_draft(rows, invalid)


def test_word_is_used_only_for_selected_steps_without_connlabs_own_evidence():
    from backend.application.report_authoring.delivery_scope import step_key

    missing = dict(row('2', 'missing', 'pending', False), evidence=[])
    disputed = dict(row('3', 'needs_review', 'pending'), result_ids=['m'])
    available = row('4', 'ready', 'pass', False)
    stale = dict(row('5', 'missing', 'pass', False), evidence=[dict(result_id='old', status='stale')])
    difference = dict(missing, step_token='6', word_differences=[dict(resolution='keep_word')])
    unused = dict(missing, step_token='7')
    rows = [row('1', 'ready', 'fail'), missing, disputed, available, stale, difference, unused]

    def read_word(matrix_rows):
        assert matrix_rows == rows
        return {step_key(r): 'ongoing' if r == missing else 'pass' for r in rows}

    draft = conclusion_draft(rows, rows[:-1], read_word_outcomes=read_word)
    assert 'did not meet the requirements: Group 1 / Step 1.' in draft
    assert 'On-going: Group 1 / Step 2.' in draft
    assert 'awaiting confirmed results: Group 1 / Step 3, Step 4, Step 5, Step 6.' in draft
    assert 'Step 7' not in draft

    def unexpected_read(_):
        pytest.fail('The selected steps already have ConnLab evidence.')

    conclusion_draft(rows, [rows[0], disputed, available, stale, difference], read_word_outcomes=unexpected_read)
