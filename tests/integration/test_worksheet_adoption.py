"""Exercise the public worksheet → internal Word boundary with an isolated SQLite lab."""
from io import BytesIO
from uuid import uuid4

from docx import Document
from openpyxl import load_workbook
import pytest

from backend.application.report_authoring.delivery_scope import step_key

from tests.integration.test_live_report import lab, BASE, official_report, sync, ok, empty
from tests.integration.test_report_first_entry import action, begin
from tests.integration.test_measurement_api import electrical
from tests.integration.test_results_worksheet import _source, _stored, PLAN, WORD
from tests.integration.test_worksheet_drafts import (
    configured_profile, CONFIRM, RECOVER, DRAFTS, confirm, edit,
)


def original(lab):
    path, _ = official_report(lab)
    doc = Document(BytesIO(_source()))
    for table in doc.tables:
        if len(table.columns) == 6:
            row = table.rows[1]
            row.cells[3].text = 'Visual'
            row.cells[4].text = ''
            row.cells[5].text = ''
    doc.save(path)
    sync(lab['client'])
    return path


def command(client):
    return dict(matrix_id='cmv-1', token=ok(client.get(RECOVER))['adoption']['token'], request_id=str(uuid4()))


def adopt(client, request):
    return client.post(PLAN + '/apply', json=request)


def coverage(client):
    return ok(client.get(BASE + '/coverage'))['rows'][0]


@pytest.mark.parametrize("metric", ["llcr", "cr"])
def test_internal_report_adopts_the_exact_current_resistance_review(electrical, lab, metric):
    from tests.integration.test_internal_authoring import enter
    from tests.integration.test_measurement_resistance import (
        BASE as IMPORT, _bytes, _cr_book, _plan, choice, command as review_command, readings, review as measurement_review, upload,
    )

    client = electrical
    folder, _ = empty(lab)
    if metric == "llcr":
        _plan(lab)
        data = readings(initial=0.417)
        count, sheet, cell = 2, "P", "E10"
    else:
        workbook = load_workbook(BytesIO(_cr_book(lab)))
        workbook["CR"]["D6"] = 42
        data = _bytes(workbook)
        count, sheet, cell = 1, "CR", "D6"
    enter(client)
    intake = upload(client, ("readings.xlsx", data))
    for item in intake["rows"]:
        current = measurement_review(client)
        row = next(row for row in current["rows"] if row["id"] == item["id"])
        edited = choice(row, verify_scope=True, reason="Verified the specimen and recorded raw readings.")
        checked = ok(client.post(IMPORT + "/preview", json=review_command(current, [edited])))
        sign = review_command(checked, [edited], [row["id"]])
        assert ok(client.post(IMPORT + "/confirm", json=sign))["saved"] == 1
    worksheet = ok(client.get(RECOVER))
    assert worksheet["adoption"]["ready"] == count
    assert all(draft["decision"] is None for draft in worksheet["rows"])
    plan = ok(client.get(PLAN + "/write-preview", params={"matrix_id": "cmv-1",
                                                        "token": worksheet["adoption"]["token"]}))
    request = dict(command(client), plan_id=plan["plan_id"])
    saved = ok(adopt(client, request))
    assert saved["saved"] == count
    assert ok(adopt(client, request))["saved"] == 0
    confirmed = ok(client.get(RECOVER))["measurements"]
    assert all(row["status"] == "confirmed" and row["adopted"] for row in confirmed)
    retained = _stored(lab)
    receipts = retained.outputs[-1]["evidence"]["worksheet_rows"]
    assert len(receipts) == count and all(row["measurement"]["metric"] == metric for row in receipts)
    measured = {step_key(item) for item in confirmed}
    for row in ok(client.get(BASE + "/coverage"))["rows"]:
        if step_key(row) in measured:
            assert row["status"] == "ready" and len(row["applied_result_ids"]) == 1
            assert row["evidence"][0]["component"] == metric
    assert not list(folder.glob("*.docx"))

    original_report = ok(client.get(WORD))
    workbook = load_workbook(BytesIO(data))
    workbook[sheet][cell] = 0.12 if metric == "llcr" else 22
    upload(client, ("readings.xlsx", _bytes(workbook)))
    assert adopt(client, request).status_code == 409
    assert ok(client.get(WORD))["groups"] == original_report["groups"]
    replaced_step = step_key(confirmed[0])
    changed = next(row for row in ok(client.get(BASE + "/coverage"))["rows"] if step_key(row) == replaced_step)
    assert not changed["applied_result_ids"] and changed["measurement_issue"] == "measurement_review"


