"""One execution detail uses the same reading and outcome rules as an ordinary result."""
from collections import Counter
from decimal import Decimal
import re
from uuid import uuid4

from backend.domain.force_review_mapping import force_kind
from backend.domain.group_progress import FINISHED_OUTCOMES, step_progress
from backend.domain.results_worksheet import (
    current_inspection, execution_restriction, is_visual_requirement, measurement_text, selected_comment,
)
from .current_results import _temperature_comment, na_placeholder, result_conflict
from .electrical_workbooks import matrix_families
from .result_templates import measured_comment, missing_reading, result_templates, thermal_expression
from .thermal_conditions import TEMPERATURE_RISE

_TECHNICAL = ('test', 'method', 'condition', 'requirement', 'samples')
_THERMAL_STAGE = re.compile(r'\b(?:steady[- ]+state[- ]+current|current[- ]+(?:cycling|rating))\b', re.I)
_THERMAL_MARK = re.compile(r'[°℃℉@]|[Δ∆]\s*T|\d\s*[CF]\b', re.I)
_BARE_READING = re.compile(r'[<>≤≥=+-]*\s*\d+(?:\.\d+)?(?:[.,;]?\s*(?:details see )?table[ -]?\d+)?', re.I)
_CURRENT = re.compile(r'(?<![\w.+-])(\d+(?:\.\d+)?)\s*A(?:\s*DC)?\b', re.I)
_PROFILE = re.compile(r'\bvoltage[- ]+drop[- ]+(?:profil(?:e|ing)|curve)\b|压降曲线', re.I)
_CITATION = re.compile(
    r'(?:(?:details?\s+)?(?:see|refer to)\s+|(?:详见|参见|见)\s*)?'
    r'(?:tables?|fig(?:ure)?s?\.?|表|图)\s*-?\s*\d+', re.I)
_LIST_REMAINDER = re.compile(r'(?:and|or|to|[\d\s.,;:、&/~()和或及与至\-])*', re.I)


def _references_only(result):
    # Word also places labels on separate lines. Keep any actual observation
    # surrounding them, but a list of numbers and separators adds no finding.
    remainder, count = _CITATION.subn(' ', measurement_text(result))
    return count > 0 and _LIST_REMAINDER.fullmatch(remainder) is not None


def _rise(name):
    return bool(TEMPERATURE_RISE.search(name) or '温升' in name)


