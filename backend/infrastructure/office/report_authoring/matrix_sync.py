"""Preview and apply Matrix changes to chapters 4–6 of a retained Word copy."""
from collections import Counter
from copy import deepcopy
import re
from urllib.parse import quote

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from lxml import etree

from backend.application.report_authoring.methods import (
    method_headers, method_item_key, preserve_marker, sequence_item_key,
)
from backend.infrastructure.office import test_report_document_gateway as gateway
from backend.infrastructure.office.office_protected_document_gateway import ProtectedWordPackageGateway
from backend.infrastructure.office.report_authoring.chapters import _heading
from .managed_notes import managed_scope
from .matrix_fields import details, normalized, protected, change_text, editable, unmarked_rows
from .table_cells import cell_text, editable_cell, visible_rows, write_cell
from .table_objects import linked_markers


GROUP = re.compile(r"(?:\d+(?:\.\d+)*[.)]?\s+)?Group\s+(.+?)\s+Test Results", re.I)
TABLE = qn("w:tbl")
PARAGRAPH = qn("w:p")


def text(node):
    return "".join(node.xpath(".//w:t/text()"))


def _value(cell):
    return "\n".join(Paragraph(p, None).text for p in cell.p_lst)


def _key(value):
    return " ".join(value.split()).casefold()


def _group_heading(node):
    return GROUP.fullmatch(" ".join(text(node).split())) if node.tag == PARAGRAPH and not managed_scope(node) else None


def _chapters(body, numbers=(4, 5, 6)):
    chapters = {}
    active = None
    for node in body:
        heading = None
        if node.tag == PARAGRAPH and not _group_heading(node):
            # The chapter reader operates on plain lxml nodes rather than python-docx XPath wrappers.
            heading = _heading(etree.fromstring(etree.tostring(node)))
        if heading:
            active = heading[0]
            if active in numbers:
                if active in chapters:
                    chapters[active] = []
                else:
                    chapters[active] = [node]
        elif chapters.get(active) and node.tag != qn("w:sectPr"):
            chapters[active].append(node)
    return chapters


def _rows(table):
    return [tuple(cell_text(cell).strip() for cell in row) for row in visible_rows(table)]


def _result_rows(table):
    # Result evidence uses physical Word row indices. Keep this path separate
    # from the accepted-view projection used for the two summary chapters.
    return [tuple(_value(cell).strip() for cell in row.tc_lst) for row in table.tr_lst]


def _display(rows):
    return "\n".join(" | ".join(row) for row in rows)


def _headers(table):
    rows = visible_rows(table)
    return tuple(_key(cell_text(cell)) for cell in rows[0]) if rows else ()


def _placeholder(body, anchors):
    """Discard approved examples even when the operator defers all Matrix chapters."""
    expected = {4: anchors.description_table, 5: anchors.method_table, 6: anchors.result_table}
    chapters = _chapters(body)
    placeholders = []
    for number, source in expected.items():
        tables = [node for node in chapters.get(number, [])
                  if node.tag == TABLE and _headers(node) == _headers(source._tbl)]
        if len(tables) != 1:
            raise ValueError(f"Cannot identify the approved example table in chapter {number}. Check the template.")
        placeholders.extend(tables)
    headings = [node for node in chapters[6] if (match := _group_heading(node)) and match[1] == "#"]
    if len(headings) != 1:
        raise ValueError("Cannot identify the approved example Group heading in chapter 6.")
    for node in [*placeholders, *headings]:
        node.getparent().remove(node)


