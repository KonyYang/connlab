"""Exercise the registry read boundary with independent project and Matrix IDs."""
import json

import pytest
from sqlalchemy import event

from backend.domain.report_authoring import ReportAuthoringConflict
from backend.domain.step_execution import ExecutionStart
from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixVersionModel as Matrix, ConfirmedMatrixStepQuantityModel as Quantity,
)
from backend.infrastructure.storage.models_report_authoring import ResultsWorksheetRevisionModel as Draft
from backend.infrastructure.storage.repositories import (
    ConfirmedMatrixAuthorityRepository, progress_reads, results_worksheet, step_continuity,
)
from backend.infrastructure.storage.repositories.current_execution import encode_start
from backend.infrastructure.storage.repositories.current_matrix import enable_current_copy
from backend.infrastructure.storage.repositories.progress_reads import progress_inputs
from backend.infrastructure.storage.repositories.results_worksheet import WorksheetRepository
from tests.integration.test_current_matrix_steps import (
    DRAFTS, TESTED, command, edit, editor, ok, publish, reorder, snapshot, target,
)


def _read(session, active):
    statements = []
    connection = session.connection()

    def record(*args):
        statements.append(args[2])

    event.listen(connection, "before_cursor_execute", record)
    try:
        facts = progress_inputs(session, active, list(active.values()), detailed=False)
    finally:
        event.remove(connection, "before_cursor_execute", record)
    return len(statements), facts


def test_registry_batches_continuing_plans_and_keeps_projects_separate(editor):
    _, factory = editor
    with factory() as session:
        # Populate just the storage projections needed by this read in the temporary database.
        active = {f"test-{i}": f"new-{i}" for i in range(40)}
        for i, project in enumerate(active):
            for revision, prefix in enumerate(("old", "new"), 1):
                mid = f"{prefix}-{i}"
                session.add(Matrix(confirmed_matrix_id=mid, project_id=project, confirmed_revision=revision,
                                   project_matrix_draft_id=mid, source_import_id=project, source_snapshot_id=project,
                                   is_active_authority=revision == 2, status="confirmed", confirmed_by="Lab",
                                   confirmed_at="2026-12-01T00:00:00Z"))
                session.add(Quantity(confirmed_step_quantity_id=mid, confirmed_matrix_id=mid,
                                     confirmed_group_id=mid, confirmed_row_id=mid, step_sequence=revision,
                                     draft_group_id=mid, draft_row_id=mid, source="manual",
                                     execution_scope_id=f"old-{i}" if revision == 2 else None,
                                     confirmed_at="2026-12-01T00:00:00Z"))
        session.flush()
        for populated in (False, True):
            if populated:
                for i, project in enumerate(active):
                    mid = f"old-{i}"
                    payload = dict(group_id=mid, row_id=mid, step_token="1", result=project, basis="none",
                                   comment="Refer", observation="Note", version=1, decision=None)
                    session.add(Draft(project_id=project, matrix_id=mid, group_id=mid, row_id=mid,
                                      step_token="1", version=1, request_id=mid, request_sha256="0" * 64,
                                      saved_at="2026-12-01T00:00:00Z", payload_json=json.dumps(payload)))
                session.flush()
            counts = []
            for size in (1, 10, 40):
                subset = dict(list(active.items())[:size])
                count, facts = _read(session, subset)
                counts.append(count)
                for project, matrix in subset.items():
                    drafts = facts[project]["drafts"]
                    expected = [(matrix, "2", project)] if populated else []
                    assert [(d["row_id"], d["step_token"], d["result"]) for d in drafts] == expected
            print("Registry SQL for 1, 10, 40 projects", populated, counts)
            assert max(counts) == min(counts), counts


