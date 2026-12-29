"""Microsoft Word adapter for deriving E-4515 customer-report drafts."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import gc
from hashlib import sha256
import logging
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
from typing import Callable, Iterable, TypeVar
from uuid import uuid4
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from docx import Document
from docx.enum.text import WD_COLOR_INDEX
from docx.text.run import Run
from docx.opc.exceptions import PackageNotFoundError
from docx.oxml.ns import qn
from docx.table import Table
from lxml import etree
from backend.application.test_report_template_resource import discover_test_report_template, TestReportTemplateResourceError
from backend.application.customer_report_projection_service import CustomerReportReadError
from backend.domain.report_revision import split_revision
from backend.infrastructure.files.project_folder_required_forms_gateway import _move_without_replace

from backend.infrastructure.office.office_lifecycle import OfficeAutomationUnavailable
from backend.infrastructure.office.office_protected_document_gateway import (
    OfficeProtectedDocumentError,
    ProtectedWordPackageGateway,
)
from backend.infrastructure.office.report_authoring.word_headers import (
    _header_parts, _xml, header_literal_groups, replace_header_literal,
)
from backend.infrastructure.office.report_authoring.word_copy import NS
from backend.infrastructure.office.report_authoring.sample_mapping import sample_roles, table_title, ROLE_TITLE
from backend.shared.office_document_password import OFFICE_DOCUMENT_PASSWORD


_INTERNAL_REPORT_LABEL = "LABORATORY TEST REPORT"
_CUSTOMER_REPORT_LABEL = "CUSTOMER TEST REPORT"
_REVISION_NOTE = "Note: Each new revision replaces/supersedes all previous revisions."
_CONTINUATION_REPORT_PREFIX = "Report No. "
_REPORT_NUMBER_PLACEHOLDER = re.compile(r"(?<![\w-])(?:WW-XXXX-YY-ZZZ|XX-YY-ZZZ)(?:-CR)?(?![\w-])", re.I)
_UNFILLED_REPORT_NUMBER = re.compile(r"(?:WW-XXXX-YY-ZZZ|XX-YY-ZZZ)", re.I)
_END_MARKER = "*** End of Report ***"
_ACCEPTANCE_TEXT = (
    "Unless otherwise specified, assessment of conformity to requirements is based on "
    "simple acceptance."
)
_SAMPLE_SCOPE_TEXT = "The results of testing only apply to the sample"
_KEEP_WITH_NEXT_CUSTOMER_HEADINGS = {
    "TEST DESCRIPTION",
    "TEST METHODS/REQUIREMENTS",
    "TEST RESULTS",
}
_CUSTOMER_HEADINGS = (
    "PURPOSE",
    "CONCLUSIONS",
    "SAMPLE DESCRIPTION",
    "TEST DESCRIPTION",
    "TEST METHODS/REQUIREMENTS",
    "TEST RESULTS",
    "REVISION RECORD",
)
_SOURCE_HEADINGS = (*_CUSTOMER_HEADINGS[:-1], "EQUIPMENTS", "REVISION RECORD")
_HEADING_ALIASES = {
    "EQUIPMENTS": ("EQUIPMENT", "TEST EQUIPMENT", "TEST EQUIPMENTS"),
    "TEST DESCRIPTION": ("TEST SEQUENCES",),
}
_REVIEW_TITLE = "Draft review required before use"
_LEGACY_SAMPLE_NUMBER = re.compile(r"\d+#")
_LEGACY_MANUFACTURER_MARKER = re.compile(r"\bMFG\*", re.IGNORECASE)


def _heading_label(text: str, number: int) -> str:
    return re.sub(rf"^{number}\s*\.\s*", "", _clean_text(text))


def _one_typo(left: str, right: str) -> bool:
    """One letter added, lost, replaced, or transposed with its neighbor."""
    if abs(len(left) - len(right)) > 1:
        return False
    if len(left) > len(right):
        left, right = right, left
    i = next((i for i, char in enumerate(left) if char != right[i]), len(left))
    if len(left) != len(right):
        return left[i:] == right[i + 1:]
    return (left[i + 1:] == right[i + 1:]
            or (left[i:i + 2] == right[i:i + 2][::-1] and left[i + 2:] == right[i + 2:]))


def _matches_heading(text: str, number: int, heading: str) -> bool:
    label = _heading_label(text, number).casefold()
    return any(_one_typo(label, name.casefold()) for name in (heading, *_HEADING_ALIASES.get(heading, ())))


@dataclass(frozen=True)
class _HeadingDifference:
    number: int
    actual: str
    expected: str
    authority: str

    def message(self) -> str:
        return (f'Section {self.number}: confirm the heading "{self.actual}". '
                f'{self.authority}: "{self.expected}".')


def _template_headings(path: Path) -> dict[int, str]:
    result = {}
    for paragraph in Document(path).element.body.xpath(".//w:p[not(ancestor::w:tbl or ancestor::w:del or ancestor::w:moveFrom)]"):
        text = "".join(paragraph.xpath(".//w:t[not(ancestor::w:del or ancestor::w:moveFrom)]/text()"))
        for number, name in enumerate(_SOURCE_HEADINGS, 1):
            if _matches_heading(text, number, name):
                result.setdefault(number, _heading_label(text, number))
                break
    return result


def _heading_differences(actual, customer, internal) -> list[_HeadingDifference]:
    differences = []
    for number, raw in actual.items():
        if number != 7 and number in customer:
            expected, authority = customer[number], "Customer template (E-4515)"
        elif number in internal:
            expected, authority = internal[number], "Internal template (E-3707_H)"
        else:
            expected = _SOURCE_HEADINGS[number - 1]
            authority = "Usual heading (template wording unavailable)"
        label = _heading_label(raw, number)
        if label.casefold() != expected.casefold():
            differences.append(_HeadingDifference(number, label, expected, authority))
    return differences


_SOURCE_SHA256_PROPERTY = "ConnLabSourceReportSHA256"
_CUSTOM_PROPERTY_NS = (
    "http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"
)
_VALUE_TYPE_NS = (
    "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"
)
_PACKAGE_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_CONTENT_TYPE_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
_CUSTOM_REL_TYPE = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
    "custom-properties"
)
_CUSTOM_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.custom-properties+xml"
)


def _phrase(value: str) -> str:
    """A Word soft break may occur within a word or between words in the same paragraph."""
    return r"\s+".join(r"\n*".join(map(re.escape, word)) for word in value.split())


_INTERNAL_DISCLOSURE_PATTERNS = (
    re.compile(r"^\s*[#*]\s*[.:]", flags=re.IGNORECASE),
    re.compile(_phrase("performed and results reported under"), re.I),
    re.compile(r"\b" + _phrase("given in Appendix") + r"\s+[A-Z]\b", re.I),
    re.compile("^" + _phrase("This Laboratory Test Report shall not be reproduced except in full"), re.I | re.M),
    re.compile("^" + _phrase("The contents are guaranteed to be originals (not modified)"), re.I | re.M),
)
_PRIVATE_NOTE = re.compile(
    r"\b" + _phrase("internal") + r"[-\s]+(?:" + _phrase("use") + r"[-\s]+)?" + _phrase("only")
    + r"\b|" + _phrase("仅供内部") + "|" + _phrase("内部资料"), re.I,
)
_NON_PRODUCT_SAMPLE_PATTERN = re.compile(
    r"\b(?:PCBA?s?|BUS[\s_-]*BARs?|(?:TEST\s+)?FIXTUREs?|ADAPTERs?)\b",
    flags=re.IGNORECASE,
)
_COPPER_MATERIAL_PATTERN = re.compile(
    r"\b(?:copper|brass|bronze)\b|\bC\d{3,}[A-Z0-9/\-]*\b"
    r"|\bCu(?:Sn|Ni|Zn|Be|Cr|Fe|Mg|Co|Zr|Ag|Te)[A-Z0-9/\-]*\b",
    flags=re.IGNORECASE,
)
_MATERIAL_PLACEHOLDERS = {
    "", "na", "n/a", "n.a.", "none", "not applicable", "-", "--", "—", "–",
}
_TRANSIENT_WORD_FILE_LOCK_WINERRORS = {32, 33}
_TRANSIENT_WORD_FILE_LOCK_DELAYS_SECONDS = (
    0.05,
    0.1,
    0.2,
    0.4,
    0.8,
    1.0,
    1.0,
    1.0,
)
_T = TypeVar("_T")
_LOGGER = logging.getLogger(__name__)


def _is_transient_word_file_lock(exc: OSError) -> bool:
    return getattr(exc, "winerror", None) in _TRANSIENT_WORD_FILE_LOCK_WINERRORS


@dataclass(frozen=True, slots=True)
class _InternalHeaderValues:
    report_number: str
    report_date: str
    dates_tested: str
    title: str
    prepared_by: str
    approved_by: str


@dataclass(slots=True)
class _NumberedHeadingIndex:
    """Build once with Word Find and retain live ranges through later edits."""

    _matches: dict[tuple[int, str], tuple[object, str]]

    @classmethod
    def from_document(
        cls,
        document,
        headings: Iterable[tuple[int, str]],
    ) -> _NumberedHeadingIndex:
        ordered_headings = tuple(headings)
        matches: dict[tuple[int, str], tuple[object, str]] = {}
        for number, heading in ordered_headings:
            match = _lookup_heading(document, number, heading)
            if match is not None:
                matches[(number, heading)] = match
        return cls(matches)

    def contains(self, number: int) -> bool:
        return (number, _SOURCE_HEADINGS[number - 1]) in self._matches

    def get(self, number: int, heading: str) -> tuple[object, str]:
        try:
            return self._matches[(number, heading)]
        except KeyError:
            raise ValueError(
                "Internal report is missing required content: "
                f"{number}. {heading}"
            ) from None


class CustomerReportDocumentGateway:
    """Create one customer draft without changing its internal-report source."""

    def __init__(
        self,
        *,
        protected_package_gateway=None,
        transient_retry_delay: Callable[[float], None] | None = None,
    ) -> None:
        self._protected_package_gateway = (
            protected_package_gateway or ProtectedWordPackageGateway()
        )
        self._transient_retry_delay = transient_retry_delay or time.sleep

    def generate_customer_report(
        self,
        *,
        source_path: Path,
        template_path: Path,
        output_path: Path,
        progress: Callable[[str], None] | None = None,
        lineage_sha256: str | None = None,
    ) -> Path:
        source = Path(source_path)
        template = Path(template_path)
        output = Path(output_path)
        _validate_paths(source, template, output)
        source_hash = _file_hash(source)
        if lineage_sha256 is not None and not re.fullmatch(r"[a-f0-9]{64}", lineage_sha256):
            raise ValueError("Invalid original internal-report fingerprint.")
        temporary = output.with_name(
            f".customer-report.{uuid4().hex}.tmp{output.suffix}"
        )
        try:
            with _word_generation_paths(source, temporary, source_hash) as (word_source, working):
                self._build_customer_document(word_source, template, working, source_hash, progress, lineage_sha256)
                if working != temporary:
                    self._after_word_file_operation(
                        lambda: shutil.copyfile(working, temporary),
                        operation="stage completed report beside destination", path=working,
                    )
            current_source_hash = self._after_word_file_operation(
                lambda: _file_hash(source),
                operation="verify source fingerprint",
                path=source,
            )
            if current_source_hash != source_hash:
                raise ValueError("The internal report source changed during customer generation.")
            self._after_word_file_operation(
                lambda: _move_without_replace(temporary, output),
                operation="publish generated report",
                path=temporary,
            )
        finally:
            try:
                temporary.unlink(missing_ok=True)
            except OSError as exc:
                if not _is_transient_word_file_lock(exc):
                    raise
                _LOGGER.warning(
                    "Word still holds customer-report working copy during cleanup: file=%s",
                    temporary.name,
                )
        return output

    def _build_customer_document(self, source, template, working, source_hash, progress, lineage_sha256):
        _emit_progress(progress, "preparing_template")
        protection_state = self._protected_package_gateway.stage_editable_copy(template, working)
        customer_titles = _template_headings(working)
        options = {"progress": progress} if progress is not None else {}
        if lineage_sha256 is not None:
            options["reviewed_samples"] = True
        generated = _generate_with_word(source, working, **options)
        notices, observed, report_number = generated or ([], {}, None)
        internal_titles = {}
        if observed and any(n not in customer_titles or n == 7 for n in observed):
            try:
                reference = discover_test_report_template(template.parent)
                with self._protected_package_gateway.readable_copy(reference) as readable:
                    internal_titles = _template_headings(readable)
            except (TestReportTemplateResourceError, OfficeProtectedDocumentError, OSError, BadZipFile, PackageNotFoundError,
                    KeyError, ValueError, SyntaxError) as exc:
                _LOGGER.info("Internal heading reference unavailable: %s", type(exc).__name__)
        differences = _heading_differences(observed, customer_titles, internal_titles)
        _emit_progress(progress, "verifying_output")
        if report_number:
            self._after_word_file_operation(
                lambda: _fill_remaining_header_numbers(working, report_number),
                operation="fill remaining report header numbers", path=working,
            )
        self._after_word_file_operation(
            lambda: _write_source_report_sha256(working, lineage_sha256 or source_hash),
            operation="record source fingerprint", path=working,
        )
        self._after_word_file_operation(
            lambda: _audit_customer_report(working, notices, differences),
            operation="audit generated report", path=working,
        )
        _emit_progress(progress, "protecting_output")
        self._after_word_file_operation(
            lambda: self._protected_package_gateway.restore_password_protection(working, protection_state),
            operation="restore report protection", path=working,
        )

    def _after_word_file_operation(
        self,
        action: Callable[[], _T],
        *,
        operation: str,
        path: Path,
    ) -> _T:
        for attempt, delay_seconds in enumerate(
            _TRANSIENT_WORD_FILE_LOCK_DELAYS_SECONDS,
            start=1,
        ):
            try:
                return action()
            except OSError as exc:
                if not _is_transient_word_file_lock(exc):
                    raise
                _LOGGER.warning(
                    "Waiting for Microsoft Word to release customer-report working copy: "
                    "operation=%s file=%s attempt=%s winerror=%s",
                    operation,
                    path.name,
                    attempt,
                    getattr(exc, "winerror", None),
                )
                self._transient_retry_delay(delay_seconds)
        try:
            return action()
        except OSError as exc:
            if not _is_transient_word_file_lock(exc):
                raise
            raise RuntimeError(
                "Microsoft Word did not release the generated working copy. "
                "Wait a moment and try again."
            ) from exc

    def read_source_report_sha256(self, path: Path) -> str | None:
        """Read the invisible lineage fingerprint embedded in a customer DOCX."""
        report = Path(path)
        try:
            with self._protected_package_gateway.readable_copy(report) as readable:
                with ZipFile(readable) as package:
                    try:
                        content = package.read("docProps/custom.xml")
                    except KeyError:
                        return None
        except OfficeProtectedDocumentError as exc:
            raise CustomerReportReadError(
                "The protected customer report could not be read. Check its password protection "
                "and that the file opens in Word, then reload."
            ) from exc
        except BadZipFile as exc:
            raise CustomerReportReadError(
                "The existing customer report is not a valid .docx package. "
                "Check that the file opens in Word and has the correct format, then reload."
            ) from exc
        except OSError as exc:
            raise CustomerReportReadError(
                "The existing customer report cannot be accessed. Close applications using it "
                "and check file access permissions, then reload."
            ) from exc
        try:
            root = ET.fromstring(content)
        except ET.ParseError as exc:
            raise CustomerReportReadError(
                "The customer report source information could not be read. "
                "Check that the file opens correctly in Word, then reload."
            ) from exc
        for prop in root.findall(f"{{{_CUSTOM_PROPERTY_NS}}}property"):
            if prop.attrib.get("name") != _SOURCE_SHA256_PROPERTY or len(prop) != 1:
                continue
            value = (prop[0].text or "").strip().casefold()
            if re.fullmatch(r"[0-9a-f]{64}", value):
                return value
        return None


def _validate_paths(source: Path, template: Path, output: Path) -> None:
    if source.suffix.lower() != ".docx" or template.suffix.lower() != ".docx":
        raise ValueError("Customer report generation requires .docx source and template files.")
    if not source.is_file():
        raise FileNotFoundError("Internal report source file is missing.")
    if not template.is_file():
        raise FileNotFoundError("E-4515 customer report template file is missing.")
    if source.resolve() == output.resolve() or template.resolve() == output.resolve():
        raise ValueError("Customer report output must not replace its source or template.")
    if not output.parent.is_dir():
        raise FileNotFoundError("Customer report output folder is missing.")
    if output.exists():
        raise FileExistsError("Customer report output already exists and will not be replaced.")


def _word_paths_fit(source: Path, target: Path) -> bool:
    # Reserve space for Word's reference and protected working files in the same folder.
    paths = (source, target, target.with_suffix(".ref.docx"),
             target.with_name(f".connlab-protected-{'0' * 32}.docx"))
    return all(len(str(path.resolve()).encode("utf-16-le")) // 2 < 240 for path in paths)


@contextmanager
def _word_generation_paths(source: Path, sibling: Path, source_hash: str):
    if _word_paths_fit(source, sibling):
        yield source, sibling
        return
    root = Path(tempfile.gettempdir()).resolve()
    if root.anchor.startswith("\\\\") or not _word_paths_fit(
        root / "clcr-xxxxxxxx" / "in.docx", root / "clcr-xxxxxxxx" / "out.docx",
    ):
        raise ValueError(
            "Word needs a short local working folder for this report. "
            f"Set Windows TEMP to a shorter local folder and restart ConnLab. Current TEMP: {root}"
        )
    with tempfile.TemporaryDirectory(prefix="clcr-", dir=root) as directory:
        staged_source = Path(directory) / "in.docx"
        shutil.copyfile(source, staged_source)
        if _file_hash(staged_source) != source_hash:
            raise ValueError("The internal report source changed during customer generation.")
        yield staged_source, Path(directory) / "out.docx"


def _generate_with_word(
    source_path: Path,
    target_path: Path,
    *,
    progress: Callable[[str], None] | None = None,
    reviewed_samples: bool = False,
) -> tuple[list[str], dict[int, str], str]:
    try:
        import pythoncom  # type: ignore[import-not-found]
        import win32com.client  # type: ignore[import-not-found]
    except ImportError as exc:  # pragma: no cover - depends on Windows host
        raise OfficeAutomationUnavailable(
            "Customer report generation requires Microsoft Word automation on Windows."
        ) from exc

    pythoncom.CoInitialize()
    word = None
    source = None
    target = None
    template_reference = None
    update_links_at_open = None
    reference_path = target_path.with_suffix(".ref.docx")
    try:
        shutil.copy2(target_path, reference_path)
        _emit_progress(progress, "opening_word")
        word = win32com.client.DispatchEx("Word.Application")
        update_links_at_open = bool(word.Options.UpdateLinksAtOpen)
        _configure_word_application(word)
        source = word.Documents.Open(
            str(source_path.resolve()),
            PasswordDocument=OFFICE_DOCUMENT_PASSWORD,
            WritePasswordDocument=OFFICE_DOCUMENT_PASSWORD,
            ReadOnly=True,
            AddToRecentFiles=False,
            ConfirmConversions=False,
            NoEncodingDialog=True,
        )
        if source is None:
            raise ValueError(
                "Microsoft Word did not return the internal report document."
            )
        target = word.Documents.Open(
            str(target_path.resolve()),
            PasswordDocument=OFFICE_DOCUMENT_PASSWORD,
            WritePasswordDocument=OFFICE_DOCUMENT_PASSWORD,
            ReadOnly=False,
            AddToRecentFiles=False,
            ConfirmConversions=False,
            NoEncodingDialog=True,
        )
        if target is None:
            raise ValueError(
                "Microsoft Word did not return the E-4515 customer template document."
            )
        try:
            _validate_document_types(source, target)
        except Exception as exc:
            raise ValueError(
                f"Customer report document validation failed: {_error_summary(exc)}"
            ) from exc
        template_reference = word.Documents.Open(
            str(reference_path.resolve()),
            PasswordDocument=OFFICE_DOCUMENT_PASSWORD,
            WritePasswordDocument=OFFICE_DOCUMENT_PASSWORD,
            ReadOnly=True,
            AddToRecentFiles=False,
            ConfirmConversions=False,
            NoEncodingDialog=True,
        )
        try:
            _emit_progress(progress, "copying_content")
            # For an authored template, prepare and sanitize the imported material in
            # the disposable reference document. Only insert the finished spans into
            # the destination; its existing paragraphs and headings remain in place.
            authored = _has_authored_body(template_reference)
            working_body = template_reference if authored else target
            if authored:
                # Discard cover text only in the scratch document so it cannot be
                # mistaken for a source heading. Retain the section break.
                cover = working_body.Sections(1).Range.Duplicate
                cover.End = max(int(cover.Start), int(cover.End) - 1)
                if cover.End > cover.Start:
                    cover.Delete()
            target_headings, notices, observed = _copy_customer_body(
                source,
                working_body,
                progress=progress,
                reviewed_samples=reviewed_samples,
            )
        except Exception as exc:
            raise ValueError(
                f"Customer report body generation failed: {_error_summary(exc)}"
            ) from exc
        try:
            _emit_progress(progress, "formatting_document")
            _normalize_customer_sections(
                working_body,
                target if authored else template_reference,
                target_headings,
            )
            if authored:
                _insert_into_authored_template(working_body, target, target_headings)
            report_number = _copy_customer_header(source, target)
            _refresh_customer_fields(target)
        except Exception as exc:
            raise ValueError(
                f"Customer report header generation failed: {_error_summary(exc)}"
            ) from exc
        _emit_progress(progress, "saving_document")
        target.Save()
        return notices, observed, report_number
    except Exception as exc:
        summary = _error_summary(exc)
        raise ValueError(f"Unable to generate customer report: {summary[:320]}") from None
    finally:
        if template_reference is not None:
            try:
                template_reference.Close(SaveChanges=False)
            except Exception as exc:
                _LOGGER.warning(
                    "Unable to close customer-template reference in Word: %s",
                    _error_summary(exc),
                )
        if target is not None:
            try:
                target.Close(SaveChanges=False)
            except Exception as exc:
                _LOGGER.warning(
                    "Unable to close customer-report working copy in Word: %s",
                    _error_summary(exc),
                )
        if source is not None:
            try:
                source.Close(SaveChanges=False)
            except Exception as exc:
                _LOGGER.warning(
                    "Unable to close internal-report working copy in Word: %s",
                    _error_summary(exc),
                )
        if word is not None:
            if update_links_at_open is not None:
                try:
                    word.Options.UpdateLinksAtOpen = update_links_at_open
                except Exception as exc:
                    _LOGGER.warning(
                        "Unable to restore Microsoft Word link-update preference: %s",
                        _error_summary(exc),
                    )
            try:
                word.Quit()
            except Exception as exc:
                _LOGGER.warning(
                    "Unable to quit customer-report Word automation: %s",
                    _error_summary(exc),
                )
        working_body = None
        template_reference = None
        target = None
        source = None
        word = None
        gc.collect()
        pythoncom.CoUninitialize()
        try:
            reference_path.unlink(missing_ok=True)
        except OSError as exc:
            if not _is_transient_word_file_lock(exc):
                raise
            _LOGGER.warning(
                "Word still holds customer-template reference during cleanup: file=%s",
                reference_path.name,
            )


def _validate_document_types(source, target) -> None:
    target_header = _first_page_header_table(target, "E-4515 template")
    try:
        source_header = _first_page_header_table(source, "internal report")
    except ValueError:
        source_header = None
    header_is_internal = (
        source_header is not None
        and _INTERNAL_REPORT_LABEL in _clean_text(source_header.Range.Text)
    )
    if (
        not header_is_internal
        and _find_text(source, _INTERNAL_REPORT_LABEL, required=False) is None
    ):
        raise ValueError("Selected source is not a Laboratory Test Report.")
    if _CUSTOMER_REPORT_LABEL not in _clean_text(target_header.Range.Text):
        raise ValueError("Configured E-4515 template is not a Customer Test Report.")


def _copy_customer_header(source, target) -> str:
    values = _extract_internal_header(source)
    report_number = _customer_report_number(values.report_number)
    first_table = _first_page_header_table(target, "E-4515 template")
    _fill_customer_first_page_header(first_table, values, report_number)

    for index in range(1, int(target.Sections.Count) + 1):
        section = target.Sections(index)
        if index > 1:
            first_page = section.Headers(2)
            # Linked headers already use the preceding section's populated table.
            if not first_page.LinkToPrevious:
                table = _find_first_page_header_table(
                    first_page.Range.Tables, required_text=_CUSTOMER_REPORT_LABEL,
                )
                if table is not None:
                    _fill_customer_first_page_header(table, values, report_number)
        continuation_header = section.Headers(1).Range
        if int(continuation_header.Tables.Count) < 1:
            raise ValueError("E-4515 continuation header table is missing.")
        _set_continuation_report_number(
            continuation_header.Tables(1),
            report_number,
        )
    return report_number


def _fill_customer_first_page_header(table, values: _InternalHeaderValues, report_number: str) -> None:
    _set_cell_text(table, 3, 1, report_number)
    _set_cell_text(table, 3, 2, values.report_date)
    _set_cell_text(table, 3, 3, values.dates_tested)
    _set_cell_text(table, 5, 1, values.title)
    _set_cell_text(table, 5, 2, values.prepared_by)
    _set_cell_text(table, 5, 3, values.approved_by)


def _copy_customer_body(
    source,
    target,
    *,
    progress: Callable[[str], None] | None = None,
    reviewed_samples: bool = False,
) -> tuple[_NumberedHeadingIndex, list[str], dict[int, str]]:
    headings = _NumberedHeadingIndex.from_document(source, enumerate(_SOURCE_HEADINGS, 1))
    notices = []
    positions = {n: headings.get(n, name)[0] for n, name in enumerate(_SOURCE_HEADINGS, 1)
                 if headings.contains(n)}
    starts = [int(span.Start) for span in positions.values()]
    if starts != sorted(starts):
        raise ValueError("Internal report section order is invalid.")
    destination = _prepare_customer_body_destination(target)
    # Copy contiguous verified spans in one operation to retain tables, pictures and lists.
    # Never extend the results span across an unverified internal-equipment boundary.
    spans = []
    for n, name in enumerate(_SOURCE_HEADINGS, 1):
        if n not in positions:
            if n == 7:
                notices.append("Verify the equipment section boundary in the internal report.")
            else:
                notices.append(f"Complete section {n}. {name} from the internal report.")
            continue
        if n == 7:
            continue
        start = int(positions[n].Start)
        if n == 8:
            note = _find_text(source, _REVISION_NOTE, required=False)
            if note is not None and int(note.Start) >= start:
                end = int(note.End)
            else:
                end = int(positions[n].End) + 1
                notices.append("Complete section 8. REVISION RECORD; its ending could not be verified.")
        else:
            next_boundary = next((positions[i] for i in range(n + 1, 8) if i in positions), None)
            if next_boundary is None:
                end = int(positions[n].End) + 1
                notices.append(f"Complete section {n}. {name}; its ending could not be verified.")
            else:
                end = int(next_boundary.Start)
        if spans and spans[-1][1] == start:
            spans[-1] = (spans[-1][0], end)
        else:
            spans.append((start, end))
    for start, end in spans:
        destination.FormattedText = source.Range(start, end).FormattedText
        destination = target.Range(int(target.Content.End) - 1, int(target.Content.End) - 1)

    marker = target.Content.Duplicate
    marker.End = max(int(marker.Start), int(marker.End) - 1)
    marker.Collapse(0)
    marker.InsertAfter(f"\r\r\r{_END_MARKER}\r")
    marker.Font.Name = "Times New Roman"
    marker.Font.Size = 12
    marker.Font.Bold = True
    marker.Font.Italic = True
    marker.ParagraphFormat.Alignment = 1

    target_heading_pairs = tuple(
        (8 if heading == "REVISION RECORD" else index, heading)
        for index, heading in enumerate(_CUSTOMER_HEADINGS, start=1)
    )
    target_headings = _NumberedHeadingIndex.from_document(target, target_heading_pairs)
    _emit_progress(progress, "cleaning_content")
    _sanitize_customer_body(target, reviewed_samples=reviewed_samples)
    _normalize_customer_body_typography(target, target_headings)
    _format_customer_headings(target, target_headings)
    _merge_customer_disclaimer(target)
    observed = {n: headings.get(n, _SOURCE_HEADINGS[n - 1])[1] for n in positions}
    return target_headings, notices, observed


def _emit_progress(progress: Callable[[str], None] | None, stage: str) -> None:
    if progress is not None:
        progress(stage)


def _configure_word_application(word) -> None:
    """Keep isolated automation silent and preserve linked content without refreshing it."""
    word.Visible = False
    word.DisplayAlerts = 0
    word.ScreenUpdating = False
    word.AutomationSecurity = 3
    word.Options.UpdateLinksAtOpen = False


def _has_authored_body(document) -> bool:
    if int(document.Sections.Count) != 2:
        raise ValueError("E-4515 customer report must retain exactly two sections.")
    body = document.Content
    return bool(
        _clean_text(body.Text) or body.Tables.Count or body.Fields.Count
        or body.ContentControls.Count or body.InlineShapes.Count or document.Shapes.Count
    )


def _insert_into_authored_template(generated, target, headings: _NumberedHeadingIndex) -> None:
    # Resolve all Word offsets before editing. Applying the insertions in reverse
    # keeps them valid even when several missing headings share an insertion point.
    target.Content.InsertParagraphAfter()
    tail = int(target.Content.End) - 1
    continuation = target.Sections(2).Range
    template_positions = {}
    for number, heading in enumerate(_SOURCE_HEADINGS, 1):
        if number == 7:
            continue
        match = _lookup_heading(target, number, heading, within=continuation)
        if match:
            paragraph = match[0].Paragraphs(1).Range
            template_positions[number] = (int(paragraph.Start), int(paragraph.End))
    source_positions = [(n, headings.get(n, name)[0]) for n, name in enumerate(_SOURCE_HEADINGS, 1)
                        if n != 7 and headings.contains(n)]
    marker = _find_text(generated, _END_MARKER)
    insertions = []
    for i, (number, span) in enumerate(source_positions):
        stop = int(source_positions[i + 1][1].Start) if i + 1 < len(source_positions) else int(marker.Start)
        if number in template_positions:
            at = template_positions[number][1]
            start = int(span.Paragraphs(1).Range.End)
        else:
            at = next((start for n, (start, _) in template_positions.items() if n > number), tail)
            start = int(span.Start)
        if stop > start:
            insertions.append((at, start, stop))
    insertions.append((tail, int(marker.Start), int(generated.Content.End) - 1))
    for at, start, stop in reversed(insertions):
        target.Range(at, at).FormattedText = generated.Range(start, stop).FormattedText


def _prepare_customer_body_destination(document):
    """Clear the template's continuation body while retaining its section boundary."""
    if int(document.Sections.Count) != 2:
        raise ValueError("E-4515 customer report must retain exactly two sections.")
    continuation = document.Sections(2).Range.Duplicate
    start = int(continuation.Start)
    continuation.End = max(start, int(continuation.End) - 1)
    if int(continuation.End) > start:
        continuation.Delete()
    return document.Range(start, start)


