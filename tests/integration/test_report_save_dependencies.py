"""B3-A. Compose private Word copies with real Group, chapter and worksheet writers."""
from copy import deepcopy
from dataclasses import replace
from datetime import date
from io import BytesIO
import json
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
    if saved:
        assert not excluded and [a['index'] for a in applied] == [3, 2, 1, 0]
        assert rows[0]['body_only'] and rows[0]['result'] == draft['result']
        assert rows[0]['comment'] == 'See Figure 3.'
        cells = next(t for t in doc.tables if len(t.columns) == 6).rows[1].cells
        assert [cells[4].text, cells[5].text] == [draft['result'], rows[0]['comment']]
        assert len(doc.inline_shapes) == 5 and path.read_bytes() == before
        return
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
    _catalog(lab, monkeypatch)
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


def _catalog(lab, monkeypatch):
    book = lab['root'] / 'calibration.xlsx'
    book.write_bytes(b'isolated catalog')
    row = SimpleNamespace(equipment_id='DG-L-0002', equipment_name='Microscope', manufacturer='Nikon',
                          last_calibration_date='Not calibrated', calibration_due_date='Not applicable',
                          source_sheet='Equipment')
    reader = SimpleNamespace(read_equipment_calibrations=lambda: SimpleNamespace(resource_path=book, rows=[row]))
    monkeypatch.setattr(dependencies, 'ExternalExcelReadService', lambda _: reader)
    monkeypatch.setattr(lab['writer'], 'synchronize_equipment_list',
                        EquipmentWriter().synchronize_equipment_list, raising=False)


def _sample(client, state, edits, groups, files=()):
    return action('sample', SampleWrite(expected_revision=state['revision'],
                  chapter_id=chapter(client, state, 3)['id'], edits=edits,
                  photo_plan=dict(groups=groups)).model_dump(), files)


def _paragraph(client, state, text='Received lot A.'):
    section = chapter(client, state, 3)
    block = next(b for b in section['blocks'] if b['kind'] == 'paragraph' and b.get('editable'))
    return dict(id=block['id'], text=text)


def _gallery(i, label):
    return dict(caption=label, photos=[dict(file_index=i)])


def _paragraphs(doc):
    return '\n'.join(p.text for p in doc.paragraphs)


def test_missing_sample_file_keeps_text_equipment_and_group_photos_then_recovers(lab, monkeypatch):
    from backend.domain.report_authoring import ReportAuthoringConflict
    folder, _ = empty(lab)
    _catalog(lab, monkeypatch)
    client = lab['client']
    state = begin(client)
    purpose = _text(client, state, 1, 'Inspection.')
    sample = _sample(client, state, [_paragraph(client, state)], [
        dict(caption='Sample pair', photos=[dict(file_index=i) for i in (0, 1)])], FILES[:2])
    group = group_edit(client, state, [_gallery(0, 'After inspection')], FILES[2:])
    equipment = action('equipment', dict(expected_revision=state['revision'], report_ids=['DG-L-0002'],
                                         expected_sha256=state['outputs'][-1]['artifact']['sha256']))
    changes = [purpose, sample, group, equipment]
    before = _stored(lab)
    selected = sample['files'][1].pop('content')
    data, plan = run(lab, chapters=changes)
    doc = Document(BytesIO(data))
    assert 'Received lot A.' in _paragraphs(doc) and 'Inspection.' in _paragraphs(doc)
    assert 'After inspection' in _paragraphs(doc) and 'Sample pair' not in _paragraphs(doc)
    assert len(doc.inline_shapes) == 1
    assert 'DG-L-0002' in {c.text for t in doc.tables for c in t._cells}
    assert plan['status'] == 'partial' and [item['index'] for item in plan['excluded']] == [1]
    sample['files'][1]['content'] = selected
    with pytest.raises(ReportAuthoringConflict):
        run(lab, plan['plan_id'], chapters=changes)
    data, restored = run(lab, chapters=changes)
    doc = Document(BytesIO(data))
    assert restored['status'] == 'ready' and len(doc.inline_shapes) == 3, restored['excluded']
    assert 'Sample pair' in _paragraphs(doc) and 'Received lot A.' in _paragraphs(doc)
    assert not list(folder.iterdir()) and _stored(lab) == before


