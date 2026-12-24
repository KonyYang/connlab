"""Read visible Section 2 values from the DOCX body, independent of Word's process."""

from collections import defaultdict
from copy import deepcopy
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn

from backend.infrastructure.office.application_form_word_mapping import APPLICATION_FORM_FIELD_LABELS
from backend.infrastructure.office.application_form_word_targets import (
    application_form_section_number, is_application_form_label, normalize_label,
)
from backend.modules.intake.application_form_parser import _word_field_text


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


def saved_control_lab_values(path: Path, keys: set[str]) -> dict[str, str]:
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
            cells = [_read_cell(c) for c in row if c.tag == qn("w:tc") or (
                c.tag == qn("w:sdt") and c.find(qn("w:sdtContent") + "/" + qn("w:tc")) is not None)]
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
                if value is None and column + 1 < len(cells):
                    value = cells[column + 1][0]
                    if is_application_form_label(value):
                        continue
                if value is not None:
                    found[section, key].append(value.strip())
    wanted_section = 2 if has_headings else None
    return {key: values[0] for (number, key), values in found.items()
            if number == wanted_section and len(values) == 1}