def test_registry_reads_current_and_legacy_together_and_isolates_bad_facts(editor):
    _, factory = editor
    legacy = snapshot(factory).version.confirmed_matrix_id
    with factory() as session:
        active = {f'test-{i}': f'plan-{i}' for i in range(40)}
        for project, matrix in active.items():
            key = (matrix, matrix, '1')
            start = ExecutionStart({key: 'tested'}, {key: '2026-12-01T00:00:00Z'}, {key: 1})
            session.add(Matrix(confirmed_matrix_id=matrix, project_id=project, confirmed_revision=1,
                               project_matrix_draft_id=matrix, source_import_id=project, source_snapshot_id=project,
                               is_active_authority=True, status='confirmed', confirmed_by='Lab',
                               confirmed_at='2026-12-01T00:00:00Z', current_execution_json=encode_start(start)))
        session.flush()
        for extra in ({}, {'P1': legacy}):
            counts = []
            for size in (1, 10, 40):
                subset = dict(list(active.items())[:size])
                count, facts = _read(session, subset | extra)
                counts.append(count)
                for project, matrix in subset.items():
                    assert not facts[project]['inconsistent']
                    assert facts[project]['initial'][matrix].states == {(matrix, matrix, '1'): 'tested'}
                if extra:
                    assert not facts['P1']['inconsistent']
                    assert legacy not in facts['P1']['initial']
            assert max(counts) == min(counts), counts
        session.get(Matrix, 'plan-0').current_execution_json = '[{}]'
        session.flush()
        _, facts = _read(session, active | {'P1': legacy})
        assert {p for p, fact in facts.items() if fact['inconsistent']} == {'test-0'}


def test_current_plan_reads_do_not_consult_prior_bindings(editor, monkeypatch):
    client, factory = editor
    with factory.begin() as session:
        enable_current_copy(session, 'P1')

    def unexpected(*args, **kwargs):
        pytest.fail('Current execution depends on a legacy Matrix read')

    for module in (progress_reads, results_worksheet, step_continuity):
        for name in ('scope_map', 'initial_progress', 'prior_keys', 'continued_drafts',
                     'continued_by_project', 'replay_bound_steps'):
            if hasattr(module, name):
                monkeypatch.setattr(module, name, unexpected)
    first = target(snapshot(factory), 1)
    ok(client.post(DRAFTS, json=edit(**first, comment='Fail', result='Cracked')))
    ok(client.post(TESTED, json=command(0, **first)))
    publish(client, reorder)
    matrix = first['matrix_id']
    row, = ok(client.get(DRAFTS, params={'matrix_id': matrix}))['rows']
    assert (row['result'], row['comment'], row['step_token']) == ('Cracked', 'Fail', '2')
    moved = target(snapshot(factory), 2)
    with factory() as session:
        store = WorksheetRepository(session)
        key = (moved['group_id'], moved['row_id'], '2')
        assert store.progress_states('P1', matrix) == {key: 'tested'}
        assert store.associated_steps('P1', matrix) == set()
        assert store.current_step_references('P1', matrix) == {}
        _, facts = _read(session, {'P1': matrix})
        assert facts['P1']['initial'][matrix].states == {key: 'tested'}
    progress = ok(client.get(TESTED, params={'matrix_id': matrix}))
    result = ok(client.post(TESTED, json=command(progress['revision'], 'clear', **moved)))
    assert not any(row['effective_tested'] for row in result['rows'])


def test_current_plan_rechecks_writes_across_publication_under_the_same_id(editor):
    client, factory = editor
    with factory.begin() as session:
        enable_current_copy(session, 'P1')
    with factory() as stale:
        original = ConfirmedMatrixAuthorityRepository(stale).get_active_by_project('P1')
        temp = target(original, 3)
        publish(client, reorder)
        assert target(snapshot(factory), 3) == temp
        with pytest.raises(ReportAuthoringConflict, match='Matrix changed'):
            WorksheetRepository(stale).append('P1', temp['matrix_id'], dict(temp, version=1),
                                              'late-result', '0' * 64, '2026-12-01T00:00:00Z')
    params = {'matrix_id': temp['matrix_id']}
    assert not ok(client.get(DRAFTS, params=params))['rows']
    publish(client, lambda data: data['rows'][2].update(condition='500 A'))
    with factory() as session, pytest.raises(ReportAuthoringConflict, match='step changed'):
        WorksheetRepository(session).append_progress('P1', dict(command=command(0, **temp), changes=[temp]))
    assert not any(row['effective_tested'] for row in ok(client.get(TESTED, params=params))['rows'])
