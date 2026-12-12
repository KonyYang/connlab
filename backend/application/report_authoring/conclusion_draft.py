"""Propose scoped wording from reviewed measurements present in the working Word copy."""
from collections import defaultdict

from .delivery_scope import step_key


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
    if 'fail' in outcomes:
        return 'fail'
    return 'pass' if 'pass' in outcomes else 'not_applicable'


def conclusion_draft(rows, scope):
    selected = {step_key(step) for step in scope}
    included = [row for row in rows if step_key(row) in selected]
    if not selected or len(selected) != len(scope) or len(included) != len(scope) or {step_key(row) for row in included} != selected:
        raise ValueError('Choose distinct steps from the current Matrix for the conclusion.')
    groups = defaultdict(lambda: defaultdict(list))
    for row in included:
        groups[_outcome(row)][row['group_label']].append(row['step_token'])
    phrases = {'pass': 'met the requirements', 'fail': 'did not meet the requirements',
               'not_applicable': 'were assessed as not applicable', 'pending': 'are awaiting confirmed results'}
    sentences = []
    for outcome, phrase in phrases.items():
        if outcome not in groups:
            continue
        locations = []
        for group, tokens in groups[outcome].items():
            label = group if group.lower().startswith('group ') else 'Group ' + group
            locations.append(f"{label} / " + ', '.join('Step ' + token for token in tokens))
        sentences.append(f"The following steps {phrase}: " + '; '.join(locations) + '.')
    return ' '.join(sentences)