def _normalize_customer_sections(
    document,
    template_reference,
    headings: _NumberedHeadingIndex,
) -> None:
    _normalize_customer_revision_page(document, headings)
    _left_align_customer_revision_note(document)
    _restore_customer_section_geometry(document, template_reference)


def _restore_customer_section_geometry(document, template_reference) -> None:
    template_section_count = int(template_reference.Sections.Count)
    document_section_count = int(document.Sections.Count)
    if template_section_count != 2 or document_section_count != template_section_count:
        raise ValueError("E-4515 customer report must retain exactly two sections.")
    for index in range(1, int(document.Sections.Count) + 1):
        target_setup = document.Sections(index).PageSetup
        template_setup = template_reference.Sections(index).PageSetup
        # Word can recompute page layout even when a setter writes the current value.
        for attribute in (
            "SectionStart",
            "OddAndEvenPagesHeaderFooter",
            "DifferentFirstPageHeaderFooter",
            "TopMargin",
            "BottomMargin",
            "LeftMargin",
            "RightMargin",
            "HeaderDistance",
            "FooterDistance",
            "PageHeight",
            "PageWidth",
        ):
            template_value = getattr(template_setup, attribute)
            if getattr(target_setup, attribute) != template_value:
                setattr(target_setup, attribute, template_value)


