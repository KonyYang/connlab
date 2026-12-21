"""Follow Word picture identities through sample, method and Group edits."""
from collections import Counter
from dataclasses import dataclass
import re

from .managed_notes import managed_scope
from .figure_references import REFERENCE as _REFERENCE, ambiguous_reference, external_reference
from .narrative import W, _BREAKS, _VISIBLE, accepted_text
from .photo_slots import NS
from .sample_content import TABLE_LEAD
from .sample_figures import _range
from .table_cells import cell_text, visible_rows

_LEAD = re.compile(re.escape(TABLE_LEAD) + r'(?: and illustrated in '
                   + _REFERENCE.pattern + r')?\.', re.I)


@dataclass(frozen=True)
class Numbering:
    start: int
    old: int
    new: int
    moved: dict[int, int]
    known: set[int]
    append_only: bool = False

    @classmethod
    def build(cls, original, groups, captions):
        known = [p['slot_id'] for g in original.groups for p in g.view['photos']]
        items = [p for group in groups for p in group['photos']]
        count = sum(g.count for g in original.groups)
        positions = {p.get('slot_id') or p.get('replaced_slot_id'): i for i, p in enumerate(items, original.start)}
        moved = {i: positions[s] for i, s in enumerate(known, original.start) if s in positions}
        if not known:
            # Empty template figure labels reserve numbers but have no media identity.
            moved = {original.start+i: original.start+i for i in range(min(count, len(items)))}
        numbers = {n for span in captions.values() for n in span}
        numbers.update(range(original.start, original.start + count))
        # Appending after the last actual slot preserves existing list
        # references even when a preceding save already stored the prose.
        append_only = (len(items) > count == len(known) and bool(known)
                       and max(numbers) == original.start + count - 1
                       and [p.get('slot_id') for p in items[:count]] == known
                       and not any(p.get('replaced_slot_id') for p in items)
                       and not any(p.get('slot_id') for p in items[count:]))
        return cls(original.start, count, len(items), moved, numbers, append_only)

    def changes(self):
        return {str(n): self._mapped(n) for n in sorted(self.known) if self._mapped(n) != n}

    def _mapped(self, n):
        if n < self.start:
            return n
        if n >= self.start + self.old:
            return n + self.new - self.old
        return self.moved.get(n)

    def number(self, n):
        if n not in self.known and n >= self.start and self.old != self.new:
            raise ValueError(f'Check the unrecognized figure reference to Figure {n} in Word.')
        mapped = self._mapped(n)
        if mapped is None:
            raise ValueError(f'Figure {n} is still referenced. Update the reference in Word before removing the photo.')
        return mapped

    def reference(self, match):
        first = int(match['first'])
        last = int(match['last'] or first)
        if not match['last']:
            number = self.number(first)
            return match[0] if number == first else match['label'] + str(number)
        if match['separator'].strip().lower() in {'&', 'and'}:
            left, right = self.number(first), self.number(last)
            if left == first and right == last:
                return match[0]
            return match['label'] + str(left) + match['separator'] + str(right)
        if last < first or last-first > 5000:
            raise ValueError(f'Check the figure range {match[0]} in Word before regrouping.')
        numbers = sorted(self.number(n) for n in range(first, last+1))
        if numbers[-1] - numbers[0] != last-first:
            raise ValueError(f'Check the nonconsecutive references to {match[0]} in Word.')
        if numbers[0] == first and numbers[-1] == last:
            return match[0]
        return match['label'] + str(numbers[0]) + match['separator'] + str(numbers[-1])

    def lead(self, match):
        if not self.new:
            return TABLE_LEAD + '.'
        if self.new == self.old and match['first'] and int(match['first']) == self.start and (
                int(match['last'] or match['first']) == self.start + self.new - 1):
            return match[0]
        return TABLE_LEAD + ' and illustrated in ' + _range(self.start, self.start+self.new-1) + '.'


