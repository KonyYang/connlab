"""Project only applied, traceable Section 6 measurements into wording variables."""
from decimal import DecimalException
from math import isclose
import re

from backend.domain.temperature_data import round_current
from backend.domain.temperature_rise import Measurement, stable_stage_endpoints
from .results import decimal
from .product_models import same_product_reference
from .conclusion_draft import _outcome, step_locations
from .thermal_conditions import TEMPERATURE_RISE, rating_for, received_treatment, thermal_rows


def _key(row):
    return row['group_id'], row['row_id'], row['step_token']


def _selected(state, context, rows, targets, result_id=None):
    temperatures = {r['result_id']: r for r in state.results if r['kind'] in {'temperature', 'linked_temperature'}}
    selected = [(row, temperatures[key]) for row in rows for key in row.get('applied_result_ids', ())
                if key in temperatures and (not result_id or key == result_id)]
    if not selected:
        return None
    if len(selected) != 1:
        raise ValueError('Select one temperature group and step. Report different conditions separately.')
    row, result = selected[0]
    if result['kind'] == 'linked_temperature':
        raise ValueError('The linked temperature region has no verified sample and source-row mapping. Review it in Word.')
    if (row not in targets or (not result_id and len(targets) != 1)
            or not context.get('matrix_id') or result.get('matrix_id') != context['matrix_id']
            or _key(result['target']) != _key(row)
            or not any(_key(step) == _key(row) and step['test_item'] == row['test_item'] for step in context['steps'])
            or (not result_id and len(row['applied_result_ids']) != 1)
            or result['result_id'] not in row.get('usable_result_ids', row['applied_result_ids'])
            or result.get('outcome') == 'not_applicable' or row.get('word_differences')
            or result['data'].get('missing') or result['data'].get('selection_confirmed') is False):
        raise ValueError('Review the selected temperature result against the current Matrix, samples and Word.')
    return row, result


def _samples(data):
    selection, samples = data['selection'], data['sample_ids']
    count = selection['thermocouples_per_sample']
    groups, channels = selection.get('sample_groups'), selection['temperature_columns']
    columns = [selection['current_column'], selection['ambient_column'], *channels]
    if (not samples or any(not name.strip() for name in samples) or len(set(samples)) != len(samples)
            or selection.get('sample_count') not in (None, len(samples))
            or count < 1 or len(channels) != len(samples) * count
            or data['analysis']['thermocouples_per_sample'] != count
            or (groups is not None and (any(len(group) != count for group in groups)
                                       or [c for group in groups for c in group] != list(channels)))
            or min(columns) < 1 or len(set(columns)) != len(columns)):
        raise ValueError('Verify the temperature sample IDs, thermocouple groups and measurement columns.')
    return count


def _stages(data):
    selection = data['selection']
    multiplier = selection.get('current_multiplier', 1)
    decimals = selection.get('current_decimals', 0)
    first, last = selection['start_row'], selection['end_row']
    excluded = set(selection.get('excluded_rows', ()))
    rows = data['raw_rows']
    if (first < 1 or len(rows) != last-first+1-len(excluded) or multiplier <= 0
            or any(i < first or i > last for i in excluded)):
        raise ValueError('Check the temperature source range, excluded rows and current multiplier.')
    raw, measured = {}, []
    previous = first-1
    for entry in rows:
        index, cells = entry['source_row'], entry['values']
        if not previous < index <= last or index in excluded:
            raise ValueError('Check the order and identity of the retained temperature rows.')
        previous = index
        current = round_current(float(decimal(cells[selection['current_column']-1])), decimals, multiplier=multiplier)
        ambient = decimal(cells[selection['ambient_column']-1])
        channels = tuple(decimal(cells[col-1]) for col in selection['temperature_columns'])
        if current < 0:
            raise ValueError('Verify the temperature current unit and scale.')
        raw[index] = (ambient, channels)
        measured.append(Measurement(index, current, float(ambient), tuple(map(float, channels))))
    # Both the synthetic zero used by the fit and the pre-energization baseline
    # are excluded. Neither is a powered stable measurement.
    stages = [m for m in stable_stage_endpoints(measured) if m.current > 0]
    points = [p for p in data['analysis']['points'] if p['source_row'] is not None and decimal(p['current']) != 0]
    if not stages or [m.source_row for m in stages] != [p['source_row'] for p in points]:
        raise ValueError('The measured points do not match the stable source rows. Check the temperature analysis.')
    return [(point, stage, *raw[stage.source_row]) for point, stage in zip(points, stages)]


