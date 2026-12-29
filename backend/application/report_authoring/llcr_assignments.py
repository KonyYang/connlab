"""Identify saved, step-specific resistance assignments that predate each retest request."""
from collections import defaultdict
from datetime import datetime

from backend.domain.group_management import digest
from backend.domain.resistance_review import IDENTITY_CONFLICTS
from .delivery_scope import STEP_KEYS, step_key


def _instant(value):
    try:
        stamp = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return stamp if stamp.tzinfo else None


def requests(events):
    # Management validates continuity of the group and the complete token
    # before carrying an open request into a later Matrix revision.
    return {step['retest_id']: (event['matrix_id'], (event['group_id'], step['row_id'], step['step_token']),
                                _instant(event['recorded_at']))
            for event in events if event['action'] == 'request' for step in event['steps']}


def cutoffs(event, requested):
    return {(event['group_id'], step['row_id'], step['step_token']): requested[step['retest_id']]
            for step in event['steps'] if step['retest_id'] in requested}


def _saved_mapping(row, matrix, metric):
    # submit persists edited rows only. Neither a suggested target in the read
    # model nor an uncommitted preview is evidence of a saved allocation.
    if (row.get('metric') != metric or row['status'] != 'review' or row.get('excluded')
            or row.get('needs_mapping_reason') or not all(row.get(k) for k in STEP_KEYS)
            or any(issue in IDENTITY_CONFLICTS for issue in row.get('issues', ()))):
        return False
    target = row.get('target_id')
    return (target and target == row.get('claim_id') == digest([matrix, step_key(row)])
            and target in row.get('choices', ()) and row.get('target_hash')
            and row.get('source_id') and row.get('source_fingerprint') and row.get('source_sha256'))


def saved_blocks(store, project, matrix, reviews, windows, *, metric="llcr"):
    """Match immutable review commands, not the latest mapping of a file."""
    pending = defaultdict(dict)
    by_target = {(version, old): (key, cutoff) for key, (version, old, cutoff) in windows.items()
                 if cutoff and old[2] == key[2]}
    if not by_target:
        return pending
    other = {version for version, _ in by_target if version != matrix}
    commands = reviews
    if other:
        commands = [*reviews, *store.reviews_for_matrices(project, other)]
    for command in commands:
        if command.get('action') not in ('review', 'confirm'):
            continue
        saved = _instant(command.get('saved_at'))
        version = command['matrix_id']
        for row in command['rows']:
            if not saved or not _saved_mapping(row, version, metric):
                continue
            match = by_target.get((version, step_key(row)))
            if match and saved < match[1]:
                pending[row['id']][match[0]] = row
    return pending


def matches(row, source, block, *, metric="llcr"):
    return (row['source_id'] == source['id'] and row['source_sha256'] == source['sha256']
            and block['metric'] == metric and block['stage'] == row.get('stage')
            and block['sheet_name'] == row.get('sheet_name') and block['anchor'] == row.get('anchor')
            and row['source_fingerprint'] == digest(block))
