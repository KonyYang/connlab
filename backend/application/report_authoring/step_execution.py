"""Explicit progress on the current Matrix. The report body is never an execution log."""
from collections.abc import Callable
from dataclasses import dataclass
import logging

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from backend.domain.confirmed_matrix_authority_models import ConfirmedMatrixSnapshot
from backend.domain.group_progress import execution_counts, restrictions, test_times
from backend.domain.results_worksheet import checked_leader, execution_restriction
from backend.domain.step_execution import inverse_changes, validate_history
from backend.domain.worksheet_sample_notes import step_sample_notes
from .delivery_scope import step_key
from .detail_outcomes import detail_complete, recheck_details
from .worksheet_drafts import WorksheetLocked, _digest


def _actor(service):
    try:
        return checked_leader(service.read_profile())
    except ValueError:
        return None
    except OSError:
        logging.getLogger(__name__).warning('Recording progress without local Project Leader.', exc_info=True)
        return None


def execution_snapshot(plan, history, notes, active_exclusions, exclusions, professional, *, initial=None, drafts=()):
    """Compute eligibility and denominators once for Report, Workspace and Projects."""
    exclusions = dict(exclusions)
    for key, at in professional.items():
        exclusions[key] = max(exclusions.get(key, ''), at)
    states = validate_history(history, initial=initial)
    times = test_times(history, initial=initial) if exclusions else {}
    # An explicit current N/A suspends sample coverage until the step is applicable again.
    ordinary_na = {step_key(d) for d in drafts if d.get('current_execution') and d.get('excluded_from_execution')}
    composites = {step_key(d): d for d in drafts if d.get('execution_details')}
    rows, scopes, counts = [], {}, {}
    for group in plan['groups']:
        members = []
        start = len(rows)
        tokens = [step['token'] for step in group['rows']]
        if not group['id'] or group['id'] in scopes or not all(tokens) or len(set(tokens)) != len(tokens):
            raise Conflict('Ambiguous Matrix step. Check the group in Workbench.')
        scoped_notes = step_sample_notes(notes.get(group['id']), tokens)
        for step, note in zip(group['rows'], scoped_notes, strict=True):
            key = (group['id'], step['row_id'], step['token'])
            if not key[1]:
                raise Conflict('Missing Matrix row identity. Check the step in Workbench.')
            state = states.get(key, 'unknown')
            excluded = key in active_exclusions
            issue = (None, None) if excluded and key in ordinary_na else execution_restriction(step, note)
            restriction, blocked = restrictions(issue, excluded, state, times.get(key), exclusions.get(key))
            summary = recheck_details(composites[key], step) if key in composites else None
            if summary:
                state = 'tested' if detail_complete(summary) else 'not_tested'
                blocked = blocked or 'Edit Done on the execution details for this step.'
            # Applicability changes invalidate an outstanding batch, ordinary text edits do not.
            members.append([*key, restriction, blocked, exclusions.get(key)])
            rows.append(dict(group_id=key[0], row_id=key[1], step_token=key[2], state=state,
                             restriction=restriction, blocked=blocked, eligible=not restriction,
                             effective_tested=state == 'tested' and not restriction))
            if summary:
                rows[-1]['detail_summary'] = summary
        scopes[group['id']] = _digest(members)
        counts[group['id']] = execution_counts(rows[start:])
    if not states.keys() <= {step_key(row) for row in rows}:
        raise Conflict('Tested history no longer matches the Matrix. Review the saved project.')
    return dict(project_id=plan['project_id'], matrix_id=plan['matrix_id'],
                revision=len(history) + (initial.revision if initial else 0),
                rows=rows, scopes=scopes, group_counts=counts)


@dataclass(frozen=True)
class ExecutionRead:
    current: dict
    history: list
    project: Callable
    plan: dict
    drafts: list
    linked: set
    management: list
    snapshot: ConfirmedMatrixSnapshot


def read_execution(service, project_id, matrix_id, *, conservative_exclusions=False):
    from .results_worksheet import plan_for_snapshot
    snapshot = service.matrices.get_active_by_project(project_id)
    if (not snapshot or snapshot.version.confirmed_matrix_id != matrix_id
            or snapshot.version.project_id != project_id):
        raise Conflict('The confirmed Matrix changed. Reopen the step from Workbench.')
    plan = plan_for_snapshot(snapshot)
    store = service.store
    history = store.progress_history(project_id, matrix_id)
    initial = store.initial_progress(matrix_id)
    drafts = store.rows(project_id, matrix_id)
    from .detail_references import refresh_references
    refresh_references(service, project_id, drafts)
    exclusions = store.last_exclusions(project_id, matrix_id) if drafts else {}
    linked, professional = store.professional_exclusions(project_id, matrix_id)
    if any(draft.get('execution_details') for draft in drafts):
        from .resistance_targets import retained_dataset_steps
        linked = linked | retained_dataset_steps(service, plan)
    if conservative_exclusions:
        # The shortcut must not open Word. Treat every possible N/A as excluded.
        # The caller must match the resulting group scope to its reviewed scope.
        active = set(professional)
        active.update(step_key(d) for d in drafts if d.get('excluded_from_execution')
                      or (d.get('decision') or {}).get('outcome') == 'not_applicable')
    else:
        from .status_evidence import checked_exclusions
        active = checked_exclusions(lambda: service, plan, drafts, linked, professional)

    management = store.management_events(project_id)
    records = store.group_records(project_id)
    history_needed = any(r.completed for r in records) or any(e['matrix_id'] != matrix_id for e in management)
    current_plan = history_needed and service.matrices.is_current_copy(matrix_id)
    versions = service.matrices.list_by_project(project_id) if history_needed and not current_plan else [snapshot]
    previous = [v.version.confirmed_matrix_id for v in versions if v.version.confirmed_matrix_id != matrix_id]
    prior = {key[0] for entries in store.prior_progress(project_id, previous)
             for key, state in entries.items() if state == 'not_tested'}

    def project(events):
        result = execution_snapshot(plan, events, notes, active, exclusions, professional, initial=initial, drafts=drafts)
        result['management_revision'] = len(management)
        result['matrix_revision'] = snapshot.version.confirmed_revision
        result['result_confirmation'] = True
        result['current_execution'] = True
        from ..group_completion_service import navigation
        navigation(result, versions, records, prior, management, current=current_plan)
        return result

    notes = {g.confirmed_group_id: g.sample_note for g in snapshot.groups}
    current = project(history)
    current['read_only'] = service._protection(project_id) or None
    return ExecutionRead(current, history, project, plan, drafts, linked, management, snapshot)


