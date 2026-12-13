"""Mechanical result identity and whole-step decisions shared by all report paths."""
import re


_WRONG_ORIENTATION = re.compile(r'\bmis[\W_]*mating\b|误插|防错插', re.I)
_WITHDRAW = re.compile(r'\b(?:un[\W_]*mating|withdraw(?:al)?|unplug(?:ging)?|umf)\b|拔出', re.I)
_INSERT = re.compile(r'\b(?:mating|insert(?:ion)?|mf)\b|插入', re.I)


def is_mis_mating(label: str) -> bool:
    return bool(_WRONG_ORIENTATION.search(label))


def force_directions(label: str) -> set[str]:
    """Remove complete compounds first, so their 'mating' token cannot match twice."""
    if is_mis_mating(label):
        return set()
    remainder, count = _WITHDRAW.subn(' ', label)
    directions = {'unmating'} if count else set()
    if _INSERT.search(remainder):
        directions.add('mating')
    return directions


def force_direction(result: dict) -> str:
    if result.get('kind') != 'mechanical':
        return ''
    data = result['data']
    direction = data.get('force_component') or data.get('test_type')
    return direction if direction in {'mating', 'unmating'} else ''


def force_issue(step: dict, result: dict, *, retained: bool = False) -> str:
    """Never reinterpret old unscoped measurements as a reviewed pair."""
    label = step.get('test_item', '')
    required = force_directions(label)
    if result.get('kind') not in {'mechanical', 'mechanical_qualitative'}:
        if result.get('kind') == 'external_reference' and result.get('outcome') == 'not_applicable':
            return ''
        if len(required) > 1:
            return 'A paired force step needs both mating and withdrawal measurements.'
        return ''
    direction = force_direction(result)
    if result['kind'] == 'mechanical' and is_mis_mating(label):
        return 'Mis-mating requires an inspection observation, not a force measurement.'
    if (required or direction) and direction not in required:
        return 'The selected force direction does not match this Matrix step.'
    if retained and len(required) > 1:
        data = result['data']
        if (data.get('force_component') or data.get('workbook_component')) != direction:
            return 'Review and re-import this earlier force result with both required directions.'
    return ''


def force_verdict(required: set[str], outcomes: dict[str, str]) -> str:
    if not required or not required.issubset(outcomes):
        return 'Pending'
    decisions = {outcomes[k] for k in required}
    if 'fail' in decisions:
        return 'Fail'
    if decisions == {'pass'}:
        return 'Pass'
    return 'N/A' if decisions == {'not_applicable'} else 'Pending'


def force_row_verdict(result: dict, selected: list[dict], *, include_peers: bool = True) -> str:
    """A sibling direction may come only from reviewed inputs or the current adoption ledger."""
    step = result['target']
    outcomes = dict(result.get('profile', {}).get('applied_force_outcomes', {})) if include_peers else {}
    seen = set()
    for item in selected:
        if item['target'] == step and (direction := force_direction(item)):
            if direction in seen:
                return 'Pending'
            seen.add(direction)
            outcomes[direction] = item['outcome']
    return force_verdict(force_directions(step['test_item']), outcomes)
