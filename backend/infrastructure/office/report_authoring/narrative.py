"""Final-display text and anchor-safe paragraph operations for Purpose and Conclusions."""
from copy import deepcopy
import re

from lxml import etree

from .word_copy import NS

W = '{' + NS['w'] + '}'
SPACE = '{http://www.w3.org/XML/1998/namespace}space'
_VISIBLE = etree.XPath(
    './/*[self::w:t or self::w:br[not(@w:type) or @w:type="textWrapping"] or self::w:cr or self::w:tab]'
    '[not(ancestor::w:del or ancestor::w:moveFrom or ancestor::w:drawing or ancestor::w:pict'
    ' or ancestor::w:object or ancestor::w:r[w:rPr/w:vanish[not(@w:val="0" or @w:val="false")]])]',
    namespaces=NS,
)
_BREAKS = {W+'br': '\n', W+'cr': '\n', W+'tab': '\t'}
_REVISION = etree.XPath('.//w:ins | .//w:del | .//w:moveFrom | .//w:moveTo | .//w:pPrChange | .//w:rPrChange',
                        namespaces=NS)
_STRUCTURE = etree.XPath('./w:bookmarkStart | ./w:bookmarkEnd | ./w:pPr/w:numPr | ./w:pPr/w:pageBreakBefore',
                          namespaces=NS)


def accepted_text(paragraph):
    # etree.XPath works with both python-docx objects and raw package nodes.
    return ''.join(_BREAKS.get(node.tag, node.text or '') for node in _VISIBLE(paragraph))


def narrative_block(node, ident, plain):
    value = accepted_text(node)
    simple = plain and node.find('.//w:vanish', NS) is None
    editable = simple and not _REVISION(node)
    block = dict(id=ident, kind='paragraph', text=value, editable=editable)
    if not editable or _STRUCTURE(node):
        block['structural_editable'] = False
    if simple and not editable:
        # Tracked text is available as a source, never as an editable run. Editing
        # inside an insertion would silently attribute our change to its author.
        block['tracked'] = True
    if node.find('w:pPr/w:rPr/w:del', NS) is not None:
        block['_join_next'] = True
    if not value.strip() and simple and not _STRUCTURE(node) and not block.get('_join_next'):
        block.update(editable=False, layout_spacer=True)
    return block


def final_blocks(physical):
    """Join deleted marks in the projection only. Never accept revisions in the DOCX."""
    blocks = []
    join = False
    for block in physical:
        if join and block['kind'] == 'paragraph':
            prior = blocks[-1]
            prior.setdefault('source_ids', [prior['id']]).append(block['id'])
            prior['text'] += block['text']
            prior['tracked'] = prior.get('tracked', False) and (
                block['editable'] or block.get('tracked', False) or block.get('layout_spacer', False))
        else:
            blocks.append(block)
        join = block.pop('_join_next', False)
    content = [i for i, block in enumerate(blocks) if not block.get('layout_spacer')]
    if content:
        return blocks[content[0]:content[-1]+1]
    if blocks:
        # An empty chapter still needs one text anchor. Any other blank paragraphs
        # are layout, including the whitespace immediately before the next heading.
        target = next((b for b in blocks if not b.get('tracked')), None)
        return [dict(id=target['id'], kind='paragraph', text='', editable=True)] if target else blocks
    return []


def historical_paragraphs(blocks):
    """Only candidate wording is normalized. Original blocks retain lone punctuation."""
    return [b['text'] for b in blocks if b['kind'] == 'paragraph'
            and (b['editable'] or b.get('tracked')) and b['text'].strip()
            and not re.fullmatch(r'[.。．]+', b['text'].strip())]


def narrative_edits(blocks, paragraphs):
    """Plan a whole-chapter replacement using the original block IDs, in body order."""
    targets = [b for b in blocks if b['kind'] == 'paragraph' and b['editable']]
    if not targets or any(b['kind'] == 'paragraph' and not b['editable']
                          and not b.get('layout_spacer') for b in blocks):
        raise ValueError('The chapter contains protected content. Edit the available paragraphs individually.')
    values = list(paragraphs) or ['']
    body = [b for b in blocks if b['kind'] == 'paragraph']
    if len(body) == len(values) and any(b.get('layout_spacer') for b in body):
        if any(value.strip() for b, value in zip(body, values) if b.get('layout_spacer')):
            raise ValueError('Keep the protected layout spacing between Word paragraphs.')
        values = [value for b, value in zip(body, values) if not b.get('layout_spacer')]
    if len(targets) != len(values) and len(targets) > 1 and len(blocks) != len(targets):
        raise ValueError('Do not merge or split wording across protected Word objects.')
    # Keep common end paragraphs attached to their own anchors and styles.
    # Retain one adjacent anchor if all the change does is insert new paragraphs.
    while len(targets) > 1 and values and values[-1] == targets[-1]['text']:
        targets.pop()
        values.pop()
    edits = []
    for i, block in enumerate(targets):
        segment = values[i:] if i == len(targets)-1 else values[i:i+1]
        if segment != [block['text']]:
            edits.append({'id': block['id'], 'text': '\n'.join(segment), 'paragraphs': segment})
    return edits


# New paragraphs inherit text layout, never numbering, IDs, outline levels,
# section breaks, revision marks or the source paragraph's pagination boundary.
_LAYOUT = {W + tag for tag in ('pStyle', 'spacing', 'ind', 'jc', 'tabs', 'contextualSpacing',
                               'keepLines', 'widowControl', 'bidi', 'textAlignment', 'rPr')}


