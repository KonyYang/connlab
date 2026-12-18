from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from openpyxl import Workbook

from backend.application.ltr_workbook_basic_information_sync_service import (
    CommitLtrWorkbookBasicInformationSyncCommand,
    LtrWorkbookBasicInformationSyncError,
    LtrWorkbookBasicInformationSyncService,
    OpenLtrWorkbookBasicInformationReadonlyCommand,
    PreviewLtrWorkbookBasicInformationSyncCommand,
)
from backend.application.project_basic_information_output import (
    BasicInformationPreviewSnapshot,
    ConfirmedBasicInformationSnapshot,
)
from backend.domain import LtrRecord, LtrStatus
from backend.infrastructure.office import (
    LtrWorkbookExistingRow,
    LtrWorkbookRowPointer,
    LtrWorkbookTransactionConfig,
    LtrWorkbookTransactionGateway,
)


def test_preview_builds_row_from_confirmed_basic_information_and_existing_workbook_row() -> None:
    service, session = _service()

    preview = service.preview(
        PreviewLtrWorkbookBasicInformationSyncCommand(project_id="P1")
    )

    assert preview.ltr_number == "DL-2026-05-011"
    assert preview.target_sheet == "2026"
    assert preview.target_row == 3
    assert preview.row_data.dl_number == "DL-2026-05-011"
    assert preview.row_data.project_type == "NPD"
    assert preview.row_data.description_pn == "Coolpower HDF:PN-001"
    assert preview.row_data.test_item == "Product qualification test"
    assert preview.row_data.test_type == "Partial Qualification"
    assert preview.row_data.requested_by == "MP Cao"
    assert preview.row_data.location == "Dongguan"
    assert preview.row_data.project_leader == "Even Yang"
    assert preview.row_data.sub_contract == "No"
    assert [value.field_name for value in preview.comparison_values] == [
        "project_type",
        "description_pn",
        "test_item",
        "test_type_in_sheet",
        "requested_by",
        "location",
        "project_leader",
        "test_result",
        "failed_item",
        "sample_deposition",
        "sub_contract",
        "test_fee",
        "remarks_po",
    ]
    comparison_by_field = {
        value.field_name: value for value in preview.comparison_values
    }
    assert comparison_by_field["project_type"].label == "Project Type"
    assert comparison_by_field["project_type"].current_value == "NPD"
    assert comparison_by_field["project_type"].pending_value == "NPD"
    assert comparison_by_field["project_type"].changed is False
    assert comparison_by_field["description_pn"].label == "Description P/N"
    assert comparison_by_field["description_pn"].current_value == "Old P/N"
    assert comparison_by_field["description_pn"].pending_value == "Coolpower HDF:PN-001"
    assert comparison_by_field["description_pn"].changed is True
    assert comparison_by_field["test_item"].label == "Test Item"
    assert comparison_by_field["test_item"].current_value == "Old testing"
    assert comparison_by_field["test_item"].pending_value == "Product qualification test"
    assert comparison_by_field["test_result"].label == "Test Result"
    assert comparison_by_field["test_result"].current_value == "In progress"
    assert comparison_by_field["test_result"].pending_value is None
    assert comparison_by_field["test_fee"].current_value == "1200"
    assert comparison_by_field["test_fee"].pending_value is None
    assert comparison_by_field["location"].current_value == "Suzhou"
    assert comparison_by_field["location"].pending_value == "Dongguan"
    assert session.appended == []


def test_preview_locates_exact_ltr_by_dl_column_then_reads_target_row_only() -> None:
    service, session = _service()

    preview = service.preview(
        PreviewLtrWorkbookBasicInformationSyncCommand(project_id="P1")
    )

    assert preview.status == "ready"
    assert preview.target_row == 3
    assert session.read_ltr_number_cells_calls == ["2026"]
    assert session.read_registration_row_calls == [("2026", 3)]
    assert session.read_annual_sheet_calls == []
    assert session.find_calls == []


