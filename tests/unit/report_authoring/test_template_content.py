from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from lxml import etree
from PIL import Image

from backend.infrastructure.office.report_authoring.template_content import (
    capture_report_content, compose_report_content,
)


def _save(document):
    stream = BytesIO()
    document.save(stream)
    return stream.getvalue()


def _standard():
    document = Document()
    document.add_heading('1. Purpose', level=1)
    document.add_paragraph('Approved starting text')
    document.add_heading('2. Conclusions', level=1)
    document.add_table(rows=1, cols=2).cell(0, 0).text = 'Pending'
    return _save(document)


def _with_extended_properties(package, **values):
    result = BytesIO()
    with ZipFile(BytesIO(package)) as source, ZipFile(result, 'w', ZIP_DEFLATED) as target:
        for name in source.namelist():
            data = source.read(name)
            if name == 'docProps/app.xml':
                properties = etree.fromstring(data)
                for property_name, value in values.items():
                    properties.find(f'{{*}}{property_name}').text = value
                data = etree.tostring(properties)
            target.writestr(name, data)
    return result.getvalue()


def test_legacy_word_statistics_are_ignored_only_for_retained_migration():
    template = _standard()
    old_report = _with_extended_properties(template, Pages='17', TotalTime='23')

    with pytest.raises(ValueError, match=r'unsupported changed package part \(docProps/app\.xml\)'):
        capture_report_content(template, old_report)
    saved = capture_report_content(template, old_report, allow_legacy_statistics=True)
    with ZipFile(BytesIO(template)) as approved, ZipFile(BytesIO(compose_report_content(template, saved))) as generated:
        assert generated.read('docProps/app.xml') == approved.read('docProps/app.xml')


@pytest.mark.parametrize('extra_properties', [{'Company': 'Manual company'}, {'DocSecurity': '4'}, {'Words': 'invalid'}])
def test_legacy_word_statistics_do_not_hide_other_property_changes(extra_properties):
    template = _standard()
    old_report = _with_extended_properties(template, Pages='17', **extra_properties)

    with pytest.raises(ValueError, match=r'unsupported changed package part \(docProps/app\.xml\)'):
        capture_report_content(template, old_report, allow_legacy_statistics=True)


@pytest.mark.parametrize('property_name', ['Pages', 'Approver'])
def test_legacy_word_statistics_do_not_override_a_referenced_property(property_name):
    document = Document(BytesIO(_standard()))
    field = OxmlElement('w:fldSimple')
    field.set(qn('w:instr'), f' DOCPROPERTY "{property_name}" ')
    document.sections[0].footer.paragraphs[0]._p.append(field)
    template = _save(document)
    old_report = _with_extended_properties(template, Pages='17')

    if property_name == 'Pages':
        with pytest.raises(ValueError, match='changed Word statistics through a document property field'):
            capture_report_content(template, old_report, allow_legacy_statistics=True)
    else:
        assert not capture_report_content(template, old_report, allow_legacy_statistics=True)['regions']


def test_rebuild_keeps_rich_business_content_and_uses_the_current_template():
    template = _standard()
    document = Document(BytesIO(template))
    document.paragraphs[1].runs[0].text = 'Engineer purpose'
    document.paragraphs[1].runs[0].bold = True
    document.tables[0].cell(0, 1).text = 'Manual Result'
    pixels = BytesIO()
    Image.new('RGB', (4, 4), color='blue').save(pixels, format='PNG')
    pixels.seek(0)
    document.add_picture(pixels)
    local = capture_report_content(template, _save(document))
    assert set(local['assets']) == {'word/media/image1.png'}

    current = Document(BytesIO(template))
    current.styles['Normal'].font.name = 'Calibri'
    rendered = compose_report_content(_save(current), local)
    output = Document(BytesIO(rendered))
    assert output.paragraphs[1].text == 'Engineer purpose'
    assert output.paragraphs[1].runs[0].bold
    assert output.tables[0].cell(0, 1).text == 'Manual Result'
    assert output.styles['Normal'].font.name == 'Calibri'
    assert len(output.inline_shapes) == 1
    with ZipFile(BytesIO(rendered)) as package:
        assert package.read('word/media/image1.png') == pixels.getvalue()


def test_template_incompatible_with_saved_region_does_not_silently_drop_it():
    template = _standard()
    document = Document(BytesIO(template))
    document.paragraphs[1].runs[0].text = 'Engineer purpose'
    local = capture_report_content(template, _save(document))
    changed = Document(BytesIO(template))
    changed.paragraphs[1].text = 'Different section meaning'
    with pytest.raises(ValueError, match='different structure'):
        compose_report_content(_save(changed), local)


def test_inserted_content_stays_bound_to_its_original_section_and_neighbors():
    document = Document(BytesIO(_standard()))
    document.paragraphs[2].insert_paragraph_before('Approved adjacent text')
    template = _save(document)
    report = Document(BytesIO(template))
    report.paragraphs[2].insert_paragraph_before('Saved Purpose insert')
    captured = capture_report_content(template, _save(report))
    changes = captured['regions']['word/document.xml']['changes']
    insertion, = [entry for entry in changes if entry.get('prior') == []]
    assert insertion['neighbors'] and insertion['section']

    compatible = Document(BytesIO(template))
    compatible.styles['Normal'].font.name = 'Calibri'
    rebuilt = Document(BytesIO(compose_report_content(_save(compatible), captured)))
    assert [paragraph.text for paragraph in rebuilt.paragraphs[:5]] == [
        '1. Purpose', 'Approved starting text', 'Saved Purpose insert', 'Approved adjacent text', '2. Conclusions',
    ]
    assert rebuilt.styles['Normal'].font.name == 'Calibri'

    relabeled = Document(BytesIO(template))
    relabeled.paragraphs[0].text = '1. New Introduction'
    relabeled.paragraphs[3].text = '2. Approved Purpose'
    with pytest.raises(ValueError, match='different structure'):
        compose_report_content(_save(relabeled), captured)

    changed_neighbor = Document(BytesIO(template))
    changed_neighbor.paragraphs[2].text = 'A changed adjacent anchor'
    with pytest.raises(ValueError, match='different structure'):
        compose_report_content(_save(changed_neighbor), captured)

    del insertion['section']
    del insertion['neighbors']
    with pytest.raises(ValueError, match='no template anchors'):
        compose_report_content(template, captured)
