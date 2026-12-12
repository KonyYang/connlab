"""Review the real working copy against project facts through the public API."""
from io import BytesIO
from hashlib import sha256

from docx import Document
import pytest

from tests.integration.test_report_project_information import BASE, INFO, lab, preview, upload, _build_template


def ok(response):
    assert response.is_success, response.text
    return response.json()


def start(lab):
    _build_template(lab['template'])
    client = lab['client']
    return ok(client.post(INFO + '/apply', json=preview(client, mode='standard', expected_revision=0)))


def identity(state):
    output = state['outputs'][-1]
    return dict(expected_revision=state['revision'], output_id=output['output_id'],
                output_sha256=output['artifact']['sha256'], customer_output_id=None)


def chapter(client, state, number):
    url = BASE + '/outputs/' + identity(state)['output_id'] + '/chapters'
    directory = ok(client.get(url, params={'expected_revision': state['revision']}))
    return url, next(c for c in directory['chapters'] if c['number'] == number)


@pytest.mark.parametrize("item_heading", ["Test Items", "TEST GROUP ID:"])
def test_inspect_methods_without_intro_and_record_selected_cells(lab, item_heading):
    client = lab['client']
    state = start(lab)
    doc = Document()
    doc.add_paragraph('5. TEST METHODS/REQUIREMENTS')
    table = doc.add_table(rows=2, cols=4)
    for row, values in enumerate([[item_heading, 'Test Method', 'Condition', 'Requirement'],
                                  ['Visual', 'EIA-364-18 Rev B', '10x', 'No cracks']]):
        for col, value in enumerate(values):
            table.cell(row, col).text = value
    doc.add_paragraph('6. TEST RESULTS')
    doc.add_paragraph('Historical pass')
    data = BytesIO()
    doc.save(data)
    candidates = ok(client.post(BASE + '/chapter-patterns/inspect', data={'chapter': 5},
                                files={'files': ('history.docx', data.getvalue())}))
    item = next(c for c in candidates if c.get('kind') == 'method_table')
    assert item['rows'][1][1] == 'EIA-364-18 Rev B' and 'Historical pass' not in str(item)
    url, ch = chapter(client, state, 5)
    block = next(b for b in ch['blocks'] if b['kind'] == 'table')
    rows = block['rows']
    rows[1][1:3] = item['rows'][1][1:3]
    source = dict(block_id=block['id'], row=1, columns=[1, 2], source_name='history.docx',
                  source_sha256=sha256(data.getvalue()).hexdigest(), source_title=item['source_title'], source_row=1)
    request = dict(expected_revision=state['revision'], chapter_id=ch['id'],
                   edits=[dict(id=block['id'], rows=rows)], method_sources=[source])
    assert client.post(url, json={**request, 'method_sources': [dict(source, row=999)]}).status_code == 422
    updated = ok(client.post(url, json=request))
    assert updated['outputs'][-1]['evidence']['method_sources'] == [source]
    _, saved = chapter(client, updated, 5)
    assert next(b for b in saved['blocks'] if b['kind'] == 'table')['rows'] == rows


def test_delivery_rechecks_manual_word_differences_and_binds_reasons_to_current_inputs(lab):
    client = lab['client']
    state = start(lab)
    url, ch = chapter(client, state, 5)
    block = next(b for b in ch['blocks'] if b['kind'] == 'table')
    rows = block['rows']
    rows[1][1] = 'Reviewed wording with standard edition'
    state = ok(client.post(url, json=dict(expected_revision=state['revision'], chapter_id=ch['id'],
                                         edits=[dict(id=block['id'], rows=rows)])))
    def inspect():
        return ok(client.post(BASE + '/delivery/preview', json=identity(state)))

    before = inspect()
    check = before['consistency']
    assert any(i['chapter'] == 5 and 'Reviewed wording' in i['current'] and not i['blocking']
               for i in check['items'])
    assert 'report_consistency' in {i['code'] for i in before['issues']}
    assert 'conclusion_scope_changed' in {i['code'] for i in before['issues']}
    endpoint = BASE + '/delivery/consistency-review'
    decisions = [dict(id=i['id'], reason='Equivalent wording checked against the current specification')
                 for i in check['items'] if not i['blocking']]
    request = dict(**identity(state), consistency_sha256=check['sha256'], decisions=decisions)
    assert client.post(endpoint, json={**request, 'decisions': []}).status_code == 422
    assert client.post(endpoint, json={**request, 'consistency_sha256': '0'*64}).status_code == 409
    original = identity(state)['output_sha256']
    state = ok(client.post(endpoint, json=request))
    assert identity(state)['output_sha256'] == original
    confirmed = inspect()['consistency']
    assert all(i['reason'] for i in confirmed['items'] if not i['blocking'])
    assert client.post(endpoint, json=request).status_code == 409
    template = Document(lab['template'])
    template.add_paragraph('Changed approved template')
    template.save(lab['template'])
    changed = inspect()['consistency']
    assert changed['sha256'] != confirmed['sha256']
    assert all(not i['reason'] for i in changed['items'])


