"""B3-A. Compose private Word copies with real Group, chapter and worksheet writers."""
from copy import deepcopy
from datetime import date
from io import BytesIO
from types import SimpleNamespace

from docx import Document
import pytest

from backend.api import dependencies
from backend.api.routes_report_chapters import SampleWrite
from backend.infrastructure.office.test_report_document_gateway import TestReportDocumentGateway as EquipmentWriter
from tests.integration.test_report_composition import action, group_edit
from tests.integration.test_report_group_photos import FILES, chapter, write
from tests.integration.test_report_revision import _selection, initial_release_draft
from tests.integration.test_report_save_plan import run
from tests.integration.test_worksheet_adoption import (
    CONFIRM, DRAFTS, WORD, _stored, begin, configured_profile, confirm, edit, empty, lab, ok, original, sync,
)


def _text(client, state, number, *lines):
    section = chapter(client, state, number)
    return action('chapter', dict(expected_revision=state['revision'], chapter_id=section['id'],
                  edits=[dict(id=section['blocks'][0]['id'], text='\n'.join(lines), paragraphs=list(lines))]))


@pytest.fixture
def galleries(lab):
    path = original(lab)
    doc = Document(path)
    heading = next(p for p in doc.paragraphs if p.text == '6. TEST RESULTS')
    for paragraph in ('1. PURPOSE', 'Manual purpose.', '3. SAMPLE DESCRIPTION', 'Samples as received.'):
        heading.insert_paragraph_before(paragraph)
    equipment = next(p for p in doc.paragraphs if p.text == '7. TEST EQUIPMENT')
    doc.tables[-1]._tbl.addnext(equipment._p)
    doc.save(path)
    client = lab['client']
    state = sync(client)
    for group in chapter(client, state)['result_photos']:
        pair = [dict(caption=group['group_label'], photos=[dict(file_index=0), dict(file_index=1)])]
        state = ok(write(client, state, pair, FILES[:2], group_id=group['group_id']))
    sample = action('sample', SampleWrite(
        expected_revision=state['revision'], chapter_id=chapter(client, state, 3)['id'],
        photo_plan=dict(groups=[dict(caption='Received', photos=[dict(file_index=0)])]),
    ).model_dump(), FILES[2:])
    changes = []
    for group in chapter(client, state)['result_photos']:
        groups = group['photo_plan']['groups']
        groups[0]['photos'].reverse()
        change = group_edit(client, state, groups)
        change['request']['group_id'] = group['group_id']
        changes.append(change)
    first, second = changes
    purpose = _text(client, state, 1, 'Inspection.', 'See Figure 1. SAE/USCAR-2, Figure 3.')
    return path, [sample, first, second, purpose]


def _project(lab, edits, pending=()):
    before = deepcopy(edits), _stored(lab)
    data, info = run(lab, chapters=edits, worksheet=list(pending))
    assert data, info.get('reason')
    assert before == (edits, _stored(lab))
    excluded = [item for item in info['excluded'] if item['kind'] != 'worksheet']
    return Document(BytesIO(data)), info['targets'], info['applied'], excluded


def test_result_and_narrative_follow_both_group_swaps_then_sample_insertion(lab, galleries):
    path, edits = galleries
    before = path.read_bytes()
    client = lab['client']
    ok(client.post(CONFIRM, json=confirm(basis=ok(client.get(WORD))['basis'], result='No damage. See Figure 3.')))
    doc, rows, applied, excluded = _project(lab, edits)
    assert not excluded and [a['index'] for a in applied] == [3, 2, 1, 0]
    assert len(doc.inline_shapes) == 5
    assert 'See Figure 3. SAE/USCAR-2, Figure 3.' in [p.text for p in doc.paragraphs]
    assert rows[0]['result'] == 'No damage. See Figure 5.'
    assert next(t for t in doc.tables if len(t.columns) == 6).cell(1, 4).text == rows[0]['result']
    # A late veto of the sample insertion cannot leak a second renumbering into the approved row.
    pending = dict(edit(group_id='cmg-cmv-1-2', row_id='cmr-cmv-1-2', basis=ok(client.get(WORD))['basis'],
                        result='See Figure 1.'), version=0)
    doc, rows, applied, excluded = _project(lab, edits, [pending])
    assert {e['index'] for e in excluded} == {0, 1}
    assert rows[0]['result'] == 'No damage. See Figure 4.'
    assert next(t for t in doc.tables if len(t.columns) == 6).cell(1, 4).text == rows[0]['result']
    # A pending custom caption has no existing Word anchor to follow.
    with_caption = deepcopy(edits)
    with_caption[0]['request']['photo_plan']['groups'][0]['caption'] = 'Compare Figure 1.'
    doc, rows, applied, excluded = _project(lab, with_caption)
    assert {e['index'] for e in excluded} == {0, 1}
    assert all('caption' in e['reason'] for e in excluded)
    assert rows[0]['result'] == 'No damage. See Figure 4.'
    # A missing file must not undo the other gallery swaps or shift the original input indices.
    edits[0]['files'][0].pop('content')
    doc, rows, applied, excluded = _project(lab, edits)
    assert [item['index'] for item in excluded] == [0] and len(doc.inline_shapes) == 4
    assert [item['index'] for item in applied] == [3, 2, 1]
    assert rows[0]['result'] == 'No damage. See Figure 4.'
    assert path.read_bytes() == before