def test_preview_rescans_exact_dl_on_every_request() -> None:
    service, session = _service()

    first_preview = service.preview(
        PreviewLtrWorkbookBasicInformationSyncCommand(project_id="P1")
    )
    second_preview = service.preview(
        PreviewLtrWorkbookBasicInformationSyncCommand(project_id="P1")
    )

    assert first_preview.status == "ready"
    assert second_preview.status == "ready"
    assert session.read_ltr_number_cells_calls == ["2026", "2026"]
    assert session.read_ltr_number_cell_calls == []
    assert session.read_registration_row_calls == [("2026", 3), ("2026", 3)]
    assert session.read_annual_sheet_calls == []


def test_readonly_open_locates_row_without_building_full_preview() -> None:
    readonly_open = _FakeReadonlyOpenGateway()
    service, session, transaction = _service(
        return_gateway=True,
        readonly_open_gateway=readonly_open,
    )

    result = service.open_readonly_at_ltr(
        OpenLtrWorkbookBasicInformationReadonlyCommand(project_id="P1")
    )

    assert result.selected_cell == "2026!D3"
    assert transaction.read_only_open_count == 1
    assert readonly_open.calls == [(Path("LTR_number.xls"), "2026", 3, 4)]
    assert session.read_ltr_number_cells_calls == ["2026"]
    assert session.read_registration_row_calls == []
    assert session.read_annual_sheet_calls == []


def test_preview_uses_sheet_test_type_without_application_form_fallback() -> None:
    service, _ = _service(
        basic_information=_basic_information(
            {
                "test_type": "Product/Process Qualification",
                "test_type_in_sheet": "Reliability",
            }
        )
    )

    preview = service.preview(
        PreviewLtrWorkbookBasicInformationSyncCommand(project_id="P1")
    )

    assert preview.status == "ready"
    assert preview.row_data is not None
    assert preview.row_data.test_type == "Reliability"


def test_preview_blocks_when_sheet_test_type_is_missing_even_if_application_type_exists() -> None:
    service, _ = _service(
        basic_information=_basic_information(
            {
                "test_type": "Product/Process Qualification",
                "test_type_in_sheet": "",
            }
        )
    )

    preview = service.preview(
        PreviewLtrWorkbookBasicInformationSyncCommand(project_id="P1")
    )

    assert preview.status == "blocked"
    assert preview.blockers == (
        "Test Type in sheet is required in confirmed Basic Information.",
    )


def test_preview_blocks_when_description_pn_is_missing_even_if_product_description_exists() -> None:
    service, _ = _service(
        basic_information=_basic_information(
            {
                "description_pn": "",
                "product_description": "Product Description must not be used",
            }
        )
    )

    preview = service.preview(
        PreviewLtrWorkbookBasicInformationSyncCommand(project_id="P1")
    )

    assert preview.status == "blocked"
    assert preview.blockers == (
        "Description P/N is required in confirmed Basic Information.",
    )


def test_preview_blocks_when_test_item_is_missing_without_requested_testing_fallback() -> None:
    service, _ = _service(
        basic_information=_basic_information(
            {
                "test_item": "",
                "tests_to_be_performed": "Requested testing must not fill LTR Test Item",
            }
        )
    )

    preview = service.preview(
        PreviewLtrWorkbookBasicInformationSyncCommand(project_id="P1")
    )

    assert preview.status == "blocked"
    assert preview.blockers == (
        "Test Item is required in confirmed Basic Information.",
    )


def test_preview_uses_initial_basic_information_without_confirmed_context() -> None:
    draft = BasicInformationPreviewSnapshot(
        project_id="P1",
        version=None,
        values=_basic_information().values,
        source_signature_hash=None,
    )
    service, _ = _service(basic_information=None, preview_basic_information=draft)

    preview = service.preview(PreviewLtrWorkbookBasicInformationSyncCommand(project_id="P1"))

    assert preview.status == "ready"
    assert preview.row_data is not None
    assert preview.row_data.description_pn == "Coolpower HDF:PN-001"
    assert preview.confirmed_basic_information_version is None
    assert preview.confirmed_basic_information_source_signature_hash is None
    assert any(value.changed for value in preview.comparison_values)


def test_preview_blocks_without_any_basic_information() -> None:
    service, _ = _service(basic_information=None)

    preview = service.preview(PreviewLtrWorkbookBasicInformationSyncCommand(project_id="P1"))

    assert preview.status == "blocked"
    assert preview.blockers == (
        "Basic Information is required before previewing LTR workbook.",
    )
    assert preview.columns == ()
    assert preview.comparison_values == ()


