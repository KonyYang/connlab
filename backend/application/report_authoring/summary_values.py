"""Compare explicit plan values without interpreting an engineer's wording."""
from decimal import Decimal
import re

from backend.domain.results_worksheet import measurement_text
from backend.modules.test_plan.standard_method_version_parser import matrix_method_codes
from .methods import SAMPLE_QUANTITY, sequence_item_key


def same_sequence_value(item, current, proposed):
    quantity = sequence_item_key(item) == SAMPLE_QUANTITY

    def value(text):
        text = measurement_text(text)
        if quantity:
            count = re.fullmatch(r'(\d+(?:\.0+)?)(?:pcs?)?', text, re.I)
            return Decimal(count[1]) if count else text
        # Parenthesized footnotes are not part of a numeric step number.
        text = re.sub(r'(?<=\d)\s*\([a-zA-Z]\)', '', text)
        return re.sub(r'\s*([,;])\s*', ',', text)

    return value(current) == value(proposed)


_QUANTITY = re.compile(
    r'([<>]=?|=)?([+-]?\d+(?:\.\d+)?)'
    r'(°\s*[CF]|[µμumkMG]?(?:Ω|[AV](?:\s*(?i:AC|DC))?|W|N|Hz|s|m)\b|'
    r'(?i:h(?:rs?|ours?)?|min(?:ute)?s?|sec(?:ond)?s?)\b|%|×)?')


def _unit(text):
    unit = text.replace(' ', '')
    if re.fullmatch('h(?:rs?|ours?)?', unit, re.I):
        return 'h'
    if unit.lower().startswith('min'):
        return 'min'
    if unit.lower().startswith('sec'):
        return 's'
    return re.sub(r'(?i:ac|dc)$', lambda m: m[0].upper(), unit)


def plan_numbers(text):
    """Keep signs, comparators and units. No comparison of method names or prose."""
    text = measurement_text(text).replace('≤', '<=').replace('≥', '>=')
    return [(op, Decimal(value), _unit(unit)) for op, value, unit in _QUANTITY.findall(text)]


def method_value_conflict(column, authored, planned):
    if column == 1:
        # Existing free-form wording may not name a standard at all.
        left, right = matrix_method_codes(authored), matrix_method_codes(planned)
        return bool(left and right and left != right)
    return column in (2, 3) and plan_numbers(authored) != plan_numbers(planned)
