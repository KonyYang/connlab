"""Bind Chapter 6 photo sequences to physical Group grids in an unchanged Word tree."""

from unicodedata import normalize

from .photo_slots import NS
from .sample_photo_groups import _TITLE, read_groups
from .sample_photo_layout import W, is_photo_table
from .sample_photo_numbers import figure_index, figure_start


def _positions(root, chapter, body, stop):
    # Import at the call boundary: the worksheet and chapter readers share headings.
    from .results_worksheet import _GROUP_HEADING, _result_grids

    start = int(chapter['id'].split('-')[0])
    indexes = {node: i for i, node in enumerate(body) if start < i < stop}
    seen, located = set(), []
    for label, heading, table, rows in _result_grids(root):
        key = normalize('NFKC', label).casefold()
        if (key in seen or len(rows) < 2 or heading not in indexes or table not in indexes
                or indexes[heading] >= indexes[table]):
            raise ValueError('Check repeated, nested or incomplete Group tables in Word before editing photos.')
        seen.add(key)
        located.append((label, indexes[heading], indexes[table]))
    headings = {index for _, index, _ in located}
    # A heading with no recognized grid must not donate its photographs to the preceding Group.
    for block in chapter['blocks']:
        if block['kind'] != 'paragraph':
            continue
        if (_GROUP_HEADING.fullmatch(' '.join(block['text'].split()))
                and int(block['id'].split('-')[0]) not in headings):
            raise ValueError('Check the unmatched Group heading in Word before editing photos.')
    return located


def _overview(owner, chapter, body, start, stop, blocks, images, targets, index):
    anchor = body[start - 1]
    first = figure_start(owner.root, anchor, index=index)
    nodes = body[start:stop]
    local = {node: blocks[node] for node in nodes if node in blocks}
    for node in nodes:
        caption = node.find('w:pPr/w:pStyle[@w:val="Caption"]', NS) is not None
        if not images[node] and (is_photo_table(node)
                or node.xpath('.//w:drawing|.//w:object|.//w:pict', namespaces=NS)
                or (caption and not _TITLE.fullmatch(local.get(node, {}).get('text', '')))):
            raise ValueError('Check this unsupported illustration or caption in Word before adding Group photos.')
    plan = read_groups(chapter, body, start, stop, images, targets, blocks=local)
    if any(not group.view['photos'] or group.title is None for group in plan.groups):
        raise ValueError('Check the unmatched photo or caption in Word before changing Group photos.')
    if plan.groups and plan.start != first:
        raise ValueError('Check the Group figure number sequence in Word before changing photos.')
    plan.start = first
    return plan


def result_photos(owner, chapter, body, stop, images, unsupported):
    entries = chapter['result_photos'] = []
    try:
        grids = _positions(owner.root, chapter, body, stop)
        index = figure_index(owner.root)
    except ValueError as exc:
        chapter['result_photos_warning'] = str(exc)
        return
    blocks = {body[int(b['id'].split('-')[0])]: b for b in chapter['blocks']}
    for i, (label, _, position) in enumerate(grids):
        end = grids[i + 1][1] if i + 1 < len(grids) else stop
        ident = (chapter['id'], label)
        entry = {'group_label': label, 'grid_index': position}
        entries.append(entry)
        nodes = body[position + 1:end]
        # Keep hand-authored Word material visible. Only managed rows can be rearranged.
        targets = {slot.slot_id: (dict(editable=is_photo_table(node) and not unsupported(slot, drawing)), drawing)
                   for node in nodes for slot, drawing in images[node]}
        try:
            plan = _overview(owner, chapter, body, position + 1, end, blocks, images, targets, index)
        except ValueError as exc:
            entry['issue'] = str(exc)
            continue
        owner.targets[ident] = targets
        owner.overviews[ident] = plan
        owner.group_tables[ident] = body[position]
        entry['photo_plan'] = plan.public()


def protect_result_openings(tables):
    """A photo edit may reflow Chapter 6. Add only missing pagination flags."""
    from .chapters import _heading, _plain
    from .narrative import accepted_text
    from .pagination import _pagination_flag
    from .results_worksheet import _GROUP_HEADING

    def keep(paragraph):
        if paragraph.find('w:pPr/w:keepNext', NS) is None:
            _pagination_flag(paragraph, 'pPr', 'keepNext', True)

    def simple(p):
        return (p is not None and _plain(p) and not p.xpath(
            './/w:ins|.//w:del|.//w:vanish|.//w:pPrChange|.//w:pageBreakBefore', namespaces=NS))

    for table in tables:
        rows = table.findall('w:tr', NS)[:2]
        if len(rows) != 2 or any(len(row.findall('w:tc', NS)) != 6 or row.xpath(
                './/w:tbl|.//w:ins|.//w:del|.//w:moveFrom|.//w:sdt|.//w:fldChar|.//w:fldSimple'
                '|.//w:trPrChange|.//w:drawing|.//w:pageBreakBefore|.//w:br[@w:type="page"]',
                namespaces=NS) for row in rows):
            continue
        for row in rows:
            if row.find('w:trPr/w:cantSplit', NS) is None:
                _pagination_flag(row, 'trPr', 'cantSplit', True)
        for p in rows[0].xpath('./w:tc/w:p', namespaces=NS):
            keep(p)
        group = table.getprevious()
        if not simple(group) or not _GROUP_HEADING.fullmatch(' '.join(accepted_text(group).split())):
            continue
        keep(group)
        previous = group.getprevious()
        if simple(previous) and ' '.join(accepted_text(previous).split()) == (
                'Unless otherwise specified, assessment of conformity to requirements is based on simple acceptance.'):
            keep(previous)
            previous = previous.getprevious()
        if simple(previous) and (heading := _heading(previous)) and heading[0] == 6:
            keep(previous)
