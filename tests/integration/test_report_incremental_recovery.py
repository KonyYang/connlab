"""Safety boundaries at the real SQLite + DOCX + HTTP publication boundary."""
from docx import Document
import pytest
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.infrastructure.office.report_authoring.live_files import LiveReportFiles
from tests.fixtures.worksheet_execution import seed_checked
from tests.integration.test_measurement_api import electrical
from tests.integration.test_incremental_report_save import (
    BASE, SAVE, PREVIEW, WORD, DRAFTS, RECOVER, _stored, begin,
    configured_profile, confirm, edit, empty, lab, manual, ok, original, render,
    snapshot, submit, sync, _text, _gallery, FILES, group_edit, package,
)


@pytest.mark.parametrize('creating', [False, True])
def test_installed_and_db_interrupted_recovers_exact_receipt_once(lab, render, monkeypatch, creating):
    client = lab['client']
    if creating:
        folder, _ = empty(lab)
        state = begin(client)
        path = folder / state['live']['file_name']
        changes = [_text(client, state, 1, 'Retained purpose.'),
                   group_edit(client, state, [_gallery(0, 'Setup')], FILES[:1])]
        seed_checked(lab, confirm(result='No damage'))
    else:
        path = original(lab)
        state = sync(client)
        changes = [group_edit(client, state, [_gallery(0, 'Setup')], FILES[:1])]
    before = _stored(lab)
    source = path.read_bytes() if path.exists() else None
    editor = snapshot(lab, *changes)
    preview = ok(client.post(PREVIEW, json=editor))
    body = submit(editor, plan_id=preview['plan_id'])
    commit = Session.commit

    def interrupt(session):
        if path.exists() and path.read_bytes() != source:
            raise SQLAlchemyError('B3-B isolated commit interruption')
        return commit(session)

    with monkeypatch.context() as patch:
        patch.setattr(Session, 'commit', interrupt)
        response = client.post(SAVE, json=body)
        assert response.status_code == 409 and 'interrupted' in response.text, response.text
    assert response.json()['detail']['code'] == 'report_receipt_pending'
    assert package(path.read_bytes()) == package(render.docs[-1])
    assert len(Document(path).inline_shapes) == 1 and _stored(lab) == before
    published = path.stat().st_mtime_ns, path.read_bytes()
    if not creating:
        sync(client)
    outcome = ok(client.post(SAVE, json=dict(body, receipt_only=True)))
    assert outcome['replayed'] and outcome['plan']['plan_id'] == preview['plan_id']
    assert ok(client.post(SAVE, json=body))['replayed']
    assert published == (path.stat().st_mtime_ns, path.read_bytes())
    after = _stored(lab)
    assert after.revision == before.revision + 1 and len(after.outputs) == len(before.outputs) + 1
    assert len(after.sources) > len(before.sources)
    if creating:
        assert ok(client.get(RECOVER))['rows'][0]['word_state'] == 'written'
    assert not after.customer_outputs and not after.delivery


def test_changed_signature_or_external_word_invalidates_preview(lab, render):
    client = lab['client']
    path = original(lab)
    initial = path.read_bytes()
    basis = ok(client.get(WORD))['basis']
    seed_checked(lab, confirm(basis=basis))
    body = snapshot(lab)
    view = ok(client.post(PREVIEW, json=body))
    seed_checked(lab, confirm(1, basis=basis, result='No damage'))
    assert client.post(PREVIEW+'/validate', json=dict(body, input_id=view['input_id'])).status_code == 409
    assert client.post(SAVE, json=submit(body, plan_id=view['plan_id'])).status_code == 409
    assert client.post(SAVE, json=submit(body)).status_code == 409
    assert path.read_bytes() == initial
    request = submit(snapshot(lab))
    before = _stored(lab)
    doc = Document(path)
    doc.add_paragraph('User edits in Word')
    doc.save(path)
    external = path.read_bytes()
    assert client.post(SAVE, json=request).status_code == 409
    assert _stored(lab) == before and path.read_bytes() == external


