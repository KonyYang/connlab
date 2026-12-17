"""Bind a conclusion to the working report's selected, adopted evidence only."""
from datetime import date
import re

from .wording_evidence import matrix_rules, mismatch
from .thermal_conditions import TEMPERATURE_RISE, thermal_rows, received_treatment
from .conclusion_draft import _outcome, check_cited_outcomes, conclusion_draft, step_locations
from .delivery_scope import step_key, STEP_KEYS
from .wording import POSITIVE_CLAIM, choose, purpose_facts
from .conclusion_basis import check_basis, conclusion_values


# This is a guard at confirmation only. A neutral citation, a denial, or
# “not” in an unrelated sentence cannot disclose an applied failure.
_DENIES_FAILURE = re.compile(
    r'\b(?:no (?:evidence (?:of|for) (?:a )?)?(?:test )?(?:failures?|exceptions?|non[- ]?conform\w*|'
    r'deviations?(?! from (?:the )?(?:test )?(?:method|procedure)s?))|'
    r'(?:no |none of (?:the )?)(?:test )?(?:tests?|steps?|items?|samples?) (?:have |had |has )?failed|'
    r'no failed (?:test )?(?:steps?|items?|tests?|samples?)|(?:not a single|zero) (?:test )?failures?|'
    r'not fail(?:ed|ing)?|'
    r'without (?:any )?failures?)\b|无(?:任何)?(?:失败|不合格)|未(?:发现|出现)(?:失败|不合格)', re.I)
# Step suffixes such as 10(a) are part of the citation, not its closing delimiter.
_SCOPED_ITEMS = re.compile(r'\btested items\s*\((Group (?:[^()]|\([^()]*\))+)\)', re.I)
_DISCLOSES_FAILURE = re.compile(
    r'\b(?:fail(?:ed|s|ures?)?|not (?:meet|met|pass|passed|comply|compliant|conform|satisfied|acceptable)|'
    r'non[- ]?(?:compli\w*|conform\w*)|out(?:side| of) (?:the )?(?:limits?|specification|tolerance)|'
    r'exceed(?:s|ed)? (?:the )?(?:upper |specified |maximum )?limits?)\b|'
    r'不合格|失败|未通过|未满足|不符合|超(?:出)?限', re.I)
_PASS = re.compile(POSITIVE_CLAIM.pattern + r'|\b(?:meet|satisfy)\b|'
                   r'(?<![不未])(?:符合要求|满足要求|合格|(?:测试|试验|全部|均)(?:已)?通过)', re.I)
_STEP_PASS = re.compile(r'(?:\bgroup #?([\w().-]+)(?:\s*[/,:]\s*| ))?\bsteps? #?'
                        r'([\w()*.-]+(?:(?:, | and )(?:step )?[\w()*.-]+)*)'
                        r'(?: (?:is|was|were|has|have|fully|successfully))* $', re.I)


def _pass_claims(text, rows, outcomes):
    """Check the subject of each affirmative claim, even alongside a disclosed failure."""
    text = ' '.join(text.split()).casefold()
    text = re.sub(r'\bno deviations? from (?:the )?(?:test )?(?:method|procedure)s?\b', '', text)
    for claim in _PASS.finditer(text):
        prefix = text[:claim.start()]
        if re.search(r"(?:\bnot |n['’]t |\bnon[- ]?)$", prefix):
            continue
        # The generated list has already been checked by check_cited_outcomes.
        if (prefix.endswith('the following steps ') and
                text[claim.start():].startswith('met the requirements: group ')):
            yield 'cited'
            continue
        citation = _STEP_PASS.search(prefix.rstrip(' :：') + ' ')
        if not citation:
            yield 'general'
            continue
        group, tokens = citation.groups()
        for token in re.split(r'(?:, | and )(?:step )?', tokens):
            matches = [outcome for row, outcome in zip(rows, outcomes)
                       if row['step_token'].casefold() == token
                       and (not group or (row.get('group_label') or row['group_id']).casefold().removeprefix('group ') == group)]
            yield 'cited' if matches == ['pass'] else 'invalid'


