"""Create and bind a new formal Word revision without changing the previous report."""
from docx import Document
import pytest
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.api import dependencies as deps
from backend.infrastructure.office.report_authoring.live_files import LiveReportFiles
from tests.integration.test_customer_download_content_api import WordBoundary

from tests.integration.test_live_report import BASE, LIVE, lab, official_report, ok, sync
from tests.unit.report_authoring.test_word_headers import form


@pytest.fixture
def project_revision(lab):
    path, _ = official_report(lab)
    doc = Document()
    section = doc.sections[0]
    section.different_first_page_header_footer = True
    section.footer.paragraphs[0].text = 'E-3707'
    section.header.paragraphs[0].text = 'Report No. DL-2026-05-001'
    table = form(section.first_page_header, 'DL-2026-05-001')
    table.cell(1, 1).text = '31/Aug/2025'
    table.cell(1, 2).text = '25/Jun/2025-25/Aug/2025'
    doc.add_paragraph('1. PURPOSE')
    doc.add_paragraph('Retain the existing test content.')
    doc.add_paragraph('8. REVISION RECORD')
    table = doc.add_table(rows=3, cols=4)
    for cell, val in zip(table.rows[0].cells, ('Revision\nLevel', 'Affected\nPages', 'Description', 'Revision\nDate')):
        cell.text = val
    for cell, val in zip(table.rows[1].cells, ('A', 'All', 'Original Release', '31/Aug/2025')):
        cell.text = val
    doc.add_paragraph('Note: Each new revision replaces/supersedes all previous revisions.')
    doc.add_paragraph('*** End of Report ***')
    doc.save(path)
    customer = path.with_name('DL-2026-05-001-CR Old Connector Qualification Testing Report_Customer_Rev_A.docx')
    customer.write_bytes(b'previous customer file')
    state = sync(lab['client'])
    return path, customer, state


def _selection(state):
    return dict(expected_revision=state['revision'], output_id=state['outputs'][-1]['output_id'])


def _revision(state, preview, **fields):
    return {**_selection(state), 'preview_sha256': preview['preview_sha256'], 'affected_pages': 'All',
            'description': 'Add the Dust test item and result of Group F', 'revision_date': '2025-12-18', **fields}


def test_successor_preserves_previous_word_and_customer_and_updates_history(lab, project_revision):
    client = lab['client']
    path, customer, state = project_revision
    state = ok(client.post(LIVE + '/backup', json={'expected_revision': state['revision']}))
    original = path.read_bytes()
    preview = ok(client.post(LIVE + '/revision/preview', json=_selection(state)))
    assert preview['current_level'] == 'A' and preview['next_level'] == 'B'
    assert preview['source_file_name'] == path.name
    assert preview['target_file_name'] == path.name.replace('_Rev_A.docx', '_Rev_B.docx')
    assert preview['customer_file_name'] == customer.name.replace('_Rev_A.docx', '_Rev_B.docx')
    assert preview['dates_tested'] == '25/Jun/2025-25/Aug/2025'
    assert not path.with_name(preview['target_file_name']).exists()

    request = _revision(state, preview, dates_tested='25/Jun/2025-27/Oct/2025')
    created = ok(client.post(LIVE + '/revision/create', json=request))
    assert created['live']['file_name'] == preview['target_file_name']
    assert created['live']['status'] == 'current'
    assert created['live']['customer_target'] is None
    assert created['outputs'][-1]['parent_output_id'] == state['outputs'][-1]['output_id']
    assert path.read_bytes() == original and customer.read_bytes() == b'previous customer file'

    revised_path = path.with_name(preview['target_file_name'])
    word = Document(revised_path)
    cover = word.sections[0].first_page_header.tables[0]
    assert [cell.text for cell in cover.rows[1].cells[:3]] == [
        'DL-2026-05-001 Rev. B', '18/Dec/2025', '25/Jun/2025-27/Oct/2025']
    assert word.sections[0].header.paragraphs[0].text == 'Report No. DL-2026-05-001 Rev. B'
    assert [p.text for p in word.paragraphs][1] == 'Retain the existing test content.'
    assert [[cell.text for cell in row.cells] for row in word.tables[0].rows[1:]] == [
        ['A', 'All', 'Original Release', '31/Aug/2025'],
        ['B', 'All', 'Add the Dust test item and result of Group F', '18/Dec/2025'],
    ]
    assert word.paragraphs[-1].text == '*** End of Report ***'
    assert client.post(LIVE + '/revision/create', json=request).status_code == 409
    assert client.post(LIVE + '/restore', json={**_selection(created), 'output_id': state['outputs'][-1]['output_id']}).status_code == 409
    assert client.get(state['outputs'][-1]['download_url']).content == original
    history = {version['output_id']: version for version in created['live']['versions']}
    assert history[state['outputs'][-1]['output_id']]['file_name'] == path.name
    assert history[state['outputs'][-1]['output_id']]['can_restore'] is False
    backup = next(version for version in created['live']['versions'] if version['reason'] == 'Manual backup')
    assert backup['file_name'] == path.name and backup['can_restore'] is False
    assert history[created['outputs'][-1]['output_id']]['can_restore'] is True

    # The next revision can append to a full table without disturbing A or B.
    next_preview = ok(client.post(LIVE + '/revision/preview', json=_selection(created)))
    latest = ok(client.post(LIVE + '/revision/create', json=_revision(created, next_preview,
                     revision_date='2025-12-19', description='Another documented change')))
    third = Document(path.with_name(latest['live']['file_name']))
    assert third.tables[0].rows[-1].cells[0].text == 'C'
    assert third.sections[0].first_page_header.tables[0].cell(1, 2).text == '25/Jun/2025-27/Oct/2025'
    assert path.read_bytes() == original and customer.read_bytes() == b'previous customer file'


