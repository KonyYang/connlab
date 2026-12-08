"""Edit the header of a standalone Word document without project authority."""
from hashlib import file_digest
from pathlib import Path
from typing import Protocol

from backend.domain.report_authoring import ReportAuthoringConflict


class WordHeaderPort(Protocol):
    def inspect(self, source: Path) -> dict: ...
    def apply(self, source: Path, target: Path, chapter_id: str, edits: list[dict]) -> bool: ...


class StandaloneReportHeader:
    def __init__(self, word: WordHeaderPort):
        self.word = word

    def inspect(self, source: Path) -> dict:
        return {'source_sha256': self._checksum(source), 'chapter': self._chapter(source)}

    def write_copy(self, source: Path, target: Path, expected: str, edits: list[dict]) -> None:
        if self._checksum(source) != expected:
            raise ReportAuthoringConflict('The source Word file changed. Select it again before editing.')
        chapter = self._chapter(source)
        editable = {field['id']: field for field in chapter['blocks'] if field['editable']}
        if not edits or any(edit['id'] not in editable for edit in edits):
            raise ValueError('Choose editable first-page header fields from this report.')
        # The Word adapter links the same number to continuation-page literals.
        normalized = [{**edit, 'text': edit['text'].strip(' ')}
                      if editable[edit['id']]['field_key'] == 'report_number' else edit for edit in edits]
        self.word.apply(source, target, chapter['id'], normalized)

    def _chapter(self, source: Path) -> dict:
        chapter = self.word.inspect(source)
        numbers = [field for field in chapter['blocks']
                   if field['header_area'] == 'first' and field['field_key'] == 'report_number']
        unresolved = any(field['header_area'] == 'continuation' and not field.get('linked_field_id') and
                         (field['field_key'] == 'report_number' or field.get('report_number_alias')
                          or field['label'].startswith('Report no. ('))
                         for field in chapter['blocks'])
        # A standalone report has no registration to resolve ambiguous Word numbers.
        for field in chapter['blocks']:
            field['editable'] = bool(field['editable'] and field['header_area'] == 'first'
                                     and not field.get('report_number_alias')
                                     and (field['field_key'] != 'report_number' or (len(numbers) == 1 and not unresolved)))
        return chapter

    @staticmethod
    def _checksum(source: Path) -> str:
        with source.open('rb') as stream:
            return file_digest(stream, 'sha256').hexdigest()
