"""Facade for ConnLab Office-related file reading and classification."""

from __future__ import annotations

import mimetypes
from pathlib import Path

from backend.domain.test_requirement import TestRequirementRow
from backend.infrastructure.office.excel_workbook_gateway import ExcelWorkbookGateway
from backend.infrastructure.office.excel_com_readonly_tabular_gateway import (
    ExcelComReadonlyTabularGateway,
    UnsupportedExternalExcelTabularFormatError,
)
from backend.infrastructure.office.excel_tabular_layout import ExcelTabularLayout
from backend.infrastructure.office.models import (
    ExcelTabularReadResult,
    ExcelStructureProbeResult,
    ImportedMailPackage,
    SavedLabVerification,
    OfficeFileClassification,
    OfficeFileKind,
    WordApplicationFormIssue,
    WordDocumentSnapshot,
    WordHeaderCellResult,
    WordSection2WriteResult,
    WordTableLocation,
)
from backend.infrastructure.office.outlook_msg_gateway import OutlookMsgGateway
from backend.shared.office_trace import policy
from backend.infrastructure.office.application_form_word_session import (
    ApplicationFormWordSession,
)
from backend.infrastructure.office.application_form_word_gateway import (
    application_form_requires_com,
)
from backend.infrastructure.office.word_document_gateway import WordDocumentGateway
from backend.infrastructure.office.office_lifecycle import (
    ExcelWorkbookHandle,
    OfficeLifecycleManager,
)