def _normalize_customer_revision_page(
    document,
    headings: _NumberedHeadingIndex,
) -> None:
    if not headings.contains(8):
        return
    revision, _ = headings.get(8, "REVISION RECORD")
    protected_anchor_starts = {
        int(document.Shapes(index).Anchor.Paragraphs(1).Range.Start)
        for index in range(1, int(document.Shapes.Count) + 1)
    }
    protected_anchor_starts.update(
        int(document.InlineShapes(index).Range.Paragraphs(1).Range.Start)
        for index in range(1, int(document.InlineShapes.Count) + 1)
    )
    preceding = document.Range(0, int(revision.Start))
    for paragraph_index in range(int(preceding.Paragraphs.Count), 0, -1):
        paragraph = preceding.Paragraphs(paragraph_index)
        start = int(paragraph.Range.Start)
        if _clean_text(paragraph.Range.Text) or start in protected_anchor_starts:
            break
        paragraph.Range.Delete()
    revision.Paragraphs(1).Format.PageBreakBefore = True


def _left_align_customer_revision_note(document) -> None:
    revision_note = _find_text(document, _REVISION_NOTE, required=False)
    if revision_note is not None:
        revision_note.Paragraphs(1).Format.Alignment = 0


def _refresh_customer_fields(document) -> None:
    document.Repaginate()
    sections = document.Sections
    refreshed = set()
    for index in range(1, int(sections.Count) + 1):
        section = sections(index)
        setup = section.PageSetup
        kinds = [1]  # Primary header and footer
        if setup.DifferentFirstPageHeaderFooter:
            kinds.append(2)
        if setup.OddAndEvenPagesHeaderFooter:
            kinds.append(3)

        for kind in kinds:
            for collection in ("Headers", "Footers"):
                active_story = getattr(section, collection)(kind)
                if not active_story.Exists:
                    continue
                owner_index = index
                owner = active_story
                while owner_index > 1 and owner.LinkToPrevious:
                    owner_index -= 1
                    owner = getattr(sections(owner_index), collection)(kind)
                key = (owner_index, collection, kind)
                if key in refreshed:
                    continue
                refreshed.add(key)
                # An active section can inherit a story that its source section does not display.
                fields = active_story.Range.Fields
                if fields.Count:
                    fields.Update()


