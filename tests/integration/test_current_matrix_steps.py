"""Publish through the real editor and reopen in separate SQLite sessions."""
from copy import deepcopy

import pytest

from backend.api.main import app
from backend.infrastructure.storage.repositories import ConfirmedMatrixAuthorityRepository
from tests.fixtures.worksheet_history import seed_signed
from tests.integration.test_matrix_editor_session_api import (
    _client, _legacy_first_confirmation, _matrix_editor_payload, _seed_project, _valid_matrix_dates,
)
from tests.integration.test_worksheet_drafts import DRAFTS, edit
from tests.integration.test_worksheet_tested import TESTED, command

EDITOR = '/api/projects/P1/matrix-editor/session'


def ok(response):
    assert response.is_success, response.text
    return response.json()


@pytest.fixture
def editor(tmp_path):
    client, engine, factory = _client(tmp_path)
    try:
        _seed_project('P1', tmp_path)
        data = _matrix_editor_payload()
        data.update(expected_active_confirmed_matrix_id=None, expected_active_confirmed_revision=None,
                    source_import_id=None, source_snapshot_id=None, source_format="manual",
                    source_document_path=None, source_document_name=None)
        data['rows'].append(dict(data['rows'][0], draft_row_id='r2', row_order=2))
        data['rows'].append(dict(data['rows'][0], draft_row_id='r3', row_order=3,
                                 test_item='T-rise', method='EIA-364-70D', condition='450 A', requirement='< 30°C'))
        data['cells'] += [dict(data['cells'][0], draft_row_id='r2', cell_value='2'),
                          dict(data['cells'][0], draft_row_id='r3', cell_value='3')]
        saved = ok(client.put(EDITOR + '/draft', json=data))
        data.update(source_import_id=saved['source_import_id'], source_snapshot_id=saved['source_snapshot_id'])
        ok(client.post(EDITOR + '/confirm', json=dict(data, confirmed_by='operator')))
        # This fixture emulates a pre-switch plan for legacy continuity and explicit extraction.
        _legacy_first_confirmation(factory)
        yield client, factory
    finally:
        app.dependency_overrides.clear()
        client.close()
        engine.dispose()


def publish(client, change):
    result = ok(confirm_response(client, change))
    assert result['publish_status'] == 'published'


def confirm_response(client, change):
    opened = ok(client.get(EDITOR))
    data = dict(opened['editor_draft'], **_valid_matrix_dates(), source_import_id=opened['editor_source_import_id'],
                source_snapshot_id=opened['editor_source_snapshot_id'],
                expected_active_confirmed_matrix_id=opened['active_confirmed_matrix_id'],
                expected_active_confirmed_revision=opened['active_confirmed_revision'])
    change(data)
    ok(client.put(EDITOR + '/draft', json=data))
    saved = ok(client.get(EDITOR))
    return client.post(EDITOR + '/confirm', json=dict(data, confirmed_by='operator',
                expected_editor_draft_id=saved['editor_draft_id'],
                expected_saved_payload_signature=saved['saved_payload_signature']))


def snapshot(factory):
    with factory() as db:
        return ConfirmedMatrixAuthorityRepository(db).get_active_by_project('P1')


def target(matrix, number):
    step, = [q for q in matrix.step_quantities if q.step_sequence == number]
    return dict(matrix_id=step.confirmed_matrix_id, group_id=step.confirmed_group_id,
                row_id=step.confirmed_row_id, step_token=str(number))


def reorder(data):
    first, second, _ = data['rows']
    first['row_order'], second['row_order'] = 2, 1
    data['rows'][:2] = [second, first]
    for cell in data['cells']:
        cell['cell_value'] = {'1': '2', '2': '1', '3': '3'}[cell['cell_value']]


def test_reorder_same_name_and_change_back_only_accepts_unchanged_step(editor):
    client, factory = editor
    initial = snapshot(factory)
    first, temperature = target(initial, 1), target(initial, 3)
    publish(client, reorder)
    moved = snapshot(factory)
    latest = target(moved, 2)
    saved = ok(client.post(DRAFTS, json=edit(**first, comment='Fail', result='Housing cracked')))
    assert all(saved[k] == latest[k] for k in ('group_id', 'row_id', 'step_token'))
    ok(client.post(TESTED, json=command(0, **first)))
    for current in ('500 A', '450 A'):
        publish(client, lambda data: data['rows'][2].update(condition=current))
    final = snapshot(factory)
    assert client.post(DRAFTS, json=edit(**temperature, result='35')).status_code == 409
    assert client.post(TESTED, json=command(0, **temperature)).status_code == 409
    params = {'matrix_id': final.version.confirmed_matrix_id}
    rows = ok(client.get(DRAFTS, params=params))['rows']
    assert [(row['step_token'], row['result'], row['comment']) for row in rows] == [('2', 'Housing cracked', 'Fail')]
    progress = ok(client.get(TESTED, params=params))
    assert {row['step_token'] for row in progress['rows'] if row['effective_tested']} == {'2'}


