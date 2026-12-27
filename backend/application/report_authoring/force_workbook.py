"""Project-owned peak-force decisions from paired columns of a retained workbook."""
from dataclasses import replace
from decimal import Decimal, ROUND_HALF_UP, ROUND_FLOOR, ROUND_CEILING
from hashlib import sha256
import json
import re
from uuid import uuid4

from . import retest_evidence
from .submission import save_metadata
from backend.application.report_authoring.results import decimal
from backend.domain.force_semantics import force_directions
from backend.domain.report_authoring import ReportAuthoringConflict
from backend.domain.temperature_data import column_letter


def fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def _value(row, col):
    return str(row[col]).strip() if 0 <= col < len(row) and row[col] is not None else ''


def _direction(label):
    label = re.sub(r'[^a-z]', '', label.casefold())
    return {'mf': 'mating', 'matingforce': 'mating', 'insertionforce': 'mating',
            'umf': 'unmating', 'unmatingforce': 'unmating', 'withdrawforce': 'unmating',
            'withdrawalforce': 'unmating'}.get(label)


def discover(table):
    """Scan paired direction headers. Stage and group come from the source header band."""
    records = []
    rows = table.rows
    for index, row in enumerate(rows):
        if index < 2:
            continue
        columns = [(col, _direction(_value(row, col))) for col in range(len(row))]
        for col, direction in columns:
            if not direction:
                continue
            samples = [j for j in range(col) if _value(rows[index - 1], j).casefold() in {'sn', 's/n', 'sample', 'sample id'}]
            if not samples:
                continue
            sample = samples[-1]
            stage = next((_value(rows[index - 1], j) for j in range(col, sample, -1) if _value(rows[index - 1], j)), '')
            band = [_value(rows[index - 2], j) for j in range(sample, col + 1)]
            group = next((m.group(1) for val in reversed(band) if (m := re.fullmatch(r'group\s+(.+)', val, re.I))), '')
            unit = next((m.group(1).lower() for val in band if (m := re.fullmatch(r'unit\s*:\s*(N|kgf)', val, re.I))), '')
            if unit == 'n':
                unit = 'N'
            if not stage or not unit:
                continue
            readings, missing, seen = [], [], set()
            for offset in range(index + 1, len(rows)):
                sample_id = _value(rows[offset], sample)
                if not sample_id or sample_id.casefold() in {'min', 'max', 'avg', 'stdev', 'mean', 'average', 'minimum', 'maximum'}:
                    break
                cell = f'{column_letter(col + 1)}{offset + 1}'
                raw = _value(rows[offset], col)
                try:
                    value = decimal(raw)
                    if value < 0 or sample_id in seen:
                        raise ValueError()
                except ValueError:
                    missing.append(cell)
                    continue
                seen.add(sample_id)
                readings.append({'sample_id': sample_id, 'value': str(value), 'cell': cell,
                                 'sample_cell': f'{column_letter(sample + 1)}{offset + 1}'})
            if readings:
                extreme = (max if direction == 'mating' else min)(readings, key=lambda item: Decimal(item['value']))
                records.append({'key': f'{table.sheet_name}!{column_letter(col + 1)}{index+1}',
                    'sheet_name': table.sheet_name, 'stage': stage, 'group': group, 'direction': direction,
                    'unit': unit, 'rows': readings, 'missing': missing,
                    'extreme': extreme['value'], 'source_cell': extreme['cell']})
    return records


def choices(component, steps):
    return [step for step in steps
            if (not component['group'] or step['group_label'].casefold() == component['group'].casefold())
            and component['direction'] in force_directions(step['test_item'])]


def decide(component, limit, precision, bounded):
    raw = decimal(component['extreme'])
    maximum = component['direction'] == 'mating'
    threshold = decimal(limit)
    if threshold < 0 or not 0 <= precision <= 8:
        raise ValueError('Check the force limit and requested decimal places.')
    value = raw.quantize(Decimal(1).scaleb(-precision), rounding=(
        (ROUND_CEILING if maximum else ROUND_FLOOR) if bounded else ROUND_HALF_UP))
    name = 'Mating force' if maximum else 'Un-mating force'
    label = (name + (' ≤ ' if maximum else ' ≥ ') if bounded else
             ('Maximum mating force: ' if maximum else 'Minimum un-mating force: '))
    passed = raw <= threshold if maximum else raw >= threshold
    return {'display': f"{label}{value:f} {component['unit']}", 'outcome': 'pass' if passed else 'fail',
            'limit': str(threshold), 'comparison': '<=' if maximum else '>='}


