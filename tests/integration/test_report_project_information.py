"""Start and update an isolated Word working copy through the project API."""
from io import BytesIO

from docx import Document
from sqlalchemy import update

from backend.domain.models import LtrRecord, Project, SampleInfo
from backend.domain.enums import LtrStatus
from backend.infrastructure.storage.models import ProjectBasicInformationRecordModel
from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixVersionModel
from backend.infrastructure.storage.repositories.records import LtrRecordRepository
from backend.infrastructure.storage.repositories.project import ProjectRepository
from backend.infrastructure.storage.repositories.intake import SampleInfoRepository

from tests.integration.test_report_authoring_api import BASE, lab, upload
from tests.unit.test_test_report_document_gateway import _build_template


INFO = BASE + '/project-information'


def test_existing_identity_joins_runs_but_separates_cells_and_checks_all_headers(lab):
    document = Document()
    section = document.sections[0]
    section.different_first_page_header_footer = True
    number = section.first_page_header.paragraphs[0]
    number.add_run('DL-2026-')
    number.add_run('05-001')
    section.first_page_header.add_paragraph('Connector')
    section.first_page_footer.paragraphs[0].text = 'E-3707'
    data = BytesIO()
    document.save(data)
    result = upload(lab, content=data.getvalue())
    assert result.is_success, result.text
    section.even_page_header.paragraphs[0].text = 'DL-2026-05-999'
    conflict = BytesIO()
    document.save(conflict)
    assert upload(lab, revision=result.json()['revision'], content=conflict.getvalue()).status_code == 422


def preview(client, **request):
    response = client.post(INFO + '/preview', json=request)
    assert response.status_code == 200, response.text
    plan = response.json()
    return {**request, 'preview_sha256': plan['preview_sha256'],
            'selected': [item['id'] for item in plan['changes'] if item['default']]}


def test_start_summary_matches_word_and_views_only_the_selected_template_version(lab, monkeypatch):
    from backend.infrastructure.files.report_authoring_assets import ReportAuthoringAssets

    client = lab['client']
    opened = []
    monkeypatch.setattr(ReportAuthoringAssets, 'open_preview',
                        lambda self, project, artifact, content: opened.append((project, artifact.file_name, content)))
    template = _build_template(lab['template'])
    info = client.get(INFO).json()
    url = info['template_url']
    assert '{{product}}' in info['suggested_purpose']
    assert client.get(url).content == template.read_bytes()
    assert client.post(url).is_success
    assert opened == [('P1', template.name, template.read_bytes())]
    request = dict(mode='standard', expected_revision=0)
    first = client.post(INFO + '/preview', json=request).json()
    assert first['startup_signature'] == info['startup_signature']
    assert first['purpose_revision'] == info['purpose_revision'] == 0
    assert next(c['proposed'] for c in first['changes'] if c['id'] == 'purpose') == info['resolved_purpose']
    assert client.put('/api/projects/P1/report-workspace/purpose', json={
        'expected_revision': 0, 'text': 'Confirm {{product}} against {{specification}}.'}).is_success
    saved = client.get(INFO).json()
    second = client.post(INFO + '/preview', json=request).json()
    assert second['startup_signature'] == first['startup_signature']
    assert second['purpose_revision'] == saved['purpose_revision'] > 0
    assert next(c['proposed'] for c in second['changes'] if c['id'] == 'purpose') == saved['resolved_purpose']
    doc = Document(template)
    doc.add_paragraph('Replacement')
    doc.save(template)
    assert client.get(INFO).json()['startup_signature'] != first['startup_signature']
    assert client.post(url).status_code == client.get(url).status_code == 409
    assert len(opened) == 1
    assert client.get(BASE).json()['outputs'] == []


