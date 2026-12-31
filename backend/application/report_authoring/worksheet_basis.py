"""Matrix identity and proven observation continuity for explicit result confirmation."""

from backend.application.group_completion_service import group_lineage, group_signature
from backend.domain.group_management import active_events
from backend.domain.report_authoring import ReportAuthoringConflict as Conflict

from .results_worksheet import plan_for_snapshot
from .worksheet_adoption import _cells, _index, _key, _signature, current_receipts
from .worksheet_drafts import _digest, _label, _target, current_decision, reviewed_scope


def _one(items):
    items = list(items)
    return items[0] if len(items) == 1 else None


def confirmation_issue(ws, plan, group, step, word):
    """Confirm project and Matrix identity only. Word protection stays in the existing write guard."""
    if (word.get('project_id') != plan['project_id'] or word.get('matrix_id') != plan['matrix_id']
            or _one(g for g in plan['groups'] if _label(g) == _label(group)) != group
            or _one(r for r in group['rows'] if r['token'] == step['token']) != step):
        return 'Check the project, Matrix group and step identity.'
    return ''


def _snapshot_target(snapshot, group_id, row_id):
    group = _one(g for g in snapshot.groups if g.confirmed_group_id == group_id)
    row = _one(r for r in snapshot.rows if r.confirmed_row_id == row_id)
    if not group or not row:
        raise Conflict('Check the Matrix identity before reviewing this step.')
    return group, row


def _lineage(row):
    return row.source_row_snapshot_id or row.draft_row_id


def _previous_target(snapshot, lineage, row_source, token):
    group = _one(g for g in snapshot.groups if group_lineage(snapshot, g) == lineage)
    row = _one(r for r in snapshot.rows if _lineage(r) == row_source)
    if not group or not row:
        return None
    plan = plan_for_snapshot(snapshot)
    try:
        projected, step = _target(plan, dict(group_id=group.confirmed_group_id, row_id=row.confirmed_row_id,
                                            step_token=token))
    except Conflict:
        return None
    return group, projected, step


def _prior_matrix(ws, plan, group, step, history):
    """Stop at the first broken link, including edits later undone in another revision."""
    snapshot = history[-1]
    original, row = _snapshot_target(snapshot, group['id'], step['row_id'])
    lineage, row_source = group_lineage(snapshot, original), _lineage(row)
    if (not lineage or not row_source or len(history) < 2 or
            _one(r for r in snapshot.rows if _lineage(r) == row_source) != row or
            _one(g for g in snapshot.groups if group_lineage(snapshot, g) == lineage) != original):
        return None
    revision = snapshot.version.confirmed_revision
    signature = group_signature(snapshot, original)
    current_key = group['id'], step['row_id'], step['token']
    stable = ws.store.progress_states(plan['project_id'], plan['matrix_id']).get(current_key) != 'not_tested'
    for old in reversed(history[:-1]):
        revision -= 1
        target = _previous_target(old, lineage, row_source, step['token'])
        if not target or old.version.confirmed_revision != revision or old.version.project_id != plan['project_id']:
            break
        old_group, projected, old_step = target
        stable &= (group_signature(old, old_group) == signature and
                   reviewed_scope(old_step) == reviewed_scope(step))
        matrix = old.version.confirmed_matrix_id
        key = projected['id'], old_step['row_id'], old_step['token']
        saved = ws.store.current(plan['project_id'], matrix, key)[2]
        if ws.store.progress_states(plan['project_id'], matrix).get(key) == 'not_tested':
            stable = False
        if saved or not stable or revision == history[0].version.confirmed_revision:
            return dict(matrix_id=matrix, revision=revision, stable=stable, key=key, lineage=lineage, saved=saved)
    return None


def _continue(ws, plan, group, step, word, prior, events):
    if (not prior or not prior['stable'] or not prior['saved'] or word['status'] != 'current'
            or not step['qualitative'] or step.get('metrics') or step.get('execution_issue')
            or confirmation_issue(ws, plan, group, step, word)):
        return None
    project, matrix, key = plan['project_id'], prior['matrix_id'], prior['key']
    group_events = [e for e in events if e['lineage'] == prior['lineage']]
    if any(e['lineage'] == prior['lineage'] for e in active_events(events).values()):
        return None
    if any(event['action'] == 'complete' and event['matrix_revision'] >= prior['revision']
           and any(s['step_token'] == step['token'] for s in event['steps']) for event in group_events):
        return None
    saved = prior['saved']
    if (not saved.get('decision') or saved['decision']['outcome'] != 'pass'
            or saved.get('reviewed_scope') != reviewed_scope(step)
            or saved.get('revocation') or saved.get('measurement_id')
            or not current_decision(saved, step, ws.store.associated_steps(project, matrix))['decision']
            or (group['id'], step['row_id'], step['token']) in ws.store.associated_steps(project, plan['matrix_id'])):
        return None
    # A current receipt must establish the same Word branch, scope and exact signed text.
    state = ws.authoring.repository.get(project)
    receipt = current_receipts(state)[0].get(key)
    entry = _index(word['groups'], word.get('contexts', {})).get(_key(group, step))
    if (not entry or not receipt or receipt['matrix_id'] != matrix or receipt['signature'] != _signature(saved)
            or receipt['context'] != _digest(entry[:2]) or _cells(saved) != entry[2]
            or _cells(receipt) != entry[2]):
        return None
    return dict(saved, matrix_id=matrix)


def continuity(ws, plan, group, step, word):
    """Return the proven observation and whether unsigned text has an intact physical lineage."""
    project = plan['project_id']
    key = group['id'], step['row_id'], step['token']
    if ws.store.current(project, plan['matrix_id'], key)[2]:
        return None, False
    history = ws.matrices.list_by_project(project)
    if not history or history[-1].version.confirmed_matrix_id != plan['matrix_id']:
        return None, False
    if len(history) == 1:
        return None, history[0].version.confirmed_revision == 1
    prior = _prior_matrix(ws, plan, group, step, history)
    if not prior or not prior['stable']:
        return None, False
    events = ws.store.management_events(project)
    if not prior['saved']:
        # Never infer an unseen predecessor's approval. With a complete
        # chain of unedited steps the group gesture is a new attestation.
        known = (prior['revision'] == 1 and prior['key'] not in ws.store.associated_steps(project, prior['matrix_id'])
                 and not any(e['lineage'] == prior['lineage'] and e['action'] == 'complete'
                             and any(s['step_token'] == step['token'] for s in e['steps']) for e in events))
        return None, known
    return _continue(ws, plan, group, step, word, prior, events), False
