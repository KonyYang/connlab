"""Execution details have one parent in the Matrix and a variable number of Chapter 6 rows."""
from io import BytesIO
from uuid import uuid4

from docx import Document
import pytest

from tests.integration.test_current_execution import mark
from tests.integration.test_current_matrix_workspace import generate
from tests.integration.test_done_progress import progress, put
from tests.integration.test_report_plan_steps import (
    DRAFTS, TESTED, RISE, VOLTAGE, apply, case, command, edit, editor, enter, insert,
    ok, preview, read, render, snapshot, target, workspace,
)

DETAILS = DRAFTS.removesuffix('/drafts') + '/details'
REFERENCES = DRAFTS.removesuffix('/drafts') + '/detail-references'


def detail(test, result='', comment='', *, done=True, description='', condition='75A',
           requirement='T-Rise ≤30°C', **kw):
    return dict(detail_id=str(uuid4()), test=test, method='', condition=condition, description=description or test,
                requirement=requirement, result=result, comment=comment, done=done, **kw)


def seven():
    return [
        detail('MFG', 'Slight discoloration. Fig. 19 and Fig. 20', 'Acceptable', condition='96h, unmated',
               requirement='No detrimental condition'),
        detail('Temperature rise', '≤12.6°C @75A', 'Pass'),
        detail('Voltage Drop Profiling', 'Details see Table 2', 'Ref.', requirement='Record test data'),
    ]


def eight():
    return [
        detail('Temperature rise', '≤13.4°C @75A', 'Pass'),
        detail('Voltage Drop Profiling', 'Details see Table 5', 'Refer', requirement='Record test data'),
        detail('Steady State Current', '≤12.8°C @75A. Table 6', 'Pass', description='Initial, 96h'),
        detail('Current Cycling', '≤13.5°C @75A. Table 7', 'Pass', description='160 cycles'),
        detail('Steady State Current', '≤13.2°C @75A. Table 6', 'Pass', description='After cycling, 96h'),
    ]


def save(plan, details, version=0, group=0, number=3, **kw):
    return dict(**target(plan, number, group), matrix_revision=plan['revision'], request_id=str(uuid4()),
                expected_version=version, execution_details=details, **kw)


def drafts(client, plan):
    return ok(client.get(DRAFTS, params={'matrix_id': plan['matrix_id']}))['rows']


def tables(content):
    return [[[cell.text for cell in row.cells] for row in table.rows[1:]]
            for table in Document(BytesIO(content)).tables if table.cell(0, 0).text == 'Step']


def test_stale_plan_and_detail_writes_export_failure_stages_without_results(case, caplog, tmp_path, monkeypatch):
    import logging
    from zipfile import ZipFile

    client = case['client']
    plan = read(client)
    logs = tmp_path / 'diagnostic-input'
    logs.mkdir()
    monkeypatch.setattr('backend.api.routes_diagnostics.log_destination', lambda: (logs, None))
    caplog.set_level(logging.INFO, logger='connlab.operations')
    rows = seven()
    rows[0]['result'] = 'Private sample observations'
    ok(client.post(DETAILS, json=save(plan, rows)))
    assert client.post(DETAILS, json=save(plan, rows)).status_code == 409
    assert apply(client, dict(plan, revision=plan['revision'] + 1),
                 **insert(plan, description='Private plan text')).status_code == 409
    messages = '\n'.join(record.getMessage() for record in caplog.records if record.name == 'connlab.operations')
    (logs / 'connlab.log').write_text(messages, encoding='utf-8')
    response = client.get('/api/support/diagnostics')
    assert response.is_success, response.text
    with ZipFile(BytesIO(response.content)) as bundle:
        exported = bundle.read('logs/connlab.log').decode('utf-8')
    for token in ('report_step_insert', 'publish_matrix', 'MatrixEditorSessionActiveChangedError',
                  'save_execution_details', 'save_details', 'ReportAuthoringConflict'):
        assert token in exported
    for token in ('Private sample observations', 'Private plan text', '12.6°C', rows[0]['detail_id']):
        assert token not in messages and token not in exported


