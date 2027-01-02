"""Verify an ordinary observation against its immutable revision before editing the current result."""
from backend.domain.report_authoring import ReportAuthoringConflict as Conflict

from .current_results import supports_ordinary_entry
from .delivery_scope import STEP_KEYS, step_key
from .internal_state import blank_result_grid, is_internal
from .live import bound, latest
from .results_worksheet import saved_worksheet_content
from .worksheet_adoption import Comparison, _cells, _compatible, _key, _signature, matches_table, saved_row_index
from .worksheet_drafts import _digest, _target, reviewed_scope


def _history(ws, plan, row):
    return ws.store.worksheet_revision(plan['project_id'], plan['matrix_id'], step_key(row),
                                       row.get('historical_version', row['version']))


def ordinary_confirmation(row):
    """These receipts describe earlier observations. Measurement and retest reviews own their own evidence."""
    return bool(row and (row.get('decision') or {}).get('outcome') in ('pass', 'fail', 'pending')
                and not any(row.get(k) for k in ('temperature_basis', 'measurement_id', 'retest_completion')))


def _ordinary(record, step):
    return (ordinary_confirmation(record)
            and record.get('reviewed_scope') == reviewed_scope(step)
            and not any(record.get(field) for field in (
                'measurement_id', 'temperature_basis', 'revocation', 'retest_review', 'prior_execution',
                'execution_details', 'excluded_from_execution', 'historical_version')))


def _empty_original(signed, entry):
    return bool(entry and not any(entry[2]) and not (signed.get('base_result') or signed.get('base_comment')))


def verified_history(comparison, row, *, fresh_entry=False):
    """A matching result alone is insufficient. Check both the last decision and the Word receipt."""
    from .detail_parents import detail_blocker, retained_workspace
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
    else:
        # An explicit fresh edit may use the verified empty retained row. Opening
        # the editor alone cannot adopt a prior confirmation without its receipt.
        has_current_entry = row.get('historical_version') and row.get('current_execution')
        blank_grid = blank_result_grid(state) or ((fresh_entry or has_current_entry) and retained_workspace(state))
        if not blank_grid or not _empty_original(signed, entry) or key in comparison.text:
            raise Conflict(prefix + 'Check the source of the original result in History.')
    if row.get('historical_version'):
        if (not row.get('current_execution') or row.get('decision') or row.get('detail_origin') != origin
                or signed['version'] >= row['version']):
            raise Conflict(prefix + 'Check the original worksheet revision and its report source.')
    elif signed.get('decision') != row.get('decision') or _cells(signed) != _cells(row):
        raise Conflict(prefix + 'Reload the original observation and compare it with the current result.')
    return signed, origin


def historical_decision(signed):
    summary = dict(signed['decision'], version=signed['version'], result=signed['result'], comment=signed['comment'],
                   reviewed_scope=signed.get('reviewed_scope', {}))
    if signed.get('observation') and signed['observation'] != signed['result']:
        summary['observation'] = signed['observation']
    return summary


def _current_row(row, signed, basis, values, origin=None):
    if row.get('historical_version'):
        return dict(row, historical_decision=historical_decision(signed), basis=basis,
                    base_result=values[0], base_comment=values[1])
    result = {k: row[k] for k in (*STEP_KEYS, 'result', 'comment', 'version')}
    result.update(current_execution=True, decision=None, observation=row['result'], observation_mode='result',
                  historical_decision=historical_decision(signed), basis=basis,
                  base_result=values[0], base_comment=values[1], auto_comment=True,
                  body_fields={k: 'set' for k in ('result', 'comment') if row[k]})
    if origin:
        result['detail_origin'] = origin
    return result


def editor_row(comparison, row, *, fresh_entry=False):
    signed, origin = verified_history(comparison, row, fresh_entry=fresh_entry)
    group, step = _target(comparison.plan, row)
    values = comparison.cache[comparison.basis][_key(group, step)][2]
    return _current_row(row, signed, comparison.basis, values, origin)


