"""Chapter 7 equipment review. Only report facts, never suggestions, support delivery."""
from dataclasses import replace
import re

from backend.application.equipment_report_update_service import (
    EquipmentListReportRow, normalize_equipment_id, resolve_equipment_rows,
)
from backend.domain.report_authoring import ReportAuthoringConflict, ReportSource
from backend.domain.report_equipment import (
    calibration_check, candidate_types, missing_equipment_id, missing_equipment_types, test_period,
)
from backend.infrastructure.office.equipment_report_table import HEADERS
from backend.infrastructure.office.report_authoring.chapters import WordChapters
from backend.infrastructure.office.report_authoring.word_headers import HEADER_ID
from backend.application.tools_service import ToolsError


def _period(sections, edits=None):
    values = edits or {}
    return "\n".join(
        values.get(b.get("id"), b["text"]).strip() for c in sections if c["number"] == 0 for b in c["blocks"]
        if b.get("field_key") == "dates_tested" and b.get("header_area") == "first"
    )


def _rows(sections, *, protect_layout=False):
    headers = [v.casefold() for v in HEADERS]
    tables = [b for c in sections if c["number"] == 7 for b in c["blocks"]
              if b.get("kind") == "table" and b["rows"]
              and [" ".join(v.split()).casefold() for v in b["rows"][0]] == headers]
    if len(tables) != 1:
        return []
    table = tables[0]
    if protect_layout:
        for index, row in enumerate(table["rows"][1:], 1):
            if not any(v.strip() for v in row):
                continue
            if len(row) != 5 or any(c["merge"] or c["span"] != 1 for c in table["layout"][index]):
                raise ValueError("Check the merged or incomplete rows in the Chapter 7 equipment table.")
    return [[v.strip() for v in r] for r in table["rows"][1:] if any(v.strip() for v in r)]


def equipment_advisory(sections, steps) -> str:
    """One optional reminder for the selected report scope, independent of release blockers."""
    rows = _rows(sections)
    if not rows or any(len(row) != 5 or not row[0] for row in rows):
        return ""
    tests = tuple(step["test_item"] for step in steps if step.get("test_item"))
    missing = missing_equipment_types(tests, tuple(row[0] for row in rows))
    return f"Check Chapter 7 for possible omissions ({', '.join(missing)}). Verify actual use." if missing else ""


def release_issues(sections):
    """Read existing Word facts only, even if today's catalog has since changed."""
    if not any(c["number"] == 7 for c in sections):
        return []
    dates = _period(sections)
    period = test_period(dates)
    issues = []

    def issue(index, message, current="", *, blocking=True):
        issues.append(dict(id=f"equipment-{index}", chapter=7, label=message,
                           current=current, proposed="", blocking=blocking, reason=""))

    rows = _rows(sections)
    if not rows:
        issue(0, "Select the actual equipment in Chapter 7 and update the report table.")
    seen = set()
    for index, row in enumerate(rows, 1):
        if len(row) != 5 or not all(row):
            issue(index, f"Complete equipment row {index} in Chapter 7.", " · ".join(row))
            continue
        _, _, identifier, last, due = row
        if missing_equipment_id(identifier):
            issue(index, f"Enter the actual equipment ID in Chapter 7, row {index}.", identifier)
            continue
        key = normalize_equipment_id(identifier) or identifier.upper()
        if key in seen:
            issue(index, f"Check duplicate equipment ID {key} in Chapter 7.")
            continue
        seen.add(key)
        check = calibration_check(key, last, due, period)
        if check.problem:
            issue(index, f"{key} · {check.problem}", f"{last} – {due} · Dates Tested {dates}",
                  blocking=not check.usage_window)
            if check.usage_window:
                issues[-1]['usage_window'] = [v.isoformat() for v in check.usage_window]
                issues[-1]['proposed'] = 'Verify use within ' + ' to '.join(issues[-1]['usage_window'])
    return issues


def _records(sections):
    result = {}
    for row in _rows(sections):
        if len(row) != 5:
            raise ValueError("Check the merged or incomplete rows in the Chapter 7 equipment table.")
        key = normalize_equipment_id(row[2])
        if key in result:
            raise ValueError(f"Resolve duplicate equipment ID {key} in Word before refreshing this table.")
        if key:
            result[key] = row
    return result


def _fields(row):
    return [row.item, row.manufacturer, row.id_number, row.last_calibration, row.calibration_due]


def _changes(existing, proposed):
    return any(old and old != new for index, (old, new) in enumerate(zip(existing, proposed)) if index != 2)