def test_completed_details_publish_once_and_later_edits_leave_output_untouched(workspace, render):
    from tests.integration.test_done_progress import watermark

    client = workspace['client']
    enter(client)
    plan = read(client)
    for number in (1, 2):
        mark(client, number - 1, target(plan, number))
    children = seven()
    assert plan['groups'][0]['steps'][2]['condition'] == '450 A'
    children[1].update(samples='1-2', condition='450A', result='≤12.6°C @450A')
    saved = ok(client.post(DETAILS, json=save(plan, children)))
    assert saved['execution_details'][1]['samples'] == '1-2'
    group = progress(client)
    assert group['completed'] and not group['passed'] and group['summary']['finished'] == 3
    assert not ok(preview(workspace))['working_copy']
    path = generate(workspace)
    original = path.read_bytes()
    assert tables(render.docs[-1]) == tables(original)
    assert not watermark(original)
    children[1].update(result='35°C', comment='Pass')
    ok(client.post(DETAILS, json=save(plan, children, 1)))
    assert not progress(client)['completed']
    assert ok(preview(workspace))['working_copy'] and watermark(render.docs[-1])
    children[1]['comment'] = 'Fail'
    ok(client.post(DETAILS, json=save(plan, children, 2)))
    group = progress(client)
    assert group['completed'] and not group['passed'] and group['summary']['verified_fail'] == 1
    assert not ok(preview(workspace))['working_copy']
    assert tables(render.docs[-1])[0][3][4:] == ['35°C', 'Fail']
    assert path.read_bytes() == original


def test_voltage_drop_verdict_checks_current_and_limit_independently_of_profile(case, render):
    client = case['client']
    plan = read(client)
    first = seven()
    ok(client.post(DETAILS, json=save(plan, first)))
    voltage = target(plan, 4)
    good = '≤13.8mV @75A, Details see Table 3'
    saved = put(client, voltage, 0, good, '')
    assert saved['comment'] == 'Pass' and not saved.get('decision')
    mark(client, 0, voltage)
    ok(preview(case))
    rows = tables(render.docs[-1])[0]
    assert rows[4][4:] == ['Details see Table 2', 'Ref.']
    assert rows[5][4:] == [good, 'Pass']
    saved = put(client, voltage, 1, '15 mV @75A', 'Pass')
    assert saved['comment'] == 'Pass'
    saved = put(client, voltage, 2, '15.01 mV @75A', 'Pass')
    assert saved['comment'] == 'Fail'
    saved = put(client, voltage, 3, '13 mV @80A', 'Fail')
    assert saved['comment'] == 'Pending'
    put(client, voltage, 4, '13 mV @80A', 'Pass', comment_edited=True)
    group = progress(client)
    assert group['steps'][3]['result_conflict'] and not group['steps'][3]['finished']
    assert group['steps'][2]['outcome'] == 'refer'


def test_external_mfg_note_keeps_its_group_when_plan_tokens_change(case, render):
    from tests.integration.test_current_matrix_sequence import SAVE, _current, chapter, request, submit
    client = case['client']
    plan = read(client)
    ok(client.post(DETAILS, json=save(plan, seven())))
    updated = ok(apply(client, plan, **insert(plan)))
    state = enter(client)
    _, results = chapter(client, state, 6)
    g7, g8 = results['result_photos']
    assert 'notes_issue' not in g7
    text = '* The MFG test was performed at an external laboratory.'
    change = dict(kind='notes', request=dict(
        chapter_id=results['id'], expected_revision=state['revision'], group_id=g7['group_id'],
        matrix_id=updated['matrix_id'], notes=[dict(id='local-0', text=text)]))
    body = request(case, 'save', matrix_id=updated['matrix_id'], chapters=[change],
                   worksheet_versions=_current(case)['worksheet_versions'])
    saved = ok(client.post(SAVE, json=submit(body)))
    assert not saved['plan']['excluded']
    _, results = chapter(client, enter(client), 6)
    first, second = results['result_photos']
    assert first['report_notes'][0]['text'] == text and not second['report_notes']
    ok(preview(case))
    assert [p.text for p in Document(BytesIO(render.docs[-1])).paragraphs].count(text) == 1
    assert tables(render.docs[-1])[0][3][0] == '4-1'


def test_record_expansion_changes_only_opted_in_blank_record(case):
    from tests.integration.test_confirmed_matrix_test_record_generation_api import _build_template

    client = case['client']
    _build_template(case['settings'].templates_dir / 'FDQF-E-036 Test Record Template.docx')
    plan = read(client)
    ok(client.post(DETAILS, json=save(plan, seven())))
    ok(client.post(DETAILS, json=save(plan, eight(), group=1, expand_record=True)))
    preview = ok(client.get('/api/projects/P1/confirmed-matrix/test-record-preview'))
    assert [g['step_count'] for g in preview['groups']] == [5, 5]
    response = client.post('/api/projects/P1/confirmed-matrix/test-record-draft/generate')
    assert response.status_code == 200, response.text
    g7, g8 = tables(response.content)
    assert [row[0] for row in g7] == list('12345')
    assert [row[0] for row in g8] == ['1', '2', '3-1', '3-2', '3-3', '3-4', '3-5', '4', '5']
    assert g8[4][1] == 'Initial, 96h' and g8[6][1] == 'After cycling, 96h'
    assert all(not any(row[4:8]) for row in g8)


