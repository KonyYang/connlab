"""Apply the laboratory report type as an editable Word background watermark."""
from itertools import count
from io import BytesIO
from pathlib import Path
from posixpath import join, normpath
import re
from shutil import copyfile
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from lxml import etree

from backend.infrastructure.office.office_protected_document_gateway import ProtectedWordPackageGateway
from .live_files import _install_new
from .word_headers import _REL, _on, _xml
from .word_copy import NS


W = '{' + NS['w'] + '}'
V = '{urn:schemas-microsoft-com:vml}'
O = '{urn:schemas-microsoft-com:office:office}'
W10 = '{urn:schemas-microsoft-com:office:word}'
R = '{' + _REL + '}'
PACKAGE_REL_NS = 'http://schemas.openxmlformats.org/package/2006/relationships'
CONTENT_TYPE_NS = 'http://schemas.openxmlformats.org/package/2006/content-types'
DOCUMENT = 'word/document.xml'
RELATIONSHIPS = 'word/_rels/document.xml.rels'
CONTENT_TYPES = '[Content_Types].xml'
HEADER_REL = _REL + '/header'
HEADER_TYPE = 'application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml'

_LABELS = {'draft': 'DRAFT', 'interim': 'Interim'}
_REPORT_LABELS = {name.casefold() for name in _LABELS.values()}
_WATERMARK_ID = 'PowerPlusWaterMarkObject'
_WATERMARK_STYLE = (
    'position:absolute;margin-left:0;margin-top:0;width:592.2pt;height:169.2pt;'
    'rotation:315;z-index:-251659776;mso-position-horizontal:center;'
    'mso-position-horizontal-relative:margin;mso-position-vertical:center;'
    'mso-position-vertical-relative:margin'
)
_WORD_ART_FORMULAS = (
    'sum #0 0 10800', 'prod #0 2 1', 'sum 21600 0 @1', 'sum 0 0 @2',
    'sum 21600 0 @3', 'if @0 @3 0', 'if @0 21600 @1', 'if @0 0 @2',
    'if @0 @4 21600', 'mid @5 @6', 'mid @8 @5', 'mid @7 @8', 'mid @6 @7',
    'sum @6 0 @5',
)
_SHAPE_ID = re.compile(rb'(?<=["\x27])_x0000_s(\d+)(?=["\x27])')


def _xml_bytes(root):
    return etree.tostring(root, encoding='UTF-8', xml_declaration=True, standalone=True)