def test_sample_table_survives_lost_source_and_custom_reference_stays_pending(lab):
    empty(lab)
    client = lab['client']
    state = begin(client)
    table = next(b for b in chapter(client, state, 3)['blocks'] if b.get('sample_grid'))
    rows = deepcopy(table['rows'])
    rows[1][0:2] = ['Inspected lot', 'PN-22']
    entry = dict(id=table['id'], rows=rows, sample_grid=table['sample_grid'])
    photos = [dict(caption='Unresolved', photos=[
        dict(source_id='lost-source', sample_rows=[dict(row=1, part='PN-22')])])]
    sample = _sample(client, state, [entry, _paragraph(client, state, 'See Figure 1.')], photos)
    doc, _, applied, excluded = _project(lab, [sample])
    assert applied and excluded
    assert 'PN-22' in {c.text for t in doc.tables for c in t._cells}
    assert not doc.inline_shapes and 'See Figure 1.' not in _paragraphs(doc)
    sample['request']['edits'][1]['text'] = 'See Figure 1 of IEC 60512.'
    doc, _, _, _ = _project(lab, [sample])
    assert 'See Figure 1 of IEC 60512.' in _paragraphs(doc)


@pytest.mark.parametrize('kind', ['sample', 'group'])
def test_skip_only_incomplete_added_gallery_and_reindex_files(lab, kind):
    empty(lab)
    client = lab['client']
    state = begin(client)
    groups = [_gallery(0, 'Missing'), _gallery(1, 'Independent')]
    edit = (_sample(client, state, [], groups, FILES[:2]) if kind == 'sample' else
            group_edit(client, state, groups, FILES[:2]))
    edit['files'][0].pop('content')
    doc, _, applied, excluded = _project(lab, [edit])
    assert len(doc.inline_shapes) == 1 and 'Independent' in _paragraphs(doc), excluded
    assert 'Missing' not in _paragraphs(doc)
    assert applied and excluded and excluded[0]['index'] == 0
    assert doc.inline_shapes[0]._inline.graphic.graphicData.pic.blipFill.blip.embed
    assert FILES[1][1] in [p.blob for p in doc.part.related_parts.values() if p.content_type == 'image/png']


def test_sample_wording_and_gallery_share_one_writer_without_weakening_collisions(lab):
    empty(lab)
    client = lab['client']
    state = begin(client)
    wording = action('chapter', dict(expected_revision=state['revision'],
        chapter_id=chapter(client, state, 3)['id'], edits=[_paragraph(client, state)]))
    sample = _sample(client, state, [], [_gallery(0, 'Received')], FILES[:1])
    doc, _, applied, excluded = _project(lab, [wording, sample])
    assert not excluded and len(doc.inline_shapes) == 1 and 'Received lot A.' in _paragraphs(doc)
    assert {item['index'] for item in applied} == {0, 1}
    sample['request']['edits'] = [_paragraph(client, state, 'Another version.')]
    doc, _, applied, excluded = _project(lab, [wording, sample])
    assert 'Received lot A.' not in _paragraphs(doc) and 'Another version.' not in _paragraphs(doc)
    assert {item['index'] for item in excluded} == {0, 1}
    duplicate = deepcopy(sample)
    duplicate['files'][0].pop('content')
    doc, _, _, excluded = _project(lab, [sample, duplicate])
    assert not doc.inline_shapes and {item['index'] for item in excluded} == {0, 1}


@pytest.mark.parametrize('stale', [True, False])
def test_bad_method_target_does_not_discard_independent_description(lab, stale):
    empty(lab)
    client = lab['client']
    state = begin(client)
    sections = []
    for n in (4, 5):
        unit = chapter(client, state, n)
        table = next(b for b in unit['blocks'] if b['kind'] == 'table')
        table['rows'][0][0] = 'Test Item' if n == 4 else 'Do not apply'
        sections.append(dict(chapter_id=unit['id'], method_sources=[],
                             edits=[dict(id=table['id'], rows=table['rows'])]))
    sections[1]['chapter_id' if stale else 'edits'] = (
        'obsolete' if stale else [dict(id='unknown', rows=[['Do not apply']])])
    request = action('tables', dict(expected_revision=state['revision'], chapters=sections))
    doc, _, applied, excluded = _project(lab, [request])
    cells = {c.text for t in doc.tables for c in t._cells}
    assert applied and excluded and 'Test Item' in cells and 'Do not apply' not in cells
    if not stale:
        duplicate = action('tables', dict(expected_revision=state['revision'], chapters=sections[1:]))
        doc, _, applied, excluded = _project(lab, [request, duplicate])
        assert {a['index'] for a in excluded} == {0, 1}
        assert applied and 'Test Item' in {c.text for t in doc.tables for c in t._cells}
        sections[1]['edits'][0]['figures'] = []
        doc, _, applied, excluded = _project(lab, [request])
        assert applied and excluded and 'Test Item' in {c.text for t in doc.tables for c in t._cells}


