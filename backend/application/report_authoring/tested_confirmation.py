"""Review a single retained temperature source or completed retest in one transaction."""
from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from backend.shared.operation_diagnostics import stage

from . import retest_evidence
from .delivery_scope import STEP_KEYS, step_key
from .quick_temperature import is_temperature, validate_temperature
from .step_execution import _read
from .worksheet_basis import confirmation_issue
from .worksheet_drafts import (
    WorksheetLocked, _check_original, _digest, _target, _validate, _values,
    current_decision, draft_baseline, record_body, reviewed_scope,
)
from .worksheet_eligibility import SuggestionCheck, execution_issue


def _selection(command):
    rows = command['rows']
    if command['mode'] != 'row' or len(rows) != 1:
        raise ValueError('Review a single measurement or completed retest.')
    if any(row['matrix_id'] != command['matrix_id'] or row['group_id'] != command['group_id'] for row in rows):
        raise Conflict('Check the selected group and Matrix.')
    if (len(set(map(step_key, rows))) != len(rows)
            or len({command['request_id'], *(row['request_id'] for row in rows)}) != len(rows) + 1):
        raise ValueError('Each step and request must appear only once.')


def _prior(check, item, previous, row, reviewed, temperature_basis):
    if item['expected_version'] != (previous['version'] if previous else 0):
        raise Conflict('A different edit was saved. Compare the latest draft.')
    limit = check.limits.get(step_key(item))
    if (reviewed and limit and (previous or {}).get('retest_review') and previous['version'] <= limit['version']
            and not previous.get('execution_details') and not previous.get('measurement_id')):
        # This is a new observation after an actual completed retest. Its original
        # Word cells were checked above; never require overwriting the prior signed result first.
        return
    # The reviewed text may differ from the old Word cells after a new retest.
    # Use only the exact transcription already autosaved for that round.
    saved_retest = (reviewed and limit and previous and previous['version'] > limit['version']
                    and (not previous.get('decision') or previous.get('retest_completion') == limit['completion']))
    for field in ('result', 'comment'):
        original = item['base_' + field]
        if original and original != item[field] and not (
                (check.internal or saved_retest) and previous and previous[field] == item[field]):
            raise Conflict('Save the current edit before confirming this step.')
    if previous is None:
        return
    if previous.get('execution_details'):
        raise Conflict('Review each execution detail individually.')
    if ((previous.get('revocation') and not reviewed) or previous.get('measurement_id')
            or previous.get('word_state') == 'conflict'
            or ('clear' in previous.get('body_fields', {}).values() and not reviewed)
            or previous['basis'] != item['basis']
            or any(previous[name] != item[name] for name in ('base_result', 'base_comment'))
            or any(previous[name] and previous[name] != item[name] for name in ('result', 'comment'))):
        raise Conflict('Keep the existing input. Review the step individually.')
    if (previous.get('quick_fill') or previous.get('fill_scope')) and (issue := check.issue(previous)):
        raise Conflict(issue)
    if previous['decision']:
        if temperature_basis and temperature_basis != previous.get('temperature_basis'):
            if previous.get('reviewed_scope') != reviewed_scope(row):
                raise Conflict('Check the changed temperature conditions before confirming.')
            return
        if (not temperature_basis and previous.get('retest_completion')
                != check.limits.get(step_key(item), {}).get('completion')):
            return
        checked = bool(temperature_basis)
        current = current_decision(previous, row, check.linked, temperature_checked=checked)
        if (not current['decision'] or current['decision']['outcome'] not in ('pass', 'fail', 'not_applicable')
                or item.get('outcome', current['decision']['outcome']) != current['decision']['outcome']
                or any(previous[name] != item[name] for name in ('result', 'comment'))):
            raise Conflict('Review the existing decision and evidence individually.')
        return previous
    if not reviewed and (previous.get('observation_mode') == 'separate'
                         or previous['observation'] and previous.get('observation_mode') != 'result'):
        raise Conflict('Check the independent observation individually.')


