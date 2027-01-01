"""Empty Chapter 6 formats from observed report text, never historical readings."""
from dataclasses import dataclass
from decimal import Decimal, localcontext
import re
from unicodedata import normalize

from backend.domain.force_review_limits import Limit
from backend.domain.force_semantics import force_directions, is_mis_mating
from backend.domain.inspection_presets import change_test
from backend.domain.report_result_semantics import electrical_measurement
from backend.domain.resistance_review_limits import voltage_drop_rule
from backend.domain.results_worksheet import measurement_text
from backend.domain.step_semantics import llcr_limit, llcr_quantity
from .thermal_conditions import CURRENT_RATING, TEMPERATURE_RISE

# A figure space is selectable in the editor. It never represents a measured zero.
SLOT = '\u2007'
_NUMBER = r'(?:\d+(?:\.\d+)?|\.\d+)'
_IR_NUMBER = rf'(?:{_NUMBER}|\d{{1,3}}(?:,\d{{3}})+(?:\.\d+)?)'
_IR = re.compile(rf'(?:(?i:IR|Insulation Resistance|Initial|Final)\s*:?\s*)?(≥|>)({_IR_NUMBER})([MG]Ω)'
                 rf'(?:\s*\(({_IR_NUMBER})([MG]Ω)\))?')
_LEAK = re.compile(
    rf'(?:no (?:evidence of )?arc[- ]?over,? (?:or )?insulation breakdown[,;]? (or )?)?'
    rf'(?:excessive )?leakage current\s*:?(>|≥|<|≤)({_NUMBER})\s*((?-i:mA|[μµu]A|nA))'
    rf'(?:\s*\(\s*({_NUMBER})(?:\s*[x×*]\s*10\s*(?:\^\s*(\d{{1,2}})|([⁰¹²³⁴⁵⁶⁷⁸⁹]{{1,2}})))?'
    r'\s*(?-i:nA)\s*\))?', re.I)
_NO_ARC = 'No evidence of arc-over or insulation breakdown, leakage current'
_EXACT = 'No arc-over or insulation breakdown, leakage current'
_PAIRED = re.compile(
    rf'(?i:mating(?P<suffix> force)?)\s*:?([≤<])({_NUMBER})N\s*[,;]?\s*'
    rf'(?i:un[- ]?mating(?(suffix) force))\s*:?([≥>])({_NUMBER})N')
_SIDE_FORCE = re.compile(rf'({_NUMBER})N([≤<])(?i:displacement force)([≤<])({_NUMBER})N')
_DIAMETER = re.compile(rf'PTH:\s*[øØ]({_NUMBER})mm\s*~\s*[øØ]({_NUMBER})mm')
_SOLDER = {'solder-ability - dip and look': 'Coverage', 'solder-ability - pip smt simulation': 'fill rate'}
_RISE = rf'(?:(?:[∆Δ]T|T-rise)\s*)?(<|≤|>|≥|=)?([+-]?{_NUMBER})\s*°\s*C'
_THERMAL = re.compile(_RISE + rf'(?:\s*@\s*({_NUMBER})A)?', re.I)
_THERMAL_RESULT = re.compile(
    _RISE + rf'(?:\s+Max\.?)?(?:\s*(?:@|at\s+)\s*({_NUMBER})A)?', re.I)
_TWO_RATINGS = re.compile(
    rf'((?:[∆Δ]T|T-rise)?[<≤]{_NUMBER}°C\s*@\s*{_NUMBER}A)'
    rf'\s*(?:[;,/]\s*)?((?:[∆Δ]T|T-rise)?[<≤]{_NUMBER}°C\s*@\s*{_NUMBER}A)', re.I)
