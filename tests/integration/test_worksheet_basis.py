"""Independent reads of the active step must never manufacture a new decision."""
from dataclasses import replace

import pytest
from docx import Document

from tests.integration.test_measurement_api import electrical
from tests.integration.test_worksheet_adoption import original, command, adopt, WORD
from tests.integration.test_worksheet_drafts import CONFIRM, DRAFTS, confirm, configured_profile, edit
from tests.integration.test_results_worksheet import PLAN, _source, _stored, lab, official_report
from tests.integration.test_live_report import ok, sync


def basis(client, **kwargs):
    target = dict(matrix_id='cmv-1', group_id='cmg-cmv-1-1', row_id='cmr-cmv-1-1', step_token='1')
    return client.get(PLAN + '/basis', params=target | kwargs)


def test_missing_prior_basis_is_not_blank_or_unchanged(lab):
    client = lab['client']
    before = _stored(lab)
    response = basis(client)
    data = ok(response)
    assert response.headers['cache-control'] == 'no-store'
    assert data['matrix']['method'] == 'M1' and data['matrix']['condition'] == 'C1'
    assert data['word'] is None and not data['prior'] and not data['history']
    assert data['matrix_id'] == 'cmv-1' and data['revision'] == 1
    for case in (dict(group_id='wrong'), dict(step_token='1(a)'), dict(row_id='other'), dict(matrix_id='old')):
        assert basis(client, **case).status_code == 409
    assert _stored(lab) == before


def test_confirmation_history_is_read_only_and_distinct_from_the_latest_text(lab, configured_profile):
    client = lab['client']
    signed = ok(client.post(CONFIRM, json=confirm()))
    ok(client.post(DRAFTS, json=edit(1, result='Crack observed', comment='Fail')))
    before = _stored(lab)
    data = ok(basis(client))
    assert data['history']['version'] == 1
    assert data['history']['decision'] == signed['decision']
    assert data['history']['result'] == signed['result']
    assert data['history']['scope']['method'] == 'M1'
    assert data['draft_version'] == 2 and not data['continued']
    assert _stored(lab) == before


def test_external_word_does_not_become_verified_by_comparison(lab):
    client = lab['client']
    path, _ = official_report(lab)
    path.write_bytes(_source('Unchanged'))
    sync(client)
    path.write_bytes(_source('Manual change'))
    before = _stored(lab)
    data = ok(basis(client))
    assert data['status'] == 'changed' and data['word']['result'] == 'Manual change after test'
    assert data['prior']['values']['result'] == 'Unchanged after test'
    assert not data['continued'] and 'outside ConnLab' in data['issue']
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


@pytest.mark.parametrize('cols, i, j, new, field, previous', [
    (4, 1, 2, 'C1 · 10x', 'condition', 'C1'), (4, 1, 1, '', 'method', 'M1'),
    (2, 2, 1, '4', 'samples', '5'),
])
def test_differences_are_local_and_show_real_method_row(lab, cols, i, j, new, field, previous):
    client = lab['client']
    path = with_scope(lab)
    ok(client.post(CONFIRM, json=confirm(basis=ok(client.get(WORD))['basis'], result='No damage')))
    assert ok(adopt(client, command(client)))['written'] == 1
    baseline = ok(basis(client))
    assert not baseline['issue'], baseline
    doc = Document(path)
    next(t for t in doc.tables if len(t.columns) == cols).cell(i, j).text = new
    doc.save(path)
    sync(client)
    before = path.read_bytes()
    data = ok(basis(client))
    assert data['issue'] and data['word'][field] == new
    assert data['prior']['values'][field] == previous
    assert data['word']['result'] == data['prior']['values']['result'] == 'No damage'
    assert data['word']['comment'] == 'Pass'
    assert (data['word']['method_table'], data['word']['method_row']) == (1, 2)
    assert path.read_bytes() == before


def test_confirmed_scope_remains_traceable_but_does_not_create_a_second_signature(lab):
    client = lab['client']
    path = with_scope(lab)
    ok(client.post(CONFIRM, json=confirm(basis=ok(client.get(WORD))['basis'], result='No damage')))
    assert ok(adopt(client, command(client)))['written'] == 1
    before = path.read_bytes()
    data = ok(basis(client, **supersede(lab)))
    assert data['history']['matrix_id'] == 'cmv-1'
    assert data['continued'] and not data['draft_version'], data
    data = ok(basis(client, **supersede(lab, 3, sample_note='Use specimens B1–B5')))
    assert not data['continued'] and not data['previous']['stable']
    data = ok(basis(client, **supersede(lab, 4)))
    assert not data['continued']
    assert path.read_bytes() == before


def test_only_relevant_professional_source_is_returned(electrical):
    from tests.integration.test_measurement_api import prepare, BASE

    _, request = prepare(electrical)
    assert ok(electrical.post(BASE + '/confirm', json=request))['saved'] == 2
    data = ok(basis(electrical))
    assert len(data['measurements']) == 1 and data['measurements'][0]['metric'] == 'ir'
    assert data['measurements'][0]['source_sha256']


def test_document_mismatch_does_not_redefine_matrix_identity(lab):
    from backend.application.report_authoring.worksheet_basis import basis_differences, confirmation_issue

    plan = ok(lab['client'].get(PLAN))
    group, step = plan['groups'][0], plan['groups'][0]['rows'][0]
    word = dict(project_id='P1', matrix_id='cmv-1', status='changed', basis='old')
    assert basis_differences(group, step, word)
    assert not confirmation_issue(None, plan, group, step, word)
    assert confirmation_issue(None, plan, group, step, dict(word, matrix_id='cmv-2'))
    assert confirmation_issue(None, plan, group, step, dict(word, project_id='P2'))


def test_rounds_belong_to_the_requested_step_in_recorded_sequence(lab):
    from tests.integration.test_group_management import manage, seven, TESTED, group_command

    client = seven(lab)
    ok(client.post(TESTED, json=group_command(client, 0)))
    manage(client, 'request', ['1', '2'], reason='Customer request')
    first = ok(basis(client))['rounds']
    assert len(first) == 1 and first[0]['state'] == 'request'
    manage(client, 'cancel', ['1'], reason='Not necessary')
    manage(client, 'request', ['1'], reason='New request')
    manage(client, 'complete', ['1'])
    result = ok(basis(client))['rounds']
    assert [r['state'] for r in result] == ['cancel', 'complete']
    assert result[0]['id'] == first[0]['id'] != result[1]['id']
    other = ok(basis(client, step_token='2'))['rounds']
    assert len(other) == 1 and other[0]['state'] == 'request'
    assert not ok(basis(client, step_token='3'))['rounds']
