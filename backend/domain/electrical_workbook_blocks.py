"""Recognize legacy IR/DWV record blocks while preserving the workbook's locators."""
import re
from decimal import Decimal
from unicodedata import normalize

from backend.domain.report_result_semantics import display, electrical_measurement, number
from backend.domain.temperature_data import column_letter


# A source that names two steps or has an incomplete suffix requires an explicit choice.
STEP_PUNCTUATION = str.maketrans('（）［］：＃，、；／＆－', '()[]:#,,;/&-')
# Detect an explicit reference even when its punctuation cannot be parsed.
# Otherwise a single candidate or "Initial" could silently select its parent.
STEP_REFERENCE = re.compile(r'\bsteps?(?=\d|\b)(?=[\W_]*(?:(?:no|number)(?=\d|\b)[\W_]*)?(?:\d|\(|\[))')
STEP_TOKEN = re.compile(
    r'\s*\.?\s*(?:(?:no|number)\.?\s*)?[:#]?\s*'
    r'(\d+(?:[a-z]+|\s*\(\s*[a-z0-9]+\s*\))?)(?=$|[\s,:;)]|\.(?!\w))'
)
UNRESOLVED_STEP_TAIL = re.compile(
    r'\s+(?:[b-z]\b|a\b(?!\s+[a-z]{2,}))|\s*(?:\(|\[)|'
    r'\s*(?:[/&,;–—-]|and\b|or\b|to\b|through\b)\s*(?:\d|\(|\[|[a-z]\b)'
)


def electrical_step_key(value):
    return re.sub(r'\s*([()])\s*', r'\1', value.strip().casefold().translate(STEP_PUNCTUATION))


def explicit_step(value):
    """Return a complete reference, an empty string if absent, or None if ambiguous."""
    stage = value.casefold().translate(STEP_PUNCTUATION)
    reference = STEP_REFERENCE.search(stage)
    if not reference:
        return ''
    tail = stage[reference.end():]
    token = STEP_TOKEN.match(tail)
    if token and not STEP_REFERENCE.search(tail) and not UNRESOLVED_STEP_TAIL.match(tail[token.end():]):
        return electrical_step_key(token[1])
    return None


def at(sheet, row, col):
    if 1 <= row <= len(sheet.rows) and 1 <= col <= len(sheet.rows[row - 1]):
        return sheet.rows[row - 1][col - 1]
    return None


def addr(row, col):
    return f'{column_letter(col)}{row}'


def clean(value):
    return normalize('NFC', ('' if value is None else str(value)).strip())


def group_label(value):
    match = re.search(r'\bgroup\s+([a-z0-9]+(?:[-.][a-z0-9]+)*)', clean(value), re.I)
    return match[1] if match else ''


def block(sheet, metric, stage, row, col, group='', **extra):
    coordinate = addr(row, col)
    return {'block_id': f'{sheet.sheet_name}!{coordinate}:{metric}', 'sheet_name': sheet.sheet_name,
            'anchor': coordinate, 'metric': metric, 'stage': stage, 'group': group,
            'issues': [], 'records': [], **extra}


def electrical_reading(metric, raw, unit, voltage, duration):
    # Convert TΩ for the shared electrical semantics, retaining the original unit,
    # reading and qualifier for the report and individual source observations.
    if unit != 'TΩ':
        data = electrical_measurement(metric, clean(raw), unit, '', voltage, duration)
        return {**data, 'raw_value': '' if raw is None else str(raw)}
    match = re.fullmatch(r'(>=|<=|>|<|≥|≤|=)?\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*(?:TΩ)?', clean(raw))
    if clean(raw) and not match:
        raise ValueError('The TΩ reading or comparator is invalid.')
    reading = (match[1] or '') + display(number(match[2]) * 1000) if match else ''
    data = electrical_measurement(metric, reading, 'GΩ', '', voltage, duration)
    return {**data, 'raw_value': '' if raw is None else str(raw), 'source_unit': unit}


