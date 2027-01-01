"""One authorized worksheet command, one shared review, one set of immutable versions."""
from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from backend.domain.results_worksheet import check_normal_observation
from . import retest_evidence
from .delivery_scope import STEP_KEYS, step_key
from .results_worksheet import read_word_source
from .worksheet_drafts import (
    WorksheetLocked, _check_original, current_decision, _digest, draft_baseline, preserve_withdrawal, record_body, same_body_edit, _target,
    _validate, _values, check_legacy_action, ordinary_history_keys, reviewed_scope,
)
from .worksheet_eligibility import SuggestionCheck, execution_issue
from .worksheet_undo import remember_accept, undo_accept


def _check_scope(service, project_id, command):
    rows = command['rows']
    undo = command['action'] == 'undo'
    if undo != bool(command.get('undo_batch_id')) or command.get('undo_batch_id') == command['batch_id']:
        raise ValueError('Use a fresh Undo request for one original confirmation batch.')
    if command.get('group_accept') and command['action'] != 'accept':
        raise ValueError('Group selection is for normal confirmations only.')
    if (undo or command.get('group_accept')) and len({item['group_id'] for item in rows}) != 1:
        raise Conflict('Select a single group.')
    if command['action'] == 'revoke' and len(rows) != 1:
        raise ValueError('Withdraw one decision at a time.')
    matrix_ids = {item['matrix_id'] for item in rows}
    if len(matrix_ids) != 1:
        raise Conflict('Review a single Matrix revision at a time.')
    if (len(set(map(step_key, rows))) != len(rows)
            or len({item['request_id'] for item in rows}) != len(rows)):
        raise ValueError('Each step and request must appear only once.')
    plan = service._plan(project_id, rows[0]['matrix_id'])
    if reason := service._protection(project_id):
        raise WorksheetLocked(reason)
    if service._review_token(plan) != command['review_token']:
        raise Conflict('Project or Matrix changed. Reload the worksheet before continuing.')
    return plan


def _source(service, plan, command):
    if command['action'] == 'save':
        return None, None  # Typing must never parse Word.
    word, state, _ = read_word_source(service.authoring, service.reader, plan['project_id'],
                                      plan['matrix_id'], confirming=True)
    if not word['basis'] or any(item['basis'] != word['basis'] for item in command['rows']):
        raise Conflict('The original Word changed. Recheck the worksheet before continuing.')
    if command['action'] not in {'accept', 'undo'}:
        return word, None
    output_id = state.outputs[-1].get('output_id') if state.outputs else None
    return word, _digest([command['review_token'], state.revision, output_id,
                          word['status'], word['file_name'], word['basis']])


def _normal_values(action, item, previous, row, batch_id):
    values = _values(item)
    if issue := row.get('execution_issue'):
        raise ValueError(issue)
    check_normal_observation(row, values)
    if (values['base_result'].strip() or values['base_comment'].strip()) and not (
            action == 'confirm' and previous and previous.get('body_written')
            and not previous.get('body_basis_review') and not previous.get('body_manual')):
        raise ValueError('Original Word content is protected.')
    if action == 'suggest':
        if values['result'] != row['normal_result'] or values['comment'] != 'Pass':
            raise ValueError('Review this step separately. Only the planned normal wording is eligible.')
        if previous and (previous['decision'] or previous.get('revocation') or previous['basis'] != item['basis']
                         or 'clear' in previous.get('body_fields', {}).values()
                         or previous.get('observation_mode') == 'separate'
                         or any(previous[k] for k in ('result', 'comment', 'observation', 'base_result', 'base_comment'))):
            raise ValueError('This step already has content or a different Word baseline.')
        return dict(values, suggestion_id=batch_id)
    if (not previous or not previous.get('suggestion_id') or previous['decision']
            or _values(previous) != values):
        raise ValueError('Only an unchanged, unconfirmed suggestion can be used.')
    if action == 'remove':
        return dict(values, result='', comment='', observation='', removed_from=previous['suggestion_id'])
    return dict(values, suggested_in=previous['suggestion_id'])


