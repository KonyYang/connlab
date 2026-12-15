"""Short Purpose labels use reusable laboratory terms, never literal project values."""
import re


# Only these fixed phrases may contribute a test name. A variable test item
# can have a different value the next time the template is used.
_TESTS = (
    'Temperature rise', 'Visual inspection', 'Visual examination', 'Dimensional inspection',
    'Low level contact resistance', 'Contact resistance', 'Insulation resistance',
    'Dielectric withstanding voltage', 'Dielectric strength', 'Voltage drop',
    'Mating and unmating force', 'Unmating force', 'Mating force', 'Insertion force',
    'Withdrawal force', 'Retention force', 'Mechanical shock', 'Vibration',
    'Thermal shock', 'Thermal cycling', 'Temperature cycling', 'Humidity',
    'Damp heat', 'Salt spray', 'Durability', 'Current rating', 'Solderability',
)
_TEST_PHRASES = [(re.compile(r'\b' + phrase.lower().replace(' ', r'[\s-]+') + r'\b'), phrase)
                 for phrase in _TESTS]


def _subject(fixed, fields, kind):
    if kind == 'interim':
        return 'Interim'
    if kind == 'retest':
        return 'Retest'
    if kind == 'temperature':
        return 'Temperature rise'
    test = next((label for pattern, label in _TEST_PHRASES if pattern.search(fixed)), '')
    if test:
        return test
    if 'preconditioning' in fields:
        return 'Preconditioning'
    if kind == 'qualification' or re.search(r'\bqualification\b', fixed):
        return 'Qualification'
    if 'test_item' in fields or 'test_name' in fields:
        return 'Test'
    return ''


def _feature(subject, fixed, fields, customer):
    if subject == 'Retest' and {'retest_scope', 'change'} <= fields:
        return 'Scope & change'
    if subject == 'Interim' and 'cutoff_date' in fields:
        return 'Selected tests to cut-off' if 'selected tests' in fixed else 'Cut-off date'
    if 'preconditioning' in fields and subject != 'Preconditioning':
        return 'After preconditioning'
    if 'airflow_limit' in fields:
        return 'Ambient & airflow limit' if 'ambient' in fields else 'Airflow limit'
    if 'ambient' in fields:
        return 'Ambient temperature'
    if 'section' in fields:
        return 'Section & test standard' if 'test_standard' in fields else 'Specified section'
    if 'specification' in fields:
        if customer:
            return 'Specification + customer requirements'
        if 'afci product specification' in fixed:
            return 'AFCI product specification'
        return 'named specification'
    if 'test_standard' in fields:
        return 'Test standard'
    if customer:
        if subject == 'Preconditioning':
            return 'Customer requirements'
        return 'Customer special requirements' if 'special' in fixed else 'Customer requirements'
    return ''


def _distinctions(fixed, fields):
    for key, label in (('airflow_limit', 'Airflow limit'), ('ambient', 'Ambient temperature'),
                       ('preconditioning', 'Preconditioning'), ('section', 'Specified section'),
                       ('test_standard', 'Test standard'), ('specification', 'Specification'),
                       ('retest_scope', 'Retest scope'), ('change', 'Change'), ('cutoff_date', 'Cut-off date'),
                       ('test_item', 'Test item'), ('test_name', 'Test name')):
        if key in fields:
            yield label
    for phrase in ('In accordance with', 'Assess conformance', 'Evaluate conformance',
                   'Documents', 'Describes', 'Summarizes', 'Verify', 'Assess', 'Review', 'Check'):
        if re.search(r'\b' + phrase.lower() + r'\b', fixed):
            yield phrase


def wording_title(fixed, fields, kind, customer, used):
    subject = _subject(fixed, fields, kind)
    feature = _feature(subject, fixed, fields, customer)
    if subject == 'Preconditioning' and not feature:
        subject = 'After preconditioning'
    if not subject and feature == 'named specification':
        subject = next(_distinctions(fixed, set()), '')
        if not subject:
            feature = 'Named specification'
    title = ' · '.join(filter(None, (subject, feature)))
    if not title:
        title = next(_distinctions(fixed, fields), 'Other wording')
    if title.casefold() not in used:
        return title

    original = used[title.casefold()]
    # A field's label need not match its key, e.g. "Ambient temperature" vs {{ambient}}.
    different = {key for key in fields if '{{' + key + '}}' not in original}
    for detail in _distinctions(fixed, different):
        if detail.casefold() in title.casefold() or detail.casefold() in original:
            continue
        candidate = title + ' · ' + detail
        if candidate.casefold() not in used:
            return candidate
    number = 2
    while f'{title} ({number})'.casefold() in used:
        number += 1
    return f'{title} ({number})'
