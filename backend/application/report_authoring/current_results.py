"""Current worksheet edits and unambiguous operator suggestions. No signature is created."""
from decimal import Decimal
import re
from uuid import UUID, uuid5

from backend.domain.group_progress import ONGOING_COMMENTS
from backend.domain.results_worksheet import current_inspection, inspection_conflict, measurement_text, selected_comment

from .delivery_scope import step_key
from .result_templates import (
    measured_comment, missing_reading, result_templates, stated_current, thermal_expression, two_current_check,
    voltage_drop_comment,
)
from .thermal_conditions import CURRENT_RATING, TEMPERATURE_RISE

_READING = re.compile(r'([+-]?\d+(?:\.\d+)?)\s*(?:°\s*C|℃)?', re.I)


def supports_current_result(step):
    return bool((step.get('category') == 'Visual' and not step.get('metrics'))
                or TEMPERATURE_RISE.fullmatch(step.get('test', '').strip()))


def supports_ordinary_entry(step):
    """A quantitative input format can suggest text without verifying a professional measurement."""
    return supports_current_result(step) or (not step.get('metrics') and not result_templates(step))


def authored_ordinary_entry(step, draft):
    """Earlier manual drafts recorded cell authorship before the current_execution flag existed."""
    return bool(supports_ordinary_entry(step) and draft.get('body_fields') and not any(draft.get(k) for k in (
        'decision', 'measurement_id', 'temperature_basis', 'retest_completion', 'revocation', 'suggestion_id',
        'quick_fill', 'tested_confirmation', 'historical_decision', 'prior_execution', 'execution_details', 'excluded_from_execution',
    )))


def _reading(value):
    match = _READING.fullmatch(measurement_text(value))
    return Decimal(match[1]) if match else None


def _same_reading(current, old):
    number = _reading(current)
    return current.strip() == old.strip() or (number is not None and number == _reading(old))


def _temperature_check(step, result):
    """Return an unambiguous outcome or explain why a proposed Pass needs review."""
    test = step.get('test', '').strip()
    rating = not step.get('metrics') and CURRENT_RATING.fullmatch(test)
    if not rating and not TEMPERATURE_RISE.fullmatch(test):
        return None, None
    limit = thermal_expression(step.get('requirement'))
    if not limit or limit[1] not in ('<', '≤') or Decimal(limit[2]) < 0:
        return None, None
    observed = thermal_expression(result, result=True)
    expected, actual = limit[3], observed[3] if observed else None
    specified = stated_current(step)
    currents = {Decimal(n) for n in (specified, expected, actual) if n}
    if len(currents) > 1 or ((expected or rating and specified) and not actual) or (actual and not expected and not specified):
        return None, 'Check the test current against the temperature requirement and condition.'
    if observed:
        op, number = observed[1], Decimal(observed[2])
    else:
        text = measurement_text(result).replace('<=', '≤').replace('>=', '≥')
        op = text[0] if text.startswith(('<', '≤', '>', '≥')) else ''
        number = _reading(text[len(op):])
        if number is None:
            # Never promote a partial numeric parse (another unit, a range or
            # an unverified current) to an acceptable manual Pass.
            if rating or op or re.search(r'[\d@°]', text) or text.startswith(('ΔT', '∆T')):
                return None, 'Check the temperature rise and unit.'
            return None, None
    maximum = Decimal(limit[2])
    # The entered number is the maximum rise. The report's prefix does not
    # change the strictness of the Matrix requirement.
    if op in ('>', '≥'):
        if number > maximum or number == maximum and (op == '>' or limit[1] == '<'):
            return 'Fail', None
    else:
        passed = number < maximum if limit[1] == '<' else number <= maximum
        return ('Pass' if passed else 'Fail'), None
    return None, 'This bound does not establish a temperature within the limit. Check the reading.'


def _temperature_comment(step, result):
    return _temperature_check(step, result)[0]


def temperature_conflict(step, draft):
    return (TEMPERATURE_RISE.fullmatch(step.get('test', '').strip()) is not None
            and draft.get('comment', '').strip().rstrip('.。').casefold() in ('pass', 'acceptable')
            and _temperature_comment(step, draft.get('result', '')) == 'Fail'
            and not (draft.get('customer_exemption') or '').strip())