def _outcome(item, reviewed):
    comment = item['comment'].strip().casefold().rstrip('.。')
    outcome = item.get('outcome')
    if comment in ('pending', 'pending*') or not comment:
        raise Conflict('Decision pending. Record testing separately or complete this step.')
    if comment in ('n/a', 'not applicable') or outcome == 'not_applicable':
        if (comment not in ('n/a', 'not applicable') or outcome != 'not_applicable' or not reviewed
                or item.get('observation_mode') != 'separate'
                or item['observation'].strip().casefold() in ('n/a', 'not applicable')):
            raise Conflict('Check the reason before excluding this step.')
        return outcome
    if comment in ('fail', 'failed'):
        if outcome != 'fail':
            raise Conflict('Check the reported failure and observation.')
    elif comment == 'pass':
        # Older clients submit only the approved normal Pass pair.
        if outcome and outcome != 'pass':
            raise Conflict('Check Comment against the selected decision.')
        return 'pass'
    elif not reviewed or not outcome:
        raise Conflict('Check the actual observation and choose a decision for this Comment.')
    return outcome


def _observation(check, item, decision, temperature_basis):
    values = _values(item)
    if temperature_basis:
        if decision['outcome'] != 'pass':
            raise Conflict('Check the actual temperature and current measurement source.')
        values['temperature_basis'] = temperature_basis
        return values
    if step_key(item) in check.linked:
        raise Conflict('Review the professional evidence for this step.')
    values['reviewed_individually'] = True
    return values


def _approved(check, item, previous, attribution, command):
    key = step_key(item)
    if item.get('merge_token'):
        raise Conflict('Check the merged result before confirming it.')
    reviewed = item.get('reviewed') is True and command['mode'] == 'row'
    if item.get('reviewed') and not reviewed:
        raise Conflict('Review this step individually.')
    if key in check.limits and not reviewed:
        raise Conflict('Review this retested step individually.')
    group, row = _target(check.plan, item)
    if not is_temperature(row) and not (key in check.limits and row['qualitative'] and not row.get('metrics')):
        raise Conflict('Record this result in Chapter 6 and use Done. A professional review requires a linked temperature measurement or a completed retest.')
    if is_temperature(row) and not item.get('source_token'):
        raise Conflict('Select the verified source for this temperature reading.')
    if item.get('source_token') and not is_temperature(row):
        raise Conflict('Check which step this temperature reading belongs to.')
    progress = check.progress[1].get(key)
    excluded = (previous or {}).get('decision') or {}
    if (issue := execution_issue(progress, require_tested=False)) and not (
            excluded.get('outcome') == 'not_applicable' and progress and progress['restriction'] == 'not_applicable'):
        raise Conflict(issue)
    if issue := confirmation_issue(check.ws, check.plan, group, row, check.word):
        raise Conflict(issue)
    if check.internal and item['basis'] != check.word['basis']:
        item = check.comparison.reviewed_cells(item, previous)
    _check_original(check.plan, group, row, check.word, item, normal=True, internal=check.internal)
    baseline = draft_baseline(check.ws, check.plan, confirming_internal=check.internal)
    previous = retest_evidence.observation(baseline(previous, item), check.limits)
    temperature_basis = validate_temperature(check.ws, check.plan, group, row, item) if is_temperature(row) else None
    if retained := _prior(check, item, previous, row, reviewed, temperature_basis):
        return retained, False
    decision = dict(attribution, outcome=_outcome(item, reviewed))
    values = _observation(check, item, decision, temperature_basis)
    if not values.get('temperature_basis'):
        _validate({**values, **decision}, row)
    record_body(values, previous)
    if check.internal:
        values['internal_confirmation'] = True
    if decision['outcome'] != 'not_applicable':
        values.update(tested_confirmation=True, confirmation_scope=check.scope(item))
    if key in check.limits:
        values['retest_completion'] = check.limits[key]['completion']
    return dict(values, batch_id=command['request_id'], decision=decision,
                version=item['expected_version'] + 1, reviewed_scope=reviewed_scope(row)), True


