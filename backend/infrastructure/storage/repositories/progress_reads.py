"""Set-based registry reads. Never load report bodies, attachments or measurement blocks."""
from collections import defaultdict
import json

from sqlalchemy import func, select, tuple_

from backend.infrastructure.storage.models_result_dataset import ResultDatasetRevisionModel as Dataset
from backend.infrastructure.storage.models_report_authoring import (
    MeasurementSourceRevisionModel as Source, ReportAuthoringRevisionModel as Report,
    ResultsWorksheetRevisionModel as Draft, StepExecutionRevisionModel as Execution,
)
from .current_execution import current_starts
from .results_worksheet import decode_progress, exclusion_history
from .step_continuity import continued_by_project, initial_progress, prior_keys, scope_map


_FINAL_DECISIONS = ('pass', 'fail', 'not_applicable')
_DRAFT_KEYS = (Draft.project_id, Draft.matrix_id, Draft.group_id, Draft.row_id, Draft.step_token)


def signed_failures(session, by_scope):
    """One batch for edited observations. A pending revision never resolves a signed failure."""
    unresolved = defaultdict(set)
    for scope, drafts in by_scope.items():
        for draft in drafts:
            if (draft['version'] > 1 and not draft.get('historical_version')
                    and (draft.get('decision') or {}).get('outcome') not in _FINAL_DECISIONS):
                unresolved[scope].add((draft['group_id'], draft['row_id'], draft['step_token']))
    failures = defaultdict(set)
    if not unresolved:
        return failures
    keys = _DRAFT_KEYS
    outcome = func.json_extract(Draft.payload_json, '$.decision.outcome')
    latest_decision = select(*keys, func.max(Draft.version)).where(
        Draft.matrix_id.in_({matrix for _, matrix in unresolved}),
        outcome.in_(_FINAL_DECISIONS),
        func.length(func.trim(func.json_extract(Draft.payload_json, '$.decision.confirmed_by'))) > 0,
        func.length(func.json_extract(Draft.payload_json, '$.decision.confirmed_at')) > 0,
    ).group_by(*keys)
    failed = select(*keys).where(tuple_(*keys, Draft.version).in_(latest_decision), outcome == 'fail')
    for project, matrix, group, row, token in session.execute(failed):
        key = group, row, token
        if key in unresolved.get((project, matrix), ()):
            failures[project].add(key)
    return failures


def report_index(session, active, *, prior=None):
    last = select(Report.project_id, func.max(Report.revision)).where(
        Report.project_id.in_(list(active))).group_by(Report.project_id)
    current = select(Report.project_id, Report.payload_json).where(
        tuple_(Report.project_id, Report.revision).in_(last)).cte()
    payload = current.c.payload_json
    # The internal editor accepts Done even before a measurement has any draft.
    # Read only the flags, so the registry uses the same rules without a document read.
    has_word, internal = set(), set()
    for project, outputs, editor in session.execute(select(
            current.c.project_id, func.json_array_length(payload, '$.outputs'),
            func.json_extract(payload, '$.live.internal'))):
        if outputs:
            has_word.add(project)
        if editor:
            internal.add(project)
    linked = defaultdict(set)
    exclusions = defaultdict(dict)
    for path, prefix in (('$.results', '$.target.'), ('$.mappings', '$.')):
        entries = func.json_each(payload, path).table_valued('value', joins_implicitly=True)
        value = entries.c.value
        targets = select(current.c.project_id, func.json_extract(value, '$.matrix_id'),
                         *(func.json_extract(value, prefix + field)
                           for field in ('group_id', 'row_id', 'step_token')),
                         func.json_extract(value, '$.outcome'),
                         func.json_extract(value, '$.confirmed_at')).select_from(current, entries)
        if path == '$.mappings':
            targets = targets.where(func.json_extract(value, '$.kind').in_(
                ('temperature', 'cr', 'mechanical', 'acceptance')))
        for project, matrix, group, row, token, outcome, at in session.execute(targets):
            key = group, row, token
            if matrix != active[project]:
                key = (prior or {}).get(project, {}).get((matrix, group, row, token))
            if key and group and row and token:
                linked[project].add(key)
                if path == '$.results' and outcome == 'not_applicable' and at:
                    exclusions[project][key] = max(at, exclusions[project].get(key, ''))
    return has_word, internal, linked, exclusions


def progress_inputs(session, active, matrices, *, detailed):
    """Index the two independent revision streams by exact project and Matrix identity."""
    drafts = defaultdict(list)
    inconsistent = set()
    keys = _DRAFT_KEYS
    active_ids = list(active.values())
    initial = current_starts(session, matrices, inconsistent=inconsistent)
    legacy = set(matrices) - initial.keys()
    latest = select(*keys, func.max(Draft.version)).where(Draft.matrix_id.in_(active_ids)).group_by(*keys)
    for project, matrix, group, row, token, payload in session.execute(
            select(*keys, Draft.payload_json).where(tuple_(*keys, Draft.version).in_(latest))):
        if active.get(project) == matrix:
            draft = json.loads(payload)
            if (draft.get('group_id'), draft.get('row_id'), draft.get('step_token')) != (group, row, token):
                inconsistent.add(project)
                continue
            drafts[project].append(draft)
    previous_failures = signed_failures(session, {(p, active[p]): rows for p, rows in drafts.items()})
    # A group attestation can require reading an earlier cancellation even
    # when none of the active steps still share its execution conditions.
    scopes = scope_map(session, legacy) if legacy else {}
    prior = {project: prior_keys(session, project, active[project], scopes=scopes)
             for project in scopes.keys() & active.keys()}
    continued = continued_by_project(session, prior, inconsistent=inconsistent) if prior else {}
    for project, carried in continued.items():
        existing = {(r['group_id'], r['row_id'], r['step_token']) for r in drafts[project]}
        drafts[project].extend(row for key, (_, _, row) in carried.items() if key not in existing)
    exclusions = exclusion_history(session, active_ids, prior=prior, active=active) if drafts else {}
    events = defaultdict(list)
    for project, matrix, revision, request, payload in session.execute(
        select(Execution.project_id, Execution.matrix_id, Execution.revision,
               Execution.request_id, Execution.payload_json).where(
            Execution.matrix_id.in_(matrices)).order_by(Execution.revision)
    ):
        events[project, matrix].append((revision, request, payload))

    reports, internal, linked, professional = report_index(session, active, prior=prior)
    sources = set() if detailed else set(session.scalars(
        select(Source.project_id).where(Source.project_id.in_(list(active))).union(
            select(Dataset.project_id).where(Dataset.confirmed_matrix_id.in_(active_ids)))))
    histories = defaultdict(dict)
    for (project, matrix), records in events.items():
        try:
            histories[project][matrix] = decode_progress(matrix, records)
        except ValueError:
            # Isolate a damaged revision chain to this project and withhold completion.
            inconsistent.add(project)
    if scopes:
        initial.update(initial_progress(session, legacy, inconsistent=inconsistent, loaded=histories, scopes=scopes))
    return {
        project: dict(inconsistent=project in inconsistent, histories=histories[project], initial=initial,
                      current_plan=matrix not in legacy, internal_editor=project in internal,
                      drafts=drafts[project], linked=linked[project],
                      previous_failures=previous_failures[project], professional=professional[project],
                      exclusions=exclusions.get((project, matrix), {}), has_word=project in reports,
                      has_sources=project in sources)
        for project, matrix in active.items()
    }
