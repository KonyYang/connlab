"""Normalize validated Tools decisions and instrument curves, preserving the original bytes."""
from pathlib import PurePosixPath
import re

from backend.application.mechanical_summary_folder import source_information
from backend.domain.force_import_checks import finding
from backend.domain.measurement_facts import PROJECT_CODE

_GROUP = re.compile(r'\bGroup\s*#?\s*([A-Z0-9]+)\b', re.I)
_STAGE = re.compile(r'\b(?:initial|final|(?:before|after)\s+[^/\\]+|step\s*\d+\w*)\b', re.I)
_TEST = re.compile(r'\b(?:\d+(?:\.\d+)?)\s*(?:[km]?N|seconds?|secs?|s)\b', re.I)


_FACT = re.compile(
    r'^(?:item/process|test group(?: and items/process)?|test date|test(?:ing)? (?:start|end)(?: date)?|'
    r'(?:test )?(?:equipment|instrument)(?: id| no\.?)?|load cell|test condition|tested by|tester|'
    r'仪器编号|设备编号|测试日期|测试条件)\s*[:：]\s*(.+)$', re.I)
_FORCE_HEADER = {
    'mating': r'MF UMF (?:Fmax|F dL\(F \) max max 标注 编号 索引) N N N mm',
    'retention': r'(?:Fmax N mm|试样编号 (?:样品ID|试样标识符) F dL\(F \) (?:dL\(F \) )?'
                 r'max max (?:min )?标注 N mm(?: mm)?|'
                 r'试样编号 样品ID F dL\(F \) 试样编号 样品ID F dL\(F \) max max max max 标注 N mm 标注 N mm)',
    'hold': r'(?:FEnd section FEnd section 1 Fmax|F F F dL\(F \) End section End section 1 max max 标注 编号) N N N mm',
}


def _instrument_header(block, text, pages):
    """The numeric column positions only mean force for a verified, ordered export."""
    kind = block['kind']
    header = _FORCE_HEADER['hold' if kind == 'pull' else kind]
    for page in pages:
        lines = [s for s in page.splitlines() if not _FACT.match(s.strip())]
        content = ' '.join(' '.join(lines).split())
        if not re.search(r'(?<!\w)' + header + r'(?= \d)', content, re.I):
            block['issues'].append('Check the instrument column order and each force and displacement unit.')
            break
    references = [block['stage']]
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if field := _FACT.match(line):
            block['facts'][f'PDF · field {number}'] = line
            if re.match(r'item/process|test group', line, re.I):
                references.append(field[1])
                group = _GROUP.search(field[1])
                if group and block['group'] and group[1].casefold() != block['group'].casefold():
                    block['issues'].append('Conflicting Group labels in the instrument record.')
        finding(block, f'PDF · line {number}', line)
    stages = dict.fromkeys(_STAGE.findall(' '.join(references)))
    if len({s.casefold() for s in stages if s.lower().startswith('step')}) > 1:
        block['issues'].append('Conflicting Step references in the instrument record.')
    block['stage'] = ' '.join(stages)


def _section(kind, key, label, info, *, tags=()):
    item = info.get('Item/Process', '')
    group = _GROUP.search(item)
    other = {g.casefold() for text in tags for g in _GROUP.findall(text)}
    ambiguous = bool(group and other - {group[1].casefold()})
    facts = {k: str(v) for k, v in info.items() if v and v != 'Not recorded'}
    if ambiguous:
        facts['Other Group labels'] = ', '.join(sorted(other))
    condition = facts.get('Test Condition', '')
    stage = ' '.join(dict.fromkeys(_STAGE.findall(item + ' ' + label)))
    block = dict(block_id=key, metric='force', sheet_name=label, anchor='Curves', kind=kind,
                 group=group[1] if group and not ambiguous else '', sheet_group='', facts=facts, stage=stage,
                 condition=condition, issues=[], records=[], project_labels=list(facts.values()), retest=False)
    for key, value in list(facts.items()):
        finding(block, key, value)
    return block


def _curve_sample(row):
    sample, part = row['sample'], row['part']
    location = re.fullmatch(r'(?:(\d+)#)?([HR])-(P(?:\d+|E))', sample, re.I)
    if location:
        return ('#' + location[1] if location[1] else '',
                'Header' if location[2].upper() == 'H' else 'Receptacle', location[3])
    return sample, part, ''


