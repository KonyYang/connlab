"""Empty Chapter 6 formats from observed report text, never historical readings."""
from dataclasses import dataclass
from decimal import Decimal, localcontext
import re

from backend.domain.force_review_limits import Limit
from backend.domain.force_semantics import force_directions, is_mis_mating
from backend.domain.report_result_semantics import electrical_measurement
from backend.domain.results_worksheet import measurement_text
from .thermal_conditions import CURRENT_RATING, TEMPERATURE_RISE

# A figure space is selectable in the editor. It never represents a measured zero.
SLOT = '\u2007'
_NUMBER = r'(?:\d+(?:\.\d+)?|\.\d+)'
_IR_NUMBER = rf'(?:{_NUMBER}|\d{{1,3}}(?:,\d{{3}})+(?:\.\d+)?)'
_IR = re.compile(rf'(?:(?i:IR|Insulation Resistance)\s*:?\s*)?(≥|>)({_IR_NUMBER})([MG]Ω)'
                 rf'(?:\s*\(({_IR_NUMBER})([MG]Ω)\))?')
_LEAK = re.compile(
    rf'(?:no (?:evidence of )?arc[- ]?over,? (?:or )?insulation breakdown[,;]? (or )?)?'
    rf'leakage current\s*:?(>|≥|<|≤)({_NUMBER})\s*((?-i:mA|[μµu]A|nA))'
    rf'(?:\s*\(\s*({_NUMBER})(?:\s*[x×]\s*10\s*(?:\^\s*(\d{{1,2}})|([⁰¹²³⁴⁵⁶⁷⁸⁹]{{1,2}})))?'
    r'\s*(?-i:nA)\s*\))?', re.I)
_NO_ARC = 'No evidence of arc-over or insulation breakdown, leakage current'
_EXACT = 'No arc-over or insulation breakdown, leakage current'
_PAIRED = re.compile(
    rf'(?i:mating force)([≤<])({_NUMBER})N\s*[,;]?\s*(?i:un[- ]?mating force)([≥>])({_NUMBER})N')
_RISE = rf'(?:(?:[∆Δ]T|T-rise)\s*)?(<|≤|>|≥|=)?([+-]?{_NUMBER})\s*°\s*C'
_THERMAL = re.compile(_RISE + rf'(?:\s*@\s*({_NUMBER})A)?', re.I)
_THERMAL_RESULT = re.compile(
    _RISE + rf'(?:\s+Max\.?)?(?:\s*(?:@|at\s+)\s*({_NUMBER})A)?', re.I)
_EMPTY_READING = re.compile(r'[≤≥<>=]\s*[+−-]?[.,]?\s*(?:°C|N|MΩ|GΩ|mΩ|mV|nA)(?!\w)')
_CONTACT = re.compile(rf'((?i:initial)|[Δ∆]R)?([≤<])({_NUMBER})(mΩ|mV)(?:\s*;\s*[Δ∆]R([≤<])({_NUMBER})mΩ)?')
_OPERATORS = {'≥': '>=', '≤': '<=', '>': '>', '<': '<'}


@dataclass(frozen=True)
class _Format:
    text: str
    limits: tuple[Limit, ...]

    def evaluate(self, result):
        # These are operator-entered extrema. Only the Requirement defines the
        # comparison. Never apply this convention to imported instrument bounds.
        numbers = re.findall(_NUMBER, result)
        if len(numbers) < len(self.limits):
            return None
        filled = self.text
        for value in numbers[:len(self.limits)]:
            filled = filled.replace(SLOT, value, 1)
        if _result_key(filled) != _result_key(result):
            return None
        return 'Pass' if all(rule.satisfies(Decimal(value)) for rule, value in zip(self.limits, numbers)) else 'Fail'


def _result_key(text):
    text = measurement_text(text).replace('>=', '≥').replace('<=', '≤')
    if re.match(r'^(?:[Δ∆]T|T-rise)(?=[<≤])', text, re.I):
        text = re.sub(r'^(?:[Δ∆]T|T-rise)', 'ΔT', text, flags=re.I)
        text = re.sub(r'\s*@\s*', '@', text)
    if '°' in text:
        # Ignore the table number only in the comparison. Keep the test current.
        text = re.sub(r'(?<=[CA])\s*[,;]?\s*Details see Table[ -]\d+$', '', text, flags=re.I)
    return re.sub(r'\s*[,;]\s*(?=Un-mating Force|ΔR|No )', '; ', text)


def _limit(op, value, unit):
    return Limit(_OPERATORS[op], Decimal(value), unit)


def _electrical_limit(metric, op, value, source, target):
    # Convert the specification to the unit printed in this exact format.
    def canonical(amount, unit):
        data = electrical_measurement(metric, amount, unit, None, None, None)
        return Decimal(data['value'])
    with localcontext() as context:
        context.prec = max(28, len(value) + 8)
        return _limit(op, canonical(value, source) / canonical('1', target), target)


def _insulation(text):
    limit = _IR.fullmatch(text)
    if not limit:
        return []
    op, amount, unit, other, other_unit = limit.groups()
    if other:
        # A second equivalent unit is a choice, not a second observation.
        scale = {'MΩ': 1, 'GΩ': 1000}
        primary = Decimal(amount.replace(',', '')) * scale[unit]
        alternate = Decimal(other.replace(',', '')) * scale[other_unit]
        if unit == other_unit or primary != alternate:
            return []
    choices = [(op, unit)]
    if other_unit:
        choices.append((op, other_unit))
    if 'GΩ' in (unit, other_unit):
        alternate_op = '≥' if op == '>' else '>'
        choices.append((alternate_op, 'GΩ'))
    return [_Format(f'{symbol} {SLOT} {target}', (_electrical_limit('ir', op, amount.replace(',', ''), unit, target),))
            for symbol, target in choices]


