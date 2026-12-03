"""Match Word row locations across Matrix revisions without transferring result authority."""
import re


def word_step(group, token):
    label = re.sub(r"^group\s+", "", " ".join(group.split()), flags=re.I)
    return label.casefold(), " ".join(token.split()).casefold()


def invalidated_steps(evidence):
    return {word_step(item['group_label'], item['step_token'])
            for item in evidence.get('matrix_invalidated_steps', [])}


def invalidated_results(results, evidence):
    steps = invalidated_steps(evidence)
    if not steps:
        return set()
    return {item['result_id'] for item in results
            if word_step(item['target']['group_label'], item['target']['step_token']) in steps}


def retained_decisions(state, field):
    """A later replacement also cancels any prior permission to keep the old Word value."""
    retired = set()
    kept = []
    for output in reversed(state.outputs):
        evidence = output.get('evidence', {})
        for row in reversed(evidence.get(field, [])):
            if retired.isdisjoint(row.get('measurement_ids', [row['result_id']])):
                kept.append(row)
        retired.update(invalidated_results(state.results, evidence))
    return reversed(kept)
