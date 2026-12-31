"""Word document reading gateway for the Office integration boundary."""

from __future__ import annotations

from contextlib import contextmanager
import logging
import os
import re
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from pathlib import Path
from hashlib import file_digest
from uuid import uuid4

from docx import Document
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph

from backend.domain.test_requirement import TestRequirementRow
from backend.infrastructure.office.application_form_saved_package import saved_control_lab_values
from backend.infrastructure.office.application_form_review_tables import review_table_cells, write_reviewed_table_values
from backend.infrastructure.office.application_form_word_gateway import (
    _field_value_matches,
    _location_issue,
    application_form_requires_com,
    drop_duplicate_application_form_aliases,
    normalize_label,
    read_saved_lab_values_with_com,
    read_saved_table_values_with_com,
    write_application_form_fields_with_com,
)
from backend.infrastructure.office.application_form_word_sample_table import (
    apply_application_form_tables, explicitly_titled_sample_tables, paired_requirement_text,
)
from backend.infrastructure.office.application_form_word_targets import (
    ApplicationFormSections, application_form_heading_field, application_form_section_number,
    application_value_is_below, is_application_form_label,
)
from backend.infrastructure.office.application_form_word_mapping import (
    APPLICATION_FORM_CRITICAL_FIELDS,
    APPLICATION_FORM_FIELD_LABELS,
    APPLICATION_FORM_LAB_FIELDS,
    APPLICATION_FORM_NEXT_ROW_FIELDS,
)
from backend.infrastructure.office.models import (
    SavedLabVerification,
    WordApplicationFormIssue,
    WordApplicationFormReplayRequired,
    WordDocumentSnapshot,
    WordHeaderCellResult,
    WordSection2FieldChange,
    WordSection2WriteResult,
    WordTableLocation,
)
from backend.infrastructure.office.office_lifecycle import OfficeAutomationUnavailable
from backend.infrastructure.office.office_output_artifact import (
    WORD_PDF_SIGNATURE, observe_pdf_output, require_word_output_after_close, wait_after_word_quit,
)
from backend.infrastructure.office.office_protected_document_gateway import (
    ProtectedWordPackageGateway,
)
from backend.infrastructure.office.word_numbering import paragraph_texts_with_numbering
from backend.shared.office_document_password import OFFICE_DOCUMENT_PASSWORD
from backend.shared.office_trace import event, phase, snapshot, word_info


SECTION2_FIELDS = {"lab", "assigned_personnel", "received_date", "estimated_completion_date", "sample_condition"}


@contextmanager
def _dispose_form_scratch(resource, dispose):
    """Retain an edit failure while recording independent cleanup failures."""
    failed = False
    try:
        yield
    except BaseException:
        failed = True
        raise
    finally:
        try:
            with phase("cleanup", resource=resource):
                dispose()
        except Exception:
            if not failed:
                raise