def _dielectric(text):
    leak = _LEAK.fullmatch(text)
    if not leak:
        return []
    negated, op = leak[1], leak[2]
    # "No evidence of ... or leakage current > X" expresses an upper bound.
    if bool(negated) != (op in ('>', '≥')):
        return []
    bounded = f'{_NO_ARC} ≤ {SLOT} nA'
    exact = f'{_EXACT} = {SLOT} nA'
    maximum = _electrical_limit('dwv', '≤' if op in ('>', '≤') else '<', leak[3], leak[4], 'nA')
    if leak[5]:
        exponent = leak[6] or (leak[7] or '0').translate(str.maketrans('⁰¹²³⁴⁵⁶⁷⁸⁹', '0123456789'))
        if Decimal(f'{leak[5]}E{exponent}') != maximum.value:
            return []
    return [_Format(bounded, (maximum,)), _Format(exact, (maximum,))]


def _force(test, text):
    if is_mis_mating(test):
        return []
    directions = force_directions(test)
    if len(directions) == 2:
        if pair := _PAIRED.fullmatch(text):
            checks = (_limit(pair[1], pair[2], 'N'), _limit(pair[3], pair[4], 'N'))
            return [_Format(f'Mating Force ≤ {SLOT} N; Un-mating Force ≥ {SLOT} N', checks)]
        return []
    single = re.fullmatch(rf'([≤≥<>])({_NUMBER})N( per beam)?', text)
    if single:
        symbol = '≤' if single[1] in ('<', '≤') else '≥'
        return [_Format(f'{symbol} {SLOT} N{single[3] or ""}', (_limit(single[1], single[2], 'N'),))]
    return []


def thermal_expression(text, *, result=False):
    """Use the same comparator, reading and optional current in the menu and verdict."""
    if result:
        return _THERMAL_RESULT.fullmatch(_result_key(text))
    return _THERMAL.fullmatch(measurement_text(text).replace('<=', '≤').replace('>=', '≥'))


def stated_current(step):
    specified = re.fullmatch(rf'(?i:Method 2[,; ]+)?({_NUMBER})A(?: DC)?', measurement_text(step.get('condition')))
    return specified[1] if specified else None


def _thermal(step):
    limit = thermal_expression(step['requirement'])
    if not limit or limit[1] not in ('<', '≤') or Decimal(limit[2]) < 0:
        return []
    # A stated test current is context. Never copy the temperature limit.
    current, specified = limit[3], stated_current(step)
    if current and specified and Decimal(current) != Decimal(specified):
        return []
    if not current and CURRENT_RATING.fullmatch(step['test'].strip()):
        current = specified
    reading = f'≤ {SLOT} °C'
    return [_Format(f'ΔT {reading} @ {current} A' if current else reading, (_limit(limit[1], limit[2], '°C'),))]


def _contact(text):
    limit = _CONTACT.fullmatch(text)
    if not limit:
        return []
    label = 'Initial ' if (limit[1] or '').lower() == 'initial' else 'ΔR ' if limit[1] else ''
    if limit[5] and (label != 'Initial ' or limit[4] != 'mΩ'):
        return []
    checks = (_limit(limit[2], limit[3], limit[4]),)
    if limit[5]:
        checks += (_limit(limit[5], limit[6], 'mΩ'),)
    change = f'; ΔR ≤ {SLOT} mΩ' if limit[5] else ''
    return [_Format(f'{label}≤ {SLOT} {limit[4]}{change}', checks)]


def _formats(step):
    """Keep a short allowlist. Unclear, compound or incompatible criteria get no default."""
    if step.get('execution_issue') or step.get('qualitative'):
        return []
    text = measurement_text(step.get('requirement')).replace('>=', '≥').replace('<=', '≤')
    test = step.get('test', '').strip()
    metrics = set(step.get('metrics', ()))
    if metrics == {'ir'}:
        return _insulation(text)
    if metrics == {'dwv'}:
        return _dielectric(text)
    if metrics == {'ir', 'dwv'}:
        ir, sep, dwv = text.partition(';')
        if sep:
            first = _insulation(ir.strip())
            second = _dielectric(re.sub(r'^(?i:dwv)\s*:?\s*', '', dwv.strip()))
            return [_Format(a.text + '; ' + b.text, a.limits + b.limits) for a in first for b in second]
        return []
    if metrics and metrics <= {'llcr', 'cr'}:
        return _contact(text)
    if metrics == {'force'} or not metrics and re.search(r'\bforce\b|插拔力|拔出力|保持力', test, re.I):
        return _force(test, text)
    if not metrics and (TEMPERATURE_RISE.search(test) or CURRENT_RATING.fullmatch(test) or test == '温升'):
        return _thermal(step)
    return []


def result_templates(step):
    return [item.text for item in _formats(step)]


def measured_comment(step, result):
    if not result.strip():
        return None
    if 'ir' in step.get('metrics', ()):
        result = re.sub(r'(?<![\d.,])\d{1,3}(?:,\d{3})+(?:\.\d+)?(?=\s*[MG]Ω)',
                        lambda match: match[0].replace(',', ''), result)
    formats = _formats(step)
    for item in formats:
        if outcome := item.evaluate(result):
            return outcome
    return 'Pending' if formats else None


def missing_reading(step, result):
    # Plain-text edits and pasted rows need not retain the original figure space.
    # Conversely a figure space between a number and a unit is ordinary typography.
    return bool(_EMPTY_READING.search(result) and result_templates(step))
