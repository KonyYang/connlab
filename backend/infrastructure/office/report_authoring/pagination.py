"""Bounded paragraph/row pagination protection, not a document-wide formatter."""
import re
from lxml import etree
from .managed_notes import managed_scope
from backend.infrastructure.office.report_authoring.word_copy import NS, text


def _node(name):
    return etree.Element(f'{{{NS["w"]}}}{name}')


def reflow_headings(root, changed_tables):
    """A shorter result can strand a later heading within the same page-flow segment.

    Preserve explicit page/section boundaries and explicit keepNext choices. Only
    previously unspecified Group-heading linkage is eligible; tables are untouched.
    """
    body = root.find('w:body', NS)
    changed_blocks = set()
    for table in changed_tables:
        block = table
        while block.getparent() is not body and block.getparent() is not None:
            block = block.getparent()
        changed_blocks.add(block)
    flowing, headings = False, []
    for block in body:
        if block in changed_blocks:
            flowing = True
            continue
        section = block.find('w:pPr/w:sectPr', NS)
        section_type = section.find('w:type', NS) if section is not None else None
        page_break = block.find('w:pPr/w:pageBreakBefore', NS)
        if ((page_break is not None and page_break.get(f'{{{NS["w"]}}}val', '1') not in {'0', 'false', 'off'})
                or block.xpath('.//w:br[@w:type="page"]', namespaces=NS)
                or (section is not None and (section_type is None or section_type.get(f'{{{NS["w"]}}}val') != 'continuous'))):
            flowing = False
        if not flowing or block.tag != _node('p').tag:
            continue
        label = ' '.join(text(block).split())
        if re.match(r'^(?:Appendix\b|\*.*End of Report)', label, re.I):
            flowing = False
            continue
        if not re.fullmatch(r'Group\s+.+?\s+Test Results', label, re.I):
            continue
        following, blanks = block.getnext(), []
        while following is not None and following.tag == _node('p').tag and not text(following).strip():
            if following.xpath('.//w:drawing|.//w:pict|.//w:br|./w:pPr/w:sectPr|./w:pPr/w:pageBreakBefore', namespaces=NS):
                break
            blanks.append(following)
            following = following.getnext()
        if (following is not None and following.tag == _node('tbl').tag
                and _known_table(following, customer=False)
                and all(item.find('w:pPr/w:keepNext', NS) is None for item in [block, *blanks])):
            headings.append((label, [block, *blanks]))
    return headings


def protect_reflow_headings(headings):
    for _, paragraphs in headings:
        for paragraph in paragraphs:
            _pagination_flag(paragraph, 'pPr', 'keepNext', True)


def protect_table_starts(root, *, customer=False, target_tables=None):
    """Only identified table openings change; explicit page breaks and later rows remain."""
    tables, groups = set(), []
    for paragraph in root.xpath('//w:body//w:p', namespaces=NS):
        if managed_scope(paragraph):
            continue
        label = ' '.join(text(paragraph).split())
        is_group = bool(re.fullmatch(r'Group\s+.+?\s+Test Results', label, re.I))
        if not is_group and not (customer and re.match(r'Temperature (?:Rise Measurements|rise — Group)', label, re.I)):
            continue
        following, blanks = paragraph.getnext(), []
        while following is not None and following.tag == _node('p').tag and not text(following).strip() and not following.xpath('.//w:drawing|.//w:pict', namespaces=NS):
            blanks.append(following); following = following.getnext()
        if (following is not None and following.tag == _node('tbl').tag
                and (target_tables is None or following in target_tables)
                and _known_table(following, customer=customer)):
            tables.add(following)
            for item in [paragraph, *blanks]:
                _pagination_flag(item, 'pPr', 'keepNext', True)
            if is_group:
                groups.append(label)
    if customer:
        tables.update(table for table in root.xpath('//w:body//w:tbl', namespaces=NS)
                      if (target_tables is None or table in target_tables) and _known_table(table, customer=True))
    for table in tables:
        rows = table.findall('w:tr', NS)
        _pagination_flag(rows[0], 'trPr', 'tblHeader', True)
        for row in rows[:2]:
            _pagination_flag(row, 'trPr', 'cantSplit', True)
        for paragraph in rows[0].xpath('./w:tc/w:p', namespaces=NS):
            _pagination_flag(paragraph, 'pPr', 'keepNext', True)
        # Do not chain the whole table or override any later data-row rule.
        for paragraph in rows[1].xpath('./w:tc/w:p', namespaces=NS):
            _pagination_flag(paragraph, 'pPr', 'keepNext', False)
    return groups