def test_revision_collision_and_ordinary_chapter_edit_preserve_prior_word(lab, project_revision):
    client = lab['client']
    path, _, state = project_revision
    original = path.read_bytes()
    preview = ok(client.post(LIVE + '/revision/preview', json=_selection(state)))
    url = BASE + f"/outputs/{state['outputs'][-1]['output_id']}/chapters"
    chapter = next(c for c in ok(client.get(url, params={'expected_revision': state['revision']}))['chapters']
                   if c['number'] == 8)
    block = chapter['blocks'][0]
    edited = [*block['rows'][:-1], ['B', 'All', 'An attempted edit', '18/Dec/2025']]
    ordinary = {'expected_revision': state['revision'], 'chapter_id': chapter['id'],
                'edits': [{'id': block['id'], 'rows': edited}]}
    assert client.post(url, json=ordinary).status_code in (409, 422)
    assert path.read_bytes() == original

    occupied = path.with_name(preview['target_file_name'])
    occupied.write_bytes(b'Operator-owned target')
    assert client.post(LIVE + '/revision/create', json=_revision(state, preview)).status_code == 409
    assert occupied.read_bytes() == b'Operator-owned target' and path.read_bytes() == original

    assert sync(client)['live']['file_name'] == path.name


def test_interrupted_revision_keeps_original_bound_and_never_reuses_unconfirmed_output(
        lab, project_revision, monkeypatch):
    client = lab['client']
    path, _, state = project_revision
    original = path.read_bytes()
    preview = ok(client.post(LIVE + '/revision/preview', json=_selection(state)))
    expected = path.with_name(preview['target_file_name'])
    request = _revision(state, preview)
    commit = Session.commit

    def interrupted(session):
        if expected.exists():
            raise SQLAlchemyError('Isolated revision commit interruption')
        return commit(session)

    with monkeypatch.context() as patch:
        patch.setattr(Session, 'commit', interrupted)
        assert client.post(LIVE + '/revision/create', json=request).status_code == 409
    interrupted_bytes = expected.read_bytes()
    assert sync(client)['live']['file_name'] == path.name
    assert client.post(LIVE + '/revision/create', json=request).status_code == 409
    assert expected.read_bytes() == interrupted_bytes and path.read_bytes() == original