_NEXT_NUMBER = re.compile(
    r'\s*(?:(?P<span>[~～–—至-]|to)|[,，、;；/](?:\s*(?:&|and|or))?|[和及或&+]|and|or)\s*(?P<number>\d+)', re.I)
_COMPLEX = re.compile(r'^(?:[a-z]|\s*\([a-z0-9]\)|\.\d+|' + _NEXT_NUMBER.pattern + r')', re.I)


def has_changed_reference(text: str, remap: dict[str, int | None]) -> bool:
    """Check references in unsaved text without inferring a new image from its position."""
    if not text or not remap:
        return False
    for match in _REFERENCE.finditer(text):
        if external_reference(match):
            continue
        previous, pos = int(match['first']), match.end('first')
        if str(previous) in remap:
            return True
        while item := _NEXT_NUMBER.match(text, pos):
            number = int(item['number'])
            if str(number) in remap:
                return True
            if item['span'] and any(min(previous, number) < int(n) < max(previous, number) for n in remap):
                return True
            previous, pos = number, item.end()
    return False


def _unchanged_list(match, numbering):
    if not numbering.append_only or match['last']:
        return False
    pos = match.end()
    if int(match['first']) not in numbering.known:
        return False
    while part := _NEXT_NUMBER.match(match.string, pos):
        if part['span'] or int(part['number']) not in numbering.known:
            return False
        pos = part.end()
    # Do not reinterpret suffixes, subfigures or ambiguous external citations.
    return pos > match.end() and match.string[pos:].strip() in ('', '.', '。')


def _reference(match, numbering):
    if external_reference(match):
        return match[0]
    complex_tail = _COMPLEX.match(match.string[match.end():])
    if ambiguous_reference(match) or (complex_tail and not _unchanged_list(match, numbering)):
        excerpt = match.string[max(0, match.start()-24):match.end()+65]
        raise ValueError(f'Check this special figure reference in Word before renumbering: {excerpt}')
    return numbering.reference(match)


def figure_spans(root):
    """Only caption numbers reserve positions. A composite method view can use one label."""
    captions = {}
    previous, drawing = 0, False
    for node in root.find('w:body', NS):
        drawing |= node.find('.//w:drawing', NS) is not None
        if node.tag != W+'p':
            continue
        if managed_scope(node):
            drawing = False
            continue
        value = accepted_text(node).strip()
        if not value:
            continue
        match = _REFERENCE.match(value)
        if match and not external_reference(match) and (
                drawing or re.match(r'\s*[:：]', value[match.end():])
                or node.find('w:pPr/w:pStyle[@w:val="Caption"]', NS) is not None):
            first = int(match['first'])
            last = int(match['last'] or first)
            if (first <= previous or last < first or last-first > 5000
                    or _COMPLEX.match(value[match.end():])
                    or (last-first > 1 and match['separator'].strip().lower() in {'&', 'and'})):
                raise ValueError(f'Check these figure numbers in Word before regrouping: {value[:90]}')
            captions[node] = range(first, last+1)
            previous = last
        drawing = False
    return captions


def figure_index(root):
    """Compute all Group starts once per chapter projection."""
    captions = figure_spans(root)
    result, start = {}, 1
    for node in root.find('w:body', NS):
        if node in captions:
            start = captions[node].stop
        result[node] = start
    return result


def figure_start(root, anchor, *, index=None):
    if index is None:
        index = figure_index(root)
    if anchor not in index:
        raise ValueError('Check the Group table position in Word before adding figures.')
    return index[anchor]