class _Plan:
    def __init__(self, selected, initial_tables=None):
        self.initial_tables = initial_tables
        self.selected = selected
        self.invalidated = []
        self.method_dependencies = {}
        self.field_items = {}
        self.issues = []
        self.location_issues = []
        self.changes = []
        self.warnings = []

    def issue(self, chapter, message, group=None, token=None, *, location=True):
        issue = dict(chapter=chapter, message=message)
        if group is not None:
            issue["group_label"] = group
        if token is not None:
            issue["step_token"] = token
        self.issues.append(issue)
        if chapter == 6 and location:
            self.location_issues.append(issue)
        self.warnings.append(message)

    def invalidate(self, group, token):
        self.invalidated.append({"group_label": group, "step_token": token})

    def choose(self, key, label, current, proposed, default=True, **metadata):
        ident = "matrix:" + key
        self.changes.append(dict(id=ident, label=label, current=current, proposed=proposed, default=default, **metadata))
        apply = self.selected is not None and ident in self.selected
        all_fields = metadata.get("fields") and self.selected and all(
            field["id"] in self.selected for field in metadata["fields"])
        if not default and not apply and not all_fields:
            self.warnings.append(f"{label}. Check this difference against the confirmed Matrix.")
        return apply


def _insert_end(chapter, nodes):
    # Keep a trailing section/page boundary with the next chapter.
    index = len(chapter) - 1
    while index and chapter[index].tag == PARAGRAPH and (
            not text(chapter[index]).strip() or managed_scope(chapter[index]) == 'Chapter'):
        index -= 1
    cursor = chapter[index]
    for node in nodes:
        cursor.addnext(node)
        cursor = node


def _unmarked(value, marker):
    return value.removesuffix(marker).rstrip() if marker else value


def _sequence_header(table, sole_group=None, markers=None):
    headers = _headers(table)
    if not headers or headers[0] not in {"test", "test item", "test items"}:
        return None
    rows = visible_rows(table)
    markers = markers or {}
    start = 1
    if headers[1:] == ("test sequence",):
        if len(rows) < 2:
            return None
        # Some customer copies omit the group-label row completely. The
        # first real step (often "1, 5") must never become a group identifier.
        if cell_text(rows[1][0]).strip():
            if not sole_group or any(len(row) != 2 for row in rows):
                return None
            return 1, [(sole_group, _key(gateway._test_sequence_group_label(sole_group)))]
        start = 2
    columns = rows[start - 1][1:]
    if any(cell.xpath("./w:tcPr/w:vMerge|./w:tcPr/w:gridSpan[@w:val!='1']") for cell in columns):
        return None
    labels = [_unmarked(cell_text(cell).strip(), markers.get((start-1, j)))
              for j, cell in enumerate(columns, 1)]
    if start == 1:
        labels = [re.sub(r"(?i)^(Group\s+\S+)\s+Test\s+Sequence$", r"\1", v) for v in labels]
    groups = [_key(gateway._test_sequence_group_label(label)) for label in labels]
    if not groups or not all(groups):
        return None
    if start == 1 and not all(
        label.casefold().startswith("group ") or re.fullmatch(r"[a-z]{1,3}|\d+[a-z]*|[a-z]{1,3}\d+", group)
        for label, group in zip(labels, groups)
    ):
        return None
    if len(set(groups)) != len(groups):
        return None
    return start, list(zip(labels, groups))


def _description_cells(table, sole_group=None, markers=None):
    """Use the Word item and group identities for flat or merged-header sequence tables."""
    markers = markers or {}
    if not (header := _sequence_header(table, sole_group, markers)):
        return {}
    start, groups = header
    cells = {}
    columns = [("", ""), *groups]  # Include row headings when preserving cells across a table rebuild.
    for i, row in enumerate(visible_rows(table)[start:], start):
        if len(row) != len(groups) + 1:
            return {}
        title = _unmarked(cell_text(row[0]).strip(), markers.get((i, 0)))
        item = sequence_item_key(title)
        if not item:
            return {}
        for j, ((label, group), cell) in enumerate(zip(columns, row)):
            key = (item, group)
            if key in cells or cell.xpath("./w:tcPr/w:vMerge|./w:tcPr/w:gridSpan[@w:val!='1']"):
                return {}
            cells[key] = (i, j, title, label, cell)
    return cells


