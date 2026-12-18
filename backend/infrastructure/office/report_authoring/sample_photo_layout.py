"""Native, proportionally fitted report photographs with shared captions."""

from docx.oxml.shape import CT_Inline
from lxml import etree

from .photo_slots import NS

W = '{' + NS['w'] + '}'
VAL = W + 'val'
MARK = 'ConnLab sample photographs'


def _w(parent, tag, value=None):
    node = etree.SubElement(parent, W + tag)
    if value is not None:
        node.set(VAL, str(value))
    return node


def _paragraph(parent, value='', *, group=False):
    p = _w(parent, 'p')
    props = _w(p, 'pPr')
    if group:
        _w(props, 'pStyle', 'Caption')
    else:
        _w(props, 'keepNext')
    _w(props, 'keepLines')
    spacing = _w(props, 'spacing')
    spacing.set(W+'after', '60')
    if group:
        spacing.attrib.update({W+'line': '360', W+'lineRule': 'auto'})
    else:
        spacing.set(W+'before', '60')
    _w(props, 'jc', 'center')
    if value:
        run = _w(p, 'r')
        if group:
            # E-3707 does not define a Caption style. Keep its report captions
            # readable even if the destination Word installation has no such style.
            fmt = _w(run, 'rPr')
            _w(fmt, 'rFonts').attrib.update({W+k: 'Arial' for k in ('ascii', 'hAnsi', 'eastAsia', 'cs')})
            _w(fmt, 'b')
            _w(fmt, 'sz', 22)
            _w(fmt, 'u', 'single')
        _w(run, 't').text = value
    return p


def fit(size, box):
    scale = min(bound / pixels for bound, pixels in zip(box, size))
    return tuple(max(1, round(pixels * scale)) for pixels in size)