def test_copy_and_recreate_do_not_reuse_a_deleted_step(editor):
    client, factory = editor
    first = target(snapshot(factory), 1)

    def recreate(data):
        row = deepcopy(data['rows'][0])
        for cell in data['cells']:
            if cell['draft_row_id'] == row['draft_row_id']:
                cell['draft_row_id'] = 'matrix-row-copy-1'
        row.update(draft_row_id='matrix-row-copy-1', source_row_snapshot_id=None)
        data['rows'][0] = row

    publish(client, recreate)
    assert client.post(DRAFTS, json=edit(**first)).status_code == 409


def test_old_window_after_reorder_checks_this_step_even_if_revisions_coincide(editor):
    client, factory = editor
    initial = snapshot(factory)
    first, second = target(initial, 1), target(initial, 2)
    pending = edit(**first, result='Inspect', comment='Refer')
    ok(client.post(DRAFTS, json=pending))
    ok(client.post(TESTED, json=command(0, **first)))
    publish(client, reorder)
    current = snapshot(factory)
    moved = target(current, 2)
    receipt = ok(client.post(DRAFTS, json=pending))
    assert receipt['version'] == 1 and receipt['row_id'] == moved['row_id']
    assert client.post(DRAFTS, json=dict(pending, comment='Pass')).status_code == 409
    # A real execution is retained after renumbering. Its old window can clear it.
    clear = command(1, 'clear', **first)
    result = ok(client.post(TESTED, json=clear))
    assert result['revision'] == 1
    assert ok(client.post(TESTED, json=clear))['revision'] == 1
    assert client.post(TESTED, json=command(1, **first)).status_code == 409
    # The other occurrence has not changed and does not have to be re-entered.
    ok(client.post(TESTED, json=command(0, **second)))
    current = ok(client.get(TESTED, params={'matrix_id': moved['matrix_id']}))
    assert {r['step_token']: r['state'] for r in current['rows']} == {
        '1': 'tested', '2': 'not_tested', '3': 'unknown'}


def test_only_mark_changes_and_no_execution_is_created(editor):
    client, factory = editor
    first = target(snapshot(factory), 1)
    ok(client.post(TESTED, json=command(0, **first)))
    ok(client.post(DRAFTS, json=edit(**first, comment='Pending', observation='Separate note')))
    for note in ('(a)', '(b)', ''):
        publish(client, lambda data: next(c for c in data['cells'] if c['cell_value'].startswith('1'))
                .update(cell_value='1' + note))
        current = snapshot(factory)
        params = {'matrix_id': current.version.confirmed_matrix_id}
        result = ok(client.get(TESTED, params=params))
        assert result['revision'] == 0
        assert [r['step_token'] for r in result['rows'] if r['effective_tested']] == ['1' + note]
        row, = ok(client.get(DRAFTS, params=params))['rows']
        assert (row['step_token'], row['comment'], row['observation']) == ('1' + note, 'Pending', 'Separate note')


def test_annotation_is_not_a_step_identity(editor):
    client, factory = editor
    initial = target(snapshot(factory), 1)
    for note in ('(a)', '(b)', ''):
        def annotate(data):
            row = data['rows'][0]['draft_row_id']
            next(c for c in data['cells'] if c['draft_row_id'] == row)['cell_value'] = '1' + note
        publish(client, annotate)
        active = snapshot(factory)
        assert len(active.step_quantities) == 3
        saved = ok(client.post(DRAFTS, json=edit(**initial, result='No detriment')))
        assert saved['step_token'] == '1' + note
        initial['expected_version'] = saved['version']
        current = ok(client.get(DRAFTS, params={'matrix_id': active.version.confirmed_matrix_id}))
        assert len(current['rows']) == 1


