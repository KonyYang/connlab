"""Existing signed observations with a separately recorded execution event in a disposable Matrix."""
from uuid import uuid4

from tests.fixtures.worksheet_history import seed_signed


def seed_checked(lab, command, *, extra=None):
    project = lab.get('project_id', 'P1')
    url = f'/api/projects/{project}/report-workspace/authoring/worksheet/tested'
    target = {k: command[k] for k in ('matrix_id', 'group_id', 'row_id', 'step_token')}
    client = lab['client']
    response = client.get(url, params={'matrix_id': target['matrix_id']})
    response.raise_for_status()
    event = client.post(url, json=dict(target, request_id=str(uuid4()), action='test', revision=response.json()['revision']))
    event.raise_for_status()
    return seed_signed(lab, command, extra=extra)
