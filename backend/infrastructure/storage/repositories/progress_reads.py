"""Set-based registry reads. Never load report bodies, attachments or measurement blocks."""
from collections import defaultdict
import json

from sqlalchemy import func, select, tuple_

from backend.infrastructure.storage.models_result_dataset import ResultDatasetRevisionModel as Dataset
from backend.infrastructure.storage.models_report_authoring import (
    MeasurementSourceRevisionModel as Source, ReportAuthoringRevisionModel as Report,
    ResultsWorksheetRevisionModel as Draft, StepExecutionRevisionModel as Execution,
)
from .results_worksheet import decode_progress, exclusion_history


def _report_index(session, projects, active):
    last = select(Report.project_id, func.max(Report.revision)).where(
        Report.project_id.in_(projects)).group_by(Report.project_id)
    current = select(Report.project_id, Report.payload_json).where(
        tuple_(Report.project_id, Report.revision).in_(last)).cte()
    payload = current.c.payload_json
    has_word = set(session.scalars(select(current.c.project_id).where(
        func.json_array_length(payload, '$.outputs') > 0)))
    linked = defaultdict(set)
    for path, prefix in (('$.results', '$.target.'), ('$.mappings', '$.')):
        entries = func.json_each(payload, path).table_valued('value', joins_implicitly=True)
        value = entries.c.value
        targets = select(current.c.project_id, func.json_extract(value, '$.matrix_id'),
                         *(func.json_extract(value, prefix + field)
                           for field in ('group_id', 'row_id', 'step_token'))).select_from(current, entries)
        if path == '$.mappings':
            targets = targets.where(func.json_extract(value, '$.kind').in_(
                ('temperature', 'cr', 'mechanical', 'acceptance')))
        for project, matrix, group, row, token in session.execute(targets):
            if matrix == active[project] and group and row and token:
                linked[project].add((group, row, token))
    return has_word, linked


def progress_inputs(session, active, matrices, *, detailed):
    """Index the two independent revision streams by exact project and Matrix identity."""
    drafts = defaultdict(list)
    inconsistent = set()
    keys = (Draft.project_id, Draft.matrix_id, Draft.group_id, Draft.row_id, Draft.step_token)
    active_ids = list(active.values())
    latest = select(*keys, func.max(Draft.version)).where(Draft.matrix_id.in_(active_ids)).group_by(*keys)
    for project, matrix, group, row, token, payload in session.execute(
            select(*keys, Draft.payload_json).where(tuple_(*keys, Draft.version).in_(latest))):
        if active.get(project) == matrix:
            draft = json.loads(payload)
            if (draft.get('group_id'), draft.get('row_id'), draft.get('step_token')) != (group, row, token):
                inconsistent.add(project)
                continue
            drafts[project].append(draft)
    exclusions = exclusion_history(session, active_ids) if drafts else {}
    events = defaultdict(list)
    for project, matrix, revision, request, payload in session.execute(
        select(Execution.project_id, Execution.matrix_id, Execution.revision,
               Execution.request_id, Execution.payload_json).where(
            Execution.matrix_id.in_(matrices)).order_by(Execution.revision)
    ):
        events[project, matrix].append((revision, request, payload))

    reports, linked = _report_index(session, list(active), active)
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
    return {
        project: dict(inconsistent=project in inconsistent, histories=histories[project], drafts=drafts[project], linked=linked[project],
                      exclusions=exclusions.get((project, matrix), {}), has_word=project in reports,
                      has_sources=project in sources)
        for project, matrix in active.items()
    }
