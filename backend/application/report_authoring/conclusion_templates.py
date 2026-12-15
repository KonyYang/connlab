"""Editable conclusion sentences. A reusable phrase does not establish a verdict."""
import re


_OBJECTS = {
    'tested_pass': 'the tested items',
    'all_pass': 'all test items',
    'section_pass': 'all test items for Section {{section}}',
    'single_pass': 'the {{test_name}} test item',
}
_CLAUSES = {
    kind: 'successfully completed ' + target + ' and met the specified requirements'
    for kind, target in _OBJECTS.items()
}
_CLAUSES['post_treatment'] = 'was {{max_rise}}'
_ORDINARY = {
    'tested_pass': 'Tested items',
    'all_pass': 'All test items',
    'section_pass': 'Section',
    'single_pass': 'Single test',
}
_TITLES = {
    'measured': 'Temperature rise',
    'measured_airflow': 'Temperature rise · Airflow',
    'post_treatment': 'Temperature rise · Preconditioning',
    'exception': 'Exceptions', 'retest': 'Retest', 'interim': 'Interim',
}
_TOKEN = re.compile(r'\{\{([a-z_]+)\}\}')
_MEASURED = {'measured', 'measured_airflow', 'post_treatment'}
_LEGACY_UNITS = re.compile(
    r'(\{\{(?:max_rise|ambient)\}\})[ \t\u00a0]*(?:°C|℃)(?!\w)'
    r'|(\{\{current\}\})[ \t\u00a0]*A(?!\w)'
    r'|(\{\{airflow_limit\}\})[ \t\u00a0]*m/s(?!\w)')
_ALL_TESTS = re.compile(r'\ball (?:the )?(?:specified |applicable )?(?:test items|tests)\b', re.I)
_SAMPLE_SUBJECT = re.compile(r'(?:the )?(?:\{\{product\}\}|(?:tested )?samples) ', re.I)
_SHORT_COMPLIANCE = re.compile(
    r'(?:met|satisfied|complied with|conformed to) (?:the )?(?:(?:specified|applicable) )?requirements'
    r'(?: of (?:afci product specification )?\{\{specification\}\})?[.!]?', re.I)
_SPECIFIED_AMBIENT = re.compile(
    r'\b(?:prescribed|nominal|specified|required|target|setpoint|elevated)\b[^,.\n]{0,60}\{\{ambient\}\}'
    r'|\{\{ambient\}\}\s+(?:prescribed|nominal|specified|required|target|setpoint|elevated)\s+ambient\b', re.I)


def visible_text(text, scenario):
    """Project old statement fields without rewriting saved versions or their sources."""
    if scenario in _CLAUSES:
        return text.replace('{{statement}}', _CLAUSES[scenario])
    return text


def editable(item):
    if item.get('chapter') != 2 or item.get('legacy'):
        return item
    text = visible_text(item['text'], item['scenario'])
    return dict(item, text=text) if text != item['text'] else item


def title(text, scenario, used):
    text = visible_text(text, scenario)
    if scenario in _ORDINARY:
        base = _ORDINARY[scenario]
        if scenario == 'tested_pass' and re.match(r'(?i)the samples\b', text):
            base = 'Samples'
        elif scenario == 'tested_pass' and 'the test items' in text.lower():
            base = 'Test items'
        base += ' · Specification' if '{{specification}}' in text else ' · Short'
    else:
        base = _TITLES.get(scenario, 'Other wording')
        if scenario == 'post_treatment' and '{{ambient}}' not in text:
            base += ' · Short'
    name = base
    number = 1
    while name.casefold() in used and used[name.casefold()] != text.casefold():
        number += 1
        name = f'{base} ({number})'
    return name


def _tested_scope(values):
    match = re.search(r'tested items \((Group .+)\) and met', values.get('statement', ''))
    return match[1] if match else None


def for_reuse(text, values):
    """Keep the sentence but remove data belonging to the current report only."""
    fields = dict(values)
    # Strip only the exact citation injected for this report. Unrelated group
    # references must still be flagged by the normal project-specific checks.
    if scope := _tested_scope(values) or values.get('confirmed_scope'):
        text = text.replace(' (' + scope + ')', '')
    kind = claim_kind(text)
    measurement = 'temperature rise' in text.casefold()
    if kind or measurement:
        fields.pop('statement', None)
    if kind == 'single_pass':
        # Replace 'damp heat', not the longer 'damp heat test' in 'damp heat test item'.
        fields.pop('test_item', None)
    if measurement:
        # This is the physical quantity, not a project-specific test name.
        fields.pop('test_item', None)
        fields.pop('test_name', None)
    return text, fields


