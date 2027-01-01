"""A historical Matrix keeps its own step bindings in a detached project."""
import json
import shutil

from sqlalchemy.orm import Session

from backend.api.dependencies import get_report_authoring_service
from backend.application.report_authoring.execution_details import save_details
from backend.domain import ExternalResource, ExternalResourceType, ExternalResourceValidationStatus
from backend.infrastructure.storage.repositories import ExternalResourceRepository
from tests.integration.test_current_matrix_sequence import SAVE, _current, _text, enter, request, submit
from tests.integration.test_legacy_execution_details import _children, editor, legacy, workspace
from tests.integration.test_project_library_portability import app_at
from tests.integration.test_project_library_step_execution import (
    LIBRARY, PORTABLE_FILE, _restore_and_prepare, _write_packet,
)
from tests.integration.test_report_execution_details import DETAILS, export_workspace, ok, put, read, save, target


def test_legacy_package_checks_detail_bindings_before_restore(legacy, tmp_path):
    client = legacy['client']
    plan = read(client)
    put(client, target(plan, 1), 0, 'No damage', '')
    change = _text(client, enter(client), 1, 'Keep the original.')
    body = request(legacy, 'save', matrix_id=plan['matrix_id'], chapters=[change],
                   worksheet_versions=_current(legacy)['worksheet_versions'])
    ok(client.post(SAVE, json=submit(body)))
    children = _children()
    command = save(plan, children, 1, number=1, adopt_into=children[1]['detail_id'], expected_done=False)
    original = ok(client.post(DETAILS, json=command))
    assert original['detail_origin']
    source = export_workspace(legacy, tmp_path)
    restored, settings, engine = app_at(tmp_path / 'restored')
    try:
        incoming = shutil.copytree(source, tmp_path / 'bad-copy')
        packet = (incoming / PORTABLE_FILE).read_text(encoding='utf-8')
        for invalid in ('scope', 'duplicate', 'foreign', 'matrix', 'receipt', 'missing-step'):
            body = json.loads(packet)['body']
            record, = [r for r in body['rows']['results_worksheet_revisions'] if r['version'] == 2]
            data = json.loads(record['payload_json'])
            first, second = data['execution_details']
            if invalid == 'duplicate':
                second['detail_id'] = first['detail_id']
            elif invalid == 'scope':
                data['execution_scope_id'] = 'wrong-scope'
            elif invalid == 'foreign':
                first['references'] = [dict(kind='source', label='Unowned', id='foreign')]
            elif invalid == 'receipt':
                data['detail_origin'] = 'invalid'
            elif invalid == 'missing-step':
                cell = next(c for c in body['rows']['confirmed_matrix_cells']
                            if c['confirmed_row_id'] == record['row_id'])
                cell['cell_value'] = '9'
            else:
                record['matrix_id'] = 'missing-plan'
            record['payload_json'] = json.dumps(data)
            _write_packet(incoming, body)
            result = ok(restored.post(LIBRARY + '/restore-plan', json={'folder': str(incoming)}))
            assert result['status'] == 'unavailable', invalid
            assert 'execution detail' in ' '.join(result['blockers']).lower(), result
            assert not list(settings.projects_dir.iterdir())
        _restore_and_prepare(restored, source, expected_records=0)
        # The approved template remains an independent resource on the receiving machine.
        settings.templates_dir.mkdir(exist_ok=True)
        shutil.copy(legacy['template'], settings.templates_dir)
        with Session(engine) as db:
            ExternalResourceRepository(db).upsert(ExternalResource(
                'templates', ExternalResourceType.PROJECT_FOLDER_TEMPLATE,
                settings.templates_dir, True, ExternalResourceValidationStatus.VALID))
            db.commit()
        with Session(engine) as db:
            authoring = get_report_authoring_service(db, settings)
            ws = authoring.worksheet()
            row, = ws.recover('P1', plan['matrix_id'])['rows']
            assert row['detail_origin'] == original['detail_origin']
            assert row['execution_details'] == original['execution_details']
            children[1]['result'] = 'No damage'
            children[0]['result'] = 'No cracks'
            save_details(ws, authoring.measurement_store, 'P1', save(plan, children, row['version'], number=1))
            db.commit()
        with Session(engine) as db:
            ws = get_report_authoring_service(db, settings).worksheet()
            row, = ws.recover('P1', plan['matrix_id'])['rows']
            assert [d['result'] for d in row['execution_details']] == ['No cracks', 'No damage']
    finally:
        restored.close()
        engine.dispose()
