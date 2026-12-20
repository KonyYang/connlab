"""Explicit progress on the current Matrix. The report body is never an execution log."""
import logging

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from backend.domain.results_worksheet import checked_leader, incomplete_execution
from backend.domain.step_execution import inverse_changes, validate_history
from backend.domain.worksheet_sample_notes import step_sample_notes
from .delivery_scope import step_key
from .worksheet_drafts import WorksheetLocked, _digest, current_decision


def _actor(service):
    try:
        return checked_leader(service.read_profile())
    except ValueError:
        return None
    except OSError:
        logging.getLogger(__name__).warning('Recording progress without local Project Leader.', exc_info=True)
        return None


def _read(service, project_id, matrix_id):
    plan = service._plan(project_id, matrix_id)
    history = service.store.progress_history(project_id, matrix_id)
    states = validate_history(history)
    notes = service.store.group_sample_notes(matrix_id)
    excluded = {step_key(d): d for d in service.store.rows(project_id, matrix_id)
                if (d.get('decision') or {}).get('outcome') == 'not_applicable'}
    linked = service.store.associated_steps(project_id, matrix_id) if excluded else set()
    rows, scopes = [], {}
    for group in plan['groups']:
        members = []
        tokens = [step['token'] for step in group['rows']]
        if len(set(tokens)) != len(tokens):
            raise Conflict('Ambiguous Matrix step. Check the group in Workbench.')
        scoped_notes = step_sample_notes(notes.get(group['id']), tokens)
        for step, note in zip(group['rows'], scoped_notes, strict=True):
            key = (group['id'], step['row_id'], step['token'])
            blocked = incomplete_execution(step, note)
            if key in excluded and current_decision(excluded[key], step, linked)['decision']:
                blocked = 'Marked not applicable. Review this step before marking it Tested.'
            members.append([*key, blocked])
            rows.append(dict(group_id=key[0], row_id=key[1], step_token=key[2],
                             state=states.get(key, 'unknown'), blocked=blocked))
        scopes[group['id']] = _digest(members)
    if not states.keys() <= {step_key(row) for row in rows}:
        raise Conflict('Tested history no longer matches the Matrix. Review the saved project.')
    current = dict(project_id=project_id, matrix_id=matrix_id, revision=len(history), rows=rows, scopes=scopes,
                   read_only=service._protection(project_id) or None)
    return current, history[-1] if history else None


def progress(service, project_id, matrix_id):
    return _read(service, project_id, matrix_id)[0]


def _changes(command, rows, previous):
    group = command['group_id']
    if command['action'] == 'undo':
        if ('row_id' in command or 'step_token' in command or not previous
                or command.get('undo_request_id') != previous['command']['request_id']
                or previous['command']['action'] == 'undo' or previous['command']['group_id'] != group):
            raise Conflict('Only the last Tested action can be undone. Refresh to review progress.')
        return inverse_changes(previous)
    if 'undo_request_id' in command or ('row_id' in command) != ('step_token' in command):
        raise ValueError('Specify one complete step identity or the entire group.')
    targets = [row for key, row in rows.items() if key[0] == group]
    if 'row_id' in command:
        targets = [r for r in targets if step_key(r) == step_key(command)]
    if not targets:
        raise Conflict('Reopen the exact step from Workbench.')
    mark = command['action'] == 'test'
    if mark and 'row_id' not in command:
        targets = [r for r in targets if not r['blocked']]
    return [dict(group_id=group, row_id=r['row_id'], step_token=r['step_token'],
                 before=r['state'], after='tested' if mark else 'not_tested')
            for r in targets if (r['state'] == 'tested') != mark]


def change_progress(service, project_id, command):
    current, previous = _read(service, project_id, command['matrix_id'])
    if current['read_only']:
        raise WorksheetLocked(current['read_only'])
    batch = command['action'] != 'undo' and 'row_id' not in command and 'step_token' not in command
    if batch != ('scope' in command) or (batch and not command['scope']):
        raise ValueError('A current group scope is required only for whole-group changes.')
    if previous and command['request_id'] == previous['command']['request_id']:
        if command != previous['command']:
            raise Conflict('This Tested request ID has already been used.')
        return dict(current, changed=len(previous['changes']))
    if current['revision'] != command['revision']:
        raise Conflict('Tested progress changed. Refresh before changing it.')
    # Applicability can change without an execution revision, e.g. another
    # tab withdrawing a signed exclusion. Never expand the displayed group.
    if batch and current['scopes'].get(command['group_id']) != command['scope']:
        raise Conflict('The applicable steps changed. Refresh and check this group before continuing.')
    if service.store.progress_request_exists(project_id, command['request_id']):
        raise Conflict('This Tested request ID has already been used.')
    rows = {step_key(row): row for row in current['rows']}
    changes = _changes(command, rows, previous)
    if not changes:
        return dict(current, changed=0)
    for change in changes:
        row = rows.get(step_key(change))
        if not row or row['state'] != change['before']:
            raise Conflict('Step identity changed. Refresh to review progress.')
        if change['after'] == 'tested' and row['blocked']:
            raise Conflict(row['blocked'])
        row['state'] = change['after']
    service.store.append_progress(project_id, dict(command=command, changes=changes,
                                                  actor=_actor(service), saved_at=service.authoring._now()))
    return dict(current, revision=current['revision'] + 1, changed=len(changes))
