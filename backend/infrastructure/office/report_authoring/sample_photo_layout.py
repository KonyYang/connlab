"""Native, two-across sample photographs with editable captions."""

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
    _w(props, 'spacing').set(W+'after', '60')
    _w(props, 'jc', 'center')
    if value:
        _w(_w(p, 'r'), 't').text = value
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
    width = _width(anchor) // 2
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
        _w(_w(cell, 'tcPr'), 'tcW').attrib.update({W+'w':str(width), W+'type':'dxa'})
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
    anchor.addprevious(paragraph)
    return paragraph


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