def claim_kind(text):
    """Recognize the scope in the sentence after removing project-specific values."""
    body = ' '.join(text.lower().split())
    if _ALL_TESTS.search(body):
        if '{{section}}' in body or re.search(r'\b(?:section|clause)\s*\d', body):
            return 'section_pass'
        return 'all_pass'
    subject = _SAMPLE_SUBJECT.match(body)
    if subject and _SHORT_COMPLIANCE.fullmatch(body, subject.end()):
        return 'tested_pass'
    if re.search(r'\b(?:tested items|the test items|tests (?:performed|conducted))\b', body):
        return 'tested_pass'
    if re.search(r'\btest item\b', body):
        return 'single_pass'
    return None


def fixed_claim(text, scenario):
    """Only reusable subjects and matching scope can supply a fixed compliance sentence."""
    if scenario not in _ORDINARY or '{{statement}}' in text or scenario != claim_kind(text):
        return False
    body = ' '.join(text.split())
    if not (_SAMPLE_SUBJECT.match(body) or _ALL_TESTS.match(body)):
        return False
    if ('{{section}}' in text) != (scenario == 'section_pass'):
        return False
    if scenario == 'single_pass' and not {'test_item', 'test_name'}.intersection(_TOKEN.findall(text)):
        return False
    return bool(re.search(r'\b(?:met|passed|complied|conformed|satisfied|completed)\b', text, re.I))


def normalize_units(text, scenario):
    if scenario in _MEASURED:
        # Section 6 supplies the complete reading. Keep the original library text intact.
        return _LEGACY_UNITS.sub(lambda match: match[match.lastindex], text)
    return text


def _measurement_scope(text, scenario, values):
    text = normalize_units(text, scenario)
    if (scenario in _MEASURED and values.get('confirmed_scope') and values.get('max_rise')
            and '{{confirmed_scope}}' not in text):
        return text.rstrip('.') + ' ({{confirmed_scope}}).'
    return text


def for_generation(text, scenario, values):
    """Only use the current evidence clause for automatic compliance drafts.

    A manual variant can be used explicitly. It cannot override the clause or
    remove a partial-scope citation when the document is generated unattended.
    """
    if scenario in _MEASURED:
        if _SPECIFIED_AMBIENT.search(text):
            return None
        return _measurement_scope(text, scenario, values)
    if scenario not in _ORDINARY or '{{statement}}' in text:
        return text
    if _CLAUSES[scenario] in text:
        candidate = text.replace(_CLAUSES[scenario], '{{statement}}', 1)
        if re.fullmatch(r'The (?:\{\{product\}\}|samples) \{\{statement\}\}'
                        r'(?: of AFCI product specification \{\{specification\}\})?\.', candidate):
            return candidate
    return None


def drafts(context, *, confirmed, basis_review):
    """Manual previews may be incomplete, even when no automatic choice is safe."""
    values = dict(context['values'])
    if not confirmed:
        for key in ('product', 'specification', 'test_item', 'test_name', 'section', 'test_standard'):
            values.pop(key, None)
    if basis_review or len(re.findall(r'GS[-\s]', values.get('specification', ''), re.I)) > 1:
        for key in ('specification', 'section', 'test_standard'):
            values.pop(key, None)
    scope = _tested_scope(values)
    if scope and context['scenario'] == 'tested_pass':
        values['confirmed_scope'] = scope
    if context['scenario'] not in {'exception', 'interim', 'retest'}:
        values.pop('statement', None)
    context['draft_values'] = values
    for option in context['templates']:
        text = _measurement_scope(option['text'], option['scenario'], values)
        if scope and option.get('rendered') and option['scenario'] == 'tested_pass':
            text = text.replace('the tested items', 'the tested items ({{confirmed_scope}})', 1)
        if text != option['text']:
            option['draft_text'] = text
        if basis_review:
            # Keep the editable pattern and verified fields for explicit use.
            # A disputed basis must not yield a precomposed Chapter 2 claim.
            option.pop('draft', None)
            continue
        fields = dict(values)
        if _SPECIFIED_AMBIENT.search(text):
            fields.pop('ambient', None)
        if option['scenario'] != context['scenario']:
            fields.pop('statement', None)
        if ('AFCI product specification' in text and
                not re.match(r'(?:GS[- ]|AFCI\b)', fields.get('specification', ''), re.I)):
            fields.pop('specification', None)
        option['draft'] = _TOKEN.sub(lambda m: fields.get(m[1], m[0]), text)