def _new_body_paragraph(source):
    paragraph = etree.Element(W+'p')
    properties = source.find('w:pPr', NS)
    if properties is not None:
        layout = etree.SubElement(paragraph, W+'pPr')
        for entry in properties:
            if entry.tag not in _LAYOUT:
                continue
            if entry.tag == W+'pStyle' and re.match(
                    r'(?:heading|标题|title|subtitle|[1-9]$)', entry.get(W+'val', ''), re.I):
                continue
            layout.append(deepcopy(entry))
    return paragraph


def _split(node, values):
    """Distribute runs by character offsets after a text diff, including soft breaks."""
    result = [node] + [_new_body_paragraph(node) for _ in values[1:]]
    for previous, following in zip(result, result[1:]):
        previous.addnext(following)
    index, remaining = 0, len(values[0])
    for original in list(node):
        if original.tag == W+'pPr':
            continue
        if original.tag != W+'r':
            if index:
                result[index].append(original)
            continue
        while not remaining and index < len(values)-1:
            index += 1
            remaining = len(values[index])
        if index:
            result[index].append(original)
        run = original
        for token in list(original):
            if token.tag == W+'rPr':
                continue
            value = _BREAKS.get(token.tag, token.text or '')
            if value and not remaining:
                while not remaining:
                    index += 1
                    remaining = len(values[index])
                run = _styled_run(original, result[index])
            if run is not original:
                run.append(token)
            while len(value) > remaining:
                token.text = value[:remaining]
                token.set(SPACE, 'preserve')
                value = value[remaining:]
                remaining = 0
                while not remaining:
                    index += 1
                    remaining = len(values[index])
                run = _styled_run(original, result[index])
                token = etree.SubElement(run, W+'t')
                token.text = value
                token.set(SPACE, 'preserve')
            remaining -= len(value)
    return result


def _styled_run(source, paragraph):
    run = etree.SubElement(paragraph, W+'r')
    props = source.find('w:rPr', NS)
    if props is not None:
        run.append(deepcopy(props))
    return run


def _structured(blocks, edits):
    requested = {}
    for edit in edits:
        values = edit.get('paragraphs')
        if values is None:
            if edit.get('text') is None:
                continue
            # A merge has one surviving paragraph, for which clients may keep
            # the legacy text field, and explicit [] for the removed anchors.
            values = [edit['text']]
        ident = edit['id']
        if ident not in blocks or ident in requested:
            raise ValueError('The selected Word block changed or was selected twice.')
        if (not isinstance(values, list) or not all(isinstance(line, str) for line in values)
                or edit.get('text') != '\n'.join(values) or '\r' in edit['text']
                or len(values) > 250 or len(edit['text']) > 20000):
            raise ValueError('Check the paragraph boundaries and the displayed text.')
        if edit.get('rows') is not None or edit.get('sample_grid') is not None or (not values and edit.get('table_after')):
            raise ValueError('Choose a paragraph to edit its paragraph boundaries.')
        block, _ = blocks[ident]
        if (block['kind'] != 'paragraph' or not block['editable']
                or (len(values) != 1 and not block.get('structural_editable', True))):
            raise ValueError('Cannot split or remove protected Word content.')
        requested[ident] = values
    return requested


def _groups(blocks, requested):
    """Only adjacent, explicitly deleted anchors may donate runs to a merge."""
    previous = None
    barrier = False
    for ident, (block, node) in blocks.items():
        if ident not in requested:
            barrier |= block['kind'] != 'paragraph' or not block.get('structural_editable', block['editable'])
            continue
        if not requested[ident] and previous and barrier:
            raise ValueError('Do not merge text across protected Word objects.')
        if requested[ident]:
            previous = ident
            barrier = not block.get('structural_editable', True)
    removed = {node for ident, (_, node) in blocks.items()
               if requested.get(ident) == [] and not ident.startswith('after-')}
    for ident, (_, node) in blocks.items():
        if not requested.get(ident):
            continue
        adjacent = []
        following = node.getnext()
        while following in removed:
            adjacent.append(following)
            following = following.getnext()
        yield ident, node, adjacent


def apply_narrative(blocks, edits, replace, heading):
    """Return the original ID -> surviving physical elements, plus the change flag."""
    requested = _structured(blocks, edits)
    written = {}
    changed = False
    for ident, node, adjacent in _groups(blocks, requested):
        values = requested[ident]
        if ident.startswith('after-'):
            if values == ['']:
                written[ident] = []
                continue
            paragraph = etree.Element(W+'p')
            node.addnext(paragraph)
            node = paragraph
            changed = True
        for following in adjacent:
            # Keep the second paragraph's character styles on any retained text.
            for child in list(following):
                if child.tag != W+'pPr':
                    node.append(child)
        changed |= values != [blocks[ident][0]['text']]
        replace(node, ''.join(values))
        written[ident] = _split(node, values) if len(values) > 1 else [node]
        if any(heading(p) for p in written[ident]):
            raise ValueError('A paragraph looks like a new chapter heading. Check the chapter boundaries.')
    for ident, values in requested.items():
        if values:
            continue
        written[ident] = []
        if not ident.startswith('after-'):
            node = blocks[ident][1]
            node.getparent().remove(node)
            changed = True
    return written, changed
