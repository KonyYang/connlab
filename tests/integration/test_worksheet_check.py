"""The chapter check must match the existing projections without running a sync or writing a draft."""
from dataclasses import replace

from docx import Document

from backend.infrastructure.office.report_authoring import worksheet_writer
from backend.infrastructure.storage.repositories.public_folder_workflow import PublicFolderWorkflowRepository
from tests.fixtures.worksheet_execution import seed_checked
from tests.integration.test_measurement_api import BASE, book, choice, command, electrical, upload
from tests.integration.test_worksheet_adoption import (
    DRAFTS, PLAN, RECOVER, WORD, _stored, configured_profile, confirm, edit, lab, ok, original,
)
from tests.integration.test_results_worksheet import _source, official_report


CHECK = PLAN + '/check?matrix_id=cmv-1'


def check(client):
    expected = dict(word=ok(client.get(WORD)), drafts=ok(client.get(RECOVER)))
    response = client.get(CHECK)
    assert response.headers.get('Cache-Control') == 'no-store'
    actual = ok(response)
    assert actual == expected
    return actual


def test_missing_report_and_old_matrix_do_not_prepare_or_create_word(lab):
    client = lab['client']
    before = _stored(lab)
    assert check(client)['word']['status'] == 'none'
    saved = ok(client.post(DRAFTS, json=edit()))
    assert check(client)['drafts']['rows'] == [saved]
    assert client.get(CHECK.replace('cmv-1', 'old')).status_code == 409
    assert client.get(CHECK.replace('/P1/', '/other/')).status_code in {404, 409}
    assert _stored(lab) == before and not lab['writer'].reports


def test_original_manual_changes_duplicates_and_ambiguous_reports_stay_read_only(lab):
    client = lab['client']
    path, local = official_report(lab)
    content = _source(duplicate=True)
    path.write_bytes(content)
    assert len(check(client)['word']['groups'][0]['rows']) == 3
    path.with_name(path.name.replace('Rev_A', 'Rev_B')).write_bytes(content)
    assert not check(client)['word']['basis']
    assert not (local / 'History').exists() and path.read_bytes() == content
    assert _stored(lab).revision == 0


def test_read_once_per_check_rechecks_external_changes_and_preserves_history(lab, monkeypatch):
    client = lab['client']
    signed = seed_checked(lab, confirm())
    path = original(lab)
    before = _stored(lab)
    separate = dict(word=ok(client.get(WORD)), drafts=ok(client.get(RECOVER)))
    calls = []
    read = worksheet_writer.read_worksheet

    def record(data):
        calls.append(data)
        return read(data)

    monkeypatch.setattr(worksheet_writer, 'read_worksheet', record)
    response = ok(client.get(CHECK))
    assert response == separate and calls == [path.read_bytes()]
    first = response['drafts']['rows'][0]
    assert first['decision'] is None
    assert first['historical_decision']['confirmed_at'] == signed['decision']['confirmed_at']
    doc = Document(path)
    next(t for t in doc.tables if len(t.columns) == 6).rows[1].cells[4].text = 'Hand edit'
    doc.save(path)
    modified = path.read_bytes()
    result = ok(client.get(CHECK))
    assert calls[-1] == modified and result['word']['status'] == 'changed'
    row, = result['drafts']['rows']
    assert row['decision'] is None and row['word_state'] == 'conflict'
    assert _stored(lab) == before and path.read_bytes() == modified


def test_unreadable_result_table_cannot_release_an_existing_signature(lab, monkeypatch):
    client = lab['client']
    seed_checked(lab, confirm())
    path = original(lab)
    doc = Document(path)
    table = next(t for t in doc.tables if len(t.columns) == 6)
    table.cell(1, 4).merge(table.cell(1, 5))
    doc.save(path)
    calls = []
    read = worksheet_writer.read_worksheet

    def record(data):
        calls.append(data)
        return read(data)

    monkeypatch.setattr(worksheet_writer, 'read_worksheet', record)
    result = ok(client.get(CHECK))
    assert calls == [path.read_bytes()]
    assert result['word']['status'] == 'unavailable' and not result['word']['basis']
    row, = result['drafts']['rows']
    assert row['decision'] is None and row['word_state'] == 'conflict'


def test_submitted_project_remains_read_only(lab):
    client = lab['client']
    saved = ok(client.post(DRAFTS, json=edit()))
    with lab['factory']() as session:
        store = PublicFolderWorkflowRepository(session)
        store.save_state(replace(store.get_state('P1'), sync_locked=True))
        session.commit()
    result = check(client)['drafts']
    assert not result['editable'] and result['reason'] and result['rows'] == [saved]


def test_external_word_replacement_during_read_is_not_an_editable_baseline(lab, monkeypatch):
    path = original(lab)
    before = _stored(lab)
    modified = _source('Changed during read')
    read = worksheet_writer.read_worksheet

    def replace(data):
        path.write_bytes(modified)
        return read(data)

    monkeypatch.setattr(worksheet_writer, 'read_worksheet', replace)
    assert lab['client'].get(CHECK).status_code == 409
    assert path.read_bytes() == modified and _stored(lab) == before


def test_combined_read_still_checks_specialist_results(electrical):
    first = upload(electrical, ('IR-DWV.xlsx', book()))
    ir = next(row for row in first['rows'] if row['metric'] == 'ir')
    edits = [choice(ir, verify_scope=True)]
    preview = ok(electrical.post(BASE + '/preview', json=command(first, edits)))
    ok(electrical.post(BASE + '/confirm', json=command(preview, edits, [ir['id']])))
    measurements = check(electrical)['drafts']['measurements']
    assert any(row['status'] == 'confirmed' and row['outcome'] == 'pass' for row in measurements)