def test_signed_before_word_then_partial_apply_retry_reopen_withdraw(lab):
    client = lab['client']
    signed = ok(client.post(CONFIRM, json=confirm()))
    path = original(lab)
    before = ok(client.get(RECOVER))
    assert before['rows'][0]['decision'] == signed['decision']
    assert before['rows'][0]['basis'] == ok(client.get(WORD))['basis']
    assert before['adoption']['ready'] == 1
    assert not coverage(client)['applied_result_ids']
    request = command(client)
    assert ok(adopt(client, request))['saved'] == 1
    after = path.read_bytes()
    assert ok(client.get(WORD))['groups'][0]['rows'][0][-2:] == [signed['result'], 'Pass']
    current = _stored(lab)
    assert ok(adopt(client, request))['saved'] == 0
    assert ok(adopt(client, command(client)))['saved'] == 0
    assert _stored(lab) == current and after == path.read_bytes()
    row = ok(client.get(RECOVER))['rows'][0]
    assert row['word_state'] == 'written' and row['version'] == 1 and row['decision'] == signed['decision']
    assert coverage(client)['status'] == 'ready' and coverage(client)['applied_result_ids']
    doc = Document(path)
    doc.add_paragraph('Equipment note')
    doc.save(path)
    sync(client)
    row = ok(client.get(RECOVER))['rows'][0]
    assert row['decision'] == signed['decision'] and row['word_state'] == 'written'
    ok(client.post(DRAFTS, json=edit(1, result='Changed', basis=row['basis'],
                                   base_result=signed['result'], base_comment='Pass')))
    row = ok(client.get(RECOVER))['rows'][0]
    assert row['decision'] is None and row['word_state'] == 'outdated'
    assert coverage(client)['status'] == 'needs_review' and not coverage(client)['applied_result_ids']
    assert ok(client.get(WORD))['groups'][0]['rows'][0][-1] == 'Pass'


def test_separate_revision_and_external_original_are_never_overwritten(lab):
    client = lab['client']
    path = original(lab)
    basis = ok(client.get(WORD))['basis']
    ok(client.post(CONFIRM, json=confirm(basis=basis)))
    request = command(client)
    ok(client.post(CONFIRM, json=confirm(1, basis=basis, result='No damage')))
    assert adopt(client, request).status_code == 409
    current = command(client)
    doc = Document(path)
    next(t for t in doc.tables if len(t.columns) == 6).rows[1].cells[4].text = 'Hand edit'
    doc.save(path)
    after = path.read_bytes()
    assert adopt(client, current).status_code == 409
    sync(client)
    row = ok(client.get(RECOVER))['rows'][0]
    assert row['decision'] is None and row['word_state'] == 'conflict'
    assert path.read_bytes() == after


def test_first_create_checks_signature_set_and_adopts_confirmed_only(lab):
    client = lab['client']
    folder, _ = empty(lab)
    state = begin(client)
    ok(client.post(CONFIRM, json=confirm(result='No damage')))
    assert action(client, state, 'create').status_code == 409
    ticket = ok(client.get(RECOVER))['adoption']['worksheet_review']
    state = ok(action(client, state, 'create', worksheet_review=ticket))
    assert (folder / state['live']['file_name']).is_file()
    assert ok(client.get(RECOVER))['adoption']['written'] == 1
    assert ok(client.get(WORD))['groups'][0]['rows'][0][-2:] == ['No damage', 'Pass']

