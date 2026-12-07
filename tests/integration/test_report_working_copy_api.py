"""All selected-copy edits share one durable lineage, never the official file."""
from hashlib import sha256
from io import BytesIO
import json
from types import SimpleNamespace
import shutil

from docx import Document

from backend.api import dependencies as deps
from backend.infrastructure.office.test_report_document_gateway import TestReportDocumentGateway
from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
from tests.integration.test_report_section_draft_api import section_lab, lab
from tests.integration.test_internal_report_generation_api import official_report
from tests.integration.test_report_authoring_api import docx_bytes


BASE = '/api/projects/P1/report-workspace/authoring'
SOURCE = '/api/projects/P1/report-workspace/update-source'


def adopt(lab):
    source = lab['client'].get(SOURCE).json()
    response = lab['client'].post(BASE + '/working-copy/adopt', json={
        'expected_revision': 0, 'source_sha256': source['file_sha256'],
        'source_mode': source['mode']})
    assert response.status_code == 200, response.text
    return response.json()


def test_adopt_official_then_llcr_updates_only_selected_copy_and_survives_reload(section_lab):
    lab = section_lab
    official, local = official_report(lab)
    official.write_bytes(docx_bytes())
    before = official.read_bytes()
    state = adopt(lab)
    first = state['outputs'][-1]
    updated = lab['client'].post(BASE + '/working-copy/llcr', json={
        'expected_revision': state['revision'], 'expected_sha256': first['artifact']['sha256'],
        'dataset_revision_id': 'dataset-1'})
    assert updated.status_code == 200, updated.text
    state = updated.json()
    output = state['outputs'][-1]
    assert output['parent_output_id'] == first['output_id']
    document = Document(BytesIO(lab['client'].get(output['download_url']).content))
    assert 'Confirmed LLCR results' in [p.text for p in document.paragraphs]
    assert lab['client'].get(BASE).json()['outputs'][-1] == output
    assert official.read_bytes() == before
    assert not (local / 'History').exists()
    assert lab['client'].get(SOURCE).json()['file_sha256'] == sha256(before).hexdigest()
    assert lab['client'].get(first['download_url']).status_code == 200


def test_stale_working_copy_and_changed_adoption_source_do_not_advance(section_lab):
    lab = section_lab
    source = lab['client'].get(SOURCE).json()
    response = lab['client'].post(BASE + '/working-copy/adopt', json={
        'expected_revision': 0, 'source_sha256': '0' * 64, 'source_mode': source['mode']})
    assert response.status_code == 409
    assert lab['client'].get(BASE).json()['revision'] == 0
    state = adopt(lab)
    before = lab['original'].read_bytes()
    response = lab['client'].post(BASE + '/working-copy/llcr', json={
        'expected_revision': state['revision'], 'expected_sha256': '0' * 64,
        'dataset_revision_id': 'dataset-1'})
    assert response.status_code == 409
    assert lab['client'].get(BASE).json() == state
    assert lab['original'].read_bytes() == before


def test_equipment_chains_after_llcr_without_switching_source(section_lab, monkeypatch):
    lab = section_lab
    catalog = lab['root'] / 'catalog.xls'
    catalog.write_bytes(b'isolated calibration boundary')
    reader = SimpleNamespace(read_equipment_calibrations=lambda: SimpleNamespace(resource_path=catalog, rows=(
        SimpleNamespace(equipment_id='DG-Q-0033', equipment_name='Meter', manufacturer='Maker',
            last_calibration_date='2026-01-01', calibration_due_date='2027-01-01', source_sheet='All'),)))
    monkeypatch.setattr(deps, 'ExternalExcelReadService', lambda resources: reader)
    def update(*, source_path, output_path, rows):
        document = Document(source_path)
        document.add_paragraph('Equipment: ' + rows[0].id_number)
        document.save(output_path)
        return output_path
    monkeypatch.setattr(lab['writer'], 'synchronize_equipment_list', update, raising=False)
    state = adopt(lab)
    before = lab['original'].read_bytes()
    state = lab['client'].post(BASE + '/working-copy/llcr', json={
        'expected_revision': state['revision'], 'expected_sha256': state['outputs'][-1]['artifact']['sha256'],
        'dataset_revision_id': 'dataset-1'}).json()
    first = state['outputs'][-1]
    data = {'expected_revision': state['revision'], 'expected_sha256': first['artifact']['sha256']}
    missing = lab['client'].post(BASE + '/working-copy/equipment', data=data)
    assert missing.status_code == 200, missing.text
    assert missing.json()['status'] == 'source_required'
    assert lab['client'].get(BASE).json()['revision'] == state['revision']
    result = lab['client'].post(BASE + '/working-copy/equipment', data={**data, 'references_text': 'DG-Q-0033'})
    assert result.status_code == 200, result.text
    output = result.json()['outputs'][-1]
    assert output['parent_output_id'] == first['output_id']
    text = '\n'.join(p.text for p in Document(BytesIO(lab['client'].get(output['download_url']).content)).paragraphs)
    assert 'Confirmed LLCR results' in text and 'Equipment: DG-Q-0033' in text
    assert lab['original'].read_bytes() == before
    assert lab['client'].get(SOURCE).json()['file_sha256'] == sha256(before).hexdigest()