_EMPTY_READING = re.compile(r'^\s*N\s*~|[≤≥<>=:~øØ]\s*[+−-]?[.,]?\s*(?:°C|N|MΩ|GΩ|mΩ|mV|nA|mm|%)(?!\w)')
_EMPTY_QUALIFIED_READING = re.compile(
    r'(?:(?:^|[;；])\s*|\b(?:Header|Rec\.|Mating Force|Un-mating Force)\s*:?\s+)'
    r'(?:N|[MGm]Ω)(?=\s*(?:[;；]|$))')
_CONTACT = re.compile(rf'((?i:initial|final|after test)|[Δ∆]R|CR)?:?([≤<])({_NUMBER})(mΩ|mV)'
                      rf'(?:\s*;\s*[Δ∆]R([≤<])({_NUMBER})mΩ)?')
_CONTACT_PHASE = re.compile(r'^(initial|final|after)\b', re.I)
_FINAL_CLAUSE = re.compile(r'(?:^|[;；,]\s*)final\b', re.I)
_DELTA_DESCRIPTION = re.compile(r'(?:[Δ∆]\s*R\b|\bdelta\s+r\b)', re.I)
_OPERATORS = {'≥': '>=', '≤': '<=', '>': '>', '<': '<'}


@dataclass(frozen=True)
class _Format:
    text: str
    limits: tuple[Limit, ...] = ()
    interval: bool = False

    def evaluate(self, result):
        # These are operator-entered extrema. Only the Requirement defines the
        # comparison. Never apply this convention to imported instrument bounds.
        if not self.limits or self.text.count(SLOT) != len(self.limits):
            return None
        numbers = re.findall(_NUMBER, result)
        if len(numbers) < len(self.limits):
            return None
        filled = self.text
        for value in numbers[:len(self.limits)]:
            filled = filled.replace(SLOT, value, 1)
        if _result_key(filled) != _result_key(result):
            return None
        if self.interval and Decimal(numbers[0]) > Decimal(numbers[1]):
            return 'Pending'
        if self.limits[0].unit == '%' and Decimal(numbers[0]) > 100:
            return 'Pending'
        return 'Pass' if all(rule.satisfies(Decimal(value)) for rule, value in zip(self.limits, numbers)) else 'Fail'


@dataclass(frozen=True)
class _TemperaturePair:
    ratings: tuple[tuple[str, Limit], ...]

    @property
    def text(self):
        return '; '.join(f'ΔT ≤ {SLOT} °C @ {current} A' for current, _ in self.ratings)

    def evaluate(self, result):
        readings = {}
        for part in re.split(r'[;；\n]+', result):
            match = thermal_expression(part.strip(), result=True)
            if not match or not match[3] or match[1] in ('>', '≥') or Decimal(match[3]) in readings:
                return 'Pending'
            readings[Decimal(match[3])] = Decimal(match[2])
        if readings.keys() != {Decimal(current) for current, _ in self.ratings}:
            return 'Pending'
        return 'Pass' if all(limit.satisfies(readings[Decimal(current)]) for current, limit in self.ratings) else 'Fail'


