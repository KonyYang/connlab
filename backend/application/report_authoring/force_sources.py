"""Normalize validated Tools decisions and instrument curves, preserving the original bytes."""
from pathlib import PurePosixPath
import re

from backend.application.mechanical_summary_folder import PROJECT, source_information
from backend.domain.measurement_facts import record_note

_GROUP = re.compile(r'\bGroup\s*#?\s*([A-Z0-9]+)\b', re.I)
_STAGE = re.compile(r'\b(?:initial|final|(?:before|after)\s+[^/\\]+|step\s*\d+\w*)\b', re.I)
_TEST = re.compile(r'\b(?:\d+(?:\.\d+)?)\s*(?:[km]?N|seconds?|secs?|s)\b', re.I)
_SUSPECT = re.compile(r'\b(?:fail(?:ed|ure)?|NG|abort\w*|cancell?ed|not tested|re[ -]?test\w*|replacement)\b|失败|未测|复测|中止', re.I)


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
        if _SUSPECT.search(value):
            record_note(block, key, value)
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
    labels = list(dict.fromkeys(PROJECT.findall(text)))
    raw_kind = section['kind']
    info = source_information(text, labels[0] if labels else '', raw_kind)
    kind = 'pull' if raw_kind == 'clamp' else raw_kind
    heading = next((line for line in text.splitlines() if re.match(r'(标题|Title)\s*[:：]', line, re.I)), '')
    tags = [name, heading, *(line for line in text.splitlines() if '.zs2' in line)]
    block = _section(kind, 'PDF:' + kind, heading or 'Instrument PDF', info, tags=tags)
    block['project_labels'] = labels
    if not re.search(r'(?m)\bN\s+mm\b', text) or re.search(r'\b(?:[mk]N|kgf|lbf)\s+mm\b', text):
        block['issues'].append('Verify force and displacement units in the original instrument export.')
    if not re.search(r'\bn\s*=\s*\d+', text):
        block['issues'].append('Instrument sample count is unavailable. Check the full export.')
    if kind in ('hold', 'pull'):
        block['needs_hold_field'] = True
        # A declared hold setting is a check on the measured conditions, never evidence of elapsed time.
        settings = dict.fromkeys(m for tag in tags for m in _TEST.findall(tag))
        block['condition'] = ' '.join((block['condition'], *settings)).strip()
    for number, line in enumerate(text.splitlines(), 1):
        if _SUSPECT.search(line) or re.match(r'(?:remarks?|notes?|备注)\s*[:：]\s*\S', line, re.I):
            record_note(block, f'PDF · line {number}', line)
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
            if key == 'Remark' or _SUSPECT.search(value):
                record_note(block, 'Tools · ' + key, value)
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