def _read(service, project_id, matrix_id):
    read = read_execution(service, project_id, matrix_id)
    return read.current, read.history, read.project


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
    if 'row_id' in command and targets[0].get('detail_summary'):
        raise Conflict(targets[0]['blocked'])
    mark = command['action'] == 'test'
    if 'row_id' not in command:
        targets = [r for r in targets if not r['blocked']]
    return [dict(group_id=group, row_id=r['row_id'], step_token=r['step_token'],
                 before=r['state'], after='tested' if mark else 'not_tested')
            for r in targets if (r['state'] == 'tested') != mark]


def change_progress(service, project_id, command, *, current_execution=False, preserve_values=False):
    from .current_results import adopt_inspection_results, adopted_receipt
    original = command
    if command['action'] != 'undo' and 'row_id' in command and 'step_token' in command:
        from backend.application.matrix_step_identity import current_target
        command = current_target(service.matrices, project_id, command)
    read = read_execution(service, project_id, command['matrix_id'])
    current, history, project = read.current, read.history, read.project
    previous = history[-1] if history else None
    if current['read_only']:
        raise WorksheetLocked(current['read_only'])
    batch = command['action'] != 'undo' and 'row_id' not in command and 'step_token' not in command
    if batch != ('scope' in command) or (batch and not command['scope']):
        raise ValueError('A current group scope is required only for whole-group changes.')
    reordered = command is not original
    # A current plan keeps its Matrix ID. A moved step still needs a verifiable
    # destination, including when the client retries or the action was a no-op.
    relocation = {}
    if current_execution and reordered:
        relocation = dict(retargeted_request_id=original['request_id'],
                          retargeted_step={key: command[key] for key in ('group_id', 'row_id', 'step_token')})
    retry = (service.store.applied_step_action(command, history) if current_execution and not batch
             and 'row_id' in command and 'step_token' in command else previous)
    if retry and command['request_id'] == retry['command']['request_id']:
        if reordered or current_execution or current['revision'] > len(history):
            command = dict(command, revision=retry['command']['revision'])
        if command != retry['command']:
            raise Conflict('This Tested request ID has already been used.')
        receipt = dict(current, changed=len(retry['changes']), **relocation)
        if current_execution:
            receipt['adopted'] = adopted_receipt(service, read.plan, command['request_id'])
        return receipt
    if reordered or (current_execution and 'row_id' in command and current['revision'] != command['revision']):
        service.store.check_step_write(project_id, original, command, history)
        command = dict(command, revision=current['revision'])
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
    if command['action'] == 'undo':
        prior_scope = previous['command'].get('scope')
        if prior_scope and prior_scope != current['scopes'].get(command['group_id']):
            raise Conflict('The applicable steps changed. Refresh and check this group before undoing.')
    if not changes:
        return dict(current, changed=0, **relocation, **({'adopted': []} if current_execution else {}))
    for change in changes:
        row = rows.get(step_key(change))
        if not row or row.get('detail_summary') or row['state'] != change['before']:
            raise Conflict('Step identity changed. Refresh to review progress.')
        if current_execution and row['restriction'] == 'not_applicable':
            raise Conflict('Restore applicability before changing Tested.')
        if (change['after'] == 'tested' or command['action'] == 'undo') and row['blocked']:
            raise Conflict(row['blocked'])
    # The public counter survives publication. Only the local undo journal starts at zero.
    event = dict(command=dict(command, revision=len(history)), changes=changes,
                 actor=_actor(service), saved_at=service.authoring._now())
    updated = project([*history, event])
    if command['action'] == 'undo':
        affected = {step_key(change) for change in changes}
        if any(row['blocked'] and step_key(row) in affected for row in updated['rows']):
            raise Conflict('Check the changed execution scope before restoring progress.')
    if current_execution:
        updated['adopted'] = (adopt_inspection_results(service, read, changes, command['request_id'],
                                                   event['saved_at'], preserve_values)
                              if command['action'] == 'test' else [])
        if not batch and command['action'] in ('test', 'clear') and len(changes) == 1:
            from .ordinary_history import start_current_on_done
            updated['adopted'].extend(start_current_on_done(service, read, changes[0], command['request_id'],
                                                           event['saved_at']))
    service.store.append_progress(project_id, event)
    return dict(updated, read_only=None, changed=len(changes), **relocation)
