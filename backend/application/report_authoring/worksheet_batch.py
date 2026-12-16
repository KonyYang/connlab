"""One authorized worksheet command, one shared review, one set of immutable versions."""
from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from .delivery_scope import STEP_KEYS, step_key
from .results_worksheet import worksheet_word
from .worksheet_drafts import (
    WorksheetLocked, _check_original, _current_decision, _digest, _target, _validate, _values,
)


def _check_scope(service, project_id, command):
    rows = command['rows']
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
        return None  # Typing must never parse Word.
    word = worksheet_word(service.authoring, service.reader, plan['project_id'], plan['matrix_id'], confirming=True)
    if not word['basis'] or any(item['basis'] != word['basis'] for item in command['rows']):
        raise Conflict('The original Word changed. Recheck the worksheet before continuing.')
    return word


def _normal_values(action, item, previous, row, batch_id):
    values = _values(item)
    if issue := row.get('execution_issue'):
        raise ValueError(issue)
    wording = row.get('normal_result')
    if (not wording or values['result'] != wording or values['observation'] != wording
            or values.get('observation_mode') != 'result' or values['comment'] != 'Pass'):
        raise ValueError('Review this step separately. Only the planned normal wording is eligible.')
    if values['base_result'].strip() or values['base_comment'].strip():
        raise ValueError('Original Word content is protected.')
    if action == 'suggest':
        if previous and (previous['decision'] or previous['basis'] != item['basis']
                         or any(previous[k] for k in ('result', 'comment', 'observation', 'base_result', 'base_comment'))):
            raise ValueError('This step already has content or a different Word baseline.')
        return dict(values, suggestion_id=batch_id)
    if (not previous or not previous.get('suggestion_id') or previous['decision']
            or _values(previous) != values):
        raise ValueError('Only an unchanged, unconfirmed suggestion can be used.')
    if action == 'remove':
        return dict(values, result='', comment='', observation='', removed_from=previous['suggestion_id'])
    return dict(values, suggested_in=previous['suggestion_id'])


def _row_change(item, current, *, action, batch_id, plan, group, row, word, linked, signer, timestamp):
    request_id, digest, previous = current
    version = previous['version'] if previous else 0
    if action == 'save' and request_id == item['request_id']:
        if digest != _digest(item):
            raise Conflict('A different edit used this request. Check the latest draft.')
        return _current_decision(previous, row, linked), False
    if item['expected_version'] != version:
        raise Conflict('A different version was saved. Compare the latest draft.')
    decision = None
    if action == 'save':
        values = _values(item)
        if previous and _values(previous) == values:
            return _current_decision(previous, row, linked), False
    else:
        _check_original(plan, group, row, word, item, normal=True)
        if step_key(item) in linked:
            raise Conflict('Review the professional evidence for this step.')
        values = _normal_values(action, item, previous, row, batch_id)
        if action == 'confirm':
            values['reviewed_scope'] = {key: row.get(key, '') for key in
                                        ('category', 'phase', 'samples', 'sample_note', 'condition', 'requirement')}
            decision = dict(outcome='pass', confirmed_by=signer, confirmed_at=timestamp)
            _validate({**values, **decision}, row)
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
    word = _source(service, plan, command)
    linked = store.associated_steps(project_id, matrix_id)
    signer = service._leader(command.get('confirmed_by')) if action == 'confirm' and not history else None
    timestamp = service.authoring._now()
    changes, accepted, skipped = [], [], []
    for item in command['rows']:
        key, request_id = step_key(item), item['request_id']
        prior = current.get(key, (None, None, None))
        try:
            group, row = _target(plan, item)
            if history:
                # An unchanged manual row contributes no INSERT to a mixed save.
                unchanged = (action == 'save' and prior[2] and prior[2]['version'] == item['expected_version']
                             and _values(prior[2]) == _values(item))
                if not unchanged and (request_id != prior[0] or request_id not in history):
                    raise Conflict('This step was skipped or has a newer version. Review it separately.')
                saved, changed = _current_decision(prior[2], row, linked), False
            else:
                saved, changed = _row_change(item, prior, action=action, batch_id=batch_id, plan=plan,
                                             group=group, row=row, word=word, linked=linked,
                                             signer=signer, timestamp=timestamp)
        except (Conflict, ValueError) as exc:
            skipped.append({**dict(zip(STEP_KEYS, key)), 'reason': str(exc)})
            continue
        accepted.append(saved)
        if changed:
            changes.append((saved, request_id, _digest(item) if action == 'save' else digest))
    if changes:
        store.append_many(project_id, matrix_id, changes, timestamp)
    return dict(batch_id=batch_id, rows=accepted, skipped=skipped)
