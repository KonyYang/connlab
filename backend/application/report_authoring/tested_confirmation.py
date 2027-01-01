"""Explicit, single-transaction execution and current-result confirmation.

Only successful targets enter the Tested event. A row already confirmed and
still current is retained without issuing a second signature or draft.
"""
from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from backend.domain.results_worksheet import check_normal_observation
from backend.shared.operation_diagnostics import stage

from . import retest_evidence
from .delivery_scope import STEP_KEYS, step_key
from .quick_temperature import current_temperature, is_temperature, validate_temperature
from .step_execution import _read
from .worksheet_basis import confirmation_issue, continuity
from .worksheet_drafts import (
    WorksheetLocked, _check_original, _digest, _target, _validate, _values,
    check_legacy_action, current_decision, draft_baseline, ordinary_history_keys, record_body, reviewed_scope,
)
from .worksheet_eligibility import SuggestionCheck, execution_issue


def _selection(command):
    rows = command['rows']
    if command['mode'] == 'row' and len(rows) != 1:
        raise ValueError('Confirm one step or select the group explicitly.')
    if any(row['matrix_id'] != command['matrix_id'] or row['group_id'] != command['group_id'] for row in rows):
        raise Conflict('Check the selected group and Matrix.')
    if (len(set(map(step_key, rows))) != len(rows)
            or len({command['request_id'], *(row['request_id'] for row in rows)}) != len(rows) + 1):
        raise ValueError('Each step and request must appear only once.')


def _prior(check, item, previous, group, row, reviewed):
    if item['expected_version'] != (previous['version'] if previous else 0):
        raise Conflict('A different edit was saved. Compare the latest draft.')
    # A saved edit to the current internal copy can be signed without comparing
    # old prose. A shortcut may not change existing values behind the user's back.
    for field in ('result', 'comment'):
        original = item['base_' + field]
        if original and original != item[field] and not (
                check.internal and previous and previous[field] == item[field]):
            raise Conflict('Save the current edit before confirming this step.')
    if previous is None:
        return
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
        if item.get('source_token') and previous.get('temperature_basis'):
            # Another confirmed reading may have arrived since the old
            # choice. Only a fresh explicit selection can bind this set.
            chosen = validate_temperature(check.ws, check.plan, group, row, item)
            if chosen != previous['temperature_basis']:
                if previous.get('reviewed_scope') != reviewed_scope(row):
                    raise Conflict('Check the changed temperature conditions before confirming.')
                return
            checked = True
        else:
            checked = current_temperature(check.ws, check.plan, group, row, previous)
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


def _observation(check, group, row, item, previous, mode, decision, reviewed):
    values = _values(item)
    if is_temperature(row):
        if decision['outcome'] != 'pass' or (check.internal and not item.get('source_token')):
            raise Conflict('Check the actual temperature and current measurement source.')
        values['temperature_basis'] = validate_temperature(check.ws, check.plan, group, row, item)
        return values
    if step_key(item) in check.linked:
        raise Conflict('Review the professional evidence for this step.')
    if reviewed:
        values['reviewed_individually'] = True
        return values
    if not previous and (item['base_result'] or item['base_comment']):
        prior, known = continuity(check.ws, check.plan, group, row, check.word)
        if (prior and prior['decision']['outcome'] == decision['outcome']
                and (prior['result'], prior['comment']) == (item['result'], item['comment'])):
            # Reuse only the verified historical observation, with attribution.
            # The new decision belongs to the current engineer and Matrix.
            values['continued_from'] = {key: prior[key] for key in ('matrix_id', *STEP_KEYS, 'version')}
            values['observation'] = prior['observation']
            values.pop('observation_mode', None)
            if prior.get('observation_mode'):
                values['observation_mode'] = prior['observation_mode']
            return values
        # A previous signature is never inferred from matching text. The
        # current engineer can explicitly accept a normal internal observation
        # only when the original group and row are verifiable.
        if mode == 'group' and (not check.internal or not known):
            raise Conflict('Check whether this observation applies to the current test.')
    if decision['outcome'] == 'fail':
        if values.get('observation_mode') != 'result' or values['observation'] != values['result']:
            raise Conflict('Check the actual failure observation for this step.')
        return values
    if previous and previous['result'] and not previous['comment'] and not previous.get('quick_fill'):
        raise Conflict('Review the manual result and enter Comment explicitly.')
    check_normal_observation(row, values)
    return values