_CONDITION_VOLTAGE = r'([+-]?\d+(?:\.\d+)?)\s*V(?:AC|DC)?\b'
_CONDITION_DURATION = r'([+-]?\d+(?:\.\d+)?)\s*(min(?:utes?)?|s(?:ec(?:onds?)?)?)\b'
_SHARED_CONDITION = re.compile(
    rf'{_CONDITION_VOLTAGE}\s*[,;]?\s*{_CONDITION_DURATION}(?:[.\s]+(?:un)?mated)?[.\s]*',
    re.I,
)


def _block_conditions(sheet, metric, header_start, data_header, left, right, issues):
    """Read measured conditions only within this workbook block."""
    sample_label = re.compile(rf'\b{metric}\s+testing\s*/\s*(\d+\s*#)', re.I)
    shared_label = re.compile(rf'^(?:\d+\s*[.)]\s*)?{metric}(?:\s+testing)?\s*[:/]\s*', re.I)
    conditions = {}
    for row in range(header_start + 1, data_header):
        for column in range(left, right):
            note = clean(at(sheet, row, column))
            sample_match = sample_label.search(note)
            shared_match = shared_label.match(note)
            if not sample_match and not shared_match:
                continue
            sample = sample_match[1].replace(' ', '') if sample_match else ''
            voltage, duration = None, None
            if sample_match:
                condition = note[sample_match.end():]
                voltages = re.findall(_CONDITION_VOLTAGE, condition, re.I)
                durations = re.findall(_CONDITION_DURATION, condition, re.I)
                voltage = voltages[0] if len(voltages) == 1 else None
                duration = durations[0] if len(durations) == 1 else None
            else:
                shared = _SHARED_CONDITION.fullmatch(note[shared_match.end():])
                if shared:
                    voltage, duration = shared[1], (shared[2], shared[3])
            seconds = display(number(duration[0]) * (60 if duration[1].lower().startswith('min') else 1)) if duration else None
            position = addr(row, column)
            previous = conditions.get(sample)
            if previous is None:
                conditions[sample] = (voltage, seconds, position, note)
            elif previous[3].casefold() != note.casefold():
                issues.append(f'Conflicting {metric.upper()} conditions at {previous[2]} and {position}.')
                conditions[sample] = (None, None, previous[2], previous[3])
    return conditions


