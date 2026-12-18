"""Reusable language belongs to a scenario. Values and verdicts belong to the current report."""
from difflib import SequenceMatcher
import re

from . import conclusion_templates as conclusions
from .purpose_titles import wording_title
from .purpose_wording import purpose_specification, PENDING

SCENARIOS = {
    "qualification": "Qualification",
    "test": "Test to specification",
    "section": "Specified section",
    "section_standard": "Section and test standard",
    "spec_customer": "Specification + customer requirements",
    "customer": "Customer requirements only",
    "temperature": "Temperature rise",
    "preconditioned": "After preconditioning",
    "interim": "Interim",
    "retest": "Retest",
    "all_pass": "All applicable items passed",
    "tested_pass": "Tested items passed",
    "section_pass": "Section passed",
    "single_pass": "Single test passed",
    "measured": "Measured temperature rise",
    "measured_airflow": "Temperature rise with airflow",
    "post_treatment": "Result after preconditioning",
    "exception": "Exception",
    "custom": "Other wording"
}
LABELS = {
    "product": "Product",
    "test_item": "Test item",
    "specification": "Specification",
    "section": "Section",
    "test_standard": "Test standard",
    "group_scope": "Matrix groups",
    "preconditioning": "Preconditioning",
    "ambient": "Ambient temperature",
    "airflow_limit": "Airflow limit",
    "current": "Current",
    "max_rise": "Maximum rise",
    "cutoff_date": "Cut-off date",
    "statement": "Evidence statement",
    "test_name": "Test name",
    "requirement": "Requirement",
    "affected_test": "Affected test",
    "confirmed_scope": "Confirmed scope",
    "retest_scope": "Retest scope",
    "change": "Change"
}
PURPOSE = {'qualification', 'test', 'section', 'section_standard', 'spec_customer',
           'customer', 'temperature', 'preconditioned'}
CONCLUSION = {'all_pass', 'tested_pass', 'section_pass', 'single_pass',
              'measured', 'measured_airflow', 'post_treatment', 'exception'}
SHARED = {'custom', 'interim', 'retest'}

_BASE = 'This report summarizes the {{test_item}} conducted on {{product}}'
_SPEC = ' to assess conformance to AFCI product specification {{specification}}'
_CUSTOMER = 'the customer’s special requirements'
_QUAL = 'This report summarizes the qualification testing conducted on {{product}}'
_TEMP = 'The maximum temperature rise of the {{product}} was {{max_rise}} at {{current}}'
_AMBIENT = ', with an ambient temperature of {{ambient}}'
# A statement is an evidence-bound clause, never the historic verdict.
_SEEDS = (
    ('p01', 'qualification', _QUAL + _SPEC + '.'),
    ('p-method', 'test', 'This report summarizes the {{test_name}} testing ({{group_scope}}) conducted on '
     '{{product}} to assess conformance to {{test_standard}} and AFCI product specification '
     '{{specification}} Section {{section}}.'),
    ('p02', 'test', _BASE + _SPEC + '.'),
    ('p03', 'section', _QUAL + ' in accordance with Section {{section}} of AFCI product specification {{specification}}.'),
    ('p04', 'section_standard', _QUAL + _SPEC + ' for Section {{section}} with testing according to {{test_standard}}.'),
    ('p05', 'spec_customer', _BASE + _SPEC + ' and ' + _CUSTOMER + '.'),
    ('p06', 'customer', _BASE + ' to assess conformance to ' + _CUSTOMER + '.'),
    ('p07', 'temperature', _BASE + ' at an ambient temperature of {{ambient}} in accordance with ' + _CUSTOMER + '.'),
    ('p08', 'preconditioned', _BASE + ' after {{preconditioning}} in accordance with ' + _CUSTOMER + '.'),
    ('p-named', 'test', _BASE + ' in accordance with {{specification}}.'),
    ('p-clause', 'section', _BASE + ' in accordance with Section {{section}} of {{specification}}.'),
    ('c02', 'tested_pass', 'The {{product}} {{statement}} of AFCI product specification {{specification}}.'),
    ('c01', 'all_pass', 'The {{product}} {{statement}} of AFCI product specification {{specification}}.'),
    ('c02-short', 'tested_pass', 'The {{product}} {{statement}}.'),
    ('c05', 'tested_pass', 'The samples {{statement}}.'),
    ('c03', 'section_pass', 'The {{product}} {{statement}} of AFCI product specification {{specification}}.'),
    ('c04', 'single_pass', 'The {{product}} {{statement}} of AFCI product specification {{specification}}.'),
    ('c06-short', 'measured', _TEMP + _AMBIENT + '.'),
    ('c06', 'measured_airflow', _TEMP + _AMBIENT + ' and airflow below {{airflow_limit}}.'),
    ('c07', 'post_treatment', 'After {{preconditioning}}, the maximum temperature rise of the {{product}} '
                               '{{statement}} at {{current}}' + _AMBIENT + '.'),
    ('c07-short', 'post_treatment', 'The maximum temperature rise was {{max_rise}} when the {{product}} '
                                   'after {{preconditioning}} exposure were energized at {{current}}.'),
    ('c-interim', 'interim', 'As of {{cutoff_date}}, {{statement}}'),
    ('c-exception', 'exception', '{{statement}}'),
    ('c-retest', 'retest', 'The results for {{retest_scope}} after {{change}} are presented in Section 6. {{statement}}'),
    ('p-retest', 'retest', 'This report summarizes the retesting of {{product}} for {{retest_scope}} following {{change}}.'),
    ('p-interim', 'interim', 'This interim report summarizes the selected tests performed on {{product}} as of {{cutoff_date}}.'),
)