def test_unchanged_equipment_rows_still_retain_the_new_selection(section_lab, monkeypatch):
    lab = section_lab
    monkeypatch.setattr(deps, 'get_tools_equipment_report_service', lambda session: SimpleNamespace(
        update=lambda **values: (shutil.copy2(values['source_path'], values['output_path']) and
            SimpleNamespace(statistics={'filled': 1, 'unmatched': [], 'incomplete': [], 'expired': []}))))
    state = adopt(lab)
    before = state['outputs'][-1]['artifact']['sha256']
    response = lab['client'].post(BASE + '/working-copy/equipment', data={
        'expected_revision': state['revision'], 'expected_sha256': before, 'references_text': 'DG-Q-0033'})
    assert response.status_code == 200, response.text
    current = lab['client'].get(BASE).json()
    assert current['outputs'][-1]['evidence']['references_text'] == 'DG-Q-0033'
    assert current['outputs'][-1]['artifact']['sha256'] == before
    again = lab['client'].post(BASE + '/working-copy/equipment', data={
        'expected_revision': current['revision'], 'expected_sha256': before})
    assert again.status_code == 200, again.text
    assert again.json() == current


def test_inspect_equipment_docx_only_returns_unique_ids(section_lab):
    state = adopt(section_lab)
    selection = Document()
    selection.add_paragraph('Equipment selection notice about DG-Q-0033')
    selection.add_paragraph('q-0033, DG-Q-0033')
    selection.add_table(rows=1, cols=1).cell(0, 0).text = 'DG-L-0002'
    content = BytesIO()
    selection.save(content)
    client = section_lab['client']

    response = client.post(BASE + '/working-copy/equipment/inspect',
                           files={'file': ('EquipmentID.docx', content.getvalue())})

    assert response.status_code == 200, response.text
    assert response.json() == {'ids': ['DG-Q-0033', 'DG-L-0002']}
    assert client.get(BASE).json() == state