class WordDocumentGateway:
    """Read Word documents into neutral snapshots without business parsing."""

    def __init__(self, *, protected_package_gateway=None) -> None:
        self._protected_package_gateway = (
            protected_package_gateway or ProtectedWordPackageGateway()
        )

    def read_word_document(self, source_path: Path) -> WordDocumentSnapshot:
        """Read a `.docx` file into paragraphs, tables, headers, and footers."""
        path = Path(source_path)
        if path.suffix.lower() != ".docx":
            raise ValueError(f"Only .docx files are supported by the Word gateway: {path}")
        if not path.is_file():
            raise FileNotFoundError(f"Word document does not exist: {path}")

        with self._protected_package_gateway.readable_copy(path) as readable_path:
            document = Document(readable_path)
            paragraphs = paragraph_texts_with_numbering(document)
            tables = [_table_rows(table) for table in document.tables]
            headers = _section_text(document, part_name="header")
            footers = _section_text(document, part_name="footer")
        raw_text = _raw_text(paragraphs, tables, headers, footers)
        return WordDocumentSnapshot(
            paragraphs=[text for text in paragraphs if text],
            tables=tables,
            headers=headers,
            footers=footers,
            raw_text=raw_text,
        )

    def read_table_locations(self, source_path: Path) -> tuple[WordTableLocation, ...]:
        """Read table page/location metadata through Microsoft Word COM."""
        path = Path(source_path)
        if path.suffix.lower() != ".docx":
            raise ValueError(f"Only .docx files are supported by Word table location: {path}")
        if not path.is_file():
            raise FileNotFoundError(f"Word document does not exist: {path}")
        return _read_table_locations_with_com(path)

    def export_preview_pdf(self, source_path: Path, output_pdf_path: Path, *, on_owned_word=None) -> Path:
        """Export one `.docx` source file to a PDF preview via Word COM."""
        path = Path(source_path)
        output = Path(output_pdf_path)
        if path.suffix.lower() != ".docx":
            raise ValueError(f"Only .docx files are supported by Word PDF export: {path}")
        if not path.is_file():
            raise FileNotFoundError(f"Word document does not exist: {path}")
        if output.suffix.lower() != ".pdf":
            raise ValueError(f"Preview output must be a .pdf file: {output}")
        if output.exists():
            raise FileExistsError('Word preview requires a new output file; existing previews are immutable.')
        output.parent.mkdir(parents=True, exist_ok=True)
        if on_owned_word is None:
            _export_pdf_with_com(path, output)
        else:
            _export_pdf_with_com(path, output, on_owned_word=on_owned_word)
        return output

    def convert_legacy_doc_to_docx(self, source_path: Path, output_path: Path) -> Path:
        """Convert one legacy `.doc` file into a caller-owned temporary `.docx`."""
        source = Path(source_path)
        output = Path(output_path)
        if source.suffix.lower() != ".doc":
            raise ValueError(f"Only .doc files can be converted through the legacy Word gateway: {source}")
        if output.suffix.lower() != ".docx":
            raise ValueError(f"Converted legacy Word output must be a .docx file: {output}")
        if not source.is_file():
            raise FileNotFoundError(f"Legacy Word document does not exist: {source}")
        output.parent.mkdir(parents=True, exist_ok=True)
        _convert_legacy_doc_to_docx_with_com(source, output)
        if not output.is_file():
            raise RuntimeError("Legacy Word conversion did not produce a .docx output.")
        return output

    def read_header_table_cell(
        self,
        source_path: Path,
        row: int,
        column: int,
    ) -> WordHeaderCellResult:
        """Read a Word header table cell using COM first and python-docx fallback."""
        path = Path(source_path)
        if path.suffix.lower() != ".docx":
            raise ValueError(f"Only .docx files are supported by the Word header gate: {path}")
        if not path.is_file():
            raise FileNotFoundError(f"Word document does not exist: {path}")
        with self._protected_package_gateway.readable_copy(path) as readable_path:
            value = _read_header_cell_with_python_docx(readable_path, row, column)
        if value is not None:
            return WordHeaderCellResult(
                value=_clean(value or ""),
                gateway_mode="python_docx",
            )
        value = _read_header_cell_with_com(path, row, column)
        return WordHeaderCellResult(value=_clean(value or ""), gateway_mode="word_com")

    def write_section2_fields(
        self,
        source_path: Path,
        fields: dict[str, str],
    ) -> WordSection2WriteResult:
        """Write known Section 2 fields into adjacent Word table value cells."""
        path = Path(source_path)
        if path.suffix.lower() != ".docx":
            raise ValueError(f"Only .docx files are supported by the Word gateway: {path}")
        if not path.is_file():
            raise FileNotFoundError(f"Word document does not exist: {path}")
        unknown = sorted(key for key in fields if key not in SECTION2_FIELDS)
        if unknown:
            raise ValueError(f"Unsupported Section 2 field(s): {', '.join(unknown)}")

        temporary = path.with_name(f".connlab-word-edit-{uuid4().hex}.docx")
        with _dispose_form_scratch("form_edit", lambda: temporary.unlink(missing_ok=True)):
            protection_state = self._protected_package_gateway.stage_editable_copy(
                path,
                temporary,
            )
            provided = {key: value for key, value in fields.items() if value.strip()}
            if application_form_requires_com(temporary):
                result = write_application_form_fields_with_com(temporary, provided)
            else:
                result = _write_plain_application_form(temporary, provided)
            self._protected_package_gateway.restore_password_protection(
                temporary,
                protection_state,
            )
            os.replace(temporary, path)
        return result

    def _saved_application_values(self, path: Path, keys: set[str], *, reopen: bool):
        controls = {}
        keys = keys - {"ltr_number"}
        word_values = None
        with self._protected_package_gateway.readable_copy(path) as readable:
            if application_form_requires_com(readable):
                if reopen:
                    with phase("independent_reopen"):
                        word_values = read_saved_lab_values_with_com(path, keys)
                with phase("read_package"):
                    values = saved_control_lab_values(readable, keys, controls=controls)
            else:
                document = Document(readable)
                tables = document.tables
                rows = [list(_plain_table_rows(table)) for table in tables]
                sections, samples = _plain_form_sections(document, rows, exclude_samples=True)
                locations = _locate_labeled_fields(
                    document, keys, APPLICATION_FORM_FIELD_LABELS, sections=sections,
                    next_row_fields=APPLICATION_FORM_NEXT_ROW_FIELDS,
                    excluded_tables=samples, allow_legacy_fallbacks=False, ambiguous=set(),
                )
                values = {key: tables[table].rows[row].cells[column].text
                          for key, (table, row, _, column) in locations.items()}
        return values, word_values, controls

    def read_application_form_values(self, path: Path, keys: set[str]) -> dict[str, str]:
        """Read values with uniquely identifiable physical field targets."""
        values, _, _ = self._saved_application_values(path, keys, reopen=False)
        return values

    def read_application_form_table_values(self, path: Path, *, reopen=False):
        with self._protected_package_gateway.readable_copy(path) as readable:
            document = Document(readable)
            targets = _plain_review_table_cells(document)
            values = {key: target.values() for key, target in targets.items()}
            if reopen and application_form_requires_com(readable):
                visible = read_saved_table_values_with_com(path)
                values = {key: value for key, value in values.items()
                          if key in visible and paired_requirement_text(value["value"]) == paired_requirement_text(visible[key])}
        return values

    def application_form_embedded_assets(self, path: Path) -> tuple[tuple[str, str], ...]:
        """Verify that Word retained the original embedded images and objects."""
        prefixes = ("word/media/", "word/embeddings/", "word/activeX/")
        assets = []
        with self._protected_package_gateway.readable_copy(path) as readable:
            with ZipFile(readable) as package:
                for name in package.namelist():
                    prefix = next((prefix for prefix in prefixes if name.startswith(prefix)), None)
                    if prefix and not name.endswith("/"):
                        with package.open(name) as part:
                            assets.append((prefix, file_digest(part, "sha256").hexdigest()))
        return tuple(sorted(assets))

    def verify_saved_lab_fields(self, path: Path, expected: dict[str, str]) -> SavedLabVerification:
        """Read back the saved Word package independently of the writer's in-memory receipt."""
        values, word_values, controls = self._saved_application_values(path, set(expected), reopen=True)
        issues = []
        for key, value in expected.items():
            if not value:
                continue
            event("saved_field", field=key, control=controls.get(key),
                  package_match=key in values and _field_value_matches(key, values[key], value),
                  word_match=None if word_values is None else _field_value_matches(key, word_values.get(key, ""), value))
            if key not in values:
                issues.append(WordApplicationFormIssue(key, "Could not identify a unique field in the saved Word file."))
            elif not _field_value_matches(key, values[key], value):
                issues.append(WordApplicationFormIssue(key, "The saved Word value does not match the confirmed value."))
            elif word_values is not None and not _field_value_matches(key, word_values.get(key, ""), value):
                if key in word_values:
                    values[key] = word_values[key]
                else:
                    del values[key]
                issues.append(WordApplicationFormIssue(key, "Word did not display the confirmed value on reopening."))
        return SavedLabVerification(values, tuple(issues))

    def write_application_form_fields(
        self,
        source_path: Path,
        fields: dict[str, str],
        *,
        application_form_word_session: object | None = None,
        sample_rows: tuple[dict[str, str], ...] | None = None,
        skip_issues: tuple[WordApplicationFormIssue, ...] = (),
        test_requirement_rows: tuple[TestRequirementRow, ...] | None = None,
        table_fields: dict[str, str] | None = None,
    ) -> WordSection2WriteResult:
        """Write known application fields into visible Word form/table targets."""
        path = Path(source_path)
        if path.suffix.lower() != ".docx":
            raise ValueError(f"Only .docx files are supported by the Word gateway: {path}")
        if not path.is_file():
            raise FileNotFoundError(f"Word document does not exist: {path}")
        normalized_fields = {
            key: str(value)
            for key, value in fields.items()
            if key in APPLICATION_FORM_FIELD_LABELS and value is not None
        }
        drop_duplicate_application_form_aliases(normalized_fields)
        with self._protected_package_gateway.readable_copy(path) as readable_path:
            requires_com = application_form_requires_com(readable_path)
            password_protected = readable_path != path
        if requires_com:
            options = {"word_session": application_form_word_session}
            if sample_rows is not None:
                options["sample_rows"] = sample_rows
            if skip_issues:
                options["skip_issues"] = skip_issues
            if test_requirement_rows is not None:
                options["test_requirement_rows"] = test_requirement_rows
            if table_fields:
                options["table_fields"] = table_fields
            if sample_rows == ():
                if password_protected:
                    return self._save_protected_generated_form(path, normalized_fields, options)
                return _save_generated_form(path, normalized_fields, options)
            return write_application_form_fields_with_com(path, normalized_fields, **options)

        temporary = path.with_name(f".connlab-word-edit-{uuid4().hex}.docx")
        with _dispose_form_scratch("form_edit", lambda: temporary.unlink(missing_ok=True)):
            protection_state = self._protected_package_gateway.stage_editable_copy(
                path,
                temporary,
            )
            result = _write_plain_application_form(
                temporary, normalized_fields, sample_rows=sample_rows, skip_issues=skip_issues,
                test_requirement_rows=test_requirement_rows, table_fields=table_fields,
            )
            self._install_form(temporary, protection_state, path)
        return result

    def _save_protected_generated_form(
        self, path: Path, fields: dict[str, str], options: dict,
    ) -> WordSection2WriteResult:
        folder = TemporaryDirectory(prefix="word-", dir=path.parent)
        with _dispose_form_scratch("protected_form_directory", folder.cleanup):
            editable = Path(folder.name) / "form.docx"
            protection = self._protected_package_gateway.stage_editable_copy(path, editable)
            result = _save_generated_form(editable, fields, options)
            self._install_form(editable, protection, path)
        return result

    def _install_form(self, editable, protection, path):
        from hashlib import file_digest

        with phase("protection_restore", protected=protection.was_password_protected):
            event("before_protection", artifact=snapshot(editable))
            if protection.was_password_protected:
                with ZipFile(editable) as package:
                    original_body = package.read("word/document.xml")
            self._protected_package_gateway.restore_password_protection(editable, protection)
            if protection.was_password_protected:
                with self._protected_package_gateway.readable_copy(editable) as readable:
                    if readable == editable:
                        raise ValueError("Application Form password protection was not restored.")
                    with ZipFile(readable) as package:
                        if package.read("word/document.xml") != original_body:
                            raise ValueError("The Application Form body changed while restoring protection.")
                    event("restored_body", artifact=snapshot(readable))
        with phase("working_install"):
            with editable.open("rb") as source:
                expected = file_digest(source, "sha256").hexdigest()
            os.replace(editable, path)
            with path.open("rb") as installed:
                if file_digest(installed, "sha256").hexdigest() != expected:
                    raise ValueError("The installed Application Form differs from the edited copy.")
            event("working_install", artifact=snapshot(path), verified_sha256=expected)