def test_preview_blocks_when_existing_ltr_row_is_missing() -> None:
    service, _ = _service(rows_by_sheet={"2026": []})

    preview = service.preview(PreviewLtrWorkbookBasicInformationSyncCommand(project_id="P1"))

    assert preview.status == "blocked"
    assert preview.blockers == (
        "Registered LTR row not found in workbook: DL-2026-05-011",
    )


def test_preview_requires_exact_ltr_match_not_prefixed_match() -> None:
    service, _ = _service(
        rows_by_sheet={
            "2026": [
                ("May", 2, 2, "DL-2026-05-011A"),
            ]
        }
    )

    preview = service.preview(PreviewLtrWorkbookBasicInformationSyncCommand(project_id="P1"))

    assert preview.status == "blocked"
    assert preview.blockers == (
        "Registered LTR row not found in workbook: DL-2026-05-011",
    )


def test_preview_blocks_duplicate_exact_ltr_rows() -> None:
    service, _ = _service(
        rows_by_sheet={
            "2026": [
                ("May", 2, 2, "DL-2026-05-011"),
                ("May", 3, 3, " DL-2026-05-011\u00a0"),
            ]
        }
    )

    preview = service.preview(PreviewLtrWorkbookBasicInformationSyncCommand(project_id="P1"))

    assert preview.status == "blocked"
    assert preview.blockers == (
        "Duplicate exact LTR rows found in workbook: DL-2026-05-011",
    )


def test_preview_normalizes_comparison_whitespace_without_marking_changed() -> None:
    service, _ = _service(
        rows_by_sheet={
            "2026": [
                (
                    "May",
                    2,
                    2,
                    "\u00a0DL-2026-05-011 ",
                    "NPD",
                    "Coolpower\u00a0HDF:PN-001",
                    "Product   qualification   test",
                    "Partial Qualification",
                    "MP\u00a0Cao",
                    "Dongguan",
                    "Even Yang",
                    None,
                    None,
                    None,
                    "No",
                    None,
                    None,
                ),
            ]
        }
    )

    preview = service.preview(PreviewLtrWorkbookBasicInformationSyncCommand(project_id="P1"))
    comparison_by_field = {
        value.field_name: value for value in preview.comparison_values
    }

    assert preview.status == "ready"
    assert preview.target_row == 2
    assert comparison_by_field["description_pn"].changed is False
    assert comparison_by_field["test_item"].changed is False
    assert comparison_by_field["requested_by"].changed is False


def test_preview_normalizes_integer_numeric_comparison_without_marking_changed() -> None:
    service, _ = _service(
        basic_information=_basic_information({"test_fee": "12531"}),
        rows_by_sheet={
            "2026": [
                (
                    "May",
                    2,
                    2,
                    "DL-2026-05-011",
                    "NPD",
                    "Coolpower HDF:PN-001",
                    "Product qualification test",
                    "Partial Qualification",
                    "MP Cao",
                    "Dongguan",
                    "Even Yang",
                    None,
                    None,
                    None,
                    "No",
                    12531.0,
                    None,
                ),
            ]
        },
    )

    preview = service.preview(PreviewLtrWorkbookBasicInformationSyncCommand(project_id="P1"))
    comparison_by_field = {
        value.field_name: value for value in preview.comparison_values
    }

    assert preview.status == "ready"
    assert comparison_by_field["test_fee"].current_value == 12531.0
    assert comparison_by_field["test_fee"].pending_value == "12531"
    assert comparison_by_field["test_fee"].changed is False


def test_commit_rejects_stale_basic_information_context() -> None:
    service, _ = _service()

    with pytest.raises(LtrWorkbookBasicInformationSyncError, match="Basic Information changed"):
        service.commit(
            CommitLtrWorkbookBasicInformationSyncCommand(
                project_id="P1",
                operator_confirmed=True,
                preview_acknowledged=True,
                expected_confirmed_basic_information_version=99,
                expected_confirmed_basic_information_source_signature_hash="old",
            )
        )