def _extract_internal_header(document) -> _InternalHeaderValues:
    try:
        table = _first_page_header_table(document, "internal report")
    except ValueError:
        table = None
    if table is not None:
        return _InternalHeaderValues(
            report_number=_cell_text(table, 3, 1),
            report_date=_cell_text(table, 3, 2),
            dates_tested=_cell_text(table, 3, 3),
            title=_cell_text(table, 5, 2, preserve_paragraphs=True),
            prepared_by=_cell_text(table, 5, 3, preserve_paragraphs=True),
            approved_by=_cell_text(table, 5, 4, preserve_paragraphs=True),
        )

    for index in range(1, int(document.Tables.Count) + 1):
        candidate = document.Tables(index)
        text = _clean_text(candidate.Range.Text)
        if not all(
            label in text
            for label in (
                "REPORT NO.",
                "DATE OF REPORT",
                "DATES TESTED",
                "TITLE",
                "PREPARED",
                "APPROVED",
            )
        ):
            continue
        return _InternalHeaderValues(
            report_number=_labeled_cell_value(candidate, "REPORT NO."),
            report_date=_labeled_cell_value(candidate, "DATE OF REPORT"),
            dates_tested=_labeled_cell_value(candidate, "DATES TESTED"),
            title=_labeled_cell_value(candidate, "TITLE", preserve_paragraphs=True),
            prepared_by=_labeled_cell_value(
                candidate,
                "PREPARED BY/TITLE",
                preserve_paragraphs=True,
            ),
            approved_by=_labeled_cell_value(
                candidate,
                "APPROVED BY/TITLE",
                preserve_paragraphs=True,
            ),
        )
    raise ValueError("internal report first-page information table is missing.")


