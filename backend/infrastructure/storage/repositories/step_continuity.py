"""Read existing physical records by the current Step binding during the storage transition."""
from collections import Counter, defaultdict
import json

from sqlalchemy import func, select, tuple_

from backend.domain.results_worksheet import authored_fields
from backend.domain.step_execution import replay_bound_steps
from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixStepQuantityModel as Quantity, ConfirmedMatrixVersionModel as Matrix,
)
from backend.infrastructure.storage.models_report_authoring import (
    ResultsWorksheetRevisionModel as Draft, StepExecutionRevisionModel as Execution,
)


def _legacy_report_lock(repository, version):
    """A new legacy Matrix ID cannot project retained tables onto its new physical rows."""
    from backend.application.report_authoring.internal_state import is_internal
    from backend.application.report_authoring.summary_workspace import report_plan_blocker
    from .report_authoring import ReportAuthoringRepository

    state = ReportAuthoringRepository(repository._session).get(version.project_id)
    if not state.outputs or not is_internal(state):
        return ''
    if not (version.point_overrides or report_plan_blocker(state) or repository.legacy_plan_blocker(version.project_id)):
        return ('A new Matrix version would detach its execution details from the saved report. '
                'Review your Matrix draft and make the plan change in Report Editor.')
    return ('The saved report and execution details belong to this Matrix version. '
            'Keep this plan and edit the individual details in Chapter 6.')


def check_detail_continuity(repository, root, published):
    """A legacy publication changes every physical address, including an adopted body receipt."""
    from backend.application.matrix_editor_session_contracts import MatrixEditorSessionDraftConflictError as Conflict
    from backend.application.matrix_step_cell_projection import occurrence_counts
    from backend.application.matrix_step_identity import binding, current_step_keys, quantity_key
    from .results_worksheet import WorksheetRepository

    session = repository._session
    rows = WorksheetRepository(session).latest(root.project_id, root.confirmed_matrix_id)
    details = {key: row for key, (_, _, row) in rows.items()
               if row.get('execution_details') or row.get('historical_version')}
    if not details:
        return
    previous = repository._build_snapshot(root)
    report_lock = _legacy_report_lock(repository, previous.version)
    targets = current_step_keys(previous, published)
    bindings = {quantity_key(q): binding(q) for q in previous.step_quantities}
    labels = {g.confirmed_group_id: g.group_label or g.group_key for g in previous.groups}

    def occurrences(matrix):
        cells = occurrence_counts((c.confirmed_group_id, c.confirmed_row_id, c.cell_value) for c in matrix.cells)
        numbers = Counter((group, number) for (group, _), counts in cells.items() for number in counts.elements())
        scopes = Counter(binding(q)[1] for q in matrix.step_quantities)
        return {quantity_key(q): cells[q.confirmed_group_id, q.confirmed_row_id] for q in matrix.step_quantities
                if numbers[q.confirmed_group_id, q.step_sequence] == scopes[binding(q)[1]] == 1}

    old, new = occurrences(previous), occurrences(published)
    for key, draft in details.items():
        group = labels.get(key[0], 'Unknown group')
        name = f"{'Group ' if group.isdigit() else ''}{group} · Step {key[2]}"
        if draft.get('historical_version'):
            # The immutable revision belongs to a physical Matrix address. An inherited
            # result at the new address cannot establish the identity of that signature.
            raise Conflict(f'{name} is linked to an earlier signed observation on this Matrix. '
                           'Keep this version and edit the current result in Chapter 6.')
        if draft.get('detail_origin'):
            raise Conflict(f'{name} uses an original Chapter 6 result tied to this Matrix version. '
                           'Keep this version and edit its execution details in Chapter 6.')
        if report_lock:
            raise Conflict(f'{name} · {report_lock}')
        target = targets.get(key)
        identity = draft.get('step_id'), draft.get('execution_scope_id')
        if key not in old or target not in new or bindings.get(key) != identity:
            raise Conflict(f'{name} would lose its execution details. '
                           'Keep the original step, its conditions and a unique step number.')
        # A repeated cell cannot prove whether a surviving number was reused for a sibling.
        before, after = old[key], new[target]
        if (before.total() != 1 or after.total() != 1) and before != after:
            raise Conflict(f'{name} has execution details in a repeated test. '
                           'Keep its original set of step numbers in Matrix.')


def scope_map(session, matrix_ids):
    """Only projects with actual continuations need a compatibility lookup."""
    projects = select(Matrix.project_id).join(Quantity).where(
        Matrix.confirmed_matrix_id.in_(matrix_ids), Quantity.execution_scope_id.is_not(None))
    result = defaultdict(dict)
    rows = select(Matrix.project_id, Matrix.confirmed_matrix_id, Quantity.confirmed_group_id,
                  Quantity.confirmed_row_id, Quantity.step_sequence, Quantity.step_suffix_note,
                  Quantity.execution_scope_id, Quantity.confirmed_step_quantity_id).join(Quantity).where(
                      Matrix.project_id.in_(projects)).order_by(Matrix.confirmed_revision)
    for project, matrix, group, row, number, note, scope, origin in session.execute(rows):
        result[project].setdefault(matrix, {})[group, row, str(number) + (note or '')] = scope or origin
    return result