def test_missing_replacement_preserves_original_pair_and_applies_independent_addition(lab, galleries):
    path, _ = galleries
    before = path.read_bytes()
    client = lab['client']
    state = sync(client)
    target = chapter(client, state)['result_photos'][0]
    existing, = target['photo_plan']['groups']
    slot = existing['photos'][0]['slot_id']
    existing['photos'][0] = dict(replaced_slot_id=slot, file_index=0)
    existing['caption'] = 'Not approved yet'
    change = group_edit(client, state, [existing, _gallery(1, 'Added independently')], [FILES[0], FILES[2]])
    change['request']['group_id'] = target['group_id']
    change['files'][0].pop('content')
    doc, _, applied, excluded = _project(lab, [change])
    assert applied and excluded and 'Not approved yet' not in _paragraphs(doc)
    assert 'Added independently' in _paragraphs(doc)
    assert [doc.part.related_parts[s._inline.graphic.graphicData.pic.blipFill.blip.embed].blob
            for s in doc.inline_shapes] == [f[1] for f in (*FILES, *FILES[:2])]
    # A missing replacement and an unreviewed regrouping cannot be separated safely.
    change['request']['photo_plan']['groups'][0]['photos'].reverse()
    doc, _, applied, excluded = _project(lab, [change])
    assert not applied and excluded and len(doc.inline_shapes) == 4
    assert path.read_bytes() == before


def test_linked_photo_uses_projected_part_and_rejects_stale_association(lab):
    empty(lab)
    client = lab['client']
    state = begin(client)
    table = next(b for b in chapter(client, state, 3)['blocks'] if b.get('sample_grid'))
    rows = deepcopy(table['rows'])
    rows[1][0:2] = ['New sample', 'PN-22']
    entry = dict(id=table['id'], rows=rows, sample_grid=table['sample_grid'])
    photos = [dict(caption='Lot A', photos=[
        dict(file_index=0, sample_rows=[dict(row=1, part='PN-22')])])]
    sample = _sample(client, state, [_paragraph(client, state), entry], photos, FILES[:1])
    doc, _, applied, excluded = _project(lab, [sample])
    assert applied and not excluded and len(doc.inline_shapes) == 1
    assert 'PN-22' in {c.text for t in doc.tables for c in t._cells}
    sample['request']['photo_plan']['groups'][0]['photos'][0]['sample_rows'][0]['part'] = 'Wrong part'
    doc, _, applied, excluded = _project(lab, [sample])
    assert applied and excluded and 'linked sample' in excluded[0]['reason']
    assert not doc.inline_shapes and 'Received lot A.' in _paragraphs(doc)
    assert 'PN-22' in {c.text for t in doc.tables for c in t._cells}
    other = action('chapter', dict(expected_revision=state['revision'],
                   chapter_id=sample['request']['chapter_id'], edits=[entry]))
    doc, _, _, excluded = _project(lab, [sample, other])
    assert not doc.inline_shapes and 'PN-22' not in {c.text for t in doc.tables for c in t._cells}
    assert 'Received lot A.' in _paragraphs(doc) and {item['index'] for item in excluded} == {0, 1}
    sample['request']['edits'][0]['text'] = 'See Figure 1.'
    doc, _, _, excluded = _project(lab, [sample, other])
    assert not doc.inline_shapes and 'See Figure 1.' not in _paragraphs(doc)


@pytest.mark.parametrize('text', [False, True])
def test_unsaved_caption_still_protects_its_figure_while_photo_is_missing(lab, galleries, text):
    _, (sample, first, second, _) = galleries
    sample['files'][0].pop('content')
    if text:
        sample['request']['edits'] = [_paragraph(lab['client'], sync(lab['client']), 'Compare Figure 1.')]
    else:
        sample['request']['photo_plan']['groups'][0]['caption'] = 'Compare Figure 1.'
    doc, _, applied, excluded = _project(lab, [sample, first, second])
    assert [a['index'] for a in applied] == [2]
    assert {a['index'] for a in excluded} == {0, 1}
    assert len(doc.inline_shapes) == 4
    assert [doc.part.related_parts[s._inline.graphic.graphicData.pic.blipFill.blip.embed].blob
            for s in doc.inline_shapes] == [FILES[i][1] for i in (0, 1, 1, 0)]


