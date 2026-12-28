"""Describe the entire retained package before a user adopts it."""
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile, is_zipfile
from .chapters import WordChapters


def _count(number, label):
    return f'{number} {label}' if number == 1 else f'{number} {label}s'


def inventory(data):
    if not is_zipfile(BytesIO(data)):
        raise ValueError('Select an unencrypted DOCX copy. The original has not been changed.')
    chapters, _ = WordChapters().report_outline(Path('source.docx'), data)
    with ZipFile(BytesIO(data)) as package:
        parts = package.namelist()
        if len(parts) != len(set(parts)) or any(p.lower().startswith('_xmlsignatures/') for p in parts):
            raise ValueError('A signed or ambiguous package cannot be edited. Keep the original and use an authorized editable copy.')
        media = sum(p.startswith('word/media/') for p in parts)
        embedded = sum(p.startswith(('word/embeddings/', 'word/charts/', 'word/diagrams/')) for p in parts)
    details = [' · '.join((_count(len(chapters), 'section') + ' including the header',
                           _count(media, 'media file'), _count(embedded, 'embedded part')))]
    for chapter in chapters:
        tables = sum(block['kind'] == 'table' for block in chapter['blocks'])
        details.append(' · '.join((chapter['title'], _count(len(chapter['blocks']), 'block'),
                                   _count(tables, 'table'))))
    warnings = ['The complete package is retained. Complex fields, drawings and embedded objects are preserved read-only.']
    if any(c['number'] is None for c in chapters):
        warnings.append('Check appendices and references before generating the report.')
    if not any(c['number'] in range(1, 9) for c in chapters):
        raise ValueError('No supported report chapters were found. Keep the original and review its layout.')
    return chapters, details, warnings
