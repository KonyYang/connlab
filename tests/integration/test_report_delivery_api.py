from tests.integration.test_report_authoring_api import lab, upload, BASE
from tests.integration.test_report_batch_assembly_api import prepared_results, preview_batch
from tests.integration.test_internal_report_generation_api import official_report
import pytest


def retain_original_note(monkeypatch, *notes):
    from io import BytesIO
    from docx import Document
    from tests.integration import test_report_batch_assembly_api as batches
    original_upload = batches.upload
    def with_note(lab, **values):
        if values.get('role', 'original') == 'original':
            document = Document(BytesIO(values['content']))
            for note in notes:
                document.add_paragraph(note)
            stream = BytesIO(); document.save(stream)
            values['content'] = stream.getvalue()
        return original_upload(lab, **values)
    monkeypatch.setattr(batches, 'upload', with_note)


@pytest.mark.parametrize('note', [
    'DRAFT — Conclusions will be completed after testing and review.',
    'Project leader: [To be assigned]', 'Requestor: [To be confirmed]', 'Verify {{specification}}.',
    'Verify [Enter specification] and [Enter project detail].',
    'Verify Enter specification].', 'Verify [Enter ambient temperature.',
])
def test_initialized_placeholders_block_delivery_and_cannot_be_waived_by_whole_report_review(lab, monkeypatch, note):
    retain_original_note(monkeypatch, note)
    state, _ = prepared_results(lab)
    preview = preview_batch(lab, state).json(); plan = preview['assembly_plan']
    applied = lab['client'].post(BASE+'/assembly/apply', json={'expected_revision': preview['revision'],
        'plan_id': plan['plan_id'], 'preview_sha256': plan['preview_sha256']})
    assert applied.status_code == 200, applied.text
    state = applied.json(); output = state['outputs'][-1]
    assert lab['client'].get(BASE+'/coverage').json()['complete']
    review = lab['client'].get(BASE+f"/outputs/{output['output_id']}/document-review",
        params={'expected_revision': state['revision']}).json()
    before = lab['client'].get(BASE+'/delivery').json()
    incomplete = [item for item in before['issues'] if item['code'] == 'content_incomplete']
    assert incomplete, before['issues']
    assert any('word/document.xml:' in item['message'] for item in incomplete)
    rejected = lab['client'].post(BASE+'/delivery/content-review', json={'expected_revision': state['revision'],
        'output_id': output['output_id'], 'output_sha256': output['artifact']['sha256'],
        'review_sha256': review['review_sha256'], 'confirmed_by': 'QA',
        'notes': 'A complete-looking Matrix cannot waive initialized report placeholders'})
    assert rejected.status_code == 422, rejected.text
    assert lab['client'].get(BASE).json() == state
    after = lab['client'].get(BASE+'/delivery').json()
    assert any(item['code'] == 'content_incomplete' for item in after['issues'])
    assert not after['can_save']


def test_product_model_difference_requires_a_source_and_reason_even_after_full_evidence_review(lab, monkeypatch):
    from tests.integration.test_qualification_wording import setup_resistance_steps
    from tests.integration.test_report_consistency import chapter, identity, ok

    retain_original_note(monkeypatch, '1. PURPOSE', 'Contact resistance testing on EK500 connectors.',
                         '2. CONCLUSIONS', 'The measured results for EK550 connectors met the requirements.')
    with lab['factory']() as session:
        setup_resistance_steps(session)
        session.commit()
    state, *_ = ready_pair(lab, monkeypatch)
    client = lab['client']
    url, conclusion = chapter(client, state, 2)
    steps = [{k: s[k] for k in ('group_id', 'row_id', 'step_token')} for s in state['context']['steps']]
    state = ok(client.post(url, json=dict(expected_revision=state['revision'], chapter_id=conclusion['id'],
                                          review=dict(scope=steps, source_ids=[state['results'][0]['source_id']],
                                                      note='Checked both contact resistance measurements.'))))
    ident = {**identity(state), 'customer_output_id': state['customer_outputs'][-1]['output_id']}
    before = ok(client.post(BASE + '/delivery/preview', json=ident))
    assert not before['can_save'] and [i['code'] for i in before['issues']] == ['report_consistency']
    difference, = before['consistency']['items']
    assert 'EK550' in difference['current'] and 'EK500' in difference['proposed']

    def verify(reason):
        return client.post(BASE + '/delivery/consistency-review', json=dict(
            **ident, consistency_sha256=before['consistency']['sha256'],
            decisions=[dict(id=difference['id'], reason=reason)]))

    assert verify('Reviewed').status_code == 422
    assert verify(' | These are aliases.').status_code == 422
    assert verify('Drawing 123 | OK').status_code == 422
    reason = 'Drawing 123 Rev A, p. 2 | EK550 is the customer designation of EK500.'
    confirmed = ok(verify(reason))
    assert identity(confirmed)['output_sha256'] == ident['output_sha256']
    after = ok(client.get(BASE + '/delivery'))
    assert after['can_save'], after['issues']
    assert after['consistency']['items'][0]['reason'] == reason