def test_dropped_group_must_not_redirect_caption_to_another_new_photo(lab):
    empty(lab)
    client = lab['client']
    state = begin(client)
    groups = [_gallery(0, 'Missing'), _gallery(1, 'See Figure 1.'), _gallery(2, 'Independent')]
    edit = group_edit(client, state, groups, FILES)
    edit['files'][0].pop('content')
    doc, _, applied, excluded = _project(lab, [edit])
    assert applied and excluded and 'See Figure 1.' not in _paragraphs(doc)
    assert len(doc.inline_shapes) == 1 and 'Independent' in _paragraphs(doc)


def test_ambiguous_upload_positions_keep_only_independent_sample_content(lab):
    empty(lab)
    client = lab['client']
    state = begin(client)
    sample = _sample(client, state, [_paragraph(client, state)], [_gallery(0, 'Pending')], FILES[:1])
    sample['missing_photos'] = ['missing.png']
    doc, _, applied, excluded = _project(lab, [sample])
    assert applied and excluded and not doc.inline_shapes and 'Received lot A.' in _paragraphs(doc)
    # A restored text buffer can have only the photo names, never the file contents.
    restored = action('chapter', dict(chapter_id=sample['request']['chapter_id'],
                       expected_revision=state['revision'], edits=[_paragraph(client, state)]))
    restored['missing_photos'] = ['missing.png']
    doc, _, applied, excluded = _project(lab, [restored])
    assert applied and excluded and not doc.inline_shapes and 'Received lot A.' in _paragraphs(doc)


def test_missing_image_does_not_turn_caption_or_placeholder_into_plain_sample_text(lab):
    empty(lab)
    client = lab['client']
    state = begin(client)
    section = chapter(client, state, 3)
    photo_id = next(p['id'] for p in section['sample_photos'] if p['kind'] in ('insert', 'placeholder')
                    and not p['id'].startswith('append-'))
    edits = [_paragraph(client, state), dict(id=photo_id, text='Lost the original label')]
    sample = _sample(client, state, edits, [_gallery(0, 'Pending')], FILES[:1])
    sample['files'][0].pop('content')
    doc, _, applied, excluded = _project(lab, [sample])
    assert applied and excluded and 'Received lot A.' in _paragraphs(doc)
    assert 'Lost the original label' not in _paragraphs(doc)


@pytest.mark.parametrize('late', [False, True])
def test_missing_photo_cannot_lend_its_number_to_a_signed_result_or_purpose(lab, late):
    empty(lab)
    client = lab['client']
    state = begin(client)
    sample = _sample(client, state, [_paragraph(client, state)], [_gallery(0, 'New')], FILES[:1])
    if late:
        sample['request']['photo_plan']['groups'][0]['photos'][0]['sample_rows'] = [dict(row=1, part='Wrong')]
    else:
        sample['files'][0].pop('content')
    purpose = _text(client, state, 1, 'See Figure 1.')
    ok(client.post(CONFIRM, json=confirm(result='No damage. See Figure 1.')))
    before = _stored(lab)
    data, plan = run(lab, chapters=[purpose, sample])
    doc = Document(BytesIO(data))
    assert not plan['targets'] and not doc.inline_shapes
    assert 'See Figure 1.' not in _paragraphs(doc) and 'Received lot A.' in _paragraphs(doc)
    assert next(t for t in doc.tables if len(t.columns) == 6).cell(1, 4).text == ''
    assert before == _stored(lab)


def test_missing_sample_does_not_supply_a_figure_for_a_different_gallery_or_method(lab):
    empty(lab)
    client = lab['client']
    state = begin(client)
    sample = _sample(client, state, [_paragraph(client, state)], [_gallery(0, 'Pending')], FILES[:1])
    sample['files'][0].pop('content')
    group = group_edit(client, state, [_gallery(0, 'See Figure 1.'), _gallery(1, 'Setup')], FILES[1:])
    method = chapter(client, state, 5)
    table = next(b for b in method['blocks'] if b['kind'] == 'table')
    table['rows'][0][0] = 'Refer to Figure 1.'
    method_edit = action('tables', dict(expected_revision=state['revision'], chapters=[
        dict(chapter_id=method['id'], method_sources=[], edits=[dict(id=table['id'], rows=table['rows'])])]))
    doc, _, applied, excluded = _project(lab, [sample, group, method_edit])
    assert 'Refer to Figure 1.' not in {c.text for t in doc.tables for c in t._cells}
    assert len(doc.inline_shapes) == 1 and 'Setup' in _paragraphs(doc) and 'See Figure 1.' not in _paragraphs(doc)
    assert {x['index'] for x in applied} == {0, 1} and {x['index'] for x in excluded} == {0, 1, 2}