def _catalog_rows(keys, catalog_rows, period, today):
    """One instrument may have older certificates or incompatible register entries."""
    indexed = {key: [] for key in keys}
    for entry in catalog_rows:
        key = normalize_equipment_id(entry.equipment_id)
        if key in indexed:
            indexed[key].append(entry)
    result, conflicts = [], {}
    for key, entries in indexed.items():
        cycles = {}
        for entry in entries or [None]:
            rows, _ = resolve_equipment_rows((key,), (entry,) if entry else (), today=today,
                                              preserve_partial_dates=True, catalog_ids_only=True)
            row = rows[0]
            signature = (row.item.casefold(), row.manufacturer.casefold(), row.last_calibration, row.calibration_due)
            cycles.setdefault(signature, row)
        if len(cycles) == 1:
            result.append(next(iter(cycles.values())))
            continue
        matches = [row for row in cycles.values() if row.status == "matched"
                   and not calibration_check(key, row.last_calibration, row.calibration_due, period).problem]
        if len({signature[:2] for signature in cycles}) == 1 and len(matches) == 1:
            result.append(matches[0])
        else:
            conflicts[key] = f"Conflicting calibration entries for {key}. Check the workbook and dates tested."
    return result, conflicts


def catalog_preview(context, sections, ids, catalog_rows, *, today, explicit=False, dates_tested=None):
    """Use only the current Matrix and Settings for candidates. No implicit selection."""
    dates = _period(sections) if dates_tested is None else dates_tested
    period = test_period(dates)
    # Explicit requests compare against the live editor on the client, never the
    # previous Word list (which can itself contain duplicate or removed IDs).
    existing = {} if explicit else _records(sections)
    types = candidate_types(tuple(step["test_item"] for step in context["steps"]))
    selection = dict.fromkeys(
        key for value in (ids if explicit else [*existing, *ids]) if (key := normalize_equipment_id(value))
    )
    matched = {}
    for entry in catalog_rows:
        key = normalize_equipment_id(entry.equipment_id)
        if not key or key in matched:
            continue
        matched[key] = next((label for label, pattern in types.items()
                             if re.search(pattern, entry.equipment_name or "", re.I)), "")
    keys = tuple(dict.fromkeys([*selection, *(key for key, category in matched.items() if category)]))
    rows, conflicts = _catalog_rows(keys, catalog_rows, period, today)
    candidates, changes, selected = [], [], []
    for row in rows:
        key = row.source_reference
        check = calibration_check(key, row.last_calibration, row.calibration_due, period, today=today)
        notice = check.problem
        if not notice and check.expired_today:
            notice = "Valid during testing. Calibration has expired since then."
        if row.status != "matched":
            notice = "Check this ID and missing data in the calibration workbook."
        item = dict(id=key, category=matched.get(key, ""), fields=_fields(row), notice=notice,
                    can_replace=row.status == "matched" and not check.problem,
                    expired_today=check.expired_today, status=row.status)
        if key in selection:
            selected.append(item)
            if key in existing and _changes(existing[key], item["fields"]):
                changes.append(item)
        elif matched[key]:
            candidates.append(item)
    return dict(period=dates, candidates=candidates, categories=list(types), selected=selected, changes=changes,
                conflicts=list(conflicts.values()))


def _report_sections(service, state):
    if not state.outputs:
        raise ValueError("Select a report working copy first.")
    source = ReportSource(**state.outputs[-1]["artifact"])
    data = service.assets.read(state.project_id, source)
    sections, _ = WordChapters().report_outline(service.assets.path(state.project_id, source), data)
    return sections


def check_draft_period(service, state, changes, catalog_period):
    """A rejected header edit must not make the old Word period qualify again.

    reviewed_rows independently checks the actual composed DOCX before writing.
    """
    headers = [edit for edit in changes if edit['kind'] == 'chapter'
               and edit['request'].get('chapter_id') == HEADER_ID and edit['request'].get('edits')]
    if not headers:
        return
    sections = _report_sections(service, state)
    fields = {b['id'] for c in sections if c['number'] == 0 for b in c['blocks']}
    values = {}
    for header in headers:
        if header.get('state') == 'invalid':
            raise ReportAuthoringConflict('Check Dates Tested in the header before updating equipment.')
        for edit in header['request']['edits']:
            ident = edit['id']
            if ident not in fields or ident in values or not isinstance(edit.get('text'), str):
                raise ReportAuthoringConflict('Check Dates Tested in the header before updating equipment.')
            values[ident] = edit['text']
    if _period(sections, values) != catalog_period:
        raise ReportAuthoringConflict('Dates Tested changed. Check equipment again in Chapter 7.')


def review(service, project_id, expected_revision, report_ids=None, *, dates_tested=None):
    state, context = service._editable(project_id, expected_revision)
    sections = _report_sections(service, state)
    dates = _period(sections) if dates_tested is None else dates_tested
    issue = {} if test_period(dates) else dict(
        period_issue="Check Dates Tested in Header. Calibration coverage cannot be verified.")
    if report_ids is None:
        ids = () if _rows(sections) else service._equipment_seed(state)
    else:
        ids = tuple(normalize_equipment_id(v) or v.strip() for v in report_ids)
    try:
        catalog, checksum, today = service.sections.equipment_copies.catalog_for_review()
    except ToolsError as exc:
        return dict(ids=ids, period=dates, catalog_error=str(exc), **issue)
    result = catalog_preview(context, sections, ids, catalog, today=today, explicit=report_ids is not None,
                             dates_tested=dates)
    return dict(ids=ids, catalog_sha256=checksum, **result, **issue)