def test_historical_initial_draft_revision_note_is_not_an_unfilled_placeholder(lab, monkeypatch):
    retain_original_note(monkeypatch, 'Revision history: Initial draft—not released.')
    state, _, _ = ready_pair(lab, monkeypatch)
    preview = lab['client'].get(BASE+'/delivery').json()
    assert preview['can_save'], preview['issues']
    assert state['outputs'][-1]['content_review']


@pytest.mark.parametrize('marker', ['{{specification}}', '[Enter specification]', 'Enter specification]'])
def test_customer_only_variable_blocks_release_of_checked_pair(lab, monkeypatch, marker):
    state, old, _ = ready_pair(lab, monkeypatch, customer_note=f'Confirm {marker}.')
    before = old.read_bytes()
    client = lab['client']
    preview = client.get(BASE + '/delivery').json()
    assert not preview['can_save']
    assert any('Customer Word' in i['message'] and marker in i['message']
               for i in preview['issues'])
    response = client.post(BASE + '/delivery/save', json=save_request(state, preview))
    assert response.status_code in (409, 422)
    assert old.read_bytes() == before


def ready_pair(lab, monkeypatch, *, first_step_only=False, customer_note=None, customer_number=False):
    from backend.api import dependencies as deps
    from backend.infrastructure.office.report_authoring.visual_preview import WordReportPreview
    from tests.integration.test_report_authoring_api import docx_bytes
    (lab['settings'].templates_dir/'E-4515 Customer Report.docx').write_bytes(docx_bytes())
    class Converter:
        def generate_customer_report(self, *, source_path, template_path, output_path, lineage_sha256):
            output_path.write_bytes(source_path.read_bytes())
            if customer_note or first_step_only or customer_number:
                from docx import Document
                customer = Document(output_path)
                if first_step_only or customer_number:
                    # Model the real converter's role-specific DL in the reviewed pair.
                    for header in customer.sections[0].header.paragraphs:
                        if header.text.strip() == 'DL-2026-05-001':
                            header.text = 'DL-2026-05-001-CR'
                if customer_note:
                    customer.add_paragraph(customer_note)
                customer.save(output_path)
    monkeypatch.setattr(deps, 'CustomerReportDocumentGateway', Converter)
    monkeypatch.setattr(WordReportPreview, 'render', lambda self, content, review: {
        'content': b'%PDF-isolated-boundary', 'page_count': 1, 'pages': [{'page': 1}],
        'affected_pages': [1], 'affected_pages_reason': 'Isolated Word boundary'})
    old, local = official_report(lab)
    state, _ = prepared_results(lab)
    state = apply_review_batch(lab, state, state['results'][:1] if first_step_only else state['results'])
    return checked_pair(lab, state), old, local


def apply_review_batch(lab, state, results, *, appendix_title=None):
    output = state['outputs'][-1]
    response = lab['client'].post(BASE + '/assembly/preview', json={
        'expected_revision': state['revision'], 'output_id': output['output_id'], 'output_sha256': output['artifact']['sha256'],
        'results': [{'result_id': result['result_id'], **({'appendix_title': appendix_title} if appendix_title else {})}
                    for result in results]})
    assert response.status_code == 200, response.text
    preview = response.json()
    plan = preview['assembly_plan']
    assert plan['can_apply'], plan['issues']
    response = lab['client'].post(BASE+'/assembly/apply', json={'expected_revision': preview['revision'],
        'plan_id': plan['plan_id'], 'preview_sha256': plan['preview_sha256']})
    assert response.status_code == 200, response.text
    return response.json()