def _accept(item, previous, row, individual, managed):
    if issue := row.get('execution_issue'):
        raise ValueError(issue)
    values = _values(item)
    check_normal_observation(row, values)
    original = (item['base_result'], item['base_comment'])
    withdrawn = previous and previous.get('revocation')
    if withdrawn and not individual:
        raise Conflict('This result was withdrawn. Confirm it individually.')
    managed_original = any(original) and managed.get(step_key(item)) == original
    verify_text = (managed_original and previous and not withdrawn and
                   original == (item['result'], item['comment']) == (previous['result'], previous['comment']))
    if any(original) and not (verify_text or (withdrawn and individual and managed_original)):
        raise Conflict('Original Word content is protected. Check this result separately.')
    if previous:
        # Older drafts did not record a link. Equal wording is not consent to replace a separate fact.
        if not individual and 'clear' in previous.get('body_fields', {}).values():
            raise Conflict('An entry was explicitly cleared. Review this step individually.')
        if previous['observation'] and previous.get('observation_mode') != 'result':
            raise Conflict('Review the independent observation or explicitly save it linked to Result first.')
        if previous['decision'] or previous.get('measurement_id'):
            raise Conflict('Check the existing decision or measurement separately.')
        if not verify_text and (previous['base_result'], previous['base_comment']) != original:
            raise Conflict('The original Word values changed. Check this step separately.')
        for key in ('result', 'comment', 'observation'):
            if previous[key] and previous[key] != values[key]:
                raise Conflict('Keep the existing observation and report text. Review this step individually.')
        if previous.get('suggestion_id'):
            values['suggested_in'] = previous['suggestion_id']
    return values


def _revoke(item, previous, row, signer, timestamp, receipt):
    if (not previous or previous.get('measurement_id')
            or not current_decision(previous, row, set())['decision']):
        raise Conflict('No current observation to withdraw. Review the saved result.')
    values = _values(item)
    if any(previous.get(key) != values.get(key)
           for key in ('result', 'comment', 'observation', 'observation_mode')):
        raise Conflict('Withdraw the existing decision before changing the observation or report text.')
    # Carry only the verified display renumbering into the withdrawn draft.
    # Preserve both the original signed version and any independent observation.
    if receipt:
        from .worksheet_adoption import _cells, _signature
        if (receipt['signature'] == _signature(previous)
                and receipt['matrix_id'] == item['matrix_id']
                and _cells(receipt) == (item['base_result'], item['base_comment'])):
            values['result'], values['comment'] = _cells(receipt)
            if values.get('observation_mode') == 'result':
                values['observation'] = values['result']
    if 'body_fields' in previous:
        # Withdrawing an observation does not abandon the author's unsaved wording.
        values['body_fields'] = previous['body_fields']
    values['revocation'] = dict(confirmed_by=signer, confirmed_at=timestamp, version=previous['version'])
    return values


def _row_change(item, current, *, action, batch_id, plan, group, row, word, linked, signer, timestamp,
                individual, managed, suggestions):
    request_id, digest, previous = current
    if previous and previous.get('execution_details'):
        raise Conflict('Edit the execution details individually. The batch was not applied.')
    version = previous['version'] if previous else 0
    if action == 'save' and request_id == item['request_id']:
        if digest != _digest(item):
            raise Conflict('A different edit used this request. Check the latest draft.')
        return current_decision(previous, row, linked), False
    if item['expected_version'] != version:
        raise Conflict('A different version was saved. Compare the latest draft.')
    decision = None
    if action == 'save':
        values = _values(item)
        suggestions.record_edit(values, item, previous)
        if same_body_edit(previous, values):
            return current_decision(previous, row, linked), False
        preserve_withdrawal(values, previous)
    else:
        _check_original(plan, group, row, word, item, normal=action != 'revoke')
        if step_key(item) in linked:
            raise Conflict('Review the professional evidence for this step.')
        if action == 'accept':
            values = _accept(item, previous, row, individual, managed)
        elif action == 'revoke':
            values = _revoke(item, previous, row, signer, timestamp, managed.get(step_key(item)))
        else:
            values = _normal_values(action, item, previous, row, batch_id)
        if action in {'accept', 'confirm'}:
            values['reviewed_scope'] = reviewed_scope(row)
            decision = dict(outcome='pass', confirmed_by=signer, confirmed_at=timestamp)
            _validate({**values, **decision}, row)
    if action in {'save', 'suggest', 'accept', 'confirm'}:
        record_body(values, previous)
    return dict(values, version=version + 1, batch_id=batch_id, decision=decision), True


