"""Current worksheet edits and unambiguous operator suggestions. No signature is created."""
from decimal import Decimal
import re
from uuid import UUID, uuid5

from backend.domain.results_worksheet import measurement_text

from .delivery_scope import step_key
from .thermal_conditions import TEMPERATURE_RISE

_READING = re.compile(r'([+-]?\d+(?:\.\d+)?)\s*(?:°\s*C|℃)?', re.I)
_LIMIT = re.compile(r'(<|<=|≤)\s*(\d+(?:\.\d+)?)\s*(?:°\s*C|℃)', re.I)


def supports_current_result(step):
    return bool((step.get('category') == 'Visual' and not step.get('metrics'))
                or TEMPERATURE_RISE.fullmatch(step.get('test', '').strip()))


def _reading(value):
    match = _READING.fullmatch(measurement_text(value))
    return Decimal(match[1]) if match else None


def _temperature_comment(step, result):
    if not TEMPERATURE_RISE.fullmatch(step.get('test', '').strip()):
        return None
    limit = _LIMIT.fullmatch(measurement_text(step.get('requirement')))
    number = _reading(result)
    if not limit or number is None:
        return None
    maximum = Decimal(limit[2])
    passed = number < maximum if limit[1] == '<' else number <= maximum
    return 'Pass' if passed else 'Fail'


def temperature_conflict(step, draft):
    return (draft.get('comment', '').strip().rstrip('.。').casefold() == 'pass'
            and _temperature_comment(step, draft.get('result', '')) == 'Fail'
            and not (draft.get('customer_exemption') or '').strip())


_NA_LABELS = ('n/a', 'not applicable')


def na_placeholder(text):
    return ' '.join(text.casefold().split()).rstrip('.。') in _NA_LABELS


def _entering_na(text):
    # Autosave may run between keystrokes. Fragments remain ordinary text.
    fragment = ' '.join(text.casefold().split())
    return na_placeholder(text) or bool(fragment and any(label.startswith(fragment) for label in _NA_LABELS))


def unfinished_na(text):
    # A short standalone verdict such as "No" remains valid on its own.
    return len(text.strip()) >= 3 and _entering_na(text) and not na_placeholder(text)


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
    same = current.strip() == old.strip() or (_reading(current) is not None and _reading(current) == _reading(old))
    if automatic:
        values['na_previous_auto'] = True
        if not same:
            prior = _temperature_comment(step, current) or 'Pending'
    if same and previous.get('customer_exemption'):
        values['customer_exemption'] = previous['customer_exemption']
    values['na_previous_comment'] = prior


def apply_current_edit(step, values, previous, request):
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
        calculated = _temperature_comment(step, result)
        if calculated:
            values.update(comment=calculated, auto_comment=True)
        elif automatic:
            # A changed observation cannot silently inherit a suggested Pass.
            same = result.strip() == previous['result'].strip()
            values.update(comment=comment if same else 'Pending', auto_comment=True)
    if temperature_conflict(step, values):
        same_reading = _reading(result) == _reading(previous.get('result', ''))
        waiver = (request.get('customer_exemption', previous.get('customer_exemption', '')) or '').strip()
        if waiver and (same_reading or waiver != previous.get('customer_exemption')):
            values['customer_exemption'] = waiver
        else:
            values['temperature_conflict'] = True


def _request_id(request_id, key):
    return str(uuid5(UUID(request_id), repr(key)))


def adopt_visual_results(service, read, changes, request_id, saved_at, preserve_values=False):
    """Called inside the same write guard as the execution, for previously untouched visual steps."""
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
            if (key not in targets or step.get('category') != 'Visual' or step.get('metrics')
                    or not step.get('normal_result')):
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
    return [row for key, (saved_id, _, row) in service.store.latest(plan['project_id'], plan['matrix_id']).items()
            if saved_id == _request_id(request_id, key)]