def initial_progress(session, matrices, *, inconsistent=None, loaded=None, scopes=None):
    from .results_worksheet import decode_progress
    if scopes is None:
        scopes = scope_map(session, matrices)
    if not scopes:
        return {}
    wanted = {m for steps in scopes.values() for m in steps}
    if loaded is not None:
        wanted.difference_update(matrices)
    events = defaultdict(list)
    for matrix, revision, request, payload in session.execute(select(
            Execution.matrix_id, Execution.revision, Execution.request_id, Execution.payload_json)
            .where(Execution.matrix_id.in_(wanted)).order_by(Execution.revision)):
        events[matrix].append((revision, request, payload))
    initial = {}
    for project, steps in scopes.items():
        if inconsistent is not None and project in inconsistent:
            continue
        try:
            histories = {m: decode_progress(m, events[m]) for m in steps if m in wanted}
            if loaded is not None:
                histories.update(loaded[project])
            initial.update(replay_bound_steps(steps, steps, histories))
        except (TypeError, KeyError, ValueError):
            if inconsistent is None:
                raise
            inconsistent.add(project)
    return initial


def prior_keys(session, project_id, matrix_id, key=None, *, scopes=None):
    """Reverse only bindings for the requested plan. Older draft rows stay immutable."""
    if scopes is None:
        scopes = scope_map(session, [matrix_id])
    steps = scopes.get(project_id, {})
    targets = {scope: target for target, scope in steps.get(matrix_id, {}).items()
               if key is None or key == target}
    mapping = {}
    for matrix, keys in steps.items():
        if matrix == matrix_id:
            break
        for previous, scope in keys.items():
            if scope in targets:
                mapping[matrix, *previous] = targets[scope]
    return mapping


def continued_drafts(session, project_id, matrix_id, key=None):
    mapping = prior_keys(session, project_id, matrix_id, key)
    return continued_by_project(session, {project_id: mapping}, exact=key is not None).get(project_id, {})


def continued_by_project(session, mappings, *, exact=False, inconsistent=None):
    """One query for the whole registry, scoped to plans with continuing steps."""
    matrices = {k[0] for mapping in mappings.values() for k in mapping}
    if not matrices:
        return {}
    result = defaultdict(dict)
    keys = (Draft.project_id, Draft.matrix_id, Draft.group_id, Draft.row_id, Draft.step_token)
    latest = select(*keys, func.max(Draft.version)).where(Draft.matrix_id.in_(matrices))
    if exact:
        latest = latest.where(tuple_(*keys).in_([(p, *k) for p, mapping in mappings.items() for k in mapping]))
    query = select(Draft).join(Matrix, Matrix.confirmed_matrix_id == Draft.matrix_id).where(
        Draft.project_id == Matrix.project_id, tuple_(*keys, Draft.version).in_(latest.group_by(*keys))
    ).order_by(Matrix.confirmed_revision.desc())
    seen = set()
    for record in session.scalars(query):
        project = record.project_id
        key = record.group_id, record.row_id, record.step_token
        target = mappings.get(project, {}).get((record.matrix_id, *key))
        if not target or (project, target) in seen:
            continue
        seen.add((project, target))
        try:
            row = _continued_row(json.loads(record.payload_json), key, target)
        except (KeyError, TypeError, ValueError):
            if inconsistent is None:
                raise
            inconsistent.add(project)
            continue
        if row is not None:
            result[project][target] = (record.request_id, record.request_sha256, row)
    return result


def _continued_row(old, key, target):
    """Never manufacture a signature or adopt a suggestion."""
    if not isinstance(old, dict) or key != (old.get('group_id'), old.get('row_id'), old.get('step_token')):
        raise ValueError('Worksheet step does not match its stored identity.')
    if (old.get('measurement_id') or old.get('removed_from')
            or old.get('suggestion_id') and 'body_fields' not in old):
        return None
    row = {k: old[k] for k in ('result', 'comment', 'observation', 'observation_mode',
           'basis', 'base_result', 'base_comment', 'body_fields', 'version', 'current_execution',
           'auto_comment', 'temperature_conflict', 'customer_exemption',
           'excluded_from_execution', 'exclusion_reason', 'na_previous_comment', 'na_previous_auto') if k in old}
    if old.get('execution_details'):
        row.update({k: old[k] for k in ('execution_details', 'detail_summary', 'step_id',
                    'execution_scope_id', 'expand_record', 'done', 'prior_execution') if k in old})
    row.update(group_id=target[0], row_id=target[1], step_token=target[2], decision=None)
    if old.get('basis') != 'none':
        row['body_fields'] = authored_fields(old)
        for field in ('result', 'comment'):
            if field not in row['body_fields']:
                row[field] = ''
        if row.get('observation_mode') == 'result':
            row['observation'] = row['result']
        row.update(basis='none', base_result='', base_comment='')
    if (old.get('decision') or {}).get('outcome') == 'not_applicable':
        row['excluded_from_execution'] = True
    return row