def seed_templates(chapter):
    prefix = 'p' if chapter == 1 else 'c'
    templates = []
    for code, scenario, text in _SEEDS:
        if chapter not in (1, 2) or not code.startswith(prefix):
            continue
        suffix = {'c05': ' · concise', 'p-named': ' · named specification',
                  'p-clause': ' · named specification'}.get(code, '')
        name = SCENARIOS[scenario] + suffix
        item = dict(id='seed-'+code, chapter=chapter, scenario=scenario, version=1,
                    name=name, text=text, source_title='ConnLab', source_name='', source_sha256='',
                    conditions=scenario, rows=None, layout=None, preferred=False, uses=0)
        if chapter == 1:
            item.update(name=purpose_template_name(text, scenario, templates), name_aliases=[name])
        else:
            item.update(name=conclusions.title(text, scenario, {}), name_aliases=[name])
        templates.append(item)
    return templates


_TOKEN = re.compile(r'\{\{([a-z_]+)\}\}')
_CUSTOM = re.compile(r"\bcustomer(?:['’]s)?[\s-]+(?:(?:specific|special|additional)\s+)?(?:requirements?|requests?|testing|specifications?|tests?)\b", re.I)
_CLAUSE = re.compile(r'\b(?:section|clause)\s*(\d+(?:\.\d+)*[a-z]?)\b', re.I)
_STANDARD = re.compile(r'\b(?:IEC|EIA|ISO|EN|SAE)\s*[\d.-]+(?:\s*[-:]\s*\d+)?\b', re.I)
POSITIVE_CLAIM = re.compile(
    r'\b(?:pass(?:ed|es)?|met|meets|success(?:ful(?:ly)?)?|succeed(?:s|ed)?|fulfil(?:ls?|s|led)?|compl(?:y|ies|iant|ied)|conform(?:s|ed)?|'
    r'in (?:full |complete |strict )?(?:compliance|conformance|conformity)|no deviations?|'
    r'qualified|approved|satisf(?:ies|ied|actory)|acceptable|within (?:the )?limits?|no failures?)\b', re.I)
_VERDICT = re.compile(
    r'\b(?:fail(?:ed|s|ures?)?|meet(?:ing)?|above the limit|below the limit|not applicable|'
    r'completed|on[\s-]?going|in progress|exceed(?:ed|s)?)\b', re.I)
