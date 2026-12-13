"""Check explicit paired force statements in an original report, without inferring a verdict."""
from decimal import Decimal
import re
from unicodedata import normalize

from .force_semantics import force_directions, force_verdict


_FIELD = re.compile(
    r'(?:(?P<extreme>max(?:imum)?|min(?:imum)?)\.?\s+)?'
    r'(?P<label>un[\s-]*mating|withdraw(?:al)?|mating|insert(?:ion)?|unplug(?:ging)?|umf|mf)'
    r'(?:\s+force)?\s*:?\s*(?P<op>[<>]=?|[≤≥=])?\s*'
    r'(?P<number>\d+(?:\.\d+)?|\.\d+)\s*(?P<unit>kgf|n)\.?', re.I)


def _fields(lines):
    fields = {}
    raw = '\n'.join(lines)
    if any(c.isnumeric() and not c.isdecimal() for c in raw):
        return {}  # Compatibility normalization would flatten superscripts into digits.
    for clause in re.split(r'[;,/\n]|\band\b', normalize('NFKC', raw).replace('‐', '-')):
        if not clause.strip():
            continue
        field = _FIELD.fullmatch(clause.strip())
        if not field:
            return {}
        direction, = force_directions(field['label'])
        if direction in fields:
            return {}
        fields[direction] = field
    return fields


def _direction_outcome(reading, limit):
    if reading['unit'].lower() != limit['unit'].lower():
        return 'pending'
    bound = limit['op']
    if bound not in {'<', '≤', '<=', '>', '≥', '>='}:
        return 'pending'
    upper = bound in {'<', '≤', '<='}
    if any(f['extreme'] and f['extreme'].lower().startswith('max') != upper for f in (limit, reading)):
        return 'pending'
    op = reading['op']
    number, threshold = Decimal(reading['number']), Decimal(limit['number'])
    inside = number < threshold if upper else number > threshold
    at_limit = number == threshold
    strict = bound in {'<', '>'}
    if op in {None, '='}:
        return 'pass' if inside or (at_limit and not strict) else 'fail'
    # A bound only proves an outcome when the entire possible range supports it.
    if (op in {'<', '≤', '<='}) == upper:
        return 'pass' if inside or (at_limit and (not strict or op == bound)) else 'pending'
    if inside or (at_limit and not strict and op not in {'<', '>'}):
        return 'pending'
    return 'fail'


def observed_force_verdict(required, observations, requirements):
    readings, limits = _fields(observations), _fields(requirements)
    outcomes = {direction: _direction_outcome(readings[direction], limits[direction])
                for direction in required if direction in readings and direction in limits}
    return force_verdict(required, outcomes)
