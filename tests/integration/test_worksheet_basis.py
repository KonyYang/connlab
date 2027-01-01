"""Legacy confirmation still relies on exact Matrix identities and real execution evidence."""
from dataclasses import replace

from docx import Document

from tests.fixtures.worksheet_execution import seed_checked
from tests.integration.test_measurement_api import electrical
from tests.integration.test_worksheet_adoption import original
from tests.integration.test_worksheet_drafts import DRAFTS, RECOVER, confirm, configured_profile, edit
from tests.integration.test_results_worksheet import PLAN, _stored, lab
from tests.integration.test_live_report import ok, sync


def test_retired_comparison_is_not_available(lab):
    client = lab['client']
    target = dict(matrix_id='cmv-1', group_id='cmg-cmv-1-1', row_id='cmr-cmv-1-1', step_token='1')
    assert client.get(PLAN + '/basis', params=target).status_code == 404


def test_rereading_a_manual_correction_never_reinstates_the_previous_decision(lab, configured_profile):
    client = lab['client']
    signed = seed_checked(lab, confirm())
    assert signed['decision']['outcome'] == 'pass'
    ok(client.post(DRAFTS, json=edit(1, result='Crack observed', comment='Fail')))
    before = _stored(lab)
    current, = ok(client.get(RECOVER))['rows']
    assert (current['result'], current['comment']) == ('Crack observed', 'Fail')
    assert current['version'] == 2 and not current['decision']
    assert _stored(lab) == before


def with_scope(lab):
    path = original(lab)
    doc = Document(path)
    heading = next(p for p in doc.paragraphs if p.text.startswith('6. TEST'))
    for title, rows in (
        ('4. TEST SEQUENCE', [['Test', 'Group G1'], ['Visual', '1'], ['Samples Quantity', '5']]),
        ('5. TEST METHODS/REQUIREMENTS',
         [['Item', 'Test Method', 'Condition', 'Requirement'], ['Visual', 'M1', 'C1', 'R1']]),
    ):
        heading.insert_paragraph_before(title)
        table = doc.add_table(rows=len(rows), cols=len(rows[0]))
        for row, values in zip(table.rows, rows, strict=True):
            for cell, value in zip(row.cells, values, strict=True):
                cell.text = value
        heading._p.addprevious(table._tbl)
    doc.save(path)
    sync(lab['client'])
    return path


def supersede(lab, revision=2, **overrides):
    from backend.domain import ConfirmedMatrixStatus
    from backend.infrastructure.storage.repositories import ConfirmedMatrixAuthorityRepository, ProjectMatrixDraftRepository
    from tests.unit.test_confirmed_matrix_authority_repository import _build_confirmed_snapshot

    with lab['factory']() as session:
        repo = ConfirmedMatrixAuthorityRepository(session)
        old = repo.get_active_by_project('P1')
        draft = ProjectMatrixDraftRepository(session).get(old.version.project_matrix_draft_id)
        matrix = _build_confirmed_snapshot(confirmed_matrix_id=f'cmv-{revision}', draft=draft,
                                           status=ConfirmedMatrixStatus.CONFIRMED)
        duration = replace(old.duration_authorities[0], confirmed_duration_authority_id=f'duration-{revision}',
                           confirmed_matrix_id=f'cmv-{revision}', confirmed_group_id=f'cmg-cmv-{revision}-1',
                           confirmed_row_id=f'cmr-cmv-{revision}-1')
        matrix = replace(matrix, version=replace(matrix.version, confirmed_revision=revision),
                         duration_authorities=(duration,),
                         groups=(replace(matrix.groups[0], **overrides), *matrix.groups[1:]))
        repo.supersede_active_and_create_snapshot(previous_active_confirmed_matrix_id=old.version.confirmed_matrix_id,
                                                 snapshot=matrix)
        session.commit()
    return dict(matrix_id=f'cmv-{revision}', group_id=f'cmg-cmv-{revision}-1', row_id=f'cmr-cmv-{revision}-1')


def test_measurement_review_keeps_a_step_linked_only_to_its_own_source(electrical):
    from tests.integration.test_measurement_api import prepare, BASE, review

    _, request = prepare(electrical)
    assert ok(electrical.post(BASE + '/confirm', json=request))['saved'] == 2
    data = review(electrical)
    target, = [t for t in data['targets'] if t['group_id'] == 'cmg-cmv-1-1' and t['step_token'] == '1']
    row, = [r for r in data['rows'] if r['target_id'] == target['id']]
    assert row['metric'] == 'ir' and row['status'] == 'confirmed'
    source, = [s for s in data['sources'] if s['id'] == row['source_id']]
    assert source['sha256']


def test_document_mismatch_does_not_redefine_matrix_identity(lab):
    from backend.application.report_authoring.worksheet_basis import confirmation_issue

    plan = ok(lab['client'].get(PLAN))
    group, step = plan['groups'][0], plan['groups'][0]['rows'][0]
    word = dict(project_id='P1', matrix_id='cmv-1', status='changed', basis='old')
    assert not confirmation_issue(None, plan, group, step, word)
    assert confirmation_issue(None, plan, group, step, dict(word, matrix_id='cmv-2'))
    assert confirmation_issue(None, plan, group, step, dict(word, project_id='P2'))
    assert confirmation_issue(None, plan, group, dict(step, row_id='wrong'), word)
    assert confirmation_issue(None, plan, group, dict(step, token='1(a)'), word)
    assert confirmation_issue(None, plan, dict(group, id='wrong'), step, word)


def test_retest_rounds_remain_step_scoped_in_the_group_record(lab):
    from tests.integration.test_group_management import manage, seven, TESTED, group_command, check

    client = seven(lab)
    ok(client.post(TESTED, json=group_command(client, 0)))
    manage(client, 'request', ['1', '2'], reason='Customer request')
    manage(client, 'cancel', ['1'], reason='Not necessary')
    manage(client, 'request', ['1'], reason='New request')
    manage(client, 'complete', ['1'])
    record = check(client)['management']
    first, cancel, second, complete = record['history']
    assert [event['action'] for event in record['history']] == ['request', 'cancel', 'request', 'complete']
    ids = {s['step_token']: s['retest_id'] for s in first['steps']}
    assert set(ids) == {'1', '2'}
    assert cancel['steps'][0]['retest_id'] == ids['1']
    assert second['steps'][0]['retest_id'] == complete['steps'][0]['retest_id'] != ids['1']
    assert [s['retest_id'] for s in record['pending']] == [ids['2']]