_FACT = re.compile(r'(?<![A-Za-z])(?:GS[-\s]|DL-)|\d|°|≤|≥|\[.+?\]|\b(?:TBD|DRAFT|N/A|to be confirmed)\b', re.I)


# The result is supplied by the selected evidence. In exceptional and numerical
# conclusions an open-ended fixed sentence must never supply a second verdict.
_NEUTRAL = set("""a an the of as on for and or to from with by at in under after following before
    are is has have been was were be this these that those its their section group step sample samples
    tested test tests testing items retest retested retesting interim selected results result observed
    measured recorded specified measurement measurements shown given presented summarized reported
    below listed described see report details based evidence available scope date up through
    current ambient temperature rise maximum limit airflow air flow less than highest value values
    summary condition conditions change changes revised according readings data during applied
    when exposure energized lower elevated rises""".split())

_COMPLIANCE = _NEUTRAL | set("""all completed successfully passed met complied conformed satisfied requirements
    requirement specification specifications afci product item applicable performance criteria stated per
    prescribed relevant conducted performed accordance clause standard standards
    customer special s fully outlined defined evaluation evaluations meet""".split())


def validate_template(chapter, text, scenario):
    problems = []
    if chapter not in (1, 2) or scenario not in (PURPOSE if chapter == 1 else CONCLUSION) | SHARED:
        return ['Choose a scenario for this chapter.']
    if chapter == 2:
        text = conclusions.normalize_units(text, scenario)
    tokens = set(_TOKEN.findall(text))
    fixed = _TOKEN.sub(' ', text)
    if not text.strip() or '{' in fixed or '}' in fixed or tokens - LABELS.keys():
        problems.append('Enter reusable wording with recognized variables.')
    if _FACT.search(re.sub(r'\bSection 6\b', '', fixed, flags=re.I)):
        problems.append('Replace project numbers, conditions or values with variables or exclude them.')
    if scenario in {'customer','spec_customer','temperature','preconditioned'} and not (
            {'test_item', 'test_name'} & tokens or re.search(r'temperature rise', fixed, re.I)):
        problems.append('Use the current test item or test name.')
    fixed_claim = chapter == 2 and conclusions.fixed_claim(text, scenario)
    compliance = scenario in {'tested_pass', 'all_pass', 'section_pass', 'single_pass'}
    if compliance and set(re.findall(r'[^\W\d_]+', fixed.casefold())) - _COMPLIANCE:
        problems.append('Replace project-specific names and test conditions with fields.')
    if not fixed_claim and (POSITIVE_CLAIM.search(fixed) or _VERDICT.search(fixed)):
        problems.append('A verdict or status must come from the current evidence.')
    if re.search(r'\b(?:customer|client)\b', _CUSTOM.sub('', fixed), re.I):
        problems.append('Exclude customer names and project-specific references.')
    if (re.search(r'\b[A-Za-z]*[a-z][A-Z]\w*|\b(?:lot|batch|serial|part\s*(?:number|no\.?))\s+[\w-]+', fixed)
            or re.search(r'\b(?:[A-Z][a-z]+\s+)+(?:Connector|Housing|Cable|Assembly|Series)\b', fixed)):
        problems.append('Remove the product, lot or part identifier, or use a project variable.')
    if chapter == 2 and scenario in {'exception', 'interim', 'retest', 'measured', 'measured_airflow', 'post_treatment'}:
        words = set(re.findall(r'[^\W\d_]+', fixed.casefold()))
        if words - _NEUTRAL:
            problems.append('Keep only neutral wording. Use the current evidence for outcomes and exceptions.')
    if chapter == 1 and scenario != 'custom' and 'product' not in tokens:
        problems.append('Use the current product variable for this project.')
    if chapter == 1 and scenario in {'qualification','test','section','section_standard'} and _CUSTOM.search(fixed):
        problems.append('Choose the scenario that includes the customer requirements.')
    if scenario == 'test' and not {'test_item', 'test_name'} & tokens:
        problems.append('Use the current test item or test name.')
    if scenario == 'retest' and not {'retest_scope','change'} <= tokens:
        problems.append('Include the retested scope and change.')
    if scenario == 'interim' and 'cutoff_date' not in tokens:
        problems.append('Include the Interim cut-off date.')
    if scenario == 'tested_pass' and re.search(r'\ball\b', fixed, re.I):
        problems.append('Limit the claim to the tested items.')
    if scenario in {'preconditioned','post_treatment'} and 'preconditioning' not in tokens:
        problems.append('Include the verified preconditioning.')
    if chapter == 1 and tokens - {'product','test_item','test_name','specification','section','test_standard','group_scope',
                                'preconditioning','ambient','airflow_limit','retest_scope','change','cutoff_date'}:
        problems.append('Choose only project purpose fields for this chapter.')
    if (chapter == 2 and scenario not in {'custom','measured','measured_airflow','post_treatment'}
            and 'statement' not in tokens and not fixed_claim):
        problems.append('Add the evidence statement variable for this conclusion.')
    if scenario == 'post_treatment' and 'statement' not in tokens and not {'max_rise','current'} <= tokens:
        problems.append('Include the measured rise and current after preconditioning.')
    if chapter == 2 and re.search(r'[<>]\s*\{\{max_rise\}\}', text):
        problems.append('Include the comparison in the verified maximum rise field.')
    if chapter == 2 and scenario in {'measured', 'measured_airflow'}:
        required = {'max_rise','current','ambient'} | ({'airflow_limit'} if scenario=='measured_airflow' else set())
        if not required <= tokens:
            problems.append('Include the measurement and its current and ambient conditions.')
    if scenario == 'customer' and 'specification' in tokens:
        problems.append('Customer-only wording cannot also cite a product specification.')
    if scenario in {'spec_customer','section','section_standard','qualification','test'} and 'specification' not in tokens:
        problems.append('Add the specification variable.')
    if scenario in {'section','section_standard'} and 'section' not in tokens:
        problems.append('Add the section variable.')
    if scenario == 'section_standard' and 'test_standard' not in tokens:
        problems.append('Add the test standard variable.')
    if scenario in {'customer','spec_customer'} and not _CUSTOM.search(fixed):
        problems.append('Include the customer requirements in the wording.')
    return problems