def save_batch(service, project_id, command):
    plan = _check_scope(service, project_id, command)
    action, batch_id = command['action'], command['batch_id']
    matrix_id = plan['matrix_id']
    store = service.store
    current = store.latest(project_id, matrix_id)
    history = store.batch_records(project_id, batch_id)
    digest = _digest(command)
    # Bind review retries to the exact authorized scope, including skipped rows.
    # A previously skipped step must never silently join a replay.
    if history and action != 'save' and set(history.values()) != {digest}:
        raise Conflict('This batch identifier was used for a different scope. Review the selection again.')
    if history and action == 'save':
        requested = {item['request_id']: _digest(item) for item in command['rows']}
        if any(requested.get(key) != value for key, value in history.items()):
            raise Conflict('This save request changed. Check the latest draft.')
    word, context = _source(service, plan, command)
    linked = store.associated_steps(project_id, matrix_id)
    protected = set() if history else ordinary_history_keys(
        service, plan, (current[step_key(item)][2] for item in command['rows'] if step_key(item) in current))
    signing = action in {'accept', 'revoke', 'confirm', 'undo'}
    signer = service._leader(command.get('confirmed_by')) if signing and not history else None
    if action == 'undo':
        for item in command['rows']:
            check_legacy_action(protected, step_key(item))
        return undo_accept(store, command, plan, current, word, context, linked, signer,
                           service.authoring._now(), history, digest)
    individual = len(command['rows']) == 1 and not command.get('group_accept')
    managed = {}
    if action == 'revoke' and not history and command['rows'][0]['basis'] != 'none':
        from .worksheet_adoption import receipts
        managed = receipts(service.authoring.repository.get(project_id))
    if action == 'accept' and not history:
        if any(item['base_result'] or item['base_comment'] for item in command['rows']):
            from .worksheet_adoption import managed_cells
            managed = managed_cells(service, project_id, matrix_id)
    timestamp = service.authoring._now()
    changes, accepted, skipped = [], [], []
    testing = command.get('testing')
    merge_token = None
    if action == 'save' and not history and any(r.get('merge_token') for r in command['rows']):
        merge_token = service.merge_token(project_id, matrix_id, command['review_token'])
    if testing and action not in ('suggest', 'accept', 'confirm'):
        raise ValueError('Check execution only for a normal suggestion or confirmation.')
    baseline = draft_baseline(service, plan)
    limits = retest_evidence.boundaries(store, project_id, matrix_id)
    suggestions = SuggestionCheck(service, plan, limits, linked=linked, review_token=command['review_token'])
    for item in command['rows']:
        key, request_id = step_key(item), item['request_id']
        prior = current.get(key, (None, None, None))
        try:
            check_legacy_action(protected, key)
            group, row = _target(plan, item)
            if action in ('save', 'confirm'):
                prior = prior[0], prior[1], baseline(prior[2], item)
            prior = prior[0], prior[1], retest_evidence.observation(prior[2], limits)
            if history:
                # An unchanged manual row contributes no INSERT to a mixed save.
                unchanged = (action == 'save' and prior[2] and prior[2]['version'] == item['expected_version']
                             and _values(prior[2]) == _values(item))
                if not unchanged and (request_id != prior[0] or request_id not in history):
                    raise Conflict('This step was skipped or has a newer version. Review it separately.')
                saved, changed = current_decision(prior[2], row, linked), False
            else:
                if item.get('merge_token'):
                    service.check_merge(item, merge_token)
                if action in ('accept', 'confirm', 'suggest'):
                    if key in limits:
                        raise Conflict('Check and confirm this retested step individually.')
                    if testing:
                        snapshot = suggestions.progress[0]
                        if (testing['revision'] != snapshot['revision']
                                or testing['management_revision'] != snapshot['management_revision']
                                or testing['scopes'].get(key[0]) != snapshot['scopes'].get(key[0])):
                            raise Conflict('Testing changed. Check the current group before accepting results.')
                    if issue := row.get('execution_issue'):
                        raise Conflict(issue)
                    if issue := execution_issue(suggestions.progress[1].get(key), require_tested=bool(testing)):
                        raise Conflict(issue)
                    if (prior[2] and (prior[2].get('quick_fill') or prior[2].get('fill_scope'))
                            and (issue := suggestions.issue(prior[2]))):
                        raise Conflict(issue)
                # An automatic group action must respect even a blank independent observation.
                if command.get('group_accept') and prior[2] and prior[2].get('observation_mode') == 'separate':
                    raise Conflict('Review the independent observation separately.')
                saved, changed = _row_change(item, prior, action=action, batch_id=batch_id, plan=plan,
                                             group=group, row=row, word=word, linked=linked,
                                             signer=signer, timestamp=timestamp,
                                             individual=individual, managed=managed, suggestions=suggestions)
                if testing and changed:
                    saved['fill_scope'] = suggestions.scope(item)
                    saved['fill_revision'] = testing['revision']
                if action == 'accept':
                    remember_accept(saved, prior[2], context)
        except (Conflict, ValueError) as exc:
            skipped.append({**dict(zip(STEP_KEYS, key)), 'reason': str(exc)})
            continue
        accepted.append(saved)
        if changed:
            changes.append((saved, request_id, _digest(item) if action == 'save' else digest))
    if changes:
        store.append_many(project_id, matrix_id, changes, timestamp)
    return dict(batch_id=batch_id, rows=accepted, skipped=skipped)