def result_conflict(step, draft):
    comment = draft['comment'].strip().rstrip('.。').casefold()
    if missing_reading(step, draft['result']) and comment not in ('', 'pending', *ONGOING_COMMENTS):
        return 'Complete the missing reading or choose Pending.'
    if comment in ('ref', 'refer'):
        result = draft['result']
        if issue := inspection_conflict(step, result, 'refer'):
            return issue
        # A table number is not a reading. A measured failure still needs
        # its own decision even when the operator also names a table.
        thermal, problem = _temperature_check(step, result)
        measured = thermal or measured_comment(step, result)
        if measured == 'Fail':
            return 'Measured values indicate Fail. Check Result and Comment before using Refer.'
        if (problem or measured == 'Pending') and re.search(
                r'\d\s*(?:°|℃|[μµumkMG]?(?:Ω|V|A|N|Hz)\b)|^[\s<>≤≥=+-]*\d', result):
            return problem or 'Check the reading and requirement before using Refer.'
        return None
    if comment not in ('pass', 'acceptable', 'fail', 'failed'):
        return None
    passing = comment in ('pass', 'acceptable')
    dual, issue = two_current_check(step, draft['result'])
    if issue:
        return issue
    if voltage_drop_comment(step, draft['result']) == 'Pending':
        return 'Check the voltage drop in mV and test current against the contact resistance condition.'
    thermal, issue = _temperature_check(step, draft['result'])
    exempt = (draft.get('customer_exemption') or '').strip()
    rating = CURRENT_RATING.fullmatch(step.get('test', '').strip())
    if issue and (passing or rating):
        return issue
    if passing and rating and 'Fail' in (thermal, dual):
        return 'Measured values indicate Fail. Check the readings and Comment against the requirement.'
    if passing and not rating and thermal == 'Fail' and not exempt:
        return 'Temperature exceeds the allowed range. Correct the decision or enter a customer exemption.'
    if not exempt and draft.get('observation_mode') != 'separate':
        expected = thermal or measured_comment(step, draft['result'])
        if expected in ('Pass', 'Fail'):
            if (expected == 'Pass') != passing:
                return f'Measured values indicate {expected}. Check the readings and Comment against the requirement.'
            # A matched reading is complete. In particular nA is not an N/A marker.
            return None
    return inspection_conflict(current_inspection(step), draft['result'], 'pass' if passing else 'fail')


_NA_LABELS = ('n/a', 'not applicable')


def na_placeholder(text):
    return ' '.join(text.casefold().split()).rstrip('.。') in _NA_LABELS


def _entering_na(text):
    # Autosave may run between keystrokes. Fragments remain ordinary text.
    fragment = ' '.join(text.casefold().split())
    return na_placeholder(text) or bool(fragment and any(label.startswith(fragment) for label in _NA_LABELS))


def _keep_masked_comment(step, values, previous, request):
    # Typing N/A is still ordinary text. Keep just the verdict it masks until
    # the operator either replaces that text or restores applicability.
    prior = previous.get('comment', '')
    # A standalone saved "No" can itself be the user's verdict. If "No" was
    # typed over an existing verdict, that earlier value still takes priority.
    masked = _entering_na(prior)
    if prior.strip().casefold() == 'no':
        masked = request.get('comment_continues', 'na_previous_comment' in previous)
    if masked:
        prior = previous.get('na_previous_comment')
    elif not prior and 'comment' not in previous.get('body_fields', {}):
        return
    if prior is None:
        # A null origin is distinct from an explicitly cleared verdict ("").
        # With no focus hint, only an extension of the text is continuous.
        extends = values['comment'].casefold().startswith(previous['comment'].casefold())
        if request.get('comment_continues', extends):
            values['na_previous_comment'] = None
        return
    automatic = previous.get('na_previous_auto' if masked else 'auto_comment')
    current, old = values['result'], previous.get('result', '')
    same = _same_reading(current, old)
    if automatic:
        values['na_previous_auto'] = True
        if not same:
            prior = _temperature_comment(step, current) or 'Pending'
    if same and previous.get('customer_exemption'):
        values['customer_exemption'] = previous['customer_exemption']
    values['na_previous_comment'] = prior