def _mixed_reference(p, numbering):
    """A caption can share its paragraph with drawings or abandoned moves.

    Change only the number digits in accepted text runs. Never regenerate the
    surrounding paragraph or rewrite a field result, old revision or text box.
    """
    tokens = _VISIBLE(p)
    value = ''.join(_BREAKS.get(t.tag, t.text or '') for t in tokens)
    replacements = []
    for match in _REFERENCE.finditer(value):
        after = _reference(match, numbering)
        if after == match[0]:
            continue
        updated = _REFERENCE.fullmatch(after)
        if updated is None or p.xpath('.//w:fldChar|.//w:fldSimple|.//w:instrText|.//w:sdt'
                                      '|ancestor::w:sdt|.//w:vanish|.//w:hyperlink|.//w:commentRangeStart'
                                      '|.//w:commentRangeEnd|.//w:commentReference', namespaces=NS):
            raise ValueError(f'Check the protected figure reference in Word: {value[:90]}')
        for number in ('first', 'last'):
            if match[number] and updated[number] != match[number]:
                replacements.append((*match.span(number), updated[number]))
    for start, stop, digits in reversed(replacements):
        offset = 0
        for token in tokens:
            text = _BREAKS.get(token.tag, token.text or '')
            end = offset + len(text)
            if start < end and stop > offset:
                run = token.getparent()
                container = run.getparent()
                if run.tag != W+'r' or (container is not p and not (
                        container.tag == W+'ins' and container.getparent() is p)):
                    raise ValueError(f'Check the protected figure reference in Word: {value[:90]}')
                token.text = text[:max(0, start-offset)] + digits + text[stop-offset:]
                token.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
                digits = ''
            offset = end
    return bool(replacements)


def _rewrite(p, numbering, *, sample=False, edited=False):
    from .chapters import _plain, _replace

    if not sample:
        return _mixed_reference(p, numbering)
    value = accepted_text(p)
    lead = _LEAD.search(value)
    if edited:
        # Only the original stock lead has known scope. A custom reference
        # could still name an old picture or intentionally use its new number.
        stock = lead and (not lead['first'] or (int(lead['first']) == numbering.start and
                           int(lead['last'] or lead['first']) == numbering.start + numbering.old - 1))
        custom = value[:lead.start()] + ' ' + value[lead.end():] if stock else value
        if has_changed_reference(custom, numbering.changes()):
            raise ValueError('Save the sample text and photo changes separately, then check the figure reference.')
        if not stock:
            return False
    if not lead:
        return _mixed_reference(p, numbering)
    before, after = value[:lead.start()], value[lead.end():]
    if not edited:
        before, after = (_REFERENCE.sub(lambda m: _reference(m, numbering), fragment)
                         for fragment in (before, after))
    changed = before + numbering.lead(lead) + after
    if changed == value:
        return False
    if not _plain(p) or p.find('.//w:vanish', NS) is not None:
        raise ValueError(f'Check the protected figure reference in Word: {value[:90]}')
    _replace(p, changed)
    return True


def _result_changes(root, cells):
    """Use the worksheet's own Group boundaries without rewriting its read projection."""
    from .results_worksheet import _result_grids

    if not cells:
        return []
    result = []
    grids = list(_result_grids(root))
    labels = Counter(label.casefold() for label, *_ in grids)
    for label, _, table, rows in grids:
        physical = visible_rows(table)
        if not any(cell in cells for row in physical for cell in row):
            continue
        if labels[label.casefold()] != 1 or len(physical) != len(rows) or any(len(row) != 6 for row in physical):
            raise ValueError('Review the structured Group table in Word before changing figure references.')
        steps = [cell_text(row[0]).strip() for row in physical[1:]]
        counts = Counter(step.casefold() for step in steps)
        for step, row in zip(steps, physical[1:], strict=True):
            for name, cell in zip(('result', 'comment'), row[4:], strict=True):
                if cell in cells:
                    if not step or counts[step.casefold()] != 1:
                        raise ValueError(f'Check the step for a figure reference in Group {label}.')
                    result.append(dict(group_label=label, step=step, field=name,
                                       before=cells[cell], after=cell_text(cell)))
    return result