def test_shared_table_and_retained_source_references_are_project_scoped(workspace, render):
    from tests.integration.test_report_authoring_api import upload
    from tests.integration.test_report_plan_steps import publish, qualification

    client = workspace['client']
    doc = Document(workspace['template'])
    doc.add_heading('Appendix B - Current cycling', level=1)
    doc.add_paragraph('Table 6: Steady State Current')
    table = doc.add_table(rows=3, cols=2)
    for i, row in enumerate([['Stage', 'Temperature rise'], ['Initial', '12.8°C'], ['After cycling', '13.2°C']]):
        for j, text in enumerate(row):
            table.cell(i, j).text = text
    doc.save(workspace['template'])
    publish(client, qualification)
    state = enter(client)
    ok(upload(workspace, role='evidence', name='Private-Lab-Report.txt', revision=state['revision'], content=b'test'))
    plan = read(client)
    choices = ok(client.get(REFERENCES, params=target(plan, 3, 1)))['references']
    table = next(r for r in choices if r['label'] == 'Table 6')
    source = next(r for r in choices if 'Private-Lab-Report' in r['label'])
    steps = eight()
    for index, stage in [(2, 'Initial'), (4, 'After cycling')]:
        steps[index].update(result=steps[index]['result'].split('. Table')[0],
                            references=[dict(table, label='Table 99', section=stage), source])
    saved = ok(client.post(DETAILS, json=save(plan, steps, group=1)))
    assert saved['execution_details'][2]['references'][0]['label'] == 'Table 6'
    recovered, = drafts(client, plan)
    assert recovered['done'] and recovered['execution_details'][4]['references'][0]['section'] == 'After cycling'
    registry = next(p for p in ok(client.get('/api/projects/registry')) if p['project_id'] == 'P1')
    assert registry['test_progress']['finished'] == 1
    ok(preview(workspace))
    results = tables(render.docs[-1])[1]
    assert results[4][4].endswith('Table 6 (Initial)')
    assert results[6][4].endswith('Table 6 (After cycling)')
    assert 'Private-Lab-Report' not in Document(BytesIO(render.docs[-1])).element.xml
    steps[2]['references'][0]['id'] = 'unverified'
    assert client.post(DETAILS, json=save(plan, steps, 1, group=1)).status_code == 409


def test_earlier_manual_number_stays_in_review_across_an_unrelated_edit(case, monkeypatch, render):
    from backend.application.report_authoring import detail_references

    client = case['client']
    plan = read(client)
    link = dict(kind='table', id='a' * 64, label='Table 2')
    monkeypatch.setattr(detail_references, 'catalog', lambda *args, **kwargs: [link])
    rows = seven()
    rows[2]['references'] = [dict(link)]
    assert ok(client.post(DETAILS, json=save(plan, rows)))['done']
    link['label'] = 'Table 8'
    reopened, = drafts(client, plan)
    assert not reopened['done'] and reopened['execution_details'][2]['issue']
    rows[0]['result'] = 'Fine marks'
    rows[2]['references'] = reopened['execution_details'][2]['references']
    saved = ok(client.post(DETAILS, json=save(plan, rows, 1)))
    assert not saved['done'] and saved['execution_details'][2]['outcome'] == 'review'
    assert saved['execution_details'][2]['result'] == 'Details see Table 2'
    assert not progress(client)['steps'][2]['finished']
    ok(preview(case))
    assert tables(render.docs[-1])[0][4][4:] == ['', '']
    rows[2]['result'] = 'Details see Table 8'
    assert ok(client.post(DETAILS, json=save(plan, rows, 2)))['done']
    ok(preview(case))
    assert tables(render.docs[-1])[0][4][4:] == ['Details see Table 8', 'Ref.']


@pytest.mark.parametrize('prior', [True, False])
def test_retained_llcr_dataset_never_loses_ownership_to_details(case, prior):
    from tests.integration.test_report_batch_llcr_api import seed_llcr

    client = case['client']
    plan = read(client)
    children = [detail('LLCR', 'Initial ≤0.20mΩ', 'Pass', requirement='Initial ≤0.25mΩ')]
    if not prior:
        ok(client.post(DETAILS, json=save(plan, children, number=2)))
    seed_llcr(case, all_steps=True, outcome='fail')
    denied = client.post(DETAILS, json=save(plan, children, 0 if prior else 1, number=2))
    assert denied.status_code == 409 and 'protected' in denied.text
    if not prior:
        assert not progress(client)['steps'][1]['finished']
        response = preview(case)
        assert response.status_code == 409 and 'Step 2' in response.text


