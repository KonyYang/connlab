"""Use the real draft and API. No report folder outside the isolated fixture."""
from dataclasses import replace

from docx import Document

from backend.infrastructure.storage.repositories import ProjectBasicInformationRepository
from tests.integration.test_live_report import BASE, empty, lab, ok, sync
from tests.integration.test_report_first_entry import action, begin
from tests.unit.report_authoring.test_word_headers import form


def prepare(lab, product='CPI-500 Rec'):
    folder, _ = empty(lab)
    template = Document(lab['template'])
    first = template.sections[0].first_page_header
    for table in first.tables:
        table._tbl.getparent().remove(table._tbl)
    table = form(first, 'WW-XXXX-YY-ZZZ')
    for row, column, text in ((1, 1, 'DDMMMYYYY'), (1, 2, 'DDMMMYYYY-DDMMMYYYY'), (1, 3, 'Name(s)'),
                              (3, 0, 'NAME'), (3, 1, 'PRODUCT NAME/TEST DESCRIPTION ')):
        table.cell(row, column).text = text
    template.save(lab['template'])
    basic = lab['basic']
    with lab['factory']() as session:
        ProjectBasicInformationRepository(session).create_confirmed(replace(
            basic, record_id='thermal-basic', version=2,
            values={**basic.values, 'product_description': product, 'test_item': 'Thermal Shock'}))
        session.commit()
    return folder, begin(lab['client'])


def set_name(client, state, title):
    return action(client, state, 'draft-name', output_id=state['outputs'][-1]['output_id'], title=title)


def test_first_title_and_name_follow_description_and_preserve_manual_edits(lab):
    folder, state = prepare(lab)
    client = lab['client']
    assert state['live']['file_name'] == 'DL-2026-05-001 CPI-500 Rec Thermal Shock Testing Report_Rev_A.docx'
    assert not list(folder.iterdir())
    original = state
    url = BASE + f"/outputs/{state['outputs'][-1]['output_id']}/chapters"
    header = ok(client.get(url, params={'expected_revision': state['revision']}))['chapters'][0]
    title = next(b for b in header['blocks'] if b['field_key'] == 'title')
    assert title['text'] == header['header']['project']['title'] == 'CPI-500 Rec Thermal Shock Testing'
    state = ok(client.post(url, json=dict(expected_revision=state['revision'], chapter_id=header['id'],
        header_source_sha256=header['header']['source_sha256'],
        edits=[{'id': title['id'], 'text': 'Thermal Shock Retest'}])))
    assert set_name(client, original, 'Stale').status_code == 409
    for value in ['../Other', 'Project: Other', 'Report_Rev_B.docx', 'DL-2025-07-002 Old', 'X'*240]:
        assert set_name(client, state, value).status_code == 422
    saved = ok(set_name(client, state, 'Thermal Shock Retest'))
    assert len(saved['outputs']) == len(state['outputs'])
    assert saved['revision'] == state['revision'] + 1
    assert sync(client)['live']['file_name'] == 'DL-2026-05-001 Thermal Shock Retest Report_Rev_A.docx'
    assert ok(set_name(client, saved, 'Thermal Shock Retest'))['revision'] == saved['revision']
    assert not list(folder.iterdir())
    created = ok(action(client, saved, 'create'))
    file = folder / created['live']['file_name']
    assert file.name == 'DL-2026-05-001 Thermal Shock Retest Report_Rev_A.docx'
    assert Document(file).sections[0].first_page_header.tables[0].cell(3, 1).text == 'Thermal Shock Retest'
    before = file.read_bytes()
    assert set_name(client, created, 'Different').status_code == 409
    assert sync(client)['live']['file_name'] == file.name
    assert file.read_bytes() == before


def test_oversized_suggestion_stays_editable_and_cannot_publish_a_shortened_name(lab):
    folder, state = prepare(lab, 'Product' * 35)
    client = lab['client']
    assert state['live']['status'] == 'preparing'
    assert not state['live']['can_create'] and 'filename' in state['live']['message']
    assert 'Product' * 35 in state['live']['file_name']
    assert action(client, state, 'create').status_code == 409
    assert not list(folder.iterdir())
    state = ok(set_name(client, state, 'Agreed product Thermal Shock Testing'))
    path = folder / state['live']['file_name']
    path.write_bytes(b'Another file')
    assert action(client, state, 'create').status_code == 409
    assert path.read_bytes() == b'Another file'
