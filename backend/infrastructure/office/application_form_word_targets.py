"""Application Form Word COM target lookup helpers."""

from __future__ import annotations

import re
from bisect import bisect_left
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from backend.modules.intake.application_form_parser_patterns import SAMPLE_ALIASES

from backend.infrastructure.office.application_form_word_mapping import (
    APPLICATION_FORM_FIELD_LABELS,
    APPLICATION_FORM_LAB_FIELDS,
    APPLICATION_FORM_NEXT_ROW_FIELDS,
)


@dataclass(frozen=True, slots=True)
class ApplicationFormWordTarget:
    """Resolved Word COM target cell for one Application Form field."""

    field_key: str
    cell: object
    label: str
    location: str

    def visible_text(self) -> str:
        """Return the current target cell visible text."""
        return com_clean(getattr(getattr(self.cell, "Range", None), "Text", ""))


@dataclass(frozen=True, slots=True)
class ApplicationFormWordTargetIndex:
    """One-pass target lookup index for Application Form body fields."""

    targets: dict[str, ApplicationFormWordTarget]
    ambiguous: frozenset[str] = frozenset()

    @classmethod
    def build(
        cls, document: object, *, field_keys: set[str], excluded_tables: frozenset[int] = frozenset(),
        allow_legacy_fallbacks: bool = True,
        sections: ApplicationFormSections | None = None,
        partial: bool = False,
    ) -> "ApplicationFormWordTargetIndex":
        """Build a target index by scanning Word document tables once."""
        wanted = {key for key in field_keys if key in APPLICATION_FORM_FIELD_LABELS}
        targets: dict[str, ApplicationFormWordTarget] = {}
        legacy_personnel: dict[str, ApplicationFormWordTarget] = {}
        ambiguous = set() if partial else None
        tables = com_iter(getattr(document, "Tables", None))
        if sections is None and not allow_legacy_fallbacks:
            sections = com_application_form_sections(document, tables)
        for table_index, table in enumerate(tables, start=1):
            if table_index - 1 in excluded_tables:
                continue
            _collect_table_targets(table, table_index, wanted, targets, legacy_personnel, sections, ambiguous)
            heading_fields = wanted if partial else wanted - targets.keys()
            _collect_heading_target(table, table_index, heading_fields, targets, ambiguous)
            if sections is None and wanted <= targets.keys():
                break
        if allow_legacy_fallbacks and wanted & {"location", "manufacturing_site"} and not (
            {"location", "manufacturing_site"} & targets.keys()
        ):
            _collect_business_unit_location_targets(tables, wanted, targets)
        if ambiguous:
            targets = {key: target for key, target in targets.items() if key not in ambiguous}
        return cls(
            targets=(legacy_personnel | targets) if allow_legacy_fallbacks else targets,
            ambiguous=frozenset(ambiguous or ()),
        )

    def target_for(self, field_key: str) -> ApplicationFormWordTarget | None:
        """Return the resolved target for a field, if present."""
        return self.targets.get(field_key)


@dataclass(frozen=True, slots=True)
class ApplicationFormSections:
    """The section containing each table row, derived from document headings."""

    rows: tuple[tuple[int | None, ...], ...]
    has_headings: bool

    @classmethod
    def from_tables(
        cls, tables: Iterable[Sequence[Sequence[object | None]]],
        preceding_headings: dict[int, int], read_cell: Callable[[object], str],
    ) -> "ApplicationFormSections":
        section = None
        has_headings = False
        table_sections = []
        for table_index, table in enumerate(tables):
            if table_index in preceding_headings:
                section = preceding_headings[table_index]
                has_headings = True
            row_sections = []
            for row in table:
                text = [read_cell(cell).strip() for cell in row if cell is not None]
                populated = [value for value in text if value]
                if len(populated) == 1:
                    heading = application_form_section_number(populated[0])
                    if heading is not None:
                        section = heading
                        has_headings = True
                row_sections.append(section)
            table_sections.append(tuple(row_sections))
        return cls(tuple(table_sections), has_headings)

    def permits_lab_field(self, table_index: int, row_index: int) -> bool:
        if not self.has_headings:
            return True
        return self.rows[table_index][row_index] == 2

    def non_request_tables(self) -> frozenset[int]:
        return frozenset(
            index for index, rows in enumerate(self.rows)
            if any(section not in (None, 1) for section in rows)
        )