def test_partial_projection_checks_lists_and_ranges_against_real_original_photos(lab, galleries):
    _, (sample, _, _, _) = galleries
    client = lab['client']
    state = sync(client)
    sample['files'][0].pop('content')
    for text, include in [('See Figures 1, 3 and 5.', False), ('See Figures 1~3.', True),
                          ('See Figures 1, 3 and 4.', True), ('See Figure 5 of IEC 60512.', True)]:
        purpose = _text(client, state, 1, text)
        doc, _, _, _ = _project(lab, [sample, purpose])
        assert (text in _paragraphs(doc)) == include
        assert len(doc.inline_shapes) == 4


def test_mixed_method_captions_and_unnumbered_sample_tail_are_not_evidence():
    from backend.application.report_authoring.save_parts import original_photos, cites_photo

    chapter = dict(number=3, blocks=[dict(id='a', text='Figure 1: Samples')],
                   photo_plan=dict(start=1, caption_ids=['a'], groups=[
                       dict(photos=[dict(slot_id='photo-1')]), dict(photos=[dict(slot_id='photo-2')])]))
    known = original_photos([chapter])
    assert known == {1}
    block = dict(figures=[dict(id='local-1', caption='Compare with Figures 1, 3 and 4.')])
    assert cites_photo(block, known)
    assert cites_photo(dict(text='See Figures 1~3.'), {1, 3})
    assert not cites_photo(dict(text='See Figures 1&3.'), {1, 3})
    assert not cites_photo(dict(text='Figure 3 of the product specification GS-12-2226.'), known)


@pytest.fixture
def seven_photos(lab):
    """003 layout in the isolated lab. Use the real gallery writer, then reopen the seven-picture copy."""
    from tests.integration.test_report_first_entry import action as live_action
    from tests.integration.test_report_sample_chapter import png

    client = lab['client']
    folder, _ = empty(lab)
    state = begin(client)
    images = [(f'image-{i}.png', png((25 * i, 30, 50))) for i in range(1, 9)]
    pair = dict(caption='Samples', photos=[dict(file_index=i) for i in (0, 1)])
    sample = _sample(client, state, [], [pair], images[:2])
    groups = [dict(caption='Setup', photos=[dict(file_index=i) for i in (0, 1)]),
              dict(caption='After testing', photos=[dict(file_index=i) for i in (2, 4, 3)])]
    data, plan = run(lab, chapters=[sample, group_edit(client, state, groups, images[2:7])])
    assert plan['status'] == 'ready' and len(Document(BytesIO(data)).inline_shapes) == 7
    created = ok(live_action(client, state, 'create'))
    path = folder / created['live']['file_name']
    path.write_bytes(data)
    state = sync(client)
    original_groups = chapter(client, state)['result_photos'][0]['photo_plan']['groups']
    update = group_edit(client, state, [*original_groups, _gallery(0, 'Extra')], images[-1:])
    upload = update['files'][0].pop('content')
    return state, path, update, upload


def _pictures(doc):
    return [doc.part.related_parts[p._inline.graphic.graphicData.pic.blipFill.blip.embed].blob
            for p in doc.inline_shapes]


def test_seven_original_photos_keep_independent_sample_citations_when_eighth_missing(lab, seven_photos):
    from backend.domain.report_authoring import ReportAuthoringConflict

    client = lab['client']
    state, path, group, upload = seven_photos
    before = path.read_bytes(), _stored(lab)
    pictures = _pictures(Document(path))
    for text, accept in [('See Figure 1.', True), ('See Figures 1&2.', True),
                         ('See Figures 1, 3 and 7.', True), ('See Figures 1~7.', True),
                         ('See Figure 8.', False), ('See Figures 2 and 8.', False),
                         ('See Figure 1 of the manual.', False),
                         ('See Figures 6~8.', False), ('See Figure 1 and Figure 8 of IEC 60512.', True)]:
        wording = action('chapter', dict(expected_revision=state['revision'],
                         chapter_id=chapter(client, state, 3)['id'], edits=[_paragraph(client, state, text)]))
        data, plan = run(lab, chapters=[wording, group])
        doc = Document(BytesIO(data))
        assert (text in _paragraphs(doc)) == accept, (text, plan['excluded'])
        assert _pictures(doc) == pictures
        assert any(e.get('photo_group') == 3 for e in plan['excluded'])
    group['files'][0]['content'] = upload
    with pytest.raises(ReportAuthoringConflict):
        run(lab, plan['plan_id'], chapters=[wording, group])
    recovered, plan = run(lab, chapters=[wording, group])
    doc = Document(BytesIO(recovered))
    assert text in _paragraphs(doc) and 'Figure 8: Extra' in _paragraphs(doc)
    assert _pictures(doc)[:7] == pictures and len(doc.inline_shapes) == 8
    assert not plan['excluded']
    assert before == (path.read_bytes(), _stored(lab))