def _matches(expected, actual):
    return len(expected) == len(actual) and all(
        isclose(float(a), float(decimal(b)), rel_tol=1e-12, abs_tol=1e-10) for a, b in zip(expected, actual))


def _peak(data, rating=None, *, claimed_pass=False):
    if data['quantity'] != 'measured_temperature_rise' or data['unit'] != '°C':
        raise ValueError('Confirm measured temperature rise in °C before using a temperature conclusion.')
    count = _samples(data)
    if rating and len(data['sample_ids']) != rating.samples:
        raise ValueError('Verify the number of measured samples against the Current Rating Matrix step.')
    candidates = []
    for point, stage, ambient, channels in _stages(data):
        # Use decimal source readings for display. Compare to the stored analysis
        # with a float tolerance so subtraction artifacts don't become extra digits.
        rises = [t-ambient for t in channels]
        maxima = [max(rises[i:i+count]) for i in range(0, len(rises), count)]
        peak = max(maxima)
        if (point['current'] != stage.current or not _matches(rises, point['rises'])
                or not _matches(maxima, point['sample_maxima']) or not _matches([peak], [point['maximum']])):
            raise ValueError(f'The temperature result differs from source row {stage.source_row}. Recheck the record.')
        if not rating or decimal(stage.current) == rating.current:
            candidates.append((peak, stage.current, ambient, stage.source_row))
    if rating and len(candidates) != 1:
        raise ValueError(f'Confirm a single measured stable row at the Matrix current of {rating.current} A.')
    largest = max(item[0] for item in candidates)
    peaks = [item for item in candidates if item[0] == largest]
    if len({(item[1], item[2]) for item in peaks}) > 1:
        raise ValueError('Equal maximum rises have different currents or ambient temperatures. Report them separately.')
    rise, current, ambient, row = peaks[0]
    if rating and claimed_pass and (rise > rating.limit or (rise == rating.limit and not rating.inclusive)):
        raise ValueError('Check the measured rise against the Matrix temperature limit at the specified current.')
    decimals = data['selection'].get('current_decimals', 0)
    return {'max_rise': f'{rise:f} °C', 'current': f'{current:.{decimals}f} A', 'ambient': f'{ambient:f} °C'}, row


def rating_conflict(data, rating):
    """A manually worded Pass must also agree with the measured point at the specified current."""
    try:
        _peak(data, rating, claimed_pass=True)
    except ValueError as exc:
        return str(exc)
    except (KeyError, IndexError, TypeError, AttributeError, DecimalException, OverflowError):
        return 'Check the source rows and sample mapping for the measured current.'
    return ''


def _earlier_step(steps, target, performed):
    def sequence(step):
        return int(re.match(r'\d+', step['step_token'])[0])

    def label(value):
        return ' '.join(re.findall(r'[\w.]+', value.casefold()))

    operation = re.sub(r' (?:test(?:ing)?|exposure)$', '', label(performed))
    duration = r'\d+(?:\.\d+)?\s*(?:hours?|hrs?|h|cycles?)'
    for step in steps:
        if step['group_id'] != target['group_id'] or sequence(step) >= sequence(target):
            continue
        item = re.sub(r' (?:test(?:ing)?|exposure)$', '', label(step['test_item']))
        if item and re.fullmatch(rf'(?:{duration} )?{re.escape(item)}(?: {duration})?', operation):
            return True
    return False


