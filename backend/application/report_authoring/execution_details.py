"""Single-level execution rows, stored as one optimistic worksheet revision per parent."""
from uuid import UUID, uuid5

from backend.application.matrix_step_identity import binding, quantity_key
from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from . import retest_evidence
from .delivery_scope import STEP_KEYS, step_key
from .detail_outcomes import detail_complete, detail_summary, evaluate_detail, recheck_details
from .detail_parents import detail_origin, retained_workspace
from .measurement_summary import measurement_rows
from .resistance_targets import retained_dataset_steps
from .step_execution import read_execution
from .worksheet_drafts import WorksheetLocked, _digest, _target


def _has_data(detail):
    return any(detail.get(k) for k in (
        'result', 'comment', 'done', 'references', 'exclusion_reason', 'customer_exemption',
    ))


def _protect(ws, store, read, key, previous, *, retained, ordinary_history=False):
    fact = next(item for item in read.current['rows'] if step_key(item) == key)
    if fact.get('restriction') or fact.get('confirmation_issue'):
        raise Conflict(fact.get('confirmation_issue') or fact['blocked'])
    if (key in read.linked or not retained and (previous.get('base_result') or previous.get('base_comment'))
            or not previous.get('execution_details') and (
            previous.get('prior_execution') or key in retained_dataset_steps(ws, read.plan)
            or not ordinary_history and ws.store.protected_detail_source(read.plan['project_id'], read.plan['matrix_id'], key))
            or key in retest_evidence.completed_steps(read.management, read.plan['matrix_id'])
            or any(previous.get(k) for k in (
                'decision', 'measurement_id', 'temperature_basis', 'revocation', 'reviewed_scope',
                'body_written', 'excluded_from_execution', 'suggestion_id',
                'tested_confirmation', 'quick_fill',
            ))):
        raise Conflict(f'Step {key[2]} has a protected result, measurement or retest. Review the original entry.')
    drafts = {step_key(d): d for d in read.drafts}
    measured, _ = measurement_rows(ws, store, read.plan, drafts, read.linked, overview=True)
    if any(step_key(m) == key for m in measured):
        raise Conflict(f'Step {key[2]} has a linked measurement. Review it before changing execution details.')
    return fact


def _adopt(previous, details, fact, into, *, retained):
    old = previous.get('execution_details') or []
    existing = {item['detail_id']: item for item in old}
    incoming = {item['detail_id']: item for item in details}
    if len(incoming) != len(details):
        raise ValueError('Each execution detail needs its own identity.')
    for index, item in enumerate(old, 1):
        if item['detail_id'] not in incoming and _has_data(item):
            raise Conflict(f"Step {fact['step_token']}-{index} has results or references. Clear them first.")
    recorded = fact['effective_tested'] or any(previous.get(k) for k in ('result', 'comment', 'observation'))
    if old or not recorded:
        if into:
            raise Conflict('The parent result changed. Check the saved details before splitting.')
        if not details and not old:
            raise ValueError('Add at least one execution detail.')
        return existing
    if previous and (not previous.get('current_execution') and not retained
                     or previous.get('observation_mode') == 'separate'
                     or previous.get('observation') not in ('', None, previous.get('result'))):
        raise Conflict('Keep the separate observation. Review the original result before splitting.')
    if into not in incoming or _has_data(incoming[into]):
        raise Conflict('Choose one empty detail to receive the original result and Done status.')
    adopted = incoming[into]
    adopted.update(result=previous.get('result', ''), comment=previous.get('comment', ''),
                   done=fact['effective_tested'], auto_comment=False)
    history = previous.get('historical_decision')
    if history and previous.get('auto_comment') and history['result'] == adopted['result']:
        adopted.update(comment='Pending', done=False)
    if previous.get('customer_exemption'):
        adopted['customer_exemption'] = previous['customer_exemption']
    return existing


def _assign_original(source, request, entries):
    target = request.get('original_into')
    if not source:
        if target:
            raise Conflict('The original result changed. Reload this step before assigning it.')
        return set()
    into = request.get('adopt_into')
    original = next((item for item in entries if item['detail_id'] == target), None)
    if (not original or (target == into) != source['same_draft'] or bool(into) != source['has_draft']
            or not source['same_draft'] and _has_data(original)):
        raise Conflict('Keep different report and worksheet results in separate empty details.')
    different = source['condition'] != source['plan_condition']
    if not source['same_draft']:
        # The historical Comment remains on the untouched report. It is not a verdict on a new detail.
        original.update(result=source['result'], comment='Pending', done=False, auto_comment=False,
                        condition=source['condition'])
    if different:
        original['condition'] = source['condition']
        for item in entries:
            if item['detail_id'] in (target, into):
                item.update(done=False, auto_comment=False, comment='Pending')
        return {target, into}
    return set()


