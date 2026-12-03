"""Preview and apply Matrix changes to chapters 4–6 of a retained Word copy."""
from collections import Counter
from copy import deepcopy
import re
from urllib.parse import quote

from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from lxml import etree

from backend.infrastructure.office import test_report_document_gateway as gateway
from backend.infrastructure.office.report_authoring.chapters import _heading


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
    return GROUP.fullmatch(" ".join(text(node).split())) if node.tag == PARAGRAPH else None


def _chapters(body):
    chapters = {}
    active = None
    for node in body:
        heading = None
        if node.tag == PARAGRAPH and not _group_heading(node):
            # The chapter reader operates on plain lxml nodes rather than python-docx XPath wrappers.
            heading = _heading(etree.fromstring(etree.tostring(node)))
        if heading:
            active = heading[0]
            if active in (4, 5, 6):
                if active in chapters:
                    chapters[active] = []
                else:
                    chapters[active] = [node]
        elif chapters.get(active) and node.tag != qn("w:sectPr"):
            chapters[active].append(node)
    return chapters


def _rows(table):
    return [tuple(_value(cell).strip() for cell in row.tc_lst) for row in table.tr_lst]


def _display(rows):
    return "\n".join(" | ".join(row) for row in rows)


def _headers(table):
    if not table.tr_lst:
        return ()
    return tuple(_key(text(cell)) for cell in table.tr_lst[0].tc_lst)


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
    def __init__(self, selected):
        self.selected = selected
        self.invalidated = []
        self.method_dependencies = {}
        self.changes = []
        self.warnings = []

    def invalidate(self, group, token):
        self.invalidated.append({"group_label": group, "step_token": token})

    def choose(self, key, label, current, proposed, default=True):
        ident = "matrix:" + key
        self.changes.append(dict(id=ident, label=label, current=current, proposed=proposed, default=default))
        apply = self.selected is not None and ident in self.selected
        if not default and not apply:
            self.warnings.append(f"{label}. Check this difference against the confirmed Matrix.")
        return apply


def _insert_end(chapter, nodes):
    # Keep a trailing section/page boundary with the next chapter.
    index = len(chapter) - 1
    while index and chapter[index].tag == PARAGRAPH and not text(chapter[index]).strip():
        index -= 1
    cursor = chapter[index]
    for node in nodes:
        cursor.addnext(node)
        cursor = node


def _description_cells(table):
    """Address a sequence cell by its item and group, surviving added columns/rows."""
    rows = table.tr_lst
    if len(rows) < 3:
        return {}
    labels = [_key(text(cell)) for cell in rows[1].tc_lst]
    cells = {}
    for row in rows[2:]:
        item = _key(text(row.tc_lst[0])) if row.tc_lst else ""
        if not item or len(row.tc_lst) != len(labels):
            return {}
        for column, cell in enumerate(row.tc_lst):
            key = (item, labels[column])
            if key in cells:
                return {}
            cells[key] = cell
    return cells


def _retain_summary_content(number, current, proposed):
    if number == 4:
        previous = _description_cells(current)
        fresh = _description_cells(proposed)
        preserved = set()
        for key, old in previous.items():
            new = fresh.get(key)
            if new is None or _value(new) != _value(old):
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


def _summary(plan, chapter, number, source, report):
    label = "4. Test description" if number == 4 else "5. Test methods and requirements"
    if not chapter:
        plan.warnings.append(f"{label} has no unique heading. Check the Word outline.")
        return None
    tables = [node for node in chapter if node.tag == TABLE]
    if number == 4:
        candidates = [node for node in tables if _headers(node)[:1] == ("test items",)]
    else:
        candidates = [node for node in tables if _headers(node) == tuple(map(_key, gateway._METHOD_HEADERS))]
    if len(candidates) > 1 or (not candidates and (tables or any(n.xpath(".//w:tbl") for n in chapter))):
        plan.warnings.append(f"{label} has an unfamiliar table layout. Match the table in Word.")
        return None

    current = candidates[0] if candidates else None
    new = deepcopy(source._tbl)
    table = Table(new, source._parent)
    if number == 4:
        gateway._fill_test_description_table(table, report)
    else:
        gateway._fill_method_table(table, report)
    if current is None:
        if plan.choose(str(number), label, "", _display(_rows(new))):
            _insert_end(chapter, [new])
    elif _rows(current) != _rows(new):
        safe = _retain_summary_content(number, current, new)
        if plan.choose(str(number), label, _display(_rows(current)), _display(_rows(new)), safe):
            current.getparent().replace(current, new)
    return current