@pytest.mark.parametrize('saved', [False, True])
def test_unpublished_local_reference_holds_only_its_moves(lab, galleries, saved):
    path, edits = galleries
    client = lab['client']
    before = path.read_bytes()
    draft = edit(basis=ok(client.get(WORD))['basis'],
                 result='See Figure 3 of IEC 60512.', comment='See Figure 1.')
    if saved:
        ok(client.post(DRAFTS, json=draft))
    doc, rows, applied, excluded = _project(lab, edits, [] if saved else [dict(draft, version=0)])
    assert not rows and [a['index'] for a in applied] == [3, 2]
    assert {e['index'] for e in excluded} == {0, 1}
    assert all('Step 1' in e['reason'] for e in excluded)
    assert 'See Figure 1. SAE/USCAR-2, Figure 3.' in [p.text for p in doc.paragraphs]
    assert len(doc.inline_shapes) == 4 and path.read_bytes() == before


def test_missing_duplicate_and_unchanged_selections_leave_the_initial_revision_independent(
        lab, initial_release_draft):
    path, _, saved = initial_release_draft
    purpose = _text(lab['client'], saved, 1, 'Not safe to include twice.')
    missing = action('chapter', dict(expected_revision=saved['revision'], chapter_id='missing', edits=[]))
    revision = action('revision', dict(_selection(saved), mode='initial', description='Original Release',
                                       revision_date=date(2026, 12, 3)))
    before = path.read_bytes(), _stored(lab)
    doc, _, applied, excluded = _project(lab, [purpose, missing, revision, purpose])
    assert [a['index'] for a in applied] == [2]
    assert {e['index'] for e in excluded} == {0, 1, 3}
    assert doc.paragraphs[1].text == 'Retain the existing test content.'
    assert [c.text for c in doc.tables[0].rows[1].cells] == ['A', 'All', 'Original Release', '03/Dec/2026']
    same = _text(lab['client'], saved, 1, doc.paragraphs[1].text)
    unchanged, result = run(lab, chapters=[same])
    assert unchanged == before[0] and not result['applied'] and result['status'] == 'unchanged'
    assert before == (path.read_bytes(), _stored(lab))


def test_prepared_draft_combines_equipment_narratives_table_and_reviewed_results(lab, monkeypatch):
    folder, _ = empty(lab)
    client = lab['client']
    book = lab['root'] / 'calibration.xlsx'
    book.write_bytes(b'isolated catalog')
    row = SimpleNamespace(equipment_id='DG-L-0002', equipment_name='Microscope', manufacturer='Nikon',
                          last_calibration_date='Not calibrated', calibration_due_date='Not applicable',
                          source_sheet='Equipment')
    reader = SimpleNamespace(read_equipment_calibrations=lambda: SimpleNamespace(resource_path=book, rows=[row]))
    monkeypatch.setattr(dependencies, 'ExternalExcelReadService', lambda _: reader)
    monkeypatch.setattr(lab['writer'], 'synchronize_equipment_list',
                        EquipmentWriter().synchronize_equipment_list, raising=False)
    state = begin(client)
    ok(client.post(CONFIRM, json=confirm(result='No damage')))
    rev = state['revision']
    equipment = action('equipment', dict(expected_revision=rev, report_ids=['DG-L-0002'],
                                         expected_sha256=state['outputs'][-1]['artifact']['sha256']))
    section = chapter(client, state, 4)
    table = next(b for b in section['blocks'] if b['kind'] == 'table')
    table['rows'][0][0] = 'Test Item'
    tables = action('tables', dict(expected_revision=rev, chapters=[
        dict(chapter_id=section['id'], method_sources=[], edits=[dict(id=table['id'], rows=table['rows'])])]))
    purpose = _text(client, state, 1, 'Thermal cycle.', 'Review the samples.')
    conclusions = _text(client, state, 2, 'Review in progress.')
    revision = action('revision', dict(_selection(state), mode='initial', description='Original Release',
                                       revision_date=date(2026, 12, 3)))
    doc, rows, applied, excluded = _project(lab, [purpose, equipment, tables, conclusions, revision])
    assert not excluded
    assert {a['index'] for a in applied} == set(range(5))
    assert rows[0]['result'] == 'No damage'
    assert {'Review the samples.', 'Review in progress.'} <= {p.text for p in doc.paragraphs}
    assert {'No damage', 'DG-L-0002', 'Test Item', '03/Dec/2026'} <= {
        cell.text for t in doc.tables for cell in t._cells}
    # Losing the semantic header makes the basis unverifiable, not the Word cells themselves corrupt.
    table['rows'][0][0] = 'Test Items (reviewed)'
    data, info = run(lab, chapters=[purpose, equipment, tables, conclusions, revision])
    assert data and info['status'] == 'partial' and not info['targets'], info.get('reason')
    assert any(item['status'] == 'basis_changed' for item in info['excluded'])
    revised = Document(BytesIO(data))
    assert next(t for t in revised.tables if len(t.columns) == 6).cell(1, 4).text == ''
    assert {'DG-L-0002', 'Test Items (reviewed)', '03/Dec/2026'} <= {
        cell.text for t in revised.tables for cell in t._cells}
    assert not list(folder.iterdir())
