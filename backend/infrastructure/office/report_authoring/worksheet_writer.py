"""Surgical Chapter 6 updates to an isolated DOCX package. No publication or signing."""
from contextlib import nullcontext
from copy import copy, deepcopy
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

from lxml import etree

from backend.infrastructure.files.report_authoring_assets import readable_word_bytes
from backend.infrastructure.office.office_file_password_gateway import OfficeFilePasswordError
from backend.infrastructure.office.office_protected_document_gateway import (
    OfficeProtectedDocumentError, ProtectedWordPackageGateway,
)
from .cell_typography import format_cell_text
from .chapters import PART, W, _parse_body, _root
from .pagination import protect_expanded_results
from .word_projection import LastWordProjection
from .results_worksheet import _groups, read_result_tables
from .table_cells import editable_cell, visible_rows, write_cell
from .word_copy import NS
from .worksheet_context import group_key, step_context


# A save alternates between the draft basis, the current Word and the proposal.
_body_results = LastWordProjection(capacity=3)


def read_worksheet(content: bytes) -> tuple[list, dict]:
    """Return the existing final-view projection and per-step basis in one read."""
    return _read_projection(content, for_details=False)[:2]


def read_detail_layout(content: bytes) -> tuple[list, dict, dict, dict]:
    """Check copying a whole row separately from updating only its two result cells."""
    return _read_projection(content, for_details=True)


def _read_projection(content, *, for_details):
    plain = content.startswith(b'PK')
    clear = nullcontext(content) if plain else readable_word_bytes(content)
    try:
        with clear as package, ZipFile(BytesIO(package)) as archive:
            if for_details:
                _check_package(archive)
            xml = archive.read(PART)

            def project():
                root, tables = _parse_body(xml), []
                groups = _groups(root, physical_tables=tables)
                return groups, step_context(root, groups), *_detail_blocks(groups, tables)

            return _body_results.read(xml, project) if plain else project()
    except (BadZipFile, KeyError, etree.XMLSyntaxError) as exc:
        raise ValueError('Cannot read the Word document.') from exc


def read_step_context(content: bytes) -> dict:
    return read_worksheet(content)[1]


def _check_package(archive):
    names = archive.namelist()
    if len(set(names)) != len(names) or any(n.lower().startswith('_xmlsignatures/') for n in names):
        raise ValueError('A signed or ambiguous Word package cannot be edited.')
    if 'word/settings.xml' in names:
        settings = etree.fromstring(archive.read('word/settings.xml'),
                                    parser=etree.XMLParser(resolve_entities=False, no_network=True))
        protection = settings.find('w:documentProtection', NS)
        if protection is not None and protection.get(W + 'enforcement') in {'1', 'true', 'on'}:
            raise ValueError('The Word document is restricted. Check it in Word.')


def _physical_row(table, rows, index, cells=None):
    if cells is None:
        cells = visible_rows(table)
    if (table.getparent().tag != W + 'body' or len(cells) != len(rows) + 1
            or any(len(row) != 6 for row in cells)):
        raise ValueError('A controlled Word results table requires manual review.')
    selected = cells[index + 1]
    physical = selected[0].getparent()
    if physical.xpath('.//w:ins | .//w:del | .//w:moveFrom | .//w:moveTo | .//w:cellDel | .//w:sdt',
                      namespaces=NS):
        raise ValueError('Resolve tracked changes or controls in this Word row before writing.')
    return selected


def _shade_plain_cell(cell):
    # No custom cell decoration, tracked edits, fields, page controls, or
    # merged/complex content may be reformatted to display a temporary mark.
    if cell.xpath('.//w:shd | .//w:highlight | .//w:tcPrChange | .//w:gridSpan | .//w:vMerge | .//w:hMerge'
                  ' | .//w:p/*[not(self::w:r or self::w:pPr)] | .//w:r/*[not(self::w:rPr or self::w:t'
                  ' or self::w:br or self::w:tab)] | ./w:tbl', namespaces=NS):
        return False
    props = cell.find('w:tcPr', NS)
    if props is None:
        props = etree.Element(W + 'tcPr')
        cell.insert(0, props)
    shade = etree.Element(W + 'shd', {W + 'val': 'thinDiagStripe', W + 'fill': 'FFF4CE', W + 'color': 'D7CDA7'})
    # Hatch remains visible on monochrome prints without altering the wording,
    # font, text runs or row height. Keep CT_TcPr children in schema order.
    position = next((i for i, item in enumerate(props)
                     if item.tag not in {W + 'cnfStyle', W + 'tcW', W + 'tcBorders'}), len(props))
    props.insert(position, shade)
    return True


