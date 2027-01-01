"""Publish a current-only Matrix in an explicitly isolated project copy."""
from dataclasses import replace
from hashlib import sha256
import json
from uuid import uuid4

from sqlalchemy import delete, func, or_, select, update

from backend.application.matrix_editor_session_contracts import (
    MatrixConditionChange, MatrixEditorSessionDraftConflictError as Conflict,
)
from backend.application.matrix_step_identity import changed_conditions, current_plan_snapshot, current_step_keys, quantity_key
from backend.application.confirmed_matrix_test_record_preview_service import project_confirmed_matrix
from backend.domain.group_progress import test_times
from backend.domain.step_execution import ExecutionStart, validate_history
from ..models_confirmed_matrix_authority import (
    ConfirmedMatrixCellModel, ConfirmedMatrixStepQuantityModel,
    ConfirmedMatrixDurationAuthorityModel, ConfirmedMatrixStepTextOverrideModel,
    ConfirmedMatrixGroupModel as Group, ConfirmedMatrixRowModel as Row,
    ConfirmedMatrixVersionModel as Matrix,
)
from ..models_project_matrix_draft import ProjectMatrixDraftRecordModel as Scratch
from ..models_report_authoring import (
    ResultsWorksheetRevisionModel as Worksheet, StepExecutionRevisionModel as Event,
    MeasurementReviewRevisionModel, ReportAuthoringRevisionModel as Report,
)
from ..models_result_dataset import ResultDatasetRevisionModel, ReportDraftRevisionModel
from .current_execution import read_current, encode_start
from .project_matrix_draft import ProjectMatrixDraftRepository
from .report_authoring import ReportAuthoringRepository
from .results_worksheet import WorksheetRepository


def _require_complete_bindings(plan):
    steps = {(step.confirmed_group_id, step.confirmed_row_id, str(step.sequence) + (step.suffix_note or ''))
             for group in project_confirmed_matrix(plan).groups for step in group.steps}
    if steps != {quantity_key(q) for q in plan.step_quantities}:
        raise Conflict('The plan has incomplete step identities. Keep the original copy.')


def check_current_copy(session, project_id, *, for_editor=False):
    """Read-only admission check, repeated under the plan write lock before an explicit edit."""
    from .confirmed_matrix_authority import ConfirmedMatrixAuthorityRepository
    roots = session.scalars(select(Matrix).where(Matrix.project_id == project_id).limit(2)).all()
    if len(roots) != 1 or not roots[0].is_active_authority:
        if for_editor:
            raise Conflict('Existing Matrix history protects this plan. Edit execution details in Chapter 6.')
        raise Conflict('Prepare a separate single-plan copy before converting this project.')
    if roots[0].current_execution_json is None:
        if session.scalar(select(Event.revision).where(Event.project_id == project_id).limit(1)):
            raise Conflict('Keep the original execution journal and edit execution details in Chapter 6.')
        plan = ConfirmedMatrixAuthorityRepository(session).get_active_by_project(project_id)
        _require_complete_bindings(plan)
        targets = current_step_keys(plan, plan)
        if len(targets) != len(plan.step_quantities):
            raise Conflict('Review duplicate step identities in Matrix before editing this plan.')
        _worksheet_moves(session, roots[0], targets)
        store = WorksheetRepository(session)
        if store.group_records(project_id) or store.management_events(project_id):
            raise Conflict('Group records or retests protect this plan. Review the affected steps in Chapter 6.')
        _check_links(store, plan, plan, targets)
    return roots[0]


def enable_current_copy(session, project_id):
    """Explicit conversion entry for a single-plan copy. Never called at application startup."""
    root = check_current_copy(session, project_id)
    if root.current_execution_json is None:
        root.current_execution_json = '[]'
        session.flush()


