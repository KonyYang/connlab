"""Reconcile a project's confirmed rows with the display scope of one Word table."""
from collections import Counter
import re

from backend.application.report_authoring.purpose_wording import PENDING

_FIELDS = ('description', 'part#', 'lot#', 'basematerial', 'plating', 'lubricant', 'housingmaterial')
_ALIASES = {'partnumber': 'part#', 'partno': 'part#', 'p/n': 'part#',
            'lotno': 'lot#', 'lotnumber': 'lot#', 'lotinfo': 'lot#',
            'basematl': 'basematerial', 'contactbasematerial': 'basematerial',
            'contactplating': 'plating', 'contactlubricant': 'lubricant'}
_CHILD = re.compile(r'([^\s()]+)\s*\((?:cable|board)\s+connector\s+p/n\s*:\s*[^()]+\)', re.I)


def sample_key(value):
    key = re.sub(r"[\s.’']+", '', value.casefold())
    return _ALIASES.get(key, key)


def sample_columns(headings, plan=None):
    keys = list(map(sample_key, headings))
    columns = {}
    for j, key in enumerate(keys):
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
    word = [_part(v[1]) for v in existing]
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
            if _CHILD.fullmatch(values[1].strip()) and values[1].strip() != old[1].strip():
                plan.warnings.append(f'{label} · Check the component number against {old[1]}.')
                conflict = True
            yield matches[0], [values[0], None, *values[2:]], 'review' if conflict else 'normal'
            continue
        current = existing[index-1][1] if index <= len(existing) else ''
        if current and _part(current) not in parts:
            plan.warnings.append(f'{label} · Check against Word part {current}. The Word row was preserved.')
        if len(columns) != len(existing[0]):
            continue
        display = ' | '.join(values[k] or '' for k in columns.values())
        if plan.choose(f'sample.add.{index}', f'{label} · Add a separate row', '', display, default=False):
            yield next_row, values, 'add'
            next_row += 1
