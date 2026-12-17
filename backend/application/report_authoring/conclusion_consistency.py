"""Read-only Chapter 2 checks shared by editing, customer conversion and release."""
from .conclusion_draft import _outcome
from .delivery_scope import STEP_KEYS
from .conclusion_basis import review_basis
from .wording_evidence import matrix_rules, mismatch
from .wording_scope import _DENIES_FAILURE, _pass_claims, check_review, mapping_pending, measured_subset, selected_rows


def _reason(row, outcome, coverage, state, rules, results):
    if mapping_pending(coverage, [row]):
        return 'pending_mapping', 'Resolve the pending evidence mapping.'
    if outcome == 'fail':
        return 'failed', 'Fail. Describe the exception in Conclusions.'
    if outcome == 'not_applicable':
        return 'not_applicable', 'N/A. Limit the conclusion to the tested items.'
    if outcome == 'pending':
        if row.get('measurement_issue'):
            return row['measurement_issue'], row['reasons'][0]
        if row['status'] in {'ready', 'not_applicable'} and not row.get('applied_result_ids'):
            return 'not_written', 'Confirmed. Save the result to Word before using it in Conclusions.'
        if row.get('reasons'):
            return row['status'], ' '.join(row['reasons'])
        return 'needs_review', 'Review the current evidence and the actual Word result.'
    if reason := mismatch([row], state, rules, compliance=True, results=results):
        return 'needs_review', reason
    return None


def result_issues(coverage, state, info, scope):
    rows = selected_rows(coverage, scope or None)
    rules = matrix_rules(info) if info else {}
    results = {r['result_id']: r for r in state.results}
    for row in rows:
        if issue := _reason(row, _outcome(row), coverage, state, rules, results):
            yield dict({key: row.get(key, '') for key in (*STEP_KEYS, 'group_label', 'test_item')},
                       code=issue[0], reason=issue[1])


def conflict(text, coverage, state, context, info, review):
    """Draft text may be retained. Only an assertion of success needs this guard."""
    current = review.get('status') == 'current'
    rows = selected_rows(coverage, review.get('scope') if current else None)
    outcomes = [_outcome(row) for row in rows]
    if not list(_pass_claims(text, rows, outcomes)) and not _DENIES_FAILURE.search(text):
        return ''
    # A customer review copy can precede the explicit Interim scope check.
    # The actual delivery still requires a current review and an exact step set.
    if review['status'] == 'unreviewed' and measured_subset(text):
        rows = [row for row in rows if row.get('applied_result_ids') or row.get('word_differences')]
    try:
        check_review(text, coverage, rows, (review.get('details') or {}) if current else {}, state, context,
                     rules=matrix_rules(info) if info else {},
                     basis=review_basis(info) if info else None,
                     product=info.report.product_name if info else '')
    except ValueError as exc:
        return str(exc)
    return ''
