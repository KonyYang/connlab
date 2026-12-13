"""Chapters 1 and 2 share a single editing surface, not a single Word paragraph."""
from zipfile import ZipFile

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
import pytest

from backend.api.routes_report_chapters import BlockEdit
from backend.infrastructure.office.report_authoring.chapters import (
    PART, WordChapters, historical_paragraphs, narrative_edits,
)
from backend.infrastructure.office.report_purpose import read_historical_purpose, write_purpose


def _report(number):
    doc = Document()
    doc.add_paragraph('1. PURPOSE' if number == 1 else '2. CONCLUSIONS')
    paragraph = doc.add_paragraph('Review ', 'Body Text')
    paragraph.add_run('A').bold = True
    return doc


def _end(doc, number, path):
    doc.add_paragraph('2. CONCLUSIONS' if number == 1 else '3. SAMPLE DESCRIPTION')
    doc.add_paragraph('Intact.')
    doc.save(path)


def _edit(block, *paragraphs):
    return dict(id=block['id'], text='\n'.join(paragraphs), paragraphs=list(paragraphs))


@pytest.mark.parametrize('number', [1, 2])
def test_structured_split_merge_clear_reopen_and_retain_locations(tmp_path, number):
    src, split, merged, cleared = [tmp_path/name for name in ('a.docx', 'b.docx', 'c.docx', 'd.docx')]
    doc = _report(number)
    doc.add_paragraph('').paragraph_format.keep_with_next = True
    _end(doc, number, src)
    previous = src.read_bytes()
    writer = WordChapters()
    initial, following = writer.inspect(src)
    anchor, = initial['blocks']
    transfer = {}
    writer.apply(src, split, initial['id'], [_edit(anchor, 'Review ', 'A', 'B\nC')], photo_result=transfer)
    assert src.read_bytes() == previous
    assert transfer['paragraph_remap'] == {'2': 4, '3': 5, '4': 6}
    reopened, later = writer.inspect(split)
    assert [b['text'] for b in reopened['blocks']] == ['Review ', 'A', 'B\nC']
    assert transfer['block_remap'][anchor['id']] == [b['id'] for b in reopened['blocks']]
    assert later['blocks'][0]['text'] == following['blocks'][0]['text']
    with ZipFile(src) as old, ZipFile(split) as new:
        assert old.namelist() == new.namelist()
        assert all(old.read(part) == new.read(part) for part in old.namelist() if part != PART)
    saved = Document(split).paragraphs
    assert saved[2].runs[0].bold and saved[2].style.name == 'Body Text'
    assert len(saved[3]._p.xpath('./w:r/w:br')) == 1
    assert saved[4]._p.xml == Document(src).paragraphs[2]._p.xml
    p, q, r = reopened['blocks']
    # Use reversed request order. Deleting one of two identically styled nodes
    # must target the original anchor even after another node changes position.
    result = {}
    writer.apply(split, merged, reopened['id'], [_edit(q), dict(id=p['id'], text='Review A')], photo_result=result)
    assert result['paragraph_remap']['2'] is None
    assert result['paragraph_remap']['3'] == 2
    saved = Document(merged).paragraphs
    assert saved[1].runs[-1].text == 'A' and saved[1].runs[-1].bold
    assert saved[2].text == 'B\nC'
    chapter = writer.inspect(merged)[0]
    first, last = chapter['blocks']
    writer.apply(merged, cleared, chapter['id'], [dict(id=first['id'], text=''), _edit(last)])
    empty = writer.inspect(cleared)[0]['blocks']
    assert len(empty) == 1 and empty[0]['editable'] and empty[0]['text'] == ''
    assert [p.text for p in Document(cleared).paragraphs][1:3] == ['', '']
    with pytest.raises(ValueError, match='changed'):
        writer.apply(merged, tmp_path/'stale.docx', chapter['id'], [_edit(r, 'Stale')])