def _execution(store, root, retained):
    """Close the working journal at publication. Carry real times, never inferred decisions."""
    history = store.progress_history(root.project_id, root.confirmed_matrix_id)
    initial, withdrawn = read_current(root.current_execution_json)
    states = validate_history(history, initial=initial)
    times = test_times(history, initial=initial)
    if any(key not in retained and state == 'tested' for key, state in states.items()):
        raise Conflict('A changed step has recorded execution. The plan and its data have been kept.')
    changes = dict(initial.last_changed)
    for revision, event in enumerate(history, start=initial.revision + 1):
        for change in event['changes']:
            changes[change['group_id'], change['row_id'], change['step_token']] = revision
    return ExecutionStart(states, times, changes, initial.revision + len(history)), withdrawn


def _remap_execution(facts, targets, retained, withdrawn):
    return encode_start(ExecutionStart(
        # A cancelled check contributes only its concurrency counter to a new condition.
        {retained[k]: v if k in targets else 'unknown' for k, v in facts.states.items() if k in retained},
        {targets[k]: v for k, v in facts.tested_at.items() if v and k in targets},
        {retained[k]: v for k, v in facts.last_changed.items() if k in retained},
        facts.revision,
    ), withdrawn)


def _check_retired_references(session, previous, snapshot):
    groups = {g.confirmed_group_id for g in previous.groups} - {g.confirmed_group_id for g in snapshot.groups}
    rows = {r.confirmed_row_id for r in previous.rows} - {r.confirmed_row_id for r in snapshot.rows}
    if not (groups or rows):
        return
    # Earlier evidence receipts must remain portable even after a mapping was moved or withdrawn.
    for section in ('mappings', 'results', 'photos'):
        entries = func.json_each(Report.payload_json, '$.' + section).table_valued('value', joins_implicitly=True)
        refs = select(Report.id).select_from(Report, entries).where(
            Report.project_id == previous.version.project_id,
            func.json_extract(entries.c.value, '$.matrix_id') == previous.version.confirmed_matrix_id,
            or_(func.json_extract(entries.c.value, '$.group_id').in_(groups),
                func.json_extract(entries.c.value, '$.row_id').in_(rows)))
        if session.scalar(refs.limit(1)) is not None:
            raise Conflict('This change would detach a source record. Its original plan has been kept.')


def _photo_links(report, matrix, targets):
    """Move step coordinates in the current template's photo slots. Preserve original files and receipts."""
    if not report.outputs:
        return report.outputs
    output = report.outputs[-1]
    evidence = output.get('evidence', {})
    assignments = []
    for item in evidence.get('assignments', ()):
        binding = evidence.get('photo_matrices', {}).get(item['slot_id'])
        if not binding:
            binding = (evidence.get('photo_plan') or evidence.get('result_group') or {}).get('matrix_id')
        if item.get('row_id') and binding in (None, matrix):
            key = (item.get('group_id'), item['row_id'], item.get('step_token'))
            target = targets.get(key)
            if not target or (target != key and not (report.live or {}).get('current_workspace')):
                raise Conflict(f'Step {key[2]} has a photo assignment. Keep its test conditions and scope.')
            item = dict(item, group_id=target[0], row_id=target[1], step_token=target[2])
        assignments.append(item)
    if assignments and assignments != evidence['assignments']:
        return (*report.outputs[:-1], dict(output, evidence=dict(evidence, assignments=assignments)))
    return report.outputs