def test_shared_multiline_requirement_preserves_both_groups_in_preview(case, render):
    client = case['client']
    plan = read(client)
    step = plan['groups'][0]['steps'][1]
    requirement = 'Initial ≤0.20mΩ\nFinal ≤0.30mΩ'
    after = ok(apply(client, plan, action='edit', step_ids=[step['step_id']], requirement=requirement))
    ok(preview(case))
    g7, g8 = tables(render.docs[-1])
    assert g7[1][2] == requirement and g8[1][2] == 'Initial ≤0.25mΩ'
    assert after['groups'][1]['steps'][1]['requirement'] == g8[1][2]


@pytest.mark.parametrize(
    ('comment', 'done', 'child', 'parent', 'verified'),
    [('Acceptable', True, 'acceptable', 'acceptable', True),
     ('On-going', True, 'ongoing', 'ongoing', False),
     ('', False, 'not_started', 'not_started', False)],
)
def test_parent_progress_distinguishes_confirmed_and_unstarted_detail_outcomes(case, comment, done, child, parent, verified):
    client = case['client']
    rows = [
        detail('MFG', 'No detriment' if comment else '', comment, done=done,
               condition=condition, requirement='No detrimental condition')
        for condition in ('96h, unmated', '48h, mated')
    ]
    saved = ok(client.post(DETAILS, json=save(read(client), rows)))
    assert [row['outcome'] for row in saved['execution_details']] == [child, child]
    group = progress(client)
    row = group['steps'][2]
    assert row['outcome'] == parent and row['verified_pass'] is verified
    assert row['finished'] is verified and not row['review_required']
    if parent == 'ongoing':
        assert group['status'] == 'in_progress'


def test_case_report_details_renumber_without_rotating_results_or_changing_fees(case, render):
    client = case['client']
    plan = read(client)
    first, second = seven(), eight()
    request = save(plan, first)
    saved = ok(client.post(DETAILS, json=request))
    assert saved == ok(client.post(DETAILS, json=request))
    assert saved['detail_summary'] == dict(finished=3, applicable=3, total=3, failed=0, references=1, passed=2, review=0,
                                          acceptable=1, ongoing=0, pending=0, not_started=0)
    assert saved['done'] and not saved['comment'] and not saved['result']
    ok(client.post(DETAILS, json=save(plan, second, group=1)))
    assert read(client) == plan and len(snapshot(case['factory']).step_quantities) == 10
    progress_rows = progress(client)
    assert progress_rows['summary']['finished'] == 1 and progress_rows['summary']['verified_pass'] == 0
    assert progress_rows['steps'][2]['outcome'] == 'refer'
    assert not progress_rows['steps'][3]['finished']
    registry = next(p for p in ok(client.get('/api/projects/registry')) if p['project_id'] == 'P1')
    assert registry['test_progress']['finished'] == 2
    assert len(drafts(client, plan)) == 2
    assert ok(preview(case))['working_copy']
    g7, g8 = tables(render.docs[-1])
    for table in Document(BytesIO(render.docs[-1])).tables:
        if table.cell(0, 0).text == 'Step':
            assert table.rows[0]._tr.xpath('./w:trPr/w:tblHeader')
            assert all(r._tr.xpath('./w:trPr/w:cantSplit') for r in table.rows)
    assert [r[0] for r in g7] == ['1', '2', '3-1', '3-2', '3-3', '4', '5']
    assert [r[0] for r in g8] == ['1', '2', '3-1', '3-2', '3-3', '3-4', '3-5', '4', '5']
    assert g7[4][1:] == ['Voltage Drop Profiling', 'Record test data', 'Voltage Drop Profiling', 'Details see Table 2', 'Ref.']
    assert g7[5][1] == VOLTAGE and g7[5][2] == 'Voltage Drop ≤15mV' and not g7[5][4]
    assert [r[3] for r in g8 if r[1] == 'Steady State Current'] == ['Initial, 96h', 'After cycling, 96h']
    updated = ok(apply(client, plan, **insert(plan)))
    assert client.post(DETAILS, json=save(plan, first, 1)).status_code == 409
    revised = next(r for r in drafts(client, updated) if r['step_token'] == '4')
    assert [d['detail_id'] for d in revised['execution_details']] == [d['detail_id'] for d in first]
    assert ok(preview(case))['working_copy']
    g7, same = tables(render.docs[-1])
    assert same == g8
    assert [r[0] for r in g7] == ['1', '2', '3', '4-1', '4-2', '4-3', '5', '6']
    assert g7[4][4:] == ['≤12.6°C @75A', 'Pass']
    assert not list(case['folder'].iterdir())