def test_missing_eighth_only_holds_table_section_with_a_missing_reference(lab, seven_photos):
    client = lab['client']
    state, path, group, _ = seven_photos
    original_bytes = path.read_bytes()
    sections = []
    for n in (4, 5):
        section = chapter(client, state, n)
        block = next(b for b in section['blocks'] if b['kind'] == 'table')
        block['rows'][0][0] = 'Description. See Figure 1.' if n == 4 else 'Methods. See Figure 8.'
        sections.append(dict(chapter_id=section['id'], edits=[dict(id=block['id'], rows=block['rows'])],
                             method_sources=[]))
    tables = action('tables', dict(expected_revision=state['revision'], chapters=sections))
    purpose = _text(client, state, 1, 'Inspection. See Figures 1&2.')
    doc, _, _, excluded = _project(lab, [purpose, tables, group])
    assert 'Inspection. See Figures 1&2.' in _paragraphs(doc)
    cells = {c.text for t in doc.tables for c in t._cells}
    assert 'Description. See Figure 1.' in cells and 'Methods. See Figure 8.' not in cells, excluded
    sections[1]['edits'][0]['rows'][0][0] = 'Methods. See Figure 3.'
    doc, _, _, _ = _project(lab, [purpose, tables, group])
    assert {'Description. See Figure 1.', 'Methods. See Figure 3.'} <= {c.text for t in doc.tables for c in t._cells}
    assert path.read_bytes() == original_bytes


def test_missing_eighth_preserves_signed_reference_and_sample_text_with_retained_layout(lab, seven_photos):
    client = lab['client']
    state, path, group, _ = seven_photos
    original_bytes = path.read_bytes()
    ok(client.post(CONFIRM, json=confirm(basis=ok(client.get(WORD))['basis'], result='No damage. See Figure 7.')))
    current = chapter(client, state, 3)['photo_plan']['groups']
    sample = _sample(client, state, [_paragraph(client, state, 'See Figures 1&2.')], current)
    doc, rows, _, excluded = _project(lab, [sample, group])
    assert rows[0]['result'] == 'No damage. See Figure 7.'
    assert 'See Figures 1&2.' in _paragraphs(doc), excluded
    assert _pictures(doc) == _pictures(Document(path))
    assert path.read_bytes() == original_bytes


def test_missing_eighth_does_not_approve_changed_or_replaced_sample_slot(lab, seven_photos):
    client = lab['client']
    state, path, group, _ = seven_photos
    current = chapter(client, state, 3)['photo_plan']['groups']
    original_bytes = path.read_bytes()
    for change in ('delete', 'swap', 'replace'):
        layout = deepcopy(current)
        photos = layout[0]['photos']
        if change == 'delete':
            photos.pop(0)
        elif change == 'swap':
            photos.reverse()
        else:
            photos[0] = dict(file_index=0, replaced_slot_id=photos[0]['slot_id'])
        sample = _sample(client, state, [_paragraph(client, state, 'Check Figure 1.')], layout,
                         FILES[:1] if change == 'replace' else ())
        doc, _, _, excluded = _project(lab, [sample, group])
        assert 'Check Figure 1.' not in _paragraphs(doc), (change, excluded)
        assert any(e.get('block_id') for e in excluded)
    assert path.read_bytes() == original_bytes