def test_report_equipment_ids_override_project_seed_and_clear_the_word_table(section_lab, monkeypatch):
    official, local = official_report(section_lab)
    document = Document(BytesIO(docx_bytes()))
    document.add_paragraph('7. EQUIPMENTS')
    table = document.add_table(rows=1, cols=5)
    for cell, heading in zip(table.rows[0].cells, ('Item', 'Manufacturer', 'ID Number', 'Last Cal.', 'Cal. Due')):
        cell.text = heading
    document.save(official)
    original = official.read_bytes()
    selection = local / 'EquipmentID.docx'
    document = Document()
    document.add_paragraph('DG-Q-0001')
    document.save(selection)
    selection_before = selection.read_bytes()

    catalog = section_lab['root'] / 'catalog.xls'
    catalog.write_bytes(b'calibration boundary')
    calibration = SimpleNamespace(equipment_id='DG-Q-0033', equipment_name='Meter', manufacturer='Maker',
        last_calibration_date='2025-03', calibration_due_date='2025-04-01', source_sheet='All')
    misleading = SimpleNamespace(equipment_id='DG-Q-0100', equipment_name='Reference to DG-Q-0033',
        manufacturer='Other brand', last_calibration_date='2025-01-01', calibration_due_date='2099-01-01', source_sheet='All')
    reader = SimpleNamespace(read_equipment_calibrations=lambda: SimpleNamespace(resource_path=catalog, rows=(misleading, calibration)))
    monkeypatch.setattr(deps, 'ExternalExcelReadService', lambda resources: reader)
    monkeypatch.setattr(section_lab['writer'], 'synchronize_equipment_list',
                        TestReportDocumentGateway().synchronize_equipment_list, raising=False)
    state = adopt(section_lab)
    client = section_lab['client']

    def seed(current):
        return client.get(BASE + '/working-copy/equipment', params={'expected_revision': current['revision']})

    def update(current, ids):
        return client.post(BASE + '/working-copy/equipment', data={
            'expected_revision': current['revision'],
            'expected_sha256': current['outputs'][-1]['artifact']['sha256'],
            'report_ids': json.dumps(ids),
        })

    assert seed(state).json() == {'ids': ['DG-Q-0001']}
    assert update(state, ['Q-0033extra']).status_code == 422
    assert client.get(BASE).json() == state
    response = update(state, ['q-0033', 'DG-Q-0033', 'DG-L-0002'])
    assert response.status_code == 200, response.text
    current = response.json()
    output = current['outputs'][-1]
    actual = Document(BytesIO(client.get(output['download_url']).content)).tables[-1]
    assert [tuple(cell.text for cell in row.cells[:4]) for row in actual.rows[1:]] == [
        ('Meter', 'Maker', 'DG-Q-0033', '2025-03'), ('', '', 'DG-L-0002', '')]
    assert output['evidence']['statistics']['expired'] == ['DG-Q-0033']
    assert output['evidence']['statistics']['unmatched'] == ['DG-L-0002']
    assert 'last_calibration' in output['evidence']['statistics']['cell_issues']['DG-Q-0033']
    assert update(state, ['DG-Q-0001']).status_code == 409

    llcr = client.post(BASE + '/working-copy/llcr', json={
        'expected_revision': current['revision'], 'expected_sha256': output['artifact']['sha256'],
        'dataset_revision_id': 'dataset-1',
    })
    assert llcr.status_code == 200, llcr.text
    current = llcr.json()
    assert current['outputs'][-1]['operation'] == 'llcr_update'
    repeated = update(current, ['DG-Q-0033', 'DG-L-0002'])
    assert repeated.status_code == 200, repeated.text
    assert repeated.json() == current

    response = update(current, [])
    assert response.status_code == 200, response.text
    cleared = response.json()
    output = cleared['outputs'][-1]
    assert len(Document(BytesIO(client.get(output['download_url']).content)).tables[-1].rows) == 1
    assert seed(cleared).json() == {'ids': []}
    repeated = client.post(BASE + '/working-copy/equipment', data={
        'expected_revision': cleared['revision'], 'expected_sha256': output['artifact']['sha256']})
    assert repeated.status_code == 200, repeated.text
    assert repeated.json() == cleared
    assert official.read_bytes() == original
    assert selection.read_bytes() == selection_before
    assert catalog.read_bytes() == b'calibration boundary'


def test_equipment_word_commit_rejects_a_late_calibration_change(lab, monkeypatch):
    official, _ = official_report(lab)
    document = Document(BytesIO(docx_bytes()))
    document.add_paragraph('7. EQUIPMENTS')
    table = document.add_table(rows=1, cols=5)
    for cell, heading in zip(table.rows[0].cells, ('Item', 'Manufacturer', 'ID Number', 'Last Cal.', 'Cal. Due')):
        cell.text = heading
    document.save(official)
    original = official.read_bytes()
    client = lab['client']
    sync = client.post(BASE + '/live/sync', json={})
    assert sync.status_code == 200, sync.text
    state = sync.json()
    assert state['live']['status'] == 'current'
    catalog = lab['root'] / 'catalog.xls'
    catalog.write_bytes(b'calibration before staging')
    reader = SimpleNamespace(read_equipment_calibrations=lambda: SimpleNamespace(resource_path=catalog, rows=()))
    monkeypatch.setattr(deps, 'ExternalExcelReadService', lambda resources: reader)
    monkeypatch.setattr(lab['writer'], 'synchronize_equipment_list',
                        TestReportDocumentGateway().synchronize_equipment_list, raising=False)
    save = ReportAuthoringRepository.save_with_file

    def modify_catalog_before_write(repository, next_state, expected_revision, write):
        if next_state.outputs[-1]['operation'] == 'equipment_update':
            catalog.write_bytes(b'calibration changed after staging')
        return save(repository, next_state, expected_revision, write)

    monkeypatch.setattr(ReportAuthoringRepository, 'save_with_file', modify_catalog_before_write)
    response = client.post(BASE + '/working-copy/equipment', data={
        'expected_revision': state['revision'], 'expected_sha256': state['outputs'][-1]['artifact']['sha256'],
        'report_ids': '["DG-Q-0033"]',
    })
    assert response.status_code == 409, response.text
    assert 'calibration workbook' in response.json()['detail']
    assert official.read_bytes() == original
    assert client.get(BASE).json()['revision'] == state['revision']
