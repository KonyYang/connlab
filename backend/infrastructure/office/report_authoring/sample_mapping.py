"""Reconcile a project's confirmed rows with the display scope of one Word table."""
from collections import Counter
from hashlib import sha256
import re

from docx.oxml.ns import qn

from backend.application.report_authoring.purpose_wording import PENDING

_FIELDS = ('description', 'part#', 'lot#', 'basematerial', 'plating', 'lubricant', 'housingmaterial')
_ALIASES = {'part': 'part#', 'partnumber': 'part#', 'partno': 'part#', 'p/n': 'part#',
            'lot': 'lot#', 'lotno': 'lot#', 'lotnumber': 'lot#', 'lotinfo': 'lot#',
            'basemat': 'basematerial', 'basematl': 'basematerial', 'contactbasematerial': 'basematerial',
            'housing': 'housingmaterial', 'housingmat': 'housingmaterial', 'housingmatl': 'housingmaterial',
            'contactplating': 'plating', 'contactlubricant': 'lubricant'}
ROLES = ('description', 'part', 'lot', 'base', 'plating', 'lubricant', 'housing')
ROLE_TITLE = 'ConnLab sample columns: '
_CHILD = re.compile(r'([^\s()]+)\s*\((?:cable|board)\s+connector\s+p/n\s*:\s*[^()]+\)', re.I)


def sample_key(value):
    key = re.sub(r"[\s.’'#]+", '', value.casefold())
    return _ALIASES.get(key, key)


def sample_role(label):
    key = sample_key(label)
    return ROLES[_FIELDS.index(key)] if key in _FIELDS else 'custom'


def _header_signature(labels):
    # COM appends a cell marker and may convert a line break to a space.
    names = [re.sub(r'[\s\x07]+', '', name).casefold().replace('’', "'") for name in labels]
    if len(names) != len(set(names)):
        raise ValueError('Use distinct Word sample headings so material columns can be verified.')
    return sha256('\0'.join(names).encode('utf-8')).hexdigest()[:32]


def sample_roles(labels, title=''):
    roles = [sample_role(h) for h in labels]
    if not (title or '').startswith(ROLE_TITLE):
        return roles
    raw, _, signature = title[len(ROLE_TITLE):].partition('|')
    stored = raw.split(',')
    if (signature != _header_signature(labels) or len(stored) != len(roles) or not set(stored) <= {*ROLES, 'custom'}
            or any(new != 'custom' and old != new for new, old in zip(roles, stored))):
        raise ValueError('The Word sample headings no longer match their roles. Check the column names.')
    return stored


def sample_title(labels, roles):
    standard = 'custom' not in roles and roles == [sample_role(h) for h in labels]
    return '' if standard else ROLE_TITLE + ','.join(roles) + '|' + _header_signature(labels)


def table_title(node):
    caption = node.find(qn('w:tblPr') + '/' + qn('w:tblCaption'))
    return caption.get(qn('w:val'), '') if caption is not None else ''


def sample_columns(headings, plan=None, *, title=''):
    keys = [_FIELDS[ROLES.index(role)] if role in ROLES else ''
            for role in sample_roles(headings, title)]
    columns = {}
    for j, key in enumerate(keys):
        if not key and title.startswith(ROLE_TITLE):
            continue  # A deliberate custom column has no project equivalent.
        if key not in _FIELDS or keys.count(key) > 1:
            issue = 'ambiguous' if key in _FIELDS else 'unrecognized'
            message = f'3. Sample description · Check {issue} column {j+1} ({headings[j]}) in Word.'
            if plan is None:
                raise ValueError(message)
            plan.warnings.append(message)
        else:
            columns[j] = _FIELDS.index(key)
    return columns


def _part(value):
    key = (value or '').strip().casefold()
    if key in {'tbd', PENDING.casefold(), '[part #]', '[part number]'}:
        return ''
    child = _CHILD.fullmatch(key)
    return child[1] if child else key


def _lot(value):
    key = (value or '').strip().casefold()
    return '' if key in {'tbd', 'na', 'n/a', '/', '-', PENDING.casefold()} else key


def sample_locations(rows, existing, columns, plan):
    """Yield row, values and policy (normal, review each field, or add a selected whole row)."""
    parts = [_part(v[1]) for v in rows]
    counts = Counter(parts)
    part_column = next(j for j, role in columns.items() if role == 1)
    word = [_part(v[part_column]) for v in existing]
    lot_column = next((j for j, k in columns.items() if k == 2), None)
    empty = not any(word)
    populated = any(v.strip() and v.strip() not in (PENDING, 'TBD') for row in existing for v in row)
    next_row = len(existing) + 1
    for index, (number, values) in enumerate(zip(parts, rows), 1):
        if empty:
            yield index, values, 'review' if populated else 'normal'
            continue
        label = f'3. Sample {index} · Part # {values[1] or "(missing)"}'
        matches = [i for i, part in enumerate(word, 1) if number and part == number]
        if not number or counts[number] > 1 or len(matches) > 1:
            lot = _lot(values[2])
            unique = number and lot and sum(
                p == number and _lot(r[2]) == lot for p, r in zip(parts, rows)) == 1
            matches = [i for i in matches if unique and lot_column is not None
                       and _lot(existing[i-1][lot_column]) == lot]
            if len(matches) != 1:
                plan.warnings.append(f'{label} is missing or repeated. Match the sample and lot manually.')
                continue
        if matches:
            # The primary identifier is an anchor. Never replace an assembly by its parent.
            old = existing[matches[0]-1]
            lot = _lot(old[lot_column]) if lot_column is not None else ''
            conflict = lot and _lot(values[2]) and lot != _lot(values[2])
            if _CHILD.fullmatch(values[1].strip()) and values[1].strip() != old[part_column].strip():
                plan.warnings.append(f'{label} · Check the component number against {old[part_column]}.')
                conflict = True
            yield matches[0], [values[0], None, *values[2:]], 'review' if conflict else 'normal'
            continue
        current = existing[index-1][part_column] if index <= len(existing) else ''
        if current and _part(current) not in parts:
            plan.warnings.append(f'{label} · Check against Word part {current}. The Word row was preserved.')
        display = ' | '.join(values[k] or '' for k in columns.values())
        if plan.choose(f'sample.add.{index}', f'{label} · Add a separate row', '', display, default=False):
            yield next_row, values, 'add'
            next_row += 1
