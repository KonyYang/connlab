"""Bind a conclusion to the working report's selected, adopted evidence only."""
from datetime import date
import re

from backend.domain.electrical_workbook_blocks import step_families
from backend.domain.force_semantics import force_directions
from .conclusion_draft import _outcome, conclusion_draft
from .delivery_scope import step_key, STEP_KEYS
from .wording import choose, purpose_facts


def selected_rows(coverage, scope):
    if scope is None:
        return coverage['rows']
    selected = {step_key(s) for s in scope}
    rows = [r for r in coverage['rows'] if step_key(r) in selected]
    if not selected or len(selected) != len(scope) or len(rows) != len(scope):
        raise ValueError('Choose distinct current Matrix steps for this conclusion.')
    return rows


def mismatch(rows):
    """A checked value is not evidence for a different kind of Matrix test."""
    for row in rows:
        name = row.get('test_item', '')
        expected = step_families({'test_item': name}) | force_directions(name)
        if re.search(r'\b(?:temperature|t)[- ]?rise\b', name, re.I):
            expected.update({'temperature', 'linked_temperature'})
        for item in row.get('evidence', ()):
            if item['result_id'] not in row.get('applied_result_ids', ()):
                continue
            component = item.get('component', '').partition(':')[0]
            if component in {'cr','llcr','ir','dwv','temperature','linked_temperature','mating','unmating'} and (
                    component not in expected):
                return f"Check {name} / Step {row['step_token']}. The applied {component.upper()} result does not match this test."
    return ''


def check_review(text, coverage, rows, details, state, context):
    """Keep human citations available, but do not attest a known contradiction."""
    if not text.strip() or re.search(r'(?i)^\s*DRAFT\b|\[To be confirmed\]', text):
        raise ValueError('Complete the conclusion before confirming its evidence.')
    outcomes = [_outcome(row) for row in rows]
    omitted_failure = any(_outcome(row) == 'fail' for row in coverage['rows'] if row not in rows)
    if omitted_failure:
        raise ValueError('This selection omits a failure. Review the full delivery scope.')
    all_claim = re.search(r'\ball (?:the )?(?:test )?(?:items|tests|steps|requirements)\b', text, re.I)
    qualified = re.search(r'\b(?:pass(?:ed)?|met|meets|successfully|complied|conform(?:s|ed)?)\b', text, re.I)
    if qualified and (reason := mismatch(rows)):
        raise ValueError(reason)
    if qualified and all_claim and (len(rows) < len(coverage['rows']) or 'not_applicable' in outcomes):
        raise ValueError('Limit the conclusion to the tested items in the selected scope.')
    if 'fail' in outcomes and qualified and (all_claim or not re.search(
            r'(?i)\b(?:fail\w*|except\w*|not|deviation\w*)\b', text)):
        raise ValueError('Address the failed steps before confirming this conclusion.')
    scoped_pending = ('pass' in outcomes and not all_claim and
                      re.search(r'\b(?:awaiting|pending|ongoing|in progress)\b', text, re.I))
    if qualified and not scoped_pending and any(
            row.get('applied_result_ids') and _outcome(row) == 'pending' for row in rows):
        raise ValueError('Do not assert a pass for unresolved measurements.')
    if details.get('kind') == 'measurement':
        from .wording_measurements import measurement_facts
        extra = {details['result_id']: details}
        values, issues = measurement_facts(state, dict(context, wording_conditions=extra), rows)
        if not values or issues:
            raise ValueError(' '.join(issues) or 'Verify the selected temperature result.')
        # Keep comparison operators and recorded precision when confirming a
        # measured sentence, including after an edit or a new source selection.
        compact = re.sub(r'\s+', '', text)
        for key in ('max_rise', 'current', 'ambient', 'airflow_limit'):
            if key not in values or (key == 'airflow_limit' and 'airflow' not in text.lower()):
                continue
            value = re.escape(re.sub(r'\s+', '', values[key]))
            if not re.search(r'(?<![\d.≤<>≥])' + value, compact):
                raise ValueError('Compare the conclusion with the selected temperature conditions.')


def evidence_details(service, state, rows, details):
    """A supplement points to a specific current project record and adopted measurement."""
    if not details:
        return {}
    details = {key: value.strip() for key, value in details.items() if value and value.strip()}
    if details.get('kind') == 'interim':
        if set(details) - {'kind','cutoff_date'}:
            raise ValueError('Only the cut-off date applies to an Interim summary.')
        try:
            date.fromisoformat(details.get('cutoff_date',''))
        except ValueError:
            raise ValueError('Choose the actual Interim cut-off date.') from None
        return details
    if details.get('kind') not in ('measurement','retest'):
        raise ValueError('Choose the evidence type.')
    if not details.get('source_id') or not details.get('locator'):
        raise ValueError('Select the supporting project record and identify its page or location.')
    source = service._source(state, details['source_id'])
    if source.role in {'layout_reference','template','specification'}:
        raise ValueError('A layout or specification cannot confirm executed test conditions.')
    latest = next(s for s in reversed(state.sources) if service._source_family(s) == service._source_family(source))
    if latest.source_id != source.source_id:
        raise ValueError('Choose the latest confirmed version of the supporting record.')
    service.assets.read(state.project_id, source)
    if details['kind'] == 'retest':
        if not details.get('change') or not details.get('retest_scope'):
            raise ValueError('Identify the actual change and retested items.')
        return {k:details[k] for k in ('kind','source_id','locator','change','retest_scope')}
    if not details.get('result_id') or sum(details['result_id'] in r.get('applied_result_ids',[]) for r in rows)!=1:
        raise ValueError('Select a single applied temperature result in this scope.')
    if not any(details.get(k) for k in ('airflow_limit', 'preconditioning', 'rise_relation')):
        raise ValueError('Specify the supported airflow limit, upper bound or preconditioning record.')
    return {k:v for k,v in details.items() if k in
            {'kind','source_id','locator','result_id','airflow_limit','preconditioning','rise_relation'}}