def application_form_section_number(heading: str) -> int | None:
    """Recognize a standalone numbered heading despite punctuation and Word whitespace."""
    match = re.fullmatch(r"section *([1-9][0-9]*)(?: .*)?", normalize_label(heading))
    return int(match[1]) if match else None


def label_matches_aliases(value: str, aliases: tuple[str, ...]) -> bool:
    """Return true when a Word label text exactly matches a known alias."""
    normalized = normalize_label(value)
    return normalized in {normalize_label(alias) for alias in aliases}


def normalize_label(value: str) -> str:
    """Normalize Word labels for deterministic matching."""
    text = clean_word_text(value).lower().rstrip(":")
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def clean_word_text(value: object) -> str:
    """Collapse Word whitespace into a single trimmed string."""
    return re.sub(r"\s+", " ", str(value or "").replace("\x07", " ")).strip()


def com_clean(value: object) -> str:
    """Clean COM Word range text into human-visible text."""
    return clean_word_text(str(value or "").replace("\r", " ").replace("\x07", " "))


def com_iter(collection: object | None) -> list[object]:
    """Return COM collection items using 1-based indexing."""
    if collection is None:
        return []
    count = int(getattr(collection, "Count", 0) or 0)
    return [collection.Item(index) for index in range(1, count + 1)]


def com_table_cell(table: object, row: int, column: int) -> object | None:
    """Return a COM table cell or None when Word rejects the coordinate."""
    try:
        return table.Cell(row, column)
    except Exception:
        return None


def com_column_count(table: object) -> int:
    """Return a COM table column count or zero when unavailable."""
    try:
        return int(getattr(getattr(table, "Columns", None), "Count", 0) or 0)
    except Exception:
        # Word rejects Columns on tables with uneven or merged cells.
        return 0


def iter_com_table_cells(table: object) -> Iterable[tuple[int, int, object]]:
    """Yield available COM table cells while tolerating merged-cell errors."""
    range_cells = getattr(getattr(table, "Range", None), "Cells", None)
    if range_cells is not None:
        for cell in com_iter(range_cells):
            yield int(cell.RowIndex), int(cell.ColumnIndex), cell
        return
    row_count = int(getattr(getattr(table, "Rows", None), "Count", 0) or 0)
    for row_index in range(1, row_count + 1):
        for column_index in range(1, com_column_count(table) + 1):
            cell = com_table_cell(table, row_index, column_index)
            if cell is not None:
                yield row_index, column_index, cell


def com_application_form_rows(table: object) -> list[list[object | None]]:
    """Return table rows with Word grid coordinates, retaining holes from merged cells."""
    rows: list[list[object | None]] = []
    for row, column, cell in iter_com_table_cells(table):
        while len(rows) < row:
            rows.append([])
        cells = rows[row - 1]
        cells.extend([None] * (column - len(cells)))
        cells[column - 1] = cell
    return rows


def com_application_form_sections(
    document: object, tables: Sequence[object],
    *, rows: Sequence[Sequence[Sequence[object | None]]] | None = None,
) -> ApplicationFormSections:
    """Locate Word body headings by range and headings in standalone table rows."""
    ranges = [getattr(table, "Range", None) for table in tables]
    starts = [getattr(table_range, "Start", None) for table_range in ranges]
    preceding: dict[int, int] = {}
    if starts and all(start is not None for start in starts):
        for paragraph in com_iter(getattr(document, "Paragraphs", None)):
            paragraph_range = paragraph.Range
            heading = application_form_section_number(paragraph_range.Text)
            if heading is None:
                continue
            position = paragraph_range.Start
            index = bisect_left(starts, position)
            if index == len(ranges) or (index and position < ranges[index - 1].End) or position == starts[index]:
                continue
            preceding[index] = heading
    return ApplicationFormSections.from_tables(
        rows if rows is not None else map(com_application_form_rows, tables),
        preceding, lambda cell: com_clean(cell.Range.Text),
    )