def _replace_fields(text, values):
    grouped = {}
    for name, value in values.items():
        if name in LABELS and isinstance(value,str) and value.strip() and value != PENDING:
            grouped.setdefault(value.strip().casefold(), []).append(name)
    if not grouped:
        return text
    pattern = re.compile(r'(?<![\w{])(?:'+'|'.join(re.escape(key) for key in sorted(grouped,key=len,reverse=True))+r')(?![\w}])', re.I)

    def substitute(match):
        names = grouped.get(match[0].casefold(), [])
        if set(names) == {'test_name','test_item'}:
            names = ['test_item']
        return '{{'+names[0]+'}}' if len(names)==1 else match[0]

    return pattern.sub(substitute, text)


def _infer(chapter, text, *, placeholders=None):
    low = text.casefold()
    tokens = set(_TOKEN.findall(placeholders if placeholders is not None else text))
    if 'interim' in low or 'in progress' in low:
        return 'interim'
    if 'retest' in low or 're-test' in low:
        return 'retest'
    if chapter == 2:
        if 'cutoff_date' in tokens:
            return 'interim'
        if 'retest_scope' in tokens:
            return 'retest'
        if 'statement' in tokens:
            return 'exception'
        if 'temperature rise' in low or 'max_rise' in tokens:
            if 'after ' in low or 'preconditioning' in tokens:
                return 'post_treatment'
            return 'measured_airflow' if 'airflow' in low else 'measured'
        if 'did not' in low or 'failed' in low:
            return 'exception'
        return conclusions.claim_kind(text) or 'custom'
    if 'after ' in low and 'temperature rise' in low:
        return 'preconditioned'
    if _CUSTOM.search(low):
        if 'temperature rise' in low and 'ambient' in low:
            return 'temperature'
        return 'spec_customer' if 'product specification' in low or 'specification' in tokens else 'customer'
    if {'group_scope', 'test_standard', 'section'} <= tokens:
        return 'test'
    if _CLAUSE.search(low) or 'section' in tokens:
        return 'section_standard' if _STANDARD.search(low) or 'test_standard' in tokens else 'section'
    if 'qualification' in low:
        return 'qualification'
    return 'test' if 'conducted on' in low else 'custom'