def _result_key(text):
    text = measurement_text(text).replace('>=', '≥').replace('<=', '≤')
    if re.match(r'^(?:[Δ∆]T|T-rise)(?=[<≤])', text, re.I):
        text = re.sub(r'^(?:[Δ∆]T|T-rise)', 'ΔT', text, flags=re.I)
        text = re.sub(r'\s*@\s*', '@', text)
    if '°' in text:
        # Ignore the table number only in the comparison. Keep the test current.
        text = re.sub(r'(?<=[CA])\s*[,;.]?\s*(?:Details see )?Table[ -]?\d+$', '', text, flags=re.I)
    text = re.sub(r'\s*~\s*', '~', text)
    return re.sub(r'\s*[,;]\s*(?=Un-mating\b|ΔR|No )', '; ', text)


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
        if re.fullmatch(r'MΩ\s*\(GΩ\)', text):
            return [_Format(f'{SLOT} MΩ'), _Format(f'{SLOT} GΩ')]
        if re.fullmatch(r'initially and (?:1,?000\s*megohms|500M\s*ohms) after environmental exposure', text, re.I):
            return [_Format(f'{SLOT} MΩ')]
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
    if test.casefold() == 'floater displacement force (side force)' and (pair := _SIDE_FORCE.fullmatch(text)):
        low = _limit('≥' if pair[2] == '≤' else '>', pair[1], 'N')
        high = _limit(pair[3], pair[4], 'N')
        return _interval(f'{SLOT} N ~ {SLOT} N', low, high)
    if test.casefold() == 'contact retention':
        text = re.sub(r'(?i)^male contacts of board side:\s*', '', text)
    directions = force_directions(test)
    if len(directions) == 2:
        if pair := _PAIRED.fullmatch(text):
            checks = (_limit(pair[2], pair[3], 'N'), _limit(pair[4], pair[5], 'N'))
            label = ' Force' if pair['suffix'] else ''
            return [_Format(f'Mating{label} ≤ {SLOT} N; Un-mating{label} ≥ {SLOT} N', checks)]
        if re.fullmatch(r'N|Mating Force N\s*(?:;\s*)?Un[- ]?mating Force N', text, re.I):
            return [_Format(f'Mating Force {SLOT} N; Un-mating Force {SLOT} N')]
        return []
    if test.casefold() == 'contact retention force':
        if re.fullmatch(r'Header N\s*;\s*Rec\.? N', text, re.I):
            return [_Format(f'Header {SLOT} N; Rec. {SLOT} N')]
        if text == 'N':
            return [_Format(f'{SLOT} N')]
    single = re.fullmatch(rf'([≤≥<>])({_NUMBER})N( per beam)?', text)
    if single:
        symbol = '≤' if single[1] in ('<', '≤') else '≥'
        return [_Format(f'{symbol} {SLOT} N{single[3] or ""}', (_limit(single[1], single[2], 'N'),))]
    return []


def _interval(template, low, high):
    if low.value >= high.value:
        return []
    return [_Format(template, (low, high), interval=True)]


def _other_measurements(name, text):
    if change_test(name):
        # An exposure can specify the measured change instead of a visual result.
        if change := re.fullmatch(rf'(?i:maximum change):\s*({_NUMBER})mΩ', text):
            return [_Format(f'Maximum Change: {SLOT} mΩ', (_limit('≤', change[1], 'mΩ'),))]
        if re.fullmatch(rf'[Δ∆]R[≤<]{_NUMBER}mΩ', text):
            return _contact(text)
    if name == 'pth diameter' and (limits := _DIAMETER.fullmatch(text)):
        return _interval(f'PTH: ø{SLOT} mm ~ ø{SLOT} mm',
                         _limit('≥', limits[1], 'mm'), _limit('≤', limits[2], 'mm'))
    if label := _SOLDER.get(name):
        match = re.fullmatch(rf'([≥>])({_NUMBER})%\s*{label}', text, re.I)
        if match and Decimal(match[2]) <= 100:
            return [_Format(f'≥ {SLOT}% {label}', (_limit(match[1], match[2], '%'),))]
    return []


def thermal_expression(text, *, result=False):
    """Use the same comparator, reading and optional current in the menu and verdict."""
    text = re.sub(r'(?<=\d)[oO](?=C\b)', '°', text or '')
    if result:
        return _THERMAL_RESULT.fullmatch(_result_key(text))
    return _THERMAL.fullmatch(measurement_text(text).replace('<=', '≤').replace('>=', '≥'))


def stated_current(step):
    specified = re.fullmatch(
        rf'(?i:Method 2[,; ]+(?:\d+\s*[x×]\s*\d+\s*AWG wires:\s*)?)?({_NUMBER})A(?: DC)?',
        measurement_text(step.get('condition')))
    return specified[1] if specified else None


