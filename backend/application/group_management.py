"""Bind open exceptions only to continuous, equivalent confirmed group scopes."""
from collections import defaultdict
from uuid import uuid4

from backend.domain.group_management import (
    active_events, apply_management, closed_management_ids, digest, validate_completion_time, validate_reason,
)
from backend.domain.results_worksheet import checked_leader
from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from backend.shared.operation_diagnostics import stage
from .group_completion_service import _project, group_lineage, group_signature
from .report_authoring.worksheet_drafts import WorksheetLocked


def unchanged_closed_groups(previous, updated, events, targets):
    """A closed retest retains its direct and dependent evidence at the same stable steps."""
    if len(closed_management_ids(events)) != len(events):
        return False
    for event in events:
        for step in [*event['steps'], *event['basis'].get('rows', ())]:
            key = event['group_id'], step['row_id'], step['step_token']
            if targets.get(key) != key:
                return False
    before = {g.confirmed_group_id: g for g in previous.groups}
    after = {g.confirmed_group_id: g for g in updated.groups}
    for matrix, group in {(e['matrix_id'], e['group_id']) for e in events}:
        if matrix != previous.version.confirmed_matrix_id or group not in before or group not in after:
            return False
        if group_signature(previous, before[group], current=True) != group_signature(updated, after[group], current=True):
            return False
    return True


def _prior_closed_event(event, snapshot, closed):
    # Only the current storage format reuses the Matrix ID across confirmations.
    return (event['request_id'] in closed and event['matrix_id'] == snapshot.version.confirmed_matrix_id
            and event['matrix_revision'] < snapshot.version.confirmed_revision)


def _continuous(event, history):
    revision = event['matrix_revision']
    for snapshot in history:
        if snapshot.version.confirmed_revision < event['matrix_revision']:
            continue
        candidates = [g for g in snapshot.groups if group_lineage(snapshot, g) == event['lineage']]
        if (snapshot.version.confirmed_revision != revision or len(candidates) != 1
                or group_signature(snapshot, candidates[0]) != event['signature']):
            return False
        if revision == event['matrix_revision'] and (
                snapshot.version.confirmed_matrix_id != event['matrix_id']
                or candidates[0].confirmed_group_id != event['group_id']):
            return False
        revision += 1
    return revision == history[-1].version.confirmed_revision + 1


def _public(event):
    return {k: event[k] for k in ('action', 'reason', 'detail', 'actor', 'recorded_at', 'occurred_at',
                                  'steps', 'matrix_id', 'group_id', 'group_label', 'request_id', 'closes', 'actor_source')}


def project_management(snapshot, history, groups, events):
    active = active_events(events)
    closed = closed_management_ids(events)
    by_lineage = defaultdict(list)
    for group in snapshot.groups:
        by_lineage[group_lineage(snapshot, group)].append(group.confirmed_group_id)
    present = {g.confirmed_group_id for g in snapshot.groups}
    linked = defaultdict(list)
    missing = []
    for event in events:
        candidates = ([event['group_id']] if _prior_closed_event(event, snapshot, closed)
                      else by_lineage.get(event['lineage'], []))
        if len(candidates) == 1 and candidates[0] in present:
            linked[candidates[0]].append(event)
        else:
            missing.append(event)
    missing_ids = [key for key, event in active.items() if event in missing]
    for item in groups:
        entries = linked[item['group_id']]
        current = {r['step_token']: r for r in item['steps']}
        pending, stale, mode = [], [], {}
        for event in entries:
            keys = [key for key, source in active.items() if source is event]
            if not keys:
                continue
            if not _continuous(event, history) or not item['summary']['applicable']:
                stale.extend(keys)
                continue
            if event['action'] != 'request':
                mode = event
                continue
            for target in event['steps']:
                if target['retest_id'] not in keys:
                    continue
                row = current.get(target['step_token'])
                if not row or not row['eligible'] or not (row['effective_tested'] or
                        (row['state'] == 'unknown' and (item['historical'] or
                         event['matrix_id'] != snapshot.version.confirmed_matrix_id))):
                    stale.append(target['retest_id'])
                    continue
                pending.append(dict(target, row_id=row['row_id']))
        resolve = stale + missing_ids
        scope = digest([snapshot.version.confirmed_matrix_id, item['group_id'],
                        [e['request_id'] for e in entries], resolve, item['historical'],
                        [[r['row_id'], r['step_token'], r['state'], r['restriction']] for r in item['steps']]])
        apply_management(item, dict(revision=len(entries), scope=scope, history=list(map(_public, entries)),
                                    pending=pending, review=bool(stale), resolve_ids=resolve,
                                    mode=mode.get('action'), mode_id=mode.get('request_id'),
                                    reason=mode.get('reason', ''), detail=mode.get('detail', ''),
                                    since=mode.get('occurred_at', '')))
    return dict(management_revision=len(events), unlinked_history=list(map(_public, missing)),
                management_review=bool(missing_ids) or any(g['management']['review'] for g in groups))