def test_split_requires_explicit_adoption_and_protects_parent_against_stale_writes(case):
    client = case['client']
    plan = read(client)
    parent = target(plan, 3)
    put(client, parent, 0, '≤12.6°C @75A', 'Pass')
    mark(client, 0, parent)
    prior, = drafts(client, plan)
    children = seven()
    children[1].update(result='', comment='', done=False)
    request = save(plan, children, prior['version'])
    assert client.post(DETAILS, json=request).status_code == 409
    assert drafts(client, plan) == [prior]
    request['adopt_into'] = children[1]['detail_id']
    request['expected_done'] = False
    assert client.post(DETAILS, json=request).status_code == 409
    request['expected_done'] = True
    saved = ok(client.post(DETAILS, json=request))
    adopted = saved['execution_details'][1]
    assert adopted['result'] == '≤12.6°C @75A' and adopted['comment'] == 'Pass' and adopted['done']
    assert saved['detail_summary']['finished'] == 3
    assert client.post(DRAFTS, json=edit(saved['version'], **parent, current_execution=True)).status_code == 409
    assert client.post(TESTED, json=command(1, 'clear', **parent, current_execution=True)).status_code == 409
    assert client.post(DETAILS, json=save(plan, children[1:], saved['version'])).status_code == 409
    assert client.post(DETAILS, json=save(plan, children, prior['version'])).status_code == 409
    assert client.post(DETAILS, json=save(plan, [children[1], children[1]], saved['version'])).status_code == 422
    assert apply(client, plan, action='remove', step_ids=[plan['groups'][0]['steps'][2]['step_id']]).status_code == 409
    original, = drafts(client, plan)
    assert original['execution_details'][1] == adopted


def test_pending_fail_not_applicable_and_empty_data_use_one_progress_slot(case, render):
    client = case['client']
    plan = read(client)
    details = seven()
    details[1].update(result='35°C', comment='Pass', customer_exemption='')
    details[2].update(result='')
    saved = ok(client.post(DETAILS, json=save(plan, details)))
    assert not saved['done'] and saved['detail_summary']['finished'] == 1
    assert saved['execution_details'][1]['issue']
    details[1]['comment'] = 'Fail'
    details[2]['comment'] = 'Pending'
    saved = ok(client.post(DETAILS, json=save(plan, details, 1)))
    assert saved['detail_summary']['failed'] == 1 and not saved['done']
    group = progress(client)
    assert not group['summary']['finished'] and group['summary']['verified_fail'] == 1
    details[2]['exclusion_reason'] = 'Private reason for omission'
    saved = ok(client.post(DETAILS, json=save(plan, details, 2)))
    assert saved['done'] and saved['detail_summary']['applicable'] == 2
    assert progress(client)['steps'][2]['outcome'] == 'fail'
    ok(preview(case))
    assert tables(render.docs[-1])[0][4][4:] == ['', 'N/A']
    for item in details:
        item['exclusion_reason'] = 'Private reason for omission'
    saved = ok(client.post(DETAILS, json=save(plan, details, 3)))
    assert not saved['done'] and not saved['detail_summary']['applicable']
    assert progress(client)['steps'][2]['outcome'] == 'review'
    details[0].pop('exclusion_reason')
    details[0]['done'] = False
    ok(client.post(DETAILS, json=save(plan, details, 4)))
    ok(preview(case))
    assert all(not r[4] for r in tables(render.docs[-1])[0] if r[0].startswith('3-'))


def test_restore_ordinary_step_never_revives_pre_split_done_or_clones_identity(case):
    client = case['client']
    plan = read(client)
    parent = target(plan, 3)
    put(client, parent, 0, '≤12.6°C @75A', 'Pass')
    mark(client, 0, parent)
    prior, = drafts(client, plan)
    empty = [detail('Temperature rise', done=False)]
    request = save(plan, empty, prior['version'], adopt_into=empty[0]['detail_id'], expected_done=True)
    saved = ok(client.post(DETAILS, json=request))
    assert saved['done']
    assert client.post(DETAILS, json=save(plan, empty, group=1)).status_code == 409
    saved = ok(client.post(DETAILS, json=save(plan, empty, saved['version'])))
    assert not saved['done']
    restored = ok(client.post(DETAILS, json=save(plan, [], saved['version'])))
    assert 'execution_details' not in restored
    assert not progress(client)['steps'][2]['effective_tested']
    put(client, parent, restored['version'], '23°C @75A', 'Pass')


