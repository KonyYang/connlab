"""Number new E-3707 sample groups without renumbering existing Word content."""
import re

from .figure_references import REFERENCE, external_reference
from .photo_slots import NS
from .sample_content import TABLE_LEAD

_FIGURE = re.compile(r'\b(?:fig(?:ure)?s?\.?|图)\s*(\d+)', re.I)
_NUMBERED = re.compile(r'^(?:fig(?:ure)?s?\.?|图)\s*(\d+)(?:\s*[~–&-]\s*(\d+))?\s*[:：]\s*(.+)$', re.I)


def _range(first, last):
    if first == last:
        return f'Figure {first}'
    separator = '&' if last == first + 1 else '~'
    return f'Figures {first}{separator}{last}'


def _text(node):
    return ''.join(node.xpath('.//w:t/text()', namespaces=NS)).strip()


def _title(title, first, size):
    last = first + size - 1
    if _FIGURE.match(title):
        match = _NUMBERED.fullmatch(title)
        if not match or int(match[1]) != first or int(match[2] or match[1]) not in (first, last):
            raise ValueError(f'Check the sample caption starting at Figure {first}. Use just the caption text for automatic numbering.')
        # A deliberately numbered composite can use one number for multiple views.
        return title, int(match[2] or match[1])
    return f'{_range(first, last)}: {title or "Sample views"}', last


def reference_warning(nodes):
    references = []
    for node in nodes:
        for paragraph in node.xpath('self::w:p | .//w:p', namespaces=NS):
            text = _text(paragraph)
            if any(not external_reference(m) for m in REFERENCE.finditer(text)):
                references.append(text[:90])
                if len(references) == 3:
                    break
        if len(references) == 3:
            break
    if references:
        return ('Check later references before changing figure numbers. Existing titles are preserved. '
                + ' · '.join(references))
    return ''


def _check_following(nodes, last):
    section = ''
    for node in nodes:
        for paragraph in node.xpath('self::w:p | .//w:p', namespaces=NS):
            text = _text(paragraph)
            if re.match(r'^\d+[.)]\s*[A-Z]', text):
                section = text[:60]
            for match in REFERENCE.finditer(text):
                if not external_reference(match) and int(match['first']) <= last:
                    raise ValueError(f"Figure {match['first']} is already referenced in {section or 'a later chapter'} "
                                     f'({text[:90]}). Check numbering in Word before adding sample figures.')
            if any(re.search(r'\bSEQ\s+Figure\b', field, re.I)
                   for field in paragraph.xpath('.//w:instrText/text() | .//w:fldSimple/@w:instr', namespaces=NS)):
                raise ValueError('A later chapter uses Word figure fields. Check its numbering before adding sample figures.')


def figure_groups(items, nodes, following, fresh):
    """A title starts a group. Empty titles continue the preceding group."""
    groups = []
    for index, request in items:
        title = (request.get('group_caption') or '').strip()
        if title or not groups:
            groups.append((title, []))
        groups[-1][1].append((index, request))
    lead = [n for n in nodes if n.tag == '{'+NS['w']+'}p' and _text(n) == TABLE_LEAD + '.']
    if not fresh or len(lead) != 1:
        return groups, False
    paragraph = lead[0]
    if paragraph.xpath('.//w:fldChar|.//w:fldSimple|.//w:sdt|.//w:ins|.//w:del|.//w:hyperlink'
                       '|.//w:drawing|.//w:bookmarkStart|.//w:object', namespaces=NS):
        raise ValueError('Review the structured sample figure reference in Word before adding photos.')
    result = []
    last = 0
    for title, photos in groups:
        caption, last = _title(title, last + 1, len(photos))
        result.append((caption, photos))
    _check_following(following, last)
    run = next(t for t in reversed(paragraph.xpath('.//w:t', namespaces=NS)) if (t.text or '').strip())
    run.text = run.text.rstrip()[:-1] + ' and illustrated in ' + _range(1, last) + '.'
    return result, True