def _evaluate_entries(entries, existing, parent, state, store):
    details = [evaluate_detail(item, parent, existing.get(item['detail_id'])) for item in entries]
    if any(item.get('references') for item in details):
        from .detail_references import catalog, check_manual_numbers, resolve_references
        resolve_references(catalog(state, store), details)
        for item in details:
            previous_links = existing.get(item['detail_id'], {}).get('references', ())
            check_manual_numbers(item, previous_links, persist=True)
    return details


def save_details(ws, store, project, request):
    from .ordinary_history import ordinary_edit, remember_history, with_history
    matrix = request['matrix_id']
    if not ws.matrices.reserve_active(project, matrix, request['matrix_revision']):
        raise Conflict('The plan changed. Keep your input and reopen this step.')
    key = step_key(request)
    if reason := ws._protection(project):
        raise WorksheetLocked(reason)
    request_id, digest = request['request_id'], _digest(request)
    old_id, old_digest, previous = ws.store.current(project, matrix, key)
    previous = previous or {}
    if old_id == request_id:
        if old_digest != digest:
            raise Conflict('This request ID was used for another edit. Reload the saved row.')
        if previous.get('execution_details'):
            _, parent = _target(ws._plan(project, matrix), request)
            recheck_details(previous, parent)
        return with_history(ws, dict(project_id=project, matrix_id=matrix), previous)
    if previous.get('version', 0) != request['expected_version']:
        raise Conflict('Another edit was saved first. Compare the saved details before retrying.')
    read = read_execution(ws, project, matrix)
    _, parent = _target(read.plan, request)
    state = ws.authoring.repository.get(project)
    retained = retained_workspace(state)
    if previous.get('decision') or previous.get('historical_version'):
        previous = ordinary_edit(ws, read.plan, previous, read=read, split=True)
        fact = next(item for item in read.current['rows'] if step_key(item) == key)
        origin, source = previous.get('detail_origin'), None
    else:
        fact = _protect(ws, store, read, key, previous, retained=retained)
        origin, source = detail_origin(ws, state, read.plan, request, previous)
    if origin and not request['execution_details']:
        raise Conflict('Keep one detail for the original report result. Edit that detail to correct the entry.')
    if request.get('adopt_into') and request.get('expected_done') != fact['effective_tested']:
        raise Conflict('The original Done status changed. Check the saved step before assigning its result.')
    entries = [dict(item) for item in request['execution_details']]
    other_ids = {item['detail_id'] for draft in read.drafts if step_key(draft) != key
                 for item in draft.get('execution_details', ())}
    if any(item['detail_id'] in other_ids for item in entries):
        raise Conflict('These details already belong to a different step. Copy the structure with new identities.')
    if source and not source['has_draft']:
        fact = dict(fact, effective_tested=False)
    existing = _adopt(previous, entries, fact, request.get('adopt_into'), retained=retained)
    review = _assign_original(source, request, entries)
    details = _evaluate_entries(entries, existing, parent, state, store)
    for item in details:
        if item['detail_id'] in review:
            item.update(outcome='review', issue='Compare the original report and Matrix conditions before marking Done.')
    saved = {field: request[field] for field in STEP_KEYS}
    saved.update(result='', comment='', observation='', observation_mode='result', decision=None, basis='none',
                 base_result='', base_comment='', current_execution=True, body_fields={},
                 version=request['expected_version'] + 1)
    if previous.get('prior_execution'):
        saved['prior_execution'] = previous['prior_execution']
    remember_history(saved, previous)
    if origin:
        saved['detail_origin'] = origin
    if details:
        identities = [binding(q) for q in read.snapshot.step_quantities if quantity_key(q) == key]
        if len(identities) != 1:
            raise Conflict('Check the exact Matrix step before editing its execution details.')
        step_id, scope_id = identities[0]
        if previous.get('execution_details') and (
                previous.get('step_id'), previous.get('execution_scope_id')) != (step_id, scope_id):
            raise Conflict('The parent test or its conditions changed. Check its original records.')
        summary = detail_summary(details)
        saved.update(execution_details=details, detail_summary=summary, done=detail_complete(summary),
                     step_id=step_id, execution_scope_id=scope_id,
                     expand_record=request.get('expand_record', previous.get('expand_record', False)))
    ws.store.append_details(project, matrix, saved, request_id, digest, ws.authoring._now())
    if not details:
        # Returning an explicitly cleared list to an ordinary step must not
        # resurrect the original Done flag from before the split.
        from .step_execution import change_progress
        change_progress(ws, project, dict(
            **{field: request[field] for field in STEP_KEYS}, matrix_id=matrix,
            action='clear', revision=read.current['revision'], request_id=str(uuid5(UUID(request_id), 'clear')),
        ), current_execution=True)
    return with_history(ws, read.plan, saved)
