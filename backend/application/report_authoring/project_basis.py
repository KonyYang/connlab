"""Resolve only cited, current-project clauses. Never infer an edition from a template."""
from dataclasses import dataclass, replace
import re

from backend.infrastructure.office.report_authoring.application_conditions import transfer_limits

from .plan_review import _codes, _REV
from .wording import purpose_facts

_SECTION = r'\d+(?:\.\d+){1,4}[a-z]?'
_METHOD = re.compile(
    r'(?P<code>(?:SAE\s*/\s*)?USCAR[- ]\d+|(?:IEC|EIA|ISO|EN|SAE)\s*[\d.-]+)'
    r'(?P<edition>\s*\(?Rev(?:ision)?\.?\s*[\w.-]+(?:,?\s+(?:[A-Z][a-z]+ \d{4}|\d{4}[-/]\d{1,2}[-/]\d{1,2}))?\)?)?'
    r'(?:\s+|,\s*)(?:(?:Section|Clause|§)\s*)?(?P<section>' + _SECTION + r')', re.I)
_DATE = re.compile(r'(?<!\d)(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?!\d)')
_MONTHS = 'January February March April May June July August September October November December'.split()
_MONTH = re.compile(r'\b(' + '|'.join(_MONTHS) + r')\s+(\d{4})\b', re.I)


def _name(value):
    return re.sub(r'\s+test(?:ing)?$', '', ' '.join((value or '').split()), flags=re.I).casefold()


def _scope(labels):
    if len(labels) == 1:
        return 'Group ' + labels[0]
    return 'Groups ' + ', '.join(labels[:-1]) + ' and ' + labels[-1]


@dataclass(frozen=True)
class Citation:
    scope: str = ''
    section: str = ''
    standard: str = ''
    issue: str = ''


def citation(report):
    """A product clause is not a test-method clause, even on a one-test plan."""
    item = _name(report.test_description)
    if not item or 'qualification' in item:
        return Citation()
    pairs = [(g, [s for s in g.steps if _name(s.test_item) == item])
             for g in getattr(report, 'groups', ())]
    if not pairs or not any(rows for _, rows in pairs):
        return Citation()
    labels = [re.sub(r'^group\s+', '', g.group_label.strip(), flags=re.I) for g, _ in pairs]
    if (not all(rows for _, rows in pairs) or len(set(map(str.casefold, labels))) != len(labels)
            or not all(re.fullmatch(r'[\w.-]+', label) for label in labels)):
        return Citation(issue='Check the groups covered by the named test before citing a single scope.')
    sections = {re.sub(r'^(?:Section|Clause|§)\s*', '', (row.section or '').strip(), flags=re.I)
                for _, rows in pairs for row in rows}
    methods = {' '.join((row.method or '').split()) for _, rows in pairs for row in rows}
    if len(sections) != 1 or len(methods) != 1:
        return Citation(issue='Matrix methods or product clauses differ. Review the basis for each group.')
    section = sections.pop()
    if not re.fullmatch(_SECTION, section, re.I):
        return Citation(issue='Check the product specification section for the named Matrix test.')
    match = _METHOD.fullmatch(methods.pop())
    if not match:
        return Citation(_scope(labels), section, issue='Check the Matrix test method and its section.')
    standard = match['code'] + (match['edition'] or '') + ' Section ' + match['section']
    return Citation(_scope(labels), section, standard)


def purpose_basis(report, **kwargs):
    facts = purpose_facts(report, **kwargs)
    if (facts['reason'] or facts['scenario'] != 'test'
            or not _codes(facts['values'].get('specification'))):
        return facts
    ref = citation(report)
    if ref.scope and ref.section and ref.standard:
        facts['values'].update(group_scope=ref.scope, section=ref.section, test_standard=ref.standard)
    return facts


def _edition(text):
    rev = _REV.search(text)
    date = _DATE.search(text)
    month = _MONTH.search(text)
    stamp = tuple(map(int, date.groups())) if date else ()
    if not stamp and month:
        stamp = int(month[2]), _MONTHS.index(month[1].title()) + 1
    return rev[1].casefold() if rev else '', stamp


def different_edition(spec, other):
    left, date = _edition(spec)
    right, actual = _edition(other)
    digits = min(len(date), len(actual))
    return bool((left and right and left != right) or date[:digits] != actual[:digits])


def method_conflicts(text, expected):
    current = _METHOD.fullmatch(expected)
    if not current:
        return
    def identity(match):
        return re.sub(r'^(?:SAE/)?USCAR[- ]', 'USCAR-', match['code'].upper().replace(' / ', '/'))
    for cited in _METHOD.finditer(text):
        if (identity(current) != identity(cited) or current['section'] != cited['section']
                or different_edition(current[0], cited[0])):
            yield f'Check {cited[0]} against {expected}.'


def cited_specs(text):
    """Keep dates/editions relative to their own specification, not to the whole paragraph."""
    return re.findall(r'GS[- ]\d+[- ]\d+[a-z]?(?:[ _,-]*\(?Rev(?:ision)?[. :_-]*[a-z\d]+'
                      r'(?:\.[a-z\d]+)*(?:[, ]+\d{4}[-/]\d{1,2}[-/]\d{1,2})?\)?)?'
                      r'(?:\s*(?:中的|Section|Clause|§)\s*' + _SECTION + ')?', text, re.I)


def clause_conflict(text, section):
    return bool(section and any(s.casefold() != section.casefold() for s in
                                re.findall(r'(?:中的|Section|Clause|§)\s*(' + _SECTION + ')', text, re.I)))


def with_application(info, forms):
    """Only application forms linked to the current sample records can supply a cross-check."""
    report = info.report
    active = {row.source_form_id for row in report.sample_rows if row.source_form_id}
    ref = citation(report)
    notes, sources = [], []
    issue = ''
    spec = report.applicable_specification
    for form in forms:
        if form.form_id not in active:
            continue
        text = (form.reference_doc or '') + '\n' + (form.additional_information or '')
        citations = cited_specs(text)
        if citations:
            sources.append('Application · ' + ', '.join(dict.fromkeys(citations)))
            if (len(_codes(spec)) == 1 and any(
                    _codes(c) != _codes(spec) or different_edition(spec, c)
                    or clause_conflict(c, ref.section) for c in citations)):
                issue = 'Check the application specification, revision and clause against Basic Information and Matrix.'
        if (form.requested_testing and ref.scope
                and _name(form.requested_testing) != _name(report.test_description)):
            notes.append('Application requests ' + form.requested_testing + '. Check the report test scope.')
        for transfer in transfer_limits(text):
            if any(transfer not in transfer_limits(s.condition or '')
                   for g in report.groups for s in g.steps if _name(s.test_item) == _name(report.test_description)):
                notes.append(f'Application · transfer time {transfer}. Check against the Matrix and actual test record.')
    return replace(info, application_notes=tuple(dict.fromkeys(notes)),
                   application_sources=tuple(dict.fromkeys(sources)),
                   basis_review=info.basis_review or issue,
                   warnings=info.warnings + ((issue,) if issue else ()))