def _historical(chapter, text, scenario):
    """Only treat positively recognized report forms as historical candidates."""
    if re.search(r'product specification\s+customer', text, re.I):
        return text, ['Customer-specific testing is not a product specification. Check the basis.']
    if chapter == 1:
        before = text
        text = re.sub(r'(?i)(conducted on )(.+?)(?= to (?:assess|evaluate)| at (?:an )?ambient temperature| after | in accordance)',
                      r'\1{{product}}', text)
        if before == text:
            return text, ['Check the product and purpose in this historical sentence.']
        if scenario != 'qualification' and not re.search(r'\bqualification\b',text,re.I):
            text = re.sub(r'(?i)(summarizes (?:the )?).+?(?= conducted on )',r'\1{{test_item}}',text)
        text = re.sub(r'(?i)\bGS\s*-\s*[\d-]+\s*(?:\([^)]*\))?', '{{specification}}', text)
        text = _CLAUSE.sub('Section {{section}}', text)
        text = _STANDARD.sub('{{test_standard}}', text)
        if scenario in {'temperature','preconditioned'}:
            text = re.sub(r'(?i)[\d.]+\s*°C', '{{ambient}}', text)
            text = re.sub(r'(?i)\d+(?:\.\d+)?\s*m/s', '{{airflow_limit}}', text)
            text = re.sub(r'(?i)after .+?(?= in accordance|\. Testing)', 'after {{preconditioning}}', text)
        return text, []
    if scenario in {'measured','measured_airflow','post_treatment'}:
        if not re.search(r'\d\s*°C',text,re.I):
            return text, ['Check the measured value and unit.']
        candidate = next(t for t in seed_templates(2) if t['scenario']==scenario)
        return candidate['text'], (['Verify the comparison and preconditioning.'] if scenario=='post_treatment' else [])
    recognized = re.fullmatch(
        r'(?is)The (.+?) (?:successfully )?completed (?:all |the )?.*?items?.*? and met the specified requirements'
        r'( of (?:the )?AFCI product specification\s+GS[-\s].*?)?\.?', text.strip())
    if not recognized:
        return text, ['Review historical claims before using this wording.']
    subject = 'samples' if recognized[1].lower() == 'samples' else '{{product}}'
    citation = ' of AFCI product specification {{specification}}' if recognized[2] else ''
    return 'The '+subject+' {{statement}}'+citation+'.', []


def purpose_template_key(text):
    """Normalize Word typography without flattening paragraphs, soft breaks or fields."""
    text = text.strip().casefold().replace('’', "'").replace('\r\n', '\n')
    text = re.sub(r'[ \t\u00a0\u202f]+', ' ', text)
    return re.sub(r' (?=[,.;:!?](?:\s|$))', '', text)


def purpose_template_name(text, scenario, templates, version_of=None):
    used = {}
    key = purpose_template_key(text)
    for item in templates:
        if item.get('chapter') != 1 or not item.get('name'):
            continue
        if item['scenario'] == scenario and purpose_template_key(item['text']) == key:
            return item['name']
        if not version_of or item.get('id') != version_of:
            used[item['name'].casefold()] = item['text'].casefold()

    return purpose_body_title(text, scenario, used)


def purpose_body_title(text, scenario, used):
    # A title can describe fields without changing eligibility for automatic use.
    kind = _infer(1, text) if scenario == 'custom' else scenario
    fixed = ' '.join(_TOKEN.sub('…', text).casefold().split())
    return wording_title(fixed, set(_TOKEN.findall(text)), kind, bool(_CUSTOM.search(fixed)), used)


_OLD_SUFFIX = re.compile(r'(?: · (?:named specification|airflow limit|ambient temperature|test item))?(?: \(\d+\))?$')