def checked_pair(lab, state):
    output = state['outputs'][-1]
    review = lab['client'].get(BASE+f"/outputs/{output['output_id']}/document-review", params={'expected_revision': state['revision']}).json()
    response = lab['client'].post(BASE+'/delivery/content-review', json={'expected_revision': state['revision'],
        'output_id': output['output_id'], 'output_sha256': output['artifact']['sha256'],
        'review_sha256': review['review_sha256'], 'confirmed_by': 'Isolated reviewer', 'notes': 'Checked this same-project retained content'})
    assert response.status_code == 200, response.text
    state = response.json()
    response = lab['client'].post(BASE+'/customer/generate', json={'expected_revision': state['revision'],
        'output_id': output['output_id'], 'output_sha256': output['artifact']['sha256']})
    assert response.status_code == 200, response.text
    state = response.json(); customer = state['customer_outputs'][-1]
    response = lab['client'].post(BASE+'/customer/check', json={'expected_revision': state['revision'],
        'output_id': customer['output_id'], 'output_sha256': customer['artifact']['sha256'],
        'disclosure_scope_confirmed': True, 'reviewed_by': 'QA', 'content_review_sha256': output['artifact']['sha256']})
    assert response.status_code == 200, response.text
    state = response.json()
    checked_parts = {}
    for issue in state['customer_outputs'][-1]['audit']['issues']:
        if issue.get('sha256') and issue['code'] in {'unreviewed_package_part', 'unreviewed_embedding', 'visual_review_required'}:
            downloaded = lab['client'].get(BASE+f"/customer/{customer['output_id']}/part", params={'part': issue['location']})
            assert downloaded.status_code == 200, downloaded.text
            from hashlib import sha256
            assert sha256(downloaded.content).hexdigest() == issue['sha256']
            checked_parts[issue['location']] = issue['sha256']
    response = lab['client'].post(BASE+'/customer/check', json={'expected_revision': state['revision'],
        'output_id': customer['output_id'], 'output_sha256': customer['artifact']['sha256'],
        'disclosure_scope_confirmed': True, 'reviewed_by': 'QA', 'content_review_sha256': output['artifact']['sha256'],
        'reviewed_parts': checked_parts})
    assert response.status_code == 200, response.text
    state = response.json()
    assert state['customer_outputs'][-1]['audit']['passed'], state['customer_outputs'][-1]['audit']['issues']
    for item in [output, customer]:
        identity = {'expected_revision': state['revision'], 'output_id': item['output_id'], 'output_sha256': item['artifact']['sha256']}
        response = lab['client'].post(BASE+'/visual-preview', json=identity)
        assert response.status_code == 200, response.text
        state = response.json()
        selected = next(entry for entry in [*state['outputs'], *state['customer_outputs']] if entry['output_id'] == item['output_id'])
        response = lab['client'].post(BASE+'/visual-preview/review', json={**identity, 'expected_revision': state['revision'],
            'preview_sha256': selected['visual_preview']['artifact']['sha256'], 'pages': [1], 'confirmed_by': 'QA', 'notes': 'Isolated Word boundary'})
        assert response.status_code == 200, response.text
        state = response.json()
    return state


def save_request(state, preview):
    return {'expected_revision': state['revision'], 'output_id': state['outputs'][-1]['output_id'],
        'output_sha256': state['outputs'][-1]['artifact']['sha256'],
        'customer_output_id': state['customer_outputs'][-1]['output_id'],
        'preview_sha256': preview['preview_sha256'], 'confirmed_by': 'Isolated QA'}


def test_exact_reviewed_pair_saves_bytes_with_history_and_replay_never_regenerates(lab, monkeypatch):
    state, old, local = ready_pair(lab, monkeypatch)
    old_bytes = old.read_bytes()
    expected = lab['client'].get(state['outputs'][-1]['download_url']).content
    response = lab['client'].get(BASE+'/delivery')
    assert response.status_code == 200, response.text
    preview = response.json()
    assert preview['can_save'], preview['issues']
    request = save_request(state, preview)
    destinations = {item['role']: item['destination'] for item in preview['workspace']['files']}
    assert destinations['internal'] == str(old)
    assert destinations['customer'] == str(old.parent / 'DL-2026-05-001-CR Customer Report.docx')
    response = lab['client'].post(BASE+'/delivery/save', json=request)
    assert response.status_code == 200, response.text
    final = response.json()
    assert final['delivery']['status'] == 'completed'
    assert final['delivery']['formal_release'] is False
    assert old.read_bytes() == expected
    assert [p.read_bytes() for p in (local/'History'/'Report').glob('*.docx')] == [old_bytes]
    assert 'approved_intent' not in final['delivery']
    repeated = lab['client'].post(BASE+'/delivery/resume', json={'operation_id': final['delivery']['operation_id']})
    assert repeated.status_code == 200, repeated.text
    assert repeated.json() == final
    assert lab['client'].post(BASE+'/delivery/save', json=request).json() == final
    assert len(list((local/'History'/'Report').glob('*.docx'))) == 1


def test_customer_failure_retains_saved_internal_and_resume_only_finishes_customer(lab, monkeypatch):
    from backend.infrastructure.files.report_publication_gateway import ReportPublicationGateway
    state, old, local = ready_pair(lab, monkeypatch)
    preview = lab['client'].get(BASE+'/delivery').json()
    original_publish = ReportPublicationGateway.publish_regenerated_current
    def occupied(self, **values):
        if values.get('receipt') and values['receipt'].role == 'customer':
            raise PermissionError('isolated customer is open in Word')
        return original_publish(self, **values)
    monkeypatch.setattr(ReportPublicationGateway, 'publish_regenerated_current', occupied)
    failed = lab['client'].post(BASE+'/delivery/save', json=save_request(state, preview))
    assert failed.status_code == 409, failed.text
    assert str(local) not in failed.text
    saved_bytes, saved_time = old.read_bytes(), old.stat().st_mtime_ns
    pending = lab['client'].get(BASE+'/delivery').json()['operation']
    assert pending['status'] == 'saving'
    assert pending['items'][0]['status'] == 'committed'
    assert pending['items'][1]['status'] == 'planned'
    monkeypatch.setattr(ReportPublicationGateway, 'publish_regenerated_current', original_publish)
    resumed = lab['client'].post(BASE+'/delivery/resume', json={'operation_id': pending['operation_id']})
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()['delivery']['status'] == 'completed'
    assert old.read_bytes() == saved_bytes and old.stat().st_mtime_ns == saved_time
    assert len(list((local/'History'/'Report').glob('*.docx'))) == 1