def _labeled_cell_value(table, label: str, *, preserve_paragraphs: bool = False) -> str:
    compact_label = _clean_text(label).casefold()
    for index in range(1, int(table.Range.Cells.Count) + 1):
        raw = str(table.Range.Cells(index).Range.Text).replace("\x07", "").rstrip("\r")
        compact = _clean_text(raw)
        if not compact.casefold().startswith(compact_label):
            continue
        value = raw[len(label) :].lstrip("\r :")
        result = value.rstrip("\r") if preserve_paragraphs else _clean_text(value)
        if result:
            return result
    raise ValueError(f"Internal report header value is missing: {label}")


def _sanitize_customer_body(document, *, reviewed_samples=False) -> None:
    protected_anchor_starts = {
        int(document.Shapes(index).Anchor.Paragraphs(1).Range.Start)
        for index in range(1, int(document.Shapes.Count) + 1)
        if not (
            int(document.Shapes(index).Type) == 5
            and float(document.Shapes(index).Width) > 520
            and float(document.Shapes(index).Height) < 1
        )
    }
    content = document.Content.Duplicate
    disclosure_paragraphs = _find_disclosure_paragraphs(
        document,
        str(content.Text),
    )
    for paragraph_range in reversed(disclosure_paragraphs):
        paragraph = paragraph_range.Paragraphs(1)
        text = _clean_text(paragraph.Range.Text)
        if not any(pattern.search(text) for pattern in _INTERNAL_DISCLOSURE_PATTERNS):
            continue
        start = int(paragraph.Range.Start)
        if start not in protected_anchor_starts:
            paragraph.Range.Delete()
            continue
        paragraph_content = paragraph.Range.Duplicate
        paragraph_content.End = max(
            int(paragraph_content.Start),
            int(paragraph_content.End) - 1,
        )
        if int(paragraph_content.End) <= int(paragraph_content.Start):
            continue
        tail = document.Range(
            int(paragraph_content.Start) + 1,
            int(paragraph_content.End),
        )
        tail.Text = ""
        anchor_character = document.Range(
            int(paragraph_content.Start),
            int(paragraph_content.Start) + 1,
        )
        anchor_character.Font.Hidden = False
        anchor_character.Font.Color = 16777215
        anchor_character.Font.Size = 1

    _remove_body_footer_artifacts(document)

    # Bound inspection by the next known section even when a neighboring heading
    # is absent. Unrelated result and sequence tables can contain merged cells.
    start = None
    for number in (3, 2, 1):
        start = _lookup_heading(document, number, _SOURCE_HEADINGS[number - 1])
        if start:
            break
    end = None
    for number in (4, 5, 6, 8):
        end = _lookup_heading(document, number, _SOURCE_HEADINGS[number - 1])
        if end:
            break
    sample_tables = document.Range(
        int(start[0].End) if start else int(document.Content.Start),
        int(end[0].Start) if end else int(document.Content.End),
    ).Tables
    sanitized_ranges = []
    for index in range(1, int(sample_tables.Count) + 1):
        table = sample_tables(index)
        if _sanitize_sample_table(table, reviewed_samples=reviewed_samples):
            sanitized_ranges.append(table.Range.Duplicate)

    tables = document.Tables
    for index in range(1, int(tables.Count) + 1):
        table_range = tables(index).Range
        table_text = str(table_range.Text)
        # A leading # in a visible result label does not require a cell scan.
        if not (_LEGACY_SAMPLE_NUMBER.search(table_text) or _LEGACY_MANUFACTURER_MARKER.search(table_text)):
            continue
        table_start = int(table_range.Start)
        if any(int(span.Start) == table_start for span in sanitized_ranges):
            continue
        cells = table_range.Cells
        for cell_index in range(1, int(cells.Count) + 1):
            cell_range = cells(cell_index).Range
            value = _clean_text(cell_range.Text)
            updated = value[:-1] if _LEGACY_SAMPLE_NUMBER.fullmatch(value) else value
            updated = _LEGACY_MANUFACTURER_MARKER.sub("MFG", updated)
            if updated != value:
                cell_range.Text = updated


def _internal_reference(lines: list[str]) -> bool:
    """Check the words behind a footnote marker, including phrases split across lines."""
    content = [_clean_text(re.sub(r"^[\s*#^.:]+", "", line)) for line in lines]

    text = "\n".join(line for line in content if line)
    return bool(_PRIVATE_NOTE.search(text)) or any(rule.search(text) for rule in _INTERNAL_DISCLOSURE_PATTERNS)


def _disclosure_action(value: str) -> str | None:
    # In Word, a manual line break is \v, not a paragraph boundary. Removing
    # the entire paragraph could also delete the engineer's public observation.
    lines = [_clean_text(line) for line in value.strip("\r\x07").splitlines()]
    if not lines:
        return None
    if any(rule.search(line) for line in lines[1:] for rule in _INTERNAL_DISCLOSURE_PATTERNS):
        return "review"
    if any(rule.search(lines[0]) for rule in _INTERNAL_DISCLOSURE_PATTERNS):
        return "remove"
    if len(lines) > 1 and any(rule.search(_clean_text(value)) for rule in _INTERNAL_DISCLOSURE_PATTERNS):
        return "review"
    if _internal_reference(lines):
        return "review"
    return None