def test_commit_rejects_when_workbook_is_already_up_to_date() -> None:
    service, session = _service(
        rows_by_sheet={
            "2026": [
                (
                    "May",
                    2,
                    2,
                    "DL-2026-05-011",
                    "NPD",
                    "Coolpower HDF:PN-001",
                    "Product qualification test",
                    "Partial Qualification",
                    "MP Cao",
                    "Dongguan",
                    "Even Yang",
                    None,
                    None,
                    None,
                    "No",
                    None,
                    None,
                ),
            ]
        }
    )
    preview = service.preview(
        PreviewLtrWorkbookBasicInformationSyncCommand(project_id="P1")
    )

    with pytest.raises(
        LtrWorkbookBasicInformationSyncError,
        match="LTR workbook is already up to date.",
    ):
        service.commit(
            CommitLtrWorkbookBasicInformationSyncCommand(
                project_id="P1",
                operator_confirmed=True,
                preview_acknowledged=True,
                expected_confirmed_basic_information_version=preview.confirmed_basic_information_version,
                expected_confirmed_basic_information_source_signature_hash=(
                    preview.confirmed_basic_information_source_signature_hash
                ),
            )
        )

    assert all(value.changed is False for value in preview.comparison_values)
    assert session.replaced == []
    assert session.saved is False


def test_commit_writes_existing_row_only() -> None:
    service, session = _service()
    preview = service.preview(
        PreviewLtrWorkbookBasicInformationSyncCommand(project_id="P1")
    )

    result = service.commit(
        CommitLtrWorkbookBasicInformationSyncCommand(
            project_id="P1",
            operator_confirmed=True,
            preview_acknowledged=True,
            expected_confirmed_basic_information_version=preview.confirmed_basic_information_version,
            expected_confirmed_basic_information_source_signature_hash=(
                preview.confirmed_basic_information_source_signature_hash
            ),
        )
    )

    assert result.row_number == 3
    assert result.sheet_name == "2026"
    assert session.replaced[0].row_number == 3
    assert session.replaced[0].dl_number == "DL-2026-05-011"
    assert session.appended == []
    assert session.saved is True


def test_preview_uses_read_only_transaction_without_saving() -> None:
    service, session, transaction = _service(return_gateway=True)

    preview = service.preview(
        PreviewLtrWorkbookBasicInformationSyncCommand(project_id="P1")
    )

    assert preview.status == "ready"
    assert transaction.read_only_open_count == 1
    assert transaction.write_open_count == 0
    assert session.saved is False


def test_preview_reads_latest_saved_xlsx_without_starting_excel(tmp_path: Path) -> None:
    workbook_path = tmp_path / "LTR.xlsx"
    workbook = Workbook()
    annual_sheet = workbook.active
    annual_sheet.title = "2026"
    annual_sheet["D2"] = "DL-2026-05-011A"
    annual_sheet["D9"] = " DL-2026-05-011\u00a0"
    annual_sheet["P9"] = 1200.25
    other_year = workbook.create_sheet("2025")
    other_year["D9"] = "DL-2026-05-011"
    workbook.save(workbook_path)
    saved_bytes = workbook_path.read_bytes()

    class NoExcel:
        def open_excel_workbook(self, *args, **kwargs):
            pytest.fail("A plain XLSX comparison should not start Excel.")

    service = LtrWorkbookBasicInformationSyncService(
        ltr_store=_LtrStore(),
        basic_information_reader=_BasicInformationReader(_basic_information()),
        transaction_gateway=LtrWorkbookTransactionGateway(
            NoExcel(), LtrWorkbookTransactionConfig(path=workbook_path)
        ),
    )
    command = PreviewLtrWorkbookBasicInformationSyncCommand(project_id="P1")

    preview = service.preview(command)

    assert preview.status == "ready"
    assert (preview.target_sheet, preview.target_row) == ("2026", 9)
    assert {item.field_name: item.current_value for item in preview.comparison_values}[
        "test_fee"
    ] == 1200.25
    assert workbook_path.read_bytes() == saved_bytes

    annual_sheet["P9"] = 1500
    workbook.save(workbook_path)
    refreshed = service.preview(command)
    assert {item.field_name: item.current_value for item in refreshed.comparison_values}[
        "test_fee"
    ] == 1500

    annual_sheet["D12"] = "DL-2026-05-011"
    workbook.save(workbook_path)
    blocked = service.preview(command)
    assert blocked.status == "blocked"
    assert "Duplicate exact LTR rows" in blocked.blockers[0]