def test_partial_samples_and_wrong_professional_or_thermal_readings_never_publish_as_pass(case):
    client = case['client']
    plan = read(client)
    rows = [
        detail('LLCR', 'Initial ≤12mΩ', 'Pass', requirement='Initial ≤0.25mΩ', customer_exemption='Not thermal'),
        detail('Visual Examination', 'No detriment', 'Pass', condition='Only 1/3 samples tested',
               requirement='No detrimental condition'),
        detail('Steady State Current', '35°C @75A. Table 6', 'Pass', condition='75 A, 96h'),
        detail('Current Cycling', '13°C @100A', 'Pass', condition='75 A, 160 cycles'),
        detail('Voltage Drop Profiling', 'Table 2', 'Pass', requirement='Record test data'),
    ]
    invalid = ok(client.post(DETAILS, json=save(plan, rows)))
    assert invalid['detail_summary']['review'] == len(rows)
    assert all(r['issue'] for r in invalid['execution_details'])
    assert not invalid['execution_details'][0].get('customer_exemption')
    rows[0].update(result='Initial ≤0.17mΩ')
    rows[1].update(condition='10x')
    rows[2].update(result='12.8°C @75A. Table 6')
    rows[3].update(result='13°C @75A')
    rows[4].update(comment='Ref.')
    checked = ok(client.post(DETAILS, json=save(plan, rows, 1)))
    assert checked['detail_summary']['finished'] == 4 and not checked['execution_details'][1]['done']
    assert ok(client.post(DETAILS, json=save(plan, rows, 2)))['done']


def test_refer_does_not_authorize_a_placeholder_or_contradictory_measurement(workspace, render):
    client = workspace['client']
    enter(client)
    rise = target(read(client), 3)
    for i, (value, comment) in enumerate([('TBD', 'Ref.'), ('Not tested', 'Refer.'), ('35°C', 'Refer'),
                                          ('See Table 2', 'Ref.')]):
        put(client, rise, i, value, comment, comment_edited=True)
        if not i:
            for j in (1, 2, 3):
                mark(client, j - 1, target(read(client), j))
        item = progress(client)['steps'][2]
        valid = value == 'See Table 2'
        assert item['outcome'] == ('refer' if valid else 'review')
        assert ok(preview(workspace))['working_copy'] is not valid


def test_named_temperature_stages_and_references_are_checked_before_output(case, render):
    client = case['client']
    plan = read(client)
    rows = [
        detail(RISE, '35°C @75A', 'Pass', condition='After MFG 96h, Method 2, 75A'),
        detail('Temperature rise (Via current cycling)', '13°C @75A', 'Pass', condition='75A and 85A'),
        detail('Temperature rise', '35°C @75A', 'Ref.'),
        detail('LLCR', 'Initial ≤12mΩ', 'Refer', requirement='Initial ≤0.25mΩ'),
        detail('Voltage Drop Profiling', 'TBD', 'Ref.', requirement='Record test data'),
        detail('Voltage Drop Profiling', 'No test performed', 'Refer.', requirement='Record test data'),
    ]
    invalid = ok(client.post(DETAILS, json=save(plan, rows)))
    assert invalid['detail_summary']['review'] == len(rows)
    assert not invalid['done'] and all(r['issue'] for r in invalid['execution_details'])
    ok(preview(case))
    assert all(row[4:] == ['', ''] for row in tables(render.docs[-1])[0][2:-2])
    rows[0].update(result='12.6°C @75A')
    rows[1].update(condition='Current cycling, Method 2, 75A')
    for row in rows[2:]:
        row.update(result='See Table 2')
    assert not ok(client.post(DETAILS, json=save(plan, rows, 1)))['done']
    assert ok(client.post(DETAILS, json=save(plan, rows, 2)))['done']
    ok(preview(case))
    assert tables(render.docs[-1])[0][2][1] == RISE


