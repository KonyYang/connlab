"""Write the recognized sample and testing tables of a reviewed Application Form."""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
import re

from backend.infrastructure.office.application_form_word_targets import normalize_label
from backend.modules.intake.application_form_parser_patterns import SAMPLE_ALIASES


Row = Sequence[object | None]
Table = Sequence[Row]
ReadCell = Callable[[object], str]
WriteCell = Callable[[object, str], str | None]

_TEST_COLUMNS = {
    "test_item": {"tests to be performed"},
    "applicable_specifications": {"applicable specifications"},
}
_PART_AND_REVISION = "part number revision"


@dataclass(frozen=True)
class ApplicationFormTableResult:
    changed: bool
    handled_fields: frozenset[str]
    table_indices: frozenset[int]


def apply_application_form_tables(
    tables: Iterable[Table],
    fields: dict[str, str],
    sample_rows: Sequence[dict[str, str]],
    *,
    read_cell: ReadCell,
    write_cell: WriteCell,
    excluded_tables: frozenset[int] = frozenset(),
) -> ApplicationFormTableResult:
    """Write known columns and verify values without changing the template structure."""
    changed = False
    handled: set[str] = set()
    structural: set[int] = set()
    sample_found = False
    plan_found = False
    for table_index, table in enumerate(tables):
        if not table or table_index in excluded_tables:
            continue
        headers = [normalize_label(read_cell(cell)) if cell is not None else "" for cell in table[0]]
        sample = _columns(headers, SAMPLE_ALIASES)
        plan = _columns(headers, _TEST_COLUMNS)
        if {"product_name", "part_number"} & sample.keys() and len(sample) >= 2:
            structural.add(table_index)
            if not sample_rows or not {"product_name", "part_number"} <= sample.keys():
                continue
            if sample_found:
                raise ValueError("Multiple Application Form sample tables need review before regeneration.")
            sample_found = True
            rows = _sample_values(sample_rows, headers, sample)
            changed |= _write_columns(table[1:], sample, rows, "sample", read_cell, write_cell)
        elif len(plan) == len(_TEST_COLUMNS):
            structural.add(table_index)
            columns = {field: index for field, index in plan.items() if field in fields}
            if not columns:
                continue
            if plan_found:
                raise ValueError("Multiple Application Form tests and specifications tables need review.")
            plan_found = True
            lines = {field: _nonempty_lines(fields[field]) for field in columns}
            rows = [
                {field: values[index] if index < len(values) else "" for field, values in lines.items()}
                for index in range(max(map(len, lines.values()), default=0))
            ]
            changed |= _write_columns(table[1:], columns, rows, "tests and specifications", read_cell, write_cell)
            handled.update(columns)
    if sample_rows and not sample_found:
        raise ValueError("Word could not locate the Application Form sample table.")
    return ApplicationFormTableResult(changed, frozenset(handled), frozenset(structural))


def _columns(headers: list[str], aliases: dict[str, set[str]]) -> dict[str, int]:
    columns = {}
    for name, labels in aliases.items():
        normalized = {normalize_label(label) for label in labels}
        matches = [index for index, header in enumerate(headers) if header in normalized]
        if len(matches) == 1:
            columns[name] = matches[0]
    return columns


def _nonempty_lines(value: str) -> list[str]:
    return [line.strip() for line in value.splitlines() if line.strip()]


def _sample_values(sample_rows, headers, columns):
    rows = [dict(row) for row in sample_rows]
    combined = headers[columns["part_number"]] == _PART_AND_REVISION and "revision" not in columns
    for row in rows:
        if combined:
            row["part_number"] = " / ".join(value for value in (
                row["part_number"], row.pop("revision"),
            ) if value)
        if any(value for name, value in row.items() if name not in columns):
            raise ValueError("The Application Form sample table has no column for a confirmed sample field.")
    return rows


def _write_columns(table_rows, columns, values, label, read, write):
    if len(values) > len(table_rows):
        raise ValueError(
            f"The Application Form {label} table has {len(table_rows)} rows for {len(values)} confirmed rows."
        )
    changed = False
    seen = set()
    for index, row in enumerate(table_rows):
        row_cells = [row[column] if column < len(row) else None for column in columns.values()]
        identities = {id(cell) for cell in row_cells}
        if None in row_cells or len(identities) != len(row_cells) or identities & seen:
            if index < len(values):
                raise ValueError(f"A merged or missing cell prevents writing the Application Form {label} table.")
            continue
        seen.update(identities)
        for field, cell in zip(columns, row_cells, strict=True):
            expected = values[index].get(field, "") if index < len(values) else ""
            if _normalized_text(read(cell)) == _normalized_text(expected):
                continue
            warning = write(cell, expected)
            if warning or _normalized_text(read(cell)) != _normalized_text(expected):
                raise ValueError(f"Word could not verify the Application Form {label} table at row {index + 1}.")
            changed = True
    return changed


def _normalized_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()