def _thermal_context(step, parent):
    """Build comparison inputs only. Stage labels, conditions and readings remain operator text."""
    name = measurement_text(step['test'])
    stage = _THERMAL_STAGE.search(name)
    direct = _rise(name)
    requirement = measurement_text(step.get('requirement'))
    if not (stage or direct or _rise(requirement) or re.match(r'[Δ∆]\s*T\b', requirement, re.I)):
        return
    # A count in "1 sample cracked" describes an observation, not a temperature.
    result = step['result']
    if (stage and not direct and is_visual_requirement(requirement)
            and not (_rise(result) or _THERMAL_MARK.search(result) or _BARE_READING.fullmatch(measurement_text(result)))):
        step['qualitative'] = True
        return
    # Recognition must survive a stage suffix or a limit we cannot evaluate.
    step['test'] = 'Temperature rise'
    limit = re.sub(r'\s+max\.?$', '', requirement, flags=re.I)
    step['requirement'] = TEMPERATURE_RISE.sub('T-Rise', limit, count=1)
    currents = _CURRENT.findall(measurement_text(step['condition']))
    # A direct rise measurement follows the one load in its Matrix step.
    # Separate steady-state and cycling stages have their own test currents.
    if direct and not (stage and stage.start() == 0) and _rise(parent.get('test', '')):
        loads = _CURRENT.findall(measurement_text(parent.get('condition')))
        if len(loads) == 1:
            if currents and any(Decimal(a) != Decimal(loads[0]) for a in currents):
                step['execution_issue'] = f"Check Condition and Result against the parent step's {loads[0]} A."
            elif not currents:
                currents = loads
    if len(currents) == 1:
        step['condition'] = currents[0] + 'A'
    elif currents:
        step['execution_issue'] = 'Check the current for this stage.'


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
    if not issue and not metrics:
        _thermal_context(step, parent)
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
    if (comment in ('pass', 'acceptable') and re.fullmatch(
            r'(?:a |the )?detrimental conditions?(?: (?:was|were))? observed[.。]?', measurement_text(result), re.I)):
        return 'review', 'The result reports a detrimental condition. Check Result and Comment.'
    if (not result or not comment or result.rstrip('.。').casefold() in ('pending', 'pending*', 'ongoing', 'on-going')
            or missing_reading(step, result)):
        return 'incomplete', 'Complete Result and Comment or choose Pending.'
    if issue := result_conflict(step, item):
        return 'review', issue
    if step['test'] == 'Temperature rise' and (comment not in ('refer', 'ref')
            or _THERMAL_MARK.search(result) or re.match(r'[<>≤≥=+-]?\s*\d', result)):
        if not thermal_expression(step['requirement']):
            return 'review', 'Check the temperature rise limit and unit in Requirement.'
        if _temperature_comment(step, result) is None:
            return 'review', 'Check the temperature reading and test current.'
    if comment not in ('refer', 'ref'):
        if step.get('metrics') and measured_comment(step, result) not in ('Pass', 'Fail'):
            return 'review', 'Check the measurement format, units and requirement before marking Done.'
        if _PROFILE.search(measurement_text(item['test'])):
            return 'review', 'Use Refer for this profile and check the voltage limit on its own test step.'
        if _references_only(result):
            return 'review', 'Use Refer for a reference alone or enter the observed result.'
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
    if not item.get('exclusion_reason') and not step.get('execution_issue') and (item.get('auto_comment') or (
            not item['comment'] and 'auto_comment' not in item and reading_changed)):
        calculated = _temperature_comment(step, result) or measured_comment(step, result) or selected_comment(step, result)
        if calculated or item.get('auto_comment'):
            item.update(comment=calculated or ('Pending' if result.strip() else ''), auto_comment=True)
    if (item['comment'].strip().casefold().rstrip('.。') not in ('pass', 'acceptable')
            or step.get('execution_issue') or _temperature_comment(step, result) != 'Fail'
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
                review=counts['review'] + counts['incomplete'] + int(not applicable),
                acceptable=counts['acceptable'], ongoing=counts['ongoing'], pending=counts['pending'],
                not_started=counts['not_started'])


def detail_complete(summary):
    return summary['applicable'] > 0 and summary['finished'] == summary['applicable'] and not summary['review']


def checked_detail(item, parent):
    """Only downgrade a cached verdict. Reading a draft must never suggest or replace its Comment."""
    if item['outcome'] in FINISHED_OUTCOMES:
        outcome, issue = _status(item, detail_step(item, parent))
        if outcome != item['outcome']:
            return dict(item, outcome='review', issue=issue or 'Check the saved reading and Comment.')
    return item


def recheck_details(draft, parent):
    """Refresh a detached worksheet view, including rows with no managed references."""
    entries = [checked_detail(item, parent) for item in draft['execution_details']]
    summary = detail_summary(entries)
    draft.update(execution_details=entries, detail_summary=summary, done=detail_complete(summary))
    return summary


def parent_outcome(summary):
    if summary['review']:
        return 'review'
    if not detail_complete(summary):
        if summary['not_started'] == summary['applicable']:
            return 'not_started'
        return 'ongoing' if summary['ongoing'] or not summary['pending'] else 'pending'
    if summary['failed']:
        return 'fail'
    if summary['references']:
        return 'refer'
    return 'acceptable' if summary['acceptable'] else 'pass'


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
            issue = detail_step(item, parent).get('execution_issue')
            item.update(outcome='review', issue=issue or 'Check the reading against the corrected parent condition, then mark Done.')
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