def _thermal(step):
    if CURRENT_RATING.fullmatch(step['test'].strip()):
        if pair := _two_current_ratings(step):
            return [] if _rating_conditions_issue(step, pair) else [pair]
        if measurement_text(step['requirement']).casefold() in ('t-rise', '∆t', 'δt'):
            current = stated_current(step)
            suffix = f' @ {current} A' if current else ''
            return [_Format(f'ΔT ≤ {SLOT} °C{suffix}')]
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


def _two_current_ratings(step):
    if not CURRENT_RATING.fullmatch(step.get('test', '').strip()) or step.get('metrics') or step.get('execution_issue'):
        return None
    criteria = measurement_text(step.get('requirement')).replace('<=', '≤')
    pair = _TWO_RATINGS.fullmatch(criteria)
    if not pair:
        return None
    limits = [thermal_expression(part) for part in pair.groups()]
    return _TemperaturePair(tuple((limit[3], _limit(limit[1], limit[2], '°C')) for limit in limits))


def _rating_conditions_issue(step, pair):
    currents = {Decimal(current) for current, _ in pair.ratings}
    supplied = {Decimal(value) for value in re.findall(rf'(?<![\d.])({_NUMBER})\s*A\b', step.get('condition', ''))}
    if len(currents) != 2 or min(currents) <= 0 or (supplied and supplied != currents):
        return 'Check the current levels in Requirement and Condition.'
    return ''


def two_current_check(step, result):
    if pair := _two_current_ratings(step):
        if issue := _rating_conditions_issue(step, pair):
            return 'Pending', issue
        verdict = pair.evaluate(result)
        return verdict, 'Enter one temperature rise for each specified current.' if verdict == 'Pending' else ''
    return None, ''


def _contact(text):
    limit = _CONTACT.fullmatch(text)
    if not limit:
        return []
    label = {'initial': 'Initial ', 'final': 'Final ', 'after test': 'After test ',
             'cr': 'CR ', '': ''}.get((limit[1] or '').lower(), 'ΔR ')
    if limit[5] and (label != 'Initial ' or limit[4] != 'mΩ'):
        return []
    checks = (_limit(limit[2], limit[3], limit[4]),)
    if limit[5]:
        checks += (_limit(limit[5], limit[6], 'mΩ'),)
    change = f'; ΔR ≤ {SLOT} mΩ' if limit[5] else ''
    return [_Format(f'{label}≤ {SLOT} {limit[4]}{change}', checks)]


def _contact_formats(step, text):
    if step.get('metrics') == ['llcr']:
        text = re.sub(r'(?i)^llcr(?=[≤<])', '', text)
    description = step.get('description', '')
    phase = _CONTACT_PHASE.match(description)
    phase = phase[1].casefold() if phase else ''
    followup = phase in ('after', 'final')
    delta = bool(_DELTA_DESCRIPTION.search(description))
    if text in ('≤mΩ', '<mΩ') or re.fullmatch(r'initially and 20\s*milliohm final', text, re.I):
        # A step labelled ΔR can use the change format, but a final absolute
        # value in the legacy sentence cannot supply a ΔR limit.
        label = 'ΔR ' if delta else 'Initial ' if phase == 'initial' else 'Final ' if phase == 'final' else ''
        return [_Format(f'{label}≤ {SLOT} mΩ')]
    if phase == 'after' and _FINAL_CLAUSE.search(text):
        return []
    explicit = _CONTACT_PHASE.match(text)
    if explicit and ((explicit[1].casefold() == 'initial' and followup)
                     or (explicit[1].casefold() != 'initial' and phase == 'initial')):
        # An explicit pair in the same confirmed requirement can still select the follow-up.
        if not (followup and ';' in text):
            return []
    exact = _contact(text)
    if exact and not (followup and explicit and explicit[1].casefold() == 'initial'):
        if ((delta and ('ΔR' not in exact[0].text or len(exact[0].limits) > 1))
                or (phase == 'initial' and exact[0].text.startswith('ΔR '))):
            exact = []
        else:
            pattern = exact[0]
            if phase in ('initial', 'final') and pattern.text.startswith('≤') and pattern.limits[0].unit == 'mΩ':
                return [_Format(f'{phase.title()} {pattern.text}', pattern.limits), pattern]
            return exact
    if len(re.findall(r'[<≤]', text)) != 1 and not (phase or delta):
        # A complete step override can contain both criteria. A generic LLCR
        # description cannot choose which one the operator is reporting.
        return []
    stage = int(followup or delta)
    specified = llcr_limit(step.get('requirement', ''), stage)
    if not specified:
        return []
    op, value, clause = specified
    change = llcr_quantity(clause, 0) == 'delta'
    clause_phase = _CONTACT_PHASE.match(clause)
    if value < 0 or (delta and not change) or (phase == 'initial' and change):
        return []
    label = 'ΔR ' if change else f'{clause_phase[1].title()} ' if clause_phase else ''
    return [_Format(f'{label}≤ {SLOT} mΩ', (Limit(op, value, 'mΩ'),))]