def _save_generated_form(path: Path, fields: dict[str, str], options: dict) -> WordSection2WriteResult:
    """Save the owned application-form copy and verify that Word persisted body edits."""
    with ZipFile(path) as package:
        original_body = package.read("word/document.xml")
    result = write_application_form_fields_with_com(path, fields, **options)
    with ZipFile(path) as package:
        saved_body = package.read("word/document.xml")
    body_changes = [change.label for change in result.changed_fields if change.field_key != "ltr_number"]
    body_changes.extend(f"Tests and specifications row {n}" for n in result.updated_row_numbers)
    with phase("body_verify", body_changed=saved_body != original_body, changes_requested=bool(body_changes)):
        if body_changes and saved_body == original_body:
            raise ValueError("Word did not save the reported body changes: " + ", ".join(body_changes))
    return result


def _write_plain_application_form(
    path: Path, fields: dict[str, str], *, sample_rows: tuple[dict[str, str], ...] | None = None,
    skip_issues: tuple[WordApplicationFormIssue, ...] = (),
    test_requirement_rows: tuple[TestRequirementRow, ...] | None = None,
    table_fields: dict[str, str] | None = None,
) -> WordSection2WriteResult:
    document = Document(path)
    partial = sample_rows == ()
    issue_by_target = {(issue.field_key, issue.row_number): issue for issue in skip_issues} if partial else {}
    issues = list(issue_by_target.values())
    sections = None
    structure = None
    titled_samples = frozenset()
    if sample_rows is not None:
        tables = document.tables
        rows = [list(_plain_table_rows(table)) for table in tables]
        sections, titled_samples = _plain_form_sections(document, rows, exclude_samples=partial)
        update_partial_cell = _update_partial_plain_cell if partial else None
        if partial and test_requirement_rows is not None:
            update_partial_cell = _update_paired_plain_cell
        structure = apply_application_form_tables(
            [list(_plain_table_rows(table, include_merges=True)) for table in document.tables] if partial else rows,
            fields, sample_rows, read_cell=lambda cell: cell.text, write_cell=_write_plain_cell,
            excluded_tables=sections.non_request_tables() | titled_samples,
            update_partial_cell=update_partial_cell,
            skip_rows=frozenset(row for key, row in issue_by_target if key == "tests_and_specifications" and row is not None),
            cell_identity=lambda cell: cell._tc,
            test_requirement_rows=test_requirement_rows,
        )
    if structure is not None:
        issues.extend(structure.issues)
        fields = {key: value for key, value in fields.items() if key not in structure.handled_fields}
    if partial:
        fields = {key: value for key, value in fields.items() if value.strip()}
    ambiguous = set() if partial else None
    locations = _locate_labeled_fields(
        document,
        fields,
        APPLICATION_FORM_FIELD_LABELS,
        next_row_fields=APPLICATION_FORM_NEXT_ROW_FIELDS,
        excluded_tables=titled_samples | (structure.table_indices if structure else frozenset()),
        allow_legacy_fallbacks=sample_rows is None, sections=sections, ambiguous=ambiguous,
    )

    changed: list[WordSection2FieldChange] = []
    unchanged: list[WordSection2FieldChange] = []
    warnings: list[str] = []
    if table_fields:
        targets = _plain_review_table_cells(document)
        changed.extend(write_reviewed_table_values(targets, table_fields, _update_paired_plain_cell))
    for field_key, new_value in fields.items():
        if (field_key, None) in issue_by_target and field_key != "ltr_number":
            continue
        location = locations.get(field_key)
        if partial and field_key != "ltr_number" and location is None:
            issues.append(_location_issue(field_key, ambiguous=field_key in ambiguous))
            continue
        if location is None:
            if sections is not None and field_key in APPLICATION_FORM_LAB_FIELDS:
                raise ValueError(f"Application Form Section 2 field location not found: {field_key}")
            message = f"Application Form field location not found: {field_key}"
            if field_key in APPLICATION_FORM_CRITICAL_FIELDS:
                raise ValueError(message)
            warnings.append(message)
            continue
        table_index, row_index, label_column, value_column = location
        row = document.tables[table_index].rows[row_index]
        label = _clean(row.cells[label_column].text)
        cell = row.cells[value_column]
        old_value = _clean(cell.text)
        update = WordSection2FieldChange(
            field_key=field_key,
            label=label,
            old_value=old_value,
            new_value=new_value,
            location=(
                f"table[{table_index}].row[{row_index}].cell[{value_column}]"
            ),
        )
        if old_value == new_value:
            unchanged.append(update)
        else:
            if partial and field_key != "ltr_number":
                _update_partial_plain_cell(
                    cell, new_value, WordApplicationFormIssue(field_key, "Word could not verify this field after writing.")
                )
            else:
                _write_plain_cell(cell, new_value)
                if _clean(cell.text) != _clean(new_value):
                    raise ValueError(f"Application Form field read-back mismatch for {field_key}: Word did not retain the requested value.")
            changed.append(update)

    if changed or (structure and structure.changed):
        document.save(path)
    return WordSection2WriteResult(
        changed_fields=tuple(changed), unchanged_fields=tuple(unchanged), warnings=tuple(warnings),
        issues=tuple(issues), updated_row_numbers=structure.updated_row_numbers if structure else (),
        unchanged_row_numbers=structure.unchanged_row_numbers if structure else (),
    )