@pytest.mark.parametrize('number', [1, 2])
def test_tracked_paragraph_mark_retains_physical_sources_and_protected_objects(tmp_path, number):
    src, dst = tmp_path/'tracked.docx', tmp_path/'edited.docx'
    doc = _report(number)
    measured = doc.add_paragraph('21.02 °C')
    props = OxmlElement('w:rPr')
    props.append(OxmlElement('w:del'))
    measured._p.get_or_add_pPr().append(props)
    conditions = doc.add_paragraph(' at ')
    for name, value in (('del', '400 A'), ('ins', '480 A')):
        change = OxmlElement('w:' + name)
        run = OxmlElement('w:r')
        token = OxmlElement('w:t' if name == 'ins' else 'w:delText')
        token.text = value
        run.append(token)
        change.append(run)
        conditions._p.append(change)
    doc.add_paragraph('').add_run()._r.append(OxmlElement('w:drawing'))
    field = doc.add_paragraph('Reference')
    field._p.append(OxmlElement('w:fldSimple'))
    doc.add_paragraph('')
    doc.add_paragraph('End.')
    # An original layout spacer with tracked formatting is still a spacer,
    # never a spurious inline object and never an editable paragraph.
    doc.add_paragraph('')._p.get_or_add_pPr().append(OxmlElement('w:pPrChange'))
    _end(doc, number, src)
    writer = WordChapters()
    chapter = writer.inspect(src)[0]
    ordinary, joined, picture, field, spacer, last = chapter['blocks']
    assert joined['text'] == '21.02 °C at 480 A'
    assert [s.split('-')[0] for s in joined['source_ids']] == ['2', '3']
    assert spacer['layout_spacer']
    for blocked in (joined, picture, field, spacer):
        assert not blocked['editable']
        with pytest.raises(ValueError, match='protected'):
            writer.apply(src, dst, chapter['id'], [_edit(blocked, 'New')])
    with pytest.raises(ValueError, match='protected'):
        writer.apply(src, dst, chapter['id'], [dict(id=ordinary['id'], text='Review AEnd.'), _edit(last)])
    writer.apply(src, dst, chapter['id'], [_edit(ordinary, 'New\ntext')])
    assert [p._p.xml for p in Document(src).paragraphs[2:]] == [p._p.xml for p in Document(dst).paragraphs[2:]]
    if number == 1:
        assert '21.02 °C at 480 A' in read_historical_purpose(dst)


@pytest.mark.parametrize('number', [1, 2])
def test_no_change_preserves_identical_bytes_and_bookmarks_cannot_be_copied(tmp_path, number):
    src, dst = tmp_path/'marked.docx', tmp_path/'copy.docx'
    doc = _report(number)
    marked = doc.add_paragraph('Important')
    for name in ('bookmarkStart', 'bookmarkEnd'):
        tag = OxmlElement('w:' + name)
        tag.set(qn('w:id'), '88')
        if name == 'bookmarkStart':
            tag.set(qn('w:name'), 'Scope')
            marked._p.insert(0, tag)
        else:
            marked._p.append(tag)
    _end(doc, number, src)
    writer = WordChapters()
    chapter = writer.inspect(src)[0]
    ordinary, protected = chapter['blocks']
    assert not writer.apply(src, dst, chapter['id'], [_edit(ordinary, ordinary['text'])])
    assert src.read_bytes() == dst.read_bytes()
    assert not protected.get('structural_editable', True)
    for change in (_edit(protected), _edit(protected, 'Important', 'New')):
        with pytest.raises(ValueError, match='protected'):
            writer.apply(src, dst, chapter['id'], [change])
    writer.apply(src, dst, chapter['id'], [_edit(ordinary, 'New', 'Same chapter')])
    assert Document(dst).paragraphs[3]._p.xml == Document(src).paragraphs[2]._p.xml


def test_structure_payload_is_explicit_consistent_and_scoped(tmp_path):
    with pytest.raises(ValueError):
        BlockEdit(id='x', text='conflicting', paragraphs=['A', 'B'])
    assert BlockEdit(id='x', text='A\nB', paragraphs=['A', 'B']).paragraphs == ['A', 'B']
    src, dst = tmp_path/'sample.docx', tmp_path/'invalid.docx'
    doc = Document()
    doc.add_paragraph('3. SAMPLE DESCRIPTION')
    doc.add_paragraph('Sample')
    doc.save(src)
    writer = WordChapters()
    chapter = writer.inspect(src)[0]
    with pytest.raises(ValueError, match='Purpose'):
        writer.apply(src, dst, chapter['id'], [_edit(chapter['blocks'][0], 'A', 'B')])