def working_rows(path, ids, catalog_rows, *, today, replace_reviewed):
    """A later catalog cycle cannot document earlier use. Keep manual fields by default."""
    sections, _ = WordChapters().report_outline(path, path.read_bytes())
    existing = _records(sections)
    period = test_period(_period(sections))
    rows, conflicts = _catalog_rows(ids, catalog_rows, period, today)
    if conflicts:
        raise ReportAuthoringConflict(" ".join(conflicts.values()))
    result, notes = [], {}
    for row in rows:
        key = row.source_reference
        fields = _fields(row)
        check = calibration_check(key, fields[3], fields[4], period, today=today)
        if check.later_cycle:
            fields[3:] = ["", ""]
            row = replace(row, status="incomplete")
        keep = not replace_reviewed or row.status != "matched" or check.problem
        if key in existing and keep:
            original = existing[key]
            if _changes(original, fields):
                # Do not splice a calibration start and end from different certificates.
                if any(original[3:]):
                    fields[3:] = original[3:]
                fields[:3] = [old or new for old, new in zip(original[:3], fields[:3])]
                notes[key] = "Word data retained. Review the calibration workbook before replacing it."
        actual = calibration_check(key, fields[3], fields[4], period, today=today)
        if actual.problem:
            notes[key] = check.problem if check.later_cycle and not fields[3] else actual.problem
        elif actual.expired_today:
            notes[key] = "Valid during testing. Calibration has expired since then."
        result.append(replace(row, item=fields[0], manufacturer=fields[1], id_number=fields[2],
                              last_calibration=fields[3], calibration_due=fields[4],
                              expired=actual.expired_today and bool(actual.problem)))
    return result, notes


def needs_catalog(report_ids, equipment_rows):
    if equipment_rows is None:
        return bool(report_ids)
    return any(row["source"] == "catalog" for row in equipment_rows)


def _check_order(ids, choices):
    if len(ids) != len(choices):
        raise ValueError("Check the number of equipment rows and IDs.")
    seen = set()
    for raw, choice in zip(ids, choices, strict=True):
        keys = {normalize_equipment_id(v) or v.strip().upper() for v in (raw, choice["id"], choice["fields"][2])}
        if len(keys) != 1 or "" in keys:
            raise ValueError("Check the equipment IDs and row order.")
        key = keys.pop()
        if key in seen:
            raise ValueError(f"Resolve duplicate equipment ID {key} before updating Chapter 7.")
        seen.add(key)


def reviewed_rows(path, ids, choices, catalog_rows, *, today, catalog_period):
    """Apply complete choices, never merge the dates or fill in unaccepted candidates."""
    _check_order(ids, choices)
    sections, _ = WordChapters().report_outline(path, path.read_bytes())
    existing = _rows(sections, protect_layout=True)
    dates = _period(sections)
    period = test_period(dates)
    selected = [normalize_equipment_id(row["id"]) for row in choices if row["source"] == "catalog"]
    if selected and (catalog_period != dates or None in selected):
        raise ReportAuthoringConflict("Check equipment again for the current IDs and Dates Tested.")
    candidates, conflicts = _catalog_rows(selected, catalog_rows, period, today)
    if conflicts:
        raise ReportAuthoringConflict(" ".join(conflicts.values()))
    by_id = {row.source_reference: row for row in candidates}
    result, notes = [], {}
    for choice in choices:
        fields = [v.strip() for v in choice["fields"]]
        key = normalize_equipment_id(fields[2]) or fields[2]
        check = calibration_check(key, *fields[3:], period, today=today)
        if choice["source"] == "catalog":
            row = by_id[key]
            if _fields(row) != fields or row.status != "matched" or check.problem:
                raise ReportAuthoringConflict(f"Check {key} again before using the calibration record.")
            # The DOCX due-date color is about validity at testing. Current
            # expiry has its own notice and must not flag a valid prior period.
            row = replace(row, expired=False)
        else:
            if choice["source"] == "word" and fields not in existing:
                raise ReportAuthoringConflict(f"Check {key} against the original Word row.")
            row = EquipmentListReportRow(
                key, choice["source"] if all(fields) else "incomplete", *fields,
                source_sheet=None, expired=check.expired_today and bool(check.problem),
            )
        if check.problem:
            notes[key] = check.problem
        elif check.expired_today:
            notes[key] = "Valid during testing. Calibration has expired since then."
        result.append(row)
    return result, notes