def _targets(command, group):
    management = group['management']
    action = command['action']
    steps = command['steps']
    if bool(steps) != (action in ('request', 'complete', 'cancel')):
        raise ValueError('Select the affected retest steps only.')
    indexed = {(s['row_id'], s['step_token']): s for s in group['steps']}
    result = []
    for target in steps:
        key = target['row_id'], target['step_token']
        row = indexed.pop(key, None)
        if not row:
            raise Conflict('Select distinct steps from the current Matrix group.')
        if action == 'request':
            if not row['can_retest'] or target.get('retest_id'):
                raise Conflict('Check execution and outstanding retests before requesting another retest.')
            if not row['effective_tested'] and not command['confirmed']:
                raise ValueError('Verify the historical execution before requesting a retest.')
            result.append(dict(target, retest_id=str(uuid4()), reason=command['reason'], detail=command['detail']))
        else:
            key = target.get('retest_id')
            if not key or row.get('retest_id') != key:
                raise Conflict('This retest is no longer pending. Refresh the group.')
            result.append(next(t for t in management['pending'] if t['retest_id'] == key))
    return result


def _same_scope_events(events, history, lineage, signature, group_id):
    # Revisions can change row and group IDs. Verify continuity once per source
    # scope, including any intervening revision that changed then reverted.
    verified = {}
    closed = closed_management_ids(events)
    for event in events:
        if _prior_closed_event(event, history[-1], closed) and event['group_id'] == group_id:
            yield event
            continue
        if event['lineage'] != lineage or event['signature'] != signature:
            continue
        key = event['matrix_revision'], event['matrix_id'], event['group_id']
        if key not in verified:
            verified[key] = _continuous(event, history)
        if verified[key]:
            yield event


def _event(command, group, snapshot, history, events, actor, now, user):
    management = group['management']
    action = command['action']
    if (command['scope'] != management['scope'] or command['revision'] != management['revision']
            or action not in management['actions']):
        raise Conflict('The group changed or this action is unavailable. Refresh and check Test Status.')
    validate_reason(action, command['reason'], command['detail'], command['confirmed'])
    if action == 'complete' and management['mode'] and not command['confirmed']:
        raise ValueError('Confirm this is a record of a previously completed retest.')
    targets = _targets(command, group)
    closes = []
    if action in ('resume', 'stop', 'reopen') and management['mode_id']:
        closes = [management['mode_id']]
    elif action in ('complete', 'cancel'):
        closes = [t['retest_id'] for t in targets]
    elif action == 'resolve':
        closes = management['resolve_ids']
    occurred = command.get('occurred_at', now)
    if 'occurred_at' in command and not (action == 'complete' and management['mode']):
        raise ValueError('An earlier time is only available when backfilling a retest.')
    original = next(g for g in snapshot.groups if g.confirmed_group_id == group['group_id'])
    lineage = group_lineage(snapshot, original)
    signature = group_signature(snapshot, original)
    if action == 'complete' and (not management['mode'] or 'occurred_at' in command):
        with stage('check_retest_time'):
            validate_completion_time(occurred, now, targets,
                                     _same_scope_events(events, history, lineage, signature, original.confirmed_group_id))
    return dict(command, steps=targets, closes=closes, project_id=snapshot.version.project_id,
                matrix_revision=snapshot.version.confirmed_revision, lineage=lineage,
                group_label=group['group_label'], signature=signature,
                recorded_at=now, occurred_at=occurred, actor=actor, sequence=len(events)+1,
                operator_id=user.user_id if user else None, actor_source='session' if user else 'project_leader',
                previous=events[-1]['checksum'] if events else '', request_digest=digest(command), basis={})


def change(service, project_id, command, user=None):
    ws, measurements = service.detailed
    with stage('check_access'):
        if reason := ws._protection(project_id):
            raise WorksheetLocked(reason)
        service.guard(project_id)
        snapshot = service.matrices.get_active_by_project(project_id)
        if not snapshot or snapshot.version.confirmed_matrix_id != command['matrix_id']:
            raise Conflict('Matrix changed. Reopen Test Status.')
    with stage('check_group_scope'):
        history, records, facts = service.inputs(snapshot)
        events = facts['management']

        def response():
            result = _project(snapshot, history, records, facts, service.detailed)
            return dict(result, read_only=None)

        for event in events:
            if event['request_id'] == command['request_id']:
                if event['request_digest'] != digest(command):
                    raise Conflict('This request was already used for a different operation.')
                return response()
        # Only a verified exclusion can change eligibility. Inspect it when present,
        # then check full engineering / Word evidence once for the returned projection.
        view = _project(snapshot, history, records, facts, None, worksheet=lambda: ws)
        group = next((g for g in view['groups'] if g['group_id'] == command['group_id']), None)
        if not group:
            raise Conflict('Check the selected group in the current Matrix.')
        actor = user.display_name if user else checked_leader(ws.read_profile())
        event = _event(command, group, snapshot, history, events, actor, service.clock(), user)
    if command['action'] == 'complete':
        from .report_authoring.retest_evidence import capture
        with stage('check_retest_evidence'):
            event['basis'] = capture(ws, measurements, ws._plan(project_id, command['matrix_id']), event, events)
    with stage('append_management_event'):
        event['checksum'] = digest(event)
        service.records.append_management(project_id, event)
    with stage('refresh_test_status'):
        facts['management'] = [*events, event]
        return response()
