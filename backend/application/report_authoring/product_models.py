"""Compare explicit connector model numbers in the saved report without choosing a winner."""
import re
from collections import defaultdict

from .sample_grid import visible


_MODEL = re.compile(r'(?<![\w-])([a-zA-Z]{2,10})(?:\s*[-‐‑–])?\s*'
                    r'([0-9]{2,4}[a-zA-Z]?(?:\s*/\s*[0-9]{2,4}[a-zA-Z]?)*)(?![\w-])')
_NON_MODEL = {'ASTM', 'AWG', 'DL', 'EIA', 'GS', 'IEC', 'ISO', 'MIL', 'PN', 'REV', 'UL',
              'AT', 'AFTER', 'FOR', 'WITH', 'GROUP', 'STEP', 'CLAUSE', 'SECTION', 'LOT', 'SAMPLE',
              'CURRENT', 'DURATION', 'FORCE', 'VOLTAGE', 'FIGURE', 'TABLE', 'PAGE',
              'THE', 'OF', 'TO', 'IN', 'AND', 'BY', 'ON', 'WAS', 'IS', 'AS'}
_PART = re.compile(r'\b(?:p/?n\.?|part(?:\s*(?:number|no\.?))?|lot)\s*#?\s*:?\s*$', re.I)
_UNIT = re.compile(r'\s*(?:°C|℃|[mk]?[avwΩn]|hours?|h|minutes?|mins?|seconds?|ms|s|mm|m/s)(?!\w)', re.I)


def _models(text):
    for match in _MODEL.finditer(text):
        family = match[1].upper()
        # Spaced identifiers (CPI 500) are common, as are ordinary words
        # followed by a reading ("at 550 A") or a duration ("after 48 h").
        spaced = match[0][len(family)].isspace()
        if (family in _NON_MODEL or _PART.search(text[:match.start()])
                or (spaced and (_UNIT.match(text, match.end()) or
                                (match[1].islower() and len(family) > 3)))):
            continue
        for number in match[2].split('/'):
            yield family, number.strip().upper()


def same_product_reference(subject, product):
    """Accept a short model name only for a single unambiguous project model."""
    if ' '.join(subject.split()).casefold() == ' '.join(product.split()).casefold():
        return True
    name = re.sub(r'\s+connectors?$', '', subject.strip(), flags=re.I)
    models = set(_models(product))
    return bool(_MODEL.fullmatch(name)) and len(models) == 1 and set(_models(name)) == models


def _sample_descriptions(block):
    rows = block.get('rows') or []
    if not rows:
        return
    grid = block.get('sample_grid')
    if grid:
        columns = [i for i, col in enumerate(visible(grid)) if col.get('role') == 'description']
    else:
        columns = [i for i, name in enumerate(rows[0])
                   if name.strip().casefold() in ('description', 'sample description')]
    for number, row in enumerate(rows[1:], 1):
        for col in columns:
            if col < len(row):
                yield f'Sample {number}', row[col]


def _references(section):
    for block in section['blocks']:
        if section['number'] == 0 and block.get('field_key') == 'title':
            yield 'Title', block['text']
        elif section['number'] == 1 and block['kind'] == 'paragraph':
            yield 'Purpose', block['text']
        elif section['number'] == 3 and block['kind'] == 'table':
            yield from _sample_descriptions(block)


def model_differences(sections):
    """Only compare within a family. A conclusion can cover a subset of a multi-model report."""
    references = defaultdict(dict)
    conclusions = set()
    for section in sections:
        if section['number'] == 2:
            for block in section['blocks']:
                if block['kind'] == 'paragraph':
                    conclusions.update(_models(block['text']))
        elif section['number'] in (0, 1, 3):
            for location, text in _references(section):
                for family, number in _models(text):
                    references[family].setdefault(number, {})[location] = None
    for family, number in sorted(conclusions):
        others = references[family]
        if others and number not in others:
            sources = [f"{family}{value} ({', '.join(locations)})"
                       for value, locations in others.items()]
            yield family + number, ' · '.join(sources)
