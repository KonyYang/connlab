"""B1: compare the read-only write plan with real isolated Word publication."""
from docx import Document

from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixCellModel
from tests.integration.test_worksheet_adoption import (
    BASE, CONFIRM, DRAFTS, PLAN, RECOVER, WORD, _stored, adopt, command, confirm,
    configured_profile, edit, lab, ok, original, sync,
)
from tests.integration.test_report_group_photos import FILES, chapter, write


def preview(client, request):
    return client.get(PLAN + '/write-preview', params={k: v for k, v in request.items() if k != 'request_id'})


def three(lab):
    with lab['factory']() as db:
        db.get(ConfirmedMatrixCellModel, 'cmc-cmv-1-1').cell_value = '1,2,3'
        db.commit()
    client = lab['client']
    path = original(lab)
    doc = Document(path)
    table = next(t for t in doc.tables if len(t.columns) == 6)
    for row in ok(client.get(PLAN))['groups'][0]['rows'][1:]:
        for c, value in zip(table.add_row().cells, [row['token'], row['test'], row['requirement'],
                                                   row['description'], '', ''], strict=True):
            c.text = value
    doc.save(path)
    sync(client)
    return path


def test_two_ready_figure_scope_and_no_empty_commit(lab):
    client = lab['client']
    path = three(lab)
    pair = [dict(caption='Inspection', photos=[dict(file_index=i) for i in range(2)])]
    state = ok(write(client, ok(client.get(BASE)), pair, FILES[:2]))
    groups = chapter(client, state)['result_photos'][0]['photo_plan']['groups']
    groups[0]['photos'].reverse()
    basis = ok(client.get(WORD))['basis']
    for step, value in [('1', 'No damage'), ('3', 'No damage. See Figure 1.')]:
        ok(client.post(CONFIRM, json=confirm(step_token=step, result=value, basis=basis)))
    blocked = write(client, state, groups)
    assert blocked.status_code == 409 and 'Step 3' in blocked.text and 'Step 1' not in blocked.text
    request = command(client)
    unchanged = _stored(lab), path.read_bytes()
    planned = ok(preview(client, request))
    assert (_stored(lab), path.read_bytes()) == unchanged
    assert {item['step_token'] for item in planned['targets']} == {'1', '3'}
    assert {(r['group_id'], r['step_token'], r['status']) for r in planned['excluded']} == {
        (g['id'], '2', 'unconfirmed') for g in ok(client.get(PLAN))['groups']}
    assert adopt(client, dict(request, plan_id='1'*64)).status_code == 409
    request['plan_id'] = planned['plan_id']
    receipt = ok(adopt(client, request))
    assert receipt['saved'] == 2 and receipt['output_id'] == _stored(lab).outputs[-1]['output_id']
    assert receipt['plan_id'] == planned['plan_id']
    cells = ok(client.get(WORD))['groups'][0]['rows']
    assert {r[0]:r[4:] for r in cells if any(r[4:])} == {
        t['step_token']:[t['result'], t['comment']] for t in planned['targets']}
    saved = _stored(lab)
    assert ok(adopt(client, request))['saved'] == 0
    assert ok(adopt(client, command(client)))['saved'] == 0
    assert not ok(preview(client, command(client)))['targets'] and _stored(lab) == saved
    # A new independent result becomes ready before the photos resume.
    ok(client.post(CONFIRM, json=confirm(step_token='2', basis=ok(client.get(WORD))['basis'])))
    ok(write(client, ok(client.get(BASE)), groups))
    assert ok(client.get(WORD))['groups'][0]['rows'][2][4].endswith('Figure 2.')
    assert [r['step_token'] for r in ok(preview(client, command(client)))['targets']] == ['2']


def manual(lab):
    path = original(lab)
    doc = Document(path)
    cells = next(t for t in doc.tables if len(t.columns) == 6).rows[1].cells
    cells[4].text, cells[5].text = 'No detriment', 'Pass'
    doc.save(path)
    sync(lab['client'])
    return path, dict(basis=ok(lab['client'].get(WORD))['basis'], base_result='No detriment', base_comment='Pass')


def test_manual_takeover_is_separate_explicit_and_version_bound(lab):
    client = lab['client']
    path, base = manual(lab)
    before = path.read_bytes()
    assert not ok(client.get(RECOVER))['rows']
    ok(client.post(DRAFTS, json=edit(result='No damage', **base)))
    assert not ok(preview(client, command(client)))['targets']
    ok(client.post(CONFIRM, json=confirm(1, result='No damage', **base)))
    request = command(client)
    assert adopt(client, request).status_code == 409
    projected = ok(preview(client, request))
    assert not projected['targets'] and projected['excluded'][0]['status'] == 'manual'
    request['manual_review'] = projected['excluded'][0]['manual_review']
    authorized = ok(preview(client, request))
    row, = authorized['targets']
    assert row['base_result'] == 'No detriment' and row['result'] == 'No damage'
    assert path.read_bytes() == before
    assert adopt(client, request).status_code == 409
    request['plan_id'] = authorized['plan_id']
    assert adopt(client, dict(request, manual_review='0'*64)).status_code == 409
    receipt = ok(adopt(client, request))
    assert receipt['saved'] == 1 and receipt['plan_id'] == authorized['plan_id']
    assert adopt(client, dict(request, plan_id='2'*64)).status_code == 409
    assert ok(adopt(client, request))['saved'] == 0
    assert adopt(client, {**request, **command(client)}).status_code == 409
    assert ok(client.get(WORD))['groups'][0]['rows'][0][4] == 'No damage'
    assert _stored(lab).outputs[-2]['artifact']['sha256'] == base['basis']


def test_original_exact_confirmation_and_external_conflict(lab):
    client = lab['client']
    path, base = manual(lab)
    before = path.read_bytes()
    ok(client.post(CONFIRM, json=confirm(result='No detriment', **base)))
    request = command(client)
    assert ok(preview(client, request))['targets'][0]['mode'] == 'verify'
    assert ok(adopt(client, request))['saved'] == 1 and path.read_bytes() == before
    other = command(client)
    doc = Document(path)
    next(t for t in doc.tables if len(t.columns) == 6).rows[1].cells[4].text = 'Recheck'
    doc.save(path)
    assert preview(client, other).status_code == 409
    assert adopt(client, other).status_code == 409
    sync(client)
    assert not any('manual_review' in e for e in ok(preview(client, command(client)))['excluded'])

def test_verifying_original_does_not_grant_future_overwrite(lab):
    client = lab['client']
    path, base = manual(lab)
    before = path.read_bytes()
    ok(client.post(CONFIRM, json=confirm(result='No detriment', **base)))
    assert ok(adopt(client, command(client)))['saved'] == 1
    assert ok(client.get(RECOVER))['rows'][0]['word_state'] == 'written'
    ok(client.post(CONFIRM, json=confirm(1, result='No damage', **base)))
    request = command(client)
    assert adopt(client, request).status_code == 409
    assert path.read_bytes() == before
    request['manual_review'] = ok(preview(client, request))['excluded'][0]['manual_review']
    request['plan_id'] = ok(preview(client, request))['plan_id']
    receipt = ok(adopt(client, request))
    assert receipt['saved'] == 1 and receipt['token'] == request['token']
    assert ok(client.get(WORD))['groups'][0]['rows'][0][4] == 'No damage'