def _inline_lab_control_label(cell: object, text: str) -> tuple[str, bool]:
    """Identify an inline label and whether its value is one unambiguous Word control."""
    normalized_text = normalize_label(text) + " "
    if not any(normalized_text.startswith(normalize_label(alias) + " ")
               for key in APPLICATION_FORM_LAB_FIELDS for alias in APPLICATION_FORM_FIELD_LABELS[key]):
        return "", False
    cell_range = cell.Range
    controls = getattr(cell_range, "ContentControls", None)
    count = int(getattr(controls, "Count", 0) or 0)
    if not count:
        return "", False
    control_range = controls.Item(1).Range
    if not cell_range.Start < control_range.Start < cell_range.End:
        return "", False
    prefix = cell_range.Duplicate
    prefix.End = control_range.Start
    label = com_clean(prefix.Text)
    if count != 1 or not control_range.Start <= control_range.End <= cell_range.End:
        return label, False
    suffix = cell_range.Duplicate
    suffix.Start = control_range.End
    return label, not com_clean(suffix.Text)


_FORM_LABELS = frozenset(
    normalize_label(label) for labels in APPLICATION_FORM_FIELD_LABELS.values() for label in labels
) | frozenset(normalize_label(label) for labels in SAMPLE_ALIASES.values() for label in labels) | {
    "date", "test completion date", "test complete date", "test method", "approved by", "reviewed by",
}


def is_application_form_label(value: str) -> bool:
    return normalize_label(value) in _FORM_LABELS


def application_value_is_below(field_key: str, adjacent_text: str | None) -> bool:
    """Identify categorical header columns without misreading adjacent label/value pairs."""
    return field_key in APPLICATION_FORM_NEXT_ROW_FIELDS and (
        adjacent_text is None or is_application_form_label(adjacent_text)
    )


def application_form_heading_field(heading: str) -> str | None:
    for key in ("additional_information", "post_testing_disposition"):
        if label_matches_aliases(heading, APPLICATION_FORM_FIELD_LABELS[key]):
            return key
    return None


def com_preceding_table_heading(table) -> str:
    previous = getattr(getattr(table, "Range", None), "Previous", None)
    return com_clean(getattr(previous(4, 1), "Text", "")) if previous is not None else ""  # wdParagraph


def _collect_heading_target(table, table_index, wanted, targets, ambiguous) -> None:
    if not wanted & {"additional_information", "post_testing_disposition"}:
        return
    heading = com_preceding_table_heading(table)
    key = application_form_heading_field(heading)
    if key not in wanted:
        return
    cells = list(iter_com_table_cells(table))
    if len(cells) != 1 and key == "post_testing_disposition":
        cells = [
            (row, column, cell) for row, column, cell in cells
            if int(getattr(getattr(cell.Range, "ContentControls", None), "Count", 0) or 0) == 1
        ]
    if len(cells) == 1:
        row, column, cell = cells[0]
        target = ApplicationFormWordTarget(key, cell, heading, f"table[{table_index}].cell[{row},{column}]")
        _register_target(targets, target, ambiguous)


def _register_target(targets, target, ambiguous) -> None:
    key = target.field_key
    if ambiguous is not None and key in targets and targets[key].location != target.location:
        ambiguous.add(key)
    targets[key] = target