def _sequence_details(plan, current, proposed, sole_group, markers):
    before = _description_cells(current, sole_group, markers)
    after = _description_cells(proposed)
    if not before or before.keys() != after.keys():
        return None
    # Moving a Group column requires the existing whole-table comparison.
    if any(entry[1] != after[key][1] for key, entry in before.items()):
        return None
    fields = []
    for key, (i, j, item, group, cell) in before.items():
        if j == 0:
            continue
        old, new = cell_text(cell).strip(), cell_text(after[key][-1]).strip()
        if old == new:
            continue
        if marker := markers.get((i, j)):
            # Never detach the note while adopting a Matrix value.
            if _unmarked(old, marker) == new:
                continue
            new = preserve_marker(old, new, marker)
            if new is None:
                plan.issue(4, f"4. {item} · {group} has a linked note. Review its marker before changing the sequence.")
                continue
        group_label = group if group.casefold().startswith("group ") else "Group " + group
        label = f"4. {item} · {group_label}"
        if not editable_cell(cell) or protected(cell):
            plan.issue(4, f"{label} contains structured Word content. Review it in Word.")
            continue
        ident = f"matrix:4:r{i}:c{j}"
        fields.append(dict(id=ident, label=label, current=old, proposed=new, default=False,
                           blocking=normalized(old) != normalized(new)))
        if plan.selected and (ident in plan.selected or "matrix:4" in plan.selected):
            write_cell(cell, new)
    return fields


def _retain_summary_content(number, current, proposed):
    if number == 4:
        previous = _description_cells(current)
        fresh = _description_cells(proposed)
        preserved = set()
        for key, previous_entry in previous.items():
            new_entry = fresh.get(key)
            if new_entry is None:
                continue
            old, new = previous_entry[-1], new_entry[-1]
            if cell_text(new) != cell_text(old):
                continue
            # Keep the generated grid width when the number of groups changes.
            copy = deepcopy(old)
            old_width = copy.find("w:tcPr/w:tcW", copy.nsmap)
            new_width = new.find("w:tcPr/w:tcW", new.nsmap)
            if old_width is not None and new_width is not None:
                old_width.getparent().replace(old_width, deepcopy(new_width))
            new.getparent().replace(new, copy)
            preserved.add(key)
        return bool(previous) and len(preserved) == len(previous)

    proposed.replace(proposed.tr_lst[0], deepcopy(current.tr_lst[0]))
    previous = _rows(current)[1:]
    fresh = _rows(proposed)[1:]
    for values, row in zip(previous, current.tr_lst[1:]):
        if previous.count(values) == fresh.count(values) == 1:
            proposed.replace(proposed.tr_lst[1 + fresh.index(values)], deepcopy(row))
    return all(previous.count(values) == fresh.count(values) == 1 for values in previous)


class _SequenceTable(Table):
    """Access the generated grid by row. Table.cell rebuilds every row on each call."""

    def cell(self, row_idx, col_idx):
        # Re-read the row after resizing and merges. Leave irregular legacy grids
        # to python-docx rather than assuming an omitted grid cell has a value.
        row = self.rows[row_idx]
        cells = row.cells
        if len(cells) != len(self.columns):
            return super().cell(row_idx, col_idx)
        return cells[col_idx]