def apply_current_edit(step, values, previous, request, *, linked=False):
    """Keep operator decisions, including Pending and explicit blanks, separate from suggestions."""
    previous = previous or {}
    values['current_execution'] = True
    result = values['result']
    comment = values['comment']
    if supports_current_result(step) and _entering_na(comment):
        _keep_masked_comment(step, values, previous, request)
        return
    edited = request.get('comment_edited') or (comment != previous.get('comment', '') and bool(previous or comment))
    automatic = previous.get('auto_comment')
    if not edited and (automatic or not comment and 'comment' not in previous.get('body_fields', {})):
        calculated = None
        if (not linked and values.get('observation_mode') != 'separate'
                and not any(previous.get(k) for k in ('decision', 'measurement_id', 'temperature_basis', 'revocation'))):
            calculated = _temperature_comment(step, result) or measured_comment(step, result)
            if request.get('result_selected') and result and not calculated:
                calculated = selected_comment(current_inspection(step), result) or 'Pending'
        if calculated:
            values.update(comment=calculated, auto_comment=True)
        elif automatic:
            # A changed observation cannot silently inherit a suggested Pass.
            same = result.strip() == previous['result'].strip()
            values.update(comment=comment if same else 'Pending', auto_comment=True)
    if temperature_conflict(step, values):
        same_reading = _same_reading(result, previous.get('result', ''))
        waiver = (request.get('customer_exemption', previous.get('customer_exemption', '')) or '').strip()
        if waiver and (same_reading or waiver != previous.get('customer_exemption')):
            values['customer_exemption'] = waiver
        else:
            values['temperature_conflict'] = True


def _request_id(request_id, key):
    return str(uuid5(UUID(request_id), repr(key)))


def adopt_inspection_results(service, read, changes, request_id, saved_at, preserve_values=False):
    """Adopt reviewed normal wording only on untouched, eligible qualitative steps."""
    from .worksheet_drafts import _digest
    plan = read.plan
    drafts = {step_key(item): item for item in read.drafts}
    # A row left by restoring applicability may contain no authored data at all.
    protected = ('body_fields', 'result', 'comment', 'observation', 'base_result', 'base_comment',
                 'decision', 'revocation', 'excluded_from_execution', 'measurement_id', 'suggestion_id',
                 'quick_fill', 'temperature_basis')
    existing = {key for key, row in drafts.items()
                if not row.get('current_execution') or any(row.get(k) for k in protected)} | read.linked
    existing.update(step_key(row) for row in read.current['rows'] if row.get('confirmation_issue'))
    if read.management:
        from .retest_evidence import completed_steps
        existing.update(completed_steps(read.management, plan['matrix_id']))
    if preserve_values is True:
        return []
    if preserve_values:
        existing.update((changes[0]['group_id'], row['row_id'], row['step_token']) for row in preserve_values)
    targets = {step_key(item) for item in changes if item['after'] == 'tested'} - existing
    if not targets:
        return []
    writes = []
    for group in plan['groups']:
        for step in group['rows']:
            key = (group['id'], step['row_id'], step['token'])
            if key not in targets:
                continue
            step = current_inspection(step)
            if selected_comment(step, step.get('normal_result')) != 'Pass':
                continue
            result = step['normal_result']
            row = dict(group_id=key[0], row_id=key[1], step_token=key[2], result=result,
                       comment='Pass', observation=result, observation_mode='result', decision=None,
                       current_execution=True, auto_comment=True, basis='none', base_result='', base_comment='',
                       body_fields={'result': 'set', 'comment': 'set'}, version=drafts.get(key, {}).get('version', 0) + 1)
            writes.append((row, _request_id(request_id, key), _digest(row)))
    if writes:
        service.store.append_many(plan['project_id'], plan['matrix_id'], writes, saved_at)
    return [row for row, _, _ in writes]


def adopted_receipt(service, plan, request_id):
    from .ordinary_history import with_history
    return [with_history(service, plan, row)
            for key, (saved_id, _, row) in service.store.latest(plan['project_id'], plan['matrix_id']).items()
            if saved_id == _request_id(request_id, key)]