@pytest.mark.parametrize('text, retained', [('See Figures 1 and 8.', False), ('See Figures 1, 3 and 7.', True)])
def test_restored_eighth_preserves_verified_citations_and_checks_the_actual_append(lab, seven_photos, text, retained):
    from backend.domain.report_authoring import ReportAuthoringConflict

    client = lab['client']
    state, path, group, upload = seven_photos
    before = path.read_bytes(), _stored(lab)
    sample = action('chapter', dict(expected_revision=state['revision'],
                    chapter_id=chapter(client, state, 3)['id'], edits=[_paragraph(client, state, text)]))
    data, held = run(lab, chapters=[sample, group])
    assert (text in _paragraphs(Document(BytesIO(data)))) == retained
    group['files'][0]['content'] = upload
    with pytest.raises(ReportAuthoringConflict):
        run(lab, held['plan_id'], chapters=[sample, group])
    recovered, plan = run(lab, chapters=[sample, group])
    doc = Document(BytesIO(recovered))
    assert not plan['excluded'], plan['excluded']
    assert text in _paragraphs(doc) and 'Figure 8: Extra' in _paragraphs(doc)
    assert _pictures(doc)[:7] == _pictures(Document(path)) and len(doc.inline_shapes) == 8
    assert before == (path.read_bytes(), _stored(lab))


def test_missing_replacement_does_not_borrow_the_old_number_for_wording_or_a_signed_result(lab, seven_photos):
    client = lab['client']
    state, path, group, _ = seven_photos
    target = group['request']['photo_plan']['groups']
    target.pop()
    photos = target[0]['photos']
    photos[0] = dict(file_index=0, replaced_slot_id=photos[0]['slot_id'])
    purpose = _text(client, state, 1, 'New setup. See Figure 3.')
    sample = action('chapter', dict(expected_revision=state['revision'],
                    chapter_id=chapter(client, state, 3)['id'], edits=[_paragraph(client, state, 'See Figure 2.')]))
    ok(client.post(CONFIRM, json=confirm(basis=ok(client.get(WORD))['basis'], result='No damage. See Figure 3.')))
    doc, rows, _, excluded = _project(lab, [purpose, sample, group])
    assert 'See Figure 2.' in _paragraphs(doc)
    assert 'New setup. See Figure 3.' not in _paragraphs(doc) and not rows, excluded
    assert next(t for t in doc.tables if len(t.columns) == 6).cell(1, 4).text == ''
    assert _pictures(doc) == _pictures(Document(path))


def test_duplicate_original_slot_or_number_cannot_supply_a_reference():
    from backend.application.report_authoring.save_parts import original_photos

    def group(start, slot):
        return dict(photo_plan=dict(start=start, groups=[dict(photos=[dict(slot_id=slot)])]))

    chapter = dict(number=6, result_photos=[group(1, 'a'), group(2, 'a'), group(3, 'b'), group(3, 'c'), group(4, 'd')])
    assert original_photos([chapter]) == {4}


@pytest.mark.parametrize('previously_written', [False, True])
def test_private_receipt_follows_each_move_without_resigning(lab, galleries, previously_written):
    from backend.api.routes_report_authoring import get_working_report_preparation
    from backend.application.report_authoring.photo_evidence import active_photos
    from backend.application.report_authoring.save_evidence import Publication
    from backend.application.report_authoring.save_plan import plan_report
    from backend.application.report_authoring.worksheet_adoption import Comparison
    from backend.domain.report_authoring import ReportAuthoringConflict
    from tests.integration.test_worksheet_adoption import adopt, command

    path, edits = galleries
    before, client = path.read_bytes(), lab['client']
    basis = ok(client.get(WORD))['basis']
    signed = ok(client.post(CONFIRM, json=confirm(basis=basis, result='No damage. See Figure 3.')))
    if previously_written:
        ok(adopt(client, command(client)))
        before = path.read_bytes()
        for edit in edits:
            edit['request']['expected_revision'] = _stored(lab).revision
    state = _stored(lab)
    _, preview = run(lab, chapters=edits)
    publication = Publication()
    with lab['factory']() as db:
        service = dependencies.get_report_authoring_service(db, lab['settings'])
        prepare = get_working_report_preparation(service)
        editor = dict(expected_revision=state.revision, chapters=edits)
        data, info = plan_report(prepare, 'P1', editor, expected_plan_id=preview['plan_id'], publication=publication)
        assert data and info['status'] == 'ready', info
        assert info['applied'][0]['block_remap']
        publication.verify()
        assert len(publication.state.sources) == len(state.sources) + 1
        assert publication.state.outputs == state.outputs
        evidence = publication.evidence
        assert evidence['wording']['1']['origin'] == 'manual'
        assert len(evidence['result_groups']) == 2 and len(json.dumps(evidence)) < 50000
        record, = evidence['worksheet_rows']
        assert record['result'] == 'No damage. See Figure 5.'
        output = dict(output_id='isolated', artifact=dict(sha256='digest'), operation='incremental_save',
                      parent_output_id=state.outputs[-1]['output_id'], evidence=evidence)
        staged = replace(publication.state, outputs=(*state.outputs, output))
        ws = service.worksheet()
        matrix = ws._plan('P1', 'cmv-1')
        result = Comparison(ws, staged, matrix, data, 'digest').check(signed)
        assert result['word_state'] == 'written' and result['decision'] == signed['decision']
        photos = active_photos(service.document_review._ancestors(staged, output))
        assert set(photos) == {f'photo-{i}' for i in range(1, 6)}
        assert photos['photo-1'][2] is None and photos['photo-5'][2] == 'cmv-1'
        assert path.read_bytes() == before and _stored(lab) == state
        with pytest.raises(ReportAuthoringConflict):
            plan_report(prepare, 'P1', editor, expected_plan_id='old', publication=publication)
        assert not publication.evidence and publication.state is None


