"""Offer historical method wording separately from verified Matrix evidence."""
import re

from backend.modules.test_plan.method_template_library import METHOD_TEMPLATE_LIBRARY


SAMPLE_QUANTITY = 'sample quantity'


def method_search_aliases():
    # Restrict search groups to interchangeable names. Planning families like vibration
    # include distinct procedures. Search never changes the Matrix comparison key.
    groups = {entry.family: list(entry.aliases) for entry in METHOD_TEMPLATE_LIBRARY
              if entry.family in {'visual', 'llcr', 'mfg', 'shock'}}
    groups['llcr'].extend(['contact resistance low level llcr', 'low level contact resistance llcr'])
    groups['mfg'].extend(['mixed flowing gas corrosion', 'mixed flowing gas corrosion mfg'])
    return [*groups.values(), ['ir', 'insulation resistance', 'insulation resistance ir'],
            ['dwv', 'dielectric withstanding voltage', 'dielectric withstanding voltage dwv'],
            ['random vibration', 'vibration random'], ['sinusoidal vibration', 'vibration sinusoidal']]


def method_item_key(value):
    """Only complete aliases match. A stage or qualifier still distinguishes a test."""
    name = ' '.join(value.casefold().split())
    plain = re.sub(r'[\s,()\-–]+', ' ', name).strip()
    if plain in {'contact resistance low level', 'contact resistance low level llcr',
                 'low level contact resistance', 'low level contact resistance llcr'}:
        return 'llcr'
    return name


def sequence_item_key(value):
    name = re.sub(r'\s*/\s*', '/', method_item_key(value))
    if re.fullmatch(r'samples?\s*(?:size|quantity|qty\.?)\s*(?:\(sets?\))?', name):
        return SAMPLE_QUANTITY
    return name


def preserve_marker(current, proposed, marker):
    """Return None when the new value cannot retain this note unambiguously."""
    if not marker or current == proposed:
        return proposed
    if not proposed or re.search(r'[*#^]$', proposed):
        return None
    plain = current.removesuffix(marker).rstrip()
    return proposed + current[len(plain):]


def method_headers(values):
    names = [' '.join(value.casefold().split()) for value in values]
    return (len(names) == 4 and names[0] in {'item', 'items', 'test item', 'test items', 'test group id:'}
            and names[1:] == ['test method', 'condition', 'requirement'])


def _method_table(block):
    rows = block.get('rows') or []
    return (len(rows) > 1 and all(len(row) == 4 for row in rows)
            and method_headers(rows[0])
            and not any(cell['span'] != 1 or cell['merge'] for row in block['layout'] for cell in row))


def method_tables(chapters, filename, checksum):
    for chapter in chapters:
        if chapter['number'] != 5:
            continue
        for block in chapter['blocks']:
            if _method_table(block):
                rows = block['rows']
                mask = block.get('reusable_cells', block.get('editable_cells'))
                if mask:
                    rows = [[text if allowed else '' for text, allowed in zip(row, flags, strict=True)]
                            for row, flags in zip(rows, mask, strict=True)]
                yield dict(kind='method_table', chapter=5, name='Test methods', conditions='',
                           text='Test methods and requirements', rows=rows, layout=block['layout'],
                           source_name=filename, source_sha256=checksum, source_title=chapter['title'])


def check_method_sources(chapter, edits, sources):
    # These are operator-declared wording references, never proof of execution.
    tables = {b['id']: b['rows'] for b in chapter['blocks'] if _method_table(b)}
    changes = {e['id']: e.get('rows') or [] for e in edits}
    seen = set()
    for source in sources:
        key, row = source['block_id'], source['row']
        old, new = tables.get(key, []), changes.get(key, [])
        if chapter['number'] != 5 or not 0 < row < min(len(old), len(new)):
            raise ValueError('Select a changed Chapter 5 method row for each wording reference.')
        for col in source['columns']:
            cell = (key, row, col)
            if cell in seen or not 0 <= col < min(len(old[row]), len(new[row])) or old[row][col] == new[row][col]:
                raise ValueError('Reference each changed method cell only once.')
            seen.add(cell)