def _check_links(store, previous, snapshot, targets):
    from backend.application.report_authoring.internal_state import ordinary_template_workspace
    project = previous.version.project_id
    management = store.management_events(project)
    if management:
        from backend.application.group_management import unchanged_closed_groups
        if not unchanged_closed_groups(previous, snapshot, management, targets):
            raise Conflict('This copy contains group records or retests. Keep the existing plan.')
    records = store.group_records(project)
    if records:
        from backend.application.group_completion_service import current_group_records_match
        if not current_group_records_match(previous, snapshot, records):
            raise Conflict('This edit would change a group with recorded completion or notes. Keep its scope unchanged.')
    for model in (ResultDatasetRevisionModel, ReportDraftRevisionModel, MeasurementReviewRevisionModel):
        if store.session.scalar(select(model.project_id).where(model.project_id == project).limit(1)):
            raise Conflict('This copy contains protected measurements or records. Keep the existing plan.')
    reports = ReportAuthoringRepository(store.session)
    report = reports.get(project)
    if ((report.outputs and not ordinary_template_workspace(report))
            or report.delivery or report.results or report.customer_outputs or report.assembly_plan
            or any(d.get('formal_release') is True for d in reports.completed_deliveries(project))):
        raise Conflict('This copy contains protected report records. Keep the existing plan.')
    mappings = []
    for item in report.mappings:
        if item.matrix_id == previous.version.confirmed_matrix_id and item.row_id:
            key = item.group_id, item.row_id, item.step_token
            target = targets.get(key)
            if not target or (target != key and (item.report_target or item.kind not in ('photo', 'temperature'))):
                raise Conflict('This change would detach a linked source. Its original plan has been kept.')
            item = replace(item, group_id=target[0], row_id=target[1], step_token=target[2])
        mappings.append(item)
    outputs = _photo_links(report, previous.version.confirmed_matrix_id, targets)
    if tuple(mappings) != report.mappings or outputs is not report.outputs:
        if previous is snapshot:
            raise Conflict('Open Matrix to review the existing report links before editing this plan.')
        reports.save(replace(report, mappings=tuple(mappings), outputs=outputs), report.revision)
    # Current, editable references now have their new address in this transaction.
    # Immutable older receipts still pointing at a retired row must block the whole change.
    _check_retired_references(store.session, previous, snapshot)


def _release_empty_row(session, record, payload, *, later_marker, withdrawn):
    """Remove only an empty edit buffer. No substantive record may become detached."""
    from backend.application.report_authoring.current_results import na_placeholder
    metadata = {'group_id', 'row_id', 'step_token', 'version', 'basis', 'current_execution', 'observation_mode'}
    comment = ' '.join(payload.get('comment', '').casefold().split())
    if later_marker is not None and payload.get('excluded_from_execution') and payload.get('exclusion_reason'):
        metadata.update(('excluded_from_execution', 'exclusion_reason'))
        withdrawn.append(dict(group_id=record.group_id, row_id=record.row_id, step_token=record.step_token,
                              request_id=record.request_id, saved_at=record.saved_at, reason=payload['exclusion_reason']))
        later_marker = comment if na_placeholder(comment) else ''
    # Records arrive newest first. Only a restored blank followed backwards by
    # its confirmed marker permits releasing the matching autosaved fragments.
    if (comment and later_marker and later_marker.startswith(comment)
            and payload.get('body_fields') == {'comment': 'set'} and payload.get('na_previous_comment') is None):
        metadata.update(('comment', 'body_fields'))
    if payload.get('basis') not in ('none', None) or any(value for key, value in payload.items() if key not in metadata):
        raise Conflict('This change would detach a recorded result. Its original plan has been kept.')
    session.delete(record)
    return comment


def _protected_entry(session, key, kind):
    group, row, token = key
    label = session.get(Group, group).group_label.strip()
    prefix = label if label.casefold().startswith('group ') else f'Group {label}'
    test = session.get(Row, row).test_item
    return Conflict(f'{prefix} · Step {token} · {test} has a protected {kind} tied to this Matrix. '
                    'Review the original entry in Chapter 6. The plan has been kept.')


