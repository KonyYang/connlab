"""An existing project Word can be formatted only after an explicit, current review."""
from uuid import uuid4

from docx import Document

from tests.integration.test_live_report import BASE, INFO, LIVE, create, empty, lab, ok, sync
from tests.integration.test_worksheet_adoption import (
    CONFIRM, PLAN, RECOVER, WORD, adopt, command, configured_profile, confirm, coverage, edit, original,
)
from tests.unit.report_authoring.test_word_table_format import mark


FORMAT = BASE + '/table-format'


def _request(state):
    output = state['outputs'][-1]
    return dict(expected_revision=state['revision'], output_id=output['output_id'],
                output_sha256=output['artifact']['sha256'])


def _existing(lab):
    client = lab['client']
    folder, _ = empty(lab)
    state = create(client)
    path = folder / state['live']['file_name']
    doc = Document(path)
    cell = doc.tables[2].cell(1, 2)
    cell.text = '30 minutes per cycle'
    mark(cell)
    doc.add_paragraph('Manual appendix')
    doc.save(path)
    return path, sync(client)


def test_review_format_only_and_restore_previous_bytes(lab):
    client = lab['client']
    path, initial = _existing(lab)
    prior = initial['outputs'][-1]
    old_bytes = path.read_bytes()
    pending = ok(client.get(INFO))['update_available']
    request = _request(initial)
    preview = ok(client.post(FORMAT + '/preview', json=request))
    assert preview['cells'] >= 1
    assert path.read_bytes() == old_bytes
    assert sync(client)['revision'] == initial['revision']
    assert client.post(FORMAT + '/apply', json={**request, 'preview_sha256': 'a'*64}).status_code == 409
    assert path.read_bytes() == old_bytes

    body = {**request, 'preview_sha256': preview['preview_sha256']}
    state = ok(client.post(FORMAT + '/apply', json=body))
    updated = state['outputs'][-1]
    assert updated['operation'] == 'table_format'
    assert updated['parent_output_id'] == prior['output_id']
    assert updated['issues'] == prior['issues']
    assert 'project_information' not in updated['evidence']
    assert updated['evidence']['table_format'] == preview
    assert ok(client.get(INFO))['update_available'] == pending
    doc = Document(path)
    assert doc.paragraphs[-1].text == 'Manual appendix'
    condition = doc.tables[2].cell(1, 2)
    assert condition.text == '30 minutes per cycle'
    run = condition.paragraphs[0].runs[0]
    assert run.font.name == 'Arial' and run.font.size.pt == 11
    assert client.post(FORMAT + '/apply', json=body).status_code == 409
    unchanged = ok(client.post(FORMAT + '/preview', json=_request(state)))
    assert unchanged['cells'] == 0
    repeat = {**_request(state), 'preview_sha256': unchanged['preview_sha256']}
    assert client.post(FORMAT + '/apply', json=repeat).status_code == 409
    assert sync(client)['revision'] == state['revision']
    restored = ok(client.post(LIVE + '/restore', json=dict(expected_revision=state['revision'],
                                                           output_id=prior['output_id'])))
    assert path.read_bytes() == old_bytes
    assert client.post(FORMAT + '/apply', json=body).status_code == 409
    assert ok(client.post(FORMAT + '/preview', json=_request(restored)))['cells'] == preview['cells']


def test_external_change_after_format_review_never_overwritten(lab):
    client = lab['client']
    path, state = _existing(lab)
    request = _request(state)
    bad = {**request, 'output_sha256': 'd'*64}
    assert client.post(FORMAT + '/preview', json=bad).status_code == 409
    plan = ok(client.post(FORMAT + '/preview', json=request))
    document = Document(path)
    document.add_paragraph('Parallel review')
    document.save(path)
    external = path.read_bytes()
    request['preview_sha256'] = plan['preview_sha256']
    assert client.post(FORMAT + '/apply', json=request).status_code == 409
    assert path.read_bytes() == external


def test_format_repair_respects_written_and_withdrawn_observations(lab):
    client = lab['client']
    signed = ok(client.post(CONFIRM, json=confirm(result='No damage')))
    path = original(lab)
    doc = Document(path)
    table = next(t for t in doc.tables if len(t.columns) == 6)
    table.cell(0, 0).text = 'Step'
    mark(table.cell(1, 1))
    doc.save(path)
    sync(client)
    assert ok(adopt(client, command(client)))['written'] == 1

    state = sync(client)
    prior = state['outputs'][-1]['output_id']

    def repair(current):
        query = _request(current)
        preview = ok(client.post(FORMAT + '/preview', json=query))
        assert preview['cells'] > 0
        return ok(client.post(FORMAT + '/apply', json={**query, 'preview_sha256': preview['preview_sha256']}))

    formatted = repair(state)
    recovered = ok(client.get(RECOVER))
    row = recovered['rows'][0]
    assert row['decision'] == signed['decision'] and row['word_state'] == 'written'
    assert coverage(client)['applied_result_ids']
    cmd = dict(batch_id=str(uuid4()), action='revoke', confirmed_by='Engineer',
               review_token=recovered['review_token'], rows=[edit(1, basis=row['basis'], base_result='No damage',
                                                                  result='No damage', base_comment='Pass')])
    ok(client.post(PLAN + '/batch', json=cmd))
    restored = ok(client.post(LIVE + '/restore', json=dict(expected_revision=formatted['revision'], output_id=prior)))
    repair(restored)
    row = ok(client.get(RECOVER))['rows'][0]
    assert row['decision'] is None and row['word_state'] == 'outdated'
    assert not coverage(client)['applied_result_ids']
    assert ok(client.get(WORD))['groups'][0]['rows'][0][-2:] == ['No damage', 'Pass']