def _service(
    *,
    basic_information: ConfirmedBasicInformationSnapshot | None | object = "__default__",
    preview_basic_information: BasicInformationPreviewSnapshot | None = None,
    rows_by_sheet: dict[str, list[tuple[object, ...]]] | None = None,
    return_gateway: bool = False,
    readonly_open_gateway=None,
):
    session = _FakeWorkbookSession(
        rows_by_sheet
        if rows_by_sheet is not None
        else {
            "2026": [
                ("May", 1, 1, "DL-2026-05-001"),
                (
                    "May",
                    2,
                    2,
                    "DL-2026-05-011",
                    "NPD",
                    "Old P/N",
                    "Old testing",
                    "Old type",
                    "Old requester",
                    "Suzhou",
                    "Old leader",
                    "In progress",
                    "Old failed item",
                    "Old sample deposition",
                    "Yes",
                    "1200",
                    "Old PO",
                ),
            ]
        }
    )
    snapshot = _basic_information() if basic_information == "__default__" else basic_information
    transaction_gateway = _FakeTransactionGateway(session)
    service = LtrWorkbookBasicInformationSyncService(
        ltr_store=_LtrStore(),
        basic_information_reader=_BasicInformationReader(
            snapshot,
            preview_snapshot=preview_basic_information,
        ),
        transaction_gateway=transaction_gateway,
        readonly_open_gateway=readonly_open_gateway,
    )
    if return_gateway:
        return service, session, transaction_gateway
    return service, session


class _BasicInformationReader:
    def __init__(
        self,
        snapshot: ConfirmedBasicInformationSnapshot | None,
        *,
        preview_snapshot: BasicInformationPreviewSnapshot | None = None,
    ) -> None:
        self.snapshot = snapshot
        self.preview_snapshot = preview_snapshot

    def get_latest_confirmed(self, project_id: str):
        return self.snapshot if project_id == "P1" else None

    def get_preview_snapshot(self, project_id: str):
        if project_id != "P1":
            return None
        if self.snapshot is not None:
            return BasicInformationPreviewSnapshot(
                project_id=self.snapshot.project_id,
                version=self.snapshot.version,
                values=dict(self.snapshot.values),
                source_signature_hash=self.snapshot.source_signature_hash,
            )
        return self.preview_snapshot


class _LtrStore:
    def list_by_project(self, project_id: str):
        if project_id != "P1":
            return []
        return [
            LtrRecord(
                ltr_id="L1",
                project_id="P1",
                ltr_number="DL-2026-05-011",
                status=LtrStatus.REGISTERED,
                registered_on=date(2026, 5, 1),
            )
        ]


class _FakeTransactionGateway:
    def __init__(self, session: "_FakeWorkbookSession") -> None:
        self.session = session
        self.read_only_open_count = 0
        self.write_open_count = 0

    def open_transaction(self):
        self.write_open_count += 1
        return _FakeTransaction(self.session, save_on_exit=False)

    def open_read_only_transaction(self):
        self.read_only_open_count += 1
        return _FakeTransaction(self.session, save_on_exit=False)

    def run_basic_information_preview(self, sheet_name, operation):
        with self.open_read_only_transaction() as context:
            return operation(context)

    def run_short_transaction(self, operation):
        context = _context(self.session)
        result = operation(context)
        self.session.saved = True
        return result


class _FakeTransaction:
    def __init__(self, session: "_FakeWorkbookSession", *, save_on_exit: bool) -> None:
        self.session = session
        self.save_on_exit = save_on_exit

    def __enter__(self):
        return _context(self.session)

    def __exit__(self, exc_type, exc, traceback):
        if self.save_on_exit and exc_type is None:
            self.session.saved = True


def _context(session: "_FakeWorkbookSession"):
    return SimpleNamespace(
        session=session,
        workbook_path=Path("LTR_number.xls"),
        backup_path=Path("backups/LTR_number.xls"),
    )