class ForceWorkbook:
    def __init__(self, service):
        self.service = service

    def preview(self, project_id, request):
        state, context = self.service._editable(project_id, request['expected_revision'])
        source = self.service._source(state, request['source_id'])
        if source.role not in {'mechanical', 'evidence'}:
            raise ValueError('Select a retained force workbook.')
        latest = next(s for s in reversed(state.sources) if self.service._source_family(s) == self.service._source_family(source))
        if latest.source_id != source.source_id:
            raise ReportAuthoringConflict('A newer version of this force workbook is available. Select the current source.')
        content = self.service.assets.read(project_id, source)
        reader = self.service.results
        first = reader.table(content, source.file_name)
        components = []
        for sheet in first.sheet_names:
            table = first if first.sheet_name == sheet else reader.table(content, source.file_name, sheet)
            for item in discover(table):
                item['candidates'] = choices(item, context['steps'])
                components.append(item)
        if not components:
            raise ValueError('No paired force columns with specimen, stage and unit were identified. Use manual result import for this layout.')
        result = {'source_id': source.source_id, 'source_sha256': source.sha256, 'matrix_id': context['matrix_id'], 'components': components}
        return {**result, 'preview_sha256': fingerprint(result)}

    def confirm(self, project_id, request):
        preview = self.preview(project_id, request)
        if request['preview_sha256'] != preview['preview_sha256']:
            raise ReportAuthoringConflict('The workbook or Matrix changed after preview.')
        state, context = self.service._editable(project_id, request['expected_revision'])
        limits = retest_evidence.report_limits(self.service, project_id, context['matrix_id'])
        existing = {r.get('import_key') for r in state.results}
        components = {item['key']: item for item in preview['components']}
        additions, seen = [], set()
        for selection in request['selections']:
            item = components.get(selection['key'])
            if not item or item['missing']:
                raise ValueError('Review missing, duplicated or invalid source measurements.')
            target = next((step for step in context['steps'] if all(step[k] == selection[k] for k in ('group_id','row_id','step_token'))), None)
            if not target or target not in item['candidates']:
                raise ValueError('Select the Group and Step from the confirmed Matrix.')
            retest_evidence.check_source(limits, target, preview['source_sha256'])
            key = (target['group_id'], target['row_id'], target['step_token'], item['direction'])
            if key in seen:
                raise ValueError('Two force columns compete for one direction in the selected step.')
            seen.add(key)
            rule = decide(item, selection['limit'], selection['precision'], selection['bounded'])
            component = {k:v for k,v in item.items() if k != 'candidates'}
            values = [Decimal(row['value']) for row in item['rows']]
            mean = sum(values) / len(values)
            deviation = (sum((value-mean)**2 for value in values) / (len(values)-1)).sqrt() if len(values) > 1 else None
            data = {**component, **rule, 'test_type': item['direction'], 'quantity': 'peak',
                    'force_component': item['direction'], 'summary': {'min': str(min(values)), 'max': str(max(values)), 'average': str(mean),
                    'stdev': str(deviation) if deviation is not None else None}}
            import_key = fingerprint([preview['source_id'], preview['source_sha256'], preview['matrix_id'], key, component['key'], rule, selection['basis']])
            if import_key in existing:
                continue
            profile = dict(selection)
            if len({step['group_id'] for step in context['steps']}) == 1:
                profile['single_group_label'] = target['group_label']
            additions.append({'result_id': uuid4().hex, 'kind':'mechanical', 'data':data, 'profile':profile,
                'source_id': preview['source_id'], 'source_sha256':preview['source_sha256'], 'matrix_id':context['matrix_id'],
                'target':target, 'outcome':rule['outcome'], 'acceptance_reason':selection['basis'],
                'preview_sha256':preview['preview_sha256'], 'confirmed_at':self.service._now(), 'confirmed_by':request['confirmed_by'], 'import_key':import_key})
        if not additions:
            return state
        return save_metadata(self.service, replace(state, results=(*state.results, *additions)), state.revision)