def test_same_bytes_replaced_target_identity_is_not_silently_accepted(lab, monkeypatch):
    from pathlib import Path
    state, old, local = ready_pair(lab, monkeypatch)
    preview = lab['client'].get(BASE+'/delivery').json()
    data = old.read_bytes()
    separate = old.with_suffix('.other'); separate.write_bytes(data)
    separate.replace(old)
    failed = lab['client'].post(BASE+'/delivery/save', json=save_request(state, preview))
    assert failed.status_code == 409, failed.text
    assert old.read_bytes() == data
    assert not list((local/'History'/'Report').glob('*.docx'))


def test_request_commit_still_runs_inside_project_writer_lock(lab):
    from sqlalchemy import event
    from sqlalchemy.orm import Session
    from backend.infrastructure.files.generation_journal import GenerationJournal
    observed = []
    def committed(session):
        try:
            with GenerationJournal(lab['settings'].data_dir/'project_folder_generation').lock('P1'):
                observed.append(False)
        except ValueError:
            observed.append(True)
    event.listen(Session, 'after_commit', committed)
    try:
        response = upload(lab)
        assert response.status_code == 200, response.text
    finally:
        event.remove(Session, 'after_commit', committed)
    assert observed and all(observed)


def test_database_failure_after_visible_file_is_resumed_without_double_history(lab, monkeypatch):
    import sqlite3
    from sqlalchemy import event
    state, old, local = ready_pair(lab, monkeypatch)
    preview = lab['client'].get(BASE+'/delivery').json()
    with lab['factory']() as session:
        engine = session.get_bind()
    inserts = [0]
    def failing_commit(connection, cursor, statement, parameters, context, executemany):
        if statement.startswith('INSERT INTO report_authoring_revisions'):
            inserts[0] += 1
            if inserts[0] == 2:
                raise sqlite3.OperationalError('isolated DB failure after first report publication')
    event.listen(engine, 'before_cursor_execute', failing_commit)
    try:
        failed = lab['client'].post(BASE+'/delivery/save', json=save_request(state, preview))
    finally:
        event.remove(engine, 'before_cursor_execute', failing_commit)
    assert failed.status_code != 200
    expected = lab['client'].get(state['outputs'][-1]['download_url']).content
    assert old.read_bytes() == expected
    current_time = old.stat().st_mtime_ns
    operation = lab['client'].get(BASE+'/delivery').json()['operation']
    assert operation['items'][0]['status'] == 'published'
    resumed = lab['client'].post(BASE+'/delivery/resume', json={'operation_id': operation['operation_id']})
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()['delivery']['status'] == 'completed'
    assert old.stat().st_mtime_ns == current_time
    assert len(list((local/'History'/'Report').glob('*.docx'))) == 1


def test_unused_retained_candidate_does_not_revoke_exact_content_or_visual_review(lab, monkeypatch):
    state, _, _ = ready_pair(lab, monkeypatch)
    state = upload(lab, role='evidence', revision=state['revision'], name='Unused alternative.txt',
        content=b'Unselected supporting material').json()
    response = lab['client'].get(BASE+'/delivery')
    assert response.status_code == 200, response.text
    assert response.json()['can_save'], response.json()['issues']


def test_missing_receipt_after_durable_approval_resumes_without_new_authorization(lab, monkeypatch):
    from backend.infrastructure.files.report_delivery_receipt import ReportDeliveryReceipts
    state, old, local = ready_pair(lab, monkeypatch)
    old_bytes = old.read_bytes()
    preview = lab['client'].get(BASE+'/delivery').json()
    original_begin = ReportDeliveryReceipts.begin
    def unavailable(*args, **kwargs):
        raise OSError('isolated receipt disk unavailable')
    monkeypatch.setattr(ReportDeliveryReceipts, 'begin', unavailable)
    failed = lab['client'].post(BASE+'/delivery/save', json=save_request(state, preview))
    assert failed.status_code == 503, failed.text
    pending = lab['client'].get(BASE).json()
    assert pending['delivery']['status'] == 'saving'
    assert old.read_bytes() == old_bytes
    assert not list((local/'History'/'Report').glob('*.docx'))
    blocked = lab['client'].post(BASE+'/customer/generate', json={'expected_revision': pending['revision'],
        'output_id': state['outputs'][-1]['output_id'], 'output_sha256': state['outputs'][-1]['artifact']['sha256']})
    assert blocked.status_code == 409
    monkeypatch.setattr(ReportDeliveryReceipts, 'begin', original_begin)
    resumed = lab['client'].post(BASE+'/delivery/resume', json={'operation_id': pending['delivery']['operation_id']})
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()['delivery']['status'] == 'completed'
    assert len(list((local/'History'/'Report').glob('*.docx'))) == 1