def _width(anchor):
    # The first following sectPr describes the section containing the insertion.
    sections = anchor.xpath('self::w:sectPr | ./w:pPr/w:sectPr | following::w:sectPr[1]', namespaces=NS)
    if not sections:
        return 9000
    section = sections[0]
    page = section.find('w:pgSz', NS)
    margins = section.find('w:pgMar', NS)
    columns = section.find('w:cols', NS)
    width = int(page.get(W+'w', 12240)) if page is not None else 12240
    width -= sum(int(margins.get(W+k, 1440)) for k in ('left','right')) if margins is not None else 2880
    count = int(columns.get(W+'num', 1)) if columns is not None else 1
    return max(720, (width - 720*(count-1)) // max(count, 1))


def _new_row(anchor, count=2):
    width = _width(anchor) // max(2, count)
    table = etree.Element(W+'tbl')
    props = _w(table, 'tblPr')
    _w(props, 'tblW').attrib.update({W+'w':str(width*count), W+'type':'dxa'})
    _w(props, 'jc', 'center')
    _w(props, 'tblLayout').set(W+'type','fixed')
    _w(props, 'tblCaption', MARK)
    grid = _w(table, 'tblGrid')
    row = _w(table, 'tr')
    _w(_w(row, 'trPr'), 'cantSplit')
    for _ in range(count):
        _w(grid, 'gridCol').set(W+'w', str(width))
        cell = _w(row, 'tc')
        props = _w(cell, 'tcPr')
        _w(props, 'tcW').attrib.update({W+'w':str(width), W+'type':'dxa'})
        _w(props, 'vAlign', 'center')
        _paragraph(cell)
    anchor.addprevious(table)
    return row.find('w:tc', NS)


def is_photo_table(table):
    return table is not None and table.xpath('./w:tblPr/w:tblCaption/@w:val', namespaces=NS) == [MARK]


def _available(anchor):
    table = anchor.getprevious()
    if is_photo_table(table):
        cells = table.findall('w:tr/w:tc', NS)
        if len(cells) == 2:
            cell = cells[-1]
            # Only reuse our untouched spare cell. Do not remove hidden or manual content.
            p = cell.find('w:p', NS)
            if ([n.tag for n in cell] == [W+'tcPr', W+'p'] and [n.tag for n in p] == [W+'pPr']
                    and cell.find('w:tcPr/w:tcW', NS) is not None):
                return cell
    return _new_row(anchor)


def insert(anchor, shape_id, rel_id, size, caption, *, single=False):
    cell = _new_row(anchor, 1) if single else _available(anchor)
    width = int(cell.find('w:tcPr/w:tcW', NS).get(W+'w'))
    cx, cy = fit(size, (max(240, width-300)*635, 2200000))
    inline = CT_Inline.new_pic_inline(shape_id, rel_id, f'Sample {shape_id}', cx, cy)
    p = cell.find('w:p', NS)
    drawing = _w(_w(p, 'r'), 'drawing')
    drawing.append(etree.fromstring(etree.tostring(inline)))
    image = drawing.find('.//a:blip', NS)
    if caption:
        replace_caption(image, caption)
    return image


def add_group(anchor, caption):
    paragraph = _paragraph(etree.Element('temporary'), caption, group=True)
    # Some templates inherit keepNext from Caption. End the keep-chain here.
    keep = etree.Element(W+'keepNext')
    keep.set(VAL, '0')
    paragraph.find(W+'pPr').insert(1, keep)
    anchor.addprevious(paragraph)
    return paragraph


def row_sizes(count, layout, *, results=False):
    if layout == 'triples' or (results and layout == 'auto' and count == 3):
        return [min(count-i, 3) for i in range(0, count, 3)]
    if layout == 'single':
        return [1] * count
    head = int(layout == 'first' or (layout == 'auto' and count % 2))
    return [1] * head + [2] * ((count-head)//2) + [1] * ((count-head) % 2)


def row_cells(anchor, count, layout, *, columns):
    # Word coalesces adjacent tables. Share the grid between rows so a final pair
    # or singleton occupies the full width below a three-across row.
    row = _new_row(anchor, columns).getparent()
    if count < columns:
        cells = row.findall(W+'tc')
        for cell in cells[count:]:
            row.remove(cell)
        span = columns // count
        for cell in cells[:count]:
            props = cell.find(W+'tcPr')
            size = props.find(W+'tcW')
            size.set(W+'w', str(int(size.get(W+'w')) * span))
            props.insert(1, etree.Element(W+'gridSpan', {VAL: str(span)}))
    props = row.getparent().find(W+'tblPr')
    _w(props, 'tblDescription', layout)
    return row.findall(W+'tc')


def place(cell, *, shape_id, rid, size, image, label, rows, rotation=0, results=False):
    """Move an existing drawing intact or add a proportionally fitted inline picture."""
    width = int(cell.find('w:tcPr/w:tcW', NS).get(W+'w'))
    cells = len(cell.getparent().findall(W+'tc'))
    if cells == 1 and rows > 1:
        width //= 2
    # Two views fit in the approved 6.48 cm result frame. For three views
    # use a 5 cm square bound, including portrait photos, within the actual grid.
    height = min(2331720 if results else 2200000, 5150000 // min(rows, 3))
    box = (max(240, width-300)*635, height)
    if cells == 3:
        box = tuple(min(edge, 1800000) for edge in box)
    # Word stores the unrotated drawing frame. Fit its displayed bounds, retaining
    # the original JPEG/PNG and the true aspect ratio across repeated turns.
    cx, cy = fit(size, box[::-1] if rotation % (180 * 60000) else box)
    run = _w(cell.find(W+'p'), 'r')
    if image is None:
        drawing = _w(run, 'drawing')
        inline = CT_Inline.new_pic_inline(shape_id, rid, f'Sample {shape_id}', cx, cy)
        drawing.append(etree.fromstring(etree.tostring(inline)))
        image = drawing.find('.//a:blip', NS)
    else:
        drawing = image.xpath('ancestor::w:drawing[1]', namespaces=NS)[0]
        run.append(drawing)
        for extent in (drawing.find('wp:inline/wp:extent', NS), drawing.find('.//pic:spPr/a:xfrm/a:ext', NS)):
            extent.set('cx', str(cx))
            extent.set('cy', str(cy))
    transform = drawing.find('.//pic:spPr/a:xfrm', NS)
    if rotation:
        transform.set('rot', str(rotation))
    else:
        transform.attrib.pop('rot', None)
    props = drawing.find('wp:inline/wp:docPr', NS)
    if label:
        props.set('descr', label)
    else:
        props.attrib.pop('descr', None)
    return image


def replace_caption(node, caption):
    # Keep the individual label with its drawing. The numbering reader associates
    # consecutive image paragraphs with their shared figure title.
    p = node.xpath('ancestor::w:p[1]', namespaces=NS)[0]
    draw_id = node.xpath('ancestor::wp:inline/wp:docPr/@id', namespaces=NS)[0]
    name = '_ConnLabSampleLabel' + draw_id
    marks = p.xpath('./w:bookmarkStart[@w:name=$name]', name=name, namespaces=NS)
    if marks:
        start = marks[0]
        run = start.getnext()
        if (len(marks) != 1 or run is None or run.tag != W+'r'
                or [n.tag for n in run if n.tag != W+'rPr'] != [W+'br', W+'t']
                or run.getnext() is None or run.getnext().tag != W+'bookmarkEnd'
                or run.getnext().get(W+'id') != start.get(W+'id')):
            raise ValueError('Edit this structured caption directly in Word.')
        run.find('w:t', NS).text = caption
        return
    if len(p.xpath('.//w:drawing', namespaces=NS)) != 1 or p.xpath('.//w:t | .//w:object', namespaces=NS):
        raise ValueError('Edit the individual caption for this mixed Word paragraph directly in Word.')
    ids = p.getroottree().xpath('//w:bookmarkStart/@w:id', namespaces=NS)
    ident = str(max((int(i) for i in ids), default=0)+1)
    _w(p, 'bookmarkStart').attrib.update({W+'id':ident, W+'name':name})
    run = _w(p, 'r')
    _w(run, 'br')
    _w(run, 't').text = caption
    _w(p, 'bookmarkEnd').set(W+'id', ident)