def _worksheet_moves(session, root, targets, retained=None, withdrawn=None):
    """Protect signed and professional data before offering any ordinary condition choice."""
    moves = []
    changed = {}
    removed = {}
    protected = None
    rows = select(Worksheet).where(Worksheet.matrix_id == root.confirmed_matrix_id).order_by(Worksheet.version.desc())
    for record in session.scalars(rows):
        key = record.group_id, record.row_id, record.step_token
        target = targets.get(key) or (retained or {}).get(key)
        payload = json.loads(record.payload_json)
        if payload.get('detail_origin'):
            raise _protected_entry(session, key, 'Chapter 6 result')
        if any(payload.get(field) for field in (
                'decision', 'measurement_id', 'temperature_basis', 'revocation', 'reviewed_scope')):
            kind = 'measurement' if payload.get('measurement_id') or payload.get('temperature_basis') else 'result'
            # Name the affected entry first. Historical signatures remain bound
            # to the original Matrix even when the requested edit is elsewhere.
            if key not in targets or target != key:
                raise _protected_entry(session, key, kind)
            protected = protected or (key, kind)
            continue
        if not target and withdrawn is not None:
            removed[key] = _release_empty_row(session, record, payload,
                                              later_marker=removed.get(key), withdrawn=withdrawn)
            continue
        if not target:
            raise Conflict('This change would detach a recorded result. Its original plan has been kept.')
        if key not in targets and key not in changed:
            if any(payload.get(field) for field in (
                    'base_result', 'base_comment', 'customer_exemption', 'excluded_from_execution',
                    'exclusion_reason', 'suggestion_id', 'quick_fill', 'na_previous_comment')):
                raise Conflict('A changed step has protected data. Its original plan has been kept.')
            changed[key] = payload
        if target != key:
            moves.append((record, payload, target))
    if protected:
        raise _protected_entry(session, *protected)
    return moves, changed


def _resolve_conditions(previous, plan, facts, changed, targets, retained, action, token):
    affected = {key for key, state in facts.states.items() if state == 'tested' and key not in targets}
    affected.update(k for k, row in changed.items() if any(
        row.get(f) for f in ('result', 'comment', 'observation', 'execution_details')))
    if not affected:
        if action or token:
            raise Conflict('The affected tests changed. Check the current plan before confirming.')
        return {}
    changes = changed_conditions(previous, plan, {k: retained[k] for k in sorted(affected)})
    if changes.keys() != affected:
        raise Conflict('A changed step has recorded execution or results. Its original plan has been kept.')
    # Bind the decision to the affected facts, not the whole project's activity or new random row IDs.
    evidence = [(k, label, changed.get(k, {}).get('version'), facts.last_changed.get(k))
                for k, (label, _) in changes.items()]
    basis = [plan.version.confirmed_matrix_id, plan.version.confirmed_revision, evidence]
    expected = sha256(json.dumps(basis).encode()).hexdigest()
    if token != expected or action not in ('correct', 'retest'):
        raise MatrixConditionChange([label for label, _ in changes.values()], expected)
    if action == 'correct':
        targets.update({k: retained[k] for k in affected})
        return {}
    return {retained[k]: dict(condition=old, tested_at=facts.tested_at.get(k),
                              state=facts.states.get(k, 'unknown'), worksheet_version=changed.get(k, {}).get('version', 0))
            for k, (_, old) in changes.items()}


def _start_changed_conditions(session, plan, retests, changed, retained):
    """A composite correction needs a new checked scope even when observations are retained."""
    updates = {key: (prior['worksheet_version'], dict(prior_execution=prior)) for key, prior in retests.items()}
    if any(row.get('execution_details') for row in changed.values()):
        from backend.application.matrix_step_identity import binding
        from backend.application.report_authoring.detail_outcomes import changed_detail_scope
        from backend.application.report_authoring.results_worksheet import plan_for_snapshot
        projected = plan_for_snapshot(plan)
        parents = {(g['id'], s['row_id'], s['token']): s for g in projected['groups'] for s in g['rows']}
        identities = {quantity_key(q): binding(q) for q in plan.step_quantities}
        for key, previous in changed.items():
            if previous.get('execution_details'):
                new = retained[key]
                fields = changed_detail_scope(previous, parents[new], identities[new], retest=retests.get(new))
                updates[new] = previous['version'], fields
    for (group, row, step), (previous_version, fields) in updates.items():
        version = previous_version + 1
        payload = dict(group_id=group, row_id=row, step_token=step, version=version, current_execution=True,
                       result='', comment='', observation='', observation_mode='result',
                       decision=None, basis='none', base_result='', base_comment='', body_fields={}, **fields)
        raw = json.dumps(payload, ensure_ascii=False)
        session.add(Worksheet(project_id=plan.version.project_id, matrix_id=plan.version.confirmed_matrix_id,
                              group_id=group, row_id=row, step_token=step, version=version,
                              request_id=str(uuid4()), request_sha256=sha256(raw.encode()).hexdigest(),
                              saved_at=plan.version.confirmed_at, payload_json=raw))


