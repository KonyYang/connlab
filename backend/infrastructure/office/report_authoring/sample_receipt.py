"""Receipt dates refer to a whole delivery, never the last date in a list."""
from datetime import datetime
import re

from backend.application.report_authoring.purpose_wording import PENDING

_MONTH_FIRST = r'([A-Za-z]{3,9})(\.\s*|\s+)(\d{1,2})(,?\s+)(\d{4})'
_DAY_FIRST = r'(\d{1,2})([-/ .]?)([A-Za-z]{3,9})([-/ .]?)(\d{4})'
_MARKERS = ('[RECEIVED SAMPLES DATE]', 'DDMMMYYYY', PENDING)
DATE = re.compile(
    r'\[RECEIVED SAMPLES DATE\]|\[To be confirmed\]|DDMMMYYYY|'
    r'\b(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{4}|'
    + _MONTH_FIRST + '|' + _DAY_FIRST + r')\b', re.I)
_CONTEXT = re.compile(r'\b(?:receive[ds]?|receipt)\b[^.!?;,\[\]\d]{0,80}(?:\bon|\bdated?|:)\s*$', re.I)


def _parse(value):
    try:
        return datetime.fromisoformat(value.replace('Z', '+00:00')).date()
    except ValueError:
        pass
    # Numeric receipt dates use the same month/day/year contract as Basic Information.
    value = re.sub(r'[./-]', ' ', value).strip()
    for fmt in ('%m %d %Y', '%Y %m %d', '%d %b %Y', '%d %B %Y', '%b %d %Y', '%B %d %Y',
                '%d%b%Y', '%d%B%Y'):
        try:
            return datetime.strptime(value.replace(',', ''), fmt).date()
        except ValueError:
            continue
    return None


def _unambiguous(value):
    # Unlike the intake field, historical Word text has no guaranteed numeric locale.
    m = re.fullmatch(r'(\d{1,2})[-/.](\d{1,2})[-/.]\d{4}', value)
    return not m or int(m[2]) > 12 or int(m[1]) == int(m[2])


def receipt_matches(text):
    for m in DATE.finditer(text):
        if m[0].upper() in _MARKERS[:2]:
            yield m
        elif (_CONTEXT.search(text[:m.start()])
              and re.match(r'\s*(?:$|[.!?]|\n)', text[m.end():])
              and _unambiguous(m[0]) and (m[0] == PENDING or _parse(m[0]))):
            yield m


def receipt_date(value, previous=''):
    day = _parse(value.strip()) if value else None
    if not day:
        return ''
    if previous and _parse(previous) == day:
        return previous
    # Legacy day-first tokens have always been updated to the approved month-first form.
    m = re.fullmatch(_MONTH_FIRST, previous)
    if m:
        month = day.strftime('%B' if len(m[1]) > 3 else '%b')
        if m[1].isupper():
            month = month.upper()
        return f'{month}{m[2]}{str(day.day).zfill(len(m[3]))}{m[4]}{day.year}'
    if re.fullmatch(r'\d{4}[-/.]\d{1,2}[-/.]\d{1,2}', previous):
        return day.isoformat().replace('-', previous[4])
    if re.fullmatch(r'\d{1,2}[-/.]\d{1,2}[-/.]\d{4}', previous):
        sep = re.search(r'\D', previous)[0]
        return day.strftime('%m/%d/%Y').replace('/', sep)
    return day.strftime('%b %d, %Y')
