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