def _replace_axis(session, root_id, model, order, items):
    # Vacate the old positions before swapping two live rows under the unique order constraint.
    scope = model.confirmed_matrix_id == root_id
    session.execute(update(model).where(scope).values({order: -order - 1}))
    for item in items:
        session.merge(item)


def publish_current(repository, root, published, condition_action=None, condition_token=None):
    """One transaction, one current root. Never activate this path for an existing library implicitly."""
    from .confirmed_matrix_authority import _to_group_models, _to_row_models, _to_version_model
    session = repository._session
    matrix = root.confirmed_matrix_id
    previous = repository._build_snapshot(root)
    snapshot = current_plan_snapshot(previous, published)
    _require_complete_bindings(snapshot)
    targets = current_step_keys(previous, snapshot)
    retained = current_step_keys(previous, snapshot, require_same_scope=False)
    # Take SQLite's write reservation before reading any worksheet data.
    locked = session.execute(update(Matrix).where(
        Matrix.confirmed_matrix_id == matrix, Matrix.is_active_authority.is_(True),
        Matrix.current_execution_json.is_not(None),
        Matrix.confirmed_revision == published.version.confirmed_revision - 1,
    ).values(confirmed_revision=published.version.confirmed_revision))
    if locked.rowcount != 1:
        raise LookupError('The current plan changed during publication.')
    store = WorksheetRepository(session)
    facts, withdrawn = _execution(store, root, retained)
    moves, changed = _worksheet_moves(session, root, targets, retained, withdrawn)
    _check_links(store, previous, snapshot, targets)
    retests = _resolve_conditions(previous, snapshot, facts, changed, targets, retained,
                                  condition_action, condition_token)
    start = _remap_execution(facts, targets, retained, withdrawn)
    old_draft = session.get(Scratch, root.project_matrix_draft_id)
    scratch = session.get(Scratch, snapshot.version.project_matrix_draft_id)
    scratch.base_confirmed_matrix_id = None
    replacement = _to_version_model(snapshot.version)
    replacement.current_execution_json = start
    session.merge(replacement)
    for model in (ConfirmedMatrixStepTextOverrideModel, ConfirmedMatrixDurationAuthorityModel,
                  ConfirmedMatrixStepQuantityModel, ConfirmedMatrixCellModel):
        session.execute(delete(model).where(model.confirmed_matrix_id == matrix))
    _replace_axis(session, matrix, Group, Group.group_order, _to_group_models(snapshot.groups))
    _replace_axis(session, matrix, Row, Row.row_order, _to_row_models(snapshot.rows))
    session.flush()
    for record, payload, target in moves:
        record.group_id, record.row_id, record.step_token = target
        payload.update(group_id=target[0], row_id=target[1], step_token=target[2])
        record.payload_json = json.dumps(payload, ensure_ascii=False)
    _start_changed_conditions(session, snapshot, retests, changed, retained)
    session.flush()
    for model, order in ((Group, Group.group_order), (Row, Row.row_order)):
        session.execute(delete(model).where(model.confirmed_matrix_id == matrix, order < 0))
    session.execute(delete(Event).where(Event.matrix_id == matrix))
    repository._store_details(snapshot)
    if old_draft is not scratch and not old_draft.source_import_id:
        ProjectMatrixDraftRepository(session).delete(old_draft.project_matrix_draft_id)
    return snapshot