def _conditions(state, context, result, row, values):
    record = context.get('wording_conditions', {}).get(result['result_id'])
    if not record:
        return
    # Only explicit project confirmations reach this mapping. A source note,
    # suggested scanner metadata or a planned Matrix step alone isn't execution.
    if (not record.get('locator', '').strip() or record.get('confirmed') is False
            or not any(s.source_id == record.get('source_id') and s.role not in {'layout_reference', 'specification', 'template'}
                       for s in state.sources)
            or record.get('result_id', result['result_id']) != result['result_id']
            or record.get('source_row', row) != row
            or set(record.get('sample_ids', result['data']['sample_ids'])) != set(result['data']['sample_ids'])):
        raise ValueError('Confirm the current source, location, measurement row and samples for the test conditions.')
    if flow := record.get('airflow_limit', '').strip():
        # The current template says "below". It cannot express an inclusive
        # limit or an exact measured wind speed without changing its meaning.
        limit = re.fullmatch(r'(\d+(?:\.\d+)?)(?:\s*m/s)?', flow)
        if not limit or decimal(limit[1]) <= 0:
            raise ValueError('Verify a strict airflow limit in m/s. Do not substitute a measured value or inclusive limit.')
        values['airflow_limit'] = limit[1] + ' m/s'
    received = received_treatment(state, record, result)
    if treatment := record.get('preconditioning', '').strip():
        if not received and not _earlier_step(context['steps'], result['target'], treatment):
            raise ValueError('Match the confirmed preconditioning to an earlier Matrix step in this group.')
        values['preconditioning'] = treatment
    if comparison := record.get('rise_relation', '').strip():
        if comparison not in {'≤', '<'}:
            raise ValueError('Verify the reported upper bound for the temperature rise.')
        values.update(rise_relation=comparison, max_rise=comparison + values['max_rise'])


def measurement_facts(state, context, rows, *, details=None, rules=None):
    """Return measured variables and review reasons, never a conformity decision."""
    try:
        selection = details if details and details.get('kind') == 'measurement' else {}
        targets = thermal_rows(rows, rules)
        selected = _selected(state, context, rows, targets, selection.get('result_id'))
        if selected is None:
            return {}, []
        chosen, result = selected
        values, row = _peak(result['data'], rating_for(chosen, rules), claimed_pass=result.get('outcome') == 'pass')
        if any(selection.get(k) for k in ('airflow_limit', 'preconditioning', 'preconditioning_origin', 'rise_relation')):
            context = dict(context, wording_conditions={result['result_id']: selection})
        _conditions(state, context, result, row, values)
        if selection and (len(targets) > 1 or len(targets[0]['applied_result_ids']) > 1):
            location = step_locations({chosen['group_label']: [chosen['step_token']]})
            if len(chosen['applied_result_ids']) > 1:
                location += ' · samples ' + ', '.join(result['data']['sample_ids'])
            values['confirmed_scope'] = location
        return values, []
    except ValueError as exc:
        return {}, [str(exc)]
    except (KeyError, IndexError, TypeError, AttributeError, DecimalException, OverflowError):
        # Previously retained results can predate confirmed column/row selections.
        return {}, ['Check the retained temperature source, sample identities and column selection.']


_QUANTITY = re.compile(r'(?<![\d.])([<≤≥>=]?\s*[+-]?\d+(?:\.\d+)?\s*(?:°\s*C|A|m/s))\b', re.I)
_AIR = re.compile(r'(?i)\b(?:air[ -]?(?:flow|speed|velocity)|wind speed|still air|m/s)\b')
_SHORT_RISE = re.compile(r'\b(?:max(?:imum)?|measured) (?:temperature )?rises?\b', re.I)
_TREATMENT = re.compile(r'\b(?:after|(?<!the )following|pre[- ]?condition(?:ing|ed)?|salt spray|salt fog)\b', re.I)
_SET_POINT = re.compile(r'\b(?:prescribed|specified|required|target|nominal|set[ -]?point|planned) '
                        r'(?:elevated )?(?:ambient|temperature|current)\b', re.I)
_SUBJECT = re.compile(r'\b(?:temperature rises? of|when) the ([^,;]+?)'
                      r'(?= (?:was|is|were|after)\b)', re.I)


def _check_treatment(text, treatment):
    text = ' '.join(text.split()).casefold()
    if treatment:
        # Require the confirmed operation immediately after the time marker.
        # Added durations, negations and reversed order change the observation.
        operation = re.escape(' '.join(treatment.split()).casefold())
        pattern = (rf'\b(?:after|following) (?:the )?{operation}(?: (?:exposure|test(?:ing)?))?'
                   r'(?=$|[.,;)]| (?:was|were|at|when|with|and|in|under)\b)')
        text, count = re.subn(pattern, '', text)
        if count != 1 or re.search(r'\b(?:not|without|before)\b|\d\s*(?:hours?|hrs?|h|cycles?)\b', text):
            raise ValueError('Verify the order and duration of the confirmed preconditioning.')
    if _TREATMENT.search(text):
        raise ValueError('Check the confirmed preconditioning in the temperature sentence.')