def review(lab):
    state = _stored(lab)
    ident = state.outputs[-1]['output_id']
    return ok(lab['client'].get(f'{BASE}/outputs/{ident}/document-review',
                                 params={'expected_revision': state.revision}))


def test_review_and_conclusion_cannot_credit_withdrawn_word_pass(lab):
    from backend.application.report_authoring.conclusion_draft import _outcome, _lacks_result_record
    client = lab['client']
    ok(client.post(CONFIRM, json=confirm(result='No damage')))
    original(lab)
    assert ok(adopt(client, command(client)))['written'] == 1
    before = review(lab)
    assert all(r['status'] == 'verified' for r in before['regions'] if r['text'] in {'No damage', 'Pass'})
    assert _outcome(coverage(client)) == 'pass'
    drafts = ok(client.get(RECOVER))
    row = drafts['rows'][0]
    cmd = dict(batch_id=str(uuid4()), action='revoke', confirmed_by='Engineer',
               review_token=drafts['review_token'], rows=[edit(1, basis=row['basis'], base_result='No damage',
                                                                result='No damage', base_comment='Pass')])
    ok(client.post(PLAN + '/batch', json=cmd))
    after = review(lab)
    assert before['review_sha256'] != after['review_sha256']
    assert not after['complete'] and any(i['code'] == 'worksheet_review' for i in after['findings'])
    assert _outcome(coverage(client)) == 'pending' and not _lacks_result_record(coverage(client))
    assert ok(client.get(RECOVER))['rows'][0]['word_state'] == 'outdated'


def test_failed_publish_is_retryable_and_never_records_a_false_receipt(lab, monkeypatch):
    from backend.infrastructure.office.report_authoring.live_files import LiveReportFiles
    client = lab['client']
    ok(client.post(CONFIRM, json=confirm(result='No damage')))
    path = original(lab)
    request = command(client)
    before, original_bytes = _stored(lab), path.read_bytes()

    def fail(*args, **kwargs):
        raise PermissionError('test lock')

    with monkeypatch.context() as patch:
        patch.setattr(LiveReportFiles, 'publish', fail)
        assert adopt(client, request).status_code == 503
    assert _stored(lab) == before and path.read_bytes() == original_bytes
    assert ok(adopt(client, request))['written'] == 1
    assert ok(adopt(client, request))['saved'] == 0


def test_professional_basis_follows_only_unchanged_rows(electrical, lab):
    from tests.integration.test_measurement_api import prepare, review, BASE as api
    _, sign = prepare(electrical)
    assert ok(electrical.post(api + '/confirm', json=sign))['saved'] == 2
    plan = ok(electrical.get(PLAN))
    path, _ = official_report(lab)
    doc = Document(BytesIO(_source()))
    tables = [t for t in doc.tables if len(t.columns) == 6]
    for table, group in zip(tables, plan['groups'], strict=True):
        row = group['rows'][0]
        for cell, value in zip(table.rows[1].cells, [row['token'], row['test'], row['requirement'],
                                                      row['description'], '', ''], strict=True):
            cell.text = value
    before = next(p for p in doc.paragraphs if p.text.startswith('6. TEST'))
    before.insert_paragraph_before('5. TEST METHODS/REQUIREMENTS')
    conditions = doc.add_table(rows=3, cols=4)
    before._p.addprevious(conditions._tbl)
    for cell, value in zip(conditions.rows[0].cells, ['Item', 'Test Method', 'Condition', 'Requirement']):
        cell.text = value
    with lab['factory']() as db:
        from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixRowModel
        for i in (1, 2):
            r = db.get(ConfirmedMatrixRowModel, f'cmr-cmv-1-{i}')
            for cell, value in zip(conditions.rows[i].cells, [r.test_item, r.method, r.condition, r.requirement]):
                cell.text = value or ''
    previous = conditions.cell(1, 2).text
    conditions.cell(1, 2).text = '1000 V for 120 s'
    heading = next(p for p in doc.paragraphs if p.text.startswith('7. TEST'))
    doc._element.body.insert(-1, heading._p)
    doc.save(path)
    sync(electrical)
    assert [r['status'] for r in review(electrical)['rows']] == ['review', 'confirmed']
    assert [r['status'] for r in ok(electrical.get(RECOVER))['measurements']] == ['review', 'confirmed']
    conditions.cell(1, 2).text = previous
    doc.save(path)
    sync(electrical)
    assert [r['status'] for r in review(electrical)['rows']] == ['confirmed', 'confirmed']
    doc.add_paragraph('Other changes')
    doc.save(path)
    sync(electrical)
    assert [r['status'] for r in review(electrical)['rows']] == ['confirmed', 'confirmed']
    tables[0].rows[1].cells[4].text = 'Test aborted'
    doc.save(path)
    sync(electrical)
    assert [r['status'] for r in review(electrical)['rows']] == ['review', 'confirmed']
    assert [r['status'] for r in ok(electrical.get(RECOVER))['measurements']] == ['review', 'confirmed']