def project_earlier_purpose_titles(entries):
    """Keep original versions intact. Only reinterpret old category labels in the current list."""
    used, earlier = {}, []
    for item in entries:
        if item.get('legacy'):
            continue
        if (not item.get('auto_name') and not item['id'].startswith('seed-')
                and _OLD_SUFFIX.sub('', item['name']) in SCENARIOS.values()):
            earlier.append(item)
        elif item['status'] == 'available':
            used[item['name'].casefold()] = item['text'].casefold()

    # The whole collection shares one name index. Avoid rescanning and
    # normalizing every previous body for each old row on every keystroke.
    for item in earlier:
        title = purpose_body_title(item['text'], item['scenario'], used)
        if title != item['name']:
            item['name_aliases'] = [*item.get('name_aliases', []), item['name']]
            item['name'] = title
        if item['status'] == 'available':
            used[title.casefold()] = item['text'].casefold()


def preview_template(chapter, text, scenario, values, templates, *, version_of=None, historical=None):
    if historical is None:
        historical = chapter == 1 and not values and scenario in ('auto', None, '')
    if not historical:
        fields = {name.casefold(): '{{' + key + '}}' for key, name in LABELS.items()}
        fields['temperature rise test'] = '{{test_item}}'
        fields['test subject'] = '{{test_name}}'
        text = re.sub(r'\[Enter ([a-z -]+)\]', lambda m: fields.get(m[1].casefold(), m[0]), text, flags=re.I)
        if chapter == 2:
            text, values = conclusions.for_reuse(text, values)
            templates = [conclusions.editable(item) for item in templates]
    # Project values identify the template fields. Keep the original trial wording
    # for distinguishing qualification, temperature rise, interim and retest.
    redacted = None if historical else _replace_fields(text, values)
    if not scenario or scenario == 'auto':
        kind = text
        if chapter == 1 and not historical:
            kind = re.sub(r'\{\{(test_item|test_name)\}\}',
                          lambda match: values.get(match[1]) or match[0], text)
        scenario = _infer(chapter, redacted if chapter == 2 and not historical else kind, placeholders=redacted)
    if scenario not in SCENARIOS:
        scenario = 'custom'
    if historical:
        redacted, concerns = _historical(chapter, text, scenario)
    else:
        concerns = []
    warnings = concerns + validate_template(chapter, redacted, scenario)
    name = SCENARIOS[scenario]
    if chapter == 1:
        name = purpose_template_name(redacted, scenario, templates, version_of)
    else:
        used = {item['name'].casefold(): item['text'].casefold() for item in templates
                if item.get('id') != version_of and item.get('name')}
        name = conclusions.title(redacted, scenario, used)
    result = {'text':redacted, 'name':name, 'scenario':scenario, 'warnings':warnings}
    same = [item for item in templates if item.get('scenario') == scenario and item.get('chapter') == chapter]
    normalize = lambda value: ' '.join(value.split()).casefold()
    matches = [(SequenceMatcher(None, normalize(redacted), normalize(item['text'])).ratio(), item) for item in same]
    if matches:
        ratio, nearest = max(matches, key=lambda pair:pair[0])
        if ratio >= .72:
            result['similar'] = nearest
    return result

def _known(value):
    value = (value or '').strip()
    return '' if re.search(r'(?i)to be confirmed|\bTBD\b|^\s*[/—-]\s*$|^N/?A$', value) else value


def _named_basis_issue(spec):
    if re.match(r'(?:GS[- ]|AFCI\b)', spec, re.I):
        return ''
    # Apply this to the project facts, including user-edited template versions.
    if (re.search(r'\b(?:attach\w*|TBD|pending|confirm|unspecified)\b', spec, re.I)
            or not re.search(r'\b\w+\s+specification\b', spec, re.I)
            or not re.search(r'\b(?:v(?:er(?:sion)?)?|rev(?:ision)?)\.?\s*\d+', spec, re.I)):
        return 'Confirm the applicable specification name and revision.'
    return ''


