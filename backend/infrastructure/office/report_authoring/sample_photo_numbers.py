"""Adjust only understood Figure references in the saved Chapter 3 branch."""
from dataclasses import dataclass
import re

from .photo_slots import NS
from .sample_content import TABLE_LEAD
from .sample_figures import _range

_REFERENCE = re.compile(
    r'(?P<label>\bfig(?:ure)?s?\.?\s*|图\s*)(?P<first>\d+)'
    r'(?:(?P<separator>\s*(?:[~～–&-]|and|to)\s*)(?P<last>\d+))?', re.I)
_LEAD = re.compile(re.escape(TABLE_LEAD) + r'(?: and illustrated in '
                   + _REFERENCE.pattern + r')?\.', re.I)


@dataclass(frozen=True)
class Numbering:
    start: int
    old: int
    new: int
    moved: dict[int, int]

    @classmethod
    def build(cls, original, groups):
        known = [p['slot_id'] for g in original.groups for p in g.view['photos']]
        items = [p for group in groups for p in group['photos']]
        count = sum(g.count for g in original.groups)
        positions = {p.get('slot_id') or p.get('replaced_slot_id'): i for i, p in enumerate(items, original.start)}
        moved = {i: positions[s] for i, s in enumerate(known, original.start) if s in positions}
        if not known:
            # Empty template figure labels reserve numbers but have no media identity.
            moved = {original.start+i: original.start+i for i in range(min(count, len(items)))}
        return cls(original.start, count, len(items), moved)

    def number(self, n):
        if n < self.start:
            return n
        if n >= self.start + self.old:
            return n + self.new - self.old
        if n not in self.moved:
            raise ValueError(f'Figure {n} is still referenced. Update the reference in Word before removing the photo.')
        return self.moved[n]

    def reference(self, match):
        first = int(match['first'])
        last = int(match['last'] or first)
        if not match['last']:
            number = self.number(first)
            return match[0] if number == first else match['label'] + str(number)
        if match['separator'].strip().lower() in {'&', 'and'}:
            return (match['label'] + str(self.number(first)) + match['separator']
                    + str(self.number(last)))
        if last < first or last-first > 5000:
            raise ValueError(f'Check the figure range {match[0]} in Word before regrouping.')
        numbers = sorted(self.number(n) for n in range(first, last+1))
        if numbers[-1] - numbers[0] != last-first:
            raise ValueError(f'Check the nonconsecutive references to {match[0]} in Word.')
        return match['label'] + str(numbers[0]) + match['separator'] + str(numbers[-1])

    def lead(self, match):
        if not self.new:
            return TABLE_LEAD + '.'
        if self.new == self.old and match['first'] and int(match['first']) == self.start and (
                int(match['last'] or match['first']) == self.start + self.new - 1):
            return match[0]
        return TABLE_LEAD + ' and illustrated in ' + _range(self.start, self.start+self.new-1) + '.'


def _paragraphs(nodes):
    for node in nodes:
        yield from node.xpath('self::w:p | .//w:p', namespaces=NS)


_STANDARD = r'(?:EIA|IEC|ISO|ASTM|DIN|SAE|JIS|MIL|IEEE|UL|GB/T|EN|ANSI|USCAR)[\s/-]*\d'
_EXTERNAL_AFTER = re.compile(
    r'\s+(?:of|from|in|per)\s+(?:the\s+)?(?:' + _STANDARD
    + r'|(?:customer\s+)?(?:specification|standard|drawing)\b)', re.I)
_EXTERNAL_BEFORE = re.compile(_STANDARD + r'[\w ./–-]*[,，:]\s*$', re.I)
_COMPLEX = re.compile(r'^(?:[a-z]|\s*\([a-z0-9]\)|\s*(?:,|/|[~～–&-]|and|to)\s*\d+|\.\d+)', re.I)


