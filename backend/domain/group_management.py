"""Group exceptions are independent of the original Matrix step execution log."""
from datetime import datetime
from hashlib import sha256
import json
from uuid import UUID


class InconsistentManagementHistory(ValueError):
    """The event stream cannot be trusted for execution or result decisions."""


# Diagnostics retain exception types but redact business messages.
class RetestBeforePreviousCompletion(ValueError):
    """The supplied time predates a completed round of this step."""


class RetestDuringRestriction(ValueError):
    """The supplied time falls within a hold or stop."""


class RetestInFuture(ValueError):
    """The supplied time is later than the server clock."""


REASONS = {
    'hold': ('Awaiting samples', 'Awaiting equipment', 'Equipment issue', 'Customer request',
             'Failure investigation', 'Other'),
    'stop': ('Customer cancellation', 'Project scope change', 'Sample damage',
             'Failure investigation concluded', 'Other'),
}


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def validate_reason(action, reason, detail, confirmed):
    if action in REASONS:
        if reason not in REASONS[action] or (reason == 'Other' and not detail.strip()):
            raise ValueError('Select a listed reason and explain Other.')
    elif action in ('reopen', 'request', 'cancel', 'resolve') and not reason.strip():
        raise ValueError('Enter a reason for this change.')
    if action in ('stop', 'resolve') and not confirmed:
        raise ValueError('Confirm the affected scope before continuing.')


def _explicit_completion_time(event):
    # The saved event includes a default time and enriched steps. The original
    # command digest distinguishes an explicit timestamp even at the same instant.
    fields = ('action', 'request_id', 'matrix_id', 'group_id', 'scope', 'revision',
              'reason', 'detail', 'confirmed', 'occurred_at')
    if not all(key in event for key in fields):
        return False
    command = {key: event[key] for key in fields}
    command['steps'] = [{key: step[key] for key in ('row_id', 'step_token', 'retest_id')}
                        for step in event['steps']]
    return digest(command) == event['request_digest']


def _time_limits(events):
    """Replay one continuous group scope. Requests and cancellations have registration times only."""
    completed, restrictions = {}, []
    mode_id = since = None
    for event in events:
        action = event['action']
        when = datetime.fromisoformat(event['occurred_at'])
        if mode_id in event['closes']:
            if action == 'stop':
                # A stop replaces a hold without opening a window for testing.
                since = min(since, when)
            else:
                restrictions.append((since, when))
                mode_id = since = None
        if action in ('hold', 'stop'):
            mode_id = event['request_id']
            since = since or when
        elif action == 'complete':
            # A confirmed backfill without a supplied time uses the registration
            # timestamp in storage. Only an ordinary completion defaults to now.
            if (mode_id and when == datetime.fromisoformat(event['recorded_at'])
                    and not _explicit_completion_time(event)):
                continue
            for step in event['steps']:
                token = step['step_token']
                completed[token] = max(when, completed.get(token, when))
    if since:
        restrictions.append((since, None))
    return completed, restrictions


def validate_completion_time(occurred, now, targets, events):
    when = datetime.fromisoformat(occurred)
    if when > datetime.fromisoformat(now):
        raise RetestInFuture('Use an actual event time, not a future date.')
    # datetime-local submits the start of a minute. Only reject a minute
    # entirely before the lower bound. Keep sub-minute API input precise.
    minute = not (when.second or when.microsecond)

    def earlier_than(limit):
        return when < (limit.replace(second=0, microsecond=0) if minute else limit)

    completed, restrictions = _time_limits(events)
    for target in targets:
        token = target['step_token']
        previous = completed.get(token)
        if previous and earlier_than(previous):
            raise RetestBeforePreviousCompletion(
                f'Step {token} was completed in a previous retest at {previous.isoformat()}. '
                'Check the completion time for this retest.')
    for start, end in restrictions:
        if start < when and (end is None or earlier_than(end)):
            steps = ', '.join(t['step_token'] for t in targets)
            raise RetestDuringRestriction(
                f'Step {steps} falls within a testing restriction starting at {start.isoformat()}. '
                'Check the completion time. Resume or reopen before new testing.')


def active_events(events):
    """Only open arrangements can carry a management decision into another scope."""
    open_items = {}
    for event in events:
        for key in event['closes']:
            if key not in open_items:
                raise ValueError('Invalid group management event reference.')
            del open_items[key]
        if event['action'] in REASONS:
            open_items[event['request_id']] = event
        if event['action'] == 'request':
            for target in event['steps']:
                open_items[target['retest_id']] = event
    return open_items


def closed_management_ids(events):
    """Identify closed intervals and rounds after validating the event stream.

    A request may name several tests, completed or cancelled separately. A
    resolution of an uncertain scope is not proof of a matching retest.
    """
    def same_scope(start, end):
        return all(start[key] == end[key] for key in ('matrix_id', 'group_id', 'matrix_revision', 'signature', 'lineage'))

    holds = {e['request_id']: e for e in events if e['action'] == 'hold'}
    requested = {s['retest_id']: (e, s['row_id']) for e in events if e['action'] == 'request' for s in e['steps']}
    closed, finished = set(), set()
    for event in events:
        if event['action'] == 'resume' and len(event['closes']) == 1:
            hold = holds.get(event['closes'][0])
            if hold and same_scope(hold, event):
                closed.update((hold['request_id'], event['request_id']))
        elif event['action'] in ('complete', 'cancel'):
            # decode_events already matches each retest ID and step token.
            for step in event['steps']:
                request, row = requested[step['retest_id']]
                if row != step['row_id'] or not same_scope(request, event):
                    break
            else:
                finished.update(event['closes'])
                closed.add(event['request_id'])
    closed.update(e['request_id'] for e in events if e['action'] == 'request'
                  and all(s['retest_id'] in finished for s in e['steps']))
    return closed