def test_customer_conversion_and_check_bind_only_the_current_revision(lab, project_revision, monkeypatch):
    path, customer_a, state = project_revision
    client = lab['client']
    converter = WordBoundary()
    monkeypatch.setattr(deps, 'CustomerReportDocumentGateway', lambda: converter)
    (lab['settings'].templates_dir / 'E-4515 Customer Report.docx').write_bytes(b'Word boundary')
    preview = ok(client.post(LIVE + '/revision/preview', json=_selection(state)))
    current = ok(client.post(LIVE + '/revision/create', json=_revision(state, preview)))
    request = {**_selection(current), 'output_sha256': current['outputs'][-1]['artifact']['sha256'],
               'select_samples': True}
    inspected = ok(client.post(BASE + '/customer/inspect', json=request))
    target = inspected['customer_destination']
    assert target['file_name'] == preview['customer_file_name']
    assert target['existing_sha256'] is None
    created = ok(client.post(BASE + '/customer/generate', json={
        **request, 'customer_decisions': inspected['decisions'], 'customer_destination_token': target['token'],
    }))
    customer = created['customer_outputs'][-1]
    assert customer['parent_output_id'] == current['outputs'][-1]['output_id']
    assert created['live']['customer_target']['file_name'] == target['file_name']
    assert customer_a.read_bytes() == b'previous customer file'

    opened = []
    monkeypatch.setattr(LiveReportFiles, 'open_editable', lambda self, target: opened.append(target))
    assert client.post(BASE + f"/outputs/{customer['output_id']}/open").is_success
    assert opened == [path.with_name(target['file_name'])]
    checked = ok(client.post(BASE + '/customer/check', json={
        'expected_revision': created['revision'], 'output_id': customer['output_id'],
        'output_sha256': customer['artifact']['sha256'],
    }))
    assert checked['customer_outputs'][-1]['audit']
    delivery = ok(client.get(BASE + '/delivery'))
    assert delivery['customer_output_id'] == customer['output_id']
    assert all(issue['code'] != 'project_report_changed' for issue in delivery['issues'])
    assert customer_a.read_bytes() == b'previous customer file'


@pytest.mark.parametrize('active_even_pages', [True, False])
def test_revision_checks_registered_number_in_all_active_continuation_headers(
        lab, project_revision, active_even_pages):
    path, _, _ = project_revision
    document = Document(path)
    document.settings.odd_and_even_pages_header_footer = active_even_pages
    document.sections[0].even_page_header.paragraphs[0].text = 'LTR: DL-2026-05-001'
    document.save(path)
    original = path.read_bytes()
    client = lab['client']
    state = sync(client)
    response = client.post(LIVE + '/revision/preview', json=_selection(state))
    if active_even_pages:
        assert response.status_code == 422
        assert 'continuation header' in response.json()['detail']
    else:
        assert ok(response)['next_level'] == 'B'
    assert path.read_bytes() == original
    assert not path.with_name(path.name.replace('_Rev_A.docx', '_Rev_B.docx')).exists()


def test_selected_revision_level_must_be_newer_and_match_the_reviewed_destination(lab, project_revision):
    client = lab['client']
    path, customer, state = project_revision
    original = path.read_bytes()
    request = _selection(state)
    proposed = ok(client.post(LIVE + '/revision/preview', json=request))
    assert proposed['next_level'] == 'B'
    selected = ok(client.post(LIVE + '/revision/preview', json={**request, 'revision_level': ' d '}))
    assert selected['next_level'] == 'D'
    assert selected['target_file_name'] == path.name.replace('_Rev_A.docx', '_Rev_D.docx')
    assert selected['customer_file_name'] == customer.name.replace('_Rev_A.docx', '_Rev_D.docx')

    for invalid in ('A', 'D4', '', 'Ｄ'):
        assert client.post(LIVE + '/revision/preview', json={**request, 'revision_level': invalid}).status_code == 422
    stale = client.post(LIVE + '/revision/create', json=_revision(state, proposed, revision_level='D'))
    assert stale.status_code == 409
    assert not path.with_name(proposed['target_file_name']).exists()
    target = path.with_name(selected['target_file_name'])
    assert not target.exists()

    created = ok(client.post(LIVE + '/revision/create', json=_revision(state, selected, revision_level='d')))
    assert created['live']['file_name'] == target.name
    word = Document(target)
    assert word.sections[0].first_page_header.tables[0].cell(1, 0).text == 'DL-2026-05-001 Rev. D'
    assert word.sections[0].header.paragraphs[0].text == 'Report No. DL-2026-05-001 Rev. D'
    assert [cell.text for cell in word.tables[0].rows[-1].cells][:2] == ['D', 'All']
    assert path.read_bytes() == original and customer.read_bytes() == b'previous customer file'

    current = _selection(created)
    for invalid in ('C', 'd'):
        assert client.post(LIVE + '/revision/preview', json={**current, 'revision_level': invalid}).status_code == 422
    later = ok(client.post(LIVE + '/revision/preview', json={**current, 'revision_level': 'aa'}))
    assert later['next_level'] == 'AA'