class OfficeFacade:
    """Single entry point for Office infrastructure operations."""

    def __init__(
        self,
        *,
        word_gateway: WordDocumentGateway | None = None,
        outlook_gateway: OutlookMsgGateway | None = None,
        excel_gateway: ExcelWorkbookGateway | None = None,
        lifecycle: OfficeLifecycleManager | None = None,
        legacy_excel_gateway: ExcelComReadonlyTabularGateway | None = None,
    ) -> None:
        """Create the facade with optional gateway overrides for tests."""
        self._word_gateway = word_gateway or WordDocumentGateway()
        self._outlook_gateway = outlook_gateway or OutlookMsgGateway()
        self._excel_gateway = excel_gateway or ExcelWorkbookGateway()
        self._lifecycle = lifecycle or OfficeLifecycleManager()
        self._legacy_excel_gateway = legacy_excel_gateway or ExcelComReadonlyTabularGateway(
            self._lifecycle
        )

    def classify_file(self, source_path: Path) -> OfficeFileClassification:
        """Classify an office-related file by extension and size."""
        path = Path(source_path)
        if not path.is_file():
            raise FileNotFoundError(f"Office source file does not exist: {path}")

        extension = path.suffix.lower().lstrip(".")
        kind = _kind_from_extension(extension)
        mime_type = mimetypes.guess_type(path.name)[0] or _fallback_mime_type(kind)
        return OfficeFileClassification(
            original_name=path.name,
            extension=extension,
            kind=kind,
            mime_type=mime_type,
            size_bytes=path.stat().st_size,
            supported=kind is not OfficeFileKind.UNKNOWN,
        )

    def read_word_document(self, source_path: Path) -> WordDocumentSnapshot:
        """Read a Word document through the configured gateway."""
        return self._word_gateway.read_word_document(source_path)

    def read_word_table_locations(self, source_path: Path) -> tuple[WordTableLocation, ...]:
        """Read Word table location metadata through the configured gateway."""
        return self._word_gateway.read_table_locations(source_path)

    def export_word_preview_pdf(self, source_path: Path, output_pdf_path: Path) -> Path:
        """Export one Word document as a PDF preview through the configured gateway."""
        return self._word_gateway.export_preview_pdf(source_path, output_pdf_path)

    def convert_legacy_doc_to_docx(self, source_path: Path, output_path: Path) -> Path:
        """Convert one legacy `.doc` source into a caller-owned temporary `.docx`."""
        return self._word_gateway.convert_legacy_doc_to_docx(source_path, output_path)

    def read_word_header_table_cell(
        self,
        source_path: Path,
        row: int,
        column: int,
    ) -> WordHeaderCellResult:
        """Read one Word header table cell through the configured gateway."""
        return self._word_gateway.read_header_table_cell(source_path, row, column)

    def write_word_section2_fields(
        self,
        source_path: Path,
        fields: dict[str, str],
    ) -> WordSection2WriteResult:
        """Write Section 2 fields through the configured Word gateway."""
        return self._word_gateway.write_section2_fields(source_path, fields)

    def write_word_application_form_fields(
        self,
        source_path: Path,
        fields: dict[str, str],
    ) -> WordSection2WriteResult:
        """Write known application fields through the configured Word gateway."""
        return self._word_gateway.write_application_form_fields(source_path, fields)

    def verify_saved_lab_fields(self, path: Path, expected: dict[str, str]) -> SavedLabVerification:
        """Verify the saved Application Form before it is published."""
        return self._word_gateway.verify_saved_lab_fields(path, expected)

    def read_application_form_values(self, path: Path, keys: set[str]) -> dict[str, str]:
        return self._word_gateway.read_application_form_values(path, keys)

    def read_application_form_table_values(self, path: Path, *, reopen=False):
        return self._word_gateway.read_application_form_table_values(path, reopen=reopen)

    def application_form_embedded_assets(self, path: Path) -> tuple[tuple[str, str], ...]:
        return self._word_gateway.application_form_embedded_assets(path)

    def write_word_application_form_fields_with_owned_session(
        self,
        source_path: Path,
        fields: dict[str, str],
        *,
        sample_rows: tuple[dict[str, str], ...] | None = None,
        skip_issues: tuple[WordApplicationFormIssue, ...] = (),
        test_requirement_rows: tuple[TestRequirementRow, ...] | None = None,
        table_fields: dict[str, str] | None = None,
    ) -> WordSection2WriteResult:
        """Write Application Form fields with a ConnLab-owned hidden Word session."""
        options = {"sample_rows": sample_rows} if sample_rows is not None else {}
        if skip_issues:
            options["skip_issues"] = skip_issues
        if test_requirement_rows is not None:
            options["test_requirement_rows"] = test_requirement_rows
        if table_fields:
            options["table_fields"] = table_fields
        # Diagnostic A8 lets the same writer own the session so its existing
        # close/quit block runs before package post-processing.
        diagnostic_quit = policy("diagnostic_run_id") and policy("word_lifecycle_policy") == "quit_before_header"
        if diagnostic_quit or not application_form_requires_com(Path(source_path)):
            return self._word_gateway.write_application_form_fields(source_path, fields, **options)
        with ApplicationFormWordSession() as word_session:
            return self._word_gateway.write_application_form_fields(
                source_path,
                fields,
                application_form_word_session=word_session,
                **options,
            )

    def import_outlook_msg(
        self,
        source_path: Path,
        target_dir: Path,
        *,
        original_name: str | None = None,
    ) -> ImportedMailPackage:
        """Import an Outlook `.msg` file through the configured gateway."""
        return self._outlook_gateway.import_outlook_msg(
            source_path,
            target_dir,
            original_name=original_name,
        )

    def read_excel_workbook(self, source_path: Path) -> object:
        """Read an Excel workbook through the configured gateway."""
        return self._excel_gateway.read_workbook(source_path)

    def probe_excel_structure(
        self,
        source_path: Path,
        *,
        expected_headers: tuple[str, ...],
        expected_date_headers: tuple[str, ...] = (),
        expected_sheet_names: tuple[str, ...] = (),
        expected_sheet_name_patterns: tuple[str, ...] = (),
        layout: ExcelTabularLayout | None = None,
    ) -> ExcelStructureProbeResult:
        """Probe workbook sheets and headers through the Excel gateway."""
        return self._tabular_gateway(Path(source_path)).probe_structure(
            source_path,
            expected_headers=expected_headers,
            expected_date_headers=expected_date_headers,
            expected_sheet_names=expected_sheet_names,
            expected_sheet_name_patterns=expected_sheet_name_patterns,
            layout=layout,
        )

    def read_excel_tabular_rows(
        self,
        source_path: Path,
        *,
        expected_headers: tuple[str, ...],
        expected_sheet_names: tuple[str, ...] = (),
        expected_sheet_name_patterns: tuple[str, ...] = (),
        layout: ExcelTabularLayout | None = None,
        prefer_offline: bool = False,
    ) -> ExcelTabularReadResult:
        """Read rows; saved-value catalogs may opt into offline-first legacy reading."""
        return self._tabular_gateway(Path(source_path)).read_tabular_rows(
            source_path,
            expected_headers=expected_headers,
            expected_sheet_names=expected_sheet_names,
            expected_sheet_name_patterns=expected_sheet_name_patterns,
            layout=layout,
            **(
                {"prefer_offline": True}
                if prefer_offline and Path(source_path).suffix.lower() == ".xls"
                else {}
            ),
        )

    def open_excel_workbook(
        self,
        source_path: Path,
        *,
        modify_password: str | None = None,
        read_only: bool = False,
    ) -> ExcelWorkbookHandle:
        """Open an Excel workbook through the Office lifecycle boundary."""
        return self._lifecycle.open_excel_workbook(
            Path(source_path),
            modify_password=modify_password,
            read_only=read_only,
        )

    def _tabular_gateway(self, source_path: Path) -> object:
        suffix = source_path.suffix.lower()
        if suffix == ".xlsx":
            return self._excel_gateway
        if suffix == ".xls":
            return self._legacy_excel_gateway
        raise UnsupportedExternalExcelTabularFormatError(
            f"Expected an Excel file (.xlsx or .xls): {source_path}"
        )


def _kind_from_extension(extension: str) -> OfficeFileKind:
    """Map a file extension to a coarse Office file kind."""
    if extension == "docx":
        return OfficeFileKind.DOCX
    if extension == "doc":
        return OfficeFileKind.DOC
    if extension == "xlsx":
        return OfficeFileKind.XLSX
    if extension == "xls":
        return OfficeFileKind.XLS
    if extension == "pdf":
        return OfficeFileKind.PDF
    if extension == "msg":
        return OfficeFileKind.OUTLOOK_MSG
    if extension in {"jpg", "jpeg", "png", "gif", "bmp", "tif", "tiff"}:
        return OfficeFileKind.IMAGE
    return OfficeFileKind.UNKNOWN


def _fallback_mime_type(kind: OfficeFileKind) -> str:
    """Return a stable fallback MIME type for known Office file kinds."""
    fallback = {
        OfficeFileKind.DOCX: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        OfficeFileKind.DOC: "application/msword",
        OfficeFileKind.XLSX: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        OfficeFileKind.XLS: "application/vnd.ms-excel",
        OfficeFileKind.PDF: "application/pdf",
        OfficeFileKind.IMAGE: "image/*",
        OfficeFileKind.OUTLOOK_MSG: "application/vnd.ms-outlook",
        OfficeFileKind.UNKNOWN: "application/octet-stream",
    }
    return fallback[kind]
