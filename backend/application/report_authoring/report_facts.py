"""Read-only comparisons for the exact report being edited or delivered."""
import re

from backend.infrastructure.office.report_authoring.sample_receipt import receipt_date, receipt_matches
from .plan_review import _codes
from .product_models import _models
from .project_basis import (
    _edition, _name, citation, cited_specs, clause_conflict, different_edition, method_conflicts,
)

_INSPECTION = ('Prior to testing, the samples were examined at low magnification '
               'and judged to be acceptable for testing.')


def _text(chapter):
    return '\n'.join(b.get('text', '') for b in chapter['blocks']
                     if b.get('kind') == 'paragraph' or b.get('field_key') == 'title')


def wrong_numbers(report, numbers):
    expected = report.report_number.strip().upper()
    if re.fullmatch(r'DL-\d{4}-\d{2}-\d{3,}', expected):
        return [n for n in numbers or () if n != expected]
    return []


def discrepancies(chapters, report):
    """Compare explicit identifiers only. Wording variations are not grounds to replace text."""
    spec = report.applicable_specification
    ref = citation(report)
    labels = {re.sub(r'^group\s+', '', g.group_label, flags=re.I).casefold() for g in report.groups}
    product = set(_models(report.product_name))
    for chapter in chapters:
        number = chapter['number']
        if number not in (0, 1, 2, 3):
            continue
        text = _text(chapter)
        if not text.strip():
            continue
        for family, model in sorted(set(_models(text)) - product):
            if any(family == current for current, _ in product):
                yield number, f'Check {family}{model} against {report.product_name}.'
        if number in (0, 1, 2):
            for c in cited_specs(text):
                if (len(_codes(spec)) == 1 and
                        (_codes(c) != _codes(spec) or different_edition(spec, c) or clause_conflict(c, ref.section))):
                    yield number, f'Check {c} against {spec} and the Matrix.'
            for warning in method_conflicts(text, ref.standard):
                yield number, warning
            explicit = re.findall(r'(?im)^\s*Report\s*(?:No\.?|Number|#)\s*[:：]?\s*(DL-\d{4}-\d{2}-\d{3,})\b', text)
            for foreign in wrong_numbers(report, [n.upper() for n in explicit]):
                yield number, f'Check report number {foreign} against {report.report_number}.'
            groups = re.findall(r'\bGroup\s+([a-z]{1,2}|\d+[a-z]?)\b', text, re.I)
            for listed in re.findall(r'\(Groups ([^()\n]+)\)', text, re.I):
                groups.extend(re.split(r'\s*,\s*|\s+and\s+', listed, flags=re.I))
            for name in groups:
                if labels and name.casefold() not in labels:
                    yield number, f'Group {name} is outside the confirmed Matrix.'
            subject = re.search(r'\bconducted on ([^.\n]+?)(?= to assess| in accordance|\.|$)', text, re.I)
            if subject and product and (models := set(_models(subject[1]))) and not models & product:
                yield number, f'Check {subject[1]} against {report.product_name}.'
            test = re.search(r'\bsummarizes the (.{2,64}?) testing\s*(?:\(Groups?\b|conducted on)', text, re.I)
            if test and ref.scope and _name(test[1]) != _name(report.test_description):
                yield number, f'Check {test[1]} against {report.test_description}.'
        if number == 3 and receipt_date(report.received_samples_date):
            for value in receipt_matches(text):
                if receipt_date(value[0]) and receipt_date(value[0]) != receipt_date(report.received_samples_date):
                    yield 3, f'Check the sample receipt date against {report.received_samples_date}.'


def _basis_notes(info, ref):
    report = info.report
    if info.basis_review:
        yield info.basis_review
    yield from info.application_notes
    if ref.issue:
        yield ref.issue
    if ref.standard and not all(_edition(ref.standard)):
        yield f'Check the edition and date of {ref.standard} in the source standard.'
    if _codes(report.applicable_specification) and not all(_edition(report.applicable_specification)):
        yield 'Verify the product specification revision and date in Basic Information.'


def add_chapter_facts(chapters, info, numbers):
    report = info.report
    ref = citation(report)
    notes = list(_basis_notes(info, ref))
    for number in wrong_numbers(report, numbers):
        notes.append(f'Header or footer shows {number}. Check against {report.report_number}.')
    conflicts = list(dict.fromkeys(discrepancies(chapters, report)))
    for number, warning in conflicts:
        if number != 3:
            notes.append(f'Chapter {number} · {warning}')
    for chapter in chapters:
        if chapter['number'] == 1:
            chapter['fact_notes'] = list(dict.fromkeys(notes))
            source = ' · '.join(filter(None, (report.product_name, report.test_description,
                                              report.applicable_specification)))
            sources = [('Basic Information' if info.basic_confirmed else 'Draft') + ' · ' + source]
            if ref.scope:
                sources.append('Matrix · ' + ' · '.join(filter(None, (
                    ref.scope, ref.standard, 'Product specification Section ' + ref.section))))
            chapter['fact_sources'] = sources + list(info.application_sources)
        elif chapter['number'] == 3:
            date = receipt_date(report.received_samples_date)
            condition = (report.sample_condition or '').strip()
            chapter['fact_notes'] = [note for n, note in conflicts if n == 3]
            if not date:
                chapter['fact_notes'].append('Check the receipt date in Basic Information.')
            chapter['fact_sources'] = [' · '.join(filter(None, (
                'Basic Information' if info.basic_confirmed else 'Draft', date, condition)))]
            # A recorded receipt condition alone is never evidence of an inspection.
            previous = re.search(r'examined|inspection|magnification|damage|reject|unacceptable|not acceptable',
                                 _text(chapter), re.I)
            offer = (info.basic_confirmed and date and condition.casefold() == 'acceptable'
                     and not previous and not chapter['fact_notes'])
            chapter['inspection_suggestion'] = _INSPECTION if offer else ''