def _known_table(table, *, customer):
    rows = table.findall('w:tr', NS)
    if len(rows) < 2:
        return False
    headers = {' '.join(text(cell).split()).casefold() for cell in rows[0].findall('w:tc', NS)}
    return ({'result', 'comment'} <= headers or (customer and (
        {'test method', 'requirement'} <= headers or {'description', 'part #'} <= headers
        or rows[0].find('w:trPr/w:tblHeader', NS) is not None)))


def _pagination_flag(element, container_name, name, enabled):
    container = element.find('w:'+container_name, NS)
    if container is None:
        container = _node(container_name); element.insert(0, container)
    flag = container.find('w:'+name, NS)
    if flag is None:
        flag = _node(name)
        if container_name == 'pPr':
            index = 1 if len(container) and container[0].tag == _node('pStyle').tag else 0
        elif name == 'cantSplit':
            before = {'trHeight', 'tblHeader', 'tblCellSpacing', 'jc', 'hidden'}
            index = next((i for i, child in enumerate(container) if etree.QName(child).localname in before), len(container))
        else:
            before = {'tblCellSpacing', 'jc', 'hidden'}
            index = next((i for i, child in enumerate(container) if etree.QName(child).localname in before), len(container))
        container.insert(index, flag)
    flag.set(f'{{{NS["w"]}}}val', '1' if enabled else '0')


def keep_closing_note(body):
    """Keep a standard closing note with the end marker, without forcing a page."""
    tail = [child for child in body if child.tag != _node('sectPr').tag][-3:]
    if len(tail) != 3 or any(p.tag != _node('p').tag for p in tail):
        return
    if [''.join(t.text or '' for t in p.iter(_node('t').tag)).strip() for p in tail] != [
            'Note: Each new revision replaces/supersedes all previous revisions.', '', '*** End of Report ***']:
        return
    # Do not change an author's pagination choice, styles, fields, or graphics.
    for p in tail:
        if any(child.tag not in {_node('pPr').tag, _node('r').tag} for child in p):
            return
        if any(item.tag not in {_node('t').tag, _node('rPr').tag}
               for run in p.findall('w:r', NS) for item in run):
            return
        if any(item.tag not in {_node(key).tag for key in ('spacing', 'rPr', 'tabs', 'jc')}
               for item in p.findall('w:pPr/*', NS)):
            return
    for p in tail[:2]:
        _pagination_flag(p, 'pPr', 'keepNext', True)


def _keep_simple_rows(rows, columns):
    for row in rows:
        if row.xpath('./w:trPr/w:cantSplit|.//w:vMerge|.//w:gridSpan|.//w:tbl|.//w:drawing|.//w:object'
                     '|.//w:pict|.//w:ins|.//w:del|.//w:pageBreakBefore|.//w:br[@w:type="page"]', namespaces=NS):
            continue
        cells = row.findall('w:tc', NS)
        if len(cells) == columns and all(len(text(c)) < 750 and len(c.findall('w:p', NS)) <= 8 for c in cells):
            _pagination_flag(row, 'trPr', 'cantSplit', True)


def protect_expanded_results(table):
    """Detail rows may push ordinary tests onto the next page of the same generated table."""
    from .group_photos import protect_result_openings

    protect_result_openings([table])
    rows = table.findall('w:tr', NS)
    if rows[0].find('w:trPr/w:tblHeader', NS) is None:
        _pagination_flag(rows[0], 'trPr', 'tblHeader', True)
    _keep_simple_rows(rows[2:], 6)


def protect_method_rows(root):
    """Keep ordinary customer method rows intact. Preserve explicit and complex layout."""
    from backend.application.report_authoring.methods import method_headers
    from .chapters import W, _heading

    number = None
    for node in root.find('w:body', NS):
        if heading := _heading(node):
            number = heading[0]
        if number != 5 or node.tag != W+'tbl':
            continue
        rows = node.findall('w:tr', NS)
        if not rows or not method_headers([text(c) for c in rows[0].findall('w:tc', NS)]):
            continue
        _keep_simple_rows(rows[2:], 4)