def purpose_facts(report, *, basis_review='', extra=None):
    item = _known(report.test_description)
    spec = _known(purpose_specification(report.applicable_specification))
    product = _known(report.product_name)
    scope = ' '.join((spec, item))
    extra = {k:v for k,v in (extra or {}).items() if v}
    customer = _CUSTOM.search(scope)
    sections = set(_CLAUSE.findall(scope))
    standards = set(_STANDARD.findall(scope))
    spec = _CUSTOM.sub('', spec).strip()
    spec = re.sub(r'(?i)(?:\b(?:and|plus|with|per|the)\b|[,\s+&;/])+$', '', spec)
    spec = re.sub(r'\(\s*\)', '', _CLAUSE.sub('', spec)).strip()
    if re.search(r'\bGS[-\s]',spec,re.I):
        spec = _STANDARD.sub('',spec)
    spec = re.sub(r'(?i)(?:\b(?:and|with|for|per|to|according)\b|[,\s+&;/])+$', '', spec)
    item = re.sub(r'(?i)(?:\b(?:and|with|for|per|to|according)\b|[,\s+&;/])+$','', _CUSTOM.sub('',item))
    values = dict(product=product, test_item=item, specification=spec,
                  test_name=re.sub(r'\s+test(?:ing)?$', '', item, flags=re.I), **extra)
    if len(sections)==1:
        values['section'] = next(iter(sections))
    if len(standards)==1:
        values['test_standard'] = next(iter(standards))
    values = {key:value for key,value in values.items() if value}
    scenario = 'test'
    issue = ''
    if 'cutoff_date' in extra or re.search(r'\binterim\b', scope, re.I):
        scenario = 'interim'
        if 'cutoff_date' not in extra:
            issue = 'Confirm the Interim scope and cut-off date.'
    elif 'retest_scope' in extra or re.search(r'\bre-?test',item,re.I):
        scenario = 'retest'
    elif customer and (sections or standards):
        issue = 'Check the customer requirements and the specified test clause together.'
    elif standards and (not sections or not re.search(r'\bGS[-\s]', spec, re.I)):
        issue = 'Confirm the product specification, applicable section and separate test standard.'
    elif sections:
        scenario = 'section_standard' if standards else 'section'
    elif customer and spec:
        scenario = 'spec_customer'
    elif customer:
        scenario = 'customer'
        if re.search(r't(?:emperature)?[- ]rise',item,re.I):
            if 'preconditioning' in extra:
                scenario = 'preconditioned'
            elif 'ambient' in extra:
                scenario = 'temperature'
            elif re.search(r'after |precondition|salt spray',item,re.I):
                issue = 'Verify the preconditioning record for these samples.'
    elif re.search(r'\bqualification\b', item,re.I):
        scenario = 'qualification'
    if basis_review:
        issue = str(basis_review)
    elif scenario == 'retest' and not {'change', 'retest_scope'} <= values.keys():
        issue = 'Confirm the retest scope and change against the supporting record.'
    elif not product or not item:
        issue = 'Confirm the product and test purpose in Basic Information.'
    elif len(sections)>1 or len(standards)>1 or len(re.findall(r'GS[-\s]',spec,re.I))>1:
        issue = 'Check the applicable specification, section and test standard.'
    elif not spec and scenario in {'qualification','test','section','section_standard'}:
        issue = 'Confirm the product specification or a customer-only requirement.'
    elif not issue and scenario in {'test', 'section'}:
        issue = _named_basis_issue(spec)
    return {'scenario':scenario,'values':values,'reason':issue}


