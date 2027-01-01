"""A verified publication may outlive its SQLite transaction. Never infer ownership from text."""
from contextlib import contextmanager

import pytest
from docx import Document
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.infrastructure.office.report_authoring.live_files import LiveReportFiles
from tests.fixtures.worksheet_execution import seed_checked
from tests.integration.test_worksheet_adoption import (
    RECOVER, WORD, _stored, action, adopt, begin, command, configured_profile,
    confirm, empty, lab, ok, original, sync,
)


@contextmanager
def interrupted(monkeypatch, path):
    initial = path.read_bytes() if path.exists() else None
    commit = Session.commit

    def fail(session):
        if path.is_file() and path.read_bytes() != initial:
            raise SQLAlchemyError('Forced SQLite failure after publication')
        return commit(session)

    with monkeypatch.context() as patch:
        patch.setattr(Session, 'commit', fail)
        yield
    assert path.exists() and path.read_bytes() != initial


def _no_rewrite(*args, **kwargs):
    pytest.fail('A published worksheet only needs its original receipt.')


@pytest.mark.parametrize('retry', ['sync', 'same request'])
def test_update_recovers_only_the_original_receipt(lab, monkeypatch, retry):
    client = lab['client']
    signed = seed_checked(lab, confirm(result='No damage'))
    path = original(lab)
    state = _stored(lab)
    request = command(client)
    with interrupted(monkeypatch, path):
        assert adopt(client, request).status_code == 409
    assert _stored(lab) == state
    published = path.read_bytes()
    monkeypatch.setattr(LiveReportFiles, 'publish', _no_rewrite)
    if retry == 'sync':
        sync(client)
    assert ok(adopt(client, request))['saved'] == 0
    sync(client)
    saved = _stored(lab)
    assert saved.revision == state.revision + 1 and saved.outputs[-1]['operation'] == 'worksheet_update'
    assert saved.outputs[-1]['evidence']['worksheet_request'] == request['request_id']
    assert path.read_bytes() == published
    row = ok(client.get(RECOVER))['rows'][0]
    assert row['word_state'] == 'written' and row['decision'] is None and row['historical_decision']['outcome'] == signed['decision']['outcome'] and row['version'] == 1
    assert ok(client.get(WORD))['groups'][0]['rows'][0][-2:] == ['No damage', 'Pass']


@pytest.mark.parametrize('retry', ['sync', 'create'])
def test_first_creation_never_replaces_published_rows_with_empty_template(lab, monkeypatch, retry):
    client = lab['client']
    folder, _ = empty(lab)
    state = begin(client)
    path = folder / state['live']['file_name']
    seed_checked(lab, confirm(result='No damage'))
    ticket = ok(client.get(RECOVER))['adoption']['worksheet_review']
    with interrupted(monkeypatch, path):
        assert action(client, state, 'create', worksheet_review=ticket).status_code == 409
    published = path.read_bytes()
    monkeypatch.setattr(LiveReportFiles, 'publish', _no_rewrite)
    if retry == 'create':
        ok(action(client, state, 'create', worksheet_review=ticket))
    recovered = sync(client)
    assert recovered['live']['status'] == 'current' and recovered['revision'] == state['revision'] + 1
    assert path.read_bytes() == published
    assert ok(client.get(WORD))['groups'][0]['rows'][0][-2:] == ['No damage', 'Pass']
    assert ok(client.get(RECOVER))['adoption']['written'] == 1


@pytest.mark.parametrize('change', ['same text', 'exact file copy'])
def test_external_replacement_after_interruption_is_not_a_publication_receipt(lab, monkeypatch, change):
    client = lab['client']
    seed_checked(lab, confirm(result='No damage'))
    path = original(lab)
    request = command(client)
    with interrupted(monkeypatch, path):
        assert adopt(client, request).status_code == 409
    if change == 'exact file copy':
        other = path.with_name('manual.docx')
        other.write_bytes(path.read_bytes())
        other.replace(path)
    else:
        doc = Document(path)
        doc.add_paragraph('Manual purpose change')
        doc.save(path)
    manual = path.read_bytes()
    sync(client)
    assert _stored(lab).outputs[-1]['operation'] == 'external_edit'
    row = ok(client.get(RECOVER))['rows'][0]
    assert row['word_state'] == 'conflict' and row['decision'] is None
    assert path.read_bytes() == manual


def test_second_commit_interruption_keeps_receipt_and_history_retryable(lab, monkeypatch):
    from tests.integration.test_live_report import LIVE
    client = lab['client']
    seed_checked(lab, confirm(result='No damage'))
    path = original(lab)
    state = _stored(lab)
    request = command(client)
    with interrupted(monkeypatch, path):
        assert adopt(client, request).status_code == 409
        published = path.read_bytes()
        assert client.post(LIVE + '/sync', json={}).status_code == 409
    assert _stored(lab) == state
    monkeypatch.setattr(LiveReportFiles, 'publish', _no_rewrite)
    sync(client)
    assert ok(adopt(client, request))['written'] == 1
    assert path.read_bytes() == published and _stored(lab).revision == state.revision + 1


def test_staged_but_not_installed_candidate_is_not_a_receipt(lab, monkeypatch):
    from backend.infrastructure.office.report_authoring import live_files
    client = lab['client']
    seed_checked(lab, confirm(result='No damage'))
    path = original(lab)
    state = _stored(lab)
    request = command(client)
    staged = []

    def fail(_path, _stage, _reviewed, content, *_args, **_kwargs):
        staged.append(content)
        raise PermissionError('simulated access conflict before install')

    with monkeypatch.context() as patch:
        patch.setattr(live_files, '_replace', fail)
        assert adopt(client, request).status_code == 409
    assert _stored(lab) == state
    # Even the retained package must not be treated as a successful publication.
    path.write_bytes(staged[0])
    sync(client)
    assert _stored(lab).outputs[-1]['operation'] == 'external_edit'
    assert ok(client.get(RECOVER))['rows'][0]['word_state'] == 'conflict'