class _HeaderParts:
    def __init__(self, archive):
        self.archive = archive
        self.names = set(archive.namelist())
        self.document = _xml(archive, DOCUMENT)
        self.relationships = (_xml(archive, RELATIONSHIPS) if RELATIONSHIPS in self.names else
                              etree.Element(f'{{{PACKAGE_REL_NS}}}Relationships', nsmap={None: PACKAGE_REL_NS}))
        self.types = _xml(archive, CONTENT_TYPES)
        self.header_paths = {
            entry.get('Id'): normpath(join('word', entry.get('Target', ''))).lstrip('/')
            for entry in self.relationships
            if entry.get('Type') == HEADER_REL and entry.get('TargetMode') != 'External'
        }
        self.paths = self.names | set(self.header_paths.values()) | {
            entry.get('PartName', '').lstrip('/') for entry in self.types
        }
        self.ids = {entry.get('Id') for entry in self.relationships}
        self.new_paths = count(1)
        self.new_ids = count(1)
        self.changed_package = False
        self.effective = self._resolve_active_headers()

    def _new_header(self, section, kind):
        path = next(f'word/header{i}.xml' for i in self.new_paths if f'word/header{i}.xml' not in self.paths)
        ident = next(f'rId{i}' for i in self.new_ids if f'rId{i}' not in self.ids)
        etree.SubElement(self.relationships, f'{{{PACKAGE_REL_NS}}}Relationship', Id=ident,
                         Type=HEADER_REL, Target=path.removeprefix('word/'))
        etree.SubElement(self.types, f'{{{CONTENT_TYPE_NS}}}Override', PartName='/' + path, ContentType=HEADER_TYPE)
        ref = etree.Element(W + 'headerReference', {W + 'type': kind, R + 'id': ident})
        section.insert(len(section.findall(W + 'headerReference')), ref)
        self.paths.add(path)
        self.ids.add(ident)
        self.header_paths[ident] = path
        self.changed_package = True
        return ident, path

    def _resolve_active_headers(self):
        body = self.document.find(W + 'body')
        if body is None:
            raise ValueError('The Word report has no document body.')
        sections = body.xpath('.//w:p/w:pPr/w:sectPr[not(ancestor::w:del or ancestor::w:moveFrom)] | w:sectPr',
                              namespaces=NS)
        if body.find(W + 'sectPr') is None:
            sections.append(etree.SubElement(body, W + 'sectPr'))
            self.changed_package = True
        even = ('word/settings.xml' in self.names and
                _on(_xml(self.archive, 'word/settings.xml').find(W + 'evenAndOddHeaders')))
        inherited, effective = {}, {}
        for section in sections:
            for ref in section.findall(W + 'headerReference'):
                inherited[ref.get(W + 'type')] = ref.get(R + 'id')
            kinds = ['default']
            if _on(section.find(W + 'titlePg')):
                kinds.append('first')
            if even:
                kinds.append('even')
            for kind in kinds:
                if kind not in inherited:
                    ident, path = self._new_header(section, kind)
                    inherited[kind] = ident
                    effective[path] = etree.Element(W + 'hdr', nsmap={'w': NS['w']})
                    continue
                path = self.header_paths.get(inherited[kind])
                if path in effective:
                    continue
                if not path or not path.startswith('word/') or path not in self.names:
                    raise ValueError('An active Word header cannot be read. Check the report template.')
                root = _xml(self.archive, path)
                if root.tag != W + 'hdr':
                    raise ValueError('An active Word header is not a header part. Check the report template.')
                effective[path] = root
        return effective

    def updates(self, label):
        for header in self.effective.values():
            _remove_report_type_shapes(header)
        used = {int(num) for header in self.effective.values() for num in _SHAPE_ID.findall(_xml_bytes(header))}
        for name in self.names - self.effective.keys():
            if name == DOCUMENT or re.fullmatch(r'word/(?:header|footer)[^/]*\.xml', name):
                used.update(int(num) for num in _SHAPE_ID.findall(self.archive.read(name)))
        available = (serial for serial in count(1025) if serial not in used)
        for root in self.effective.values():
            _append_watermark(root, label, next(available))
        parts = dict(self.effective)
        if self.changed_package:
            parts.update({DOCUMENT: self.document, RELATIONSHIPS: self.relationships, CONTENT_TYPES: self.types})
        serialized = {name: _xml_bytes(root) for name, root in parts.items()}
        return {name: data for name, data in serialized.items()
                if name not in self.names or data != self.archive.read(name)}


def _remove_report_type_shapes(header):
    pictures = set()
    for shape in header.iter(V + 'shape'):
        if not shape.get('id', '').casefold().startswith(_WATERMARK_ID.casefold()):
            continue
        path = shape.find(V + 'textpath')
        if path is None or path.get('string', '').strip().casefold() not in _REPORT_LABELS:
            continue
        picture = shape.getparent()
        if picture.tag != W + 'pict':
            continue
        pictures.add(picture)
        picture.remove(shape)
    # Other shapes may use a definition in the same image container. Keep it
    # while any such reference survives, and leave sibling artwork untouched.
    live_types = {node.get('type') for node in header.iter() if node.get('type')}
    for picture in pictures:
        if all(child.tag == V + 'shapetype' and '#' + child.get('id', '') not in live_types for child in picture):
            run = picture.getparent()
            run.remove(picture)
            if run.tag == W + 'r' and all(child.tag == W + 'rPr' for child in run):
                run.getparent().remove(run)


