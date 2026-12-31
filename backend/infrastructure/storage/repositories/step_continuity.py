"""Read existing physical records by the current Step binding during the storage transition."""
from collections import defaultdict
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
