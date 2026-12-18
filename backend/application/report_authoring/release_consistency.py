"""Release-only checks over the exact Word versions. Never infer issuance from these rows."""
from dataclasses import dataclass
import re

from backend.domain.report_authoring import report_file_revision
from backend.domain.report_naming import naming_issues
from backend.domain.report_equipment import test_period
from backend.infrastructure.office.report_authoring.revision import is_revision_history_table

from .equipment_review import _period, release_issues


def _clean(text):
    return ' '.join(text.split())


def _problem(key, chapter, label, current='', proposed='', *, blocking=True):
    return dict(id=key, chapter=chapter, label=label, current=current, proposed=proposed,
                blocking=blocking, reason='')


@dataclass(frozen=True)
class ReleaseCopy:
    name: str
    chapters: list

    @property
    def headers(self):
        return [b for c in self.chapters if c['number'] == 0 for b in c['blocks']]

    def first(self, field):
        values = [_clean(b['text']) for b in self.headers
                  if b.get('header_area') == 'first' and b.get('field_key') == field]
        if field in ('title', 'dates_tested'):
            return ' '.join(v for v in values if v)
        return values[0] if len(values) == 1 else ''

    @property
    def history(self):
        tables = [b['rows'] for c in self.chapters if c['number'] == 8 for b in c['blocks']
                  if is_revision_history_table(b.get('rows'))]
        if len(tables) != 1:
            return []
        return [[_clean(cell) for cell in row] for row in tables[0][1:] if any(c.strip() for c in row)]

    def has(self, number):
        return any(c['number'] == number for c in self.chapters)


def _record_checks(doc, history, interim, strict):
    from .revision import _iso_report_date, _DRAFT_DESCRIPTIONS, _revision_marker

    if not history or any(len(row) != 4 for row in history):
        yield _problem('record-layout', 8, 'Restore one readable revision table and check the current record.')
        return
    levels = [(len(row[0]), row[0].upper()) for row in history]
    if any(not re.fullmatch('[A-Z]+', level) for _, level in levels) or levels != sorted(set(levels)):
        yield _problem('record-order', 8, 'Check for missing, duplicate or out-of-order revision levels.')
    level, affected, description, revision_date = history[-1]
    marker = _revision_marker(description)
    if any(_revision_marker(row[2]) in _DRAFT_DESCRIPTIONS and not row[3] for row in history[:-1]):
        yield _problem('record-history-draft', 8, 'Check the undated draft in the revision history before delivery.')
    initial = level.upper() == 'A' and len(history) == 1
    draft = marker in _DRAFT_DESCRIPTIONS or not marker
    if (draft and not (initial and interim)) or (not interim and marker == 'original release interim'):
        yield _problem('record-draft', 8, 'Prepare the current release record before Final delivery. '
                       'Use Edit initial record for an unissued revision A.', description or '—')
    if not affected:
        yield _problem('record-pages', 8, 'Specify the affected pages in the current revision record.')
    # Interim may be projected from an unpublished A draft. Its date is filled only
    # in the marked review copies, using the verified cover date of that report.
    date = _iso_report_date(revision_date)
    cover_date = _iso_report_date(doc.first('report_date'))
    period = test_period(_period(doc.chapters))
    if not interim and period and cover_date and cover_date < period[1].isoformat():
        yield _problem('cover-predates-tests', 0, 'The Final report is dated before testing ended. Check both dates.',
                       doc.first('report_date'), doc.first('dates_tested'))
    if strict and not cover_date:
        yield _problem('cover-date', 0, 'Check the date of report on the first page.', doc.first('report_date'))
    if not date and not (interim and initial and not revision_date and (not strict or draft or marker == 'original release')):
        yield _problem('record-date', 8, 'Set a valid release date on the current revision.', revision_date)
    elif date and cover_date and date != cover_date:
        yield _problem('record-date-mismatch', 8, 'Align the current revision date with the date of report in Chapter 0.',
                       revision_date, doc.first('report_date'))
    dates = [_iso_report_date(row[3]) for row in history]
    known = [d for d in dates if d]
    if known != sorted(known):
        yield _problem('record-chronology', 8, 'A revision predates its predecessor. Verify the revision history.')


