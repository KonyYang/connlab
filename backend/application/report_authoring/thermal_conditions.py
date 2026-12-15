"""Identify current-specific measurements and preconditioned incoming samples."""
from dataclasses import dataclass
from decimal import Decimal
import re

from .delivery_scope import step_key


TEMPERATURE_RISE = re.compile(r'\bt(?:emp(?:erature)?)?[- ]?rise\b', re.I)
CURRENT_RATING = re.compile(r'\s*current\s+rating\s*', re.I)


@dataclass(frozen=True)
class Rating:
    current: Decimal
    samples: int
    limit: Decimal
    inclusive: bool


def rating_for(row, rules, *, compliance=False):
    """Check a fixed current against its ΔT limit without inferring Method 2 for numeric drafts."""
    if not CURRENT_RATING.fullmatch(row.get('test_item', '')):
        return None
    rule = (rules or {}).get(step_key(row), ())
    if len(rule) != 4:
        return None
    condition, requirement, quantity, method = (str(value or '').strip() for value in rule)
    specified = re.fullmatch(r'Method\s*2(?:\s*[,，;:]\s*|\s+)(\d+(?:\.\d+)?)\s*A(?:\s*DC)?', condition, re.I)
    if compliance and not specified:
        specified = re.fullmatch(r'(\d+(?:\.\d+)?)\s*A(?:\s*DC)?', condition, re.I)
    limit = re.fullmatch(r'(?:[Δ∆]\s*T|temperature rise)\s*(<=|≤|<)\s*(\d+(?:\.\d+)?)\s*(?:℃|[°⁰]\s*C)',
                         requirement, re.I)
    if (not re.fullmatch(r'EIA[- ]*364[- ]*70D', method, re.I)
            or not specified or not limit or not re.fullmatch(r'\d{1,5}', quantity)):
        return None
    current = Decimal(specified[1])
    if current > 0 and int(quantity) > 0:
        return Rating(current, int(quantity), Decimal(limit[2]), limit[1] != '<')
    return None


def thermal_rows(rows, rules):
    return [row for row in rows if TEMPERATURE_RISE.search(row.get('test_item', '')) or rating_for(row, rules)]


def received_treatment(state, record, result):
    """Check the explicit receipt declaration against the actual channel-to-sample mapping."""
    if not record.get('preconditioning_origin'):
        return False
    samples = result.get('data', {}).get('sample_ids', [])
    ids = record.get('sample_ids', [])
    if (record.get('preconditioning_origin') != 'received' or record.get('kind') != 'measurement'
            or record.get('received_samples_confirmed') is not True
            or not record.get('preconditioning', '').strip() or not record.get('locator', '').strip()
            or not any(s.source_id == record.get('source_id') and s.role in {'original', 'evidence'}
                       for s in state.sources)
            or record.get('result_id') != result['result_id'] or result.get('kind') != 'temperature'
            or not samples or not isinstance(ids, list) or len(ids) != len(set(ids))
            or len(samples) != len(ids) or set(samples) != set(ids) or any(not s.strip() for s in ids)):
        raise ValueError('Confirm the received sample IDs and preconditioning against the project record '
                         'and selected temperature result.')
    return True