def test_standard_creates_only_a_working_copy_and_rejects_stale_template(lab):
    client = lab['client']
    template = _build_template(lab['template'])
    info = client.get(INFO)
    assert info.status_code == 200, info.text
    assert info.json()['template_name'] == template.name
    plan = preview(client, mode='standard', expected_revision=0)
    changed = Document(template)
    changed.add_paragraph('New template revision')
    changed.save(template)
    assert client.post(INFO + '/apply', json=plan).status_code == 409
    assert client.get(BASE).json()['outputs'] == []
    plan = preview(client, mode='standard', expected_revision=0)
    result = client.post(INFO + '/apply', json=plan)
    assert result.status_code == 200, result.text
    state = result.json()
    output = state['outputs'][-1]
    document = Document(BytesIO(client.get(output['download_url']).content))
    assert 'DL-2026-05-001' in document.sections[0].header._element.xml
    assert client.get('/api/projects/P1/report-workspace/current-report').json()['status'] == 'missing'
    assert client.post(INFO + '/apply', json=plan).status_code == 409


def set_confirmed(lab, confirmed):
    with lab['factory']() as session:
        session.execute(update(ProjectBasicInformationRecordModel).values(status='confirmed' if confirmed else 'draft'))
        session.execute(update(ConfirmedMatrixVersionModel).values(is_active_authority=confirmed))
        session.commit()


def test_start_at_registration_then_review_confirmed_information_and_matrix(lab):
    client = lab['client']
    _build_template(lab['template'])
    set_confirmed(lab, False)
    with lab['factory']() as session:
        LtrRecordRepository(session).create(LtrRecord('ltr', 'P1', 'DL-2026-05-001', LtrStatus.REGISTERED))
        session.commit()
    purpose = '/api/projects/P1/report-workspace/purpose'
    assert client.put(purpose, json={'expected_revision': 0, 'text': 'Check the first production lot.'}).is_success
    info = client.get(INFO).json()
    assert not info['basic_confirmed'] and not info['matrix_ready']
    plan = preview(client, mode='standard', expected_revision=0)
    response = client.post(INFO + '/apply', json=plan)
    assert response.is_success, response.text
    state = response.json()
    first = state['outputs'][-1]
    original = client.get(first['download_url']).content
    assert 'Check the first production lot.' in Document(BytesIO(original))._element.xml
    assert not client.get(INFO).json()['update_available']
    delivery = client.post(BASE + '/delivery/preview', json={
        'expected_revision': state['revision'], 'output_id': first['output_id'],
        'output_sha256': first['artifact']['sha256'], 'customer_output_id': None})
    assert delivery.is_success, delivery.text
    assert 'basic_information_pending' in {item['code'] for item in delivery.json()['issues']}
    request = dict(mode='update', expected_revision=state['revision'], output_id=first['output_id'])
    stale = preview(client, **request)
    set_confirmed(lab, True)
    assert client.get(INFO).json()['update_available']
    assert client.post(INFO + '/apply', json=stale).status_code == 409
    refreshed = preview(client, **request)
    assert any(key.startswith('matrix') for key in refreshed['selected'])
    applied = client.post(INFO + '/apply', json=refreshed)
    assert applied.is_success, applied.text
    latest = applied.json()['outputs'][-1]
    assert latest['parent_output_id'] == first['output_id']
    assert client.get(first['download_url']).content == original
    assert not client.get(INFO).json()['update_available']
    assert 'Check the first production lot.' in Document(BytesIO(client.get(latest['download_url']).content))._element.xml


