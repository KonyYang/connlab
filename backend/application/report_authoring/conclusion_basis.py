"""Check explicit project references in the final conclusion, not the selected template."""
import re

from .delivery_scope import step_key
from .plan_review import _codes, _REV
from .product_models import same_product_reference
from .project_basis import citation, cited_specs, different_edition
from .wording import _CLAUSE, purpose_facts


def review_basis(info):
    # A specific product clause can corroborate a named test, never a blanket claim.
    facts = purpose_facts(info.report, basis_review=info.basis_review)
    if not facts['reason'] and facts['scenario'] == 'test':
        ref = citation(info.report)
        if ref.scope and not ref.issue:
            facts['named_section'] = ref.section
    return facts


def _clauses(row, rules):
    condition, requirement = rules.get(step_key(row), ('', ''))[:2]
    return {value.casefold() for value in _CLAUSE.findall(' '.join(filter(None, (
        row.get('test_item'), condition, requirement))))}


def _test_name(item):
    return re.sub(r'\s+test(?:ing)?$', '', ' '.join(item.split()), flags=re.I)


def conclusion_values(basis, rows, rules):
    # A planning value, including a nominal ambient temperature, is not an observation.
    values = {k: v for k, v in basis['values'].items()
              if k in ('product', 'test_item', 'specification', 'section', 'test_standard')}
    names = {name.casefold(): name for row in rows if (name := _test_name(row.get('test_item', '')))}
    planned = basis['values'].get('test_name', '')
    if len(names) == 1:
        values['test_name'] = next(iter(names.values()))
    elif planned and basis['scenario'] == 'test' and (not rows or planned.casefold() in names):
        # E.g. the project tests damp heat, with measurements before and after it.
        values['test_name'] = planned
    clauses = set().union(*(_clauses(row, rules) for row in rows))
    if section := values.get('section'):
        clauses.add(section.casefold())
    if len(clauses) > 1:
        values.pop('section', None)
    elif len(clauses) == 1 and 'section' not in values:
        values['section'] = clauses.pop()
    return values


def _check_specification(text, specification):
    codes = _codes(text)
    if not codes and not re.search(r'\bAFCI product specification\b', text, re.I):
        return
    revisions = {v.casefold() for v in _REV.findall(text)}
    current = {v.casefold() for v in _REV.findall(specification)}
    if (not specification or codes != _codes(specification) or len(codes) > 1
            or (revisions and revisions != current)
            or any(different_edition(specification, ref) for ref in cited_specs(text))
            or (not codes and specification.casefold() not in text.casefold())):
        raise ValueError('Check the specification number, revision and date against the current project.')


def check_basis(text, rows, all_rows, outcomes, basis, rules, all_claim):
    """An all-items claim must cover the entire scope it names."""
    text = ' '.join(text.split())
    limited = len(rows) != len(all_rows)
    if all_claim and 'not_applicable' in outcomes:
        raise ValueError('Limit the conclusion to the tested items in the selected scope.')
    for row, outcome in zip(rows, outcomes):
        name = _test_name(row.get('test_item', ''))
        if (outcome != 'pass' and name and re.search(
                rf'(?<!\w){re.escape(name)}(?: test)?(?:\s*[:：]\s*|\s+)pass(?:ed|es)?\b', text, re.I)):
            raise ValueError('Check the named test item against its applied results.')
    if basis is not None:
        values = conclusion_values(basis, rows, rules)
        _check_specification(text, values.get('specification', ''))
        subject = re.search(r'(?:^|[.!?] )The ((?:(?![.!?] ).)+?) successfully completed\b', text, re.I)
        if (subject and values.get('product')
                and subject[1].casefold() not in ('samples', 'tested samples', 'test samples')
                and not same_product_reference(subject[1], values['product'])):
            raise ValueError('Check the product in this conclusion against Basic Information.')
        single = re.search(r'\bsuccessfully completed the (.+?) test item\b', text, re.I)
        if single:
            test = single[1].casefold()
            verdicts = [outcome for row, outcome in zip(rows, outcomes)
                        if _test_name(row.get('test_item', '')).casefold() == test]
            if test != values.get('test_name', '').casefold() or not verdicts:
                raise ValueError('Check the named test item against the selected Matrix steps.')
            if 'fail' in verdicts:
                raise ValueError(f'The named test item ({single[1]}) has a failed step. Describe the exception.')
            if 'not_applicable' in verdicts:
                raise ValueError(f'The named test item ({single[1]}) includes N/A. Limit the claim to tested items.')
            if set(verdicts) != {'pass'}:
                raise ValueError(f'Check the named test item ({single[1]}). A verified Pass in Word is missing.')

        # "See Section 6" is a report cross-reference, not a qualification clause.
        scope = re.sub(r'\b(?:see|in|refer to|as shown in) section 6\b(?!\.\d)', '', text, flags=re.I)
        if re.search(r'\b(?:section|clause)\b', scope, re.I):
            citations = {c.casefold() for c in _CLAUSE.findall(scope)}
            expected = values.get('section', '')
            if single and not all_claim and not limited and not expected:
                expected = basis.get('named_section', '')
            if not citations or citations != {expected.casefold()}:
                raise ValueError('Check the specified section against Basic Information and the Matrix.')
            if limited and all_claim:
                # Partial release can only claim a whole clause with explicit step ownership.
                covered = {step_key(row) for row in rows}
                limited = any(not _clauses(row, rules) or
                              (step_key(row) in covered) != bool(citations & _clauses(row, rules))
                              for row in all_rows)
        elif all_claim and (values.get('section') or basis['scenario'] in {'section', 'section_standard'}):
            raise ValueError('Use the specified section or limit the conclusion to the tested items.')
    if all_claim and limited:
        raise ValueError('Limit the conclusion to the tested items in the selected scope.')