def _claims(rows, full, purpose, outcomes):
    if 'pending' in outcomes:
        return 'custom', '', 'Check missing, changed or conflicting Section 6 results before claiming conformance.'
    if 'pass' not in outcomes:
        return 'custom', '', 'No applicable step has a confirmed pass.'
    if not full or 'not_applicable' in outcomes or purpose['scenario'] in {'customer','spec_customer'}:
        return 'tested_pass', 'successfully completed the tested items and met the specified requirements', ''
    if purpose['scenario'] in {'section','section_standard'}:
        section = purpose['values'].get('section')
        if not section:
            return 'custom', '', 'Check the applicable section.'
        return 'section_pass', f'successfully completed all test items for Section {section} and met the specified requirements', ''
    if purpose['scenario'] == 'qualification':
        return 'all_pass', 'successfully completed all test items and met the specified requirements', ''
    if len(rows)==1 and rows[0].get('test_item'):
        test = re.sub(r'\s+test(?:ing)?$', '', rows[0]['test_item'], flags=re.I)
        return 'single_pass', f'successfully completed the {test} test item and met the specified requirements', ''
    return 'tested_pass', 'successfully completed the tested items and met the specified requirements', ''


def conclusion_facts(state, context, coverage, purpose, *, scope=None, details=None):
    rows = selected_rows(coverage,scope)
    selected = [{key:r[key] for key in STEP_KEYS} for r in rows]
    values = dict(purpose['values'])
    facts = dict(scenario='custom', values=values, purpose_scenario=purpose['scenario'], scope=selected)
    if not rows:
        return dict(facts,reason='Confirm the Matrix and apply Section 6 results.')
    if reason := mismatch(rows):
        return dict(facts, reason=reason, mismatched_result=True)
    details = details or {}
    outcomes = [_outcome(row) for row in rows]
    full = len(rows)==len(coverage['rows'])
    if not full and any(_outcome(r)=='fail' for r in coverage['rows'] if r not in rows):
        return dict(facts,reason='This selection omits a failure. Review the full delivery scope.')
    if details.get('kind') == 'interim' or 'fail' in outcomes or details.get('kind') == 'retest':
        if not any(o != 'pending' for o in outcomes):
            return dict(facts,reason='No applied results for this selection.')
        values['statement'] = conclusion_draft(rows,selected)
        scenario = 'exception'
        if details.get('kind') == 'interim':
            scenario = 'interim'
            values['cutoff_date'] = details['cutoff_date']
            values['statement'] = values['statement'][:1].lower() + values['statement'][1:]
        elif details.get('kind') == 'retest':
            scenario = 'retest'
            values.update({key: details[key] for key in ('change','retest_scope')})
        return dict(facts,scenario=scenario)
    if all(re.search(r'\b(?:temperature|t)[- ]?rise\b', row.get('test_item',''),re.I) for row in rows):
        from .wording_measurements import measurement_facts
        extra = {details['result_id']:details} if details.get('kind') == 'measurement' else {}
        readings, issues = measurement_facts(state,dict(context, wording_conditions=extra),rows)
        values.update(readings)
        if issues or not all(k in values for k in ('product','max_rise','current')):
            return dict(facts, reason=' '.join(issues) or 'Confirm the sample scope and temperature conditions.')
        if values.get('preconditioning'):
            values['statement'] = 'was '+values['max_rise']
            return dict(facts,scenario='post_treatment')
        if re.search(r'after |precondition|salt spray', values.get('test_item',''),re.I):
            return dict(facts,reason='Check executed preconditioning for the same samples.')
        return dict(facts,scenario='measured_airflow' if values.get('airflow_limit') else 'measured')
    if details.get('kind') == 'measurement':
        raise ValueError('Choose temperature evidence for the selected measurement.')
    if purpose.get('reason'):
        return dict(facts,reason=purpose['reason'])
    if purpose['scenario'] == 'retest':
        return dict(facts,reason='Confirm the retest scope, change and supporting record.')
    scenario, clause, reason = _claims(rows, full, purpose, outcomes)
    if clause:
        values['statement'] = clause
    return dict(facts,scenario=scenario,reason=reason)


def conclusion_options(state, context, info, coverage, templates, *, scope=None, details=None):
    purpose = purpose_facts(info.report, basis_review=info.basis_review)
    facts = conclusion_facts(state,context,coverage,purpose,scope=scope,details=details)
    if not info.basic_confirmed:
        facts['reason'] = 'Confirm Basic Information before using project values.'
    return choose(facts, templates)