def _plain_preceding_table_heading(table) -> str:
    previous = table._tbl.getprevious()
    if previous is not None and previous.tag.endswith("}p"):
        return "".join(previous.xpath(".//w:t/text()"))
    return ""


def _plain_review_table_cells(document):
    rows = [list(_plain_table_rows(table, include_merges=True)) for table in document.tables]
    sections, _ = _plain_form_sections(document, rows, exclude_samples=True)
    return review_table_cells(rows, read=lambda cell: cell.text, identify=lambda cell: cell._tc,
                              excluded=sections.non_request_tables(), can_edit=_safe_review_cell)


def _safe_review_cell(cell):
    sensitive = {qn(f"w:{tag}") for tag in (
        "drawing", "pict", "object", "sdt", "fldSimple", "fldChar", "instrText", "hyperlink",
        "ins", "del", "commentRangeStart", "bookmarkStart", "footnoteReference",
    )}
    return (len(cell.paragraphs) == 1 and len([run for run in cell.paragraphs[0].runs if run.text]) <= 1
            and not any(node.tag in sensitive for node in cell._tc.iter()))


def _plain_form_sections(document, rows, *, exclude_samples):
    tables = document.tables
    samples = explicitly_titled_sample_tables(
        rows, lambda index: _plain_preceding_table_heading(tables[index]), lambda cell: cell.text,
    ) if exclude_samples else frozenset()
    section_rows = [row if index not in samples else () for index, row in enumerate(rows)]
    return _plain_application_form_sections(document, section_rows), samples