def _fresh_result(anchors, group):
    heading = deepcopy(anchors.result_heading._p)
    table = deepcopy(anchors.result_table._tbl)
    gateway._fill_result_block(Paragraph(heading, anchors.result_heading._parent),
                               Table(table, anchors.result_table._parent), group)
    for row in table.tr_lst[1:]:
        for cell in row.tc_lst[-2:]:
            gateway._set_paragraph_text(Paragraph(cell.p_lst[0], anchors.result_table), "")
    return heading, table


def _result_groups(chapter, desired, plan):
    """Bind only unique, supported Group tables. Ambiguous locations must stay visible."""
    positions = [(index, _key(match[1])) for index, node in enumerate(chapter)
                 if (match := _group_heading(node))]
    single = not positions and len(desired) == 1
    if single:
        positions = [(0, next(iter(desired)))]
    if not positions and any(node.tag == TABLE or node.xpath(".//w:tbl") for node in chapter):
        plan.warnings.append("6. Test results has tables without group labels. Identify each Group in Word.")
        return None
    groups = {}
    for pos, (index, key) in enumerate(positions):
        end = positions[pos + 1][0] if pos + 1 < len(positions) else len(chapter)
        blocks = chapter[index + 1:end]
        tables = [node for node in blocks if node.tag == TABLE]
        matching = [node for node in tables if _headers(node) == tuple(map(_key, gateway._RESULT_HEADERS))]
        if single and not tables and not any(node.xpath(".//w:tbl") for node in blocks):
            continue
        if key in groups or len(matching) != 1 or any(len(row.tc_lst) != 6 for row in matching[0].tr_lst):
            plan.warnings.append(f"Group {key} has repeated or unfamiliar result tables. Review the layout in Word.")
            groups[key] = None
            continue
        table = matching[0]
        extra = any(node is not table and (node.tag != PARAGRAPH or text(node).strip()
                    or node.xpath(".//w:drawing | .//w:pict | .//w:sectPr")) for node in blocks)
        groups[key] = (None if single else chapter[index], table, extra)
    return groups


def _compatible_methods(table, report):
    methods = {}
    if table is not None:
        for row in _rows(table)[1:]:
            if len(row) >= 3:
                methods.setdefault(_key(row[0]), set()).add(row[1:3])
    proposed = {}
    for group in report.groups:
        for step in group.steps:
            proposed.setdefault(_key(step.test_item), set()).add((step.method, step.condition))
    # Chapter 5 does not identify which Group used each alternative. When those
    # alternatives change, even a surviving method cannot prove a row is unchanged.
    for item, previous in methods.items():
        if len(previous) > 1 and previous != proposed.get(item):
            methods[item] = set()
    return methods


def _sync_rows(plan, key, current, fresh, group, methods):
    group_label = gateway._test_sequence_group_label(group.group_label)
    label = f"Group {group_label}"
    old = _rows(current)[1:]
    new = _rows(fresh)[1:]
    old_order = [_key(row[0]) for row in old]
    new_order = [_key(row[0]) for row in new]
    if any(not token or count > 1 for seq in (old_order, new_order)
           for token, count in Counter(seq).items()):
        plan.warnings.append(f"{label} has empty or repeated step numbers. Resolve the row identities in Word.")
        return

    rows = dict(zip(old_order, current.tr_lst[1:]))
    previous = dict(zip(old_order, old))
    for index, (token, values, target) in enumerate(zip(new_order, new, fresh.tr_lst[1:])):
        ident = key + ":" + quote(token, safe="")
        location = f"{label} / Step {values[0]}"
        proposed = _display([values])
        if token not in rows:
            if plan.choose(ident, location, "", proposed):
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
        previous_methods = methods.get(_key(step.test_item))
        method_changed = previous_methods is not None and (step.method, step.condition) not in previous_methods
        compatible = _key(before[1]) == _key(values[1]) and before[2] == values[2] and not method_changed
        if compatible:
            if before[3] != values[3] and plan.choose(ident, location + " description", before[3], values[3], False):
                old_cell = rows[token].tc_lst[3]
                rows[token].replace(old_cell, target.tc_lst[3])
            continue
        if method_changed:
            plan.method_dependencies["matrix:" + ident] = location
        reason = "method changed" if method_changed else "test or requirement changed"
        if plan.choose(ident, f"{location} ({reason}, replace row and clear results)",
                       _display([before]), proposed, False):
            plan.invalidate(group_label, before[0])
            current.replace(rows[token], target)
            rows[token] = target

    for token in old_order:
        if token in new_order:
            continue
        if plan.choose(key + ":" + quote(token, safe=""), f"{label} / Step {previous[token][0]} removed",
                       _display([previous[token]]), "Remove row and its results", False):
            plan.invalidate(group_label, previous[token][0])
            current.remove(rows.pop(token))

    common = set(old_order) & set(new_order)
    if [t for t in old_order if t in common] != [t for t in new_order if t in common]:
        if plan.choose(key + ":step-order", label + " step order", ", ".join(old_order), ", ".join(new_order)):
            for token in new_order:
                if token in rows:
                    current.append(rows[token])


