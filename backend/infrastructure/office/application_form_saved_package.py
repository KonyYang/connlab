"""Read visible Section 2 values from the DOCX body, independent of Word's process."""

from collections import defaultdict
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import BinaryIO

from docx import Document
from docx.oxml.ns import qn

from backend.infrastructure.office.application_form_word_mapping import (
    APPLICATION_FORM_FIELD_LABELS, APPLICATION_FORM_LAB_FIELDS,
)
from backend.infrastructure.office.application_form_word_targets import (
    application_form_section_number, clean_word_text, is_application_form_label, normalize_label,
)
from backend.modules.intake.application_form_parser import _shows_placeholder, _word_field_text


def _blocks(parent):
    """Whole cells, rows and tables can each be wrapped in a content control."""
    for child in parent:
        if child.tag == qn("w:sdt"):
            content = child.find(qn("w:sdtContent"))
            if content is not None:
                yield from _blocks(content)
        else:
            yield child


def _read_cell(cell):
    """Keep whole-cell controls intact; split inline label/control pairs at the control."""
    controls = cell.findall(".//" + qn("w:sdt"))
    if cell.tag == qn("w:tc") and len(controls) == 1:
        label = deepcopy(cell)
        control, = label.findall(".//" + qn("w:sdt"))
        control.getparent().remove(control)
        label_text = _word_field_text(label)[0]
        if label_text:
            return label_text, _word_field_text(controls[0])[0]
    return _word_field_text(cell)[0], None


def parse_date_value(value: str):
    text = clean_word_text(value)
    for date_format in ("%d %b %Y", "%Y-%m-%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(text, date_format).date()
        except ValueError:
            continue
    return None


def _control_state(cell, displayed):
    controls = list(cell.iter(qn("w:sdt")))
    if len(controls) != 1:
        return {"count": len(controls)}
    control, = controls
    props = control.find(qn("w:sdtPr"))
    if props is None:
        return {"count": 1}
    state = {"placeholder": _shows_placeholder(control),
             "binding": any(node.tag.endswith("}dataBinding") for node in props)}
    date = props.find(qn("w:date"))
    if date is not None:
        full_date = date.get(qn("w:fullDate"))
        state["full_date_present"] = bool(full_date)
        if full_date and not state["placeholder"]:
            visible = parse_date_value(displayed)
            state["full_date_matches_display"] = visible == parse_date_value(full_date[:10]) if visible else None
    return state


def saved_control_lab_values(path: Path | BinaryIO, keys: set[str], *, controls: dict | None = None) -> dict[str, str]:
    aliases = {normalize_label(label): key for key in keys for label in APPLICATION_FORM_FIELD_LABELS[key]
               if normalize_label(label) != "tested by"}
    found = defaultdict(list)
    section = None
    has_headings = False
    previous = ""
    for block in _blocks(Document(path).element.body):
        if block.tag == qn("w:p"):
            previous = _word_field_text(block)[0]
            heading = application_form_section_number(previous)
            if heading is not None:
                section, has_headings = heading, True
            continue
        if block.tag != qn("w:tbl"):
            continue
        sample_table = normalize_label(previous) == "test sample information"
        previous = ""
        rows = (node for node in _blocks(block) if node.tag == qn("w:tr"))
        for index, row in enumerate(rows):
            nodes = [c for c in row if c.tag == qn("w:tc") or (
                c.tag == qn("w:sdt") and c.find(qn("w:sdtContent") + "/" + qn("w:tc")) is not None)]
            cells = [_read_cell(c) for c in nodes]
            nonempty = [text for text, _ in cells if text]
            if index == 0 and len(nonempty) == 1 and normalize_label(nonempty[0]) == "test sample information":
                sample_table = True
            if sample_table:
                break
            if len(nonempty) == 1:
                heading = application_form_section_number(nonempty[0])
                if heading is not None:
                    section, has_headings = heading, True
                    continue
            for column, (label, value) in enumerate(cells):
                key = aliases.get(normalize_label(label))
                if key is None:
                    continue
                node = nodes[column]
                if value is None and column + 1 < len(cells):
                    node = nodes[column + 1]
                    value = cells[column + 1][0]
                    if is_application_form_label(value):
                        continue
                if value is not None:
                    found[section, key].append((value.strip(), node))
    result = {}
    for (number, key), values in found.items():
        wanted_section = (2 if key in APPLICATION_FORM_LAB_FIELDS else 1) if has_headings else None
        if number != wanted_section or len(values) != 1:
            continue
        result[key], cell = values[0]
        if controls is not None:
            try:
                controls[key] = _control_state(cell, result[key])
            except Exception as exc:
                controls[key] = {"error": type(exc).__name__}
    return result