def _identity_checks(doc, registered, level, customer, strict):
    expected = registered + ('-CR' if customer else '')
    number = doc.first('report_number')
    if registered:
        revision = r'(?:[\s_]+Rev\.?\s*A)?' if level == 'A' else r'[\s_]+Rev\.?\s*' + re.escape(level)
        if (strict or number) and not re.fullmatch(re.escape(expected) + revision, number, re.I | re.ASCII):
            yield _problem('cover-id', 0, 'Match the report number and version to the project and Chapter 8.',
                           number, f'{expected} Rev. {level}')
        for field in doc.headers:
            if field.get('header_area') != 'continuation':
                continue
            text = _clean(field['text'])
            text = re.split(r'\b(?:previous|supersedes|reference|related)\b', text, maxsplit=1, flags=re.I)[0]
            tokens = re.findall(r'\bDL-\d{4}-\d{2}-\d{3,}[A-Z]*(?:-CR)?(?:[\s_]+Rev\.?\s*[A-Z]+)?\b', text, re.I)
            if re.search(r'\bXX-YY-ZZZ\b', text, re.I) or any(
                    not re.fullmatch(re.escape(expected) + revision, t, re.I | re.ASCII) for t in tokens) or (
                    not tokens and re.match(r'^Report\s*(?:no\b|number\b|#)', text, re.I)):
                yield _problem('continuation-id', 0, 'Correct the continuation header number and revision.',
                               text, number or expected)
                break
    if strict and not doc.first('title'):
        yield _problem('cover-title', 0, 'Check the report title on the first page.')
    # Unbound authoring artifacts are retained under draft/review names. Their
    # delivery destinations are resolved separately from the project folder.
    if registered and doc.name:
        for index, (message, hard) in enumerate(naming_issues(doc.name, registered, level, doc.first('title'),
                                                             customer=customer)):
            yield _problem(f'name-{index}', 0, message, doc.name, doc.first('title'), blocking=hard)
    elif report_file_revision(doc.name) not in (None, level):
        yield _problem('filename-level', 8, 'Check the file version against the revision record.', doc.name, level)


def _copy_checks(doc, registered, interim, strict, customer):
    history = doc.history
    if strict or doc.has(8):
        yield from _record_checks(doc, history, interim, strict)
        if history and len(history[-1]) == 4:
            yield from _identity_checks(doc, registered, history[-1][0].upper(), customer, strict)


def release_differences(internal, customer, registered, interim, structured):
    """Keep partial historical documents reviewable; never waive explicit current conflicts."""
    if structured and not internal.has(7):
        yield _problem('missing-7', 7, 'Restore the equipment section in the internal report.')
    if internal.has(7):
        yield from release_issues(internal.chapters)
    yield from _copy_checks(internal, registered, interim, structured, False)
    if not customer:
        return
    # The controlled customer conversion omits internal Chapter 7.
    if customer.has(7) and structured:
        yield _problem('customer-equipment', 7, 'Check for internal equipment in the customer copy. Convert again.')
    for item in _copy_checks(customer, registered, interim, structured or bool(internal.first('report_number')), True):
        yield {**item, 'id': 'customer-' + item['id'], 'label': 'Customer report · ' + item['label']}
    if internal.history != customer.history:
        yield _problem('customer-record', 8, 'The revision histories differ. Regenerate the customer copy.')
    for key, label in [('title', 'title'), ('report_date', 'date of report'), ('dates_tested', 'test dates')]:
        first, second = internal.first(key), customer.first(key)
        if first != second and (structured or (first and second)):
            yield _problem('customer-' + key, 0, f'Check the customer {label} against the internal report.',
                           second, first)