def test_edited_wording_preserves_previous_version_and_cannot_carry_forward_signature(lab):
    client = lab['client']
    folder, _ = empty(lab)
    begin(client)
    seed_checked(lab, confirm(result='No damage'))
    state = ok(client.post(SAVE, json=submit(snapshot(lab))))['state']
    path = folder / state['live']['file_name']
    original = path.read_bytes()
    row = ok(client.get(RECOVER))['rows'][0]
    ok(client.post(DRAFTS, json=edit(1, result='Recheck', basis=row['basis'],
                                   base_result='No damage', base_comment='Pass')))
    before = _stored(lab)
    only = ok(client.post(SAVE, json=submit(snapshot(lab))))
    assert only['plan']['status'] == 'ready' and only['plan']['targets'][0]['body_only']
    assert path.read_bytes() != original and _stored(lab).revision == before.revision + 1
    body = submit(snapshot(lab, _text(client, only['state'], 1, 'Updated purpose.')))
    result = ok(client.post(SAVE, json=body))
    assert result['plan']['status'] == 'ready' and not result['plan']['targets']
    assert 'Updated purpose.' in Document(path)._element.xml
    row = ok(client.get(RECOVER))['rows'][0]
    assert row['result'] == 'Recheck' and not row['decision'] and row['body_written']
    assert ok(client.get(WORD))['groups'][0]['rows'][0][-2:] == ['Recheck', 'Pending']
    assert row['historical_decision']['comment'] == 'Pass'
    assert client.get(state['outputs'][-1]['download_url']).content == original
    assert client.post(SAVE, json=dict(body, chapters=[])).status_code == 409


def test_receipt_only_refuses_a_new_publication(lab):
    folder, _ = empty(lab)
    client = lab['client']
    begin(client)
    body = submit(snapshot(lab))
    before = _stored(lab)
    check = client.post(SAVE, json=dict(body, receipt_only=True))
    assert check.status_code == 409
    assert check.json()['detail']['code'] == 'report_receipt_missing'
    assert _stored(lab) == before and not list(folder.iterdir())


def test_joint_save_does_not_authorize_a_conclusion_review(lab, render):
    folder, _ = empty(lab)
    client = lab['client']
    state = begin(client)
    purpose = _text(client, state, 1, 'Independent purpose.')
    conclusion = _text(client, state, 2, 'This is an internal conclusion.')
    conclusion['request']['review'] = {'scope': [dict(group_id='G1', row_id='R', step_token='1')]}
    body = snapshot(lab, purpose, conclusion)
    preview = ok(client.post(PREVIEW, json=body))
    assert any(e['index'] == 1 and 'separate' in e['reason'] for e in preview['excluded'])
    receipt = ok(client.post(SAVE, json=submit(body, plan_id=preview['plan_id'])))
    xml = Document(folder / receipt['state']['live']['file_name'])._element.xml
    assert 'Independent purpose.' in xml and 'This is an internal conclusion.' not in xml
    assert 'conclusion_review' not in _stored(lab).outputs[-1]['evidence']


def test_failed_file_save_never_commits_and_retry_checks_latest_version(lab, monkeypatch):
    client = lab['client']
    path = original(lab)
    seed_checked(lab, confirm(basis=ok(client.get(WORD))['basis']))
    request = submit(snapshot(lab))
    other = submit(snapshot(lab))
    before = path.read_bytes(), _stored(lab)
    def fail(*args, **kwargs):
        raise PermissionError('Office lock')
    with monkeypatch.context() as patch:
        patch.setattr(LiveReportFiles, 'publish', fail)
        assert client.post(SAVE, json=request).status_code in (409, 503)
    assert before == (path.read_bytes(), _stored(lab))
    assert not ok(client.post(SAVE, json=request))['replayed']
    assert client.post(SAVE, json=other).status_code == 409
    assert ok(client.get(RECOVER))['rows'][0]['word_state'] == 'written'