def test_customer_visual_role_does_not_allow_internal_region_decisions(lab, monkeypatch):
    state, _, _ = ready_pair(lab, monkeypatch)
    customer = state['customer_outputs'][-1]
    identity = {'expected_revision': state['revision'], 'output_id': customer['output_id'], 'output_sha256': customer['artifact']['sha256']}
    bad = lab['client'].post(BASE+'/delivery/content-review', json={**identity,
        'review_sha256': '0'*64, 'confirmed_by': 'QA', 'notes': 'Cannot review customer as original'})
    assert bad.status_code == 422
    bad = lab['client'].post(BASE+'/document-review/regions', json={**identity,
        'review_sha256': '0'*64, 'confirmed_by': 'QA', 'decisions': [{'region_id': 'x', 'region_sha256': '0'*64,
            'source_id': state['sources'][0]['source_id'], 'locator': 'x', 'reason': 'No role confusion'}]})
    assert bad.status_code == 422


def test_valid_save_shape_cannot_bypass_missing_review_or_changed_source(lab, monkeypatch):
    state, old, local = ready_pair(lab, monkeypatch)
    ready = lab['client'].get(BASE+'/delivery').json()
    assert ready['can_save'], ready['issues']
    request = save_request(state, ready)
    old_bytes = old.read_bytes()
    from backend.infrastructure.files.report_authoring_assets import ReportAuthoringAssets
    from backend.domain.report_authoring import ReportSource
    source = state['sources'][-1]
    path = ReportAuthoringAssets(lab['settings'].data_dir/'report_authoring_assets').path('P1', ReportSource(**{
        key: value for key, value in source.items() if key != 'download_url'}))
    path.unlink()  # Isolated consumed input disappears after the reviewed preview.
    failed = lab['client'].post(BASE+'/delivery/save', json=request)
    assert failed.status_code in {409, 422}
    assert old.read_bytes() == old_bytes
    assert not list((local/'History'/'Report').glob('*.docx'))


def test_delivery_reports_missing_copy_and_cannot_accept_a_client_pass(lab):
    response = lab['client'].get(BASE + '/delivery')
    assert response.status_code == 200, response.text
    assert not response.json()['can_save']
    assert any(issue['code'] == 'working_copy_missing' for issue in response.json()['issues'])
    state = upload(lab).json()
    state = lab['client'].post(BASE+'/base', json={'expected_revision': state['revision'],
        'source_id': state['sources'][0]['source_id']}).json()
    before = state
    response = lab['client'].post(BASE+'/delivery/preview', json={
        'expected_revision': state['revision'], 'output_id': state['outputs'][-1]['output_id'],
        'output_sha256': state['outputs'][-1]['artifact']['sha256'], 'customer_output_id': None})
    assert response.status_code == 200, response.text
    assert not response.json()['can_save']
    assert any(item['code'] == 'coverage_incomplete' for item in response.json()['issues'])
    rejected = lab['client'].post(BASE+'/delivery/save', json={
        'expected_revision': state['revision'], 'preview_sha256': response.json()['preview_sha256'],
        'confirmed_by': 'QA', 'passed': True})
    assert rejected.status_code == 422
    assert lab['client'].get(BASE).json() == before


def ready_interim_pair(lab, monkeypatch, draft):
    from docx import Document
    from io import BytesIO
    from tests.integration import test_report_batch_assembly_api as batches
    original_upload = batches.upload

    def with_conclusion(lab, **values):
        if values.get('role', 'original') == 'original':
            document = Document(BytesIO(values['content']))
            first = document.paragraphs[0]
            first.insert_paragraph_before('2. CONCLUSIONS')
            first.insert_paragraph_before('The following measured results met their requirements.')
            first.insert_paragraph_before('6. TEST RESULTS')
            document.add_paragraph('8. REVISION RECORD')
            table = document.add_table(rows=2, cols=4)
            for row, columns in zip(table.rows, (('Revision Level', 'Affected Pages', 'Description', 'Revision Date'),
                                                 ('A', 'All', 'Initial draft - not released', '') if draft else
                                                 ('A', 'All', 'Original Release', '15/Dec/2026'))):
                for cell, value in zip(row.cells, columns):
                    cell.text = value
            stream = BytesIO()
            document.save(stream)
            values['content'] = stream.getvalue()
        return original_upload(lab, **values)

    from tests.integration.test_qualification_wording import setup_resistance_steps
    # prepared_results contributes two CR measurements. This test attests
    # their coverage, so the Matrix must specify those exact measurements.
    with lab['factory']() as session:
        setup_resistance_steps(session)
        session.commit()
    monkeypatch.setattr(batches, 'upload', with_conclusion)
    return ready_pair(lab, monkeypatch, first_step_only=True)


