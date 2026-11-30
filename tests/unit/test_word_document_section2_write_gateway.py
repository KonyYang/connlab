from __future__ import annotations

from pathlib import Path
import shutil

import pytest
from docx import Document

from backend.infrastructure.office import WordDocumentGateway
from backend.infrastructure.office.office_protected_document_gateway import (
    WordPackageProtectionState,
)


def test_word_gateway_writes_section2_fields(tmp_path: Path) -> None:
    path = _section2_docx(tmp_path / "request.docx")

    result = WordDocumentGateway().write_section2_fields(
        path,
        {
            "lab": "Connector Lab",
            "assigned_personnel": "White",
            "received_date": "2026-05-12",
            "estimated_completion_date": "2026-05-19",
            "sample_condition": "Good condition",
        },
    )

    values = _table_values(path)
    assert values["Lab"] == "Connector Lab"
    assert values["Assigned Personnel"] == "White"
    assert values["Received Date"] == "2026-05-12"
    assert values["Estimated Completion Date"] == "2026-05-19"
    assert values["Sample Condition"] == "Good condition"
    assert {item.field_key for item in result.changed_fields} == {
        "lab",
        "assigned_personnel",
        "received_date",
        "estimated_completion_date",
        "sample_condition",
    }
    assert result.unchanged_fields == ()


def test_section2_fills_assigned_personnel_and_keeps_equipment_approval_headers(tmp_path: Path) -> None:
    path = tmp_path / "request.docx"
    document = Document()
    personnel = document.add_table(rows=1, cols=2)
    personnel.cell(0, 0).text = "Lab Personnel Assigned:"
    equipment = document.add_table(rows=1, cols=3)
    for cell, label in zip(equipment.rows[0].cells, ["Equipment Used (ID No.s)", "Tested By", "Date"]):
        cell.text = label
    document.save(path)

    result = WordDocumentGateway().write_section2_fields(path, {"assigned_personnel": "Lab Engineer"})

    saved = Document(path)
    assert saved.tables[0].cell(0, 1).text == "Lab Engineer"
    assert saved.tables[1].cell(0, 2).text == "Date"
    assert [field.field_key for field in result.changed_fields] == ["assigned_personnel"]


@pytest.mark.parametrize("field", ["assigned_personnel", "project_leader"])
def test_equipment_signature_header_is_never_an_assigned_personnel_target(tmp_path: Path, field: str) -> None:
    path = tmp_path / "missing-personnel.docx"
    document = Document()
    row = document.add_table(rows=1, cols=3).rows[0]
    for cell, label in zip(row.cells, ["Equipment Used (ID No.s)", "Tested By", "Date"]):
        cell.text = label
    document.save(path)
    original = path.read_bytes()
    office = WordDocumentGateway()
    write = office.write_section2_fields if field == "assigned_personnel" else office.write_application_form_fields

    with pytest.raises(ValueError, match=field):
        write(path, {field: "Lab Engineer"})
    assert path.read_bytes() == original


def test_section2_preserves_entered_personnel_when_preview_has_no_assignment(tmp_path: Path) -> None:
    path = _section2_docx(tmp_path / "request.docx")
    document = Document(path)
    document.tables[0].cell(1, 1).text = "Assigned in Word"
    document.save(path)

    WordDocumentGateway().write_section2_fields(
        path, {"assigned_personnel": "", "estimated_completion_date": "2026-12-15"}
    )

    values = _table_values(path)
    assert values["Assigned Personnel"] == "Assigned in Word"
    assert values["Estimated Completion Date"] == "2026-12-15"


@pytest.mark.parametrize("explicit_label", [False, True])
def test_legacy_tested_by_field_can_share_a_row_but_defers_to_assignment(tmp_path, explicit_label):
    path = tmp_path / "legacy.docx"
    document = Document()
    row = document.add_table(rows=1, cols=4).rows[0]
    for cell, text in zip(row.cells, ["Lab", "Dongguan", "Tested By", "Previous Engineer"]):
        cell.text = text
    if explicit_label:
        document.add_table(rows=1, cols=2).cell(0, 0).text = "Lab Personnel Assigned:"
    document.save(path)

    WordDocumentGateway().write_section2_fields(path, {"assigned_personnel": "New Engineer"})

    saved = Document(path)
    assert saved.tables[0].cell(0, 3).text == ("Previous Engineer" if explicit_label else "New Engineer")
    if explicit_label:
        assert saved.tables[1].cell(0, 1).text == "New Engineer"


def test_word_gateway_matches_lab_performing_the_tests_label(tmp_path: Path) -> None:
    """Real Section 2 label text maps to the existing lab field."""
    path = _section2_docx(
        tmp_path / "request.docx",
        lab_label="Lab Performing the Tests:",
    )

    result = WordDocumentGateway().write_section2_fields(path, {"lab": "Dongguan"})

    values = _table_values(path)
    assert values["Lab Performing the Tests:"] == "Dongguan"
    assert result.changed_fields[0].field_key == "lab"


def test_word_gateway_rejects_missing_section2_location_without_save(
    tmp_path: Path,
) -> None:
    path = _section2_docx(tmp_path / "request.docx", include_sample_condition=False)

    with pytest.raises(ValueError, match="sample_condition"):
        WordDocumentGateway().write_section2_fields(
            path,
            {
                "lab": "Connector Lab",
                "sample_condition": "Good condition",
            },
        )

    values = _table_values(path)
    assert values["Lab"] == ""
    assert "Sample Condition" not in values


def test_word_gateway_rejects_non_docx(tmp_path: Path) -> None:
    path = tmp_path / "request.doc"
    path.write_text("legacy", encoding="utf-8")

    with pytest.raises(ValueError, match="Only .docx"):
        WordDocumentGateway().write_section2_fields(path, {"lab": "Connector Lab"})


def test_word_gateway_restores_protection_after_section2_write(tmp_path: Path) -> None:
    path = _section2_docx(tmp_path / "protected-request.docx")
    calls: list[str] = []

    class _ProtectedPackageGateway:
        def stage_editable_copy(self, source_path: Path, output_path: Path):
            calls.append("stage")
            shutil.copy2(source_path, output_path)
            return WordPackageProtectionState(was_password_protected=True)

        def restore_password_protection(self, editable_path: Path, state) -> None:
            assert editable_path.is_file()
            assert state.was_password_protected is True
            calls.append("restore")

    WordDocumentGateway(
        protected_package_gateway=_ProtectedPackageGateway(),
    ).write_section2_fields(path, {"lab": "Connector Lab"})

    assert calls == ["stage", "restore"]
    assert _table_values(path)["Lab"] == "Connector Lab"


def _section2_docx(
    path: Path,
    *,
    include_sample_condition: bool = True,
    lab_label: str = "Lab",
) -> Path:
    document = Document()
    labels = [
        lab_label,
        "Assigned Personnel",
        "Received Date",
        "Estimated Completion Date",
    ]
    if include_sample_condition:
        labels.append("Sample Condition")
    table = document.add_table(rows=len(labels), cols=2)
    for index, label in enumerate(labels):
        table.cell(index, 0).text = label
        table.cell(index, 1).text = ""
    document.save(path)
    return path


def _table_values(path: Path) -> dict[str, str]:
    document = Document(path)
    table = document.tables[0]
    return {
        row.cells[0].text.strip(): row.cells[1].text.strip()
        for row in table.rows
    }