def reference_location(p):
    def index(node, tag):
        return 1 + sum(1 for _ in node.itersiblings(tag=W+tag, preceding=True))

    cell = next(p.iterancestors(W+'tc'), None)
    if cell is not None:
        table = next(cell.iterancestors(W+'tbl'), None)
        row = next(cell.iterancestors(W+'tr'), None)
        if table is not None and row is not None:
            return f"Table {index(table, 'tbl')}, row {index(row, 'tr')}, column {index(cell, 'tc')}"
    return f"Word paragraph {index(p, 'p')}"


def _rewrite_document(root, numbering, skip, *, sample=None, edited=()):
    cells = {}
    for p in root.find('w:body', NS).iter(W+'p'):
        if p in skip:
            continue
        in_sample = sample is not None and p in sample.body_ids
        text = ''.join(p.itertext())
        if (not in_sample and not _REFERENCE.search(accepted_text(p)) and not _REFERENCE.search(text)
                and p.find('.//w:instrText', NS) is None and p.find('.//w:fldSimple', NS) is None):
            continue
        if p.xpath('ancestor::w:moveFrom|ancestor::w:del|ancestor::w:tr[w:trPr/w:del or '
                   'w:trPr/w:moveFrom]|ancestor::w:tc[w:tcPr/w:cellDel]', namespaces=NS):
            continue
        try:
            fields = ''.join(p.xpath('.//w:instrText/text() | .//w:fldSimple/@w:instr', namespaces=NS))
            if re.search(r'\bSEQ\s+(?:Figure\b|图)', fields, re.I):
                raise ValueError('Check automatic Word Figure fields before changing figure numbers.')
            if p.xpath('ancestor::w:txbxContent | .//w:txbxContent | .//w:vanish', namespaces=NS):
                if _REFERENCE.sub(lambda m: _reference(m, numbering), text) != text:
                    raise ValueError(f'Check the protected figure reference in Word: {text[:90]}')
            cell = p.getparent()
            before = cell_text(cell) if cell.tag == W+'tc' else None
            if _rewrite(p, numbering, sample=in_sample, edited=in_sample and sample.body_ids[p] in edited):
                if before is not None:
                    cells.setdefault(cell, before)
        except ValueError as exc:
            raise ValueError(f'{reference_location(p)}. {exc}') from exc
    return dict(figure_remap=numbering.changes(), figure_result_changes=_result_changes(root, cells))


def renumber(original, groups, edited, *, root, results):
    captions = figure_spans(root)
    numbering = Numbering.build(original, groups, captions)
    if (numbering.old == numbering.new == len(numbering.moved)
            and all(n == k for k, n in numbering.moved.items())
            and not any(not g.view['photos'] for g in original.groups)):
        return {}
    # Only these captions are rebuilt by replace_groups. The current Group's
    # results table precedes its pictures, and other chapters can refer forward.
    skip = {g.title for g in original.groups}
    # A second reference inside an old hand-written title cannot be silently
    # dropped by the layout writer regenerating the title prefix.
    kept = {g['caption'] for g in groups}
    for old in original.groups:
        label = old.view['caption']
        if label in kept and _REFERENCE.sub(lambda m: _reference(m, numbering), label) != label:
            raise ValueError(f'Check the figure reference in this photo caption in Word: {label[:90]}')
    return _rewrite_document(root, numbering, skip, sample=None if results else original, edited=edited)


def renumber_methods(root, captions, added):
    """Resolve all table edits together so no old reference is renumbered twice."""
    from .chapters import _replace

    removed = {n for node, span in captions.items() if node.getparent() is None for n in span}
    if not added and not removed:
        return {}
    moved, inserted, start = {}, 0, 1
    for node in root.find('w:body', NS):
        if node in added:
            _replace(node, f'Figure {start}' + added[node])
            inserted += 1
            start += 1
        elif node in captions:
            span = captions[node]
            offset = inserted - sum(n < span.start for n in removed)
            moved.update({n: n + offset for n in span})
            start = span.stop + offset
    known = set(moved) | removed
    last = max(known, default=0)
    numbering = Numbering(1, last, last + inserted - len(removed), moved, known)
    return _rewrite_document(root, numbering, added)