def test_restoring_an_excluded_detail_does_not_accept_an_old_condition(case):
    plan, client = read(case['client']), case['client']
    rows = seven()
    ok(client.post(DETAILS, json=save(plan, rows)))
    rows[1]['exclusion_reason'] = 'Not applicable'
    ok(client.post(DETAILS, json=save(plan, rows, 1)))
    rows[1]['condition'] = '80A'
    result = ok(client.post(DETAILS, json=save(plan, rows, 2)))
    assert not result['execution_details'][1]['done']
    rows[1].update(exclusion_reason='', done=False)
    restored = ok(client.post(DETAILS, json=save(plan, rows, 3)))
    assert not restored['done'] and restored['execution_details'][1]['result'] == '≤12.6°C @75A'


@pytest.mark.parametrize('decision', ['correct', 'retest'])
def test_change_composite_condition_requires_explicit_choice_and_keeps_previous_observations(case, render, decision):
    from sqlalchemy import select
    from backend.infrastructure.storage.models_report_authoring import ResultsWorksheetRevisionModel as Worksheet

    client, plan = case['client'], read(case['client'])
    children = seven()
    children.append(detail('Steady State Current (Initial)', '11°C @50A. Table 6', 'Pass', condition='50A, 96h'))
    ok(client.post(DETAILS, json=save(plan, children)))
    original = plan['groups'][0]['steps'][2]
    change = dict(action='edit', step_ids=[original['step_id']], condition='After MFG 96h, Method 2, 80A')
    response = apply(client, plan, **change)
    assert response.status_code == 409 and 'matrix_condition_change' in response.text, response.text
    assert read(client) == plan
    updated = ok(apply(client, plan, **change, condition_action=decision,
                       condition_token=response.json()['detail']['change_token']))
    step = updated['groups'][0]['steps'][2]
    assert step['step_id'] == original['step_id'] and step['scope_id'] != original['scope_id']
    row, = drafts(client, plan)
    assert row['version'] == 2 and not row['done'] and not progress(client)['steps'][2]['finished']
    assert not any(d['done'] for d in row['execution_details'])
    assert [d['test'] for d in row['execution_details']] == [d['test'] for d in children]
    if decision == 'correct':
        assert row['execution_details'][1]['result'] == '≤12.6°C @75A'
        assert '80' in row['execution_details'][1]['issue']
    else:
        assert not any(d['result'] or d['comment'] or d.get('references') for d in row['execution_details'])
        assert row['prior_execution']['condition'] == original['condition']
    with case['factory']() as db:
        old = db.scalar(select(Worksheet).where(Worksheet.version == 1))
        assert '12.6°C' in old.payload_json and old.row_id == row['row_id']
    for i, detail_row in enumerate(row['execution_details']):
        assert (detail_row['detail_id'] == children[i]['detail_id']) == (decision == 'correct')
        children[i]['detail_id'] = detail_row['detail_id']
    rejected = ok(client.post(DETAILS, json=save(updated, children, 2)))
    assert not rejected['done'] and rejected['detail_summary']['review'] == 1
    recovered, = drafts(client, updated)
    reading = recovered['execution_details'][1]
    assert reading['outcome'] == 'review' and '80' in reading['issue']
    assert (reading['condition'], reading['result'], reading['comment']) == ('75A', '≤12.6°C @75A', 'Pass')
    assert not progress(client)['steps'][2]['finished']
    assert ok(preview(case))['working_copy']
    rows = tables(render.docs[-1])[0]
    assert rows[3][4:] == ['', ''] and rows[5][4:] == ['11°C @50A. Table 6', 'Pass']
    children[1]['condition'] = '80A'
    assert not ok(client.post(DETAILS, json=save(updated, children, 3)))['done']
    assert not ok(client.post(DETAILS, json=save(updated, children, 4)))['done']
    children[1].update(condition='80A', result='13°C @80A')
    assert ok(client.post(DETAILS, json=save(updated, children, 5)))['done']
    assert progress(client)['steps'][2]['finished']
    ok(preview(case))
    assert tables(render.docs[-1])[0][3][4:] == ['13°C @80A', 'Pass']


def test_reorder_shared_table_rows_preserves_origins_and_rechecks_only_changed_sample(case, render):
    client = case['client']
    plan = read(client)
    rows = eight()
    ok(client.post(DETAILS, json=save(plan, rows, group=1)))
    rows[2], rows[4] = rows[4], rows[2]
    saved = ok(client.post(DETAILS, json=save(plan, rows, 1, group=1)))
    assert saved['done']
    ok(preview(case))
    _, cells = tables(render.docs[-1])
    assert cells[4][3:5] == ['After cycling, 96h', '≤13.2°C @75A. Table 6']
    assert cells[6][3:5] == ['Initial, 96h', '≤12.8°C @75A. Table 6']
    rows[2]['samples'] = '1-2'
    reviewed = ok(client.post(DETAILS, json=save(plan, rows, 2, group=1)))
    assert not reviewed['done'] and reviewed['detail_summary']['finished'] == 4
    assert reviewed['execution_details'][2]['issue'] and reviewed['execution_details'][4]['done']