def _summary(plan, chapter, number, source, report, proposed_methods=None):
    label = "4. Test description" if number == 4 else "5. Test methods and requirements"
    if not chapter:
        plan.issue(number, f"{label} has no unique heading. Check the Word outline.")
        return None
    physical = [node for node in chapter if node.tag == TABLE]
    tables = [node for node in physical if visible_rows(node)]
    if physical and not tables:
        plan.issue(number, f"{label} has no visible rows. Check the tracked changes in Word.")
        return None
    if number == 4:
        if len(tables) > 1:
            plan.issue(number, f"{label} has multiple sequence systems. Keep each table and its own notes in Word.")
            return None
        sole_group = report.groups[0].group_label if len(report.groups) == 1 else None
        markers = linked_markers(tables[0]) if tables else {}
        candidates = [node for node in tables if _sequence_header(node, sole_group, markers)]
    else:
        candidates = [node for node in tables if method_headers(_headers(node))]
    if len(candidates) > 1 or (not candidates and (tables or any(n.xpath(".//w:tbl") for n in chapter))):
        plan.issue(number, f"{label} has an unfamiliar table layout. Match the table in Word.")
        return None

    current = candidates[0] if candidates else None
    tables = plan.initial_tables
    if tables is not None and number in tables:
        new = deepcopy(tables[number])
    else:
        new = deepcopy(source._tbl)
        if number == 4:
            gateway._fill_test_description_table(_SequenceTable(new, source._parent), report)
        else:
            gateway._fill_method_table(Table(new, source._parent), report)
        if tables is not None:
            tables[number] = deepcopy(new)
    if number == 5:
        # Historical choices must match the actual Word rows, including combined requirements.
        if proposed_methods is not None:
            proposed_methods.extend(_rows(new)[1:])
    if current is None:
        if plan.choose(str(number), label + " (insert whole table)", "", _display(_rows(new)), blocking=True):
            _insert_end(chapter, [new])
        return None
    before, after = _rows(current), _rows(new)
    if number == 5:
        # Equivalent historical column labels stay exactly as authored.
        after[0] = before[0]
        markers = linked_markers(current)
    if before == after:
        return current
    original = deepcopy(current)
    fields = (_sequence_details(plan, current, new, sole_group, markers) if number == 4 else
              details(plan, number, current, new, before, after, markers))
    if fields is not None:
        if fields:
            plan.choose(str(number), label, _display(before), _display(after), False, fields=fields,
                        blocking=any(f["blocking"] for f in fields))
        return original
    if markers:
        plan.issue(number, f"{label} needs a new layout and has linked notes. Keep their references in Word.")
        return original
    if protected(current):
        plan.issue(number, f"{label} needs a new layout but contains embedded Word content. Update it in Word.")
        return original
    safe = _retain_summary_content(number, current, new)
    if plan.choose(str(number), label + " (structure changed, replace whole table)",
                   _display(before), _display(after), safe, blocking=True):
        current.getparent().replace(current, new)
    return original


def _fresh_result(anchors, group):
    heading = deepcopy(anchors.result_heading._p)
    table = deepcopy(anchors.result_table._tbl)
    gateway._fill_result_block(Paragraph(heading, anchors.result_heading._parent),
                               Table(table, anchors.result_table._parent), group)
    return heading, table


def _result_table(node):
    headers = _headers(node)
    expected = tuple(map(_key, gateway._RESULT_HEADERS))
    return bool(headers and headers[0] in {"step", "no."} and headers[1:] == expected[1:])


def _has_evidence(row):
    # A result or note can be a field, linked object, comment or picture without
    # visible text. A drawing in another cell also cannot be discarded safely.
    return (any(_value(cell).strip() or protected(cell) for cell in row.tc_lst[-2:])
            or bool(row.xpath(".//w:drawing|.//w:pict|.//w:object|.//w:commentReference"
                              "|.//w:commentRangeStart|.//w:tbl")))


def _result_groups(chapter, plan):
    """Bind only unique, supported Group tables. Ambiguous locations must stay visible."""
    positions = [(index, _key(match[1])) for index, node in enumerate(chapter)
                 if (match := _group_heading(node))]
    prefix = chapter[:positions[0][0]] if positions else chapter
    if any(node.tag == TABLE or node.xpath(".//w:tbl") for node in prefix):
        plan.issue(6, "6. Test results has tables without group labels. Identify each Group in Word.")
        return None
    groups = {}
    for pos, (index, key) in enumerate(positions):
        end = positions[pos + 1][0] if pos + 1 < len(positions) else len(chapter)
        blocks = chapter[index + 1:end]
        tables = [node for node in blocks if node.tag == TABLE]
        matching = [node for node in tables if _result_table(node)]
        if (key in groups or len(matching) != 1
                or any(len(row.tc_lst) != 6 for row in matching[0].tr_lst)
                or matching[0].xpath("./w:tr/w:tc/w:tcPr/w:vMerge|./w:tr/w:tc/w:tcPr/w:gridSpan[@w:val!='1']")):
            plan.issue(6, f"Group {key} has repeated or unfamiliar result tables. Review the layout in Word.", key)
            groups[key] = None
            continue
        table = matching[0]
        extra = any(node is not table and (node.tag != PARAGRAPH or text(node).strip()
                    or node.xpath(".//w:drawing | .//w:pict | .//w:sectPr")) for node in blocks)
        groups[key] = (chapter[index], table, extra)
    return groups