def _collect_table_targets(
    table: object,
    table_index: int,
    wanted: set[str],
    targets: dict[str, ApplicationFormWordTarget],
    legacy_personnel: dict[str, ApplicationFormWordTarget],
    sections: ApplicationFormSections | None,
    ambiguous: set[str] | None,
) -> None:
    for row_index, column_index, cell in iter_com_table_cells(table):
        if sections is None and wanted <= targets.keys():
            return
        label_text = com_clean(getattr(cell.Range, "Text", ""))
        eligible = wanted.copy() if ambiguous is not None else wanted - targets.keys()
        inline_label, inline_verified = "", False
        if sections is not None:
            if sections.permits_lab_field(table_index - 1, row_index - 1):
                eligible |= wanted & APPLICATION_FORM_LAB_FIELDS
                if eligible & APPLICATION_FORM_LAB_FIELDS:
                    inline_label, inline_verified = _inline_lab_control_label(cell, label_text)
            else:
                eligible -= APPLICATION_FORM_LAB_FIELDS
        for field_key in eligible:
            aliases = APPLICATION_FORM_FIELD_LABELS[field_key]
            request_date = field_key == "request_date" and normalize_label(label_text) == "date"
            if request_date:
                first = com_table_cell(table, row_index, 1)
                if first is None or not label_matches_aliases(first.Range.Text, APPLICATION_FORM_FIELD_LABELS["requested_by"]):
                    continue
            inline = field_key in APPLICATION_FORM_LAB_FIELDS and label_matches_aliases(inline_label, aliases)
            if not request_date and not inline and not label_matches_aliases(label_text, aliases):
                continue
            target_label = inline_label if inline else label_text
            if inline:
                if not inline_verified:
                    if ambiguous is not None:
                        ambiguous.add(field_key)
                        continue
                    raise ValueError(f"Application Form Section 2 field location is ambiguous: {field_key}")
                target_row, target_column, target_cell = row_index, column_index, cell
            else:
                adjacent = com_table_cell(table, row_index, column_index + 1)
                adjacent_text = None if adjacent is None else com_clean(adjacent.Range.Text)
                below = application_value_is_below(field_key, adjacent_text)
                target_row = row_index + 1 if below else row_index
                target_column = column_index if below else column_index + 1
                target_cell = com_table_cell(table, target_row, target_column) if below else adjacent
                if target_cell is None or is_application_form_label(target_cell.Range.Text):
                    continue
            target = ApplicationFormWordTarget(
                field_key=field_key,
                cell=target_cell,
                label=target_label,
                location=f"table[{table_index}].cell[{target_row},{target_column}]",
            )
            if normalize_label(target_label) == "tested by":
                if normalize_label(target_cell.Range.Text) != "date":
                    legacy_personnel.setdefault(field_key, target)
            elif ambiguous is None and field_key in targets and field_key in APPLICATION_FORM_LAB_FIELDS:
                raise ValueError(f"Application Form Section 2 field location is ambiguous: {field_key}")
            else:
                _register_target(targets, target, ambiguous)


def _collect_business_unit_location_targets(
    tables: list[object],
    wanted: set[str],
    targets: dict[str, ApplicationFormWordTarget],
) -> None:
    for table_index, table in enumerate(tables, start=1):
        if com_column_count(table) != 6:
            continue
        target = _find_location_in_business_unit_table(table, table_index)
        if target is None:
            continue
        for field_key in ("location", "manufacturing_site"):
            if field_key in wanted and field_key not in targets:
                targets[field_key] = ApplicationFormWordTarget(
                    field_key=field_key,
                    cell=target.cell,
                    label=target.label,
                    location=target.location,
                )
        return


def _find_location_in_business_unit_table(
    table: object,
    table_index: int,
) -> ApplicationFormWordTarget | None:
    if com_column_count(table) != 6:
        return None
    for row_index, column_index, cell in iter_com_table_cells(table):
        label_text = com_clean(getattr(cell.Range, "Text", ""))
        if not label_matches_aliases(label_text, ("business unit", "bu")):
            continue
        row_values: list[tuple[int, object, str]] = []
        for target_column in range(column_index + 1, com_column_count(table) + 1):
            target_cell = com_table_cell(table, row_index, target_column)
            if target_cell is None:
                continue
            visible = com_clean(getattr(target_cell.Range, "Text", ""))
            if visible:
                row_values.append((target_column, target_cell, visible))
        if len(row_values) < 2:
            continue
        target_column, target_cell, _visible = row_values[-1]
        return ApplicationFormWordTarget(
            field_key="location",
            cell=target_cell,
            label="Business Unit row site",
            location=f"table[{table_index}].cell[{row_index},{target_column}]",
        )
    return None
