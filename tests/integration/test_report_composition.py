"""Unsaved Report edits must use the same Word targets without publishing them."""
from base64 import b64encode
from contextlib import contextmanager
from datetime import date
from io import BytesIO

from docx import Document
import pytest

from backend.api.dependencies import get_report_authoring_service
from backend.api.routes_report_chapters import GroupPhotoWrite, SampleWrite
from backend.application.report_authoring.chapter_projection import chapter_inputs, project_chapters
from backend.application.report_authoring.live import latest
from backend.domain.report_authoring import ReportAuthoringConflict
from tests.fixtures.worksheet_execution import seed_checked
from tests.integration.test_report_group_photos import (
    FILES, chapter, prepare_groups, upload_plan, write,
)
from tests.integration.test_report_revision import (
    LIVE, _revision, _selection, initial_release_draft, project_revision,
)
from tests.integration.test_report_r3c_equipment import equipment, section_lab
from tests.integration.test_report_tables import _draft
from tests.integration.test_worksheet_adoption import (
    BASE, WORD, _stored, begin, configured_profile, confirm, empty, lab, ok, original, sync,
)


@contextmanager
def session(lab):
    with lab['factory']() as db:
        service = get_report_authoring_service(db, lab['settings'])
        state = service.repository.get('P1')
        yield service, state, service.assets.read('P1', latest(state))


def action(kind, request, files=()):
    return dict(kind=kind, request=request, files=[
        dict(name=name, content=b64encode(content).decode('ascii')) for name, content in files])


def group_edit(client, state, groups, files=()):
    context = state['context']
    request = GroupPhotoWrite(expected_revision=state['revision'], chapter_id=chapter(client, state)['id'],
                              matrix_id=context['matrix_id'], group_id=context['steps'][0]['group_id'],
                              photo_plan=dict(groups=groups)).model_dump()
    return action('group', request, files)


def test_local_sample_and_group_photos_preserve_manual_result_and_never_retain(lab, monkeypatch):
    client = lab['client']
    saved = prepare_groups(lab)
    group = group_edit(client, saved, upload_plan(), FILES)
    samples = chapter(client, saved, 3)
    sample = action('sample', SampleWrite(
        expected_revision=saved['revision'], chapter_id=samples['id'],
        edits=[dict(id=samples['blocks'][0]['id'], text='Samples observed.')],
        photo_plan=dict(groups=[dict(caption='As received', photos=[dict(file_index=0)])]),
    ).model_dump(), FILES[:1])
    with session(lab) as (service, state, source):
        monkeypatch.setattr(service.assets, 'retain', lambda *a: pytest.fail('preview retained an asset'))
        projected, _ = project_chapters(service, state, source, [sample, group], working=True)
        doc = Document(BytesIO(projected))
        assert len(doc.inline_shapes) == 4
        assert 'Samples observed.' in [p.text for p in doc.paragraphs]
        assert [cell.text for cell in next(t for t in doc.tables if len(t.columns) == 6).rows[1].cells[4:]] == [
            'Manual result', 'Accept.']
        with pytest.raises(ValueError):
            project_chapters(service, state, source, [sample, group], working=False)
        assert service.assets.read('P1', latest(state)) == source
    assert _stored(lab) == state
    with session(lab) as (service, state, source):
        projected, _ = project_chapters(service, state, source, [group], working=False)
    ok(write(client, saved, upload_plan(), FILES))
    with session(lab) as (_, _, written):
        assert Document(BytesIO(projected))._element.xml == Document(BytesIO(written))._element.xml


def test_working_draft_renumbers_projected_result_but_write_still_guards_pending(lab):
    from backend.application.report_authoring import worksheet_publish
    path = original(lab)
    client = lab['client']
    pair = [dict(caption='Inspection', photos=[dict(file_index=i) for i in range(2)])]
    saved = ok(write(client, ok(client.get(BASE)), pair, FILES[:2]))
    groups = chapter(client, saved)['result_photos'][0]['photo_plan']['groups']
    groups[0]['photos'].reverse()
    group = group_edit(client, saved, groups)
    before = path.read_bytes()
    seed_checked(lab, confirm(basis=ok(client.get(WORD))['basis'], result='No damage. See Figure 1.'))
    with session(lab) as (service, state, source):
        ws = service.worksheet()
        plan, current, _, result = worksheet_publish._inputs(ws, 'P1', 'cmv-1')
        manifest, rows, _ = worksheet_publish._build(ws, current, plan, result, result['adoption']['token'], None)
        with pytest.raises(ReportAuthoringConflict, match='Step 1'):
            project_chapters(service, state, source, [group], working=False)
        with pytest.raises(ReportAuthoringConflict, match='Step 1'):
            project_chapters(service, state, source, [group], working=True, projected_rows=manifest['targets'])
        projected, warnings = project_chapters(service, state, rows, [group], working=True,
                                               projected_rows=manifest['targets'])
        assert service.read_worksheet(projected)[0][0]['rows'][0][4:] == ['No damage. See Figure 2.', 'Pass']
        assert any('Figure' in note for note in warnings)
    assert path.read_bytes() == before and _stored(lab) == state