def _check_summary_details(text, details):
    """Manual wording may omit these clauses, but explicit starter facts must still agree."""
    text = ' '.join(text.split()).casefold()
    if details.get('kind') == 'interim':
        cutoffs = re.findall(r'\bas of (\d{4}[-/]\d{1,2}[-/]\d{1,2})\b', text)
        if any(value.replace('/', '-') != details['cutoff_date'] for value in cutoffs):
            raise ValueError('Check the Interim cut-off date against the conclusion.')
    if details.get('kind') == 'retest':
        expected = ' '.join(f"{details['retest_scope']} after {details['change']}".split()).casefold()
        for phrase in re.findall(r'\bthe results for (.+?) are presented in section 6\b', text):
            if ' after ' in phrase and phrase != expected:
                raise ValueError('Check the retest scope and change against the conclusion.')


def selected_rows(coverage, scope):
    if scope is None:
        return coverage['rows']
    selected = {step_key(s) for s in scope}
    rows = [r for r in coverage['rows'] if step_key(r) in selected]
    if not selected or len(selected) != len(scope) or len(rows) != len(scope):
        raise ValueError('Choose distinct current Matrix steps for this conclusion.')
    return rows


def measured_subset(text):
    # Legacy Interim reports can refer exclusively to the measurements that
    # follow. Additional clauses or a broad verdict need their own scope.
    return re.fullmatch(r'(?:the )?(?:following|selected) measured results '
                        r'(?:met|meet|satisfied) (?:their|the) (?:specified )?requirements\.?',
                        ' '.join(text.lower().split())) is not None


def mapping_pending(coverage, rows):
    # Match the adopted scope used for final and Interim delivery. Unscoped
    # mappings cannot be assumed to belong to an unrelated test.
    return any(all(not mapping.get(key) or mapping[key] == row[key] for key in STEP_KEYS)
               for mapping in coverage.get("pending_mappings", ()) for row in rows)