def _plain_application_form_sections(document, rows) -> ApplicationFormSections:
    preceding: dict[int, int] = {}
    heading = None
    index = 0
    for block in document.iter_inner_content():
        if isinstance(block, Paragraph):
            current = application_form_section_number(block.text)
            if current is not None:
                heading = current
        else:
            if heading is not None:
                preceding[index] = heading
                heading = None
            index += 1
    return ApplicationFormSections.from_tables(rows, preceding, lambda cell: cell.text)


def _plain_table_rows(table, *, include_merges=False):
    seen = set()
    for row in table.rows:
        values = [None] * row.grid_cols_before
        for cell in row.cells:
            values.append(cell if include_merges or cell._tc not in seen else None)
            seen.add(cell._tc)
        yield values


def _update_paired_plain_cell(cell, value: str, issue: WordApplicationFormIssue) -> None:
    _update_partial_plain_cell(cell, value, issue, paired=True)


def _update_partial_plain_cell(cell, value: str, issue: WordApplicationFormIssue, *, paired=False) -> None:
    normalize = paired_requirement_text if paired else _clean
    try:
        _write_plain_cell(cell, value)
        matches = normalize(cell.text) == normalize(value)
    except Exception as exc:
        raise WordApplicationFormReplayRequired(issue) from exc
    if not matches:
        raise WordApplicationFormReplayRequired(issue)


def _write_plain_cell(cell, value: str) -> None:
    """Update a cell value while retaining the first run's formatting."""
    paragraphs = cell.paragraphs
    runs = [run for paragraph in paragraphs for run in paragraph.runs]
    if runs:
        runs[0].text = value
        for run in runs[1:]:
            run.text = ""
    elif paragraphs:
        paragraphs[0].add_run(value)
    else:
        cell.text = value


def _table_rows(table) -> list[list[str]]:
    return [[_clean(cell.text) for cell in row.cells] for row in table.rows]


def _section_text(document, *, part_name: str) -> list[str]:
    values: list[str] = []
    for section in document.sections:
        part = getattr(section, part_name)
        values.extend(_clean(paragraph.text) for paragraph in part.paragraphs)
        for table in part.tables:
            for row in _table_rows(table):
                values.extend(row)
    return [value for value in values if value]


def _read_header_cell_with_com(path: Path, row: int, column: int) -> str | None:
    """Read the first matching header table cell through Microsoft Word COM."""
    try:
        import win32com.client  # type: ignore[import-not-found]
    except ImportError as exc:  # pragma: no cover - depends on Windows host
        raise OfficeAutomationUnavailable("Word COM automation requires pywin32.") from exc

    word = win32com.client.DispatchEx("Word.Application")
    document = None
    try:
        word.Visible = False
        word.DisplayAlerts = 0
        document = word.Documents.Open(
            str(path),
            PasswordDocument=OFFICE_DOCUMENT_PASSWORD,
            WritePasswordDocument=OFFICE_DOCUMENT_PASSWORD,
            ReadOnly=True,
            AddToRecentFiles=False,
        )
        for section in _com_iter(document.Sections):
            for header in _com_iter(section.Headers):
                tables = getattr(header, "Range", header).Tables
                for table in _com_iter(tables):
                    try:
                        return str(table.Cell(row, column).Range.Text)
                    except Exception:
                        continue
        return None
    finally:
        if document is not None:
            document.Close(SaveChanges=False)
        word.Quit()


def _read_table_locations_with_com(path: Path) -> tuple[WordTableLocation, ...]:
    """Return table layout metadata through Microsoft Word COM."""
    try:
        import pythoncom  # type: ignore[import-not-found]
        import win32com.client  # type: ignore[import-not-found]
    except ImportError as exc:  # pragma: no cover - depends on Windows host
        raise OfficeAutomationUnavailable("Word COM automation requires pywin32.") from exc

    wd_active_end_page_number = 3
    pythoncom.CoInitialize()
    word = None
    document = None
    try:
        word = win32com.client.DispatchEx("Word.Application")
        word.Visible = False
        word.DisplayAlerts = 0
        document = word.Documents.Open(
            str(path),
            PasswordDocument=OFFICE_DOCUMENT_PASSWORD,
            WritePasswordDocument=OFFICE_DOCUMENT_PASSWORD,
            ReadOnly=True,
            AddToRecentFiles=False,
        )
        page_counts: dict[int, int] = {}
        locations: list[WordTableLocation] = []
        for table_index, table in enumerate(_com_iter(document.Tables), start=1):
            page_number = _safe_int(table.Range.Information(wd_active_end_page_number))
            page_table_index = None
            if page_number is not None:
                page_counts[page_number] = page_counts.get(page_number, 0) + 1
                page_table_index = page_counts[page_number]
            locations.append(
                WordTableLocation(
                    table_index=table_index,
                    page_number=page_number,
                    page_table_index=page_table_index,
                    preceding_paragraph=_clean(_preceding_paragraph_text(table)),
                    text_preview=_clean(str(table.Range.Text).replace("\r", " "))[:240],
                    row_count=_safe_int(getattr(table.Rows, "Count", 0)) or 0,
                    column_count=_safe_int(getattr(table.Columns, "Count", 0)) or 0,
                )
            )
        return tuple(locations)
    finally:
        if document is not None:
            document.Close(SaveChanges=False)
        if word is not None:
            word.Quit()
        pythoncom.CoUninitialize()