def test_table_draft_resolves_both_chapters_and_keeps_original(lab):
    with lab['factory']() as db:
        service = get_report_authoring_service(db, lab['settings'])
        _, request = _draft(service)
        state = service.repository.get('P1')
        original_data = service.assets.read('P1', latest(state))
        edit = action('tables', request.model_dump(exclude_none=True))
        projected, _ = project_chapters(service, state, original_data, [edit], working=False)
        doc = Document(BytesIO(projected))
        assert doc.tables[0].cell(2, 1).text == '3+2*'
        assert doc.tables[1].cell(1, 3).text == 'Visual check\nInspect contacts'
        assert 'Retained observations' == doc.paragraphs[-1].text
        assert service.assets.read('P1', latest(state)) == original_data
        edit['request']['expected_revision'] -= 1
        with pytest.raises(ReportAuthoringConflict):
            project_chapters(service, state, original_data, [edit], working=True)


def test_initial_revision_and_narrative_resolve_original_ids_and_protect_history(lab, initial_release_draft):
    path, _, saved = initial_release_draft
    purpose = chapter(lab['client'], saved, 1)
    text = action('chapter', dict(expected_revision=saved['revision'], chapter_id=purpose['id'],
                  edits=[dict(id=purpose['blocks'][0]['id'], text='New purpose.\nSecond paragraph.',
                              paragraphs=['New purpose.', 'Second paragraph.'])]))
    revision = action('revision', dict(_selection(saved), mode='initial', description='Original Release',
                                       revision_date=date(2026, 12, 3)))
    with session(lab) as (service, state, source):
        projected, _ = project_chapters(service, state, source, [text, revision], working=True)
        doc = Document(BytesIO(projected))
        assert doc.paragraphs[2].text == 'Second paragraph.'
        assert [c.text for c in doc.tables[0].rows[1].cells] == ['A', 'All', 'Original Release', '03/Dec/2026']
    assert path.read_bytes() == source and _stored(lab) == state


def test_successor_only_uses_reviewed_source_and_never_creates_revision(lab, project_revision):
    path, _, saved = project_revision
    preview = ok(lab['client'].post(LIVE + '/revision/preview', json=_selection(saved)))
    request = _revision(saved, preview, revision_date=date(2026, 12, 3), mode='successor')
    edit = action('revision', request)
    with session(lab) as (service, state, source):
        projected, _ = project_chapters(service, state, source, [edit], working=False)
        assert Document(BytesIO(projected)).tables[0].cell(2, 0).text == 'B'
        destination = path.with_name(preview['target_file_name'])
        assert not destination.exists()
        chapter_inputs(service, state, [edit])
        destination.write_bytes(b'concurrent report')
        with pytest.raises(ReportAuthoringConflict):
            chapter_inputs(service, state, [edit])
    assert path.read_bytes() == source and _stored(lab) == state