def _group_order(plan, previous, desired, existing):
    common = [key for key in previous if key in desired]
    expected = [key for key in desired if key in previous]
    if common == expected:
        return
    if any(block is None or block[0] is None or block[2] for block in existing.values()):
        plan.warnings.append("6. Group order changed. Move the groups with their supporting content in Word.")
        return
    if not plan.choose("6:order", "6. Group order", ", ".join(common), ", ".join(expected)):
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
        plan.warnings.append("6. Test results has no unique heading. Check the Word outline.")
        return
    desired = {_key(gateway._test_sequence_group_label(g.group_label)): g for g in report.groups}
    if not all(desired) or len(desired) != len(report.groups):
        plan.warnings.append("6. Test results has repeated Matrix group labels. Check the confirmed Matrix.")
        return
    existing = _result_groups(chapter, desired, plan)
    if existing is None:
        return
    previous = list(existing)
    order = list(desired)
    for index, (key, group) in enumerate(desired.items()):
        tokens = [_key(step.raw_token) for step in group.steps]
        if not all(tokens) or len(set(tokens)) != len(tokens):
            plan.warnings.append(f"Group {key} has repeated or empty Matrix steps. Review the confirmed Matrix.")
            continue
        heading, fresh = _fresh_result(anchors, group)
        ident = "6:group:" + quote(key, safe="")
        if key in existing:
            if existing[key]:
                _sync_rows(plan, ident, existing[key][1], fresh, group, methods)
            continue
        if plan.choose(ident, text(heading), "", _display(_rows(fresh))):
            for row in _rows(fresh)[1:]:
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
        if extra:
            plan.warnings.append(f"Group {key} was removed and has supporting content. Review the whole group in Word.")
            continue
        if plan.choose("6:group:" + quote(key, safe=""), f"Group {key} removed", _display(_rows(table)),
                       "Remove group and its results", False):
            for row in _rows(table)[1:]:
                plan.invalidate(key, row[0])
            heading.getparent().remove(heading)
            table.getparent().remove(table)


def _check_method_selection(chapters, anchors, report, selected):
    # Once chapter 5 changes, the old method is no longer available for the next comparison.
    # Use the same read-only plan as preview before mutating any chapter.
    preview = _Plan(None)
    methods = _summary(preview, chapters.get(5), 5, anchors.method_table, report)
    if methods is None or not preview.changes:
        return
    _sync_results(preview, chapters.get(6), anchors, report, _compatible_methods(methods, report))
    missing = [label for key, label in preview.method_dependencies.items() if key not in selected]
    if missing:
        raise ValueError(
            "The new Chapter 5 method affects " + ", ".join(missing)
            + ". Keep the existing Chapter 5 methods or also select these Chapter 6 rows "
              "to replace them and clear their previous results."
        )


def sync_matrix(document, template, report, selected=None, *, initial=False, invalidated_steps=None):
    """Return selectable changes and outstanding reviews. Preview leaves both inputs intact."""
    if template is None:
        if initial:
            raise ValueError("Select the approved E-3707_H template before creating a working copy.")
        return [], ["Chapters 4–6 need the approved E-3707_H template to synchronize the Matrix."]
    # Preview cleans a detached copy of the skeleton so its differences match apply.
    body = document.element.body
    try:
        anchors = gateway._validate_template_contract(template)
    except ValueError as exc:
        if initial:
            raise
        return [], [f"Chapters 4–6 need a compatible approved template. {exc}"]
    if initial:
        if selected is None:
            body = deepcopy(body)
        _placeholder(body, anchors)
    if not report.groups:
        return [], []
    plan = _Plan(selected)
    chapters = _chapters(body)
    if not initial and selected and "matrix:5" in selected:
        _check_method_selection(chapters, anchors, report, selected)
    _summary(plan, chapters.get(4), 4, anchors.description_table, report)
    methods = _summary(plan, chapters.get(5), 5, anchors.method_table, report)
    _sync_results(plan, chapters.get(6), anchors, report, _compatible_methods(methods, report))
    if plan.method_dependencies:
        for change in plan.changes:
            if change["id"] == "matrix:5":
                change["default"] = False
                change["label"] += " (also replace " + ", ".join(plan.method_dependencies.values()) + ")"
    if plan.invalidated and not initial:
        from backend.application.report_authoring.matrix_evidence import word_step
        from backend.infrastructure.office.report_authoring.force_document import retire_force_links

        retire_force_links(document, {word_step(row["group_label"], row["step_token"]) for row in plan.invalidated})
        if invalidated_steps is not None:
            invalidated_steps.extend(plan.invalidated)
    return plan.changes, plan.warnings
