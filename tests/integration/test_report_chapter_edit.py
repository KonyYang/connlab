from dataclasses import replace
from io import BytesIO

from docx import Document
from fastapi import HTTPException
import pytest

from backend.api.dependencies import get_report_authoring_service
from backend.api.routes_report_chapters import ChapterWrite, read_chapters, write_chapter
from tests.integration.test_internal_report_generation_api import lab


@pytest.mark.parametrize('segmented_requestor', [False, True])
def test_header_titles_and_requestors_belong_to_current_word(lab, monkeypatch, segmented_requestor):
    from backend.infrastructure.office.report_authoring.word_headers import WordHeaders
    from backend.infrastructure.storage.repositories import ProjectBasicInformationRepository
    from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
    from tests.integration.test_internal_report_generation_api import official_report
    from tests.integration.test_live_report import BASE, ok, sync
    from tests.unit.report_authoring.test_word_headers import form

    path, _ = official_report(lab)
    original = Document()
    section = original.sections[0]
    section.different_first_page_header_footer = True
    section.footer.paragraphs[0].text = 'E-3707'
    section.header.paragraphs[0].text = 'DL-2026-05-001 Rev.B'
    table = form(section.first_page_header, 'DL-2026-05-001 Rev.B')
    if segmented_requestor:
        table.cell(3, 0).add_paragraph('Additional historical contact')
    original.add_paragraph('1. PURPOSE')
    original.add_paragraph('Retain this body.')
    original.save(path)
    original_bytes = path.read_bytes()
    client = lab['client']
    state = sync(client)
    assert state['live']['status'] == 'current'

    def current(state):
        url = BASE + f"/outputs/{state['outputs'][-1]['output_id']}/chapters"
        chapter = ok(client.get(url, params={'expected_revision': state['revision']}))['chapters'][0]
        return url, chapter, chapter['header']

    def confirm(version, name, email, leader=''):
        old = lab['basic']
        with lab['factory']() as session:
            ProjectBasicInformationRepository(session).create_confirmed(replace(
                old, record_id=f'basic-{version}', version=version, values={
                    **old.values, 'product_description': name, 'requestor_email': email,
                    'project_leader': leader,
                }))
            session.commit()

    url, chapter, before = current(state)
    assert before['basic_confirmed']
    assert before['schedule'] == {'start': '2026-06-01', 'end': '2026-06-10', 'report_date': '2026-06-12'}
    assert before['project']['report_number'] == 'DL-2026-05-001'
    title = next(b for b in chapter['blocks'] if b['field_key'] == 'title')
    requestor = next(b for b in chapter['blocks'] if b['field_key'] == 'requestor')
    permitted = {'title': title['id']}
    if not segmented_requestor:
        permitted['requestor'] = requestor['id']
    assert before['editable_word_fields'] == permitted
    assert ('requestor' in before['needs_word_review']) == segmented_requestor
    first = {'chapter_id': chapter['id'], 'expected_revision': state['revision']}
    confirm(2, 'Corrected Connector', 'confirmed@example.test')
    _, refreshed, after = current(state)
    assert after['project'] == {'report_number': 'DL-2026-05-001',
                                'title': 'Corrected Connector Qualification Testing',
                                'requestor': 'confirmed@example.test'}
    assert after['source_sha256'] == before['source_sha256']
    assert not after['pending'] and path.read_bytes() == original_bytes
    assert not after['word_values'] and refreshed['blocks'] == chapter['blocks']
    update = dict(first, header_source_sha256=before['source_sha256'])
    edits = [{'id': title['id'], 'text': 'Customer qualification · recorded title'}]
    assert client.post(url, json=dict(first, edits=edits)).status_code == 409
    assert client.post(url, json=dict(update, header_source_sha256='0' * 64, edits=edits)).status_code == 409
    number = next(b for b in chapter['blocks'] if b['field_key'] == 'report_number')
    assert client.post(url, json=dict(update, edits=[{'id': number['id'], 'text': 'DL-2026-05-001 Rev.C'}])).status_code == 422
    assert client.post(url, json=dict(update, edits=[{'id': title['id'], 'text': 'Title\nsecond line'}])).status_code == 422
    requestor_edit = {'id': requestor['id'], 'text': 'Current requestor'}
    if segmented_requestor:
        assert client.post(url, json=dict(update, edits=[requestor_edit])).status_code == 422
    else:
        edits.append(requestor_edit)

    apply = WordHeaders.apply

    def update_defaults_during_edit(*args, **kwargs):
        result = apply(*args, **kwargs)
        confirm(3, 'Corrected Connector', 'confirmed@example.test', leader='Project Leader')
        return result
    persist = ReportAuthoringRepository.save_with_file

    def update_defaults_just_before_commit(*args, **kwargs):
        confirm(4, 'New product description', 'new@example.test', leader='New Project Leader')
        return persist(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(WordHeaders, 'apply', update_defaults_during_edit)
        patch.setattr(ReportAuthoringRepository, 'save_with_file', update_defaults_just_before_commit)
        written = ok(client.post(url, json=dict(update, edits=edits)))
    _, saved_header, saved = current(written)
    assert not saved['pending']
    assert saved['source_sha256'] == before['source_sha256']
    assert saved['project']['requestor'] == 'new@example.test'
    assert saved['project']['title'] == 'New product description Qualification Testing'
    assert ('requestor' in saved['needs_word_review']) == segmented_requestor
    word = Document(path)
    values = word.sections[0].first_page_header.tables[0]
    assert [values.cell(1, i).text for i in range(4)] == ['DL-2026-05-001 Rev.B', '01/Dec/2026', '27–30 Nov', 'Engineer']
    assert [values.cell(3, i).text for i in range(4)] == [
        'Requester\nAdditional historical contact' if segmented_requestor else 'Current requestor',
        'Customer qualification · recorded title', 'Engineer', 'Manager']
    assert word.paragraphs[1].text == 'Retain this body.'
    assert word.sections[0].header.paragraphs[0].text == 'DL-2026-05-001 Rev.B'
    assert saved_header['number'] == 0


def test_header_round_trips_three_test_periods_and_verbatim_tester_text(lab):
    from tests.integration.test_internal_report_generation_api import official_report
    from tests.integration.test_live_report import BASE, ok, sync
    from tests.unit.report_authoring.test_word_headers import form

    path, _ = official_report(lab)
    word = Document()
    section = word.sections[0]
    section.different_first_page_header_footer = True
    section.footer.paragraphs[0].text = 'E-3707'
    form(section.first_page_header, 'DL-2026-05-001 Rev.B')
    word.add_paragraph('1. PURPOSE')
    word.add_paragraph('Retain this body.')
    word.save(path)

    periods = ('04/Nov/2026 to 06/Nov/2026\n'
               '11/Nov/2026 to 14/Nov/2026\n'
               '23/Nov/2026 to 23/Nov/2026')
    testers = '  Alex;  Pat / Alex\n张 三\tQA  '
    client = lab['client']
    state = sync(client)
    assert state['live']['status'] == 'current'

    def header(state):
        url = BASE + f"/outputs/{state['outputs'][-1]['output_id']}/chapters"
        chapter = ok(client.get(url, params={'expected_revision': state['revision']}))['chapters'][0]
        fields = {block['field_key']: block for block in chapter['blocks']}
        return url, chapter, fields

    url, chapter, fields = header(state)
    ok(client.post(url, json={'chapter_id': chapter['id'], 'expected_revision': state['revision'],
        'header_source_sha256': chapter['header']['source_sha256'], 'edits': [
            {'id': fields['dates_tested']['id'], 'text': periods},
            {'id': fields['tested_by']['id'], 'text': testers},
        ]}))

    _, _, reopened = header(sync(client))
    assert reopened['dates_tested']['text'] == periods
    assert reopened['tested_by']['text'] == testers
    assert reopened['prepared_title']['text'] == 'Lab Test Engineer'
    persisted = Document(path)
    values = persisted.sections[0].first_page_header.tables[0]
    assert [values.cell(1, i).text for i in range(4)] == [
        'DL-2026-05-001 Rev.B', '01/Dec/2026', periods, testers]
    assert [values.cell(3, i).text for i in range(4)] == [
        'Requester', 'Qualification', 'Engineer', 'Manager']
    assert persisted.paragraphs[1].text == 'Retain this body.'


@pytest.mark.parametrize('selected_title', [None, 'Lab Test Engineer'])
def test_header_saves_suggested_or_selected_prepared_title(lab, selected_title):
    from backend.application.local_identity_service import LocalProfileService
    from backend.infrastructure.storage.local_identity_store import LocalProfileStore
    from tests.integration.test_internal_report_generation_api import official_report
    from tests.integration.test_live_report import BASE, ok, sync
    from tests.unit.report_authoring.test_word_headers import form

    path, _ = official_report(lab)
    word = Document()
    section = word.sections[0]
    section.different_first_page_header_footer = True
    section.footer.paragraphs[0].text = 'E-3707'
    table = form(section.first_page_header, 'DL-2026-05-001 Rev.B')
    table.cell(3, 2)._tc.xpath('./w:sdt/w:sdtContent/w:p/w:r/w:t')[0].text = '[To be confirmed]'
    word.add_paragraph('1. PURPOSE')
    word.add_paragraph('Retain this body.')
    word.save(path)

    client = lab['client']
    state = sync(client)
    url = BASE + f"/outputs/{state['outputs'][-1]['output_id']}/chapters"
    original = path.read_bytes()
    chapter = ok(client.get(url, params={'expected_revision': state['revision']}))['chapters'][0]
    title = next(block for block in chapter['blocks'] if block['field_key'] == 'prepared_title')
    assert chapter['header']['word_values'][title['id']] == 'Lab Test Engineer'
    assert chapter['header']['pending']
    assert path.read_bytes() == original

    LocalProfileService(LocalProfileStore(lab['settings'].data_dir / 'local_profile.sqlite3')).save(
        'Local Engineer', 'Lab Test Technician')
    edits = [{'id': title['id'], 'text': selected_title}] if selected_title else []
    payload = {'chapter_id': chapter['id'], 'expected_revision': state['revision'],
               'header_source_sha256': chapter['header']['source_sha256'], 'edits': edits}
    assert client.post(url, json=payload).status_code == 409
    assert path.read_bytes() == original
    fresh = ok(client.get(url, params={'expected_revision': state['revision']}))['chapters'][0]
    assert fresh['header']['word_values'][title['id']] == 'Lab Test Technician'
    payload['header_source_sha256'] = fresh['header']['source_sha256']
    ok(client.post(url, json=payload))
    saved = Document(path).sections[0].first_page_header.tables[0]
    assert saved.cell(3, 2)._tc.xpath('./w:sdt/w:sdtContent/w:p/w:r/w:t')[0].text == (selected_title or 'Lab Test Technician')


def test_header_blocks_unlinked_report_number_aliases_without_locking_prose(lab):
    from tests.integration.test_internal_report_generation_api import official_report
    from tests.integration.test_live_report import BASE, ok, sync

    path, _ = official_report(lab)
    word = Document()
    section = word.sections[0]
    section.footer.paragraphs[0].text = 'E-3707'
    number = 'Report No. DL-2026-05-001 Rev.B'
    placeholder = 'WW-XXXX-YY-ZZZ'
    page_number = 'DL-2026-05-001 Rev.B | Page 2'
    notes = 'Retained review of DL-2026-05-001 Rev.B'
    native = section.header
    native.paragraphs[0].text = number
    native.add_paragraph(placeholder)
    native.add_paragraph(page_number)
    native.add_paragraph(notes)
    word.save(path)

    client = lab['client']
    state = sync(client)
    assert state['live']['status'] == 'current'
    url = BASE + f"/outputs/{state['outputs'][-1]['output_id']}/chapters"
    chapter = ok(client.get(url, params={'expected_revision': state['revision']}))['chapters'][0]
    fields = {block['text']: block for block in chapter['blocks']}
    body = {'chapter_id': chapter['id'], 'expected_revision': state['revision'],
            'header_source_sha256': chapter['header']['source_sha256']}

    for value in (number, placeholder, page_number):
        assert not fields[value]['editable']
        result = client.post(url, json={**body, 'edits': [
            {'id': fields[value]['id'], 'text': 'Report No. DL-2026-05-001 Rev.C'}]})
        assert result.status_code == 422, result.text
    assert fields[notes]['editable']
    revised = 'Updated review notes'
    ok(client.post(url, json={**body, 'edits': [{'id': fields[notes]['id'], 'text': revised}]}))
    assert [p.text for p in Document(path).sections[0].header.paragraphs] == [
        number, placeholder, page_number, revised]


def test_header_update_keeps_reviewed_steps_and_requires_a_matching_customer_copy(lab, monkeypatch):
    from zipfile import ZipFile
    from docx.shared import Inches
    from tests.integration import test_report_batch_assembly_api as batches
    from tests.integration.test_report_authoring_api import BASE
    from tests.integration.test_report_delivery_api import ready_pair

    original_upload = batches.upload

    def with_first_page(lab, **values):
        if values.get('role', 'original') == 'original':
            doc = Document(BytesIO(values['content']))
            section = doc.sections[0]
            section.different_first_page_header_footer = True
            table = section.first_page_header.add_table(rows=2, cols=2, width=Inches(6))
            for column, (label, value) in enumerate((
                ('REPORT NO.', 'DL-2026-05-001'), ('DATE OF REPORT', '01/Dec/2026')
            )):
                table.cell(0, column).text = label
                table.cell(1, column).text = value
            stream = BytesIO()
            doc.save(stream)
            values['content'] = stream.getvalue()
        return original_upload(lab, **values)

    monkeypatch.setattr(batches, 'upload', with_first_page)
    state, _, _ = ready_pair(lab, monkeypatch)
    client = lab['client']
    prior = state['outputs'][-1]
    url = BASE + f"/outputs/{prior['output_id']}/chapters"
    before = client.get(prior['download_url']).content
    coverage = client.get(BASE + '/coverage').json()
    assert coverage['complete']
    directory = client.get(url, params={'expected_revision': state['revision']})
    assert directory.status_code == 200, directory.text
    header = directory.json()['chapters'][0]
    assert header['number'] == 0
    number = next(b for b in header['blocks'] if b['field_key'] == 'report_number')
    request = {'chapter_id': header['id'], 'expected_revision': state['revision'],
               'edits': [{'id': number['id'], 'text': 'DL-2026-05-001 Rev.B'}]}
    written = client.post(url, json=request)
    assert written.status_code == 200, written.text
    current = written.json()
    assert len(current['outputs']) == len(state['outputs']) + 1
    assert current['applied_result_ids'] == state['applied_result_ids']
    assert client.get(BASE + '/coverage').json()['rows'] == coverage['rows']
    assert client.post(url, json=request).status_code == 409
    output = current['outputs'][-1]
    new_url = BASE + f"/outputs/{output['output_id']}/chapters"
    refreshed = client.get(new_url, params={'expected_revision': current['revision']}).json()['chapters'][0]
    saved_number = next(b for b in refreshed['blocks'] if b['field_key'] == 'report_number')
    same = client.post(new_url, json={'chapter_id': refreshed['id'], 'expected_revision': current['revision'],
        'edits': [{'id': saved_number['id'], 'text': saved_number['text']}]})
    assert same.status_code == 200, same.text
    assert same.json()['revision'] == current['revision']
    assert output['parent_output_id'] == prior['output_id']
    assert current['customer_outputs'][-1]['parent_output_id'] == prior['output_id']
    status = client.get(BASE + '/delivery').json()
    assert not status['can_save']
    assert any(issue['code'] in {'customer_parent_changed','customer_copy_required'} for issue in status['issues'])
    assert before == client.get(prior['download_url']).content
    after = client.get(output['download_url']).content
    with ZipFile(BytesIO(before)) as old, ZipFile(BytesIO(after)) as new:
        assert set(old.namelist()) == set(new.namelist())
        changed = {n for n in old.namelist() if old.read(n) != new.read(n)}
        assert len(changed) == 2 and all(n.startswith('word/header') for n in changed)
    word = Document(BytesIO(after))
    assert word.sections[0].first_page_header.tables[0].cell(1, 0).text == 'DL-2026-05-001 Rev.B'
    assert word.sections[0].header.paragraphs[0].text == 'DL-2026-05-001 Rev.B'


def test_release_confirmation_checks_the_current_word_without_rewriting_it(lab):
    from tests.integration.test_qualification_wording import (
        action, chapter_url, chapters, ok, qualification, replace_body, sync,
    )
    client = lab['client']
    state = qualification(lab)
    original = chapters(client, state)[2]
    sentence = original['blocks'][0]['text']
    scope = original['wording']['scope']

    def confirm(state, **options):
        data = dict(expected_revision=state['revision'], chapter_id=chapters(client, state)[2]['id'],
                    edits=[], review=dict(scope=scope, source_ids=[], note='', **options))
        return client.post(chapter_url(state), json=data)

    # A manually written draft can be saved, but a conflicting revision can't be attested.
    state = ok(replace_body(client, state, 2, sentence.replace('Rev. B', 'Rev. C')))
    denied = confirm(state)
    assert denied.status_code == 422 and 'specification' in denied.text
    state = ok(replace_body(client, state, 2, sentence))
    state = ok(action(client, state, 'create'))
    output = state['outputs'][-1]
    content = client.get(output['download_url']).content
    interim = ok(confirm(state, details={'kind':'interim', 'cutoff_date':'2026-12-01'}))
    assert chapters(client, interim)[2]['review']['details']['kind'] == 'interim'
    final = ok(confirm(interim))
    assert 'details' not in chapters(client, final)[2]['review']
    assert ok(confirm(final))['revision'] == final['revision']
    reopened = sync(client)
    assert chapters(client, reopened)[2]['review']['status'] == 'current'
    assert reopened['outputs'][-1]['output_id'] == output['output_id']
    assert client.get(output['download_url']).content == content
    purpose = ok(replace_body(client, reopened, 1, 'Manual purpose only.'))
    conclusion = chapters(client, purpose)[2]
    assert conclusion['blocks'][0]['text'] == sentence
    assert conclusion['review']['status'] == 'current'


def test_incomplete_results_allow_early_draft_but_not_a_pass_confirmation(lab):
    from tests.integration.test_qualification_wording import (
        chapter_url, chapters, ok, qualification, replace_body, apply_selected_results,
    )
    client = lab['client']
    state = qualification(lab, adopt=False)
    manual = 'The samples successfully completed the tested items and met the specified requirements.'
    saved = ok(replace_body(client, state, 2, manual))
    chapter = chapters(client, saved)[2]
    assert chapter['blocks'][0]['text'] == manual and chapter['review']['status'] == 'unreviewed'
    denied = client.post(chapter_url(saved), json={
        'expected_revision': saved['revision'], 'chapter_id': chapter['id'], 'edits': [],
        'review': {'scope':chapter['wording']['scope'], 'source_ids':[saved['results'][0]['source_id']],
                   'note':'These results are not yet adopted in Section 6.'}})
    assert denied.status_code == 422 and 'unresolved' in denied.text
    adopted = apply_selected_results(lab, saved, [r['result_id'] for r in saved['results']])
    updated = chapters(client, adopted)[2]
    assert updated['blocks'][0]['text'] == manual and updated['review']['status'] == 'unreviewed'


def test_reviewed_conclusion_edit_requires_reconfirmation_before_delivery(lab, monkeypatch):
    from tests.integration import test_report_batch_assembly_api as batches
    from tests.integration.test_report_authoring_api import BASE
    from tests.integration.test_report_delivery_api import ready_pair, checked_pair
    from tests.integration.test_qualification_wording import setup_resistance_steps

    # This case reviews the actual CR readings assembled by ready_pair.
    with lab['factory']() as session:
        setup_resistance_steps(session)
        session.commit()
    upload = batches.upload

    def with_conclusion(lab, **values):
        if values.get('role', 'original') == 'original':
            src = Document(BytesIO(values['content']))
            src.paragraphs[0].insert_paragraph_before('2. CONCLUSIONS')
            src.paragraphs[2].insert_paragraph_before('6. TEST RESULTS')
            buffer = BytesIO()
            src.save(buffer)
            values['content'] = buffer.getvalue()
        return upload(lab, **values)

    monkeypatch.setattr(batches, 'upload', with_conclusion)
    client = lab['client']
    state, _, _ = ready_pair(lab, monkeypatch)
    scope = [{k:s[k] for k in ('group_id','row_id','step_token')} for s in state['context']['steps']]
    source_ids = [state['results'][0]['source_id']]

    def current(state):
        url = BASE+'/outputs/'+state['outputs'][-1]['output_id']+'/chapters'
        res = client.get(url, params={'expected_revision':state['revision']})
        assert res.status_code == 200, res.text
        return url, next(c for c in res.json()['chapters'] if c['number'] == 2)

    preview_url, original_chapter = current(state)
    proposed = client.post(preview_url + '/conclusion-preview', json={
        'expected_revision':state['revision'], 'scope':scope[:1]})
    assert proposed.is_success and proposed.json()['text'], proposed.text
    assert current(state)[1] == original_chapter
    invalid = client.post(preview_url + '/conclusion-preview', json={
        'expected_revision':state['revision'], 'scope':[dict(scope[0], step_token='unknown')]})
    assert invalid.status_code == 422

    def write(state, review=False):
        url, chapter = current(state)
        data = {'chapter_id':chapter['id'], 'expected_revision':state['revision']}
        if review:
            data['review'] = {'scope':scope, 'source_ids':source_ids, 'note':'Reviewed against retained measurements.'}
        else:
            data['edits'] = [{'id':chapter['blocks'][0]['id'], 'text':'All selected measurements met the requirements.'}]
        result = client.post(url, json=data)
        assert result.status_code == 200, result.text
        return result.json()

    assert current(state)[1]['review']['status'] == 'unreviewed'
    state = write(state, review=True)
    reviewed_id = state['outputs'][-1]['output_id']
    assert current(state)[1]['review']['status'] == 'current'
    state = write(state)
    stale = current(state)[1]['review']
    assert (stale['status'], stale['scope'], stale['source_ids'], stale['reviewed_output_id']) == ('stale',scope,source_ids,reviewed_id)
    preview = client.get(BASE+'/delivery').json()
    assert not preview['can_save']
    assert 'conclusion_scope_changed' in {issue['code'] for issue in preview['issues']}
    state = write(state, review=True)
    assert current(state)[1]['review']['status'] == 'current'
    checked_pair(lab, state)
    ready = client.get(BASE+'/delivery').json()
    assert ready['can_save'], ready['issues']


@pytest.mark.parametrize('opening', ['This report summarizes ', 'This report summarizes the '])
def test_project_scope_preview_replaces_only_the_three_word_purpose_fields(lab, opening):
    from tests.integration.test_internal_report_generation_api import official_report
    from tests.integration.test_live_report import BASE, ok, sync

    path, _ = official_report(lab)
    word = Document()
    word.sections[0].header.paragraphs[0].text = 'DL-2026-05-001'
    word.sections[0].footer.paragraphs[0].text = 'E-3707'
    word.add_paragraph('1. PURPOSE')
    original = (opening + 'reliability testing conducted on Old Connector '
                'to assess the conformance to AFCI product specification GS-12-2005 (Rev.1, 2024-09-25).')
    word.add_paragraph(original)
    word.add_paragraph('2. CONCLUSIONS')
    word.save(path)
    before = path.read_bytes()

    client = lab['client']
    state = sync(client)
    url = BASE + f"/outputs/{state['outputs'][-1]['output_id']}/chapters"
    chapters = ok(client.get(url, params={'expected_revision': state['revision']}))['chapters']
    purpose = next(c for c in chapters if c['number'] == 1)
    suggestion = next(s for s in purpose['purpose_suggestions'] if s['label'] == 'Project test scope')
    assert suggestion['text'] == (opening + 'Qualification Testing conducted on Latest Connector '
                                  'to assess the conformance to AFCI product specification Approved Spec.')
    assert purpose['blocks'][0]['text'] == original
    assert path.read_bytes() == before


def test_chapter_route_preserves_other_chapters_in_retained_word_and_rejects_stale_target(lab):
    doc = Document()
    doc.sections[0].header.paragraphs[0].text = 'DL-2026-05-001'
    doc.sections[0].footer.paragraphs[0].text = 'E-3707'
    doc.add_paragraph('1. PURPOSE')
    doc.add_paragraph('Project intent.')
    doc.add_paragraph('2. CONCLUSIONS')
    doc.add_paragraph('Result entered in Word.')
    content = BytesIO()
    doc.save(content)
    with lab['factory']() as session:
        service = get_report_authoring_service(session, lab['settings'])
        state = service.add_source('P1', role='original', file_name='Original.docx',
                                   content=content.getvalue(), expected_revision=0)
        prepared = service.select_base('P1', state.sources[-1].source_id, state.revision)
        oid = prepared.outputs[-1]['output_id']
        cs = read_chapters('P1', oid, prepared.revision, service)['chapters']
        assert [chapter['number'] for chapter in cs] == [0, 1, 2]
        purpose = cs[1]
        req = ChapterWrite(expected_revision=prepared.revision, chapter_id=purpose['id'],
            edits=[dict(id=purpose['blocks'][0]['id'], text='New intent.\nCheck the revised connector.')])
        updated = write_chapter('P1', oid, req, service)
        assert updated['revision'] == prepared.revision + 1
        latest = updated['outputs'][-1]['output_id']
        with pytest.raises(HTTPException) as error:
            write_chapter('P1', oid, req, service)
        assert error.value.status_code == 409
        session.commit()
    with lab['factory']() as session:
        service = get_report_authoring_service(session, lab['settings'])
        fresh = read_chapters('P1', latest, updated['revision'], service)['chapters']
        header, purpose, conclusion = fresh
        assert header == cs[0] and conclusion == cs[2]
        assert purpose['blocks'][0]['text'] == 'New intent.\nCheck the revised connector.'
        _, actual = service.output_content('P1', latest)
        assert Document(BytesIO(actual)).paragraphs[1].text == purpose['blocks'][0]['text']
        assert service.output_content('P1', oid)[1] == content.getvalue()
        draft = write_chapter('P1', latest, ChapterWrite(expected_revision=updated['revision'], chapter_id=conclusion['id'],
            edits=[dict(id=conclusion['blocks'][0]['id'], text='For {{sample_scope}}, findings are pending.')]), service)
        draft_id = draft['outputs'][-1]['output_id']
        unfilled = next(c for c in read_chapters('P1', draft_id, draft['revision'], service)['chapters'] if c['number'] == 2)
        assert unfilled['review']['unfilled_fields'] == ['{{sample_scope}}']
        with pytest.raises(HTTPException) as error:
            write_chapter('P1', draft_id, ChapterWrite(expected_revision=draft['revision'], chapter_id=unfilled['id'],
                review=dict(scope=[dict(group_id='g',row_id='r',step_token='1')])), service)
        assert error.value.status_code == 422
        assert '{{sample_scope}}' in error.value.detail

@pytest.mark.parametrize(('change', 'expected'), [
    ('identical', 'current'),
    ('other_chapter', 'current'),
    ('conclusion', 'stale'),
    ('single_conclusion', 'stale'),
    ('result', 'stale'),
    ('unlinked', 'unreviewed'),
    ('competing_reports', 'stale'),
])
def test_llcr_only_word_reimport_follows_verified_conclusion_lineage(lab, monkeypatch, change, expected):
    from tests.integration import test_report_batch_llcr_api as llcr
    from tests.integration.test_report_authoring_api import BASE, upload

    def serialize(document):
        stream = BytesIO()
        document.save(stream)
        return stream.getvalue()

    def with_chapter_boundary(lab, **values):
        document = Document(BytesIO(values['content']))
        next(p for p in document.paragraphs if p.text.startswith('Group ')).insert_paragraph_before('6. TEST RESULTS')
        return upload(lab, **{**values, 'content': serialize(document)})

    monkeypatch.setattr(llcr, 'upload', with_chapter_boundary)
    monkeypatch.setattr(lab['writer'], 'inspect_llcr_adoption', llcr.WordGateway().inspect_llcr_adoption, raising=False)
    initial, dataset, original = llcr.prepared_llcr_and_cr(lab, all_steps=True)
    client = lab['client']

    def apply_dataset(state):
        if change == 'single_conclusion':
            monkeypatch.setattr(lab['writer'], 'synchronize_llcr_results',
                                llcr.WordGateway().synchronize_llcr_results, raising=False)
            monkeypatch.setattr(lab['writer'], 'synchronize_tracked_llcr_results',
                                llcr.WordGateway().synchronize_tracked_llcr_results, raising=False)
            applied = client.post(BASE + '/working-copy/llcr', json={
                'expected_revision': state['revision'], 'dataset_revision_id': dataset.dataset_id,
                'expected_sha256': state['outputs'][-1]['artifact']['sha256'],
            })
        else:
            plan = llcr.preview(lab, state, dataset.dataset_id)
            assert plan.status_code == 200, plan.text
            applied = llcr.apply(lab, plan.json())
        assert applied.status_code == 200, applied.text
        return applied.json()

    def select_copy(state, name, content):
        uploaded = upload(lab, revision=state['revision'], name=name, content=content)
        assert uploaded.status_code == 200, uploaded.text
        state = uploaded.json()
        selected = client.post(BASE + '/base', json={
            'expected_revision': state['revision'], 'source_id': state['sources'][-1]['source_id'],
        })
        assert selected.status_code == 200, selected.text
        return selected.json()

    def conclusion(state):
        path = BASE + '/outputs/' + state['outputs'][-1]['output_id'] + '/chapters'
        response = client.get(path, params={'expected_revision': state['revision']})
        assert response.status_code == 200, response.text
        return path, next(c for c in response.json()['chapters'] if c['number'] == 2)

    state = apply_dataset(initial)
    url, chapter = conclusion(state)
    scope = [{key: step[key] for key in ('group_id', 'row_id', 'step_token')} for step in state['context']['steps']]
    confirmed = client.post(url, json={
        'chapter_id': chapter['id'], 'expected_revision': state['revision'],
        'review': {'scope': scope, 'source_ids': [], 'note': 'Verified LLCR observations.'},
    })
    assert confirmed.status_code == 200, confirmed.text
    state = confirmed.json()
    reviewed_output = state['outputs'][-1]
    content = client.get(reviewed_output['download_url']).content
    if change != 'identical':
        document = Document(BytesIO(content))
        if change == 'competing_reports':
            other = Document(BytesIO(original))
            other.paragraphs[0].text = 'An independent report with its own base.'
            other_state = select_copy(state, 'Independent.docx', serialize(other))
            state = apply_dataset(other_state)
            document.paragraphs[0].text = 'Word copy of unknown branch.'
        elif change == 'other_chapter':
            document.paragraphs[0].text = 'Revised introduction.'
        elif change in {'conclusion', 'single_conclusion'}:
            document.paragraphs[2].text = 'New conclusion edited in Word.'
        elif change == 'result':
            document.tables[0].cell(1, 4).text = 'Alternative LLCR value.'
        elif change == 'unlinked':
            for node in document.element.xpath('//w:bookmarkStart|//w:bookmarkEnd'):
                node.getparent().remove(node)
        content = serialize(document)
    state = select_copy(state, 'Returned.docx', content)
    review = conclusion(state)[1]['review']
    assert review['status'] == expected, review
    if expected == 'unreviewed' or change == 'competing_reports':
        assert review['scope'] == []
        assert 'reviewed_output_id' not in review
    else:
        assert review['reviewed_output_id'] == reviewed_output['output_id']
        assert review['scope'] == scope
    if expected == 'stale':
        current = state['outputs'][-1]
        blocked = client.post(BASE + '/customer/generate', json={
            'expected_revision': state['revision'], 'output_id': current['output_id'],
            'output_sha256': current['artifact']['sha256'],
        })
        assert blocked.status_code == 409, blocked.text
        assert 'Recheck Chapter 2' in blocked.text



def test_sample_information_import_preserves_unreviewed_project_changes(lab):
    from tests.integration.test_report_project_information import INFO, preview, set_confirmed
    from tests.unit.test_test_report_document_gateway import _build_template
    from backend.infrastructure.storage.repositories.records import LtrRecordRepository
    from backend.domain.models import LtrRecord
    from backend.domain.enums import LtrStatus

    client = lab['client']
    _build_template(lab['template'])
    set_confirmed(lab, False)
    with lab['factory']() as session:
        LtrRecordRepository(session).create(LtrRecord('ltr', 'P1', 'DL-2026-05-001', LtrStatus.REGISTERED))
        session.commit()
    first = client.post(INFO + '/apply', json=preview(client, mode='standard', expected_revision=0)).json()
    output = first['outputs'][-1]
    original = client.get(output['download_url']).content
    set_confirmed(lab, True)
    from backend.infrastructure.storage.models import ProjectBasicInformationRecordModel
    import json
    with lab['factory']() as session:
        basic = session.get(ProjectBasicInformationRecordModel, 'basic-1')
        values = json.loads(basic.values_json)
        values['date_lab_received_samples'] = '2026-06-15'
        basic.values_json = json.dumps(values)
        session.commit()
    request = dict(mode='update', scope='samples', expected_revision=first['revision'], output_id=output['output_id'])
    res = client.post(INFO + '/preview', json=request)
    assert res.is_success, res.text
    plan = res.json()
    ids = [field['id'] for field in plan['changes']]
    assert ids and all(key.startswith(('sample.', 'narrative.')) or key == 'received' for key in ids), plan
    checked = dict(request, preview_sha256=plan['preview_sha256'])
    assert client.post(INFO + '/apply', json=dict(checked, selected=['matrix:4'])).status_code == 422
    updated = client.post(INFO + '/apply', json=dict(checked, selected=[ids[0]]))
    assert updated.is_success, updated.text
    assert client.get(INFO).json()['update_available']
    assert client.get(output['download_url']).content == original
    assert updated.json()['outputs'][-1]['evidence']['sample_information']['selected'] == [ids[0]]


@pytest.mark.parametrize('role,observation,legacy', [
    ('original', 'No detriment', False), ('layout_reference', 'No detriment', False),
    ('original', 'No detriment', True), ('original', '≤_mΩ', False),
    ('original', 'SN_1 measured [0.20 mΩ]', True), ('original', '', False),
    ('original', 'TBD', False), ('original', 'To be confirmed', False),
])
def test_conclusion_preview_reads_only_the_current_projects_word_results(lab, role, observation, legacy):
    from tests.integration.test_report_authoring_api import BASE, docx_bytes, upload

    client = lab['client']
    steps = client.get(BASE).json()['context']['steps']
    word = Document(BytesIO(docx_bytes('DL-2026-05-001' if role == 'original' else 'DL-2026-05-999')))
    word.add_paragraph('2. CONCLUSIONS')
    word.add_paragraph('Original interim conclusion.')
    if legacy:
        word.add_table(rows=1, cols=1).cell(0, 0).text = 'Initial draft - not released'
    word.add_paragraph('6. TEST RESULTS')
    for step, (result, comment) in zip(steps, [(observation, 'Pass'), ('On-going', '/')], strict=True):
        word.add_paragraph(f"Group {step['group_label']} Test Results")
        table = word.add_table(rows=2, cols=4)
        for cell, header in zip(table.rows[0].cells, ('Step', 'Test', 'Result', 'Comment')):
            cell.text = header
        for cell, value in zip(table.rows[1].cells, (step['step_token'], step['test_item'], result, comment)):
            cell.text = value
    buffer = BytesIO()
    word.save(buffer)
    uploaded = upload(lab, role=role, content=buffer.getvalue())
    assert uploaded.is_success, uploaded.text
    state = uploaded.json()
    prepared = client.post(BASE + '/base', json={'expected_revision': state['revision'],
                                                 'source_id': state['sources'][0]['source_id']})
    assert prepared.is_success, prepared.text
    state = prepared.json()
    assert not state['results']
    output = state['outputs'][-1]
    original = client.get(output['download_url']).content
    scope = [{k: step[k] for k in ('group_id', 'row_id', 'step_token')} for step in steps]
    preview = client.post(f"{BASE}/outputs/{output['output_id']}/chapters/conclusion-preview",
                          json={'expected_revision': state['revision'], 'scope': scope})
    assert preview.is_success, preview.text
    wording = preview.json()['text']
    if role == 'original':
        if observation in {'', '≤_mΩ', 'TBD', 'To be confirmed'} or (legacy and observation == 'No detriment'):
            assert 'met the requirements' not in wording
            assert len(preview.json()['warnings']) == 1
            assert f"Step {steps[0]['step_token']}." in preview.json()['warnings'][0]
        else:
            assert not preview.json().get('warnings')
            assert f"met the requirements: Group {steps[0]['group_label']} / Step {steps[0]['step_token']}." in wording
        assert f"On-going: Group {steps[1]['group_label']} / Step {steps[1]['step_token']}." in wording
    else:
        assert 'awaiting confirmed results' in wording and 'met the requirements' not in wording and 'On-going' not in wording
    assert client.get(BASE).json() == state
    assert client.get(output['download_url']).content == original