def _approved(check, item, previous, attribution, command, baseline):
    key = step_key(item)
    if item.get('merge_token'):
        raise Conflict('Check the merged result before confirming it.')
    reviewed = item.get('reviewed') is True and command['mode'] == 'row'
    if item.get('reviewed') and not reviewed:
        raise Conflict('Review this step individually.')
    if key in check.limits and not reviewed:
        raise Conflict('Review this retested step individually.')
    group, row = _target(check.plan, item)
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
    previous = retest_evidence.observation(baseline(previous, item), check.limits)
    if retained := _prior(check, item, previous, group, row, reviewed):
        return retained, False
    decision = dict(attribution, outcome=_outcome(item, reviewed))
    values = _observation(check, group, row, item, previous, command['mode'], decision, reviewed)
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


def _execution(command, changes, signer, now):
    event = {name: command[name] for name in ('request_id', 'matrix_id', 'group_id', 'revision')}
    if command['mode'] == 'group':
        event['scope'] = command['scope']
    else:
        event.update({name: command['rows'][0][name] for name in ('row_id', 'step_token')})
    return dict(command=dict(event, action='test'), changes=changes, actor=signer, saved_at=now)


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
        expected = _execution(command, [], command['confirmed_by'].strip(), None)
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


def confirm_tested(service, project_id, command):
    matrix_id, request_id = command['matrix_id'], command['request_id']
    store = service.store
    with stage('check_confirmation_scope'):
        _selection(command)
        plan = service._plan(project_id, matrix_id)
        limits = retest_evidence.boundaries(store, project_id, matrix_id)
        check = SuggestionCheck(service, plan, limits)
        snapshot, events, project = _read(service, project_id, matrix_id)
        check.progress = snapshot, {step_key(r): r for r in snapshot['rows']}, events
        prior = store.latest(project_id, matrix_id)
        saved = store.batch_records(project_id, request_id)
        digest = _digest(command)
        signer, recorded = _review(service, command, check, saved, digest)
        protected = ordinary_history_keys(
            service, plan, (prior[step_key(item)][2] for item in command['rows']
                            if item['request_id'] not in saved and step_key(item) in prior))
    with stage('check_confirmation_basis'):
        baseline = draft_baseline(service, plan, confirming_internal=check.internal)
        now = service.authoring._now()
        attribution = dict(confirmed_by=signer, confirmed_at=now)
        confirmed, skipped, writes, changes = [], [], [], []
        for item in command['rows']:
            key = step_key(item)
            identity = dict(zip(STEP_KEYS, key))
            latest, _, previous = prior.get(key, (None, None, None))
            if item['request_id'] in saved:
                if latest != item['request_id']:
                    raise Conflict('This confirmation was superseded. Reload the latest result.')
                # A replay cannot claim a stale confirmation after a source
                # was replaced without changing the project-wide counters.
                matched, changed = _approved(check, dict(item, expected_version=previous['version']),
                                             previous, attribution, command, baseline)
                if changed:
                    raise Conflict('The current evidence changed. Check this step before confirming again.')
                confirmed.append(matched)
                continue
            try:
                check_legacy_action(protected, key)
                row, changed = _approved(check, item, previous, attribution, command, baseline)
                before = check.progress[1][key]['state']
                marks_tested = row['decision']['outcome'] != 'not_applicable' and before != 'tested'
                if (saved or recorded) and (changed or marks_tested):
                    raise Conflict('This step was skipped in the original confirmation.')
            except (ValueError, Conflict) as exc:
                skipped.append(dict(identity, reason=str(exc)))
                continue
            confirmed.append(row)
            if changed:
                writes.append((row, item['request_id'], digest))
            if marks_tested:
                changes.append(dict(identity, before=before, after='tested'))
    if recorded and not {step_key(c) for c in events[-1]['changes']} <= set(map(step_key, confirmed)):
        raise Conflict('The original results changed. Reload the current worksheet.')
    with stage('append_confirmation'):
        if writes:
            store.append_many(project_id, matrix_id, writes, now)
            if any(row['decision']['outcome'] == 'not_applicable' for row, _, _ in writes):
                snapshot, _, _ = _read(service, project_id, matrix_id)
        if changes:
            event = _execution(command, changes, signer, now)
            snapshot = dict(project([*events, event]), read_only=None)
            store.append_progress(project_id, event)
    return dict(snapshot, request_id=request_id, changed=len(changes), confirmed=confirmed, skipped=skipped)