def _curve_records(row, kind):
    sample, part, position = _curve_sample(row)
    fields = row['instrument_values']
    channels = [('mating', 'MF', fields[0]), ('unmating', 'UMF', fields[1])] if kind == 'mating' else [
        (kind, 'Fmax' if kind == 'retention' else 'FEnd section', fields[0])]
    for direction, field, value in channels:
        place = f"Curve {row['curve']} / "
        record = dict(direction=direction, curve=row['curve'], sample_id=sample, colour=row['colour'],
                      part=part, position=position, value=value, raw_value=value, unit='N',
                      sheet_name=f"PDF · p{row['page']}", source_cells={'value': place + field},
                      displacement=fields[-1])
        if kind in ('hold', 'pull'):
            record.update(end=fields[0], end1=fields[1], peak=fields[2])
            record['source_cells'].update(end=place + 'FEnd section', end1=place + 'FEnd section 1')
        yield record


def instrument_force(name, section):
    text = section['source_text']
    labels = list(dict.fromkeys(PROJECT_CODE.findall(text)))
    raw_kind = section['kind']
    info = source_information(text, labels[0] if labels else '', raw_kind)
    kind = 'pull' if raw_kind == 'clamp' else raw_kind
    heading = next((line for line in text.splitlines() if re.match(r'(标题|Title)\s*[:：]', line, re.I)), '')
    tags = [name, heading, *(line for line in text.splitlines() if '.zs2' in line)]
    block = _section(kind, 'PDF:' + kind, heading or 'Instrument PDF', info, tags=tags)
    block['project_labels'] = labels
    _instrument_header(block, text, section['result_pages'])
    if not re.search(r'\bn\s*=\s*\d+', text):
        block['issues'].append('Instrument sample count is unavailable. Check the full export.')
    if kind in ('hold', 'pull'):
        block['needs_hold_field'] = True
        # A declared hold setting is a check on the measured conditions, never evidence of elapsed time.
        settings = dict.fromkeys(m for tag in tags for m in _TEST.findall(tag))
        block['condition'] = ' '.join((block['condition'], *settings)).strip()
    for row in section['rows']:
        block['records'].extend(_curve_records(row, kind))
    return dict(blocks=[block], warnings=[])


def _tools_section(package, original, entries, read_tables, dl):
    # The package inspector has already revalidated the review against the
    # instruments. Keep the precise printed digits, pages and adverse notes
    # not available on its legacy float projection.
    name = original['name']
    block, = instrument_force(name, read_tables(PurePosixPath(name).name, original['content'], dl))['blocks']
    block['block_id'] = 'Tools:' + entries[0]['entry_id']
    block['sheet_name'] = name
    block['project_labels'].extend([package['project_hint'], name])
    block['facts'].update({'Tools source': name, 'Instrument SHA-256': original['sha256']})
    reviewed = {}
    for entry in entries:
        data = entry['data']
        if not entry['supported_for_report']:
            block['issues'].append(entry['reason'])
        info = data['information']
        for key, value in info.items():
            if not value or value == 'Not recorded':
                continue
            block['facts']['Tools · ' + key] = value
            finding(block, 'Tools · ' + key, value)
        group = _GROUP.search(info.get('Item/Process', ''))
        if group and group[1].casefold() != block['group'].casefold():
            block['group'] = ''  # A disputed assignment requires the complete Step and a reason.
        condition = info.get('Test Condition', '')
        if condition and condition != 'Not recorded' and condition not in block['condition']:
            block['condition'] = (block['condition'] + ' ' + condition).strip()
        direction = data['test_type']
        if data['quantity'] == 'hold':
            direction = 'pull' if direction == 'clamp' else 'hold'
            block['facts']['Reviewed field'] = data['force_field']
            block['tools_field'] = {'FEnd section': 'end', 'FEnd section 1': 'end1'}.get(data['force_field'], '')
        if direction == 'unmating':
            block['tools_magnitude'] = bool(data['withdraw_magnitude'])
        for r in data['rows']:
            reviewed[direction, r['record_id']] = r
    for record in block['records']:
        r = reviewed.pop((record['direction'], record['curve']), None)
        if not r:
            raise ValueError('A reviewed Tools curve cannot be paired with its instrument record.')
        record.update(sample_id=r['sample_id'], part=r['part'], colour=r['color'])
    if reviewed:
        raise ValueError('The instrument curve set does not match the Tools package.')
    return block


def package_force(package, read_tables, dl):
    blocks, warnings = [], []
    for original in package['sources']:
        entries = [e for e in package['entries'] if e['source_names'] == [original['name']]]
        if not entries or any(e['kind'] != 'mechanical' for e in entries):
            warnings.append(original['name'] + ' · Review qualitative Tools evidence in the full report.')
            continue
        blocks.append(_tools_section(package, original, entries, read_tables, dl))
    return dict(blocks=blocks, warnings=warnings)