def test_prior_exclusion_stays_out_of_progress_after_a_footnote_edit(editor):
    from backend.api.dependencies import get_settings
    from backend.api.routes_local_identity import get_profile_service
    from tests.integration.test_worksheet_drafts import confirm
    client, factory = editor
    get_profile_service(app.dependency_overrides[get_settings]()).save('Engineer')
    first = target(snapshot(factory), 1)
    ok(client.post(TESTED, json=command(0, **first)))
    seed_signed({'client': editor[0], 'factory': editor[1]}, confirm(**first, outcome='not_applicable',
        result='N/A', comment='', observation='Excluded by customer scope'))
    publish(client, lambda data: next(c for c in data['cells'] if c['cell_value'] == '1')
            .update(cell_value='1(a)'))
    matrix = snapshot(factory)
    counts = ok(client.get(TESTED, params={'matrix_id': matrix.version.confirmed_matrix_id}))['group_counts']
    workspace = ok(client.get('/api/projects/P1/group-completion'))
    registry = next(p for p in ok(client.get('/api/projects/registry')) if p['project_id'] == 'P1')
    for result in (counts[matrix.groups[0].confirmed_group_id], workspace['summary'], registry['test_progress']):
        assert (result['not_applicable'], result['tested'], result['applicable']) == (1, 0, 2)


def test_migrate_existing_quantity_table_twice_without_changing_original_row(tmp_path):
    from sqlalchemy import create_engine
    from backend.infrastructure.storage.database_matrix_migrations import migrate_step_identity_columns
    engine = create_engine('sqlite:///' + str(tmp_path / 'old.sqlite3'))
    try:
        with engine.begin() as db:
            db.exec_driver_sql('CREATE TABLE confirmed_matrix_step_quantities (confirmed_step_quantity_id TEXT)')
            db.exec_driver_sql("INSERT INTO confirmed_matrix_step_quantities VALUES ('existing')")
            db.exec_driver_sql('CREATE TABLE confirmed_matrix_versions (confirmed_matrix_id TEXT)')
            db.exec_driver_sql("INSERT INTO confirmed_matrix_versions VALUES ('old-format')")
        for _ in range(2):
            migrate_step_identity_columns(engine)
        with engine.connect() as db:
            assert db.exec_driver_sql('SELECT * FROM confirmed_matrix_step_quantities').all() == [('existing', None, None)]
            assert db.exec_driver_sql('SELECT * FROM confirmed_matrix_versions').all() == [('old-format', None)]
    finally:
        engine.dispose()


def test_legacy_completion_signature_ignores_storage_only_metadata(editor, monkeypatch):
    from dataclasses import asdict
    from backend.application import group_completion_service as completion
    client, factory = editor
    publish(client, reorder)
    plan = snapshot(factory)
    current = completion.group_signature(plan, plan.groups[0])

    def legacy(item):
        return {k: v for k, v in asdict(item).items() if k not in ('step_id', 'execution_scope_id')}

    monkeypatch.setattr(completion, 'asdict', legacy)
    assert current == completion.group_signature(plan, plan.groups[0])


def test_reordered_group_attestation_preserves_original_fact_without_individual_results(editor):
    client, factory = editor
    matrix = snapshot(factory)
    url = '/api/projects/P1/group-completion'
    original = ok(client.put(url + '/' + matrix.groups[0].group_key, json={
        'confirmed_matrix_id': matrix.version.confirmed_matrix_id, 'completed': True, 'description': 'Handed over',
    }))['groups'][0]
    publish(client, reorder)
    group, = ok(client.get(url))['groups']
    assert group['historical'] and group['completed_at'] == original['completed_at']
    assert group['description'] == 'Handed over' and group['summary']['tested'] == 0
    assert not ok(client.get(DRAFTS, params={'matrix_id': snapshot(factory).version.confirmed_matrix_id}))['rows']
    publish(client, lambda data: data['rows'][2].update(condition='500 A'))
    assert not ok(client.get(url))['groups'][0]['completed']


def test_unrelated_current_plan_still_reads_after_clearing_an_inherited_test(editor):
    client, factory = editor
    first = snapshot(factory)
    url = "/api/projects/P1/group-completion"
    ok(client.put(url + "/" + first.groups[0].group_key, json={
        "confirmed_matrix_id": first.version.confirmed_matrix_id, "completed": True, "description": "Original",
    }))
    ok(client.post(TESTED, json=command(0, **target(first, 1))))
    publish(client, reorder)
    ok(client.post(TESTED, json=command(0, "clear", **target(snapshot(factory), 2))))

    def different_conditions(data):
        for row in data["rows"]:
            row["condition"] = "New condition"

    publish(client, different_conditions)
    group, = ok(client.get(url))["groups"]
    assert group["status"] != "check_matrix"
    assert group["summary"]["total"] == 3 and not group["completed"]


