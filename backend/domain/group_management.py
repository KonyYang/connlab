"""Group exceptions are independent of the original Matrix step execution log."""
from datetime import datetime
from hashlib import sha256
import json
from uuid import UUID

class InconsistentManagementHistory(ValueError):
    """The event stream cannot be trusted for execution or result decisions."""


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