def _identify_automation_server(client, prior_processes):
    processes = client.GetObject('winmgmts:').ExecQuery(
        "SELECT ProcessId, ExecutablePath, CommandLine FROM Win32_Process WHERE Name='WINWORD.EXE'")
    candidates = []
    new_count = path_count = 0
    try:
        for item in processes:
            pid = int(item.ProcessId)
            if pid in prior_processes:
                continue
            new_count += 1
            if Path(str(item.ExecutablePath or '')).name.casefold() != 'winword.exe':
                continue
            path_count += 1
            if re.search(r'/Automation\s+-Embedding', str(item.CommandLine or ''), re.I):
                candidates.append(pid)
    finally:
        # WMI can omit fields under restricted user accounts. Record which test
        # excluded candidates without retaining paths or process command lines.
        processes = item = None
        event('automation_candidates', new_processes=new_count, verified_paths=path_count, count=len(candidates))
    if len(candidates) != 1:
        raise OfficeAutomationUnavailable(
            'Cannot uniquely identify the new Word automation server; existing Word was not touched.')
    return candidates[0]


def _verify_word_window(hwnd, pid, *, probe=False):
    import win32process
    _, window_pid = win32process.GetWindowThreadProcessId(hwnd)
    event('window_pid', probe=probe, matches=window_pid == pid)
    if window_pid != pid:
        if probe:
            raise OfficeAutomationUnavailable('The private Word window does not match the new automation process.')
        raise OfficeAutomationUnavailable('The read-only report window does not match the owned Word process.')


def _release_preview_call_locals(error, document, word):
    """Keep the original exception and stack, without carrying a COM proxy out of its apartment."""
    from traceback import walk_tb

    for frame, _ in walk_tb(error.__traceback__):
        # Only completed methods on our two proxy objects can retain them as self.
        if frame.f_code.co_varnames[:1] != ('self',):
            continue
        owner = frame.f_locals.get('self')
        if owner is not None and (owner is document or owner is word):
            frame.clear()
            # CPython before 3.13 caches f_locals until it is next requested.
            _ = frame.f_locals