def shade_pending_entries(document, unconfirmed):
    """Only annotate uniquely matched cells in the private working copy."""
    tables = []
    groups = _groups(document, physical_tables=tables)
    changed = False
    for group, table in zip(groups, tables, strict=True):
        label = group_key(group['label'])
        physical = visible_rows(table)
        for index, row in enumerate(group['rows']):
            values = unconfirmed.get((label, row[0].strip())) if row else None
            if not values:
                continue
            try:
                cells = _physical_row(table, group['rows'], index, physical)
            except ValueError:
                # Global DRAFT watermark still identifies the complex original.
                continue
            for col, name in ((4, 'result'), (5, 'comment')):
                if name in values and row[col] == values[name]:
                    changed |= _shade_plain_cell(cells[col])
    return changed


def _update(group, table, row, cells):
    token = row['step_token']
    matches = [i for i, values in enumerate(group['rows']) if values[0].strip() == token]
    if not token or len(matches) != 1:
        raise ValueError('The Word step is missing or ambiguous.')
    index = matches[0]
    values = group['rows'][index]
    if (' '.join(values[1].lower().split()) != ' '.join(row['test'].lower().split())
            or values[2].strip() != row['requirement'].strip()
            or values[3].strip() != row['description'].strip()):
        raise ValueError('The original Word test, requirement or step description differs.')
    if values[4:] != [row['base_result'], row['base_comment']]:
        raise ValueError('The original Word Result or Comment changed. Check it before saving.')
    if values[4:] == [row['result'], row['comment']]:
        return False
    physical = _physical_row(table, group['rows'], index, cells)
    for col, name in ((4, 'result'), (5, 'comment')):
        value = row[name]
        if values[col] == value:
            continue
        cell = physical[col]
        if cell.xpath('.//w:bookmarkStart | .//w:bookmarkEnd | .//w:numPr', namespaces=NS):
            raise ValueError('Keep bookmarks or numbering intact. Update this cell in Word.')
        write_cell(cell, value)
        for paragraph in cell.findall('w:p', NS):
            format_cell_text(paragraph, fallback=not values[col])
        values[col] = value
    return True


def _edit(clear, rows):
    with ZipFile(BytesIO(clear)) as archive:
        _check_package(archive)
        root, tables = _root(archive), []
        groups = _groups(root, physical_tables=tables)
        seen, changed, tables_by_index = set(), False, {}
        for row in rows:
            key = group_key(row['group_label']), row['step_token']
            indices = [i for i, group in enumerate(groups) if group_key(group['label']) == key[0]]
            if not key[0] or len(indices) != 1 or key in seen:
                raise ValueError('The Word group is missing, ambiguous or targeted twice.')
            seen.add(key)
            index = indices[0]
            if index not in tables_by_index:
                tables_by_index[index] = visible_rows(tables[index])
            if _update(groups[index], tables[index], row, tables_by_index[index]):
                changed = True
        if not changed:
            return clear, groups
        return _copy_package(root, archive), groups


def _copy_package(root, archive):
    xml = etree.tostring(root, xml_declaration=True, standalone=True, encoding='UTF-8')
    output = BytesIO()
    with ZipFile(output, 'w') as result:
        result.comment = archive.comment
        for part in archive.infolist():
            result.writestr(copy(part), xml if part.filename == PART else archive.read(part))
    return output.getvalue()


def _detail_cells(table, rows, index, cells):
    physical = _physical_row(table, rows, index, cells)
    row = physical[0].getparent()
    if row.xpath('.//w:bookmarkStart | .//w:bookmarkEnd', namespaces=NS):
        raise ValueError('This row contains a Word bookmark.')
    if row.xpath('.//w:numPr | .//w:vMerge | .//w:hMerge'
                 ' | .//w:gridSpan[@w:val!="1"] | .//w:drawing | .//w:fldChar | .//w:fldSimple'
                 ' | .//w:commentRangeStart | .//w:commentRangeEnd | .//w:tbl', namespaces=NS) or any(
            not editable_cell(cell) for cell in physical):
        raise ValueError('This row contains protected numbering, formatting or objects.')
    return physical