@pytest.mark.parametrize('draft', [True, False])
def test_interim_preview_save_and_pair_download_through_project_routes(lab, monkeypatch, draft):
    from docx import Document
    from io import BytesIO
    from hashlib import sha256
    from zipfile import ZipFile

    state, official, local = ready_interim_pair(lab, monkeypatch, draft)
    previous = official.read_bytes()
    rows = state['context']['steps']
    steps = [{key: row[key] for key in ('group_id', 'row_id', 'step_token')} for row in rows]
    scope = {'matrix_id': state['context']['matrix_id'], 'steps': steps, 'conclusions_checked': True}

    def save_scoped(state, selected):
        chapters = BASE + '/outputs/' + state['outputs'][-1]['output_id'] + '/chapters'
        directory = lab['client'].get(chapters, params={'expected_revision': state['revision']}).json()
        conclusion = next(c for c in directory['chapters'] if c['number'] == 2)
        wanted = selected['steps'] if selected else steps
        if conclusion['review']['status'] != 'current' or conclusion['review']['scope'] != wanted:
            confirmed = lab['client'].post(chapters, json={
                'expected_revision': state['revision'], 'chapter_id': conclusion['id'],
                'review': {'scope': wanted,
                           'source_ids': [state['results'][0]['source_id']], 'note': 'Checked selected measurements.'}})
            assert confirmed.is_success, confirmed.text
            state = confirmed.json()
        ident = {'expected_revision': state['revision'], 'output_id': state['outputs'][-1]['output_id'],
             'output_sha256': state['outputs'][-1]['artifact']['sha256'], 'customer_output_id': state['customer_outputs'][-1]['output_id'],
             'delivery_scope': selected}
        preview = lab['client'].post(BASE + '/delivery/preview', json=ident)
        assert preview.status_code == 200, preview.text
        assert preview.json()['can_save'], preview.json()['issues']
        selected_files = {}
        if selected:
            for item in preview.json()['workspace']['files']:
                local_preview = lab['client'].get(item['preview_download_url'])
                assert local_preview.is_success, local_preview.text
                selected_files[item['role']] = local_preview.content
            assert all(Document(BytesIO(content)).tables[-1].cell(1, 2).text == ('Original Release Interim' if draft else 'Original Release')
                       for content in selected_files.values())
        save = {**ident, 'preview_sha256': preview.json()['preview_sha256'], 'confirmed_by': 'QA'}
        saved = lab['client'].post(BASE + '/delivery/save', json=save)
        assert saved.status_code == 200, saved.text
        assert lab['client'].post(BASE + '/delivery/save', json=save).json() == saved.json()
        if selected:
            record = lab['client'].get(BASE + '/delivery/history').json()[0]
            for item in record['items']:
                assert lab['client'].get(item['download_url']).content == selected_files[item['role']]
        return saved.json()

    client = lab['client']
    pending = client.get(BASE + '/delivery').json()
    assert not pending['can_save'] and any(f"Step {rows[1]['step_token']}" in issue['message'] for issue in pending['issues'])
    layout_request = {
        'expected_revision': state['revision'], 'output_id': state['outputs'][-1]['output_id'],
        'output_sha256': state['outputs'][-1]['artifact']['sha256'],
        'customer_output_id': state['customer_outputs'][-1]['output_id'],
        'delivery_scope': {**scope, 'conclusions_checked': False},
    }
    layout = client.post(BASE + '/delivery/preview', json=layout_request)
    assert layout.is_success, layout.text
    layout = layout.json()
    assert not layout['can_save']
    assert {'coverage_incomplete', 'conclusion_scope_changed'} <= {issue['code'] for issue in layout['issues']}
    assert len(layout['workspace']['files']) == 2
    for item in layout['workspace']['files']:
        assert item['file_name'].endswith('_Interim_1.docx')
        marked = client.get(item['preview_download_url'])
        assert marked.is_success, marked.text
        with ZipFile(BytesIO(marked.content)) as package:
            assert any(b'string="Interim"' in package.read(part) for part in package.namelist()
                       if part.startswith('word/header'))
    rejection = client.post(BASE + '/delivery/save', json={
        **layout_request, 'delivery_scope': scope,
        'preview_sha256': layout['preview_sha256'], 'confirmed_by': 'Isolated QA',
    })
    assert rejection.status_code == 409
    assert official.read_bytes() == previous
    assert not (local / 'Interim Reports').exists()
    assert client.get(BASE).json()['revision'] == state['revision']
    assert client.get(BASE + '/delivery/history').json() == []
    state = save_scoped(state, {**scope, 'steps': steps[:1]})
    assert previous == official.read_bytes()
    state = checked_pair(lab, apply_review_batch(lab, state, state['results'][1:], appendix_title='Appendix B - CR measurements'))
    ident = {key: value for key, value in save_request(state, {'preview_sha256': ''}).items() if key not in ('preview_sha256', 'confirmed_by')}
    outside = lab['client'].post(BASE + '/delivery/preview', json={**ident, 'delivery_scope': {**scope, 'steps': steps[:1]}})
    assert outside.status_code == 200 and any(issue['code'] == 'interim_word_scope' for issue in outside.json()['issues'])
    state = save_scoped(state, scope)
    assert previous == official.read_bytes()
    if draft:
        blocked = client.get(BASE + '/delivery').json()
        assert not blocked['can_save']
        assert any(i['chapter'] == 8 and i['blocking'] for i in blocked['consistency']['items'])
        assert previous == official.read_bytes()
    else:
        state = save_scoped(state, None)
        assert previous != official.read_bytes()
    assert len(list((local / 'Interim Reports').rglob('*.docx'))) == 4
    history = lab['client'].get(BASE + '/delivery/history')
    assert history.status_code == 200, history.text
    expected = [] if draft else [('final', 2)]
    assert [(row['scope']['kind'], len(row['scope']['steps'])) for row in history.json()] == [
        *expected, ('interim', 2), ('interim', 1)]
    assert [entry.get('interim_number') for entry in history.json()] == ([2, 1] if draft else [None, 2, 1])
    for entry in history.json():
        assert entry['revision_id'] == 'R0001' and entry['scope']['matrix_id'] == state['context']['matrix_id']
        for file in entry['items']:
            download = lab['client'].get(file['download_url'])
            assert download.status_code == 200 and sha256(download.content).hexdigest() == file['sha256']


