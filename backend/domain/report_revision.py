"""Read report identities without expanding the allowed revision write targets."""
import re


_FLAGS = re.I | re.ASCII
REPORT_ID = re.compile(r'(?<![A-Z0-9])DL-\d{4}-\d{2}-\d{3}[A-Z0-9]*(?:-CR)?(?![A-Z0-9])', _FLAGS)
# Capture malformed numeric or mixed levels too. Otherwise a bad marker can be
# silently truncated to a bare report number, which means initial revision A.
_SEPARATOR = r'[\s,;:：|/_–—-]+'
_MARKER = r'Rev(?:ision)?(?![A-Z]{3})[\s.:：_–—-]*([A-Z0-9]+(?:\.[A-Z0-9]+|[_-]\d+)*)?'
_SUFFIX = re.compile(_SEPARATOR + _MARKER + r'\Z', _FLAGS)
_NAME_LEVEL = re.compile(r'(?:^|[\s_–—-])' + _MARKER, _FLAGS)
_HEADER_LEVEL = re.compile(r'[\s,;:：(\[|/_–—-]+' + _MARKER, _FLAGS)
_HISTORY = re.compile(r'\b(?:previous|supersedes|reference|related)\b\s*[:：]?'
                      r'(?:\s+(?:to|report|revision|no\.?|number))*[\s:：#(]*\Z', _FLAGS)


def split_revision(value: str) -> tuple[str, str]:
    """Keep the human spelling of the suffix when inserting the customer -CR."""
    match = _SUFFIX.search(value)
    return (value[:match.start()], match[0]) if match else (value, '')


def _level_matches(marker: re.Match | None, level: str | None) -> bool:
    actual = (marker[1] or '').upper() if marker else 'A'
    return actual.isalpha() and (level is None or actual == level.upper())


def matches_report_number(current: str, registered: str, level: str | None = None) -> bool:
    text = current.strip()
    marker = _SUFFIX.search(text)
    base = text[:marker.start()] if marker else text
    return base.casefold() == registered.casefold() and _level_matches(marker, level)


def continuation_conflict(text: str, expected: str, level: str) -> bool:
    """Scope each historical reference to its own ID, not the rest of the header."""
    if re.search(r'\bXX-YY-ZZZ\b', text, _FLAGS):
        return True
    found = False
    for number in REPORT_ID.finditer(text):
        if _HISTORY.search(text[:number.start()]):
            continue
        found = True
        marker = _HEADER_LEVEL.match(text, number.end())
        if number[0].casefold() != expected.casefold() or not _level_matches(marker, level):
            return True
        if marker and _HEADER_LEVEL.match(text, marker.end()):
            return True
    return not found and bool(re.match(r'^Report\s*(?:no\b|number\b|#)', text, _FLAGS))


def filename_levels(file_name: str) -> list[str]:
    """Ignore product revisions before Report and the file extension after the level."""
    stem = re.sub(r'\.docx?$', '', file_name, flags=_FLAGS)
    suffix = stem.casefold().rpartition('report')[2]
    return [(marker[1] or '').upper() for marker in _NAME_LEVEL.finditer(suffix)]