def check_measured_sentence(text, state, context, rows, details, *, product='', rules=None):
    """Match observations again on review, including a manually changed short form."""
    extra = details.get('kind') == 'measurement'
    targets = thermal_rows(rows, rules)
    if product:
        # A rating in the current product name (e.g. PWR 200A) is not
        # an additional measured current. Do not remove arbitrary numbers.
        text = re.sub(r'(?<!\w)' + re.escape(product) + r'(?!\w)', 'product', text, count=1, flags=re.I)
    numeric_rise = (TEMPERATURE_RISE.search(text) or _SHORT_RISE.search(text)) and re.search(
        r'(?i)\d\s*(?:°\s*[CF]|K|deg(?:ree)?s?\b)|\b(?:rise|was|of|at|is)\s*[<≥≤>]?\s*[+-]?\d', text)
    air = _AIR.search(text)
    if not targets and not extra:
        if numeric_rise or (air and re.search(r'\d|still air', text, re.I)):
            raise ValueError('Select the applied temperature rise result for these measurements and conditions.')
        return False
    if not extra and not (air or numeric_rise or re.search(r'°\s*C\b', text, re.I)):
        return False
    if product and (subject := _SUBJECT.search(text)):
        if (not re.fullmatch(r'(?:product(?: connectors?)?|(?:tested |test )?samples|connectors?)', subject[1], re.I)
                and not same_product_reference(subject[1], product)):
            raise ValueError('Check the product in the temperature conclusion against Basic Information.')
        # An already validated short model such as EK500A may resemble an ampere reading.
        text = text[:subject.start(1)] + 'product' + text[subject.end(1):]
    values, issues = measurement_facts(state, context, rows, details=details, rules=rules)
    if not values or issues:
        raise ValueError(' '.join(issues) or 'Verify the selected temperature result.')
    location = values.get('confirmed_scope')
    if location:
        # A step or sample ID such as 1A is not another measured current.
        text, count = re.subn(re.escape(location) + r'(?!\w)', '', text, count=1, flags=re.I)
        if not count:
            raise ValueError(f'Identify {location} in the conclusion for this temperature measurement.')
    claims = list(_QUANTITY.finditer(text))
    if _SET_POINT.search(text):
        raise ValueError('Use the measured temperature and current at maximum rise, not a specified setpoint.')
    if air and (not values.get('airflow_limit')
                or not re.search(r'(?i)(?:below|less than|lower than)\s*\d+(?:\.\d+)?\s*m/s\b', text)
                or re.search(r'(?i)\bnot\s+(?:below|less than|lower than)', text)):
        raise ValueError('Verify the strict airflow limit against the current supporting record.')
    treatment = values.get('preconditioning', '')
    _check_treatment(text, treatment)
    required = [values['max_rise'], values['current']]
    if not treatment or re.search(r'\bambient\b', text, re.I):
        required.append(values['ambient'])
    if air:
        required.append(values['airflow_limit'])

    def compact(value):
        return re.sub(r'\s+', '', value)

    if sorted(compact(m[1]) for m in claims) != sorted(compact(v) for v in required):
        raise ValueError('Compare the conclusion with the selected temperature readings, precision and units.')
    temperatures = [m for m in claims if compact(m[1]).endswith('°C')]
    for index, token in enumerate(temperatures):
        preceding = text[temperatures[index-1].end() if index else 0:token.start()]
        following = text[token.end():]
        if re.search(r'(?i)\b(?:above|below|less than|greater than|at most|under|over)\s*$', preceding):
            raise ValueError('Keep the verified comparison for the temperature result.')
        ambient = (re.search(r'(?i)\bambient(?: temperature)?(?: of| was| at|:)?\s*$', preceding)
                   or re.match(r'(?i)\s*(?:elevated\s+)?ambient\b', following))
        if compact(token[1]) != compact(values['ambient' if ambient else 'max_rise']):
            raise ValueError('Check the ambient temperature at the measured maximum.')
    # A verified number explains the missing verdict for this one measurement only.
    measured = next(r for r in targets if not location or details['result_id'] in r['applied_result_ids'])
    return all(row == measured or _outcome(row) != 'pending' for row in rows)