def test_pre_authorship_project_retains_only_distinct_manual_values_after_reorder(editor):
    import json
    from backend.infrastructure.storage.models_report_authoring import ResultsWorksheetRevisionModel

    client, factory = editor
    first = target(snapshot(factory), 1)
    ok(client.post(DRAFTS, json=edit(**first, result="Crack", base_result="", basis="a" * 64,
                                     comment="Pass", base_comment="Pass", observation="Original note")))
    with factory() as session:
        record = session.query(ResultsWorksheetRevisionModel).one()
        legacy = json.loads(record.payload_json)
        legacy.pop("body_fields")
        record.payload_json = json.dumps(legacy)
        session.commit()
    publish(client, reorder)
    params = {"matrix_id": snapshot(factory).version.confirmed_matrix_id}
    row, = ok(client.get(DRAFTS, params=params))["rows"]
    assert (row["step_token"], row["result"], row["comment"], row["observation"]) == (
        "2", "Crack", "", "Original note")


def test_comment_only_edit_with_linked_observation_remains_editable_after_reorder(editor):
    client, factory = editor
    first = target(snapshot(factory), 1)
    ok(client.post(DRAFTS, json=edit(**first, result="Original", base_result="Original", basis="a" * 64,
                                     comment="Refer", observation_mode="result", observation="Original")))
    publish(client, reorder)
    second = target(snapshot(factory), 2)
    row, = ok(client.get(DRAFTS, params={"matrix_id": second["matrix_id"]}))["rows"]
    assert (row["result"], row["observation"], row["comment"]) == ("", "", "Refer")
    saved = ok(client.post(DRAFTS, json=edit(1, **second, result="New", observation="New",
                                             observation_mode="result", comment="Refer")))
    assert saved["observation"] == "New"


def test_retest_after_withdrawn_exclusion_remains_effective_after_reordering(editor):
    from backend.api.dependencies import get_settings
    from backend.api.routes_local_identity import get_profile_service
    from tests.integration.test_worksheet_drafts import confirm

    client, factory = editor
    get_profile_service(app.dependency_overrides[get_settings]()).save("Engineer")
    first = target(snapshot(factory), 1)
    ok(client.post(TESTED, json=command(0, **first)))
    seed_signed({'client': editor[0], 'factory': editor[1]}, confirm(**first, outcome="not_applicable",
                                        result="N/A", comment="", observation="Not required"))
    ok(client.post(DRAFTS, json=edit(1, **first)))
    ok(client.post(TESTED, json=command(1, "clear", **first)))
    ok(client.post(TESTED, json=command(2, **first)))
    publish(client, reorder)
    params = {"matrix_id": snapshot(factory).version.confirmed_matrix_id}
    step, = [s for s in ok(client.get(TESTED, params=params))["rows"] if s["step_token"] == "2"]
    assert step["effective_tested"], step
    group, = ok(client.get("/api/projects/P1/group-completion"))["groups"]
    assert group["summary"]["tested"] == 1


def test_replacing_electrical_points_with_the_same_count_only_affects_that_measurement(editor):
    client, factory = editor

    def prepare(data):
        data["rows"][2].update(test_item="IR", method="EIA-364-21", condition="500 V", requirement="> 100 MΩ")
        data["point_profile"] = {"categories": [], "electrical_point_pairs": "A-B"}

    publish(client, prepare)
    previous = snapshot(factory)
    for revision, number in enumerate((1, 3)):
        ok(client.post(TESTED, json=command(revision, **target(previous, number))))
    publish(client, lambda data: data["point_profile"].update(electrical_point_pairs="C-D"))
    params = {"matrix_id": snapshot(factory).version.confirmed_matrix_id}
    rows = ok(client.get(TESTED, params=params))["rows"]
    assert [row["step_token"] for row in rows if row["effective_tested"]] == ["1"]

    publish(client, lambda data: data["rows"][2].update(requirement="> 10⁶ Ω"))
    first = target(snapshot(factory), 3)
    ok(client.post(TESTED, json=command(0, **first)))
    publish(client, lambda data: data["rows"][2].update(requirement="> 106 Ω"))
    assert client.post(DRAFTS, json=edit(**first)).status_code == 409


