"""One bounded, read-only pass over the cached values of a retained XLSX."""
from io import BytesIO
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook
from backend.domain.temperature_data import WorkbookTable
from backend.infrastructure.office.temperature_workbook_gateway import MAX_CELLS, MAX_FILE_BYTES, _check_dimensions, _cell


def workbook_tables(content, file_name):
    if len(content) > MAX_FILE_BYTES:
        raise ValueError('Select an electrical workbook smaller than 25 MB.')
    try:
        with ZipFile(BytesIO(content)) as archive:
            if sum(entry.file_size for entry in archive.infolist()) > 100 * 1024 * 1024:
                raise ValueError('The expanded electrical workbook exceeds 100 MB.')
        book = load_workbook(BytesIO(content), read_only=True, data_only=True, keep_links=False)
    except (BadZipFile, KeyError, OSError) as exc:
        raise ValueError('Select a readable, unencrypted XLSX workbook.') from exc
    tables = []
    total = 0
    try:
        for sheet in book.worksheets:
            height, width = sheet.max_row or 0, sheet.max_column or 0
            _check_dimensions(height, width)
            total += height * width
            if total > MAX_CELLS * 2:
                raise ValueError('Select the electrical record workbook with at most two million source cells.')
            rows = []
            for row in sheet.iter_rows(values_only=True):
                values = list(row)
                while values and values[-1] is None:
                    values.pop()
                rows.append(tuple(_cell(value) for value in values))
            tables.append(WorkbookTable(file_name, tuple(book.sheetnames), sheet.title, tuple(rows)))
    finally:
        book.close()
    return tables