def electrical_blocks(sheet, *, read_value=electrical_reading):
    result = []
    for i, row in enumerate(sheet.rows, 1):
        for j, raw in enumerate(row, 1):
            if clean(raw).upper() != 'UNITS' or 'SAMPLE ID' not in clean(at(sheet, i + 1, j)).upper():
                continue
            next_block = next((k for k in range(j + 1, len(row) + 1)
                               if clean(at(sheet, i, k)).upper() == 'UNITS'), None)
            right = next_block or len(row) + 1
            start = next((r for r in range(i - 1, 0, -1) if 'item/process' in clean(at(sheet,r,j)).lower()), None)
            if not start:
                continue
            title = clean(at(sheet,start,j))
            # The request number can be in a merged metadata cell beyond the last reading.
            # A neighboring form's header must remain outside this block even when it is blank below.
            header_limit = next_block or len(sheet.rows[start - 1]) + 1
            header_end = next((k for k in range(j + 1, header_limit)
                               if 'item/process' in clean(at(sheet, start, k)).casefold()), header_limit)
            request_labels = [clean(at(sheet, start, k)) for k in range(j, header_end)
                              if re.search(r'\brequest\s*(?:no\.?|number)\s*:', clean(at(sheet,start,k)),re.I)]
            stage = re.split(r'\b(?:IR\s*(?:&|/)\s*DWV|IR|DWV)\s*[-:]\s*', title, flags=re.I)[-1].strip()
            columns = {}
            incomplete_columns = []
            for k in range(j+1, right):
                unit = clean(at(sheet,i,k))
                if not unit and at(sheet,i+1,k) is None:
                    continue
                metric = 'ir' if unit in {'TΩ','GΩ','MΩ','Ω'} else 'dwv' if unit in {'nA','µA','μA','uA','mA'} else ''
                sample = clean(at(sheet,i+1,k))
                if metric and sample:
                    columns.setdefault(metric, []).append((k, unit, sample))
                else:
                    incomplete_columns.append((metric, addr(i,k) if not metric else addr(i+1,k)))
            for metric, fields in columns.items():
                item = block(sheet, metric, stage, start, j, group_label(title), sheet_group=group_label(sheet.sheet_name), project_labels=request_labels)
                for affected, position in incomplete_columns:
                    if not affected or affected == metric:
                        item['issues'].append(f'Missing sample identity or unknown unit at {position}.')
                item['breakdown_sources'] = {}
                if metric == 'dwv':
                    for r in range(start,i):
                        for k in range(j,right):
                            note = clean(at(sheet,r,k))
                            match = re.fullmatch(r'(?:(?:remarks?|observations?|result|observed)\s*:\s*)?(no breakdown|breakdown|未击穿|击穿)\.?',note,re.I)
                            if match:
                                marker = 'no_breakdown' if match[1].casefold() in {'no breakdown','未击穿'} else 'breakdown'
                                item['breakdown_sources'][addr(r,k)] = {'observation':marker,'raw':note}
                conditions = _block_conditions(sheet, metric, start, i, j, right, item['issues'])
                shared = conditions.get('', (None, None, '', ''))
                identities = set()
                for r in range(i+2, len(sheet.rows)+1):
                    pair = clean(at(sheet,r,j))
                    if pair.lower() in {'min','max','average','stdev'}:
                        break
                    if not pair:
                        if any(at(sheet,r,k) is not None for k, _, _ in fields):
                            item['issues'].append(f'Readings have no measured point at {addr(r,j)}.')
                        continue
                    for k, unit, sample in fields:
                        pos = addr(r,k)
                        volts, secs, locator, condition = conditions.get(sample.replace(' ', ''), shared)
                        if (pair,sample) in identities:
                            item['issues'].append(f'Duplicate sample/point identity at {pos}.')
                        identities.add((pair,sample))
                        try:
                            data = read_value(metric, at(sheet,r,k), unit, volts, secs)
                        except ValueError as exc:
                            item['issues'].append(f'{pos}: {exc}')
                            continue
                        item['records'].append({**data, 'sample_id':sample,'pair':pair,'stage':stage,
                            'condition_locator':f'{sheet.sheet_name}!{locator}' if locator else '',
                            'raw_condition':condition,'source_cells':{'value':pos, 'pair':addr(r,j),
                                'sample':addr(i+1,k),'unit':addr(i,k), 'condition':locator}})
                if not item['records']:
                    item['issues'].append('The block has no labelled sample and point readings.')
                result.append(item)
    return result



def step_families(step):
    name = step['test_item'].casefold()
    metrics = set()
    if re.search(r'\bir\b|insulation resistance', name):
        metrics.add('ir')
    if re.search(r'\bdwv\b|dielectric withstand', name):
        metrics.add('dwv')
    if re.search(r'\bllcr\b|low[- ]level contact resistance', name):
        metrics.add('llcr')
    elif re.search(r'\bcr\b|contact resistance', name):
        metrics.add('cr')
    return metrics


def component_key(result):
    """Each reviewed workbook result owns one component of a Matrix step."""
    data = result.get('data') or {}
    return data.get('workbook_component') or data.get('workbook_metric') or ''


def workbook_component(item):
    if item['metric'] == 'llcr':
        label = re.sub(r'[^a-z]', '', item['sheet_name'].casefold())
        if label in {'p','power','powerpin','powerpins'}:
            return 'llcr:power'
        if label in {'s','signal','signalpin','signalpins'}:
            return 'llcr:signal'
    return item['metric']