def _internal_disclosure_spans(text: str) -> list[tuple[int, int]]:
    """Locate disclosure paragraphs in one bulk Word text read."""
    spans: list[tuple[int, int]] = []
    for match in re.finditer(r"[^\r]*(?:\r|$)", text):
        if match.start() == match.end():
            continue
        if _disclosure_action(match.group()):
            spans.append((match.start(), match.end()))
    return spans


def _find_disclosure_paragraphs(document, content_text: str) -> list[object]:
    """Use bulk text to choose a few Word Find queries instead of scanning every range."""
    needles = set()
    for start, end in _internal_disclosure_spans(content_text):
        paragraph = content_text[start:end]
        if _disclosure_action(paragraph) == "review":
            raise ValueError("Review the internal disclosure in the report note before customer conversion.")
        needles.add(paragraph.strip("\r\x07 ")[:180])
    matches: dict[int, object] = {}
    content_end = int(document.Content.End)
    for needle in needles:
        if not needle:
            continue
        search = document.Content.Duplicate
        search_start = int(search.Start)
        while search_start < content_end:
            finder = search.Find
            finder.ClearFormatting()
            finder.Text = needle
            finder.Forward = True
            finder.Wrap = 0
            finder.MatchCase = False
            finder.MatchWholeWord = False
            finder.MatchWildcards = False
            if not finder.Execute():
                break
            next_start = int(search.End)
            if next_start <= search_start:
                raise ValueError("Word could not finish checking internal disclosures in the report.")
            paragraph = search.Paragraphs(1).Range.Duplicate
            paragraph_text = _clean_text(paragraph.Text)
            if any(
                pattern.search(paragraph_text)
                for pattern in _INTERNAL_DISCLOSURE_PATTERNS
            ):
                matches[int(paragraph.Start)] = paragraph
            if next_start >= content_end:
                break
            search_start = next_start
            search = document.Range(next_start, content_end)
    return [matches[start] for start in sorted(matches)]


def _remove_body_footer_artifacts(document) -> None:
    occupied_anchors = {
        int(document.Shapes(index).Anchor.Paragraphs(1).Range.Start)
        for index in range(1, int(document.Shapes.Count) + 1)
        if not (
            int(document.Shapes(index).Type) == 5
            and float(document.Shapes(index).Width) > 520
            and float(document.Shapes(index).Height) < 1
        )
    }
    for index in range(int(document.Shapes.Count), 0, -1):
        shape = document.Shapes(index)
        if not (
            int(shape.Type) == 5
            and float(shape.Width) > 520
            and float(shape.Height) < 1
            and not _clean_text(shape.Anchor.Text)
        ):
            continue
        anchor = shape.Anchor.Paragraphs(1).Range.Duplicate
        anchor_start = int(anchor.Start)
        shape.Delete()
        if anchor_start not in occupied_anchors:
            anchor.Delete()

def _format_customer_headings(
    document,
    headings: _NumberedHeadingIndex,
) -> None:
    for index, heading in enumerate(_CUSTOMER_HEADINGS, start=1):
        number = 8 if heading == "REVISION RECORD" else index
        if not headings.contains(number):
            continue
        found, _ = headings.get(number, heading)
        paragraph = found.Paragraphs(1)
        paragraph.Format.SpaceBefore = 0
        paragraph.Format.SpaceAfter = 0
        paragraph.Format.LineSpacingRule = 1
        paragraph.Format.PageBreakBefore = False
        paragraph.Format.KeepWithNext = heading in _KEEP_WITH_NEXT_CUSTOMER_HEADINGS
        paragraph.Range.Font.Name = "Times New Roman"
        paragraph.Range.Font.Size = 12
        paragraph.Range.Font.Bold = True
        paragraph.Range.Font.Underline = 1


def _normalize_customer_body_typography(
    document,
    headings: _NumberedHeadingIndex,
) -> None:
    if headings.contains(1) and headings.contains(4):
        purpose, _ = headings.get(1, "PURPOSE")
        description, _ = headings.get(4, "TEST DESCRIPTION")
        document.Range(int(purpose.Start), int(description.Start)).Font.Name = "Arial"
    for index in range(1, int(document.Tables.Count) + 1):
        table = document.Tables(index)
        table.Range.Font.Name = "Arial"
        table.Range.ParagraphFormat.SpaceBefore = 0
        table.Range.ParagraphFormat.SpaceAfter = 0
        table.Range.ParagraphFormat.LineSpacingRule = 0


def _sample_table_columns(headers: Iterable[str], *, material_required=True, title="") -> dict[str, int]:
    """Read the same semantic roles as the authoring and standalone review paths."""
    roles = sample_roles([_clean_text(h) for h in headers], title)
    columns: dict[str, int] = {}
    for index, role in enumerate(roles, start=1):
        if role in {"description", "part", "base", "housing", "plating"}:
            if role in columns:
                raise ValueError("Sample description table has ambiguous material columns.")
            columns[role] = index
    if (
        not {"description", "part"} <= columns.keys()
        or material_required and not {"base", "housing"} & columns.keys()
    ):
        return {}
    return columns


def _customer_sample_material(value: str, role: str) -> str:
    cleaned = _clean_text(value)
    if cleaned.casefold() in _MATERIAL_PLACEHOLDERS:
        return value
    if role == "housing":
        # A housing is not necessarily polymer. Retain metals, ceramics and
        # unclassified descriptions rather than inventing a resin identity.
        if re.search(
            r"\b(?:LCP|PPS|HTN|PPA|PBT|PET|PEEK|PA(?:6T|9T|46|66|6|12)(?:[A-Z][A-Z0-9-]*)?|PA|"
            r"nylon|polyamide|liquid\s+crystal\s+polymer|high\s+temperature\s+resin)\b",
            cleaned, re.IGNORECASE,
        ):
            return "High Temperature Resin"
        return value
    if _COPPER_MATERIAL_PATTERN.search(cleaned):
        return "Copper Alloy"
    return value


def _sanitize_sample_table(table, *, reviewed_samples=False) -> bool:
    # Word cannot index Rows(1) on vertically merged tables. Inspect cheap plain
    # text first; the actual column mapping still requires exact recognized headers.
    text = str(table.Range.Text).casefold()
    title = str(getattr(table, "Title", "") or "")
    if not title.startswith(ROLE_TITLE) and ("description" not in text or "part" not in text and "p/n" not in text):
        return False
    columns = _sample_table_columns(
        (table.Rows(1).Cells(column).Range.Text
         for column in range(1, int(table.Rows(1).Cells.Count) + 1)),
        material_required=False, title=title,
    )
    if not columns:
        return False
    has_generic_housing = False
    for row_index in range(int(table.Rows.Count), 1, -1):
        row = table.Rows(row_index)
        if not reviewed_samples and _NON_PRODUCT_SAMPLE_PATTERN.search(
            _clean_text(row.Cells(columns["description"]).Range.Text)
        ):
            raise ValueError("Before creating the customer report, confirm which sample parts to keep.")
        for role in ("base", "housing"):
            if role not in columns:
                continue
            cell = row.Cells(columns[role])
            material = str(cell.Range.Text).removesuffix("\r\x07")
            customer_material = material if reviewed_samples else _customer_sample_material(material, role)
            if role == "housing" and customer_material == "High Temperature Resin":
                has_generic_housing = True
            if customer_material != material:
                cell.Range.Text = customer_material
        if "plating" in columns:
            cell = row.Cells(columns["plating"])
            plating = _clean_text(cell.Range.Text)
            customer_plating = re.sub(
                r"\bPE\d+\b", "Lubricant", plating, flags=re.IGNORECASE,
            )
            if customer_plating != plating:
                cell.Range.Text = customer_plating
    if has_generic_housing:
        description_column = table.Columns(columns["description"])
        housing_column = table.Columns(columns["housing"])
        description_width = float(description_column.Width)
        housing_width = float(housing_column.Width)
        # Give the longer generic label room without expanding the table or squeezing identifiers.
        transfer = min(max(84.0 - housing_width, 0.0), max(description_width - 90.0, 0.0))
        if transfer > 0:
            description_column.SetWidth(description_width - transfer, 0)
            housing_column.SetWidth(housing_width + transfer, 0)
    return True