def _method_pair(step):
    return normalized(step.method), normalized(step.condition)


def _compatible_methods(table, report):
    methods = {}
    if table is not None:
        for row in unmarked_rows(_rows(table), linked_markers(table))[1:]:
            if len(row) >= 3:
                methods.setdefault(method_item_key(row[0]), set()).add(tuple(map(normalized, row[1:3])))
    proposed = {}
    for group in report.groups:
        for step in group.steps:
            proposed.setdefault(method_item_key(step.test_item), set()).add(_method_pair(step))
    # Chapter 5 does not identify which Group used each alternative. When those
    # alternatives change, even a surviving method cannot prove a row is unchanged.
    for item, previous in methods.items():
        if len(previous) > 1 and previous != proposed.get(item):
            methods[item] = set()
    if table is not None:
        for item in proposed:
            methods.setdefault(item, set())
    return methods


def _sync_rows(plan, key, current, fresh, group, methods):
    group_label = gateway._test_sequence_group_label(group.group_label)
    label = f"Group {group_label}"
    old = _result_rows(current)[1:]
    new = _result_rows(fresh)[1:]
    old_order = [_key(row[0]) for row in old]
    new_order = [_key(row[0]) for row in new]
    if any(not token or count > 1 for seq in (old_order, new_order)
           for token, count in Counter(seq).items()):
        plan.issue(6, f"{label} has empty or repeated step numbers. Resolve the row identities in Word.", group_label)
        return

    rows = dict(zip(old_order, current.tr_lst[1:]))
    previous = dict(zip(old_order, old))
    for index, (token, values, target) in enumerate(zip(new_order, new, fresh.tr_lst[1:])):
        ident = key + ":" + quote(token, safe="")
        location = f"{label} / Step {values[0]}"
        proposed = _display([values])
        scope = dict(group_label=group_label, step_token=values[0])
        if token not in rows:
            if plan.choose(ident, location, "", proposed, blocking=True, invalidates_results=True, **scope):
                plan.invalidate(group_label, values[0])
                following = next((rows[t] for t in new_order[index + 1:] if t in rows), None)
                if following is None:
                    current.append(target)
                else:
                    following.addprevious(target)
                rows[token] = target
            continue
        before = previous[token]
        step = group.steps[index]
        previous_methods = methods.get(method_item_key(step.test_item))
        method_changed = (_has_evidence(rows[token]) if previous_methods is None else
                          _method_pair(step) not in previous_methods)
        identity_changed = method_item_key(before[1]) != method_item_key(values[1])
        requirement_changed = normalized(before[2]) != normalized(values[2])
        if not (identity_changed or requirement_changed or method_changed):
            for column, name in ((2, "requirement formatting"), (3, "description")):
                if before[column] == values[column]:
                    continue
                cell = rows[token].tc_lst[column]
                if not editable(cell):
                    plan.issue(6, f"{location} {name} contains structured content. Review it in Word.",
                               group_label, values[0])
                    continue
                field_id = ident if column == 3 else ident + ":format"
                if plan.choose(field_id, location + " " + name, before[column], values[column], False,
                               blocking=False, invalidates_results=False, **scope):
                    change_text(cell, values[column])
            continue
        if protected(rows[token]):
            review = "Chapter 5 method or condition differs" if method_changed else "Test or requirement differs"
            plan.issue(6, f"{location} ({step.test_item}: {review}) contains embedded or protected content. "
                       "Review the row in Word.", group_label, values[0])
            continue
        reasons = []
        if method_changed:
            reasons.append("method changed")
        if identity_changed or requirement_changed:
            reasons.append("test or requirement changed")
        plan.method_dependencies["matrix:" + ident] = (
            location, method_item_key(step.test_item), method_changed, requirement_changed, identity_changed)
        reason = ", ".join(reasons)
        if plan.choose(ident, f"{location} ({reason}, replace row and clear results)",
                       _display([before]), proposed, False, blocking=identity_changed or requirement_changed,
                       invalidates_results=True, **scope):
            plan.invalidate(group_label, before[0])
            current.replace(rows[token], target)
            rows[token] = target

    for token in old_order:
        if token in new_order:
            continue
        if protected(rows[token]):
            plan.issue(6, f"{label} / Step {previous[token][0]} contains supporting content. Review it in Word.",
                       group_label, previous[token][0])
            continue
        if plan.choose(key + ":" + quote(token, safe=""), f"{label} / Step {previous[token][0]} removed",
                       _display([previous[token]]), "Remove row and its results", False, blocking=True,
                       invalidates_results=True, group_label=group_label, step_token=previous[token][0]):
            plan.invalidate(group_label, previous[token][0])
            current.remove(rows.pop(token))

    common = set(old_order) & set(new_order)
    if [t for t in old_order if t in common] != [t for t in new_order if t in common]:
        if plan.choose(key + ":step-order", label + " step order", ", ".join(old_order), ", ".join(new_order),
                       group_label=group_label, blocking=False, invalidates_results=False):
            for token in new_order:
                if token in rows:
                    current.append(rows[token])


