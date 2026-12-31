"""One execution detail uses the same reading and outcome rules as an ordinary result."""
from collections import Counter
import re
from uuid import uuid4

from backend.domain.force_review_mapping import force_kind
from backend.domain.group_progress import FINISHED_OUTCOMES, step_progress
from backend.domain.results_worksheet import current_inspection, execution_restriction, selected_comment
from .current_results import _temperature_comment, na_placeholder, result_conflict
from .electrical_workbooks import matrix_families
from .result_templates import measured_comment, missing_reading, result_templates, thermal_expression
from .thermal_conditions import CURRENT_RATING, TEMPERATURE_RISE

_TECHNICAL = ('test', 'method', 'condition', 'requirement', 'samples')
_THERMAL_STAGE = re.compile(r'(?:steady[- ]state current|current cycling)', re.I)


def detail_step(item, parent):
    """Reconstruct the applicable checks. Do not inherit a parent test's measurement or verdict."""
    name = item['test'].strip()
    metrics = matrix_families(name) or (['force'] if force_kind(name) else [])
    allocation = (item.get('samples') or '').strip()
    step = dict(item, samples=allocation or parent.get('samples', ''), sample_note=parent.get('sample_note', ''))
    if metrics:
        step['metrics'] = sorted(metrics)
    _, issue = execution_restriction(step, step['sample_note'])
    if allocation and not issue:
        _, issue = execution_restriction(step, allocation)
    if issue:
        step['execution_issue'] = issue
    thermal = (_THERMAL_STAGE.fullmatch(name) or TEMPERATURE_RISE.search(name)
               or CURRENT_RATING.fullmatch(name) or name == '温升')
    if thermal and thermal_expression(step.get('requirement')):
        # Stage labels and actual descriptions remain unchanged in both documents.
        # A single stated load is usable even if the stage includes hours or cycles.
        currents = re.findall(r'(?<![\w.+-])(\d+(?:\.\d+)?)\s*A(?:\s*DC)?\b', item['condition'], re.I)
        step['test'] = 'Temperature rise'
        if len(currents) == 1:
            step['condition'] = currents[0] + 'A'
        elif currents:
            step['execution_issue'] = 'Check the current for this stage.'
    return current_inspection(step)


def _status(item, step):
    if not item['test'].strip():
        return 'incomplete', 'Enter the test name.'
    if item.get('exclusion_reason', '').strip():
        return 'not_applicable', ''
    if not item['done']:
        return 'not_started', ''
    comment = item['comment'].strip().casefold().rstrip('.。')
    result = item['result'].strip()
    if comment in ('pending', 'pending*', 'on-going', 'ongoing'):
        return ('pending' if comment.startswith('pending') else 'ongoing'), ''
    if step.get('execution_issue'):
        return 'review', step['execution_issue']
    if na_placeholder(comment) or na_placeholder(result):
        return 'review', 'Choose N/A and enter a reason.'
    if comment in ('refer', 'ref') and not result and item.get('references'):
        return 'refer', ''
    if (not result or not comment or result.rstrip('.。').casefold() in ('pending', 'pending*', 'ongoing', 'on-going')
            or missing_reading(step, result)):
        return 'incomplete', 'Complete Result and Comment or choose Pending.'
    if issue := result_conflict(step, item):
        return 'review', issue
    if comment not in ('refer', 'ref'):
        if step.get('metrics') and measured_comment(step, result) not in ('Pass', 'Fail'):
            return 'review', 'Check the measurement format, units and requirement before marking Done.'
        if (step['test'].strip().casefold() == 'temperature rise' and thermal_expression(step['requirement'])
                and _temperature_comment(step, result) is None):
            return 'review', 'Check the temperature reading and test current.'
        if (item['test'].strip().casefold() == 'voltage drop profiling'
                and item['requirement'].strip().rstrip('.').casefold() == 'record test data'):
            return 'review', 'Use Refer for this profile and check the voltage limit on its own test step.'
    outcome = step_progress(dict(
        restriction=None, effective_tested=True, verified_pass=False, verified_fail=False,
        review_required=False, saved_comment=comment, saved_result=result, pending=False,
    ), ordinary=True)
    return outcome, 'Check Result and Comment.' if outcome == 'review' else ''


