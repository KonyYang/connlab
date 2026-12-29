"""Confirm a temperature transcription against a retained, project-scoped measurement."""
from decimal import Decimal, DecimalException
from functools import cache
import re
from unicodedata import normalize

from backend.domain.report_authoring import ReportAuthoringConflict
from . import retest_evidence
from .coverage_evidence import evidence_row
from .delivery_scope import step_key
from .thermal_conditions import Rating, TEMPERATURE_RISE
from .wording_measurements import _peak
from .worksheet_drafts import _digest


def is_temperature(row):
    return bool(TEMPERATURE_RISE.fullmatch(row.get('test', '').strip()))


def _rating(row):
    # Limit this shortcut to unambiguous, single-current, strict limits.
    current = re.fullmatch(r'(\d+(?:\.\d+)?)\s*A', row.get('condition', '').strip(), re.I)
    limit = re.fullmatch(r'<\s*(\d+(?:\.\d+)?)\s*°\s*C',
                         normalize('NFKC', row.get('requirement', '')).strip())
    samples = str(row.get('samples', '')).strip()
    if (not is_temperature(row) or not current or not limit or Decimal(current[1]) <= 0
            or not re.fullmatch(r'EIA[- ]364[- ]70D', row.get('method', '').strip(), re.I)
            or not re.fullmatch(r'[1-9]\d{0,4}', samples) or row.get('execution_issue')
            or row.get('sample_note') or row.get('group_sample_note')):
        raise ValueError('Review the temperature method, current, strict limit and sample allocation.')
    return Rating(Decimal(current[1]), int(samples), Decimal(limit[1]), False)


def _sources(ws, plan, key, state, context, retired):
    author = ws.authoring
    project, matrix = plan['project_id'], plan['matrix_id']
    results = [r for r in state.results if r['matrix_id'] == matrix and step_key(r['target']) == key
               and r['result_id'] not in retired]
    if (matrix != context['matrix_id'] or state.project_id != project or not results
            or len({r['result_id'] for r in results}) != len(results)
            or any(r['kind'] != 'temperature' or r['target'] not in context['steps'] for r in results)
            or any(m.matrix_id == matrix and m.kind in ('temperature', 'cr', 'mechanical', 'acceptance')
                   and (m.group_id, m.row_id, m.step_token) == key for m in state.mappings)):
        raise ValueError('Verify one current temperature source covering all samples for this step.')
    sources = [author._confirmed_result(state, context, r['result_id'], retired=retired) for r in results]
    if any(r['outcome'] != 'pass' or not r.get('confirmed_by') or not r.get('source_sha256') for r in sources):
        raise ValueError('Review the source measurement and its confirmed outcome.')
    if any(r['data']['sample_ids'] != sources[0]['data']['sample_ids'] for r in sources[1:]):
        raise ValueError('Check the different sample assignments before combining temperature readings.')
    return sources


def _context(ws, plan):
    project = plan['project_id']
    state = ws.authoring.repository.get(project)
    context = ws.authoring.project_context(project, require_matching_ltr=True)
    return state, context, retest_evidence.retained_errors(ws.authoring, state, context)


def _verified_peaks(ws, plan, key, rating, *, source_context=None):
    try:
        state, context, retired = source_context() if source_context else _context(ws, plan)
        sources = _sources(ws, plan, key, state, context, retired)
        files = {s.source_id: s for s in state.sources}
        alternatives = sorted(s['result_id'] for s in sources)
        # Validate every competitor. An unverified source or an opposite
        # result cannot be silently filtered out to produce a single Pass.
        options = []
        for source in sources:
            point, index = _peak(source['data'], rating, claimed_pass=True)
            basis = dict(result_id=source['result_id'], source_sha256=source['source_sha256'], source_row=index,
                         sample_ids=source['data']['sample_ids'], matrix_id=plan['matrix_id'])
            if len(sources) > 1:
                basis['alternatives'] = alternatives
            maximum = point['max_rise'].split()[0]
            token = _digest([plan['project_id'], key, basis, maximum, str(rating.current), str(rating.limit)])
            evidence = evidence_row(source, files, 'available', [])
            options.append((dict(source=evidence['source'], locator=evidence['locator'],
                                 max_rise=maximum, source_token=token), basis))
        return options
    except (KeyError, IndexError, TypeError, DecimalException, LookupError, OSError, ReportAuthoringConflict) as exc:
        raise ValueError('Recheck the retained temperature source and sample coverage.') from exc


def temperature_checks(ws, plan, drafts):
    """A hint for comparison, never a replacement for the measured Result or an attestation."""
    choices = {step_key(d): d.get('temperature_basis') for d in drafts if d.get('decision')}

    @cache
    def source_context():
        return _context(ws, plan)

    for group in plan['groups']:
        for row in group['rows']:
            if not is_temperature(row):
                continue
            target = dict(group_id=group['id'], row_id=row['row_id'], step_token=row['token'])
            try:
                rating = _rating(row)
                target.update(unit='°C', limit=str(rating.limit))
                key = step_key(target)
                peaks = _verified_peaks(ws, plan, key, rating, source_context=source_context)
                selected = next((p for p, b in peaks if len(peaks) == 1 or b == choices.get(key)), None)
                if selected:
                    target.update(max_rise=selected['max_rise'], source_token=selected['source_token'])
                else:
                    target.update(options=[p for p, _ in peaks], issue='Choose the temperature source for this step.')
            except ValueError as exc:
                target.update(issue=str(exc))
            yield target


def validate_temperature(service, plan, group, row, item):
    rating = _rating(row)
    key = (group['id'], row['row_id'], row['token'])
    if step_key(item) != key:
        raise ValueError('Check the temperature target.')
    value = re.fullmatch(r'(\d+(?:\.\d+)?)\s*°\s*C', normalize('NFKC', item['result']).strip())
    if not value or Decimal(value[1]) >= rating.limit:
        raise ValueError(f'Enter the measured maximum in °C, strictly below {rating.limit} °C for Pass.')
    peaks = _verified_peaks(service, plan, key, rating)
    if 'source_token' in item or 'outcome' in item:
        matches = [(p, b) for p, b in peaks if p['source_token'] == item.get('source_token')]
    elif item.get('temperature_basis'):
        matches = [(p, b) for p, b in peaks if b == item['temperature_basis']]
    else:
        matches = peaks  # Older clients only support one unambiguous source.
    if len(matches) != 1:
        raise ValueError('The temperature source changed. Check the measurement again.')
    choice, basis = matches[0]
    if item['comment'] != 'Pass':
        raise ValueError('Review the measured temperature and Comment before confirming Pass.')
    if Decimal(choice['max_rise']) != Decimal(value[1]):
        raise ValueError('Result does not match the measured maximum for these samples at the Matrix current.')
    return basis


def current_temperature(ws, plan, group, step, draft):
    if not draft.get('temperature_basis') or not draft.get('decision'):
        return False
    try:
        return (draft['decision']['outcome'] == 'pass'
                and validate_temperature(ws, plan, group, step, draft) == draft['temperature_basis'])
    except ValueError:
        # A retired source invalidates only the current claim. Keep the original attestation.
        return False