def _group_order(plan, previous, desired, existing):
    common = [key for key in previous if key in desired]
    expected = [key for key in desired if key in previous]
    if common == expected:
        return
    if any(block is None or block[0] is None or block[2] for block in existing.values()):
        plan.issue(6, "6. Group order changed. Move the groups with their supporting content in Word.",
                   location=False)
        return
    if not plan.choose("6:order", "6. Group order", ", ".join(common), ", ".join(expected),
                       blocking=False, invalidates_results=False):
        return
    # Leave paragraph spacing and page boundaries in place. Move each heading with its table.
    pairs = [existing[key][:2] for key in desired if key in existing]
    body = pairs[0][0].getparent()
    slots = []
    for pair in sorted(pairs, key=lambda pair: body.index(pair[0])):
        for node in pair:
            slot = OxmlElement("w:p")
            body.replace(node, slot)
            slots.append(slot)
    for slot, node in zip(slots, (node for pair in pairs for node in pair), strict=True):
        body.replace(slot, node)


def _sync_results(plan, chapter, anchors, report, methods):
    if not chapter:
        plan.issue(6, "6. Test results has no unique heading. Check the Word outline.")
        return
    desired = {_key(gateway._test_sequence_group_label(g.group_label)): g for g in report.groups}
    if not all(desired) or len(desired) != len(report.groups):
        plan.issue(6, "6. Test results has repeated Matrix group labels. Check the confirmed Matrix.")
        return
    existing = _result_groups(chapter, plan)
    if existing is None:
        return
    previous = list(existing)
    order = list(desired)
    for index, (key, group) in enumerate(desired.items()):
        tokens = [_key(step.display_token) for step in group.steps]
        if not all(tokens) or len(set(tokens)) != len(tokens):
            plan.issue(6, f"Group {key} has repeated or empty Matrix steps. Review the confirmed Matrix.", key)
            continue
        tables = plan.initial_tables
        if tables is not None and key in tables:
            heading, fresh = deepcopy(tables[key])
        else:
            heading, fresh = _fresh_result(anchors, group)
            if tables is not None:
                tables[key] = deepcopy((heading, fresh))
        ident = "6:group:" + quote(key, safe="")
        if key in existing:
            if existing[key]:
                _sync_rows(plan, ident, existing[key][1], fresh, group, methods)
            continue
        if plan.choose(ident, text(heading), "", _display(_result_rows(fresh)), blocking=True,
                       invalidates_results=True, group_label=gateway._test_sequence_group_label(group.group_label)):
            for row in _result_rows(fresh)[1:]:
                plan.invalidate(key, row[0])
            following = next((existing[k][0] for k in order[index + 1:] if existing.get(k)), None)
            if following is None:
                _insert_end(chapter, [heading, fresh])
                chapter.extend([heading, fresh])
            else:
                following.addprevious(heading)
                following.addprevious(fresh)
            existing[key] = (heading, fresh, False)
    _group_order(plan, previous, desired, existing)
    for key, block in existing.items():
        if key in desired or not block:
            continue
        heading, table, extra = block
        if extra or protected(table) or protected(heading):
            plan.issue(6, f"Group {key} was removed and has supporting content. Review the whole group in Word.", key)
            continue
        if plan.choose("6:group:" + quote(key, safe=""), f"Group {key} removed", _display(_result_rows(table)),
                       "Remove group and its results", False, blocking=True, invalidates_results=True,
                       group_label=key):
            for row in _result_rows(table)[1:]:
                plan.invalidate(key, row[0])
            heading.getparent().remove(heading)
            table.getparent().remove(table)