def _execution(command, changes, signer, now, journal_revision):
    event = {name: command[name] for name in ('request_id', 'matrix_id', 'group_id', 'revision')}
    event.update({name: command['rows'][0][name] for name in ('row_id', 'step_token')})
    return dict(command=dict(event, action='test', revision=journal_revision), changes=changes, actor=signer, saved_at=now)


def _review(service, command, check, saved, digest):
    request_id = command['request_id']
    current, _, history = check.progress
    if current['read_only']:
        raise WorksheetLocked(current['read_only'])
    if saved and set(saved.values()) != {digest}:
        raise Conflict('This confirmation request changed. Review the original selection.')
    recorded = service.store.progress_request_exists(check.ids[0], request_id)
    if recorded:
        prior = history[-1] if history else None
        expected = _execution(command, [], command['confirmed_by'].strip(), None, len(history) - 1)
        if not prior or prior['command'] != expected['command'] or prior['actor'] != expected['actor']:
            raise Conflict('This execution request was already used. Reload the worksheet.')
    # Excluding one step changes the denominator and therefore the scope in
    # the original receipt. A bound replay cannot append a second decision.
    replay_exclusion = saved and command['mode'] == 'row' and command['rows'][0].get('outcome') == 'not_applicable'
    if (current['revision'] != command['revision'] + int(recorded)
            or command['management_revision'] != current['management_revision']
            or (command['scope'] != current['scopes'].get(command['group_id']) and not replay_exclusion)
            or command['review_token'] != check.review_token):
        raise Conflict('Testing, project or Matrix changed. Review the current group.')
    return service._leader(command['confirmed_by']), recorded


def review_professional(service, project_id, command):
    matrix_id, request_id = command['matrix_id'], command['request_id']
    store = service.store
    with stage('check_confirmation_scope'):
        _selection(command)
        plan = service._plan(project_id, matrix_id)
        limits = retest_evidence.boundaries(store, project_id, matrix_id)
        check = SuggestionCheck(service, plan, limits)
        snapshot, events, project = _read(service, project_id, matrix_id)
        check.progress = snapshot, {step_key(r): r for r in snapshot['rows']}, events
        item, = command['rows']
        key = step_key(item)
        latest, _, previous = store.current(project_id, matrix_id, key)
        saved = store.batch_records(project_id, request_id)
        digest = _digest(command)
        signer, recorded = _review(service, command, check, saved, digest)
    with stage('check_confirmation_basis'):
        now = service.authoring._now()
        attribution = dict(confirmed_by=signer, confirmed_at=now)
        identity = dict(zip(STEP_KEYS, key))
        replay = item['request_id'] in saved
        if replay:
            if latest != item['request_id']:
                raise Conflict('This confirmation was superseded. Reload the latest result.')
            item = dict(item, expected_version=previous['version'])
        try:
            row, changed = _approved(check, item, previous, attribution, command)
        except (ValueError, Conflict) as exc:
            if replay or recorded:
                raise Conflict('The reviewed evidence changed. Reload the current worksheet.') from exc
            return dict(snapshot, request_id=request_id, changed=0, confirmed=[], skipped=[dict(identity, reason=str(exc))])
        before = check.progress[1][key]['state']
        marks_tested = row['decision']['outcome'] != 'not_applicable' and before != 'tested'
        if (saved or recorded) and (changed or marks_tested):
            raise Conflict('The reviewed evidence changed. Reload the current worksheet.')
    with stage('append_confirmation'):
        if changed:
            store.append(project_id, matrix_id, row, item['request_id'], digest, now)
            if row['decision']['outcome'] == 'not_applicable':
                snapshot, _, _ = _read(service, project_id, matrix_id)
        if marks_tested:
            event = _execution(command, [dict(identity, before=before, after='tested')], signer, now, len(events))
            snapshot = dict(project([*events, event]), read_only=None)
            store.append_progress(project_id, event)
    return dict(snapshot, request_id=request_id, changed=int(marks_tested), confirmed=[row], skipped=[])