def evaluate_detail(item, parent, previous=None):
    item = dict(item)
    previous = previous or {}
    step = detail_step(item, parent)
    if suggested := step.get('normal_result'):
        item['normal_result'] = suggested
    if templates := result_templates(step):
        item['result_templates'] = templates
    result = item['result']
    changed = previous and any((previous.get(k) or '') != (item.get(k) or '') for k in _TECHNICAL)
    reading_changed = previous.get('result') != result
    if not item.get('exclusion_reason') and (item.get('auto_comment') or (
            not item['comment'] and 'auto_comment' not in item and reading_changed)):
        calculated = _temperature_comment(step, result) or measured_comment(step, result) or selected_comment(step, result)
        if calculated or item.get('auto_comment'):
            item.update(comment=calculated or ('Pending' if result.strip() else ''), auto_comment=True)
    if (item['comment'].strip().casefold().rstrip('.。') not in ('pass', 'acceptable')
            or _temperature_comment(step, result) != 'Fail'
            or (changed or reading_changed) and previous.get('customer_exemption') == item.get('customer_exemption')):
        item.pop('customer_exemption', None)
    if changed and previous.get('done') and item['done']:
        item['done'] = False
        if not item.get('exclusion_reason'):
            item.update(issue='Check the updated test conditions and mark Done again.', outcome='review')
            return item
    if (previous.get('issue') and previous.get('outcome') == 'review' and not previous.get('done')
            and not item['done'] and not item.get('exclusion_reason')):
        return dict(item, issue=previous['issue'], outcome='review')
    outcome, issue = _status(item, step)
    item['outcome'] = outcome
    if issue:
        item['issue'] = issue
    return item


def detail_summary(details):
    counts = Counter(item['outcome'] for item in details)
    applicable = len(details) - counts['not_applicable']
    return dict(total=len(details), applicable=applicable, finished=sum(counts[k] for k in FINISHED_OUTCOMES),
                failed=counts['fail'], references=counts['refer'], passed=counts['pass'] + counts['acceptable'],
                review=counts['review'] + counts['incomplete'] + int(not applicable))


def detail_complete(summary):
    return summary['applicable'] > 0 and summary['finished'] == summary['applicable'] and not summary['review']


def parent_outcome(summary):
    if summary['review']:
        return 'review'
    if not detail_complete(summary):
        return 'pending'
    if summary['failed']:
        return 'fail'
    return 'refer' if summary['references'] else 'pass'


def changed_detail_scope(draft, parent, identity, *, retest=None):
    """Retain the old revision. Carry observations only on an explicit correction."""
    items = []
    for old in draft['execution_details']:
        data = {k: old[k] for k in (*_TECHNICAL, 'description') if k in old}
        if retest:
            data.update(detail_id=str(uuid4()), result='', comment='', done=False)
        else:
            data.update({k: old[k] for k in (
                'detail_id', 'result', 'comment', 'references', 'exclusion_reason') if k in old})
            data.update(done=False, auto_comment=False)
        item = evaluate_detail(data, parent)
        if not retest and not item.get('exclusion_reason') and (old['done'] or old['result'] or old['comment']):
            item.update(outcome='review', issue='Check the reading against the corrected parent condition, then mark Done.')
        items.append(item)
    fields = dict(step_id=identity[0], execution_scope_id=identity[1], execution_details=items,
                  detail_summary=detail_summary(items), done=False, expand_record=draft.get('expand_record', False))
    if retest:
        fields['prior_execution'] = retest
    return fields


def mentions(text, label):
    return bool(re.search(r'(?<!\w)' + re.escape(label) + r'(?!\w)', text, re.I))


def output_values(item):
    """Never copy private reasons, exemptions or unacknowledged observations into Word."""
    if item.get('exclusion_reason', '').strip():
        return '', 'N/A'
    if not item['done'] or item['outcome'] in ('review', 'incomplete', 'not_started'):
        return '', ''
    result = item['result']
    for ref in item.get('references', []):
        label = ref['label']
        if ref['kind'] == 'source':
            # File names, internal IDs and paths are for the operator only.
            if result.strip() and not ref.get('section'):
                continue
            label = 'See supporting data'
        if ref.get('section'):
            label += ' (' + ref['section'] + ')'
        if not mentions(result, label):
            result += ('\n' if result else '') + label
    return result, item['comment']