def _add_word_art_type(picture, ident):
    outline = etree.SubElement(picture, V + 'shapetype', {O + 'spt': '136'},
                              id=ident, coordsize='21600,21600', adj='10800', path='m@7,l@8,m@5,21600l@6,21600e')
    formulas = etree.SubElement(outline, V + 'formulas')
    for formula in _WORD_ART_FORMULAS:
        etree.SubElement(formulas, V + 'f', eqn=formula)
    etree.SubElement(outline, V + 'path', {O + 'connecttype': 'custom',
                     O + 'connectlocs': '@9,0;@10,10800;@11,21600;@12,10800', O + 'connectangles': '270,180,90,0'},
                     textpathok='t')
    etree.SubElement(outline, V + 'textpath', on='t', fitshape='t')
    handles = etree.SubElement(outline, V + 'handles')
    etree.SubElement(handles, V + 'h', position='#0,bottomRight', xrange='6629,14971')
    etree.SubElement(outline, O + 'lock', {V + 'ext': 'edit'}, shapetype='t', text='t')


def _append_watermark(header, label, serial):
    paragraph = header.find(W + 'p')
    if paragraph is None:
        paragraph = etree.SubElement(header, W + 'p')
        properties = etree.SubElement(paragraph, W + 'pPr')
        etree.SubElement(properties, W + 'spacing',
                         {W + 'before': '0', W + 'after': '0', W + 'line': '20', W + 'lineRule': 'exact'})
    run = etree.SubElement(paragraph, W + 'r')
    etree.SubElement(etree.SubElement(run, W + 'rPr'), W + 'noProof')
    picture = etree.SubElement(run, W + 'pict',
                               nsmap={'v': V[1:-1], 'o': O[1:-1], 'w10': W10[1:-1]})
    ident = f'ConnLabReportTypeWordArt{serial}'
    _add_word_art_type(picture, ident)
    shape = etree.SubElement(picture, V + 'shape', {O + 'spid': f'_x0000_s{serial}', O + 'allowincell': 'f'},
                             id=f'{_WATERMARK_ID}ConnLabReportType{serial}', type='#' + ident,
                             style=_WATERMARK_STYLE, fillcolor='#8db3e2', stroked='f')
    etree.SubElement(shape, V + 'fill', opacity='.5')
    etree.SubElement(shape, V + 'textpath', style='font-family:"Arial";font-size:1pt', string=label)
    etree.SubElement(shape, W10 + 'wrap', anchorx='margin', anchory='margin')


def _write_package(archive, target, changes):
    with ZipFile(target, 'w') as output:
        output.comment = archive.comment
        for item in archive.infolist():
            data = changes.pop(item.filename) if item.filename in changes else archive.read(item)
            output.writestr(item, data)
        for name, data in changes.items():
            # A fixed ZipInfo timestamp keeps identical plaintext conversions reproducible.
            output.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)


class WordReportWatermark:
    def __init__(self, protected=None):
        self.protected = protected or ProtectedWordPackageGateway()

    @staticmethod
    def working_copy(package: bytes, *, unconfirmed) -> bytes:
        """Mark only a private, already checked, unencrypted preview or work copy."""
        from .worksheet_writer import shade_pending_entries
        target = BytesIO()
        with ZipFile(BytesIO(package)) as archive:
            headers = _HeaderParts(archive)
            changes = headers.updates(_LABELS['draft'])
            if unconfirmed and shade_pending_entries(headers.document, unconfirmed):
                changes[DOCUMENT] = _xml_bytes(headers.document)
            if not changes:
                return package
            _write_package(archive, target, changes)
        return target.getvalue()

    def apply(self, source: Path, target: Path, kind: str) -> Path:
        """Create a new report file preserving the source package's password protection."""
        source, target = Path(source), Path(target)
        if kind not in _LABELS:
            raise ValueError('Choose Draft or Interim for the report watermark.')
        if target.suffix.casefold() != '.docx':
            raise ValueError('Choose a Word report output (.docx).')
        if target.exists() or target.is_symlink():
            raise FileExistsError(target)
        with TemporaryDirectory(dir=target.parent, prefix='.connlab-watermark-') as directory:
            readable = Path(directory) / 'readable.docx'
            staged = Path(directory) / 'report.docx'
            protection = self.protected.stage_editable_copy(source, readable)
            with ZipFile(readable) as archive:
                changes = _HeaderParts(archive).updates(_LABELS[kind])
                if changes:
                    _write_package(archive, staged, changes)
            if staged.is_file():
                self.protected.restore_password_protection(staged, protection)
            else:
                copyfile(source, staged)
            _install_new(staged, target)
        return target
