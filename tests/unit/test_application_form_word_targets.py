from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.infrastructure.office.application_form_word_targets import (
    ApplicationFormWordTargetIndex,
)


def test_target_index_scans_body_tables_once_for_multiple_fields() -> None:
    table = _CountingTable(
        [
            ["Lab Performing the Tests", "Dongguan", ""],
            ["Lab Personnel Assigned", "Even Yang", ""],
        ],
    )
    document = _FakeDocument([table])

    index = ApplicationFormWordTargetIndex.build(
        document,
        field_keys={"lab", "project_leader"},
    )

    assert index.target_for("lab") is not None
    assert index.target_for("project_leader") is not None
    assert table.cell_call_count <= 8

    index.target_for("lab")
    index.target_for("project_leader")

    assert table.cell_call_count <= 8


def test_com_personnel_target_skips_signature_header_and_uses_legacy_field_as_fallback() -> None:
    equipment = _CountingTable([["Equipment Used", "Tested By", "Date"]])
    legacy = _CountingTable([["Lab", "Dongguan", "Tested By", "Previous Engineer"]])
    assignment = _CountingTable([["Lab Personnel Assigned", "Confirmed Engineer"]])

    for tables, expected in [
        ([equipment, legacy], "Previous Engineer"),
        ([legacy, assignment], "Confirmed Engineer"),
    ]:
        index = ApplicationFormWordTargetIndex.build(_FakeDocument(tables), field_keys={"project_leader"})
        target = index.target_for("project_leader")
        assert target is not None
        assert target.visible_text() == expected


def test_target_index_applies_location_fallback_once_for_known_business_unit_shape() -> None:
    table = _CountingTable(
        [["Business Unit:", "Mobility", "", "Project #:", "DL-1", "Dongguan"]],
    )
    document = _FakeDocument([table])

    index = ApplicationFormWordTargetIndex.build(document, field_keys={"location"})
    target = index.target_for("location")

    assert target is not None
    assert target.label == "Business Unit row site"
    assert target.location == "table[1].cell[1,6]"
    assert target.visible_text() == "Dongguan"
    assert table.cell_call_count == 12

    index.target_for("location")

    assert table.cell_call_count == 12


def test_com_full_form_requires_explicit_location_target_without_touching_unrelated_field() -> None:
    without_site = _CountingTable(
        [["Business Unit", "PA", "Phone", "12345", "Approved by", "Reviewer"]],
    )
    unnamed = ApplicationFormWordTargetIndex.build(
        _FakeDocument([without_site]), field_keys={"location", "manufacturing_site"},
        allow_legacy_fallbacks=False,
    )
    assert unnamed.target_for("location") is None
    assert unnamed.target_for("manufacturing_site") is None

    with_site = _CountingTable(
        [["Business Unit", "HSIO", "Mfg. Site", "Dongguan", "Approved by", "Reviewer"]],
    )
    named = ApplicationFormWordTargetIndex.build(
        _FakeDocument([with_site]), field_keys={"location"},
        allow_legacy_fallbacks=False,
    )
    target = named.target_for("location")
    assert target is not None
    assert target.visible_text() == "Dongguan"
    assert target.location == "table[1].cell[1,4]"


def test_com_full_form_does_not_use_execute_signoff_as_personnel_fallback() -> None:
    signoff = _CountingTable([["Tested By", "Previous Signer"]])
    document = _FakeDocument([signoff])
    new_form = ApplicationFormWordTargetIndex.build(
        document, field_keys={"project_leader"}, allow_legacy_fallbacks=False,
    )
    assert new_form.target_for("project_leader") is None
    legacy = ApplicationFormWordTargetIndex.build(document, field_keys={"project_leader"})
    assert legacy.target_for("project_leader").visible_text() == "Previous Signer"


class _FakeCount:
    def __init__(self, count: int) -> None:
        self.Count = count


class _FakeCollection:
    def __init__(self, items: list[object]) -> None:
        self._items = items
        self.Count = len(items)

    def Item(self, index: int) -> object:
        return self._items[index - 1]