def _export_pdf_with_com(source_path: Path, output_pdf_path: Path, *, on_owned_word=None) -> None:
    """Export through an isolated, owned instance when called by the report renderer."""
    source, output = source_path.resolve(), output_pdf_path.resolve()
    with phase('com_initialize', call='CoInitialize'):
        try:
            import pythoncom
            import win32com.client
        except ImportError as exc:  # pragma: no cover - depends on Windows host
            raise OfficeAutomationUnavailable("Word COM automation requires pywin32.") from exc
        pythoncom.CoInitialize()

    word = document = None
    owned_word = on_owned_word is None
    close_first = wait_after_word_quit()
    old_options = {}
    primary = cleanup_error = None

    def cleanup(name, action, **fields):
        nonlocal cleanup_error
        try:
            with phase(name, **fields):
                action()
        except Exception as exc:
            _release_preview_call_locals(exc, document, word)
            if cleanup_error is None:
                cleanup_error = exc

    def quit_application():
        nonlocal word
        word.Quit()
        # Drop the last application proxy before writing teardown diagnostics.
        word = None

    try:
        if on_owned_word:
            with phase('process_identification', call='EnumProcesses'):
                import win32process
                prior_processes = set(win32process.EnumProcesses())
        with phase('word_dispatch', call='DispatchEx'):
            word = win32com.client.DispatchEx("Word.Application")
        if on_owned_word:
            with phase('process_identification', call='WMI.ExecQuery'):
                pid = _identify_automation_server(win32com.client, prior_processes)
                if word.Documents.Count != 0:
                    raise OfficeAutomationUnavailable('Unexpected documents in the automation instance; no report was opened.')
        if on_owned_word:
            # Do not arm Close, Quit or timeout termination until the COM window
            # and the newly created automation server agree.
            with phase('word_window_verification', call='Documents.Add', probe=True):
                document = word.Documents.Add(Visible=False)
                _verify_word_window(int(document.Windows.Item(1).Hwnd), pid, probe=True)
                owned_word = True
                event('word_owned', owned_pid=pid)
            with phase('process_identification', call='OpenProcess'):
                on_owned_word(pid)
            event('word_environment', **word_info(word))
            with phase('close_probe', call='Document.Close'):
                document.Close(SaveChanges=False)
                document = None
        with phase('word_options'):
            word.Visible = False
            word.DisplayAlerts = 0
            word.AutomationSecurity = 3
            for option in ('UpdateLinksAtOpen', 'UpdateLinksAtPrint', 'UpdateFieldsAtPrint'):
                event('setting_option', option=option)
                old_options[option] = getattr(word.Options, option)
                setattr(word.Options, option, False)
        event('open_options', read_only=True, open_password_mode='document', add_to_recent_files=False)
        with phase('document_open', call='Documents.Open'):
            document = word.Documents.Open(str(source), False, True, False, OFFICE_DOCUMENT_PASSWORD)
        if on_owned_word:
            try:
                with phase('word_window_verification', call='Window.Hwnd', probe=False):
                    _verify_word_window(int(document.Windows.Item(1).Hwnd), pid)
                with phase('document_identity', call='Document.FullName'):
                    same_file = source.samefile(document.FullName)
                    event('opened_input', matches=same_file)
                    if not same_file:
                        raise OfficeAutomationUnavailable('Word opened a different document.')
            except Exception:
                # Losing proof also revokes timeout termination, even if releasing the handle fails.
                owned_word = False
                cleanup('release_handle', lambda: on_owned_word(None))
                raise
            with phase('document_identity', call='Document.ReadOnly'):
                read_only = bool(document.ReadOnly)
                event('open_readback', read_only=read_only)
                if not read_only:
                    raise OfficeAutomationUnavailable('Word did not open the expected read-only report copy.')
        with phase('repaginate', call='Document.Repaginate'):
            document.Repaginate()
        try:
            with phase('export', call='Document.ExportAsFixedFormat'):
                wd_export_format_pdf = 17
                document.ExportAsFixedFormat(str(output), wd_export_format_pdf, False)
        finally:
            if on_owned_word:
                event('after_export', file=snapshot(output, kind='pdf'))
        if on_owned_word and not close_first:
            observe_pdf_output(output, pump_events=lambda: pythoncom.PumpWaitingMessages())
    except BaseException as exc:
        primary = exc
        _release_preview_call_locals(exc, document, word)
        raise
    finally:
        if document is not None and owned_word:
            cleanup('close', lambda: document.Close(SaveChanges=False), call='Document.Close')
            if on_owned_word:
                event('after_close', file=snapshot(output, kind='pdf'))
        # Release the document proxy while its COM server can still answer.
        document = None
        if word is not None and owned_word and on_owned_word:
            try:
                with phase('quit_ownership', call='Documents.Count'):
                    if word.Documents.Count != 0:
                        raise OfficeAutomationUnavailable('Unexpected Word documents remain. Quit was skipped.')
            except Exception as exc:
                owned_word = False
                _release_preview_call_locals(exc, document, word)
                if cleanup_error is None:
                    cleanup_error = exc
                cleanup('release_handle', lambda: on_owned_word(None))
        for option, value in old_options.items():
            cleanup('restore_options', lambda: setattr(word.Options, option, value), option=option)
        if word is not None and owned_word:
            cleanup('quit', quit_application, call='Application.Quit')
        elif word is not None:
            event('quit_not_run', status='skipped', reason='ownership_not_verified')
        word = None
        if owned_word and on_owned_word:
            event('after_quit', file=snapshot(output, kind='pdf'))
        cleanup('com_uninitialize', pythoncom.CoUninitialize, call='CoUninitialize')
        if primary is None and cleanup_error is not None:
            raise cleanup_error
    if on_owned_word:
        if close_first:
            observe_pdf_output(output)
        with phase('verify_output'):
            # Some exporters do not release the finished file until Close/Quit.
            # A fresh output, then a full PDF parse by WordReportPreview, are mandatory.
            require_word_output_after_close(output, WORD_PDF_SIGNATURE, method="ExportAsFixedFormat")


def _convert_legacy_doc_to_docx_with_com(source_path: Path, output_path: Path) -> None:
    """Convert a legacy Word `.doc` file to `.docx` through Microsoft Word COM."""
    try:
        import pythoncom  # type: ignore[import-not-found]
        import win32com.client  # type: ignore[import-not-found]
    except ImportError as exc:  # pragma: no cover - depends on Windows host
        raise OfficeAutomationUnavailable("Word COM automation requires pywin32.") from exc

    source = source_path.resolve()
    output = output_path.resolve()
    wd_format_xml_document = 16
    pythoncom.CoInitialize()
    word = None
    document = None
    try:
        word = win32com.client.DispatchEx("Word.Application")
        word.Visible = False
        word.DisplayAlerts = 0
        document = word.Documents.Open(
            str(source),
            PasswordDocument=OFFICE_DOCUMENT_PASSWORD,
            WritePasswordDocument=OFFICE_DOCUMENT_PASSWORD,
            ReadOnly=True,
            AddToRecentFiles=False,
        )
        document.SaveAs2(str(output), FileFormat=wd_format_xml_document)
    finally:
        if document is not None:
            document.Close(SaveChanges=False)
        if word is not None:
            word.Quit()
        pythoncom.CoUninitialize()


def _preceding_paragraph_text(table) -> str:
    try:
        paragraph_range = table.Range.Duplicate
        paragraph_range.Start = max(0, int(table.Range.Start) - 1)
        paragraph_range.End = int(table.Range.Start)
        paragraph_range.MoveStart(Unit=4, Count=-1)
        return str(paragraph_range.Text)
    except Exception:
        return ""


def _safe_int(value: object) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _com_iter(collection) -> list[object]:
    count = int(getattr(collection, "Count", 0))
    return [collection.Item(index) for index in range(1, count + 1)]