class _FakeWorkbookSession:
    def __init__(self, rows_by_sheet: dict[str, list[tuple[object, ...]]]) -> None:
        self.rows_by_sheet = rows_by_sheet
        self.find_calls: list[tuple[str, tuple[str, ...] | None]] = []
        self.read_annual_sheet_calls: list[str] = []
        self.read_ltr_number_cells_calls: list[str] = []
        self.read_ltr_number_cell_calls: list[tuple[str, int]] = []
        self.read_registration_row_calls: list[tuple[str, int]] = []
        self.replaced: list[LtrWorkbookRowPointer] = []
        self.appended: list[LtrWorkbookRowPointer] = []
        self.saved = False

    def list_sheets(self):
        return list(self.rows_by_sheet)

    def read_annual_sheet(self, sheet_name):
        self.read_annual_sheet_calls.append(sheet_name)
        return tuple(self.rows_by_sheet[sheet_name])

    def read_ltr_number_cells(self, sheet_name):
        self.read_ltr_number_cells_calls.append(sheet_name)
        return tuple(
            (index, row[3] if len(row) >= 4 else None)
            for index, row in enumerate(self.rows_by_sheet[sheet_name], start=2)
        )

    def read_ltr_number_cell(self, sheet_name, row_number):
        self.read_ltr_number_cell_calls.append((sheet_name, row_number))
        row_index = row_number - 2
        if row_index < 0 or row_index >= len(self.rows_by_sheet[sheet_name]):
            return None
        row = self.rows_by_sheet[sheet_name][row_index]
        return row[3] if len(row) >= 4 else None

    def read_registration_row(self, sheet_name, row_number):
        self.read_registration_row_calls.append((sheet_name, row_number))
        return self.rows_by_sheet[sheet_name][row_number - 2]

    def find_ltr_number(self, ltr_number: str, sheet_names=None):
        normalized_sheets = tuple(sheet_names) if sheet_names is not None else None
        self.find_calls.append((ltr_number, normalized_sheets))
        for sheet in sheet_names or tuple(self.rows_by_sheet):
            for index, row in enumerate(self.rows_by_sheet[sheet], start=2):
                if len(row) >= 4 and str(row[3]).upper() == ltr_number.upper():
                    return LtrWorkbookExistingRow(sheet, index, str(row[3]).upper(), row)
        return None

    def write_registration_row(self, sheet_name, row_number, row_data):
        pointer = LtrWorkbookRowPointer(sheet_name, row_number, row_data.dl_number)
        self.replaced.append(pointer)
        return pointer

    def append_registration_row(self, sheet_name, row_data):
        pointer = LtrWorkbookRowPointer(sheet_name, 999, row_data.dl_number)
        self.appended.append(pointer)
        return pointer


class _FakeReadonlyOpenGateway:
    def __init__(self) -> None:
        self.calls: list[tuple[Path, str, int, int]] = []

    def open_at_cell(self, *, workbook_path, sheet_name, row_number, column_number):
        self.calls.append((workbook_path, sheet_name, row_number, column_number))
        return f"{sheet_name}!D{row_number}"


def _basic_information(
    value_overrides: dict[str, str] | None = None,
) -> ConfirmedBasicInformationSnapshot:
    values = {
        "dl_number": "DL-2026-05-011",
        "project_type": "New Product Development",
        "product_description": "Coolpower HDF 3.40mm pin",
        "description_pn": "Coolpower HDF:PN-001",
        "test_item": "Product qualification test",
        "tests_to_be_performed": "Qualification Testing",
        "test_type": "Application Type",
        "test_type_in_sheet": "Partial Qualification",
        "requested_by": "MP Cao",
        "location": "Dongguan",
        "project_leader": "Even Yang",
        "sub_contract": "No",
    }
    if value_overrides:
        values.update(value_overrides)
    return ConfirmedBasicInformationSnapshot(
        project_id="P1",
        version=7,
        values=values,
        source_signature='{"basic":"info"}',
        confirmed_at="2026-06-20T00:00:00+00:00",
        confirmed_by="tester",
    )
