"""Historical worksheet revisions for disposable projects predating direct entry."""
from datetime import datetime, timezone

from backend.application.report_authoring.worksheet_drafts import _digest, _target, _values, record_body, reviewed_scope
from backend.infrastructure.storage.repositories.results_worksheet import WorksheetRepository


def seed_signed(lab, command, *, extra=None):
    """Insert the record an older release stored, without a current signing endpoint."""
    matrix = command['matrix_id']
    project = lab.get('project_id', 'P1')
    response = lab['client'].get(f'/api/projects/{project}/report-workspace/authoring/worksheet')
    assert response.is_success, response.text
    plan = response.json()
    assert (plan['project_id'], plan['matrix_id']) == (project, matrix)
    _, step = _target(plan, command)
    stamp = (extra or {}).get('decision', {}).get('confirmed_at', datetime.now(timezone.utc).isoformat())
    with lab['factory'].begin() as session:
        history = WorksheetRepository(session)
        _, _, previous = history.current(project, matrix, (command['group_id'], command['row_id'], command['step_token']))
        version = (previous or {}).get('version', 0)
        assert version == command['expected_version']
        row = record_body(_values(command), previous)
        row.update(version=version + 1, reviewed_scope=reviewed_scope(step),
                   decision=dict(outcome=command['outcome'], confirmed_by=command['confirmed_by'], confirmed_at=stamp))
        row.update(extra or {})
        history.append(project, matrix, row, command['request_id'], _digest(command), stamp)
    return row