def check_review(text, coverage, rows, details, state, context, *, rules=None, product='', basis=None):
    """Keep human citations available, but do not attest a known contradiction."""
    if not text.strip() or re.search(r'(?i)^\s*DRAFT\b|\[To be confirmed\]', text):
        raise ValueError('Complete the conclusion before confirming its evidence.')
    outcomes = [_outcome(row) for row in rows]
    omitted_failure = any(_outcome(row) == 'fail' for row in coverage['rows'] if row not in rows)
    if omitted_failure:
        raise ValueError('This selection omits a failure. Review the full delivery scope.')
    # A preview does not adopt the new scope. Check the explicit Word citation
    # again if the user changed the selection before confirming the old draft.
    check_cited_outcomes(text, rows, outcomes)
    _check_summary_details(text, details)
    for citation in _SCOPED_ITEMS.findall(' '.join(text.split())):
        if ' / step ' in citation.casefold() and citation.casefold() != ' '.join(_passed_locations(rows, outcomes).split()).casefold():
            raise ValueError('The cited steps differ from the selected scope. Review the conclusion and its evidence.')
    all_claim = re.search(r'\ball (?:the )?(?:specified |applicable )?(?:test(?:ed)? )?'
                          r'(?:items|tests|steps|samples|requirements)\b|(?:全部|所有)(?:测试|试验|项目|步骤|样品)', text, re.I)
    claims = list(_pass_claims(text, rows, outcomes))
    denies_failure = _DENIES_FAILURE.search(text)
    qualified = bool(claims or denies_failure)
    blanket = all_claim or denies_failure or any(c != 'cited' for c in claims)
    if qualified and (not rows or mapping_pending(coverage, rows)):
        raise ValueError('Confirm the Matrix and resolve pending evidence mappings before claiming conformance.')
    if qualified and (reason := mismatch(rows, state, rules or {}, compliance=details.get('kind') != 'measurement')):
        raise ValueError(reason)
    if qualified:
        check_basis(text, rows, coverage['rows'], outcomes, basis, rules or {}, bool(all_claim))
        if (len(rows) < len(coverage['rows']) and blanket and not all_claim
                and not _SCOPED_ITEMS.search(' '.join(text.split()))
                and not measured_subset(text)
                and not re.search(r'\b(?:selected|specified scope|interim)\b', text, re.I)):
            raise ValueError('Identify the selected steps in this partial conclusion.')
    if 'fail' in outcomes and (
            (qualified and blanket) or denies_failure or not _DISCLOSES_FAILURE.search(text)):
        steps = ', '.join(f"{row['group_label']} / {row['step_token']}"
                          for row, outcome in zip(rows, outcomes) if outcome == 'fail')
        raise ValueError(f'Address the failed steps ({steps}) before confirming this conclusion.')
    if 'invalid' in claims:
        raise ValueError('The cited step has no unique applied Pass in the selected scope.')
    scoped_pending = ('pass' in outcomes and not blanket and
                      re.search(r'\b(?:awaiting|pending|ongoing|in progress)\b', text, re.I))
    if qualified and set(outcomes) == {'not_applicable'}:
        raise ValueError('No applicable step has a confirmed pass.')
    if qualified and not scoped_pending and 'pending' in outcomes:
        pending = next(r for r, outcome in zip(rows, outcomes) if outcome == 'pending')
        location = step_locations({pending.get('group_label') or pending['group_id']: [pending['step_token']]})
        raise ValueError(f"Pass is unsupported by unresolved results. Check {location} in Section 6.")
    from .wording_measurements import check_measured_sentence
    return check_measured_sentence(text, state, context, rows, details, product=product, rules=rules)


def evidence_details(service, state, rows, details):
    """A supplement points to a specific current project record and adopted measurement."""
    if not details:
        return {}
    details = {key: value.strip() if isinstance(value, str) else value for key, value in details.items()
               if value and (not isinstance(value, str) or value.strip())}
    if ((details.get('preconditioning_origin') and details.get('kind') != 'measurement')
            or (not details.get('preconditioning_origin') and
                (details.get('received_samples_confirmed') or details.get('sample_ids')))):
        raise ValueError('Use the received sample confirmation only with a preconditioned incoming batch.')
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
    if details['kind'] == 'measurement':
        result_id = details.get('result_id')
        result = next((r for r in state.results if r['result_id'] == result_id and r.get('kind') == 'temperature'), None)
        if (not result
                or sum(result_id in r.get('applied_result_ids', []) for r in rows) != 1):
            raise ValueError('Select a single applied temperature result in this scope.')
        if not any(details.get(k) for k in ('airflow_limit', 'preconditioning', 'preconditioning_origin', 'rise_relation')):
            # Choosing a measured row doesn't require an extra document.
            return {'kind': 'measurement', 'result_id': result_id}
    if not details.get('source_id') or not details.get('locator'):
        raise ValueError('Select the supporting project record and identify its page or location.')
    source = service._source(state, details['source_id'])
    if source.role in {'layout_reference','template','specification'}:
        raise ValueError('A layout or specification cannot confirm executed test conditions.')
    if details['kind'] == 'measurement':
        received_treatment(state, details, result)
    latest = next(s for s in reversed(state.sources) if service._source_family(s) == service._source_family(source))
    if latest.source_id != source.source_id:
        raise ValueError('Choose the latest confirmed version of the supporting record.')
    service.assets.read(state.project_id, source)
    if details['kind'] == 'retest':
        if not details.get('change') or not details.get('retest_scope'):
            raise ValueError('Identify the actual change and retested items.')
        return {k:details[k] for k in ('kind','source_id','locator','change','retest_scope')}
    return {k:v for k,v in details.items() if k in
            {'kind','source_id','locator','result_id','airflow_limit','preconditioning','rise_relation',
             'preconditioning_origin','sample_ids','received_samples_confirmed'}}