def _dependencies(plan, report, selected):
    summary = next((c for c in plan.changes if c["id"] == "matrix:5"), None)
    if summary is None:
        return
    fields = summary.get("fields", [])
    affected = set()
    for field in fields:
        item, column = plan.field_items[field["id"]]
        required = [key for key, (_, name, method, requirement, identity) in plan.method_dependencies.items()
                    if item == name and (identity or (method if column in (1, 2) else requirement))]
        if required:
            field["requires"] = required
            affected.update(required)
    if not fields:
        affected.update(plan.method_dependencies)
    required = [key for key in plan.method_dependencies if key in affected]
    if required:
        summary["requires"] = required
        summary["default"] = False
        locations = [plan.method_dependencies[key][0] for key in required]
        summary["label"] += " (also replace " + ", ".join(locations) + ")"
    if plan.location_issues:
        summary["default"] = False
    if not selected:
        return
    whole = summary["id"] in selected
    chosen = [field for field in fields if whole or field["id"] in selected]
    if not whole and not chosen:
        return
    needs = required if whole else [key for f in chosen for key in f.get("requires", [])]
    missing = [plan.method_dependencies[k][0] for k in dict.fromkeys(needs) if k not in selected]
    if missing:
        raise ValueError(
            "The Chapter 5 change affects " + ", ".join(missing)
            + ". Keep the existing Chapter 5 text or also select these Chapter 6 rows "
              "to replace them and clear their previous results."
        )
    items = {plan.field_items[f["id"]][0] for f in chosen}
    for issue in plan.location_issues:
        if items and issue.get("group_label"):
            relevant = any(
                _key(gateway._test_sequence_group_label(group.group_label)) == _key(issue["group_label"])
                and method_item_key(step.test_item) in items
                and ("step_token" not in issue or _key(step.display_token) == _key(issue["step_token"]))
                for group in report.groups for step in group.steps
            )
            if not relevant:
                continue
        raise ValueError("Check the affected Chapter 6 rows before changing Chapter 5. " + issue["message"])


def _compare(chapters, anchors, report, selected, proposed_methods=None, *, initial_tables=None):
    plan = _Plan(selected, initial_tables)
    _summary(plan, chapters.get(4), 4, anchors.description_table, report)
    # Identify links on the still-attached, original Word table. Once detached
    # or edited it can no longer describe the scope of the existing evidence.
    methods = _compatible_methods(_method_table(chapters), report)
    _summary(plan, chapters.get(5), 5, anchors.method_table, report, proposed_methods)
    _sync_results(plan, chapters.get(6), anchors, report, methods)
    return plan