def _detail_blocks(groups, tables):
    blocked, result_blocks = {}, {}
    for group, table in zip(groups, tables, strict=True):
        label = group_key(group['label'])
        cells = visible_rows(table)
        for index, row in enumerate(group['rows']):
            token = row[0].strip()
            base, _, suffix = token.rpartition('-')
            if base and suffix.isdecimal():
                blocked.setdefault((label, base), f'Step {token} already exists in the report.')
            try:
                _detail_cells(table, group['rows'], index, cells)
            except ValueError as exc:
                blocked[label, token] = str(exc)
                try:
                    physical = _physical_row(table, group['rows'], index, cells)
                except ValueError as row_error:
                    result_blocks[label, token] = str(row_error)
                    continue
                for col, name in ((4, 'Result'), (5, 'Comment')):
                    cell = physical[col]
                    if not editable_cell(cell) or cell.xpath(
                            './/w:bookmarkStart | .//w:bookmarkEnd | .//w:numPr | .//w:vMerge | .//w:hMerge'
                            ' | .//w:gridSpan[@w:val!="1"]', namespaces=NS):
                        result_blocks[label, token] = f'The {name} cell contains protected Word objects or formatting.'
                        break
    return blocked, result_blocks


def _replace_parent(physical, values):
    row = physical[0].getparent()
    for fields in values:
        clone = deepcopy(row)
        for column, (cell, text) in enumerate(zip(clone.findall('w:tc', NS), fields, strict=True)):
            write_cell(cell, text)
            for p in cell.findall('w:p', NS):
                # Keep the template's plan columns. Only Result and Comment
                # use the same empty-cell fallback as ordinary worksheet entry.
                format_cell_text(p, fallback=column >= 4)
        row.addprevious(clone)
    row.getparent().remove(row)


def expand_details(content, expansions, *, numbers=None):
    """Project main numbers and expand verified blank parents in a disposable output package."""
    numbers = numbers or {}
    targets = expansions.keys() | numbers.keys()
    with ZipFile(BytesIO(content)) as archive:
        _check_package(archive)
        root, tables = _root(archive), []
        groups = _groups(root, physical_tables=tables)
        seen = set()
        for group, table in zip(groups, tables, strict=True):
            label = group_key(group['label'])
            if not any((label, row[0].strip()) in targets for row in group['rows']):
                continue
            cells = visible_rows(table)
            expected = []
            for index, row in enumerate(group['rows']):
                key = label, row[0].strip()
                if key not in targets:
                    expected.append(row)
                    continue
                if key in seen:
                    raise ValueError(f'Check duplicate Chapter 6 step numbers in Group {label}.')
                seen.add(key)
                if key not in expansions:
                    cell = _physical_row(table, group['rows'], index, cells)[0]
                    write_cell(cell, numbers[key])
                    expected.append([numbers[key], *row[1:]])
                    continue
                if any(row[4:]) or not expansions[key]:
                    raise ValueError(f'Group {label} Step {key[1]} needs a unique blank parent row.')
                _replace_parent(_detail_cells(table, group['rows'], index, cells), expansions[key])
                expected.extend(expansions[key])
            if len({row[0].strip() for row in expected}) != len(expected):
                raise ValueError(f'Check duplicate Chapter 6 step numbers in Group {label}.')
            group['rows'] = expected
            if any(key[0] == label for key in expansions):
                protect_expanded_results(table)
        if seen != targets:
            raise ValueError('Check missing execution detail destinations in Chapter 6.')
        output = _copy_package(root, archive)
    if _readback(output) != groups:
        raise ValueError('Chapter 6 detail verification failed. The original was not changed.')
    return output


def _edit_protected(content, rows):
    gateway = ProtectedWordPackageGateway()
    with TemporaryDirectory(prefix='connlab-worksheet-') as directory:
        source, copy_path = Path(directory) / 'source.docx', Path(directory) / 'copy.docx'
        source.write_bytes(content)
        state = gateway.stage_editable_copy(source, copy_path)
        clear = copy_path.read_bytes()
        changed, expected = _edit(clear, rows)
        if changed == clear:
            return content, expected
        copy_path.write_bytes(changed)
        gateway.restore_password_protection(copy_path, state)
        return copy_path.read_bytes(), expected


def _readback(content):
    # Check the actual output independently. Only protected packages need a temporary copy.
    if not content.startswith(b'PK'):
        return read_result_tables(content)
    with ZipFile(BytesIO(content)) as archive:
        return _groups(_root(archive))


def write_worksheet(content: bytes, rows: list[dict]) -> bytes:
    """Apply only caller-authorized, unique rows with exact original values, then verify all groups."""
    if not rows:
        return content
    try:
        edit = _edit if content.startswith(b'PK') else _edit_protected
        output, expected = edit(content, rows)
        if output != content and _readback(output) != expected:
            raise ValueError('The Word results failed verification. The original was not changed.')
        return output
    except (BadZipFile, KeyError, etree.XMLSyntaxError, OfficeFilePasswordError,
            OfficeProtectedDocumentError) as exc:
        raise ValueError('Cannot safely update the Word results. Check the original document.') from exc
