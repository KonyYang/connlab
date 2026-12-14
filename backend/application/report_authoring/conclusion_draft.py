"""Draft scoped conclusions from applied measurements or the current project report."""
from collections import defaultdict
import re

from backend.domain.force_semantics import force_directions, force_verdict
from .delivery_scope import step_key

DRAFT = 'DRAFT — Conclusions will be completed after testing and review.'


def _outcome(row):
    ids = set(row.get('applied_result_ids', ()))
    applied = [item for item in row.get('evidence', ()) if item['result_id'] in ids and item['status'] == 'applied']
    if (row['status'] not in {'ready', 'not_applicable'} or not ids
            or ids != {item['result_id'] for item in applied}
            or any(item.get('resolution') == 'keep_word' for item in row.get('word_differences', ()))):
        return 'pending'
    outcomes = {item['outcome'] for item in applied}
    if not outcomes <= {'pass', 'fail', 'not_applicable'}:
        return 'pending'
    required = force_directions(row.get('test_item', ''))
    if len(required) > 1:
        if (row['status'] == 'not_applicable' and len(applied) == 1
                and applied[0].get('component') == 'external_reference' and outcomes == {'not_applicable'}):
            return 'not_applicable'
        directions = {item.get('component'): item['outcome'] for item in applied}
        if len(applied) != len(required) or directions.keys() != required:
            return 'pending'
        verdict = force_verdict(required, directions)
        return 'not_applicable' if verdict == 'N/A' else verdict.lower()
    if 'fail' in outcomes:
        return 'fail'
    return 'pass' if 'pass' in outcomes else 'not_applicable'


def _lacks_result_record(row):
    return row['status'] == 'missing' and not any(row.get(field) for field in (
        'result_ids', 'usable_result_ids', 'applied_result_ids', 'evidence', 'word_differences',
    ))


def step_locations(groups):
    locations = []
    for group, tokens in groups.items():
        label = group if group.lower().startswith('group ') else 'Group ' + group
        locations.append(f"{label} / " + ', '.join('Step ' + token for token in tokens))
    return '; '.join(locations)


_OUTCOME_PHRASES = {
    'pass': 'met the requirements',
    'fail': 'did not meet the requirements',
    'not_applicable': 'were assessed as not applicable',
    'ongoing': 'are marked On-going',
    'pending': 'are awaiting confirmed results',
}


def check_cited_outcomes(text, rows, outcomes):
    """Only interpret the step lists in ConnLab's own exception and Interim sentences."""
    text = ' '.join(text.split())
    if 'the following steps ' not in text.casefold():
        return
    if all(_lacks_result_record(row) for row in rows):
        # An existing Word-only report has a separate source-and-note review.
        return
    for outcome, phrase in _OUTCOME_PHRASES.items():
        prefix = f'The following steps {phrase}: '
        for match in re.finditer(re.escape(prefix) + r'(Group .+?)(?:\.(?=\s|$)|$)', text, re.I):
            groups = defaultdict(list)
            for row, verdict in zip(rows, outcomes):
                if verdict == outcome:
                    groups[row['group_label']].append(row['step_token'])
            if match[1].casefold() != ' '.join(step_locations(groups).split()).casefold():
                raise ValueError('The cited steps differ from their current results. Review the selected scope.')


def conclusion_draft(rows, scope, *, read_word_outcomes=None, warnings=None):
    selected = {step_key(step) for step in scope}
    included = [row for row in rows if step_key(row) in selected]
    if not selected or len(selected) != len(scope) or len(included) != len(scope) or {step_key(row) for row in included} != selected:
        raise ValueError('Choose distinct steps from the current Matrix for the conclusion.')
    missing = {step_key(row) for row in included if _lacks_result_record(row)}
    word_outcomes = read_word_outcomes(rows) if missing and read_word_outcomes else {}
    groups = defaultdict(lambda: defaultdict(list))
    for row in included:
        key = step_key(row)
        outcome = word_outcomes.get(key, 'pending') if key in missing else _outcome(row)
        if warnings is not None and outcome == 'pending' and key in missing and read_word_outcomes:
            group = row['group_label']
            label = group if group.lower().startswith('group ') else 'Group ' + group
            check = ('both force readings, their limits and the verdict' if len(force_directions(row['test_item'])) > 1
                     else 'the observation and verdict')
            warnings.append(f"Review Chapter 6 in Word for {label} / Step {row['step_token']}. "
                            f"Confirm {check} before using the conclusion.")
        groups[outcome][row['group_label']].append(row['step_token'])
    sentences = []
    for outcome, phrase in _OUTCOME_PHRASES.items():
        if outcome not in groups:
            continue
        sentences.append(f"The following steps {phrase}: " + step_locations(groups[outcome]) + '.')
    return ' '.join(sentences)
