"""Write a successor header and revision record as one protected Word package."""
from copy import deepcopy
from io import BytesIO
import re
from zipfile import ZipFile

from lxml import etree

from backend.domain.report_revision import continuation_conflict, matches_report_number
from .chapters import NS, PART, W, _directory, _replace, _root
from .word_headers import _Headers
from backend.infrastructure.office.office_protected_document_gateway import ProtectedWordPackageGateway


_FIELDS = ('revisionlevel', 'affectedpages', 'description', 'revisiondate')


def is_revision_history_table(rows):
    return bool(rows and tuple(re.sub('[^a-z]', '', cell.casefold()) for cell in rows[0]) == _FIELDS)


class _RevisionDocument:
    def __init__(self, archive, registered_number, current_level):
        self.root = _root(archive)
        body = self.root.find('w:body', NS)
        candidates = [block for chapter in _directory(body) if chapter['number'] == 8
                      for block in chapter['blocks'] if is_revision_history_table(block.get('rows'))]
        if len(candidates) != 1:
            raise ValueError('Check the Revision record table in Chapter 8. One recognized table is required.')
        block = candidates[0]
        self.table = body[int(block['id'].split('-', 1)[0])]
        self.rows = self.table.findall('w:tr', NS)
        records = [(index, values) for index, values in enumerate(block['rows'][1:], 1)
                   if any(value.strip() for value in values)]
        levels = [values[0].strip().upper() for _, values in records if len(values) == 4]
        if (len(levels) != len(records) or not levels or levels[-1] != current_level
                or any(not re.fullmatch('[A-Z]+', level) for level in levels)
                or [(len(level), level) for level in levels] != sorted({(len(level), level) for level in levels})):
            raise ValueError('Check that the last revision record matches the version in the Internal Report filename.')
        index, _ = records[-1]
        self.add_row = index == len(self.rows) - 1
        index = index if self.add_row else index + 1
        self.row = self.rows[index]
        if len(block['rows'][index]) != 4 or not all(block['editable_cells'][index]) or any(
                layout['merge'] is not None or layout['span'] != 1 for layout in block['layout'][index]):
            raise ValueError('The next Revision record row contains protected cells or an unsupported layout.')

        self.headers = _Headers(archive)
        fields = self.headers.chapter()['blocks']
        first = [block for block in fields if block['header_area'] == 'first']
        numbers = [block for block in first if block['field_key'] == 'report_number']
        dates = [block for block in first if block['field_key'] == 'report_date']
        if len(numbers) != 1 or len(dates) != 1 or any(not item['editable'] for item in (*numbers, *dates)):
            raise ValueError('Check the report number and issue date in the first-page header.')
        self.number, self.report_date = numbers[0], dates[0]
        if not matches_report_number(self.number['text'], registered_number, current_level):
            raise ValueError('The first-page report number does not match the current project and revision.')
        continuation = [block for block in fields if block['header_area'] == 'continuation']
        registered_token = re.compile(r'(?<![\w-])' + re.escape(registered_number) + r'(?![\w-])',
                                      re.IGNORECASE | re.ASCII)
        if not any(block.get('linked_field_id') == self.number['id'] for block in continuation) or any(
                not block.get('linked_field_id') and
                (block['field_key'] == 'report_number' or block.get('report_number_alias')
                 or re.match(r'^\s*report\s*(?:no\b|number\b|#)', block['text'], re.I)
                 or registered_token.search(block['text'])
                 or continuation_conflict(block['text'], registered_number, current_level))
                for block in continuation):
            raise ValueError('Check the report number in the continuation header before creating a revision.')
        self.test_dates = [field for field in first if field['field_key'] == 'dates_tested']

    @property
    def dates_tested(self):
        return '\n'.join(field['text'] for field in self.test_dates)

    def apply(self, record, registered_number, dates_tested):
        level, _, _, issue_date = record
        edits = [{'id': self.number['id'], 'text': f'{registered_number} Rev. {level}'},
                 {'id': self.report_date['id'], 'text': issue_date}]
        if dates_tested is not None and dates_tested != self.dates_tested:
            values = dates_tested.splitlines() if len(self.test_dates) > 1 else [dates_tested]
            if len(values) != len(self.test_dates) or any(not field['editable'] for field in self.test_dates):
                raise ValueError('Keep the existing structure of the test dates, or update those dates in the header.')
            edits.extend({'id': field['id'], 'text': value} for field, value in zip(self.test_dates, values))
        changed = self.headers.edit(edits)

        row = self.row
        if self.add_row:
            row = deepcopy(row)
            # Reuse row geometry/styles, without duplicating paragraph or bookmark identities.
            for node in row.iter():
                for key in list(node.attrib):
                    if key.rsplit('}', 1)[-1] in {'paraId', 'textId'}:
                        del node.attrib[key]
            for node in row.xpath('.//w:bookmarkStart | .//w:bookmarkEnd', namespaces=NS):
                node.getparent().remove(node)
            self.row.addnext(row)
        for cell, value in zip(row.findall('w:tc', NS), record):
            _replace(cell.find('w:p', NS), value)
        return {PART: self.root, **{name: self.headers.roots[name] for name in changed}}


class WordReportRevision:
    def __init__(self, protected=None):
        self.protected = protected or ProtectedWordPackageGateway()

    def inspect_dates(self, source, registered_number, current_level):
        with self.protected.readable_copy(source) as readable, ZipFile(readable) as archive:
            return _RevisionDocument(archive, registered_number, current_level).dates_tested

    def create(self, source, target, registered_number, current_level, record, dates_tested):
        protection = self.protected.stage_editable_copy(source, target)
        payload = BytesIO()
        with ZipFile(target) as archive, ZipFile(payload, 'w') as output:
            document = _RevisionDocument(archive, registered_number, current_level)
            changes = document.apply(record, registered_number, dates_tested)
            output.comment = archive.comment
            for item in archive.infolist():
                content = (etree.tostring(changes[item.filename], xml_declaration=True, encoding='UTF-8', standalone=True)
                           if item.filename in changes else archive.read(item))
                output.writestr(item, content)
        target.write_bytes(payload.getvalue())
        self.protected.restore_password_protection(target, protection)
