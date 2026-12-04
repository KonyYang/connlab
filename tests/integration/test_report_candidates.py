"""Discovery reads real Word candidates without changing the project's report."""
from io import BytesIO

from docx import Document
from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from backend.api.routes_project_library import get_configured_library
from backend.api.routes_report_candidates import router
from backend.application.project_library.configured_folders import ConfiguredFolderCatalog, ConfiguredFolderLibrary
from backend.infrastructure.project_library.search_files import SearchFiles
from backend.infrastructure.storage.repositories.material_archive import MaterialArchiveRepository
from tests.integration.test_internal_report_generation_api import lab, official_report
from tests.integration.test_report_authoring_api import BASE, docx_bytes
from tests.unit.test_test_report_document_gateway import _build_template


URL = BASE + '/report-candidates'


@pytest.fixture
def discovery(lab):
    app = FastAPI()
    app.include_router(router, prefix='/api/projects/{project_id}/report-workspace/authoring')
    app.dependency_overrides.update(lab['client'].app.dependency_overrides)
    root = lab['root'] / 'library'
    root.mkdir()
    with lab['factory']() as session:
        store = MaterialArchiveRepository(session)
        catalog = ConfiguredFolderCatalog(store, [('materials', root, True)])
        files = SearchFiles(exclude_internal=True)
        library = ConfiguredFolderLibrary(catalog, files, None, None)
        app.dependency_overrides[get_configured_library] = lambda: library

        def index(folder):
            store.index_directory(folder, 'DL-2024-03-012', 'Orion connectors', files.scan(folder)[0])

        with TestClient(app) as client:
            yield client, root, index


def retain(client, scope, row, revision=0):
    return client.post(URL + '/retain', json={'scope': scope, 'candidate_id': row['candidate_id'],
                                            'expected_revision': revision})


def test_project_discovery_verifies_word_identity_and_only_retains_the_selected_original(lab, discovery):
    client, _, _ = discovery
    report, root = official_report(lab)
    report.write_bytes(docx_bytes())
    for name, content in [('backup/Report.docx', docx_bytes()), ('Report-CR-review.docx', docx_bytes()),
                          ('~$Report.docx', docx_bytes()), ('Report_bak.docx', docx_bytes()),
                          ('customer/Report.docx', docx_bytes()), ('invalid.docx', b'not Word'),
                          ('DL-2026-05-001 Report.docx', docx_bytes('DL-2024-03-012'))]:
        path = root / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(content)
    before = lab['client'].get(BASE).json()
    response = client.get(URL, params={'scope': 'project'})
    assert response.status_code == 200, response.text
    assert [item['file_name'] for item in response.json()['items']] == [report.name], response.json()
    assert lab['client'].get(BASE).json() == before
    row = response.json()['items'][0]
    result = retain(client, 'project', row)
    assert result.status_code == 200, result.text
    source = lab['client'].get(BASE).json()['sources'][0]
    assert source['role'] == 'original' and source['source_id'] == result.json()['source_id']
    assert lab['client'].get(BASE).json()['outputs'] == []
    assert retain(client, 'project', row).status_code == 409
    assert retain(client, 'project', row, result.json()['revision']).json() == result.json()
    report.write_bytes(docx_bytes('DL-2024-03-012'))
    assert retain(client, 'project', row, result.json()['revision']).status_code == 409
    continued = lab['client'].post(BASE + '/base', json={
        'source_id': source['source_id'], 'expected_revision': result.json()['revision']})
    assert continued.status_code == 200, continued.text
    assert continued.json()['base_source_id'] == source['source_id']


def test_library_filters_use_index_and_real_word_content_and_reject_stale_choices(lab, discovery):
    client, root, index = discovery
    folder = root / 'reference'
    folder.mkdir()
    path = folder / 'Reviewed.docx'
    doc = Document(BytesIO(docx_bytes('DL-2024-03-012')))
    doc.add_paragraph('Thermal cycling to EIA-364-32')
    doc.save(path)
    index(folder)
    (folder / 'Not indexed.docx').write_bytes(path.read_bytes())
    filters = dict(scope='library', product_series='orion', test_type='thermal cycling',
                   standard='EIA-364-32', report_number='2024-03')
    response = client.get(URL, params=filters)
    assert response.status_code == 200, response.text
    row, = response.json()['items']
    assert row['origin'] == 'materials' and row['report_number'] == 'DL-2024-03-012'
    assert not client.get(URL, params={**filters, 'standard': 'unrelated'}).json()['items']
    assert retain(client, 'project', row).status_code == 409
    doc.add_paragraph('Revised')
    doc.save(path)
    assert retain(client, 'library', row).status_code == 409
    assert not lab['client'].get(BASE).json()['sources']
    fresh, = client.get(URL, params=filters).json()['items']
    saved = retain(client, 'library', fresh)
    assert saved.status_code == 200, saved.text
    state = lab['client'].get(BASE).json()
    assert not state['outputs']
    source, = state['sources']
    assert source['role'] == 'layout_reference'
    assert lab['client'].get(source['download_url']).content == path.read_bytes()
    assert str(root) not in str(response.json())
    _build_template(lab['template'])
    preview = lab['client'].post(BASE + '/project-information/preview', json={
        'mode': 'similar', 'expected_revision': state['revision'], 'source_id': source['source_id']})
    assert preview.status_code == 200, preview.text
    assert not lab['client'].get(BASE).json()['outputs']


