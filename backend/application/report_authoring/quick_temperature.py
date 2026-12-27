"""Confirm a temperature transcription against a retained, project-scoped measurement."""
from decimal import Decimal, DecimalException
import re
from unicodedata import normalize

from backend.domain.report_authoring import ReportAuthoringConflict
from .delivery_scope import step_key
from .thermal_conditions import Rating, TEMPERATURE_RISE
from .wording_measurements import _peak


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


def _source(ws, plan, key):
    author = ws.authoring
    project, matrix = plan['project_id'], plan['matrix_id']
    state = author.repository.get(project)
    context = author.project_context(project, require_matching_ltr=True)
    results = [item for item in state.results if item['matrix_id'] == matrix and step_key(item['target']) == key]
    if (matrix != context['matrix_id'] or state.project_id != project or len(results) != 1
            or results[0]['kind'] != 'temperature' or results[0]['target'] not in context['steps']
            or any(m.get('matrix_id') == matrix and m.get('kind') in ('temperature', 'cr', 'mechanical', 'acceptance')
                   and step_key(m) == key for m in state.mappings)):
        raise ValueError('Verify one current temperature source covering all samples for this step.')
    result = author._confirmed_result(state, context, results[0]['result_id'])
    if (result['outcome'] != 'pass' or not result.get('confirmed_by') or not result.get('source_sha256')):
        raise ValueError('Review the source measurement and its confirmed outcome.')
    return result


def validate_temperature(service, plan, group, row, item):
    rating = _rating(row)
    key = (group['id'], row['row_id'], row['token'])
    if step_key(item) != key:
        raise ValueError('Check the temperature target.')
    value = re.fullmatch(r'(\d+(?:\.\d+)?)\s*°\s*C', normalize('NFKC', item['result']).strip())
    if not value or Decimal(value[1]) >= rating.limit:
        raise ValueError(f'Enter the measured maximum in °C, strictly below {rating.limit} °C for Pass.')
    try:
        source = _source(service, plan, key)
        point, index = _peak(source['data'], rating, claimed_pass=True)
    except (KeyError, IndexError, TypeError, DecimalException, LookupError, OSError, ReportAuthoringConflict) as exc:
        raise ValueError('Recheck the retained temperature source and sample coverage.') from exc
    if item['comment'] != 'Pass':
        raise ValueError('Review the measured temperature and Comment before confirming Pass.')
    if Decimal(point['max_rise'].split()[0]) != Decimal(value[1]):
        raise ValueError('Result does not match the measured maximum for these samples at the Matrix current.')
    return dict(result_id=source['result_id'], source_sha256=source['source_sha256'], source_row=index,
                sample_ids=source['data']['sample_ids'], matrix_id=plan['matrix_id'])


def current_temperature(ws, plan, group, step, draft):
    if not draft.get('temperature_basis') or not draft.get('decision'):
        return False
    try:
        return (draft['decision']['outcome'] == 'pass'
                and validate_temperature(ws, plan, group, step, draft) == draft['temperature_basis'])
    except ValueError:
        # A retired source invalidates only the current claim. Keep the original attestation.
        return False