def test_similar_retains_the_original_and_excludes_old_results(lab):
    client = lab['client']
    template = _build_template(lab['template'])
    history = Document(template)
    history.sections[0].header.paragraphs[0].text = 'DL-2025-03-099'
    history.sections[0].footer.paragraphs[0].text = 'E-3707'
    history.add_paragraph('Obsolete measurement 97531')
    data = BytesIO()
    history.save(data)
    retained = upload(lab, role='layout_reference', content=data.getvalue()).json()
    source = retained['sources'][0]
    plan = preview(client, mode='similar', source_id=source['source_id'], expected_revision=retained['revision'])
    response = client.post(INFO + '/apply', json=plan)
    assert response.is_success, response.text
    output = response.json()['outputs'][-1]
    assert output['base_source_id'] == source['source_id']
    assert [item['source_id'] for item in response.json()['sources']] == [source['source_id']]
    assert client.get(source['download_url']).content == data.getvalue()
    document = Document(BytesIO(client.get(output['download_url']).content))
    assert '97531' not in document._element.xml
    assert 'DL-2025-03-099' not in document.sections[0].header._element.xml
    newer = upload(lab, role='layout_reference', revision=response.json()['revision']).json()
    check = client.post(BASE + '/delivery/preview', json={
        'expected_revision': newer['revision'], 'output_id': output['output_id'],
        'output_sha256': output['artifact']['sha256'], 'customer_output_id': None})
    assert check.is_success, check.text
    blockers = {item['code'] for item in check.json()['issues']}
    assert 'inherited_content' in blockers
    assert 'source_unavailable' not in blockers
    review = client.get(BASE + f"/outputs/{output['output_id']}/document-review",
                        params={'expected_revision': newer['revision']}).json()
    region = next(item for item in review['regions'] if item['status'] != 'conflict')
    decision = client.post(BASE + '/document-review/regions', json={
        'expected_revision': newer['revision'], 'output_id': output['output_id'],
        'output_sha256': output['artifact']['sha256'], 'review_sha256': review['review_sha256'],
        'confirmed_by': 'Tester', 'decisions': [{'region_id': region['region_id'],
            'region_sha256': region['sha256'], 'source_id': newer['sources'][-1]['source_id'],
            'locator': 'Page one', 'reason': 'A different layout is still not project evidence'}]})
    assert decision.status_code == 422
    assert 'current project evidence' in decision.text


def test_registration_alone_is_sufficient_without_any_basic_record(lab):
    client = lab['client']
    _build_template(lab['template'])
    url = INFO.replace('/P1/', '/P2/')
    number = 'DL-2026-05-002'
    with lab['factory']() as session:
        ProjectRepository(session).create(Project(project_id='P2', project_no=number,
                                                  product_name='New connector', requestor='Owner'))
        LtrRecordRepository(session).create(LtrRecord('ltr2', 'P2', number, LtrStatus.REGISTERED))
        SampleInfoRepository(session).create(SampleInfo('sample2', 'P2', 'New connector', 'PN-987654'))
        SampleInfoRepository(session).create(SampleInfo('sample3', 'P2', 'Second connector', 'PN-234567',
                                                       plating='Selective gold', row_index=1))
        session.commit()
    info = client.get(url)
    assert info.is_success, info.text
    assert not info.json()['basic_confirmed'] and not info.json()['matrix_ready']
    request = dict(mode='standard', expected_revision=0)
    response = client.post(url + '/preview', json=request)
    assert response.is_success, response.text
    plan = response.json()
    result = client.post(url + '/apply', json=dict(**request, preview_sha256=plan['preview_sha256'],
        selected=[item['id'] for item in plan['changes'] if item['default']]))
    assert result.is_success, result.text
    output = result.json()['outputs'][-1]
    document = Document(BytesIO(client.get(output['download_url']).content))
    assert number in document.sections[0].header._element.xml
    assert 'PN-987654' in document._element.xml
    assert 'Selective gold' in document._element.xml


def test_existing_project_report_can_keep_every_manual_value_and_repeat_review(lab):
    client = lab['client']
    _build_template(lab['template'])
    retained = upload(lab).json()
    state = client.post(BASE + '/base', json={'expected_revision': retained['revision'],
        'source_id': retained['sources'][0]['source_id']}).json()
    original = client.get(state['outputs'][-1]['download_url']).content
    for _ in range(2):
        request = preview(client, mode='update', expected_revision=state['revision'],
                          output_id=state['outputs'][-1]['output_id'])
        response = client.post(INFO + '/apply', json={**request, 'selected': []})
        assert response.is_success, response.text
        state = response.json()
        assert len(state['outputs']) == 2
        assert client.get(state['outputs'][-1]['download_url']).content == original
        assert not client.get(INFO).json()['update_available']
