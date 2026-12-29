"""Locate unambiguous review targets in the E-3718 request tables."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
from typing import Callable

from backend.infrastructure.office.application_form_word_targets import normalize_label
from backend.infrastructure.office.models import WordApplicationFormIssue, WordSection2FieldChange
from backend.modules.intake.application_form_parser_patterns import SAMPLE_ALIASES


_TEST_ALIASES = {"test": {"tests to be performed"}, "specification": {"applicable specifications"}}
_SAMPLE_LABELS = {
    "product_name": "Product name", "revision": "Revision", "lot_or_traceability": "Lot traceability",
    "material": "Material", "plating": "Plating", "lubricant": "Lubricant",
    "housing_material": "Housing material", "quantity": "Quantity",
}
_HEADERS = {
    "sample": (SAMPLE_ALIASES, "part_number", _SAMPLE_LABELS),
    "test": (_TEST_ALIASES, "test", {"specification": "Applicable specification"}),
}


@dataclass(frozen=True)
class ReviewTableCell:
    key: str
    cell: object
    table: str
    row: int
    row_identity: str
    column: str
    label: str
    value: str

    def values(self):
        return {"table": self.table, "row": self.row, "identity": self.row_identity,
                "column": self.column, "label": self.label, "value": self.value}


def row_identity(value: str) -> str:
    return " ".join(value.replace("\x07", " ").casefold().split())


def review_table_cells(tables, *, read, identify, excluded=(), can_edit: Callable = lambda _: True):
    """Exclude merged cells, duplicate tables and rows without unique identities."""
    candidates = defaultdict(list)
    for index, rows in enumerate(tables):
        if index in excluded or len(rows) < 2:
            continue
        for offset, header in enumerate(rows[:2]):
            labels = [normalize_label(read(cell)) if cell is not None else "" for cell in header]
            if offset and (not rows[0] or rows[0][0] is None
                           or normalize_label(read(rows[0][0])) != "test sample information"):
                break
            for kind, (aliases, identity, editable) in _HEADERS.items():
                columns = _header_columns(labels, aliases)
                if identity in columns and columns.keys() & editable.keys():
                    if kind == "sample" and (
                        "product_name" not in columns or labels[columns[identity]] == "part number revision"
                    ):
                        continue
                    candidates[kind].append((columns, rows[offset + 1:]))
    cells = {}
    for kind, choices in candidates.items():
        if len(choices) != 1:
            continue
        columns, rows = choices[0]
        _, identity, editable = _HEADERS[kind]
        matches = _unique_cells(kind, columns, rows, identity, editable, read, identify, can_edit)
        cells.update((cell.key, cell) for cell in matches)
    return cells


def _header_columns(labels, aliases):
    result = {}
    for field, variants in aliases.items():
        normalized = set(map(normalize_label, variants))
        matches = [index for index, label in enumerate(labels) if label in normalized]
        if len(matches) == 1:
            result[field] = matches[0]
    return result


def _unique_cells(kind, columns, rows, identity, editable, read, identify, can_edit):
    id_column = columns[identity]
    identities = [row_identity(read(row[id_column])) if id_column < len(row) and row[id_column] is not None else ""
                  for row in rows]
    copies = Counter(identities)
    physical = Counter(identify(cell) for row in rows for cell in row if cell is not None)
    for number, (row, basis) in enumerate(zip(rows, identities, strict=True), 1):
        if not basis or copies[basis] != 1 or physical[identify(row[id_column])] != 1:
            continue
        prefix = sha256(basis.encode()).hexdigest()[:16]
        for field, label in editable.items():
            index = columns.get(field)
            if index is None or index >= len(row):
                continue
            cell = row[index]
            if cell is None or physical[identify(cell)] != 1 or not can_edit(cell):
                continue
            key = f"{kind}:{number}:{field}:{prefix}"
            yield ReviewTableCell(key, cell, kind, number, basis, field, label, read(cell))


def write_reviewed_table_values(targets, fields, update):
    """Write the same uniquely identified targets after opening the isolated copy."""
    if fields.keys() - targets.keys():
        raise ValueError("A selected Application Form table cell could not be matched safely in Word.")
    changes = []
    for key, value in fields.items():
        target = targets[key]
        issue = WordApplicationFormIssue(key, "Word could not verify the selected table cell.", target.row)
        if update(target.cell, value, issue):
            raise ValueError("Word refused to update an approved Application Form table cell.")
        changes.append(WordSection2FieldChange(key, target.label, target.value, value,
                       f"{target.table} row {target.row}"))
    return changes
