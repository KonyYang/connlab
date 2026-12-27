"""Real library preparation and restore, including legacy snapshots without exceptions."""
import json

from sqlalchemy.orm import Session

from backend.api.dependencies import _group_completion
from backend.infrastructure.project_library.files import PORTABLE_FILE
from backend.infrastructure.storage.models import ProjectPublicFolderWorkflowStateModel
from tests.fixtures.project_library.full_graph import PROJECT_ID, seed_full_graph
from tests.integration.test_group_management import manage
from tests.integration.test_live_report import ok
from tests.integration.test_project_library_portability import app_at, confirm
from tests.integration.test_project_library_step_execution import LIBRARY, _write_packet
from tests.integration.test_worksheet_tested import TESTED, group_command, leader


def test_group_management_export_reopen_and_protect_older_copy(tmp_path):
    with seed_full_graph(tmp_path / 'S') as graph:
        lab = graph['lab']
        with lab['factory']() as db:
            state = db.get(ProjectPublicFolderWorkflowStateModel, PROJECT_ID)
            state.auto_sync_enabled = False
            state.submitted_at = state.submit_operation_id = None
            db.commit()
        leader(lab)
        client = lab['client']
        ok(client.post(TESTED, json=group_command(client, 0)))
        manage(client, 'request', ['1'], reason='Customer review')
        manage(client, 'hold', reason='Equipment issue')
        folder = graph['project_root']
        plan = ok(client.post(LIBRARY + '/intake-plan', json={'sources': [str(folder)]}))
        batch = ok(client.post(LIBRARY + '/batches', json={
            'plan_id': plan['plan_id'], 'fingerprint': plan['fingerprint'], 'selected': [str(folder)]}))
        endpoint = LIBRARY + '/members/' + batch['items'][0]['member_id']
        info = ok(client.get(endpoint + '/portable'))
        prepared = ok(client.post(endpoint + '/prepare', json={'fingerprint': info['fingerprint']}))
        assert prepared['record_counts']['group_management_events'] == 2
        other, _, engine = app_at(tmp_path / 'T')
        try:
            review = ok(other.post(LIBRARY + '/restore-plan', json={'folder': str(folder)}))
            assert review['status'] == 'ready', review
            confirm(other, LIBRARY + '/restore', review)
            engine.dispose()
            with Session(engine) as db:
                restored = _group_completion(db).read(PROJECT_ID)['groups'][0]
                assert restored['status'] == 'on_hold'
                assert restored['management']['pending'][0]['reason'] == 'Customer review'
            body = json.loads((folder / PORTABLE_FILE).read_text(encoding='utf-8'))['body']
            events = body['rows'].pop('group_management_events')
            _write_packet(folder, body)
            stale = ok(other.post(LIBRARY + '/restore-plan', json={'folder': str(folder)}))
            assert stale['status'] == 'conflict' and 'replace_working_copy' not in stale['resolution_options']
            assert any('Group management' in s for s in stale['differences'])
            body['rows']['group_management_events'] = [r for r in events if r['sequence'] == 2]
            _write_packet(folder, body)
            damaged = other.post(LIBRARY + '/restore-plan', json={'folder': str(folder)})
            assert ok(damaged)['status'] == 'unavailable', damaged.text
        finally:
            other.close()
            engine.dispose()