def test_report_number_conflict_cannot_be_waived(lab):
    client = lab['client']
    state = start(lab)
    url, ch = chapter(client, state, 0)
    block = next(b for b in ch['blocks'] if b['editable'] and 'DL-2026-05-001' in b.get('text', ''))
    state = ok(client.post(url, json=dict(expected_revision=state['revision'], chapter_id=ch['id'],
        edits=[dict(id=block['id'], text=block['text'].replace('05-001', '05-998'))])))
    check = ok(client.post(BASE + '/delivery/preview', json=identity(state)))['consistency']
    conflict = next(i for i in check['items'] if '05-998' in i['current'])
    assert conflict['chapter'] == 0 and conflict['blocking']
    assert client.post(BASE + '/delivery/consistency-review', json=dict(**identity(state),
        consistency_sha256=check['sha256'], decisions=[dict(id=conflict['id'], reason='Keep')])).status_code == 422


def test_duplicate_conclusions_are_a_structural_conflict(lab):
    client = lab['client']
    doc = Document()
    doc.sections[0].header.paragraphs[0].text = 'DL-2026-05-001'
    doc.sections[0].footer.paragraphs[0].text = 'E-3707'
    for wording in ('{{unfinished}}', 'All results reviewed'):
        doc.add_paragraph('2. CONCLUSIONS')
        doc.add_paragraph(wording)
    data = BytesIO()
    doc.save(data)
    state = ok(upload(lab, content=data.getvalue()))
    state = ok(client.post(BASE + '/base', json=dict(expected_revision=state['revision'],
                                                    source_id=state['sources'][0]['source_id'])))
    check = ok(client.post(BASE + '/delivery/preview', json=identity(state)))['consistency']
    assert any(i['blocking'] and i['chapter'] == 2 and 'multiple' in i['label'].lower()
               for i in check['items'])


def test_select_one_sequence_cell_and_require_remaining_conflict_to_be_fixed(lab):
    client = lab['client']
    state = start(lab)
    url, ch = chapter(client, state, 4)
    block = next(b for b in ch['blocks'] if b['kind'] == 'table')
    rows = block['rows']
    original = rows[2][1]
    rows[2][1], rows[-1][1] = '999', '777'
    state = ok(client.post(url, json=dict(expected_revision=state['revision'], chapter_id=ch['id'],
                                         edits=[dict(id=block['id'], rows=rows)])))
    req = dict(mode='update', expected_revision=state['revision'], output_id=identity(state)['output_id'])
    plan = ok(client.post(INFO + '/preview', json=req))
    change = next(c for c in plan['changes'] if c['id'] == 'matrix:4')
    field = next(f for f in change['fields'] if f['current'] == '999')
    request = dict(**req, preview_sha256=plan['preview_sha256'], selected=[field['id']])
    assert client.post(INFO + '/apply', json={**request, 'selected': [field['id'], change['id']]}).status_code == 422
    updated = ok(client.post(INFO + '/apply', json=request))
    assert client.post(INFO + '/apply', json=request).status_code == 409
    _, saved = chapter(client, updated, 4)
    result = next(b['rows'] for b in saved['blocks'] if b['kind'] == 'table')
    assert result[2][1] == original and result[-1][1] == '777'
    check = ok(client.post(BASE + '/delivery/preview', json=identity(updated)))['consistency']
    assert any(i['chapter'] == 4 and i['blocking'] and i['current'] == '777' for i in check['items'])


@pytest.mark.parametrize("item_heading", ["Test Item", "TEST GROUP ID:"])
def test_direct_method_edit_cannot_hide_an_existing_result_dependency(lab, item_heading):
    client = lab['client']
    state = start(lab)
    doc = Document(BytesIO(client.get(state['outputs'][-1]['download_url']).content))
    doc.sections[0].footer.paragraphs[0].text = 'E-3707'
    method = next(t for t in doc.tables if t.cell(0, 1).text == 'Test Method')
    method.cell(0, 0).text = item_heading
    expected = method.cell(1, 1).text
    method.cell(1, 1).text = 'Previously used method'
    result = next(t for t in doc.tables if len(t.columns) == 6 and t.cell(0, 4).text == 'Result')
    result.cell(1, 4).text = 'Old measurements'
    data = BytesIO()
    doc.save(data)
    state = ok(upload(lab, revision=state['revision'], content=data.getvalue()))
    state = ok(client.post(BASE + '/base', json=dict(expected_revision=state['revision'],
                                                    source_id=state['sources'][-1]['source_id'])))
    url, ch = chapter(client, state, 5)
    block = next(b for b in ch['blocks'] if b['kind'] == 'table')
    block['rows'][1][1] = expected
    response = client.post(url, json=dict(expected_revision=state['revision'], chapter_id=ch['id'],
                                         edits=[dict(id=block['id'], rows=block['rows'])]))
    assert response.status_code == 422 and 'Matrix' in response.text
    assert ok(client.get(BASE)) == state
    req = dict(mode='update', expected_revision=state['revision'], output_id=identity(state)['output_id'])
    plan = ok(client.post(INFO + '/preview', json=req))
    field = next(f for c in plan['changes'] for f in c.get('fields', []) if f['current'] == 'Previously used method')
    fixed = ok(client.post(INFO + '/apply', json=dict(**req, preview_sha256=plan['preview_sha256'],
                                                     selected=[field['id'], *field['requires']])))
    saved = Document(BytesIO(client.get(fixed['outputs'][-1]['download_url']).content))
    updated_methods = next(t for t in saved.tables if t.cell(0, 1).text == 'Test Method')
    assert updated_methods.cell(0, 0).text == item_heading
    assert 'Old measurements' not in saved._element.xml
    assert fixed['outputs'][-1]['evidence']['matrix_invalidated_steps']