def _render(item, facts):
    scenario = item['scenario']
    if facts.get('reason'):
        return None, facts['reason']
    if scenario == 'custom' and item['chapter'] == 2 and 'statement' not in facts['values']:
        return None, 'Select verified conclusion evidence.'
    if scenario != facts['scenario'] and scenario != 'custom':
        return None, 'Requires '+SCENARIOS.get(scenario,scenario)+'.'
    problems = validate_template(item['chapter'], item['text'], scenario)
    if problems:
        return None, problems[0]
    values = facts['values']
    text = item['text']
    if item['chapter'] == 2:
        text = conclusions.for_generation(text, scenario, values)
        if not text:
            return None, 'Review this wording against the current evidence.'
    tokens = set(_TOKEN.findall(text))
    missing = tokens - values.keys()
    if missing:
        return None, 'Confirm '+', '.join(sorted(LABELS[k] for k in missing))+'.'
    spec = values.get('specification', '')
    afci = re.match(r'(?:GS[- ]|AFCI\b)', spec, re.I)
    if scenario in {'test', 'section'} and (issue := _named_basis_issue(spec)):
        return None, issue
    if re.search('AFCI product specification', item['text'], re.I) and not afci:
        return None, 'Verify that the current specification is an AFCI product specification.'
    return _TOKEN.sub(lambda m: values[m[1]], text), ''


def _history_values(values, scenario, basis_review):
    """A historical phrase may require a narrower condition than a generic template field."""
    available = dict(values)
    test = values.get('test_item', '')
    if re.search(r'\b(?:temperature|t)[\s-]*rise\b|温升', test, re.I):
        available.update(thermal_test=test, thermal_subject='temperature rise')
    if basis_review:
        return available
    if scenario in {'temperature', 'preconditioned', 'customer'}:
        available['customer_basis'] = _CUSTOMER
    spec = values.get('specification', '')
    if (not re.match(r'(?:GS[- ]|AFCI\b)', spec, re.I)
            or 'section' in values or 'test_standard' in values):
        return available
    if scenario in {'test', 'qualification'}:
        available['general_specification'] = spec
    elif scenario == 'spec_customer':
        available.update(combined_specification=spec, combined_customer_basis=_CUSTOMER)
    return available


def purpose_drafts(context, *, confirmed, basis_review):
    """Offer a manual draft without making it eligible to prefill the report."""
    context['basis_review'] = bool(basis_review)
    values = dict(context['values']) if confirmed else {}
    spec = values.get('specification', '')
    if basis_review:
        # A disputed basis can also change the applicable clause and standard.
        for field in ('specification', 'section', 'test_standard'):
            values.pop(field, None)
    elif len(re.findall(r'GS[-\s]', spec, re.I)) > 1 or _named_basis_issue(spec):
        values.pop('specification', None)
    context['draft_values'] = _history_values(values, context['scenario'], basis_review) if confirmed else {}
    for option in context['templates']:
        if option.get('rendered') or validate_template(1, option['text'], option['scenario']):
            continue
        fields = values.copy()
        if ('AFCI product specification' in option['text']
                and not re.match(r'(?:GS[- ]|AFCI\b)', fields.get('specification', ''), re.I)):
            fields.pop('specification', None)
        option['draft'] = _TOKEN.sub(lambda m: fields.get(m[1], m[0]), option['text'])


def choose(facts, templates):
    """Only rank within one confirmed business meaning, never between competing scopes."""
    eligible, all_items = [], []
    for item in templates:
        if item.get('scenario') not in SCENARIOS:
            continue
        body, reason = _render(item, facts)
        view = {**conclusions.editable(item), **({'rendered':body} if body else {'reason':reason})}
        if body and item['scenario'] != 'custom':
            eligible.append(view)
        all_items.append(view)
    result = {**facts, 'templates': all_items}
    if eligible:
        # Prefer a full citation when the scope supplies it. A concise approved variant
        # remains selectable and can be made the local preference.
        selected = max(eligible, key=lambda item:(bool(item.get('preferred')),
                        {'group_scope', 'section', 'test_standard'} <= set(_TOKEN.findall(item['text'])),
                        item.get('uses') or 0,
                        (item.get('paired_purposes') or {}).get(facts.get('purpose_scenario'),0),
                        item.get('last_used') or '',
                        item['id'] not in {'seed-c02-short', 'seed-c07-short'}))
        result.update(selected_id=selected['id'],suggestion=selected['rendered'])
    elif not result.get('reason'):
        match = next((i for i in all_items if i.get('scenario') == facts['scenario']), None)
        result['reason'] = (match.get('reason') if match else None) or 'No active wording matches these conditions.'
    return result
