"""Read-only execution and result counts for a single confirmed scope."""

from datetime import datetime
import re


FINISHED_OUTCOMES = frozenset({'pass', 'acceptable', 'fail', 'refer'})
ONGOING_COMMENTS = ('on-going', 'ongoing')


def test_times(history, *, initial=None):
    """Undo restores the original act, including its place in the exclusion timeline."""
    times = dict(initial.tested_at) if initial else {}
    previous = {}
    for event in history:
        if event['command']['action'] == 'undo':
            times.update(previous)
            continue
        previous = {}
        for change in event['changes']:
            key = change['group_id'], change['row_id'], change['step_token']
            previous[key] = times.get(key)
            times[key] = event['saved_at'] if change['after'] == 'tested' else None
    return times


def restrictions(issue, excluded, state, tested_at, last_exclusion):
    kind, message = issue
    if kind:
        return ('conflict' if state == 'tested' or excluded else kind), message
    if excluded:
        return 'not_applicable', 'Marked not applicable. Review this step before marking it Tested.'
    if last_exclusion and state == 'tested':
        if not tested_at or datetime.fromisoformat(tested_at) <= datetime.fromisoformat(last_exclusion):
            return 'conflict', 'The exclusion changed after testing. Check the record, clear it and confirm again.'
    return None, None


def execution_counts(rows):
    total = len(rows)
    na = sum(r['restriction'] == 'not_applicable' for r in rows)
    return dict(total=total, applicable=total - na, not_applicable=na,
                tested=sum(r['effective_tested'] for r in rows),
                eligible=sum(r['eligible'] for r in rows),
                unknown=sum(r['eligible'] and r['state'] == 'unknown' for r in rows),
                not_tested=sum(r['eligible'] and r['state'] == 'not_tested' for r in rows),
                incomplete=sum(r['restriction'] == 'incomplete' for r in rows),
                conflict=sum(r['restriction'] == 'conflict' for r in rows))


def _next_step(steps):
    for index, step in enumerate(steps, 1):
        number = re.match(r"\d+", step['step_token'])
        if not number or number[0] != str(index):
            return None
    remaining = [s for s in steps if not s['effective_tested'] and s['restriction'] != 'not_applicable']
    if not remaining or any(r['state'] != 'not_tested' or r['restriction'] for r in remaining):
        return None
    first = remaining[0]['step_token']
    if any(s['effective_tested'] for s in steps[steps.index(remaining[0]) + 1:]):
        return None
    return first


def step_progress(step, *, ordinary=False):
    """Done acknowledges a row. Only a terminal outcome finishes the work."""
    if step['restriction'] == 'not_applicable':
        return 'not_applicable'
    if step['restriction']:
        return 'review'
    if not step['effective_tested']:
        return 'not_started'
    comment = step['saved_comment'].strip().rstrip('.。').casefold()
    if step['verified_fail']:
        return 'fail'
    if step['pending'] or comment in ('pending', 'pending*'):
        return 'pending'
    if comment in ONGOING_COMMENTS:
        return 'ongoing'
    if step['review_required']:
        return 'review'
    if step['verified_pass']:
        return 'pass'
    if not step['saved_result'].strip() or not comment:
        return 'incomplete'
    if not ordinary:
        return 'review'
    return {'pass': 'pass', 'acceptable': 'acceptable', 'fail': 'fail',
            'failed': 'fail', 'refer': 'refer', 'ref': 'refer'}.get(comment, 'review')


def _awaiting_done(step):
    if outcome := step.get('outcome'):
        return outcome == 'not_started'
    return step['state'] == 'not_tested' and not step['restriction']


def group_progress(steps, *, attested, stale, prior_conflict, reliable):
    counts = execution_counts(steps)
    applicable = counts['applicable']
    total = counts['total']
    # Historical Tested-only groups and navigation projections have no Done outcomes.
    counts['finished'] = sum(s.get('finished', s['effective_tested']) for s in steps)
    automatic = reliable and applicable > 0 and counts['finished'] == applicable
    contrary = (prior_conflict or counts['not_tested'] or counts['incomplete'] or counts['conflict']
                or any(s['effective_tested'] and s.get('finished') is False for s in steps))
    historical = bool(reliable and applicable and not automatic and attested and not contrary)
    completed = automatic or historical
    if not reliable or not total:
        status = 'check_matrix'
    elif not applicable:
        status = 'not_applicable'
    elif completed:
        status = 'completed'
    elif attested and contrary:
        status = 'check_completion'
    elif counts['conflict']:
        status = 'check_execution'
    elif stale:
        status = 'review_required'
    elif (counts['tested'] or counts['incomplete'] or
          any(s.get('detail_summary') and s.get('outcome') in ('ongoing', 'pending', 'review') for s in steps)):
        status = 'in_progress'
    elif counts['not_tested']:
        status = 'not_tested'
    else:
        status = 'unknown'

    for field in ('verified_pass', 'verified_fail', 'reported_fail'):
        counts[field] = sum(bool(s[field]) for s in steps)
    # The review queue is for current conclusions, so a running step does not add work.
    reviewable = [s for s in steps if not _awaiting_done(s) and s.get('outcome') != 'ongoing']
    counts.update(historical=int(historical), na_groups=int(status == 'not_applicable'),
                  review_required=sum(bool(s['review_required'] or s.get('outcome') == 'review' or
                                           s.get('missing_records') or s['reported_fail'] and not s['verified_fail'])
                                      for s in reviewable),
                  pending_review=sum(s['restriction'] != 'not_applicable' and
                                     (s['review_required'] or (s['effective_tested'] and s.get('outcome') != 'refer' and not
                                      (s['verified_pass'] or s['verified_fail'])))
                                     for s in reviewable))
    review = status in ('check_completion', 'check_execution', 'review_required', 'check_matrix')
    passed = automatic and counts['verified_pass'] == applicable and not any(
        counts[key] for key in ('verified_fail', 'reported_fail', 'review_required', 'pending_review'))
    return dict(summary=counts, completed=completed, historical=historical, status=status,
                needs_review=review, passed=passed,
                next_step=_next_step(steps) if not review and not completed else None)


def project_progress(groups):
    counts = dict(execution_counts([]), finished=0, verified_pass=0, verified_fail=0, reported_fail=0,
                  review_required=0, pending_review=0, historical=0, na_groups=0,
                  on_hold=0, stopped=0, retest_required=0)
    for group in groups:
        for key, value in group['summary'].items():
            counts[key] += value
    return dict(summary=counts, completed_count=sum(g['completed'] for g in groups),
                total_count=len(groups) - counts['na_groups'])