def test_external_edit_does_not_allow_reinserting_the_same_word_picture(lab):
    from tests.integration.test_report_group_photos import FILES, chapter, write

    client = lab['client']
    path = original(lab)
    pair = [dict(caption='Inspection', photos=[dict(file_index=i) for i in range(2)])]
    ok(write(client, ok(client.get(BASE)), pair, FILES[:2]))
    doc = Document(path)
    doc.add_paragraph('Manual note')
    doc.save(path)
    sync(client)
    state = ok(client.get(BASE))
    groups = chapter(client, state)['result_photos'][0]['photo_plan']['groups']
    before = path.read_bytes()
    attempt = groups + [dict(caption="New", photos=[dict(file_index=0)])]
    response = write(client, state, attempt, FILES[:1])
    assert response.status_code == 422 and 'already' in response.text
    assert path.read_bytes() == before and ok(client.get(BASE)) == state


def test_unpublished_figure_reference_cannot_silently_switch_photographs(lab):
    from tests.integration.test_report_group_photos import FILES, chapter, write

    client = lab['client']
    ok(client.post(CONFIRM, json=confirm(result='No damage. See Figure 1.')))
    path = original(lab)
    state = ok(client.get(BASE))
    pair = [dict(caption='Inspection', photos=[dict(file_index=i) for i in range(2)])]
    updated = ok(write(client, state, pair, FILES[:2]))
    groups = chapter(client, updated)['result_photos'][0]['photo_plan']['groups']
    groups[0]['photos'].reverse()
    before = path.read_bytes()
    blocked = write(client, updated, groups)
    assert blocked.status_code == 409 and 'reference' in blocked.text.lower()
    assert path.read_bytes() == before
    assert ok(adopt(client, command(client)))['saved'] == 1


def test_unpublished_external_citation_does_not_pin_the_local_photo(lab):
    from tests.integration.test_report_group_photos import FILES, chapter, write

    client = lab['client']
    text = 'No damage. See Figure 1 of the product specification GS-12-2226.'
    signed = ok(client.post(CONFIRM, json=confirm(result=text)))
    original(lab)
    pair = [dict(caption='Inspection', photos=[dict(file_index=i) for i in range(2)])]
    updated = ok(write(client, ok(client.get(BASE)), pair, FILES[:2]))
    groups = chapter(client, updated)['result_photos'][0]['photo_plan']['groups']
    groups[0]['photos'].pop(0)
    ok(write(client, updated, groups))
    row, = ok(client.get(RECOVER))['rows']
    assert row['result'] == text and row['decision'] == signed['decision']
    assert ok(adopt(client, command(client)))['saved'] == 1