def history_for_display(result):
    # A receipt can be shown even when no Word is bound or the original cannot be edited.
    for row in result['rows']:
        if ordinary_confirmation(row):
            if 'historical_decision' not in row:
                row['historical_decision'] = historical_decision(row)
            row['decision'] = None
    return result


def with_history(ws, plan, saved):
    if not saved.get('historical_version'):
        return saved
    signed = _history(ws, plan, saved)
    if not signed or not signed.get('decision'):
        raise Conflict('Review the original signed observation in History.')
    return dict(saved, historical_decision=historical_decision(signed))


def ordinary_edit(ws, plan, previous, *, read=None, split=False):
    """Use the same physical row, retest and professional-source guards for text and detail edits."""
    from .detail_parents import detail_blocker, detail_comparison
    from .execution_details import _protect
    from .step_execution import read_execution
    project = plan['project_id']
    state = ws.authoring.repository.get(project)
    from .first_report import preparing
    first_draft = preparing(state) and not any(state.live.get(k) for k in ('replacement', 'selected_legacy', 'relative_path'))
    standalone = ((not state.outputs or first_draft) and previous.get('basis') == 'none'
                  and not previous.get('base_result') and not previous.get('base_comment'))
    external = bound(state) and not is_internal(state)
    if not split and (standalone or external):
        group, step = _target(plan, previous)
        signed = _history(ws, plan, previous)
        if (not _ordinary(signed, step) or not supports_ordinary_entry(step) or step.get('metrics') or
                ws.store.protected_detail_source(project, plan['matrix_id'], step_key(previous), ordinary_history=True)):
            raise Conflict(f"Step {step['token']} · Check the original worksheet scope and evidence.")
        basis, values = 'none', ('', '')
        if external:
            from .results_worksheet import _source
            # Only the worksheet text is editable. A Word receipt still owns its original cells.
            live = state.live or {}
            if (live.get('imported_issued') or live.get('revision_branch') or (state.delivery or {}).get('formal_release')
                    or any(h.get('issued') for h in live.get('history', ()))):
                raise Conflict(detail_blocker(state))
            status, _, data, _ = _source(ws.authoring, state)
            if status != 'current':
                raise Conflict('Synchronize the saved report and compare the original result before editing.')
            basis = latest(state).sha256
            comparison = Comparison(ws, state, plan, data, basis)
            location = _key(group, step)
            entry = comparison.cache[basis].get(location)
            if comparison.labels[location[0]] != 1 or not matches_table(step, entry):
                raise Conflict(f"Step {step['token']} · Check the original Chapter 6 row against the Matrix.")
            values = entry[2]
        row = _current_row(previous, signed, basis, values)
    else:
        if reason := detail_blocker(state):
            raise Conflict(reason)
        comparison = detail_comparison(ws, state, plan, previous, results_only=not split)
        row = editor_row(comparison, previous, fresh_entry=not split)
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
    from .detail_parents import retained_workspace
    from .result_templates import missing_reading
    from .worksheet_adoption import current_receipts
    key = step_key(change)
    draft = next((r for r in read.drafts if step_key(r) == key), None)
    if not ordinary_confirmation(draft):
        return []
    project = read.plan['project_id']
    state = ws.authoring.repository.get(project)
    if not (state.live or {}).get('internal'):
        return []
    group, step = _target(read.plan, draft)
    if not supports_ordinary_entry(step) or step.get('metrics'):
        return []
    receipts, text = current_receipts(state)
    if key not in receipts:
        if draft.get('basis') in ('none', None):
            return []
        if not blank_result_grid(state):
            if not retained_workspace(state) or key in text or not _ordinary(draft, step):
                return []
            entry = saved_row_index(saved_worksheet_content(state)).get(_key(group, step))
            # Done starts a new decision only against the current, empty report row.
            if not _empty_original(draft, entry) or not _compatible(step, entry):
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
