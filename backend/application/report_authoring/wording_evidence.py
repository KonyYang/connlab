"""Reject conflicting evidence without deriving a verdict from a numeric reading."""
from decimal import Decimal
import operator
import re

from backend.domain.electrical_workbook_blocks import step_families
from backend.domain.force_semantics import force_directions, is_mis_mating
from .delivery_scope import step_key
from .thermal_conditions import CURRENT_RATING, TEMPERATURE_RISE, rating_for
from .wording_measurements import rating_conflict


def matrix_rules(info):
    """Use the projected step, including any confirmed override for this group."""
    return {
        (step.confirmed_group_id, step.confirmed_row_id, f'{step.sequence}{step.suffix_note or ""}'):
            (step.condition, step.requirement, group.sample_quantity_expression)
            + ((getattr(step, 'method', ''),) if CURRENT_RATING.fullmatch(getattr(step, 'test_item', '') or '') else ())
        for group in getattr(info.report, 'groups', ()) for step in group.steps
    }


def _expected(name):
    expected = step_families({'test_item': name}) | force_directions(name)
    if TEMPERATURE_RISE.search(name):
        expected.update({'temperature', 'linked_temperature'})
    if re.search(r'\bretention\b|保持力', name, re.I):
        expected.add('retention')
    if is_mis_mating(name):
        expected.add('mechanical_qualitative')
    return expected


def _metrics(component, data):
    if component == 'mechanical':
        return {data.get('test_type')}
    if component == 'electrical':
        return {reading.get('measurement') for reading in data.get('rows', ())}
    if component == 'resistance_stages':
        # Only a traceable workbook metric or the Matrix resistance family
        # can identify these older stage/quantity selections.
        return {'resistance'}
    return {component}


_OPERATORS = {'<': operator.lt, '≤': operator.le, '<=': operator.le, '>': operator.gt,
              '≥': operator.ge, '>=': operator.ge, '=': operator.eq}
_LIMIT = re.compile(r'(?:R\s*)?(<=|>=|[≤≥<>=])\s*(\d+(?:\.\d+)?)\s*(mΩ|MΩ|µA|N)')


def _conflict(component, data, rule):
    condition, requirement, quantity = rule[:3]
    limit = _LIMIT.fullmatch(requirement.strip())
    current = re.fullmatch(r'(\d+(?:\.\d+)?)\s*A', condition.strip())
    readings = data.get('rows', ())
    if component == 'cr' and quantity.isdecimal() and readings:
        samples = {reading.get('sample_id') for reading in readings} - {None, ''}
        if samples and len(samples) != int(quantity):
            return f'the {quantity} planned samples'
    for reading in readings:
        if current and reading.get('current_a') and Decimal(reading['current_a']) != Decimal(current[1]):
            return condition
        if reading.get('breakdown') == 'breakdown':
            return 'the recorded breakdown'
        if not limit or reading.get('comparator', '=') != '=':
            continue
        # A delta, distribution, range or combined rule requires engineering
        # interpretation. Only compare unambiguous, like-for-like observations.
        value = reading.get('value')
        unit = reading.get('unit')
        if component == 'cr':
            value, unit = reading.get('resistance_mohm'), 'mΩ'
        if unit == 'mΩ' and reading.get('quantity', data.get('quantity')) != 'absolute':
            continue
        if unit == limit[3] and value is not None and not _OPERATORS[limit[1]](Decimal(value), Decimal(limit[2])):
            return requirement
    return ''


def mismatch(rows, state, rules, *, compliance=False, results=None):
    """A checked value is not evidence for a different kind of Matrix test."""
    if results is None:
        results = {r['result_id']: r for r in state.results}
    for row in rows:
        name = row.get('test_item', '')
        expected = _expected(name)
        rating = rating_for(row, rules, compliance=compliance)
        if rating:
            expected.add('temperature')
        if expected & {'cr', 'llcr'}:
            expected.add('resistance')
        for item in row.get('evidence', ()):
            key = item['result_id']
            if key not in row.get('applied_result_ids', ()):
                continue
            component = item.get('component', '').partition(':')[0]
            if component == 'external_reference' or (component == 'observation' and key.startswith('worksheet:')):
                continue
            data = results.get(key, {}).get('data', {})
            metrics = _metrics(component, data)
            location = f"Check {name} / Step {row['step_token']}."
            if not metrics or not metrics <= expected:
                return f"{location} The applied {component.upper() or 'unknown'} result does not match this test."
            rule = rules.get(step_key(row))
            if rating and component == 'temperature' and item['outcome'] == 'pass':
                if issue := rating_conflict(data, rating):
                    return f"{location} The applied Pass conflicts with the Current Rating evidence. {issue}"
            if rule and item['outcome'] == 'pass' and (issue := _conflict(component, data, rule)):
                return f"{location} The applied Pass conflicts with {issue}. Verify the measurements and verdict."
    return ''