def test_header_and_conclusion_use_the_word_targets_without_signing(lab, initial_release_draft):
    path, _, _ = initial_release_draft
    doc = Document(path)
    revision = doc.paragraphs[2]
    revision.insert_paragraph_before('2. CONCLUSIONS')
    revision.insert_paragraph_before('Unreviewed observations.')
    doc.save(path)
    client = lab['client']
    saved = sync(client)
    header = chapter(client, saved, 0)
    section = chapter(client, saved, 2)
    text = action('chapter', dict(expected_revision=saved['revision'], chapter_id=section['id'],
                  edits=[dict(id=section['blocks'][0]['id'], text='Actual inspection pending.')]))
    title = header['header']['editable_word_fields']['title']
    cover = action('chapter', dict(expected_revision=saved['revision'], chapter_id=header['id'],
                   header_source_sha256=header['header']['source_sha256'],
                   edits=[dict(id=title, text='Edited title')]))
    with session(lab) as (service, state, source):
        projected, _ = project_chapters(service, state, source, [cover, text], working=True)
        result = Document(BytesIO(projected))
        assert 'Actual inspection pending.' in [p.text for p in result.paragraphs]
        assert result.sections[0].first_page_header.tables[0].cell(3, 1).text == 'Edited title'
        with pytest.raises(ReportAuthoringConflict, match='pending header'):
            project_chapters(service, state, source, [cover, text], working=False)
        cover['request']['edits'] = []
        automatic, _ = project_chapters(service, state, source, [cover, text], working=False)
        assert Document(BytesIO(automatic)).sections[0].first_page_header.tables[0].cell(3, 1).text == 'Qualification'
        cover['request']['header_source_sha256'] = '0' * 64
        with pytest.raises(ReportAuthoringConflict, match='Reload the header'):
            project_chapters(service, state, source, [cover], working=False)
    assert path.read_bytes() == source and _stored(lab) == state


def test_equipment_projection_keeps_manual_fields_and_detects_catalog_changes(lab, equipment):
    preview, update, contents, _, book = equipment
    choice = preview()
    with session(lab) as (service, state, source):
        edits = [action('equipment', dict(expected_revision=state.revision, expected_sha256=latest(state).sha256,
                       catalog_sha256=choice['catalog_sha256'], report_ids=['L-0002', 'DG-Q-0190', 'q-0190']))]
        baseline = chapter_inputs(service, state, edits)
        projected, _ = project_chapters(service, state, source, edits, working=True)
        table = Document(BytesIO(projected)).tables[-1]
        compared = [[cell.text for cell in row.cells] for row in table.rows[1:]]
        assert compared[0][1] == 'Manual brand' and compared[1][2] == 'DG-Q-0190'
        before = book.read_bytes()
        book.write_bytes(b'Another calibration version')
        assert chapter_inputs(service, state, edits) != baseline
        with pytest.raises(ReportAuthoringConflict, match='calibration workbook changed'):
            project_chapters(service, state, source, edits, working=True)
        book.write_bytes(before)
    assert _stored(lab) == state
    assert contents(update()) == compared


def test_lost_retained_photo_invalidates_inputs_and_duplicate_media_matches_writer(lab):
    client = lab['client']
    state = prepare_groups(lab)
    group = group_edit(client, state, [dict(photos=[dict(file_index=0), dict(file_index=0)])], FILES[:1])
    with session(lab) as (service, saved, data):
        with pytest.raises(ValueError, match='already in this Group'):
            project_chapters(service, saved, data, [group], working=True)
    assert _stored(lab) == saved
    state = ok(write(client, state, upload_plan(), FILES))
    selection = state['sources'][-1]['source_id']
    group = group_edit(client, state, [dict(photos=[dict(source_id=selection)])])
    with session(lab) as (service, saved, data):
        chapter_inputs(service, saved, [group])
        projected, _ = project_chapters(service, saved, data, [group], working=True)
        assert len(Document(BytesIO(projected)).inline_shapes) == 1
        service.assets.path('P1', service._source(saved, selection)).write_bytes(b'changed fixture')
        with pytest.raises(ValueError, match='retained evidence'):
            chapter_inputs(service, saved, [group])
    assert _stored(lab) == saved


def test_unsaved_conclusion_follows_photo_identity_after_splitting_paragraphs(lab):
    path = original(lab)
    doc = Document(path)
    heading = next(p for p in doc.paragraphs if p.text == '6. TEST RESULTS')
    heading.insert_paragraph_before('2. CONCLUSIONS')
    heading.insert_paragraph_before('Manual wording.')
    doc.save(path)
    client = lab['client']
    state = ok(write(client, sync(client), upload_plan(), FILES))
    section = chapter(client, state, 2)
    paragraphs = ['Check photographs.', 'Review Figure 1.']
    draft = action('chapter', dict(expected_revision=state['revision'], chapter_id=section['id'],
                   edits=[dict(id=section['blocks'][0]['id'], text='\n'.join(paragraphs), paragraphs=paragraphs)]))
    groups = chapter(client, state)['result_photos'][0]['photo_plan']['groups']
    groups[0]['photos'].reverse()
    group = group_edit(client, state, groups)
    with session(lab) as (service, saved, data):
        edits = [group, draft]
        projected, _ = project_chapters(service, saved, data, edits, working=True)
        assert 'Review Figure 3.' in [p.text for p in Document(BytesIO(projected)).paragraphs]
        assert group['request']['chapter_id'] == chapter(client, state)['id']
    assert _stored(lab) == saved and path.read_bytes() == data


