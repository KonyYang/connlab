"""Extract an editable Purpose without transferring facts from an older report."""
import re

from .wording import preview_template


NON_REPORT = re.compile(r'(?:application[ _-]*form|appendi[xc]|test[ _-]*records?|matrix|申请表|测试记录|附录)', re.I)

# Unlike an approved template, unreviewed history cannot carry arbitrary fixed
# prose. Limit substitutions to known report expressions. Unknown details must
# be filled by the author, even when no numeric identifier is present.
_FIXED = frozenset("""
    this report summarizes the conducted on to assess conformance afci product specification
    and in accordance with section for testing according evaluate at elevated
    an ambient temperature of airflow lower than below after was performed
""".split())
_SLOT = re.compile(r'\{\{(?:product|test_item|specification|section|test_standard|ambient|airflow_limit|'
                   r'preconditioning|thermal_test|thermal_subject|customer_basis|combined_customer_basis|'
                   r'general_specification|combined_specification)\}\}')
_INTRODUCTION = re.compile(
    r'^This report summarizes (?:the )?(?:\{\{test_item\}\}|qualification test(?:ing)?) '
    r'conducted on \{\{product\}\}', re.I)
_CUSTOMER = re.compile(r"\b(?:the )?customer['’]s special requirements\b", re.I)
_CHECK = 'Check the project-specific details in the original and fill in the marked fields.'


def _specific_fields(text, scenario):
    text = re.sub(r'(?i)qualification test(?:ing)?(?= conducted on )', '{{test_item}}', text)
    if scenario in ('temperature', 'preconditioned'):
        text = text.replace('{{test_item}}', '{{thermal_test}}')
        text = re.sub('temperature rise', '{{thermal_subject}}', text, flags=re.I)
        # An adopted measurement does not establish a prescribed elevated setpoint.
        text = re.sub(r'at \{\{ambient\}\} (?:elevated )?ambient temperature',
                      'at an ambient temperature of {{ambient}}', text, flags=re.I)
    if scenario == 'spec_customer':
        text = text.replace('{{specification}}', '{{combined_specification}}')
        return _CUSTOMER.sub('{{combined_customer_basis}}', text)
    if '{{section}}' not in text:
        text = text.replace('{{specification}}', '{{general_specification}}')
    return _CUSTOMER.sub('{{customer_basis}}', text)


def _sentence(text):
    # Missing section separators and non-GS AFCI identifiers occur in earlier editions.
    text = re.sub(r'(?<=\d)(?=with testing according to)', ' ', text, flags=re.I)
    text = re.sub(r'(?i)(?<=product specification )S-RPS-\d+\s*(?:\([^)]*\))?', '{{specification}}', text)
    proposal = preview_template(1, text, 'auto', {}, [])
    pattern = proposal['text']
    if not _INTRODUCTION.match(pattern):
        return '', 'custom'
    pattern = _specific_fields(pattern, proposal['scenario'])
    fixed = _SLOT.sub(' ', pattern).casefold()
    if (re.search(r"[^a-z\s.,]", fixed)
            or set(re.findall(r'[a-z]+', fixed)) - _FIXED
            or pattern.count('{{product}}') != 1):
        return '', 'custom'
    return pattern, proposal['scenario']


def historical_purpose(original):
    """Keep the source sentence where possible. Isolate an extra lot note or unknown paragraph."""
    missing = 0
    scenario = 'custom'
    lines = []
    for paragraph in original.split('\n'):
        if not paragraph.strip():
            lines.append('')
            continue
        text = paragraph.strip()
        pattern, kind = _sentence(text)
        if not pattern:
            # A project-specific addendum need not lose a recognized first sentence.
            # A revision such as "(Rev. A 12/31/2025)" is not a sentence break.
            ends = re.finditer(r'\([^()]*\)|\.(?=\s+[A-Z])', text)
            first = next((m.end() for m in ends if m[0] == '.'), None)
            if first:
                pattern, kind = _sentence(text[:first])
            if not pattern and re.match(r'(?i)^This report summarizes .+? conducted on ', text):
                pattern = 'This report summarizes the {{test_item}} conducted on {{product}}'
            missing += 1
            detail = '{{detail}}' if missing == 1 else '{{detail_%d}}' % missing
            pattern = (pattern + ' ' + detail).strip()
        if scenario == 'custom':
            scenario = kind
        lines.append(pattern)
    return dict(text='\n'.join(lines), scenario=scenario, warnings=[_CHECK] if missing else [])