def test_joint_upload_stages_one_source_and_keeps_the_final_slot_in_each_group(lab):
    from backend.api.routes_report_authoring import get_working_report_preparation
    from backend.application.report_authoring.save_evidence import Publication
    from backend.application.report_authoring.save_plan import plan_report

    empty(lab)
    client = lab['client']
    state = begin(client)
    edits = [_sample(client, state, [], [_gallery(0, 'Sample')], FILES[:1])]
    for group in chapter(client, state)['result_photos']:
        edit = group_edit(client, state, [_gallery(0, group['group_label'])], FILES[:1])
        edit['request']['group_id'] = group['group_id']
        edits.append(edit)
    _, preview = run(lab, chapters=edits)
    before = _stored(lab)
    publication = Publication()
    with lab['factory']() as db:
        service = dependencies.get_report_authoring_service(db, lab['settings'])
        editor = dict(expected_revision=before.revision, chapters=edits)
        data, plan = plan_report(get_working_report_preparation(service), 'P1', editor,
                                 expected_plan_id=preview['plan_id'], publication=publication)
        assert plan['status'] == 'ready' and len(Document(BytesIO(data)).inline_shapes) == len(edits)
        photo, = publication.state.sources[len(before.sources):]
        assert not service.assets.path('P1', photo).exists()
        assignments = publication.evidence['assignments']
        assert {a['source_id'] for a in assignments} == {photo.source_id}
        assert {a['slot_id'] for a in assignments} == {f'photo-{i+1}' for i in range(len(edits))}
        for item in plan['applied']:
            if 'result_group' in item:
                assert item['final_slot_ids'] == [f"photo-{item['index'] + 1}"]
        publication.retain()
        publication.verify()
        assert service.assets.read('P1', photo) == FILES[0][1]
    assert before == _stored(lab)


def test_new_upload_does_not_lend_its_number_to_a_signature_or_replace_a_staged_photo(lab):
    from backend.api.routes_report_authoring import get_working_report_preparation
    from backend.application.report_authoring.save_evidence import Publication
    from backend.application.report_authoring.save_plan import plan_report
    from backend.domain.report_authoring import ReportAuthoringConflict

    empty(lab)
    client = lab['client']
    state = begin(client)
    ok(client.post(CONFIRM, json=confirm(result='See Figure 1.')))
    sample = _sample(client, state, [_paragraph(client, state)], [_gallery(0, 'Conflict')],
                     [(FILES[0][0], FILES[1][1])])
    group = group_edit(client, state, [_gallery(0, 'Accepted')], FILES[:1])
    before = _stored(lab)
    publication = Publication()
    with lab['factory']() as db:
        service = dependencies.get_report_authoring_service(db, lab['settings'])
        editor = dict(expected_revision=before.revision, chapters=[sample, group])
        data, plan = plan_report(get_working_report_preparation(service), 'P1', editor, publication=publication)
        assert plan['status'] == 'partial' and not plan['targets']
        assert any(item['status'] == 'figure_pending' for item in plan['excluded'])
        assert any('filename' in item['reason'] for item in plan['excluded']), '\n'.join(
            item['reason'] for item in plan['excluded'])
        doc = Document(BytesIO(data))
        assert _pictures(doc) == [FILES[0][1]] and 'Received lot A.' in _paragraphs(doc)
        assert 'worksheet_rows' not in publication.evidence
        photo, = publication.state.sources[len(before.sources):]
        assert not service.assets.path('P1', photo).exists()
        publication.verify()
        ok(client.post(DRAFTS, json=edit(1, result='Edited while preparing')))
        with pytest.raises(ReportAuthoringConflict, match='Worksheet or Matrix changed'):
            publication.verify()