def test_renumbering_follows_photo_identity_without_resigning(lab):
    from tests.integration.test_report_group_photos import FILES, chapter, write

    client = lab['client']
    signed = ok(client.post(CONFIRM, json=confirm(result='No damage. See Figure 1.')))
    path = original(lab)
    state = ok(client.get(BASE))
    pair = [dict(caption='Inspection', photos=[dict(file_index=i) for i in range(2)])]
    ok(write(client, state, pair, FILES[:2]))
    ok(adopt(client, command(client)))
    published = ok(client.get(BASE))
    groups = chapter(client, published)['result_photos'][0]['photo_plan']['groups']
    groups[0]['photos'].reverse()
    updated = ok(write(client, published, groups))
    assert updated['revision'] == published['revision'] + 1
    tables = Document(path).tables
    assert len(tables) >= 2, [(len(t.rows), len(t.columns)) for t in tables]
    assert next(t for t in tables if len(t.columns) == 6).rows[1].cells[4].text == 'No damage. See Figure 2.'
    row, = ok(client.get(RECOVER))['rows']
    assert row['decision'] == signed['decision'] and row['version'] == signed['version']
    assert row['word_state'] == 'written' and row['base_result'].endswith('Figure 2.')
    assert coverage(client)['applied_result_ids']
    assert ok(adopt(client, command(client)))['saved'] == 0
    before = path.read_bytes()
    groups = chapter(client, updated)['result_photos'][0]['photo_plan']['groups']
    groups[0]['photos'].pop()
    assert write(client, updated, groups).status_code in (409, 422)
    assert path.read_bytes() == before
    drafts = ok(client.get(RECOVER))
    withdrawal = edit(1, basis=row['basis'], base_result=row['base_result'], base_comment='Pass',
                      result=signed['result'])
    cmd = dict(batch_id=str(uuid4()), action='revoke', confirmed_by='Engineer',
               review_token=drafts['review_token'], rows=[withdrawal])
    ok(client.post(PLAN + '/batch', json=cmd))
    pending, = ok(client.get(RECOVER))['rows']
    assert pending['word_state'] == 'outdated' and pending['result'] == 'No damage. See Figure 2.'
    signed_again = ok(client.post(CONFIRM, json=confirm(2, result=pending['result'], basis=row['basis'],
                                                    base_result=row['base_result'], base_comment='Pass')))
    assert signed_again['result'] == pending['result']
    assert ok(adopt(client, command(client)))['saved'] == 1
    assert path.read_bytes() == before


def test_human_clear_after_adoption_does_not_reactivate_pre_word_signature(lab):
    client = lab['client']
    ok(client.post(CONFIRM, json=confirm(result='No damage')))
    path = original(lab)
    request = command(client)
    assert ok(adopt(client, request))['saved'] == 1
    doc = Document(path)
    cells = next(t for t in doc.tables if len(t.columns) == 6).rows[1].cells
    cells[4].text = cells[5].text = ''
    doc.save(path)
    manual = path.read_bytes()
    sync(client)
    recovered = ok(client.get(RECOVER))
    assert recovered['adoption']['conflicts'] == 1 and not recovered['rows'][0]['decision']
    assert adopt(client, command(client)).status_code == 409
    assert not coverage(client)['applied_result_ids'] and path.read_bytes() == manual


def test_clearing_method_conditions_blocks_signing_and_previous_applicability(lab):
    client = lab['client']
    path = original(lab)
    doc = Document(path)
    heading = next(p for p in doc.paragraphs if p.text.startswith('6. TEST'))
    heading.insert_paragraph_before('5. TEST METHODS/REQUIREMENTS')
    table = doc.add_table(rows=2, cols=4)
    for i, values in enumerate((['Item', 'Test  Method', 'Condition', 'Requirement'], ['Visual', 'M1', '', 'R1'])):
        for cell, value in zip(table.rows[i].cells, values):
            cell.text = value
    heading._p.addprevious(table._tbl)
    doc.save(path)
    sync(client)
    basis = ok(client.get(WORD))['basis']
    assert client.post(CONFIRM, json=confirm(basis=basis)).status_code == 409
    table.cell(1, 2).text = 'C1'
    doc.save(path)
    sync(client)
    ok(client.post(CONFIRM, json=confirm(basis=ok(client.get(WORD))['basis'])))
    assert ok(client.get(RECOVER))['adoption']['ready'] == 1
    table.cell(1, 2).text = 'C2'
    doc.save(path)
    sync(client)
    assert not ok(client.get(RECOVER))['rows'][0]['decision']