def _read_header_cell_with_python_docx(path: Path, row: int, column: int) -> str | None:
    """Read the first matching header table cell through python-docx."""
    document = Document(path)
    row_index = row - 1
    column_index = column - 1
    for section in document.sections:
        for header in (section.header, section.first_page_header, section.even_page_header):
            for table in header.tables:
                if len(table.rows) <= row_index:
                    continue
                cells = table.rows[row_index].cells
                if len(cells) <= column_index:
                    continue
                return cells[column_index].text
    return None


def _raw_text(
    paragraphs: list[str],
    tables: list[list[list[str]]],
    headers: list[str],
    footers: list[str],
) -> str:
    lines: list[str] = []
    lines.extend(headers)
    lines.extend(paragraphs)
    for table in tables:
        for row in table:
            lines.append(" | ".join(cell for cell in row if cell))
    lines.extend(footers)
    return "\n".join(line for line in lines if line)


def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", value.replace("\x07", " ")).strip()


def _locate_labeled_fields(
    document,
    fields: dict[str, str],
    aliases_by_field: dict[str, tuple[str, ...]],
    *,
    next_row_fields: set[str] | None = None,
    excluded_tables: frozenset[int] = frozenset(),
    allow_legacy_fallbacks: bool = True,
    sections: ApplicationFormSections | None = None,
    ambiguous: set[str] | None = None,
) -> dict[str, tuple[int, int, int, int]]:
    locations: dict[str, tuple[int, int, int, int]] = {}
    legacy_personnel: dict[str, tuple[int, int, int, int]] = {}
    requested = set(fields)
    next_row_fields = next_row_fields or set()

    physical_targets = {}

    def register(key, location, target_cell):
        if ambiguous is not None:
            previous_owner = physical_targets.setdefault(target_cell._tc, key)
            if previous_owner != key:
                ambiguous.update((previous_owner, key))
            if key in locations and locations[key] != location:
                ambiguous.add(key)
        locations[key] = location

    for table_index, table in enumerate(document.tables):
        if table_index in excluded_tables:
            continue
        if len(table.rows) == 1:
            heading_field = application_form_heading_field(_plain_preceding_table_heading(table))
            heading_fields = requested if ambiguous is not None else requested - locations.keys()
            if heading_field in heading_fields and len(table.rows[0].cells) == 1:
                register(heading_field, (table_index, 0, 0, 0), table.rows[0].cells[0])
        for row_index, row in enumerate(table.rows):
            cells = row.cells
            for column_index, cell in enumerate(cells):
                eligible = requested.copy() if ambiguous is not None else requested - locations.keys()
                if sections is not None:
                    if column_index and cell._tc is cells[column_index - 1]._tc:
                        continue
                    if sections.permits_lab_field(table_index, row_index):
                        eligible |= requested & APPLICATION_FORM_LAB_FIELDS
                    else:
                        eligible -= APPLICATION_FORM_LAB_FIELDS
                field_key = _field_key_for_label(
                    cell.text,
                    eligible,
                    aliases_by_field,
                )
                if field_key is None and "request_date" in eligible and (
                    normalize_label(cell.text) == "date"
                    and _field_key_for_label(cells[0].text, {"requested_by"}, APPLICATION_FORM_FIELD_LABELS)
                ):
                    field_key = "request_date"
                if field_key is None:
                    continue
                value_column = _value_column(cells, column_index)
                adjacent_text = cells[value_column].text if value_column is not None else None
                if field_key in next_row_fields and application_value_is_below(field_key, adjacent_text):
                    if row_index + 1 >= len(table.rows):
                        continue
                    value_cells = table.rows[row_index + 1].cells
                    if column_index >= len(value_cells):
                        continue
                    target = value_cells[column_index]
                    if target._tc is cell._tc or is_application_form_label(target.text):
                        continue
                    register(field_key, (table_index, row_index + 1, column_index, column_index), target)
                    continue
                if value_column is None or is_application_form_label(adjacent_text or ""):
                    continue
                location = (table_index, row_index, column_index, value_column)
                if normalize_label(cell.text) == "tested by":
                    # Equipment tables use "Tested By | Date" as adjacent column headers.
                    if normalize_label(cells[value_column].text) != "date":
                        legacy_personnel.setdefault(field_key, location)
                elif ambiguous is None and field_key in locations and field_key in APPLICATION_FORM_LAB_FIELDS:
                    raise ValueError(f"Application Form Section 2 field location is ambiguous: {field_key}")
                else:
                    register(field_key, location, cells[value_column])
    if ambiguous:
        if "ltr_number" in ambiguous:
            raise ValueError("Application Form LTR field location is ambiguous.")
        locations = {key: location for key, location in locations.items() if key not in ambiguous}
    return (legacy_personnel | locations) if allow_legacy_fallbacks else locations


def _field_key_for_label(
    label: str,
    candidates: set[str],
    aliases_by_field: dict[str, tuple[str, ...]],
) -> str | None:
    normalized = normalize_label(label)
    if not normalized:
        return None
    for field_key in candidates:
        aliases = aliases_by_field[field_key]
        normalized_aliases = {normalize_label(alias) for alias in aliases}
        if normalized in normalized_aliases:
            return field_key
    return None


def _value_column(cells, label_column: int) -> int | None:
    # python-docx repeats a merged cell at every grid column it spans.
    label_cell = cells[label_column]._tc
    for index in range(label_column + 1, len(cells)):
        if cells[index]._tc is not label_cell:
            return index
    return None