def _reference(match, numbering):
    value = match.string
    suffix = value[match.end():]
    if _EXTERNAL_AFTER.match(suffix) or _EXTERNAL_BEFORE.search(value[:match.start()]):
        return match[0]
    if _COMPLEX.match(suffix):
        raise ValueError(f'Check this special figure reference in Word: {value[:90]}')
    return numbering.reference(match)


def _mixed_reference(p, numbering):
    """A caption can share its paragraph with drawings or abandoned moves.

    Change only the number digits in accepted text runs. Never regenerate the
    surrounding paragraph or rewrite a field result, old revision or text box.
    """
    tokens = p.xpath('.//w:t[not(ancestor::w:del or ancestor::w:moveFrom)]', namespaces=NS)
    value = ''.join(t.text or '' for t in tokens)
    replacements = []
    for match in _REFERENCE.finditer(value):
        after = _reference(match, numbering)
        if after == match[0]:
            continue
        updated = _REFERENCE.fullmatch(after)
        if updated is None or p.xpath('.//w:fldChar|.//w:fldSimple|.//w:instrText|.//w:sdt', namespaces=NS):
            raise ValueError(f'Check the protected figure reference in Word: {value[:90]}')
        for number in ('first', 'last'):
            if match[number] and updated[number] != match[number]:
                replacements.append((*match.span(number), updated[number]))
    for start, stop, digits in reversed(replacements):
        offset = 0
        for token in tokens:
            text = token.text or ''
            end = offset + len(text)
            if start < end and stop > offset:
                run = token.getparent()
                container = run.getparent()
                if run.tag != '{' + NS['w'] + '}r' or (container is not p and not (
                        container.tag == '{' + NS['w'] + '}ins' and container.getparent() is p)):
                    raise ValueError(f'Check the protected figure reference in Word: {value[:90]}')
                token.text = text[:max(0, start-offset)] + digits + text[stop-offset:]
                token.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
                digits = ''
            offset = end


def _rewrite(p, numbering, *, sample=False, edited=False):
    # Reuse the chapter writer: only the changed characters get new Word runs.
    from .chapters import _plain, _replace, _value
    if not sample and not _REFERENCE.search(''.join(p.itertext())):
        return
    if not sample and not _plain(p):
        _mixed_reference(p, numbering)
        return
    value = _value(p)
    lead = _LEAD.search(value) if sample else None
    if edited:
        # A custom reference is authored against the new figures. Only expand
        # the original standard sentence if the author kept it in this save.
        if not lead:
            return
        if lead['first'] and (int(lead['first']) != numbering.start or
                int(lead['last'] or lead['first']) != numbering.start + numbering.old - 1):
            return
    if lead:
        changed = value[:lead.start()] + numbering.lead(lead) + value[lead.end():]
    else:
        if not _REFERENCE.search(value):
            return
        changed = _REFERENCE.sub(lambda match: _reference(match, numbering), value)
    if changed != value:
        if not _plain(p):
            raise ValueError(f'Check the protected figure reference in Word: {value[:90]}')
        _replace(p, changed)


def renumber(original, groups, sections, edited):
    numbering = Numbering.build(original, groups)
    if (numbering.old == numbering.new == len(numbering.moved)
            and all(n == k for k, n in numbering.moved.items())
            and not any(not g.view['photos'] for g in original.groups)):
        return
    nodes, following = sections
    for node in nodes:
        if original.body_ids.get(node) in original.ids:
            continue
        if node.tag == '{' + NS['w'] + '}p':
            _rewrite(node, numbering, sample=True, edited=original.body_ids.get(node) in edited)
    for p in _paragraphs(following):
        if p.xpath('ancestor::w:moveFrom|ancestor::w:del', namespaces=NS):
            continue
        fields = ''.join(p.xpath('.//w:instrText/text() | .//w:fldSimple/@w:instr', namespaces=NS))
        if re.search(r'\bSEQ\s+Figure\b', fields, re.I):
            raise ValueError('Check automatic Word Figure fields before changing sample numbering.')
        _rewrite(p, numbering)
