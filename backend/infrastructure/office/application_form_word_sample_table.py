"""Write the recognized sample and testing tables of a reviewed Application Form."""

from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
import re

from backend.domain.test_requirement import TestRequirementRow
from backend.infrastructure.office.application_form_word_targets import is_application_form_label, normalize_label
from backend.infrastructure.office.models import WordApplicationFormIssue, WordApplicationFormReplayRequired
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
_SAMPLE_TABLE_TITLE = "test sample information"


@dataclass(frozen=True)
class ApplicationFormTableResult:
    changed: bool
    handled_fields: frozenset[str]
    table_indices: frozenset[int]
    issues: tuple[WordApplicationFormIssue, ...] = ()
    updated_row_numbers: tuple[int, ...] = ()
    unchanged_row_numbers: tuple[int, ...] = ()

    @property
    def updated_rows(self) -> int:
        return len(self.updated_row_numbers)

    @property
    def unchanged_rows(self) -> int:
        return len(self.unchanged_row_numbers)


def explicitly_titled_sample_tables(tables: Sequence[Table], preceding_title: Callable[[int], str], read: ReadCell) -> frozenset[int]:
    """Recognize only the exact sample title, in the leading row or directly above the table."""
    protected = set()
    for index, table in enumerate(tables):
        if normalize_label(preceding_title(index)) == _SAMPLE_TABLE_TITLE:
            protected.add(index)
        elif table:
            labels = {normalize_label(read(cell)) for cell in table[0] if cell is not None} - {""}
            if labels == {_SAMPLE_TABLE_TITLE}:
                protected.add(index)
    return frozenset(protected)


def apply_application_form_tables(
    tables: Iterable[Table],
    fields: dict[str, str],
    sample_rows: Sequence[dict[str, str]],
    *,
    read_cell: ReadCell,
    write_cell: WriteCell,
    excluded_tables: frozenset[int] = frozenset(),
    update_partial_cell: Callable[[object, str, WordApplicationFormIssue], str | None] | None = None,
    skip_rows: frozenset[int] = frozenset(),
    cell_identity: Callable[[object], object] = id,
    test_requirement_rows: Sequence[TestRequirementRow] | None = None,
    read_paired_cell: ReadCell | None = None,
) -> ApplicationFormTableResult:
    """Write known columns and verify values without changing the template structure."""
    changed = False
    handled: set[str] = set()
    structural: set[int] = set()
    sample_found = False
    plan_found = False
    plan_tables = []
    requested_plan_columns = tuple(field for field in _TEST_COLUMNS if fields.get(field, "").strip())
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
        elif update_partial_cell is not None:
            if _is_test_table(headers, table[1:], read_cell):
                structural.add(table_index)
                plan_tables.append((table[1:], plan))
        elif len(plan) == len(_TEST_COLUMNS):
            structural.add(table_index)
            columns = plan if test_requirement_rows is not None else {
                field: index for field, index in plan.items() if field in fields
            }
            if not columns:
                continue
            if plan_found:
                raise ValueError("Multiple Application Form tests and specifications tables need review.")
            plan_found = True
            if test_requirement_rows is not None:
                rows = [{"test_item": item.tests_to_be_performed.strip(),
                         "applicable_specifications": item.applicable_specifications.strip()}
                        for item in test_requirement_rows]
            else:
                lines = {field: _nonempty_lines(fields[field]) for field in columns}
                rows = [
                    {field: values[index] if index < len(values) else "" for field, values in lines.items()}
                    for index in range(max(map(len, lines.values()), default=0))
                ]
            changed |= _write_columns(table[1:], columns, rows, "tests and specifications", read_cell, write_cell)
            handled.update(columns)
    if sample_rows and not sample_found:
        raise ValueError("Word could not locate the Application Form sample table.")
    if update_partial_cell is not None and (
        test_requirement_rows is not None or (plan_tables and requested_plan_columns)
    ):
        paired = test_requirement_rows is not None
        handled.update(_TEST_COLUMNS if paired else requested_plan_columns)
        if not plan_tables:
            issue = WordApplicationFormIssue(
                "tests_and_specifications", "Word could not locate the tests and specifications table."
            )
            return ApplicationFormTableResult(changed, frozenset(handled), frozenset(structural), (issue,))
        if len(plan_tables) != 1 or len(plan_tables[0][1]) != len(_TEST_COLUMNS):
            issue = WordApplicationFormIssue(
                "tests_and_specifications", "The Word tests and specifications table or its columns are ambiguous."
            )
            return ApplicationFormTableResult(changed, frozenset(handled), frozenset(structural), (issue,))
        table_rows, columns = plan_tables[0]
        if test_requirement_rows is not None:
            expected_rows = [
                {"test_item": row.tests_to_be_performed.strip(), "applicable_specifications": row.applicable_specifications.strip()}
                for row in test_requirement_rows
            ]
        else:
            lines = {field: fields[field].splitlines() for field in requested_plan_columns}
            expected_rows = [
                {field: values[index].strip() for field, values in lines.items() if index < len(values)}
                for index in range(max(map(len, lines.values()), default=0))
            ]
        read = read_paired_cell if paired and read_paired_cell is not None else read_cell
        updated, unchanged, issues = _write_partial_plan_rows(
            table_rows, columns, expected_rows, read,
            update_partial_cell, skip_rows, cell_identity, paired=paired,
        )
        return ApplicationFormTableResult(
            changed or bool(updated), frozenset(handled), frozenset(structural), issues, updated, unchanged,
        )
    return ApplicationFormTableResult(changed, frozenset(handled), frozenset(structural))


