"""Legacy Matrix publications must not silently lose a split step."""
import json
from uuid import uuid4

import pytest

from backend.application.matrix_editor_session_contracts import MatrixEditorSessionDraftConflictError
from backend.application.matrix_step_identity import binding
from backend.domain.report_authoring import ReportAuthoringConflict
from backend.infrastructure.storage.repositories import ConfirmedMatrixAuthorityRepository
from backend.infrastructure.storage.repositories.results_worksheet import WorksheetRepository
from tests.fixtures.worksheet_history import seed_signed
from tests.integration.test_current_matrix_steps import (
    TESTED, command, confirm_response, editor, ok, publish, reorder, snapshot, target,
)


def split(factory, number=1, **extra):
    plan = snapshot(factory)
    step, = [q for q in plan.step_quantities if q.step_sequence == number]
    step_id, scope = binding(step)
    row = target(plan, number)
    matrix = row.pop('matrix_id')
    row.update(version=1, current_execution=True, step_id=step_id, execution_scope_id=scope,
               execution_details=[dict(detail_id=str(uuid4()), result='No damage', comment='Pass', done=True)],
               detail_summary=dict(total=1, finished=1), done=True, expand_record=True, basis='none',
               result='', comment='', observation='', observation_mode='result', body_fields={}, decision=None,
               **extra)
    with factory.begin() as db:
        WorksheetRepository(db).append_details('P1', matrix, row, str(uuid4()), '0' * 64, plan.version.confirmed_at)
    return row


def test_reserve_exact_active_legacy_plan_without_converting_on_read(editor):
    client, factory = editor
    matrix = snapshot(factory).version.confirmed_matrix_id
    with factory.begin() as db:
        plans = ConfirmedMatrixAuthorityRepository(db)
        assert plans.reserve_active('P1', matrix, 1)
        assert not plans.reserve_active('another', matrix, 1)
        assert not plans.reserve_active('P1', matrix, 2)
        assert not plans.reserve_current('P1', matrix, 1)
        assert not plans.legacy_plan_blocker('P1')
        assert not plans.is_current_copy(matrix)
    ok(client.post(TESTED, json=command(0, **target(snapshot(factory), 1))))
    with factory.begin() as db:
        plans = ConfirmedMatrixAuthorityRepository(db)
        assert 'execution' in plans.legacy_plan_blocker('P1')
        with pytest.raises(MatrixEditorSessionDraftConflictError, match='execution'):
            plans.activate_current_plan('P1')
        assert not plans.is_current_copy(matrix)
    publish(client, reorder)
    with factory.begin() as db:
        plans = ConfirmedMatrixAuthorityRepository(db)
        assert not plans.reserve_active('P1', matrix, 1)
        reason = plans.legacy_plan_blocker('P1')
        assert 'Matrix history' in reason and 'test sequence' in reason


def test_details_follow_exact_binding_and_block_ordinary_overwrite_even_after_two_publications(editor):
    client, factory = editor
    initial = snapshot(factory)
    original = split(factory)
    for number in (1, 2, 1):
        plan = snapshot(factory)
        address = target(plan, number)
        matrix = address.pop('matrix_id')
        key = address['group_id'], address['row_id'], address['step_token']
        with factory() as db:
            store = WorksheetRepository(db)
            assert store.current('P1', matrix, key)[2] == dict(original, **address)
            assert store.rows('P1', initial.version.confirmed_matrix_id) == [original]
        with factory.begin() as db, pytest.raises(ReportAuthoringConflict, match='execution details'):
            WorksheetRepository(db).append('P1', matrix, dict(address, version=2, result='ordinary'),
                                           str(uuid4()), '1' * 64, plan.version.confirmed_at)
        with factory.begin() as db, pytest.raises(ReportAuthoringConflict, match='execution details'):
            WorksheetRepository(db).append_progress('P1', dict(
                command=command(0, **address, matrix_id=matrix), changes=[address]))
        if plan.version.confirmed_revision < 3:
            publish(client, reorder)
    # Clearing details through the dedicated command releases only the active occurrence.
    with factory.begin() as db:
        store = WorksheetRepository(db)
        store.append_details('P1', matrix, dict(address, version=2, result=''),
                             str(uuid4()), '2' * 64, plan.version.confirmed_at)
        store.append('P1', matrix, dict(address, version=3, result='Ordinary again'),
                     str(uuid4()), '3' * 64, plan.version.confirmed_at)
        assert store.current('P1', matrix, key)[2]['result'] == 'Ordinary again'
        assert store.rows('P1', initial.version.confirmed_matrix_id) == [original]


@pytest.mark.parametrize('change', ['condition', 'delete', 'duplicate', 'same-number', 'body'])
def test_legacy_confirm_keeps_details_when_binding_cannot_survive(editor, change):
    client, factory = editor
    initial = snapshot(factory)
    original = split(factory, **({'detail_origin': 'receipt'} if change == 'body' else {}))

    def alter(plan):
        if change == 'condition':
            plan['rows'][0]['condition'] = 'Different conditions'
        elif change == 'delete':
            for cell in plan['cells']:
                cell['cell_value'] = {'1': '', '2': '1', '3': '2'}[cell['cell_value']]
        elif change == 'duplicate':
            next(cell for cell in plan['cells'] if cell['cell_value'] == '1')['cell_value'] = '1,4'
        elif change == 'same-number':
            next(cell for cell in plan['cells'] if cell['cell_value'] == '2')['cell_value'] = '1'
        else:
            reorder(plan)

    response = confirm_response(client, alter)
    assert response.status_code == 409 and 'Step 1' in response.text, response.text
    assert snapshot(factory) == initial
    with factory() as db:
        assert WorksheetRepository(db).rows('P1', initial.version.confirmed_matrix_id) == [original]


@pytest.mark.parametrize('kind', ['signed', 'measurement'])
def test_legacy_signed_result_protects_only_its_own_execution_scope(editor, kind):
    from backend.api.dependencies import get_settings
    from backend.api.main import app
    from backend.api.routes_local_identity import get_profile_service
    from backend.infrastructure.storage.models_report_authoring import MeasurementReviewRevisionModel
    from tests.integration.test_worksheet_drafts import confirm

    client, factory = editor
    initial = snapshot(factory)
    step = target(initial, 1)
    if kind == 'signed':
        get_profile_service(app.dependency_overrides[get_settings]()).save('Engineer')
        ok(client.post(TESTED, json=command(0, **step)))
        seed_signed({'client': editor[0], 'factory': editor[1]}, confirm(**step))
    else:
        with factory.begin() as db:
            db.add(MeasurementReviewRevisionModel(
                project_id='P1', matrix_id=step['matrix_id'], revision=1, request_id=str(uuid4()),
                payload_json=json.dumps(dict(rows=[dict(step, status='confirmed')]))))

    def protected(number):
        address = target(snapshot(factory), number)
        key = address['group_id'], address['row_id'], address['step_token']
        with factory() as db:
            return WorksheetRepository(db).protected_detail_source('P1', address['matrix_id'], key)

    assert protected(1) and not protected(2)
    publish(client, reorder)
    assert protected(2) and not protected(1)
    publish(client, lambda plan: plan['rows'][1].update(condition='Different conditions'))
    assert not protected(2)