def _voltage_drop(step):
    if step.get('execution_issue') or step.get('qualitative'):
        return None
    if rule := voltage_drop_rule(step):
        op, value, current = rule
        return Limit(op, value, 'mV'), current
    return None


def voltage_drop_comment(step, result):
    rule = _voltage_drop(step)
    if not rule:
        return None
    limit, current = rule
    text = measurement_text(result).replace('<=', '≤')
    reading = re.fullmatch(rf'(?:≤|<|=)?({_NUMBER})mV\s*(?:@|at\s+)\s*({_NUMBER})A(?:\s*DC)?'
                           r'(?:\s*[,;]?\s*(?i:(?:Details see )?Table[ -]\d+))?', text)
    if not reading or Decimal(reading[2]) != Decimal(current):
        return 'Pending'
    return 'Pass' if limit.satisfies(Decimal(reading[1])) else 'Fail'


def _formats(step):
    """Keep a short allowlist. Unclear, compound or incompatible criteria get no default."""
    if step.get('execution_issue') or step.get('qualitative'):
        return []
    text = measurement_text(step.get('requirement')).replace('>=', '≥').replace('<=', '≤')
    test = step.get('test', '').strip()
    metrics = set(step.get('metrics', ()))
    if check := _voltage_drop(step):
        limit, current = check
        return [_Format(f'≤ {SLOT} mV @ {current} A', (limit,))]
    if metrics == {'ir'}:
        return _insulation(text)
    if metrics == {'dwv'}:
        return _dielectric(text)
    if metrics == {'ir', 'dwv'}:
        ir, sep, dwv = text.partition(';')
        if sep:
            first = _insulation(ir.strip())
            second = _dielectric(re.sub(r'^(?i:dwv)\s*:?\s*', '', dwv.strip()))
            return [_Format(a.text + '; ' + b.text, a.limits + b.limits if a.limits and b.limits else ())
                    for a in first for b in second]
        return []
    if metrics and metrics <= {'llcr', 'cr'}:
        return _contact_formats(step, text)
    name = ' '.join(normalize('NFKC', test).casefold().split())
    if metrics == {'force'} or not metrics and (re.search(r'\bforce\b|插拔力|拔出力|保持力', test, re.I)
            or name in ('connector latch retention', 'contact retention')):
        return _force(test, text)
    if not metrics and (TEMPERATURE_RISE.search(test) or CURRENT_RATING.fullmatch(test) or test == '温升'):
        return _thermal(step)
    return [] if metrics else _other_measurements(name, text)


def result_templates(step):
    return [item.text for item in _formats(step)]


def measured_comment(step, result):
    if not result.strip():
        return None
    if outcome := voltage_drop_comment(step, result):
        return outcome
    if outcome := two_current_check(step, result)[0]:
        return outcome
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
    return bool((_EMPTY_READING.search(result) or _EMPTY_QUALIFIED_READING.search(result)) and result_templates(step))