def _is_test_table(headers: list[str], body: Table, read_cell: ReadCell) -> bool:
    labels = set(headers)
    matched_headers = sum(bool(labels & names) for names in _TEST_COLUMNS.values())
    if matched_headers == len(_TEST_COLUMNS):
        return True
    if not matched_headers or len(headers) < len(_TEST_COLUMNS) or not body:
        return False

    # A lone plan heading can also label a scalar in a regular label/value table.
    # When the remaining rows do not have that layout, leave the incomplete header alone.
    for row in body:
        first_cell = next((cell for cell in row if cell is not None), None)
        if first_cell is not None and is_application_form_label(read_cell(first_cell)):
            return False
    return True


def _write_partial_plan_rows(table_rows, columns, expected_rows, read, update, skip_rows, identity, *, paired):
    updated = []
    unchanged = []
    issues = []
    # Word range positions move as text changes. Record target identities before writing.
    row_identities = [
        [identity(cell) if cell is not None else None for cell in row] for row in table_rows
    ]
    cell_uses = Counter(key for row in row_identities for key in row if key is not None)

    normalize = paired_requirement_text if paired else _normalized_text
    for index, expected in enumerate(expected_rows):
        row_number = index + 1
        expected_values = {field: value for field, value in expected.items() if value}
        if row_number in skip_rows or not expected_values:
            continue
        if paired and len(expected_values) != len(columns):
            issues.append(WordApplicationFormIssue(
                "tests_and_specifications",
                "The confirmed row is missing a test requirement or an applicable specification.",
                row_number,
            ))
            continue
        if index >= len(table_rows):
            issues.append(WordApplicationFormIssue(
                "tests_and_specifications", "The Word table has no matching row.", row_number
            ))
            continue
        row = table_rows[index]
        identities = row_identities[index]
        if any(column >= len(identities) or cell_uses[identities[column]] != 1 for column in columns.values()):
            issues.append(WordApplicationFormIssue(
                "tests_and_specifications", "A merged or missing Word cell prevents updating this row.", row_number
            ))
            continue

        row_changed = False
        for field, expected in expected_values.items():
            cell = row[columns[field]]
            if normalize(read(cell)) == normalize(expected):
                continue
            issue = WordApplicationFormIssue(
                "tests_and_specifications", "Word could not verify this row after writing.", row_number
            )
            refusal = update(cell, expected, issue)
            if refusal:
                issue = WordApplicationFormIssue("tests_and_specifications", refusal, row_number)
                if row_changed:
                    raise WordApplicationFormReplayRequired(issue)
                issues.append(issue)
                break
            row_changed = True
        else:
            (updated if row_changed else unchanged).append(row_number)
    if paired:
        for row_number, row in enumerate(table_rows[len(expected_rows):], start=len(expected_rows) + 1):
            if any(column < len(row) and row[column] is not None and normalize(read(row[column]))
                   for column in columns.values()):
                issues.append(WordApplicationFormIssue(
                    "tests_and_specifications",
                    "This Word row contains existing content without a matching confirmed pair. Its values were kept.",
                    row_number,
                ))
    return tuple(updated), tuple(unchanged), tuple(issues)


def paired_requirement_text(value: str) -> str:
    """Compare Word paragraph and manual breaks without flattening them into spaces."""
    text = re.sub(r"\r\n|[\r\v]", "\n", value.rstrip("\x07")).strip()
    return "\n".join(" ".join(line.split()) for line in text.split("\n"))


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