def test_incomplete_legacy_quantities_do_not_rebind_a_removed_occurrence(editor):
    from dataclasses import replace
    from backend.application.matrix_step_identity import continue_steps, current_step_keys

    client, factory = editor
    publish(client, lambda data: next(c for c in data["cells"] if c["cell_value"] == "1")
            .update(cell_value="1,4"))
    prior = snapshot(factory)
    # Simulate an old packet that has both occurrences but no quantity record for 4.
    legacy = replace(prior, step_quantities=tuple(q for q in prior.step_quantities if q.step_sequence != 4))

    def remove_first(data):
        next(c for c in data["cells"] if c["cell_value"] == "1,4").update(cell_value="4")
        next(c for c in data["cells"] if c["cell_value"] == "2").update(cell_value="1,2")

    publish(client, remove_first)
    current = snapshot(factory)
    physical = replace(current, step_quantities=tuple(replace(q, step_id=None, execution_scope_id=None)
                                                      for q in current.step_quantities))
    mapped = current_step_keys(legacy, continue_steps(legacy, physical))
    assert {k[2] for k in mapped} == {"2", "3"}


def test_explicit_sample_note_survives_renumber_without_rewriting_user_changes(editor):
    client, factory = editor
    publish(client, lambda data: data["groups"][0].update(sample_note="Step 1: SN2; Step 2: SN3"))

    def move_and_change(data):
        reorder(data)
        data["rows"][1].update(condition="20x min magnification")

    publish(client, move_and_change)
    assert snapshot(factory).groups[0].sample_note == "Step 2: SN2; Step 1: SN3"

    def edit_notes(data):
        reorder(data)
        data["groups"][0].update(sample_note="Step 2: SN4")

    publish(client, edit_notes)
    assert snapshot(factory).groups[0].sample_note == "Step 2: SN4"


def test_ordinary_wording_and_display_do_not_reset_confirmed_facts(editor):
    client, factory = editor
    first_plan = snapshot(factory)
    old = target(first_plan, 1)
    old_temperature = target(first_plan, 3)
    ok(client.post(DRAFTS, json=edit(**old, result="Crack", comment="Fail", observation="Pin 2")))
    ok(client.post(DRAFTS, json=edit(**old_temperature, result="20", comment="Pending", observation="A")))
    ok(client.post(TESTED, json=command(0, **old)))
    ok(client.post(TESTED, json=command(1, **old_temperature)))

    def describe(data):
        data["step_text_overrides"] = [dict(
            draft_group_id=data["groups"][0]["draft_group_id"], draft_row_id=data["rows"][0]["draft_row_id"],
            step_sequence=1, step_suffix_note="", description="Inspect the surface and housing.", requirement=None)]
        data["groups"][0]["sample_note"] = "Photographs optional."

    def format_fields(data):
        data["rows"][0].update(test_item="Visual examination.", condition="10× min magnification.",
                               method="EIA–364–18B", requirement="No detrimental condition.")
        data["rows"][2].update(condition="450A", requirement="<30℃")
        data["groups"][0]["sample_note"] = "Optional photos"

    def mark(data):
        next(c for c in data["cells"] if c["cell_value"] == "1")["cell_value"] = "1(a)"
        data["step_text_overrides"][0]["step_suffix_note"] = "(a)"

    def move(data):
        next(c for c in data["cells"] if c["cell_value"] == "1(a)")["cell_value"] = "1"
        reorder(data)
        data["step_text_overrides"][0].update(step_sequence=2, step_suffix_note="")

    for update, expected in ((describe, '1'), (format_fields, '1'), (mark, '1(a)'), (move, '2')):
        publish(client, update)
        plan = snapshot(factory)
        params = {"matrix_id": plan.version.confirmed_matrix_id}
        progress = ok(client.get(TESTED, params=params))
        assert {r["step_token"] for r in progress["rows"] if r["effective_tested"]} == {expected, '3'}, update
        drafts = ok(client.get(DRAFTS, params=params))["rows"]
        assert {d["step_token"]: (d["result"], d["comment"], d["observation"]) for d in drafts} == {
            expected: ("Crack", "Fail", "Pin 2"), "3": ("20", "Pending", "A")}
        from backend.application.matrix_step_identity import current_step_keys
        key = old['group_id'], old['row_id'], '1'
        assert current_step_keys(first_plan, plan)[key][2] == expected
    # A real change must not reactivate values when the same wording comes back.
    for amps in ('500 A', '450 A'):
        publish(client, lambda data: data["rows"][2].update(condition=amps))
        params = {'matrix_id': snapshot(factory).version.confirmed_matrix_id}
        assert [d['step_token'] for d in ok(client.get(DRAFTS, params=params))['rows']] == ['2']
        assert [r['step_token'] for r in ok(client.get(TESTED, params=params))['rows'] if r['effective_tested']] == ['2']
    assert client.post(DRAFTS, json=edit(1, **old_temperature, result="21")).status_code == 409