def _natural_order(label):
    return tuple((len(part.lstrip('0')), part.lstrip('0')) if part.isdigit() else (0, part.casefold())
                 for part in re.split(r'(\d+)', label))


def _passed_locations(rows, outcomes):
    groups = {}
    for row, verdict in zip(rows, outcomes):
        if verdict == 'pass':
            groups.setdefault(row['group_label'], []).append(row['step_token'])
    return step_locations({label: sorted(groups[label], key=_natural_order)
                           for label in sorted(groups, key=_natural_order)})


def _claims(rows, full, purpose, outcomes):
    if 'pending' in outcomes:
        return 'custom', '', 'Check missing, changed or conflicting Section 6 results before claiming conformance.'
    if 'pass' not in outcomes:
        return 'custom', '', 'No applicable step has a confirmed pass.'
    if not full:
        # A reader of the Word file cannot see the editor's scope selector.
        scope = _passed_locations(rows, outcomes)
        return 'tested_pass', f'successfully completed the tested items ({scope}) and met the specified requirements', ''
    if 'not_applicable' in outcomes or purpose['scenario'] in {'customer','spec_customer'}:
        return 'tested_pass', 'successfully completed the tested items and met the specified requirements', ''
    if purpose['scenario'] in {'section','section_standard'} or purpose['values'].get('section'):
        section = purpose['values'].get('section')
        if not section:
            return 'custom', '', 'Check the applicable section.'
        return 'section_pass', f'successfully completed all test items for Section {section} and met the specified requirements', ''
    if purpose['scenario'] == 'qualification':
        return 'all_pass', 'successfully completed all test items and met the specified requirements', ''
    if (len(rows) == 1 or purpose['scenario'] == 'test') and (test := purpose['values'].get('test_name')):
        return 'single_pass', f'successfully completed the {test} test item and met the specified requirements', ''
    return 'tested_pass', 'successfully completed the tested items and met the specified requirements', ''


def conclusion_facts(state, context, coverage, purpose, *, scope=None, details=None, rules=None):
    rows = selected_rows(coverage,scope)
    selected = [{key:r[key] for key in STEP_KEYS} for r in rows]
    values = conclusion_values(purpose, rows, rules or {})
    facts = dict(scenario='custom', values=values, purpose_scenario=purpose['scenario'], scope=selected)
    if not rows:
        return dict(facts,reason='Confirm the Matrix and apply Section 6 results.')
    if mapping_pending(coverage, rows):
        return dict(facts, reason='Resolve pending evidence mappings for the selected steps.')
    if reason := mismatch(rows, state, rules or {}, compliance=(details or {}).get('kind') != 'measurement'):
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
    thermal = thermal_rows(rows, rules)
    if thermal:
        from .wording_measurements import measurement_facts
        readings, issues = measurement_facts(state, context, rows, details=details, rules=rules)
        values.update(readings)
    if thermal and (len(thermal) == len(rows) or details.get('kind') == 'measurement'
                    or TEMPERATURE_RISE.search(values.get('test_item', ''))):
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
    scenario, clause, reason = _claims(rows, full, dict(purpose, values=values), outcomes)
    if clause:
        values['statement'] = clause
    return dict(facts,scenario=scenario,reason=reason)


def conclusion_options(state, context, info, coverage, templates, *, scope=None, details=None):
    purpose = purpose_facts(info.report, basis_review=info.basis_review)
    facts = conclusion_facts(state,context,coverage,purpose,scope=scope,details=details,rules=matrix_rules(info))
    if not info.basic_confirmed:
        facts['reason'] = 'Confirm Basic Information before using project values.'
    return choose(facts, templates)
