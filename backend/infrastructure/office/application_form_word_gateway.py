"""Application Form Word write-back helpers for visible Word form fields."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from datetime import datetime
from hashlib import sha256
from io import BytesIO
import logging
import os
from pathlib import Path
from time import perf_counter
from zipfile import BadZipFile, ZipFile

from backend.domain.test_requirement import TestRequirementRow
from backend.infrastructure.office.application_form_header_ltr_xml import (
    normalize_header_ltr_layout,
)
from backend.infrastructure.office.application_form_word_session import (
    ApplicationFormWordSession,
)
from backend.infrastructure.office.application_form_word_header import (
    header_ltr_is_normalized as _header_ltr_is_normalized,
    header_ltr_visible_value as _header_ltr_visible_value,
    replace_header_ltr_value as _replace_header_ltr_value,
    write_header_ltr_with_com as _write_header_ltr_with_com,
    write_header_table_ltr as _write_header_table_ltr,
)
from backend.infrastructure.office.models import (
    OfficeTimingSnapshot,
    WordApplicationFormIssue,
    WordApplicationFormReplayRequired,
    WordSection2FieldChange,
    WordSection2WriteResult,
)
from backend.infrastructure.office.application_form_word_mapping import (
    APPLICATION_FORM_CRITICAL_FIELDS,
    APPLICATION_FORM_FIELD_LABELS,
    OPTIONAL_WORD_FIELD_WARNING_PREFIX,
    APPLICATION_FORM_LAB_FIELDS,
)
from backend.infrastructure.office.application_form_word_sample_table import (
    apply_application_form_tables, explicitly_titled_sample_tables, paired_requirement_text,
)
from backend.infrastructure.office.application_form_word_targets import (
    com_application_form_rows,
    com_application_form_sections,
    com_iter,
    com_preceding_table_heading,
    ApplicationFormWordTargetIndex,
    clean_word_text,
    com_clean as _com_clean,
    label_matches_aliases,
    normalize_label,
    _find_location_in_business_unit_table as _indexed_location_in_business_unit_table,
)


logger = logging.getLogger(__name__)


def write_application_form_fields_with_com(
    path: Path,
    fields: dict[str, str],
    *,
    word_session: ApplicationFormWordSession | None = None,
    sample_rows: tuple[dict[str, str], ...] | None = None,
    skip_issues: tuple[WordApplicationFormIssue, ...] = (),
    test_requirement_rows: tuple[TestRequirementRow, ...] | None = None,
) -> WordSection2WriteResult:
    """Write Application Form fields through Word COM and verify visible values."""
    gateway_started = perf_counter()
    owns_session = word_session is None
    session = word_session or ApplicationFormWordSession()
    session_entered = False
    document = None
    result: WordSection2WriteResult | None = None
    timings: dict[str, float] = {}
    trace_save = False
    partial = sample_rows == ()
    issue_by_target = {(issue.field_key, issue.row_number): issue for issue in skip_issues} if partial else {}
    issues = list(issue_by_target.values())
    ltr_value = _field_value(fields, "ltr_number")
    if ltr_value:
        started = perf_counter()
        normalize_header_ltr_layout(path, ltr_value)
        timings["header_xml_pre_normalize"] = perf_counter() - started
    try:
        if owns_session:
            started = perf_counter()
            session.__enter__()
            timings["word_dispatch"] = perf_counter() - started
            session_entered = True
        started = perf_counter()
        document = session.open_document(path)
        timings["document_open"] = perf_counter() - started
        changed: list[WordSection2FieldChange] = []
        unchanged: list[WordSection2FieldChange] = []
        warnings: list[str] = []

        if ltr_value:
            started = perf_counter()
            _append_verified_change(
                _write_header_ltr_with_com(document, ltr_value),
                changed,
                unchanged,
            )
            timings["header_ltr_com_write"] = perf_counter() - started

        full_form = sample_rows is not None
        started = perf_counter()
        sections = None
        structure = None
        titled_samples = frozenset()
        if full_form:
            tables = com_iter(document.Tables)
            rows = [com_application_form_rows(table) for table in tables]
            sections, titled_samples = _form_sections(document, tables, rows, exclude_samples=partial)
            update_partial_cell = _update_partial_com_cell if partial else None
            if partial and test_requirement_rows is not None:
                update_partial_cell = _update_paired_com_cell
            structure = apply_application_form_tables(
                rows, fields, sample_rows or (), read_cell=_visible_com_value, write_cell=_write_com_cell_value,
                excluded_tables=sections.non_request_tables() | titled_samples,
                update_partial_cell=update_partial_cell,
                skip_rows=frozenset(row for key, row in issue_by_target if key == "tests_and_specifications" and row is not None),
                cell_identity=_com_cell_identity,
                test_requirement_rows=test_requirement_rows,
                read_paired_cell=_visible_com_text,
            )
        if structure is not None:
            issues.extend(structure.issues)
        handled = structure.handled_fields if structure else frozenset()
        field_keys = {key for key, value in fields.items() if key != "ltr_number" and key not in handled and str(value).strip()}
        target_index = ApplicationFormWordTargetIndex.build(
            document, field_keys=field_keys,
            excluded_tables=titled_samples | (structure.table_indices if structure else frozenset()),
            allow_legacy_fallbacks=not full_form, sections=sections, partial=partial,
        )
        timings["target_index_build"] = perf_counter() - started

        started = perf_counter()
        physical_targets = {
            key: _com_cell_identity(target.cell)
            for key in field_keys
            if partial and (target := target_index.target_for(key)) is not None
        }
        repeated_targets = Counter(physical_targets.values())
        for field_key, new_value in fields.items():
            if field_key not in field_keys or (field_key, None) in issue_by_target:
                continue
            target = target_index.target_for(field_key)
            if partial and (target is None or repeated_targets[physical_targets.get(field_key)] > 1):
                ambiguous = field_key in target_index.ambiguous or target is not None
                issues.append(_location_issue(field_key, ambiguous=ambiguous))
                continue
            if target is None:
                if full_form and field_key in APPLICATION_FORM_LAB_FIELDS:
                    raise ValueError(f"Application Form Section 2 field location not found: {field_key}")
                _handle_missing_field(field_key, warnings)
                continue
            old_value = _visible_com_value(target.cell)
            if _field_value_matches(field_key, old_value, str(new_value)):
                unchanged.append(
                    WordSection2FieldChange(
                        field_key,
                        target.label,
                        old_value,
                        str(new_value),
                        target.location,
                    )
                )
                continue
            if partial:
                issue = WordApplicationFormIssue(field_key, "Word could not verify this field after writing.")
                refusal = _update_partial_com_cell(target.cell, str(new_value), issue, old_value=old_value)
                if refusal:
                    issues.append(replace(issue, reason=refusal))
                    continue
                changed.append(WordSection2FieldChange(
                    field_key, target.label, old_value, str(new_value), target.location
                ))
                continue
            optional_full_form_field = full_form and field_key not in APPLICATION_FORM_CRITICAL_FIELDS
            if optional_full_form_field:
                refusal = _legacy_text_input_refusal(target.cell, str(new_value))
                if refusal:
                    warnings.append(_optional_word_field_warning(field_key, refusal))
                    continue
            write_warning = _write_com_cell_value(target.cell, str(new_value))
            visible_value = _visible_com_value(target.cell)
            if write_warning:
                if full_form:
                    if optional_full_form_field and visible_value == old_value:
                        refusal = _known_prewrite_refusal(write_warning)
                        if refusal:
                            warnings.append(_optional_word_field_warning(field_key, refusal))
                            continue
                    raise ValueError(f"{field_key}: {write_warning}")
                _handle_field_warning(field_key, f"{field_key}: {write_warning}", warnings)
                continue
            if not _field_value_matches(field_key, visible_value, str(new_value)):
                message = f"Application Form field read-back mismatch for {field_key}: Word did not retain the requested value."
                if full_form:
                    raise ValueError(message)
                _handle_field_warning(field_key, message, warnings)
                continue
            changed.append(
                WordSection2FieldChange(
                    field_key,
                    target.label,
                    old_value,
                    str(new_value),
                    target.location,
                )
            )
        timings["field_write_and_readback"] = perf_counter() - started

        if changed or (structure and structure.changed):
            if partial:
                trace_save = True
                _log_body_fingerprint(path, "before_save")
                logger.info("Application Form Word Save starting working=%s", path)
            started = perf_counter()
            document.Save()
            timings["document_save"] = perf_counter() - started
            if partial:
                logger.info("Application Form Word Save returned working=%s elapsed_ms=%.0f",
                            path, timings["document_save"] * 1000)
                _log_body_fingerprint(path, "after_save")
        result = WordSection2WriteResult(
            changed_fields=tuple(changed),
            unchanged_fields=tuple(unchanged),
            warnings=tuple(warnings),
            timings=OfficeTimingSnapshot.from_seconds(timings),
            issues=tuple(issues),
            updated_row_numbers=structure.updated_row_numbers if structure else (),
            unchanged_row_numbers=structure.unchanged_row_numbers if structure else (),
        )
    finally:
        close_quit_started = perf_counter()
        close_error: BaseException | None = None
        if document is not None:
            started = perf_counter()
            try:
                session.close_document(document, save=False)
            except BaseException as exc:
                close_error = exc
            finally:
                timings["document_close"] = perf_counter() - started
            if trace_save and close_error is None:
                _log_body_fingerprint(path, "after_close")
        if owns_session and session_entered:
            started = perf_counter()
            quit_error: BaseException | None = None
            try:
                session.__exit__(None, None, None)
            except BaseException as exc:
                quit_error = exc
            finally:
                timings["word_quit"] = perf_counter() - started
        if document is not None or (owns_session and session_entered):
            timings["document_close_quit"] = perf_counter() - close_quit_started
        if close_error is not None:
            raise close_error
        if owns_session and session_entered and quit_error is not None:
            raise quit_error
    if ltr_value:
        started = perf_counter()
        normalize_header_ltr_layout(path, ltr_value)
        timings["header_xml_post_normalize"] = perf_counter() - started
    timings["gateway_total"] = perf_counter() - gateway_started
    if result is not None:
        result = replace(result, timings=OfficeTimingSnapshot.from_seconds(timings))
    if result is None:  # pragma: no cover - defensive guard
        raise RuntimeError("Application Form Word write-back did not produce a result.")
    return result


def _log_body_fingerprint(path: Path, phase: str) -> None:
    try:
        with _open_working_copy_for_trace(path) as stream:
            info = os.fstat(stream.fileno())
            snapshot = stream.read()
        # Release the file handle before decompressing or hashing the body.
        with ZipFile(BytesIO(snapshot)) as package:
            body_sha256 = sha256(package.read("word/document.xml")).hexdigest()
    except Exception as exc:
        # Word can lock the file or replace it while saving. A failed sample
        # must not interfere with Save, Close, or the existing disk verification.
        logger.info("Application Form Word body fingerprint phase=%s working=%s status=unavailable "
                    "error=%s errno=%s winerror=%s",
                    phase, path, type(exc).__name__, getattr(exc, "errno", None), getattr(exc, "winerror", None))
        return
    logger.info("Application Form Word body fingerprint phase=%s working=%s status=readable "
                "body_sha256=%s bytes=%s mtime_ns=%s file_id=%s",
                phase, path, body_sha256, info.st_size, info.st_mtime_ns, info.st_ino)


def _open_working_copy_for_trace(path: Path):
    if os.name != "nt":
        return path.open("rb")
    import ctypes
    import msvcrt
    import pywintypes
    import win32con
    import win32file

    # Do not prevent Word from writing or replacing the file during sampling.
    share = win32con.FILE_SHARE_READ | win32con.FILE_SHARE_WRITE | win32con.FILE_SHARE_DELETE
    try:
        handle = win32file.CreateFile(str(path), win32con.GENERIC_READ, share, None,
                                      win32con.OPEN_EXISTING, win32con.FILE_ATTRIBUTE_NORMAL, None)
    except pywintypes.error as exc:
        raise ctypes.WinError(exc.winerror) from exc
    try:
        descriptor = msvcrt.open_osfhandle(int(handle), os.O_RDONLY | os.O_BINARY)
    except BaseException:
        handle.Close()
        raise
    handle.Detach()
    return os.fdopen(descriptor, "rb")


def _form_sections(document, tables, rows, *, exclude_samples):
    samples = explicitly_titled_sample_tables(
        rows, lambda index: com_preceding_table_heading(tables[index]), lambda cell: _com_clean(cell.Range.Text),
    ) if exclude_samples else frozenset()
    section_rows = [row if index not in samples else () for index, row in enumerate(rows)]
    return com_application_form_sections(document, tables, rows=section_rows), samples


def read_saved_lab_values_with_com(path: Path, keys: set[str]) -> dict[str, str]:
    """Resolve the lab targets again in the saved document, in a fresh read-only Word session."""
    with ApplicationFormWordSession() as session:
        document = session.open_document(path, read_only=True)
        opened = Path(str(document.FullName))
        logging.getLogger(__name__).info("Application Form Word read-only open requested=%s opened=%s", path, opened)
        if opened.resolve() != path.resolve():
            raise ValueError("Word opened a different document during Section 2 verification.")
        tables = com_iter(document.Tables)
        rows = [com_application_form_rows(table) for table in tables]
        sections, samples = _form_sections(document, tables, rows, exclude_samples=True)
        index = ApplicationFormWordTargetIndex.build(
            document, field_keys=keys, excluded_tables=samples, allow_legacy_fallbacks=False,
            sections=sections, partial=True,
        )
        targets = index.targets
        owners = Counter(_com_cell_identity(target.cell) for target in targets.values())
        return {key: _visible_com_value(target.cell) for key, target in targets.items()
                if owners[_com_cell_identity(target.cell)] == 1}


def drop_duplicate_application_form_aliases(fields: dict[str, str]) -> None:
    """Remove duplicate alias keys once the canonical write key is present."""
    for canonical, aliases in {
        "requested_by": ("requester",),
        "location": ("manufacturing_site",),
        "project_leader": ("assigned_personnel",),
    }.items():
        if fields.get(canonical):
            for alias in aliases:
                fields.pop(alias, None)


def application_form_requires_com(path: Path) -> bool:
    """Return true when a DOCX contains Word form structures requiring COM."""
    try:
        with ZipFile(path) as package:
            for name in package.namelist():
                if not name.startswith("word/") or not name.endswith(".xml"):
                    continue
                content = package.read(name).decode("utf-8", errors="ignore")
                if "<w:sdt" in content or "<w:ffData" in content:
                    return True
                if name.startswith("word/header") and "Lab Test Request Number" in content:
                    return True
    except (BadZipFile, OSError):
        return False
    return False


def _find_location_in_business_unit_table(table, table_index: int):
    """Find the last value cell in the observed Business Unit row shape."""
    target = _indexed_location_in_business_unit_table(table, table_index)
    if target is None:
        return None
    return target.cell, target.label, target.location


def _visible_com_value(cell) -> str:
    return _com_clean(_visible_com_text(cell))


def _visible_com_text(cell) -> str:
    """Read control content without erasing Word line boundaries."""
    for name, method in (("ContentControls", "Range"), ("FormFields", "Result")):
        controls = getattr(cell.Range, name, None)
        if int(getattr(controls, "Count", 0) or 0) == 1:
            control = controls.Item(1)
            if name == "ContentControls":
                if bool(getattr(control, "ShowingPlaceholderText", False)):
                    return ""
                if int(getattr(control, "Type", -1)) == 8:
                    return "Yes" if bool(control.Checked) else "No"
                return str(getattr(control.Range, "Text", "") or "")
            if int(getattr(control, "Type", -1)) == 71:
                return "Yes" if bool(control.CheckBox.Value) else "No"
            return str(getattr(control, method, "") or "")
    return str(cell.Range.Text or "")


def _location_issue(field_key: str, *, ambiguous: bool) -> WordApplicationFormIssue:
    reason = "The Word field has more than one possible target." if ambiguous else "No matching editable Word field was found."
    return WordApplicationFormIssue(field_key, reason)


def _com_cell_identity(cell) -> object:
    start = getattr(cell.Range, "Start", None)
    return ("range", start) if start is not None else ("object", id(cell))


def _update_paired_com_cell(cell, value: str, issue: WordApplicationFormIssue) -> str | None:
    return _update_partial_com_cell(cell, value, issue, paired=True)


def _update_partial_com_cell(
    cell, value: str, issue: WordApplicationFormIssue, *, old_value=None, paired=False,
) -> str | None:
    read = _visible_com_text if paired else _visible_com_value
    original = read(cell) if old_value is None else old_value
    refusal = _legacy_text_input_refusal(cell, value)
    if refusal:
        return refusal
    try:
        warning = _write_com_cell_value(cell, value)
        visible = read(cell)
    except Exception as exc:
        raise WordApplicationFormReplayRequired(issue) from exc
    if warning and visible == original:
        refusal = _known_prewrite_refusal(warning)
        if refusal:
            return refusal
    matches = (paired_requirement_text(visible) == paired_requirement_text(value) if paired else
               _field_value_matches(issue.field_key, visible, value))
    if warning or not matches:
        raise WordApplicationFormReplayRequired(issue)
    return None


def _legacy_text_input_refusal(cell, value: str) -> str | None:
    cell_range = cell.Range
    if int(getattr(getattr(cell_range, "ContentControls", None), "Count", 0) or 0):
        return None
    form_fields = getattr(cell_range, "FormFields", None)
    if int(getattr(form_fields, "Count", 0) or 0) != 1:
        return None
    field = form_fields.Item(1)
    if int(getattr(field, "Type", -1)) != 70:  # wdFieldFormTextInput
        return None
    text_input = getattr(field, "TextInput", None)
    max_length = int(getattr(text_input, "MaxLength", 0) or 0)
    if max_length > 0 and len(value) > max_length:
        return f"The Word field allows at most {max_length} characters."
    if int(getattr(text_input, "Type", -1)) == 1:  # wdNumberText
        # Leave numeric punctuation and exponent notation to Word's locale and readback.
        if any(char.isalpha() and char not in "eE" for char in value):
            return "The Word field requires a number."
    return None


def _known_prewrite_refusal(warning: str) -> str | None:
    if warning in {
        "Multiple Word controls share the target cell.",
        "Multiple legacy fields share the target cell.",
        "Word content control is locked.",
    }:
        return warning
    for prefix, reason in (
        ("Unsupported Word content control type:", "The Word control type is unsupported."),
        ("Unsupported Word form field type:", "The legacy Word field type is unsupported."),
        ("Checkbox value is not boolean:", "The requested value cannot be used for a Word checkbox."),
        ("Dropdown value is not available:", "The requested value is unavailable in the Word dropdown."),
    ):
        if warning.startswith(prefix):
            return reason
    return None


def _optional_word_field_warning(field_key: str, reason: str) -> str:
    label = APPLICATION_FORM_FIELD_LABELS[field_key][0].capitalize()
    return f"{OPTIONAL_WORD_FIELD_WARNING_PREFIX}{label}. {reason}"


def _write_com_cell_value(cell, value: str) -> str | None:
    """Write a visible value into a COM Word cell."""
    content_controls = getattr(cell.Range, "ContentControls", None)
    count = int(getattr(content_controls, "Count", 0) or 0)
    if count:
        return _write_content_control_value(content_controls.Item(1), value) if count == 1 else "Multiple Word controls share the target cell."

    form_fields = getattr(cell.Range, "FormFields", None)
    count = int(getattr(form_fields, "Count", 0) or 0)
    if count:
        return _write_form_field_value(form_fields.Item(1), value) if count == 1 else "Multiple legacy fields share the target cell."

    target = cell.Range
    duplicate = getattr(target, "Duplicate", None)
    if duplicate is not None:
        duplicate.End -= 1  # Keep the end-of-cell marker and table layout.
        target = duplicate
    target.Text = value
    return None


def _write_content_control_value(control, value: str) -> str | None:
    """Write a value into one Word content control."""
    if bool(getattr(control, "LockContents", False)):
        return "Word content control is locked."
    control_type = int(getattr(control, "Type", -1))
    if control_type in {0, 1, 6}:
        control.Range.Text = value
        return None
    if control_type == 3:
        if _select_dropdown_value(control, value):
            return None
        control.Range.Text = value
        return None
    if control_type == 4:
        if _select_dropdown_value(control, value):
            return None
        return f"Dropdown value is not available: {value}"
    if control_type == 8:
        boolean = _to_bool(value)
        if boolean is None:
            return f"Checkbox value is not boolean: {value}"
        control.Checked = boolean
        return None
    return f"Unsupported Word content control type: {control_type}"


def _write_form_field_value(field, value: str) -> str | None:
    """Write a value into one legacy Word form field."""
    field_type = int(getattr(field, "Type", -1))
    if field_type == 70:
        field.Result = value
        return None
    if field_type == 71:
        boolean = _to_bool(value)
        if boolean is None:
            return f"Checkbox value is not boolean: {value}"
        field.CheckBox.Value = boolean
        return None
    return f"Unsupported Word form field type: {field_type}"


def _select_dropdown_value(control, value: str) -> bool:
    """Select a dropdown/combobox entry by visible text."""
    entries = getattr(control, "DropdownListEntries", None)
    if entries is None:
        return False
    expected = normalize_label(value)
    for index in range(1, int(getattr(entries, "Count", 0) or 0) + 1):
        entry = entries.Item(index)
        text = str(getattr(entry, "Text", "") or "")
        if normalize_label(text) == expected:
            entry.Select()
            return True
    return False


def _append_verified_change(
    update: WordSection2FieldChange,
    changed: list[WordSection2FieldChange],
    unchanged: list[WordSection2FieldChange],
) -> None:
    if _body_value_matches(update.old_value, update.new_value):
        unchanged.append(update)
    else:
        changed.append(update)


def _handle_missing_field(field_key: str, warnings: list[str]) -> None:
    _handle_field_warning(
        field_key,
        f"Application Form field location not found: {field_key}",
        warnings,
    )


def _handle_field_warning(field_key: str, message: str, warnings: list[str]) -> None:
    if field_key in APPLICATION_FORM_CRITICAL_FIELDS:
        raise ValueError(message)
    warnings.append(message)


def _field_value(fields: dict[str, str], *keys: str) -> str:
    """Return the first non-empty field value for any key."""
    for key in keys:
        value = str(fields.get(key, "") or "").strip()
        if value:
            return value
    return ""


def _header_value_matches(actual: str, expected: str) -> bool:
    return _body_value_matches(actual, expected)


def _field_value_matches(field_key: str, actual: str, expected: str) -> bool:
    """Compare a visible field value, allowing Word date-control display formats."""
    if _body_value_matches(actual, expected):
        return True
    if field_key not in {"received_date", "estimated_completion_date", "request_date", "requested_completion_date"}:
        return False
    actual_date = _parse_date_value(actual)
    expected_date = _parse_date_value(expected)
    return actual_date is not None and actual_date == expected_date


def _body_value_matches(actual: str, expected: str) -> bool:
    return clean_word_text(actual).casefold() == clean_word_text(expected).casefold()


def _parse_date_value(value: str):
    text = clean_word_text(value)
    for date_format in ("%d %b %Y", "%Y-%m-%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(text, date_format).date()
        except ValueError:
            continue
    return None


def _to_bool(value: str) -> bool | None:
    """Normalize common business boolean text."""
    normalized = normalize_label(value)
    if normalized in {"yes", "y", "true", "1", "checked"}:
        return True
    if normalized in {"no", "n", "false", "0", "unchecked"}:
        return False
    return None