def test_library_pages_bound_word_reads_and_reuse_verified_versions(discovery, monkeypatch):
    from backend.infrastructure.office.report_authoring import candidate_word

    client, root, index = discovery
    folder = root / 'many'
    folder.mkdir()
    content = docx_bytes('DL-2024-03-012')
    for number in range(45):
        (folder / f'Report {number:02}.docx').write_bytes(content)
    last = Document(BytesIO(content))
    last.add_paragraph('GS-TEST-42')
    last.save(folder / 'Report 44.docx')
    index(folder)
    reads = []
    original = candidate_word.inspect_upload

    def record(*args, **kwargs):
        reads.append(args[0])
        return original(*args, **kwargs)

    monkeypatch.setattr(candidate_word, 'inspect_upload', record)
    params = dict(scope='library', limit=10)
    page = client.get(URL, params=params).json()
    assert len(page['items']) == len(reads) == 10
    assert client.get(URL, params=params).json() == page
    assert len(reads) == 10
    names = []
    while True:
        names.extend(row['file_name'] for row in page['items'])
        if page['next_offset'] is None:
            break
        page = client.get(URL, params={**params, 'offset': page['next_offset']}).json()
    assert len(set(names)) == len(reads) == 45
    filtered = {**params, 'standard': 'GS-TEST-42'}
    first = client.get(URL, params=filtered).json()
    assert not first['items'] and first['next_offset'] == 40
    more = client.get(URL, params={**filtered, 'offset': first['next_offset']}).json()
    assert [item['file_name'] for item in more['items']] == ['Report 44.docx']
    before = len(reads)
    assert client.get(URL, params=filtered).json() == first
    assert len(reads) == before


def test_unlinked_project_and_untrusted_index_entries_never_expand_the_read_boundary(lab, discovery):
    client, root, _ = discovery
    unavailable = client.get(URL, params={'scope': 'project'}).json()
    assert unavailable['items'] == [] and unavailable['warnings']
    outside = root / 'outside.docx'
    outside.write_bytes(docx_bytes())
    folder = root / 'indexed'
    folder.mkdir()
    with lab['factory']() as session:
        MaterialArchiveRepository(session).index_directory(folder, 'DL-2026-05-001', 'Indexed', [
            dict(name=outside.name, relative_path='../outside.docx')])
    assert client.get(URL, params={'scope': 'library'}).json()['items'] == []
    assert client.post(URL + '/retain', json=dict(scope='library', candidate_id='0' * 129,
                       expected_revision=0, relative_path=str(outside))).status_code == 422
    assert not lab['client'].get(BASE).json()['sources']


def test_configured_project_root_is_distinct_and_does_not_offer_interim_deliveries(lab):
    report, root = official_report(lab)
    report.write_bytes(docx_bytes())
    interim = root / 'Interim Reports' / 'R0001'
    interim.mkdir(parents=True)
    (interim / 'Internal Report.docx').write_bytes(docx_bytes())
    customer = Document(BytesIO(docx_bytes()))
    customer.sections[0].footer.paragraphs[0].text = 'E-4515'
    customer.save(root / 'Renamed.docx')
    with lab['factory']() as session:
        MaterialArchiveRepository(session).index_directory(
            root, 'DL-2026-05-001', 'Existing project', SearchFiles(exclude_internal=True).scan(root)[0])
    app = FastAPI()
    app.include_router(router, prefix='/api/projects/{project_id}/report-workspace/authoring')
    app.dependency_overrides.update(lab['client'].app.dependency_overrides)
    with TestClient(app) as client:
        response = client.get(URL, params={'scope': 'library'})
        assert response.status_code == 200, response.text
        assert [(row['origin'], row['file_name']) for row in response.json()['items']] == [('projects', report.name)]