def _merge_customer_disclaimer(document) -> None:
    scope = _find_text(document, _SAMPLE_SCOPE_TEXT, required=False)
    acceptance = _find_text(document, _ACCEPTANCE_TEXT, required=False)
    scope_text: str | None = None
    if scope is not None:
        sentence = scope.Duplicate
        sentence.End = sentence.Start
        for _ in range(1000):
            sentence.MoveEnd(1, 1)
            if str(sentence.Characters.Last.Text) == ".":
                break
        else:
            raise ValueError("Customer-report sample-scope sentence is incomplete.")
        scope_text = _clean_text(sentence.Text)
        sentence.Delete()
        acceptance = _find_text(document, _ACCEPTANCE_TEXT, required=False)
    if acceptance is None:
        end = document.Content.Duplicate
        end.Collapse(0)
        end.InsertAfter(_ACCEPTANCE_TEXT)
        acceptance = _find_text(document, _ACCEPTANCE_TEXT)
    if scope_text:
        insert = acceptance.Duplicate
        insert.Collapse(0)
        insert.Text = f" {scope_text}"
        insert.Font.Name = acceptance.Font.Name
        insert.Font.Size = acceptance.Font.Size
        insert.Font.Bold = acceptance.Font.Bold
        insert.Font.Italic = acceptance.Font.Italic


def _find_text(document, text: str, *, required: bool = True):
    search = document.Content.Duplicate
    finder = search.Find
    finder.ClearFormatting()
    finder.Text = text
    finder.Forward = True
    finder.Wrap = 0
    finder.MatchCase = True
    finder.MatchWholeWord = False
    if finder.Execute():
        return search
    if required:
        raise ValueError(f"Internal report is missing required content: {text}")
    return None


def _lookup_heading(document, number: int, heading: str, *, within=None):
    scope = document.Content if within is None else within
    content_end = int(scope.End)
    names = (heading, *_HEADING_ALIASES.get(heading, ()))
    # An explicit "6. TEST RESULT" identifies the section even when a later,
    # unnumbered "TEST RESULTS" introduces a table. Word Find still supplies
    # actual range offsets for documents containing drawings and field codes.
    raw = getattr(scope, "Text", "")
    numbered = tuple(match.group().strip() for match in re.finditer(
        rf"(?:^|(?<=[\r\n\x07]))[ \t]*{number}[ \t]*\.[^\r\n\x07]{{1,90}}(?=[\r\n\x07]|$)", raw
    ) if _matches_heading(match.group(), number, heading))
    contents = getattr(document, "TablesOfContents", None)
    excluded = []
    if contents is not None:
        for i in range(1, int(contents.Count) + 1):
            span = contents(i).Range
            excluded.append((int(span.Start), int(span.End)))
    fragments = [part for name in names for part in (name[:3], name[-3:])]
    candidates = {}
    for term in dict.fromkeys((*numbered, *names, *fragments)):
        search = scope.Duplicate
        search_start = int(search.Start)
        while search_start < content_end:
            finder = search.Find
            finder.ClearFormatting()
            finder.Text = term
            finder.Forward = True
            finder.Wrap = 0
            finder.MatchCase = False
            finder.MatchWholeWord = False
            finder.MatchWildcards = False
            if not finder.Execute():
                break
            next_start = int(search.End)
            # Find can return the previous hit again when the next range starts
            # at a table or drawing boundary.
            if next_start <= search_start:
                break
            paragraph = search.Paragraphs(1).Range
            text = _clean_text(paragraph.Text)
            if _matches_heading(text, number, heading) and not any(lo <= int(paragraph.Start) < hi for lo, hi in excluded):
                found = paragraph.Duplicate
                found.End = max(int(found.Start), int(found.End) - 1)
                if term in numbered or _heading_label(text, number).casefold() in {name.casefold() for name in names}:
                    return found, text
                candidates[int(found.Start)] = (found, text)
            if next_start >= content_end:
                break
            search_start = next_start
            search = document.Range(next_start, content_end)
    return next(iter(candidates.values())) if len(candidates) == 1 else None


def _first_page_header_table(document, label: str):
    if int(document.Sections.Count) < 1:
        raise ValueError(f"{label} has no document sections.")
    table = _find_first_page_header_table(document.Sections(1).Headers(2).Range.Tables)
    if table is None:
        raise ValueError(f"{label} first-page header table is missing or incompatible.")
    return table


def _find_first_page_header_table(tables, *, required_text: str | None = None):
    for index in range(1, int(tables.Count) + 1):
        table = tables(index)
        if int(table.Rows.Count) >= 5:
            try:
                table.Cell(5, 3)
            except Exception:
                continue
            if required_text is None or required_text in _clean_text(table.Range.Text):
                return table
    return None


def _cell_text(table, row: int, column: int, *, preserve_paragraphs: bool = False) -> str:
    value = str(table.Cell(row, column).Range.Text).replace("\x07", "")
    if preserve_paragraphs:
        return value.rstrip("\r")
    return _clean_text(value)


def _set_cell_text(table, row: int, column: int, value: str) -> None:
    table.Cell(row, column).Range.Text = value


def _set_continuation_report_number(table, report_number: str) -> None:
    """Keep the continuation-header label distinct from the report identifier."""
    cell = table.Cell(1, 1)
    cell.Range.Text = f"{_CONTINUATION_REPORT_PREFIX}{report_number}"
    identifier = cell.Range.Duplicate
    identifier.Start = int(cell.Range.Start) + len(_CONTINUATION_REPORT_PREFIX)
    identifier.End = int(identifier.Start) + len(report_number)
    identifier.Font.Name = "Arial"
    identifier.Font.Size = 10
    identifier.Font.Bold = True


def _clean_text(value: str) -> str:
    return " ".join(value.replace("\r", " ").replace("\x07", " ").split())


def _customer_report_number(value: str) -> str:
    report_number = _clean_text(value)
    if not report_number:
        raise ValueError("Internal report number is blank.")
    base, suffix = split_revision(report_number)
    if not base.upper().endswith("-CR"):
        base = f"{base}-CR"
    return f"{base}{suffix}"


def _audit_customer_report(path: Path, notices: Iterable[str] = (),
                           heading_differences: Iterable[_HeadingDifference] = ()) -> None:
    document = Document(path)
    # Word text can be nested in content controls, revision insertions or hyperlinks.
    # Exclude deleted text, field instructions, and nested paragraphs (e.g. text boxes).
    paragraphs = document.element.body.xpath(".//w:p[not(ancestor::w:del or ancestor::w:moveFrom)]")
    body_paragraphs = []
    for paragraph in paragraphs:
        tokens = paragraph.xpath(
            ".//*[self::w:t or self::w:br or self::w:cr][not(ancestor::w:del or ancestor::w:moveFrom)]"
        )
        visible = "".join(
            (t.text or "") if t.tag == qn("w:t") else "\n"
            for t in tokens if t.xpath("ancestor::w:p[1]")[0] == paragraph
        )
        if _disclosure_action(visible):
            raise ValueError("Generated customer report retained internal-only disclosures.")
        body_paragraphs.append(_clean_text(visible))
    body_text = "\n".join(body_paragraphs)
    review = list(notices)
    for number, heading in enumerate(_SOURCE_HEADINGS, 1):
        if number == 7:
            continue
        if not any(_matches_heading(text, number, heading) for text in body_paragraphs):
            review.append(f"Complete section {number}. {heading} from the internal report.")
    if any(_matches_heading(text, 7, "EQUIPMENTS") for text in body_paragraphs) or re.search(
        r"\bAppendix\s+[A-Z]:", body_text, flags=re.IGNORECASE
    ):
        raise ValueError("Generated customer report retained internal-only sections.")
    _audit_customer_sample_materials(document)
    if (
        not document.sections
        or not document.sections[0].different_first_page_header_footer
    ):
        raise ValueError("Generated customer report is missing its first-page header.")
    first_page_header_text = " ".join(
        cell.text
        for section in document.sections
        for table in section.first_page_header.tables
        for row in table.rows
        for cell in row.cells
    )
    continuation_header_text = " ".join(
        cell.text
        for section in document.sections
        for table in section.header.tables
        for row in table.rows
        for cell in row.cells
    )
    header_text = _clean_text(
        f"{first_page_header_text} {continuation_header_text}"
    )
    if _CUSTOMER_REPORT_LABEL not in header_text:
        raise ValueError("Generated customer report header is invalid.")
    if "-CR" not in header_text:
        raise ValueError("Generated customer report number is missing -CR.")
    with ZipFile(path) as archive:
        remaining = any(_UNFILLED_REPORT_NUMBER.search("".join(p.xpath(
            ".//w:t[not(ancestor::w:del or ancestor::w:moveFrom)]/text()", namespaces=NS,
        ))) for _, root in _customer_header_parts(archive) for p in root.iter(qn("w:p")))
    if remaining or _UNFILLED_REPORT_NUMBER.search(header_text):
        raise ValueError("Generated customer report retained a template report-number placeholder.")

    for difference in heading_differences:
        review.append(difference.message())
        for paragraph, text in zip(paragraphs, body_paragraphs):
            if _heading_label(text, difference.number).casefold() == difference.actual.casefold():
                for run in paragraph.xpath(".//w:r[not(ancestor::w:del or ancestor::w:moveFrom)]"):
                    Run(run, document).font.highlight_color = WD_COLOR_INDEX.YELLOW
    if review:
        review = list(dict.fromkeys(review))
        title = document.add_paragraph()
        title.add_run(_REVIEW_TITLE).bold = True
        document.element.body.insert(0, title._p)
        anchor = title._p
        for item in review:
            paragraph = document.add_paragraph()
            paragraph.add_run(item).font.highlight_color = WD_COLOR_INDEX.YELLOW
            anchor.addnext(paragraph._p)
            anchor = paragraph._p
        _save_customer_word_parts(path, {"word/document.xml": document.part.blob})
        _LOGGER.warning("Customer draft requires manual review: %s", " ".join(review))