def _validate_targets(event, requested):
    action = event['action']
    steps = event['steps']
    tokens = {s['step_token'] for s in steps}
    if (bool(steps) != (action in ('request', 'complete', 'cancel')) or len(tokens) != len(steps)
            or not all(tokens) or not all(s['row_id'] for s in steps)):
        raise ValueError
    for step in steps:
        key = step['retest_id']
        identity = event['lineage'], event['signature'], step['step_token']
        if action == 'request':
            if str(UUID(key)) != key or key in requested:
                raise ValueError
            requested[key] = identity
        elif requested.get(key) != identity:
            raise ValueError
    if action in ('cancel', 'complete') and event['closes'] != [s['retest_id'] for s in steps]:
        raise ValueError
    if action != 'complete':
        return
    rows = event['basis']['rows']
    direct = {(s['row_id'], s['step_token']) for s in steps}
    captured = set()
    for row in rows:
        key = row['row_id'], row['step_token']
        if (key in captured or not all(key) or row['dependent'] is not (key not in direct)
                or type(row['version']) is not int or row['version'] < 0):
            raise ValueError
        captured.add(key)
        for field in ('result_ids', 'sources', 'fingerprints'):
            if not isinstance(row[field], list) or not all(isinstance(s, str) for s in row[field]):
                raise ValueError
    if not direct <= captured:
        raise ValueError


def decode_events(project, records):
    events, seen, requested = [], set(), {}
    try:
        for index, record in enumerate(records, 1):
            event = json.loads(record['payload_json'])
            key = event['request_id']
            if (record['project_id'] != project or event['project_id'] != project
                    or type(record['sequence']) is not int or record['sequence'] != index
                    or event['sequence'] != index or record['request_id'] != key or key in seen
                    or str(UUID(key)) != key or event['previous'] != (events[-1]['checksum'] if events else '')
                    or event['checksum'] != digest({k: v for k, v in event.items() if k != 'checksum'})
                    or not event['lineage'] or not event['signature'] or not event['request_digest']
                    or not event['actor'].strip() or not event['group_id'] or not event['matrix_id']
                    or not datetime.fromisoformat(event['recorded_at']).tzinfo
                    or not datetime.fromisoformat(event['occurred_at']).tzinfo
                    or event['action'] not in ('hold', 'resume', 'stop', 'reopen', 'request', 'complete',
                                               'cancel', 'resolve')):
                raise ValueError
            validate_reason(event['action'], event['reason'], event['detail'], event['confirmed'])
            _validate_targets(event, requested)
            events.append(event)
            seen.add(key)
        active_events(events)
    except (TypeError, KeyError, ValueError, AttributeError, IndexError) as exc:
        raise InconsistentManagementHistory('Inconsistent group management history. Check the project backup.') from exc
    return events


def apply_management(group, management):
    summary = group['summary']
    mode = management['mode']
    pending = {target['step_token']: target for target in management['pending']}
    held, stopped = mode == 'hold', mode == 'stop'
    review = management['review']
    reliable = group['status'] != 'check_matrix'
    applicable = reliable and summary['applicable'] > 0
    actions = []
    attested = group['historical']
    if applicable and not review:
        if stopped:
            actions.append('reopen')
        elif held:
            actions.extend(['resume', 'stop'])
        elif not group['completed'] or pending:
            actions.extend(['hold', 'stop'])
    for step in group['steps']:
        token = step['step_token']
        if token in pending:
            step['retest_id'] = pending[token]['retest_id']
            if step.get('finished'):
                step.update(finished=False, outcome='review')
                summary['finished'] -= 1
            # Project the outstanding round, preserving the signed decision
            # for history and pure cancellation. Never subtract a failure.
            if step.get('verified_pass'):
                step.update(previous_pass=True, verified_pass=False)
                summary['verified_pass'] -= 1
                if step['effective_tested'] and not step.get('review_required'):
                    summary['pending_review'] += 1
        step['can_retest'] = bool(applicable and not review and not mode and token not in pending
                                  and step['eligible'] and (step['effective_tested'] or
                                  (attested and step['state'] == 'unknown')))
    if any(step['can_retest'] for step in group['steps']):
        actions.append('request')
    if pending and reliable:
        if applicable and not review:
            actions.append('complete')
        actions.append('cancel')
    if reliable and management['resolve_ids']:
        actions.append('resolve')
    if applicable and (mode or pending or review):
        status = ('stopped' if stopped else 'on_hold' if held else
                  'retest_required' if pending else 'review_required')
        group.update(status=status, completed=False, passed=False, historical=False, next_step=None)
    if review:
        group['needs_review'] = True
    summary.update(on_hold=int(held), stopped=int(stopped), retest_required=int(bool(pending)),
                   historical=int(group['historical']))
    management.update(actions=actions, historical_basis=attested)
    group['management'] = management