def test_report_history_follows_internal_final_archived_by_normal_regeneration(lab, monkeypatch):
    from hashlib import sha256
    from tests.integration.test_internal_report_generation_api import preview as template_preview, generate
    state, old, local = ready_pair(lab, monkeypatch)
    client = lab['client']
    current = client.get(BASE + '/delivery').json()
    req = save_request(state, current)
    saved = client.post(BASE + '/delivery/save', json=req)
    assert saved.status_code == 200, saved.text
    internal_hash = sha256(old.read_bytes()).hexdigest()
    op = saved.json()['delivery']['operation_id']
    reviewed = template_preview(lab)
    assert reviewed['requires_confirmation']
    regenerated = generate(lab, reviewed, True)
    assert regenerated.status_code == 200, regenerated.text
    entries = client.get(BASE + '/delivery/history').json()
    record = next(entry for entry in entries if entry['operation_id'] == op)
    assert record['status'] == 'completed', record
    item = next(f for f in record['items'] if f['role'] == 'internal')
    restored = client.get(item['download_url'])
    assert restored.status_code == 200 and sha256(restored.content).hexdigest() == internal_hash
    assert client.post(BASE + '/delivery/resume', json={'operation_id': op}).status_code == 200


def test_portable_restore_reopens_recorded_final_and_interim_without_machine_a_receipts(tmp_path):
    import json
    import shutil
    from pathlib import Path
    from hashlib import sha256
    from sqlalchemy.orm import Session
    from backend.api import dependencies as deps
    from backend.infrastructure.storage.models_report_authoring import ReportAuthoringRevisionModel
    from backend.infrastructure.storage.repositories.official_workspace import ProjectOfficialWorkspaceRepository
    from tests.integration.test_project_library_portability import app_at, confirm, prepared_manual_project

    a, settings_a, engine_a = app_at(tmp_path / 'computer-a')
    b, settings_b, engine_b = app_at(tmp_path / 'computer-b')
    member = prepared_manual_project(a, tmp_path / 'intake')
    project_id, member_id = member['project_id'], member['member_id']
    with Session(engine_a) as session:
        workspace = ProjectOfficialWorkspaceRepository(session).get_by_project(project_id)
        local, official = Path(workspace.local_workspace_path), Path(workspace.official_folder_path)
        scope_id = 'scope-' + '1' * 24
        stage = local / 'Interim Reports' / scope_id / 'R0001'
        stage.mkdir(parents=True)
        for revision, kind in enumerate(['interim', 'final'], 1):
            scope = {'kind': kind, 'scope_id': scope_id if kind == 'interim' else 'final', 'matrix_id': 'historical', 'steps': []}
            entries = []
            for role in ['internal', 'customer']:
                if kind == 'interim':
                    name = f'{workspace.dl_number} Interim R0001 {role.title()} Report.docx'
                    path = stage / name
                else:
                    prefix = workspace.dl_number + ('-CR' if role == 'customer' else '')
                    name = f'{prefix} {role.title()} Report.docx'
                    path = official / name
                from tests.integration.test_report_authoring_api import docx_bytes
                data = docx_bytes()
                path.write_bytes(data)
                entries.append({'role': role, 'file_name': name, 'sha256': sha256(data).hexdigest(), 'status': 'committed'})
            delivery = {'operation_id': str(revision) * 32, 'status': 'completed', 'scope': scope, 'revision_id': 'R0001',
                'items': entries, 'saved_at': str(revision)}
            payload = {'project_id': project_id, 'revision': revision, 'sources': [], 'mappings': [], 'base_source_id': None,
                'outputs': [], 'results': [], 'customer_outputs': [], 'delivery': delivery}
            session.add(ReportAuthoringRevisionModel(project_id=project_id, revision=revision, payload_json=json.dumps(payload)))
        session.commit()

    review = a.get(f'/api/project-library/members/{member_id}/portable').json()
    prepared = a.post(f'/api/project-library/members/{member_id}/prepare', json={'fingerprint': review['fingerprint']})
    assert prepared.status_code == 200, prepared.text
    travel = tmp_path / 'transport'
    shutil.copytree(local, travel)
    restore_plan = b.post('/api/project-library/restore-plan', json={'folder': str(travel)}).json()
    assert restore_plan['status'] == 'ready', restore_plan
    restored = confirm(b, '/api/project-library/restore', restore_plan)
    assert restored['member']['project_id'] == project_id
    assert not (settings_b.data_dir / 'report_delivery').exists()
    with Session(engine_b) as session:
        delivery = deps.get_report_authoring_service(session, settings_b).delivery
        entries = delivery.history(project_id)
        assert [row['scope']['kind'] for row in entries] == ['final', 'interim']
        for row in entries:
            assert row['status'] == 'completed', row
            for item in row['items']:
                name, data = delivery.history_file(project_id, row['operation_id'], item['role'])
                assert name.endswith('.docx') and sha256(data).hexdigest() == item['sha256']
        folder = Path(restored['member']['folder_path'])
        next((folder / 'Interim Reports').rglob('*Customer Report.docx')).unlink()
        stage_record = delivery.history(project_id)[1]
        assert stage_record['status'] == 'needs_review' and stage_record['scope']['kind'] == 'interim'
    engine_a.dispose()
    engine_b.dispose()