@pytest.mark.parametrize('number', [1, 2])
def test_single_frame_preserves_mixed_paste_empty_lines_and_legacy_breaks(tmp_path, number):
    src, dst, legacy = tmp_path/'src.docx', tmp_path/'mixed.docx', tmp_path/'old.docx'
    doc = _report(number)
    _end(doc, number, src)
    writer = WordChapters()
    chapter = writer.inspect(src)[0]
    lines = ['Review A\nmore', '', 'again\tplease', '', '', 'End.']
    edits = narrative_edits(chapter['blocks'], lines)
    writer.apply(src, dst, chapter['id'], edits)
    assert [p.text for p in Document(dst).paragraphs[1:-2]] == lines
    assert [b['text'] for b in writer.inspect(dst)[0]['blocks']] == lines
    single = {'id': edits[0]['id'], 'text': edits[0]['text']}
    writer.apply(src, legacy, chapter['id'], [single])
    assert [p.text for p in Document(legacy).paragraphs[1:-2]] == ['\n'.join(lines)]


def test_legacy_purpose_generator_uses_same_structure_and_preserves_styled_spacing(tmp_path):
    src, dst = tmp_path/'original.docx', tmp_path/'generated.docx'
    doc = _report(1)
    doc.add_paragraph('').paragraph_format.keep_with_next = True
    _end(doc, 1, src)
    lines = ['Review ', 'A', 'More\ntext']
    write_purpose(doc, lines)
    doc.save(dst)
    saved = Document(dst)
    assert [p.text for p in saved.paragraphs[1:-2]] == [*lines, '']
    assert saved.paragraphs[2].runs[0].bold
    assert saved.paragraphs[-3]._p.xml == Document(src).paragraphs[2]._p.xml
    before = saved.element.xml
    write_purpose(saved, '\n'.join(lines))
    assert saved.element.xml == before


def test_lone_stop_is_only_omitted_from_historical_wording(tmp_path):
    src = tmp_path/'historical.docx'
    doc = _report(1)
    doc.add_paragraph('.')
    _end(doc, 1, src)
    before = src.read_bytes()
    blocks = WordChapters().inspect(src)[0]['blocks']
    assert [b['text'] for b in blocks] == ['Review A', '.']
    assert historical_paragraphs(blocks) == ['Review A']
    assert read_historical_purpose(src) == 'Review A'
    assert read_historical_purpose(src, allow_empty=True) == 'Review A\n.'
    assert src.read_bytes() == before


@pytest.mark.office_integration
def test_narrative_paragraphs_survive_installed_word_customer_conversion(tmp_path):
    from docx.shared import Pt
    from backend.infrastructure.office.customer_report_document_gateway import CustomerReportDocumentGateway
    from tests.unit.test_customer_report_document_gateway import _minimal_document

    original, intermediate, internal, template, customer = [
        tmp_path/f'{name}.docx' for name in ('original', 'one', 'internal', 'template', 'customer')]
    _minimal_document(original, customer=False)
    doc = Document(original)
    header = doc.sections[0].first_page_header.tables[0]
    header.add_column(Pt(60))
    header.cell(4, 1).text = 'Sample qualification'
    doc.save(original)
    client = Document()
    client.sections[0].different_first_page_header_footer = True
    first = client.sections[0].first_page_header.add_table(rows=5, cols=3, width=Pt(360))
    first.cell(0, 1).text = 'CUSTOMER TEST REPORT'
    first.cell(2, 0).text = 'WW-XXXX-YY-ZZZ'
    continuation = client.sections[0].header.add_table(rows=1, cols=1, width=Pt(360))
    continuation.cell(0, 0).text = 'Report No. XX-YY-ZZZ'
    client.add_section()
    client.save(template)

    writer = WordChapters()
    expected = {1: ['Inspect the sample.\nScope A.', 'Additional instructions.'],
                2: ['Review complete.', 'No added scope.\nRefer to results.']}
    for number, source, target in ((1, original, intermediate), (2, intermediate, internal)):
        chapter = next(c for c in writer.inspect(source) if c['number'] == number)
        edits = narrative_edits(chapter['blocks'], expected[number])
        assert writer.apply(source, target, chapter['id'], edits)
    before = (internal.read_bytes(), template.read_bytes())
    CustomerReportDocumentGateway().generate_customer_report(
        source_path=internal, template_path=template, output_path=customer)
    for path in (internal, customer):
        chapters = writer.inspect(path)
        for number, paragraphs in expected.items():
            chapter = next(c for c in chapters if c['number'] == number)
            assert [b['text'] for b in chapter['blocks'] if b.get('text')] == paragraphs
    assert (internal.read_bytes(), template.read_bytes()) == before