class _FakeRange:
    def __init__(self, text: str) -> None:
        self.Text = f"{text}\r\x07"


class _FakeCell:
    def __init__(self, text: str) -> None:
        self.Range = _FakeRange(text)


class _CountingTable:
    def __init__(self, rows: list[list[str]]) -> None:
        self._rows = rows
        self.Rows = _FakeCount(len(rows))
        self.Columns = _FakeCount(max((len(row) for row in rows), default=0))
        self.cell_call_count = 0

    def Cell(self, row: int, column: int) -> _FakeCell:
        self.cell_call_count += 1
        return _FakeCell(self._rows[row - 1][column - 1])


class _FakeDocument:
    def __init__(self, tables: list[_CountingTable]) -> None:
        self.Tables = _FakeCollection(tables)



@pytest.mark.parametrize("mode", ["heading table", "heading paragraph"])
def test_com_full_form_requires_laboratory_targets_inside_section_two(mode):
    summary = _CountingTable([["Lab Performing the Tests", "Earlier reference"]])
    lab = _CountingTable([["Lab Performing the Tests", "Actual field"]])
    trailer = _CountingTable([["Section 3: Results"]])
    result_lab = _CountingTable([["Lab Performing the Tests", "Results reference"]])
    tables = [summary, lab, trailer, result_lab]
    paragraphs = []
    if mode == "heading table":
        tables.insert(1, _CountingTable([["SECTION  2  TO BE COMPLETED BY THE TESTING LABORATORY"]]))
    else:
        paragraphs.append(SimpleNamespace(Range=SimpleNamespace(Text="Section 2", Start=30)))
        for index, table in enumerate(tables):
            table.Range = SimpleNamespace(Start=40 * index, End=40 * index + 20)

    document = _FakeDocument(tables)
    document.Paragraphs = _FakeCollection(paragraphs)
    index = ApplicationFormWordTargetIndex.build(document, field_keys={"lab"}, allow_legacy_fallbacks=False)

    assert index.target_for("lab").visible_text() == "Actual field"


def test_com_first_table_without_preceding_paragraph_leaves_optional_field_unmatched():
    table = _CountingTable([["Notes", "Keep"]])
    table.Range = SimpleNamespace(Previous=lambda *_: None)

    index = ApplicationFormWordTargetIndex.build(
        _FakeDocument([table]), field_keys={"additional_information"}, allow_legacy_fallbacks=False,
    )

    assert index.target_for("additional_information") is None



@pytest.mark.parametrize("values", [(" ",), (" ", " ")])
def test_com_blank_inline_lab_value_does_not_target_adjacent_cell(values):
    label = "Estimated Completion Date: "
    text = label + "".join(values) + "\r\x07"

    class InlineRange:
        def __init__(self):
            self.Start, self.End = 0, len(text)

        @property
        def Text(self):
            return text[self.Start:self.End]

        @property
        def Duplicate(self):
            return InlineRange()

    cell = SimpleNamespace(Range=InlineRange())
    controls = []
    offset = len(label)
    for value in values:
        controls.append(SimpleNamespace(Range=SimpleNamespace(Start=offset, End=offset + len(value))))
        offset += len(value)
    cell.Range.ContentControls = _FakeCollection(controls)
    lab = _CountingTable([[text, "Unrelated note"]])
    resolve_cell = lab.Cell
    lab.Cell = lambda row, column: cell if (row, column) == (1, 1) else resolve_cell(row, column)
    document = _FakeDocument([_CountingTable([["Section 2"]]), lab])

    if len(values) > 1:
        with pytest.raises(ValueError, match="Section 2 field location is ambiguous: estimated_completion_date"):
            ApplicationFormWordTargetIndex.build(
                document, field_keys={"estimated_completion_date"}, allow_legacy_fallbacks=False,
            )
    else:
        index = ApplicationFormWordTargetIndex.build(
            document, field_keys={"estimated_completion_date"}, allow_legacy_fallbacks=False,
        )
        assert index.target_for("estimated_completion_date").cell is cell