def sync_matrix(document, template, report, selected=None, *, initial=False, invalidated_steps=None,
                blocking_issues=None, proposed_methods=None, initial_tables=None):
    """Return selectable changes and outstanding reviews. Preview leaves both inputs intact."""
    if template is None:
        if initial:
            raise ValueError("Select the approved E-3707_H template before creating a working copy.")
        warning = "Chapters 4–6 need the approved E-3707_H template to synchronize the Matrix."
        if blocking_issues is not None:
            blocking_issues.append(dict(chapter=6, message=warning))
        return [], [warning]
    # Preview cleans a detached copy of the skeleton so its differences match apply.
    body = document.element.body
    try:
        anchors = gateway._validate_template_contract(template)
    except ValueError as exc:
        if initial:
            raise
        warning = f"Chapters 4–6 need a compatible approved template. {exc}"
        if blocking_issues is not None:
            blocking_issues.append(dict(chapter=6, message=warning))
        return [], [warning]
    if initial:
        if selected is None:
            body = deepcopy(body)
        _placeholder(body, anchors)
    if not report.groups:
        return [], []
    chapters = _chapters(body)
    # Validate dependencies against the previous methods before editing any XML.
    # The caller can share detached prototypes across one frozen standard
    # initialization. Decisions and dependencies always use the actual document.
    preview = _compare(chapters, anchors, report, None, proposed_methods, initial_tables=initial_tables)
    _dependencies(preview, report, selected)
    if blocking_issues is not None:
        blocking_issues.extend(preview.issues)
    if selected is None:
        return preview.changes, preview.warnings
    plan = _compare(chapters, anchors, report, selected, initial_tables=initial_tables)
    if plan.invalidated and not initial:
        from backend.application.report_authoring.matrix_evidence import word_step
        from backend.infrastructure.office.report_authoring.force_document import retire_force_links

        retire_force_links(document, {word_step(row["group_label"], row["step_token"]) for row in plan.invalidated})
        if invalidated_steps is not None:
            invalidated_steps.extend(plan.invalidated)
    return preview.changes, plan.warnings


def _read_chapters(path):
    with ProtectedWordPackageGateway().readable_copy(path) as readable, readable.open("rb") as stream:
        return _chapters(Document(stream).element.body)


def _method_table(chapters):
    matches = [node for node in chapters.get(5, []) if node.tag == TABLE and method_headers(_headers(node))]
    return matches[0] if len(matches) == 1 else None


def guard_method_edit(source, target, report):
    """Prevent a direct Chapter 5 edit from hiding a pending result dependency.

    Both paths are caller-owned snapshots. Only the before-copy identifies the
    original result locations. An empty Step or an unrelated test is independent.
    """
    if not report.groups:
        return
    before, after = _read_chapters(source), _read_chapters(target)
    old_table, new_table = _method_table(before), _method_table(after)
    if old_table is None and new_table is None:
        return
    old = _compatible_methods(old_table, report)
    new = _compatible_methods(new_table, report)
    affected = set()
    for group in report.groups:
        label = _key(gateway._test_sequence_group_label(group.group_label))
        for step in group.steps:
            item, pair = method_item_key(step.test_item), _method_pair(step)
            if pair not in old.get(item, ()) and (new_table is None or pair in new.get(item, ())):
                affected.add((label, _key(step.display_token), item))
    if not affected:
        return
    group_label = None
    for node in before.get(6, []):
        if match := _group_heading(node):
            group_label = match[1]
        elif group_label and node.tag == TABLE and _result_table(node):
            for row in node.tr_lst[1:]:
                if len(row.tc_lst) != 6:
                    continue
                token, item = (_value(cell).strip() for cell in row.tc_lst[:2])
                if (_key(group_label), _key(token), method_item_key(item)) in affected and _has_evidence(row):
                    raise ValueError(
                        f"Group {group_label} / Step {token} contains results or supporting evidence. "
                        "Use the Matrix comparison to review the method and affected Chapter 6 rows together."
                    )