def test_new_test_conditions_flag_an_affected_working_result(lab):
    from backend.application.report_authoring.worksheet_adoption import creation_ticket
    from backend.application.report_authoring.worksheet_publish import creation_projection

    empty(lab)
    client = lab['client']
    state = begin(client)
    seed_checked(lab, confirm(result='No damage'))
    methods = chapter(client, state, 5)
    table = next(block for block in methods['blocks'] if block['kind'] == 'table')
    table['rows'][1][2] = 'Different test conditions'
    edit = action('tables', dict(expected_revision=state['revision'], chapters=[
        dict(chapter_id=methods['id'], method_sources=[], edits=[dict(id=table['id'], rows=table['rows'])])]))
    with session(lab) as (service, saved, data):
        ws = service.worksheet()
        plan = ws._plan('P1', 'cmv-1')
        drafts = ws.recover_plan(plan)
        projected, _, manifest = creation_projection(ws, saved, plan, drafts, data,
                                                      creation_ticket(ws, saved, drafts))
        assert manifest['targets']
        _, warnings = project_chapters(service, saved, projected, [edit], working=True,
                                        projected_rows=manifest['targets'])
        assert any('Step 1' in note and 'conditions' in note for note in warnings)
    assert _stored(lab) == saved


def test_two_group_swaps_and_new_sample_recompute_all_citations_by_identity(lab):
    path = original(lab)
    doc = Document(path)
    heading = next(p for p in doc.paragraphs if p.text == '6. TEST RESULTS')
    heading.insert_paragraph_before('1. PURPOSE')
    heading.insert_paragraph_before('Reference text.')
    heading.insert_paragraph_before('3. SAMPLE DESCRIPTION')
    heading.insert_paragraph_before('Samples as received.')
    equipment_heading = next(p for p in doc.paragraphs if p.text == '7. TEST EQUIPMENT')
    doc.tables[-1]._tbl.addnext(equipment_heading._p)
    doc.save(path)
    client = lab['client']
    state = sync(client)
    for group in chapter(client, state)['result_photos']:
        photos = [dict(caption=group['group_label'], photos=[dict(file_index=0), dict(file_index=1)])]
        state = ok(write(client, state, photos, FILES[:2], group_id=group['group_id']))
    groups = chapter(client, state)['result_photos']
    assert len(groups) == 2
    changes = []
    for group in groups:
        photos = group['photo_plan']['groups']
        photos[0]['photos'].reverse()
        edit = group_edit(client, state, photos)
        edit['request']['group_id'] = group['group_id']
        changes.append(edit)
    samples = chapter(client, state, 3)
    sample = action('sample', SampleWrite(
        expected_revision=state['revision'], chapter_id=samples['id'],
        photo_plan=dict(groups=[dict(caption='As received', photos=[dict(file_index=0)])]),
    ).model_dump(), FILES[2:])
    purpose = chapter(client, state, 1)
    paragraphs = ['G1 reference to Figure 1.', 'G2 reference to Figure 3.']
    text = action('chapter', dict(expected_revision=state['revision'], chapter_id=purpose['id'],
                  edits=[dict(id=purpose['blocks'][0]['id'], text='\n'.join(paragraphs), paragraphs=paragraphs)]))
    with session(lab) as (service, saved, data):
        projected, _ = project_chapters(service, saved, data, [sample, *changes, text], working=True)
        result = Document(BytesIO(projected))
        captions = [p.text for p in result.paragraphs]
        assert 'G1 reference to Figure 3.' in captions and 'G2 reference to Figure 5.' in captions
        assert len(result.inline_shapes) == 5
        with pytest.raises(ReportAuthoringConflict):
            project_chapters(service, saved, data, [changes[0], changes[0]], working=True)
        sample['request']['edits'] = [dict(id=samples['blocks'][0]['id'], text='Inspect Figure 1.')]
        with pytest.raises(ReportAuthoringConflict, match='moved Figure'):
            project_chapters(service, saved, data, [sample, *changes], working=True)
    assert _stored(lab) == saved and path.read_bytes() == data