def test_customer_working_copy_rechecks_conclusion_before_retaining_download(lab, monkeypatch):
    from backend.application.report_authoring import chapters
    state, _, _ = ready_pair(lab, monkeypatch)
    client = lab['client']
    output = state['outputs'][-1]
    req = {'expected_revision': state['revision'], 'output_id': output['output_id'],
        'output_sha256': output['artifact']['sha256']}
    for sequence, expected in [
        ([{'status': 'stale'}], 'Recheck Chapter 2'),
        ([{'status': 'unreviewed', 'unfilled_fields': ['{{sample_scope}}']}], '{{sample_scope}}'),
        ([{'status': 'current'}, {'status': 'stale'}], 'Recheck Chapter 2')
    ]:
        observations = iter(sequence)
        with monkeypatch.context() as changed:
            changed.setattr(chapters, 'conclusion_status', lambda *_: next(observations))
            failed = client.post(BASE + '/customer/generate', json=req)
        assert failed.status_code == 409 and expected in failed.text, failed.text
        assert client.get(BASE).json() == state


def test_portable_prepare_waits_for_the_matching_machine_local_delivery_journal(tmp_path):
    import json
    from pathlib import Path
    from hashlib import sha256
    from sqlalchemy.orm import Session
    from backend.infrastructure.files.report_delivery_receipt import ReportDeliveryReceipts
    from backend.infrastructure.storage.models_report_authoring import ReportAuthoringRevisionModel
    from tests.integration.test_project_library_portability import app_at, prepared_manual_project

    client, settings, engine = app_at(tmp_path / 'computer')
    member = prepared_manual_project(client, tmp_path / 'intake')
    project = member['project_id']
    workspace = Path(member['folder_path'])
    original_snapshot = (workspace / '.connlab' / 'portable' / 'snapshot.json').read_bytes()
    source = tmp_path / 'internal.docx'
    source.write_bytes(b'isolated reviewed bytes')
    journal = ReportDeliveryReceipts(settings.data_dir / 'report_delivery')
    operation = 'c' * 32
    receipt = journal.begin(project, operation, {'signature': 'test intent'}, [
        {'role': 'internal', 'source': str(source), 'sha256': sha256(source.read_bytes()).hexdigest(),
         'target': str(workspace / 'Internal.docx'), 'current': None, 'old_sha256': None,
         'history_root': str(workspace / 'History' / 'Report')}])
    with Session(engine) as session:
        payload = {'project_id': project, 'revision': 1, 'sources': [], 'mappings': [], 'outputs': [],
            'results': [], 'customer_outputs': [], 'delivery': {'status': 'saving', 'operation_id': operation,
            'intent_sha256': receipt['intent_sha256']}}
        session.add(ReportAuthoringRevisionModel(project_id=project, revision=1, payload_json=json.dumps(payload)))
        session.commit()
    url = f"/api/project-library/members/{member['member_id']}"
    review = client.get(url + '/portable').json()
    assert review['status'] == 'unavailable' and any('Resume the unfinished report delivery' in m for m in review['blockers'])
    blocked = client.post(url + '/prepare', json={'fingerprint': 'f' * 64})
    assert blocked.status_code == 409, blocked.text
    assert (workspace / '.connlab' / 'portable' / 'snapshot.json').read_bytes() == original_snapshot
    engine.dispose()