def export_workspace(case, tmp_path):
    from dataclasses import replace
    from pathlib import Path
    from backend.api.dependencies import get_settings
    from backend.api.main import app
    from tests.integration.test_project_library_step_execution import LIBRARY, _prepare

    library = tmp_path / 'library'
    library.mkdir()
    settings = replace(case['settings'], library_root=library, projects_dir=library / 'Projects')
    app.dependency_overrides[get_settings] = lambda: settings
    settings.projects_dir.mkdir(parents=True, exist_ok=True)
    client, folder = case['client'], str(case['folder'].parent)
    (case['folder'].parent / 'Source Book').mkdir(exist_ok=True)
    (case['folder'].parent / 'DL-2026-05-001 Latest Connector Qualification Testing').mkdir()
    plan = ok(client.post(LIBRARY + '/intake-plan', json={'sources': [folder]}))
    batch = ok(client.post(LIBRARY + '/batches', json={
        'plan_id': plan['plan_id'], 'fingerprint': plan['fingerprint'], 'selected': [folder]}))
    assert batch['counts']['added'] == 1, batch['items'][0]['message']
    member, = ok(client.get(LIBRARY + '/members'))['items']
    _prepare(client, member['member_id'], expected_records=0)
    return Path(member['folder_path'])


def test_project_library_roundtrip_reopens_renumbered_details_and_allows_edit(case, tmp_path):
    import json
    import shutil
    from sqlalchemy.orm import Session
    from backend.api.dependencies import get_report_authoring_service
    from backend.application.report_authoring.execution_details import save_details
    from tests.integration.test_project_library_portability import app_at
    from tests.integration.test_project_library_step_execution import (
        LIBRARY, PORTABLE_FILE, _restore_and_prepare, _write_packet,
    )

    client = case['client']
    plan, children = read(client), seven()
    ok(client.post(DETAILS, json=save(plan, children)))
    plan = ok(apply(client, plan, **insert(plan)))
    source = export_workspace(case, tmp_path)
    restored, settings, engine = app_at(tmp_path / 'restored')
    try:
        incoming = shutil.copytree(source, tmp_path / 'damaged-copy')
        original = (incoming / PORTABLE_FILE).read_text(encoding='utf-8')
        for invalid in ('duplicate', 'scope', 'foreign', 'summary', 'reading'):
            body = json.loads(original)['body']
            record, = body['rows']['results_worksheet_revisions']
            data = json.loads(record['payload_json'])
            items = data['execution_details']
            if invalid == 'duplicate':
                items[1]['detail_id'] = items[0]['detail_id']
            elif invalid == 'scope':
                data['execution_scope_id'] = 'old-scope'
            elif invalid == 'foreign':
                items[2]['references'] = [dict(kind='source', label='Unowned', id='foreign')]
            elif invalid == 'summary':
                data['detail_summary']['passed'] += 1
            else:
                items[1]['result'] = '35°C @75A'
            record['payload_json'] = json.dumps(data, ensure_ascii=False)
            _write_packet(incoming, body)
            refused = ok(restored.post(LIBRARY + '/restore-plan', json={'folder': str(incoming)}))
            assert refused['status'] == 'unavailable', invalid
            assert 'execution detail' in ' '.join(refused['blockers']).lower(), refused
            assert not list(settings.projects_dir.iterdir())
        _restore_and_prepare(restored, source, expected_records=0)
        with Session(engine) as db:
            authoring = get_report_authoring_service(db, settings)
            ws = authoring.worksheet()
            row, = ws.recover('P1', plan['matrix_id'])['rows']
            assert row['done'] and row['step_token'] == '4'
            assert [d['detail_id'] for d in row['execution_details']] == [d['detail_id'] for d in children]
            children[1]['result'] = '12.1°C @75A'
            save_details(ws, authoring.measurement_store, 'P1', save(plan, children, row['version'], number=4))
            db.commit()
        with Session(engine) as db:
            ws = get_report_authoring_service(db, settings).worksheet()
            row, = ws.recover('P1', plan['matrix_id'])['rows']
            assert row['execution_details'][1]['result'] == '12.1°C @75A' and row['done']
    finally:
        restored.close()
        engine.dispose()