@pytest.mark.parametrize('reason', ['issued', 'submitted'])
def test_delivery_protection_blocks_incremental_publication(lab, reason):
    path = original(lab)
    client = lab['client']
    seed_checked(lab, confirm(basis=ok(client.get(WORD))['basis']))
    from dataclasses import replace
    from backend.application.public_folder_workflow_service import PublicFolderWorkflowState
    from backend.infrastructure.storage.repositories.public_folder_workflow import PublicFolderWorkflowRepository
    from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
    from tests.integration.test_report_preview_api import request
    with lab['factory']() as session:
        if reason == 'issued':
            repo = ReportAuthoringRepository(session)
            previous = repo.get('P1')
            entry = dict(status='completed', scope={'kind': 'final'}, formal_release=True)
            stored = repo.save_durable(replace(previous, delivery=entry), previous.revision)
            repo.save_durable(replace(stored, delivery=None), stored.revision)
        else:
            PublicFolderWorkflowRepository(session).save_state(PublicFolderWorkflowState(
                project_id='P1', submitted_at='2026-12-03T10:00:00+00:00'))
            session.commit()
    assert ok(client.get(BASE))['live']['protected']
    before = path.read_bytes(), _stored(lab)
    assert client.post(SAVE, json=submit(request(lab, 'save'))).status_code == 409
    assert before == (path.read_bytes(), _stored(lab))


def test_replaced_llcr_source_expires_preview_and_leaves_unrelated_purpose_writable(electrical, lab, render):
    from tests.integration.test_measurement_stage_notes import BASE as IMPORT, _plan, prepare, readings, revised, upload
    folder, _ = empty(lab)
    _plan(lab, delta=True)
    _, sign = prepare(electrical, readings(delta=True))
    assert ok(electrical.post(IMPORT + '/confirm', json=sign))['saved'] == 2
    state = begin(electrical)
    purpose = _text(electrical, state, 1, 'Independent purpose.')
    body = snapshot(lab, purpose)
    view = ok(electrical.post(PREVIEW, json=body))
    assert [m['status'] for m in view['measurements']] == ['confirmed', 'confirmed']
    upload(electrical, ('readings.xlsx', revised('Initial LLCR test aborted', delta=True)))
    assert electrical.post(SAVE, json=submit(body, plan_id=view['plan_id'])).status_code == 409
    refreshed = snapshot(lab, purpose)
    current = ok(electrical.post(PREVIEW, json=refreshed))
    assert [m['status'] for m in current['measurements']] == ['review', 'review']
    result = ok(electrical.post(SAVE, json=submit(refreshed, plan_id=current['plan_id'])))
    assert not result['plan']['targets'] and result['plan']['status'] == 'ready'
    assert {r['status'] for r in result['plan']['body_review']} == {'measurement_review'}
    path = folder / result['state']['live']['file_name']
    assert 'Independent purpose.' in Document(path)._element.xml
    assert package(path.read_bytes()) == package(render.docs[-1])


def test_local_delivery_is_not_a_formal_release_and_a_prior_save_cannot_replay(lab, monkeypatch):
    from tests.integration.test_live_report_delivery import delivery, live_pair
    state, path, _ = live_pair(lab, monkeypatch)
    client = lab['client']
    preview = ok(client.get(BASE + '/delivery'))
    ok(client.post(BASE + '/delivery/save', json=delivery.save_request(state, preview)))
    assert not sync(client)['live']['issued']
    before = path.read_bytes(), _stored(lab)
    from tests.integration.test_report_preview_api import request
    old = request(lab, 'save', expected_revision=state['revision'])
    assert client.post(SAVE, json=submit(old)).status_code == 409
    assert before == (path.read_bytes(), _stored(lab))


def test_readback_interruption_after_install_requires_receipt_check(lab, monkeypatch):
    client = lab['client']
    path = original(lab)
    ok(client.post(DRAFTS, json=edit(result='20N~50N', comment='Fail', observation='',
                                     basis=ok(client.get(WORD))['basis'])))
    request = submit(snapshot(lab))
    publish = LiveReportFiles.publish

    def interrupt(self, *args, **kwargs):
        publish(self, *args, **kwargs)
        raise ValueError('Interrupted after replacing the file.')

    with monkeypatch.context() as patch:
        patch.setattr(LiveReportFiles, 'publish', interrupt)
        response = client.post(SAVE, json=request)
        assert response.status_code == 409, response.text
        assert response.json()['detail']['code'] == 'report_receipt_pending'
    installed = path.read_bytes(), path.stat().st_mtime_ns
    checked = ok(client.post(SAVE, json=dict(request, receipt_only=True)))
    assert checked['replayed'] and (path.read_bytes(), path.stat().st_mtime_ns) == installed