def _customer_header_parts(archive):
    parts, _ = _header_parts(archive, include_inactive=True)
    for name in parts:
        yield name, _xml(archive, name)


def _fill_remaining_header_numbers(path: Path, number: str) -> None:
    # Independent or decorative headers can carry literal number placeholders
    # outside the standard cover table. Leave fields and surrounding runs intact.
    changes = {}
    with ZipFile(path) as package:
        for name, root in _customer_header_parts(package):
            changed = False
            for paragraph in root.xpath(".//w:p[not(ancestor::w:del or ancestor::w:moveFrom)]", namespaces=NS):
                for nodes in header_literal_groups(paragraph):
                    text = "".join(node.text or "" for node in nodes)
                    for match in reversed(list(_REPORT_NUMBER_PLACEHOLDER.finditer(text))):
                        replace_header_literal((nodes, match.start(), match.group()), number)
                        changed = True
            if changed:
                changes[name] = etree.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)
    if changes:
        _save_customer_word_parts(path, changes)


def _save_customer_word_parts(path: Path, changes: dict[str, bytes]) -> None:
    # Preserve all other Word parts, including opaque Office parts, and leave a
    # valid package for the existing retry loop if a transient lock occurs.
    staged = path.with_name(f".customer-review.{uuid4().hex}.docx")
    try:
        with ZipFile(path) as source, ZipFile(staged, "w") as target:
            target.comment = source.comment
            for item in source.infolist():
                data = changes[item.filename] if item.filename in changes else source.read(item)
                target.writestr(item, data)
        os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)


def _audit_customer_sample_materials(document) -> None:
    # Walk visible body blocks in document order, including content controls.
    blocks = document.element.body.xpath(
        ".//*[self::w:p or self::w:tbl][not(ancestor::w:tbl or ancestor::w:del or ancestor::w:moveFrom)]"
    )
    boundaries = {}
    for index, block in enumerate(blocks):
        if block.tag == qn("w:p"):
            text = "".join(block.xpath(".//w:t[not(ancestor::w:del or ancestor::w:moveFrom)]/text()"))
            for number, heading in enumerate(_SOURCE_HEADINGS, 1):
                if _matches_heading(text, number, heading):
                    boundaries.setdefault(number, index)
                    break
    start = next((boundaries[n] + 1 for n in (3, 2, 1) if n in boundaries), 0)
    end = next((boundaries[n] for n in (4, 5, 6, 8) if n in boundaries), len(blocks))
    for element in blocks[start:end]:
        if element.tag != qn("w:tbl"):
            continue
        table = Table(element, document)
        if not table.rows:
            continue
        columns = _sample_table_columns((cell.text for cell in table.rows[0].cells), title=table_title(element))
        if not columns:
            continue
        for row in table.rows[1:]:
            for role in ("base", "housing"):
                if role not in columns:
                    continue
                material = row.cells[columns[role] - 1].text
                if _customer_sample_material(material, role) != material:
                    # Do not include proprietary source values in user-visible errors or logs.
                    raise ValueError("Generated customer report retained confidential sample material.")


def _file_hash(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def _error_summary(exc: Exception) -> str:
    if isinstance(exc, OSError) and _is_transient_word_file_lock(exc):
        return (
            "Microsoft Word has not released the generated working copy yet. "
            "Wait a moment and try again."
        )
    summary = " ".join(str(exc).split()) or exc.__class__.__name__
    return re.sub(
        re.escape(OFFICE_DOCUMENT_PASSWORD),
        "[redacted]",
        summary,
        flags=re.IGNORECASE,
    )[:240]


def _write_source_report_sha256(path: Path, fingerprint: str) -> None:
    value = fingerprint.strip().casefold()
    if not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("Customer report source fingerprint is invalid.")
    report = Path(path)
    replacement = report.with_name(f".{report.stem}.{uuid4().hex}.props{report.suffix}")
    try:
        with ZipFile(report, "r") as source:
            entries = [(item, source.read(item.filename)) for item in source.infolist()]
        payload = {item.filename: content for item, content in entries}
        payload["docProps/custom.xml"] = _custom_properties_xml(
            payload.get("docProps/custom.xml"),
            value,
        )
        payload["_rels/.rels"] = _package_relationships_xml(payload["_rels/.rels"])
        payload["[Content_Types].xml"] = _content_types_xml(
            payload["[Content_Types].xml"]
        )
        seen: set[str] = set()
        with ZipFile(replacement, "w", compression=ZIP_DEFLATED) as target:
            for item, _content in entries:
                target.writestr(item, payload[item.filename])
                seen.add(item.filename)
            for name in ("docProps/custom.xml",):
                if name not in seen:
                    target.writestr(name, payload[name])
        os.replace(replacement, report)
    finally:
        replacement.unlink(missing_ok=True)


def _custom_properties_xml(existing: bytes | None, fingerprint: str) -> bytes:
    ET.register_namespace("", _CUSTOM_PROPERTY_NS)
    ET.register_namespace("vt", _VALUE_TYPE_NS)
    if existing:
        root = ET.fromstring(existing)
    else:
        root = ET.Element(f"{{{_CUSTOM_PROPERTY_NS}}}Properties")
    properties = root.findall(f"{{{_CUSTOM_PROPERTY_NS}}}property")
    target = next(
        (item for item in properties if item.attrib.get("name") == _SOURCE_SHA256_PROPERTY),
        None,
    )
    if target is None:
        used = [int(item.attrib.get("pid", "1")) for item in properties]
        target = ET.SubElement(
            root,
            f"{{{_CUSTOM_PROPERTY_NS}}}property",
            {
                "fmtid": "{D5CDD505-2E9C-101B-9397-08002B2CF9AE}",
                "pid": str(max(used, default=1) + 1),
                "name": _SOURCE_SHA256_PROPERTY,
            },
        )
    else:
        for child in tuple(target):
            target.remove(child)
    text = ET.SubElement(target, f"{{{_VALUE_TYPE_NS}}}lpwstr")
    text.text = fingerprint
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _package_relationships_xml(existing: bytes) -> bytes:
    ET.register_namespace("", _PACKAGE_REL_NS)
    root = ET.fromstring(existing)
    if any(item.attrib.get("Type") == _CUSTOM_REL_TYPE for item in root):
        return existing
    used = {item.attrib.get("Id") for item in root}
    index = 1
    while f"rId{index}" in used:
        index += 1
    ET.SubElement(
        root,
        f"{{{_PACKAGE_REL_NS}}}Relationship",
        {
            "Id": f"rId{index}",
            "Type": _CUSTOM_REL_TYPE,
            "Target": "docProps/custom.xml",
        },
    )
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _content_types_xml(existing: bytes) -> bytes:
    ET.register_namespace("", _CONTENT_TYPE_NS)
    root = ET.fromstring(existing)
    if any(item.attrib.get("PartName") == "/docProps/custom.xml" for item in root):
        return existing
    ET.SubElement(
        root,
        f"{{{_CONTENT_TYPE_NS}}}Override",
        {
            "PartName": "/docProps/custom.xml",
            "ContentType": _CUSTOM_CONTENT_TYPE,
        },
    )
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)
