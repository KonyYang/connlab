"""Overlay only in the disposable working draft. Never infer an engineering decision."""
from collections import Counter
from hashlib import sha256

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict

from .delivery_scope import step_key
from .worksheet_adoption import Comparison, _active, _cells, _compatible, _key
from .worksheet_drafts import _target
from .worksheet_publish import compose


def pending_edits(plan, drafts, edits, basis):
    saved = {step_key(r): r for r in drafts}
    pending = {}
    for edit in edits:
        _target(plan, edit)
        key = step_key(edit)
        if (key in pending or saved.get(key, {}).get('version', 0) != edit['version']
                or edit['basis'] != basis):
            raise Conflict('Worksheet or Word changed. Check the current step and preview again.')
        pending[key] = edit
    return pending


def _draft_pair(step, saved, pending):
    if pending is not None:
        return _cells(pending), 'Unconfirmed'
    if saved:
        if _active(saved):
            return _cells(saved), ''
        if saved.get('revocation'):
            return _cells(saved), 'Withdrawn'
        if any(_cells(saved)) or saved.get('decision'):
            return _cells(saved), 'Unconfirmed'
        if saved.get('removed_from') or saved.get('observation'):
            return None, ''
    if step.get('normal_result') and step['qualitative'] and not step.get('execution_issue'):
        return (step['normal_result'], 'Pass'), 'Suggestion · unconfirmed'
    return None, ''


def working_rows(ws, state, plan, data, result, pending, info):
    """Retain manual/specialist content and re-use B1's exact match and readback."""
    comparison = Comparison(ws, state, plan, data, sha256(data).hexdigest())
    drafts = {step_key(r): r for r in comparison.rows(result['rows'])}
    blocked = {step_key(r) for r in result['blocked']}
    targets, labels = [], Counter()
    for group in plan['groups']:
        for row in group['rows']:
            key = group['id'], row['row_id'], row['token']
            saved, edit = drafts.get(key, {}), pending.get(key)
            entry = comparison.cache[comparison.basis].get(_key(group, row))
            if key in blocked or row.get('metrics') or saved.get('measurement_id'):
                continue
            if not _compatible(row, entry) or saved.get('word_state') == 'conflict':
                labels['protected or unmatched'] += 1
                continue
            original = entry[2]
            if edit and original != (edit['base_result'], edit['base_comment']):
                raise Conflict('The original Word cells changed. Check this step and preview again.')
            if saved.get('word_state') == 'written' and not edit:
                continue
            receipt = comparison.records.get(key)
            owned = (receipt and not receipt.get('verified_manual') and
                     receipt['matrix_id'] == plan['matrix_id'] and _cells(receipt) == original)
            if any(original) and not owned:
                labels['manual original retained'] += 1
                continue
            pair, mark = _draft_pair(row, saved, edit)
            if pair is None:
                continue
            text, comment = pair
            if mark:
                labels[mark] += 1
                comment = f'{comment} [{mark}]'.strip()
            targets.append(dict(group_id=key[0], row_id=key[1], step_token=key[2],
                                version=saved.get('version', 0), result=text, comment=comment,
                                base_result=original[0], base_comment=original[1]))
    if labels:
        info['warnings'].append('Chapter 6 · ' + ', '.join(f'{n} {k}' for k, n in labels.items()))
    if not targets:
        return data, []
    try:
        content, _ = compose(ws, state, plan, targets, data=data)
        return content, targets
    except ValueError as exc:
        # A legacy table may be readable but contain protected runs. Do not
        # bypass the writer with a less strict or positional fallback.
        info['warnings'].append(f'Chapter 6 · Original cells retained. {exc}')
        return data, []
