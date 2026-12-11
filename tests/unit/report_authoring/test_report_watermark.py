from shutil import copyfile
from zipfile import ZipFile

from docx import Document
from docx.enum.section import WD_SECTION
from docx.oxml import parse_xml
from lxml import etree
import pytest

from backend.infrastructure.office.office_protected_document_gateway import WordPackageProtectionState


VML = 'urn:schemas-microsoft-com:vml'
W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'


def _apply(source, target, kind):
    from backend.infrastructure.office.report_authoring.report_watermark import WordReportWatermark

    assert WordReportWatermark().apply(source, target, kind) == target


def _shapes(header):
    return list(header._element.iter(f'{{{VML}}}shape'))


def _shape_text(shape):
    return shape.find(f'{{{VML}}}textpath').get('string')


def _watermarks(header):
    return [shape for shape in _shapes(header) if shape.get('id', '').startswith('PowerPlusWaterMarkObject')]


def _art(header, identity, label):
    header.paragraphs[0]._p.append(parse_xml(
        '<w:r xmlns:w="' + W + '" xmlns:v="' + VML + '"><w:pict>'
        f'<v:shape id="{identity}"><v:textpath string="{label}"/></v:shape>'
        '</w:pict></w:r>'))


def test_watermark_covers_distinct_and_linked_headers_without_replacing_other_art(tmp_path):
    source = tmp_path / 'original.docx'
    draft = tmp_path / 'draft.docx'
    interim = tmp_path / 'interim.docx'
    again = tmp_path / 'again.docx'
    word = Document()
    word.add_paragraph('Report body')
    word.settings.odd_and_even_pages_header_footer = True
    first = word.sections[0]
    first.different_first_page_header_footer = True
    first.header.paragraphs[0].text = 'Regular header'
    first.first_page_header.paragraphs[0].text = 'First page'
    first.even_page_header.paragraphs[0].text = 'Even page'
    _art(first.header, 'PowerPlusWaterMarkObjectLegacyDraft', 'DRAFT')
    _art(first.header, 'PowerPlusWaterMarkObjectLegacyInterim', 'Interim')
    _art(first.header, 'PowerPlusWaterMarkObjectConfidential', 'Confidential')
    _art(first.header, 'ProductLogo', 'DRAFT')
    other = word.add_section(WD_SECTION.NEW_PAGE)
    other.header.is_linked_to_previous = False
    other.header.paragraphs[0].text = 'Second section'
    word.save(source)
    original_bytes = source.read_bytes()

    _apply(source, draft, 'draft')
    saved = Document(draft)
    for section in saved.sections:
        for header in (section.header, section.first_page_header, section.even_page_header):
            visible = [_shape_text(shape) for shape in _watermarks(header)]
            assert visible.count('DRAFT') == 1
            assert 'Interim' not in visible
    assert saved.sections[1].first_page_header.is_linked_to_previous
    assert saved.sections[1].even_page_header.is_linked_to_previous
    captured = saved.sections[0].header
    assert captured.paragraphs[0].text == 'Regular header'
    assert {_shape_text(shape) for shape in _shapes(captured)} == {'Confidential', 'DRAFT'}
    assert any(shape.get('id') == 'ProductLogo' for shape in _shapes(captured))

    _apply(draft, interim, 'interim')
    _apply(interim, again, 'interim')
    assert source.read_bytes() == original_bytes
    assert again.read_bytes() == interim.read_bytes()
    with ZipFile(source) as before, ZipFile(interim) as changed:
        assert before.read('word/document.xml') == changed.read('word/document.xml')
        assert before.read('word/styles.xml') == changed.read('word/styles.xml')
    saved = Document(interim)
    captured = saved.sections[0].header
    shapes = [shape for shape in _watermarks(captured) if _shape_text(shape) == 'Interim']
    assert len(shapes) == 1
    assert sum(_shape_text(shape) == 'DRAFT' for shape in _shapes(captured)) == 1  # The unrelated logo.
    shape, = shapes
    assert shape.get('fillcolor') == '#8db3e2'
    assert shape.find(f'{{{VML}}}fill').get('opacity') == '.5'
    assert all(mark in shape.get('style') for mark in ('rotation:315', 'z-index:-', 'width:592.2pt', 'height:169.2pt'))
    assert shape.find(f'{{{VML}}}textpath').get('style') == 'font-family:"Arial";font-size:1pt'


def test_watermark_creates_missing_active_header_parts_and_never_replaces_target(tmp_path):
    source = tmp_path / 'no-headers.docx'
    target = tmp_path / 'with-headers.docx'
    word = Document()
    word.sections[0].different_first_page_header_footer = True
    word.settings.odd_and_even_pages_header_footer = True
    word.save(source)

    _apply(source, target, 'interim')
    first = Document(target).sections[0]
    for header in (first.header, first.first_page_header, first.even_page_header):
        assert not header.is_linked_to_previous
        assert [_shape_text(shape) for shape in _watermarks(header)] == ['Interim']
    previous = target.read_bytes()
    with pytest.raises(FileExistsError):
        _apply(source, target, 'draft')
    assert target.read_bytes() == previous


def test_watermark_restores_original_password_protection_before_publication(tmp_path):
    from backend.infrastructure.office.report_authoring.report_watermark import WordReportWatermark

    source = tmp_path / 'protected.docx'
    target = tmp_path / 'protected-copy.docx'
    Document().save(source)
    calls = []

    class Protection:
        def stage_editable_copy(self, source_path, output_path):
            assert source_path == source and output_path != target
            copyfile(source_path, output_path)
            return WordPackageProtectionState(was_password_protected=True)

        def restore_password_protection(self, output_path, protection):
            assert not target.exists() and protection.was_password_protected
            with ZipFile(output_path) as package:
                header = etree.fromstring(package.read('word/header1.xml'))
                assert header.xpath('string(//v:shape/v:textpath/@string)', namespaces={'v': VML}) == 'DRAFT'
            calls.append(output_path)

    WordReportWatermark(protected=Protection()).apply(source, target, 'draft')
    assert len(calls) == 1 and target.is_file() and not calls[0].exists()
