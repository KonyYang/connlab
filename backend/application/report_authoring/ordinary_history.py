"""Verify an ordinary observation against its immutable revision before editing the current result."""
from backend.domain.report_authoring import ReportAuthoringConflict as Conflict

from .current_results import supports_ordinary_entry
from .delivery_scope import STEP_KEYS, step_key
from .internal_state import blank_result_grid
from .worksheet_adoption import _cells, _compatible, _key, _signature
from .worksheet_drafts import _digest, _target, reviewed_scope


def _history(ws, plan, row):
    return ws.store.worksheet_revision(plan['project_id'], plan['matrix_id'], step_key(row),
                                       row.get('historical_version', row['version']))


def _ordinary(record, step):
    return (record and (record.get('decision') or {}).get('outcome') in ('pass', 'fail')
            and record.get('reviewed_scope') == reviewed_scope(step)
            and record.get('observation_mode') != 'separate'
            and record.get('observation') in ('', None, record.get('result'))
            and not any(record.get(field) for field in (
                'measurement_id', 'temperature_basis', 'revocation', 'retest_review', 'prior_execution',
                'execution_details', 'excluded_from_execution', 'historical_version')))


def verified_history(comparison, row):
    """A matching result alone is insufficient. Check both the last decision and the Word receipt."""
    from .detail_parents import detail_blocker
    plan, state, ws = comparison.plan, comparison.state, comparison.ws
    group, step = _target(plan, row)
    key, location = step_key(row), _key(group, step)
    entry = comparison.cache[comparison.basis].get(location)
    receipt = comparison.records.get(key)
    prefix = f"Group {group['label']} · Step {step['token']} · "
    live = state.live or {}
    if (detail_blocker(state) or live.get('imported_issued') or live.get('revision_branch')
            or (state.delivery or {}).get('formal_release') or any(h.get('issued') for h in live.get('history', ()))
            or not supports_ordinary_entry(step) or step.get('metrics') or step.get('execution_issue')
            or comparison.labels[location[0]] != 1 or not _compatible(step, entry)
            or any(entry[1].get(k) is None for k in ('method', 'condition', 'requirement', 'samples'))):
        raise Conflict(prefix + 'Check the internal report, test conditions and original evidence before editing.')
    signed = _history(ws, plan, row)
    if (not _ordinary(signed, step) or step_key(signed) != key
            or ws.store.protected_detail_source(plan['project_id'], plan['matrix_id'], key, ordinary_history=True)):
        raise Conflict(prefix + 'Review the original evidence, measurement or retest in Details.')
    origin = None
    if receipt:
        source = ws.store.worksheet_revision(plan['project_id'], plan['matrix_id'], key, receipt['version'])
        if not (_ordinary(source, step) and not receipt.get('measurement')
                and receipt['matrix_id'] == plan['matrix_id'] and receipt['label'] == location[0]
                and receipt['context'] == _digest(entry[:2]) and receipt['signature'] == _signature(source)
                and _cells(source) == _cells(signed) == _cells(receipt) == entry[2] and all(entry[2])
                and source['decision']['outcome'] == signed['decision']['outcome']):
            raise Conflict(prefix + 'Compare the signed observation with the original Chapter 6 result in History.')
        origin = _digest([state.base_source_id, receipt])
    elif (not blank_result_grid(state) or any(entry[2]) or key in comparison.text
          or signed.get('base_result') or signed.get('base_comment')):
        raise Conflict(prefix + 'Check the source of the original result in History.')
    if row.get('historical_version'):
        if (not row.get('current_execution') or row.get('decision') or row.get('detail_origin') != origin
                or signed['version'] >= row['version']):
            raise Conflict(prefix + 'Check the original worksheet revision and its report source.')
    elif signed.get('decision') != row.get('decision') or _cells(signed) != _cells(row):
        raise Conflict(prefix + 'Reload the original observation and compare it with the current result.')
    return signed, origin


def _summary(signed):
    return dict(signed['decision'], version=signed['version'], result=signed['result'], comment=signed['comment'])


def editor_row(comparison, row):
    signed, origin = verified_history(comparison, row)
    group, step = _target(comparison.plan, row)
    values = comparison.cache[comparison.basis][_key(group, step)][2]
    if row.get('historical_version'):
        return dict(row, historical_decision=_summary(signed), basis=comparison.basis,
                    base_result=values[0], base_comment=values[1])
    result = {k: row[k] for k in (*STEP_KEYS, 'result', 'comment', 'version')}
    result.update(current_execution=True, decision=None, observation=row['result'], observation_mode='result',
                  historical_decision=_summary(signed), basis=comparison.basis,
                  base_result=values[0], base_comment=values[1], auto_comment=True,
                  body_fields={k: 'set' for k in ('result', 'comment') if row[k]})
    if origin:
        result['detail_origin'] = origin
    return result


def with_history(ws, plan, saved):
    if not saved.get('historical_version'):
        return saved
    signed = _history(ws, plan, saved)
    if not signed or not signed.get('decision'):
        raise Conflict('Review the original signed observation in History.')
    return dict(saved, historical_decision=_summary(signed))


def ordinary_edit(ws, plan, previous, *, read=None, split=False):
    """Use the same physical row, retest and professional-source guards for text and detail edits."""
    from .detail_parents import detail_blocker, detail_comparison
    from .execution_details import _protect
    from .step_execution import read_execution
    project = plan['project_id']
    state = ws.authoring.repository.get(project)
    if reason := detail_blocker(state):
        raise Conflict(reason)
    comparison = detail_comparison(ws, state, plan, previous, results_only=not split)
    row = editor_row(comparison, previous)
    read = read or read_execution(ws, project, plan['matrix_id'])
    _protect(ws, ws.authoring.measurement_store, read, step_key(row), row, retained=True, ordinary_history=True)
    return row


def remember_history(saved, previous):
    history = (previous or {}).get('historical_decision')
    if history:
        saved['historical_version'] = history['version']
        if previous.get('detail_origin'):
            saved['detail_origin'] = previous['detail_origin']


def start_current_on_done(ws, read, change, request_id, now):
    """Done can acknowledge the observation but never sign a new verdict on the operator's behalf."""
    from .current_results import _request_id, result_conflict
    from .result_templates import missing_reading
    from .worksheet_adoption import current_receipts
    key = step_key(change)
    draft = next((r for r in read.drafts if step_key(r) == key), None)
    if not draft or not draft.get('decision') or draft.get('temperature_basis') or draft.get('measurement_id'):
        return []
    project = read.plan['project_id']
    state = ws.authoring.repository.get(project)
    if not (state.live or {}).get('internal'):
        return []
    if key not in current_receipts(state)[0] and not (
            blank_result_grid(state) and draft.get('basis') not in ('none', None)):
        return []
    _, step = _target(read.plan, draft)
    if not supports_ordinary_entry(step) or step.get('metrics'):
        return []
    original = ordinary_edit(ws, read.plan, draft, read=read)
    saved = dict(original, version=original['version'] + 1)
    if (not saved['result'].strip() or not saved['comment'].strip()
            or missing_reading(step, saved['result']) or result_conflict(step, saved)):
        saved['comment'] = 'Pending'
    remember_history(saved, original)
    history = saved.pop('historical_decision')
    ws.store.append(project, read.plan['matrix_id'], saved, _request_id(request_id, key), _digest(saved), now)
    return [dict(saved, historical_decision=history)]
