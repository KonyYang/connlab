"""Read-only IR/DWV projections. Binding a block to a step is a separate operation."""
from decimal import Decimal, InvalidOperation
import re

from backend.domain.electrical_workbook_blocks import (
    addr, at, clean, electrical_blocks, electrical_reading, explicit_step, group_label, step_families,
)
from backend.domain.measurement_facts import outside_findings, record_header, record_note
from backend.domain.measurement_import_rules import (
    _DIELECTRIC, _NONE, complete_condition, evaluate,
)
from backend.domain.results_worksheet import _execution_issue

__all__ = ("extract", "evaluate")


_REQUEST = re.compile(r"\brequest\s*(?:no\.?|number)\s*[:：]", re.I)


def _requests(sheet, area):
    """A merged label can have its request number in the next populated cell."""
    first, left, header, right = area
    labels = []
    for row in range(first, header):
        pending = False
        for col in range(left, right):
            cell = clean(at(sheet, row, col))
            if not cell:
                continue
            if match := _REQUEST.search(cell):
                labels.append(cell)
                pending = not cell[match.end():].strip()
            elif pending:
                labels[-1] += " " + cell
                pending = False
    return labels


def _notes(sheet, block, area):
    first, left, header, right = area
    block["project_labels"] = _requests(sheet, area)
    block.update(facts={}, retest=False)
    record_header(block, sheet, area)
    families = step_families({"test_item": clean(at(sheet, first, left))})
    if families and block["metric"] not in families:
        block["issues"].append("Measurement units disagree with the Item/Process header.")
    for row in range(first, header):
        for col in range(left, right):
            raw = clean(at(sheet, row, col))
            if not raw:
                continue
            pos = addr(row, col)
            note = re.sub(r"^(?:remarks?|observation|observed|result)\s*:\s*", "", raw, flags=re.I)
            if re.match(r"^(?:IR|DWV) Requirement:", note, re.I):
                extra = []
                for index, line in enumerate(note.splitlines(), 1):
                    label, _, requirement = line.partition(":")
                    if label.strip().lower() == block["metric"] + " requirement":
                        location = pos if index == 1 else f"{pos} (line {index})"
                        block.setdefault("specifications", {})[location] = requirement.strip()
                    elif not re.fullmatch(r"(?:IR|DWV) Requirement", label.strip(), re.I):
                        extra.append(line)
                if extra and record_note(block, pos, "\n".join(extra)):
                    block["issues"].append(f"Review the multi-line specification at {pos}.")
                continue
            note = record_note(block, pos, raw)
            if not note:
                continue
            if _execution_issue(condition="", description=note, method="", sample_note=""):
                block["issues"].append(f"Review incomplete test coverage at {pos}.")
            if block["metric"] != "dwv" or pos in block["breakdown_sources"]:
                continue
            text = note.strip(" .")
            if _NONE.fullmatch(text):
                outcome = "no_breakdown"
            elif re.fullmatch(_DIELECTRIC, text, re.I):
                outcome = "breakdown"
            elif re.search(rf"\b{_DIELECTRIC}\b|击穿|闪络", note, re.I):
                block["issues"].append(f"Resolve the DWV observation at {pos}.")
                continue
            else:
                continue
            block["breakdown_sources"][pos] = {"observation": outcome, "raw": raw}


def _incomplete_scope(sheet, first, left):
    title = clean(at(sheet, first, left))
    identities = step_families({"test_item": title})
    group = group_label(title) or group_label(sheet.sheet_name)
    return group.casefold(), identities, addr(first, left)


def _areas(sheet, warnings, incomplete):
    """Find gaps the legacy reader cannot report when a whole metric is absent."""
    width = sheet.width
    starts, areas = {}, {}
    for i, row in enumerate(sheet.rows, 1):
        positions = []
        for j, value in enumerate(row, 1):
            if "item/process" in clean(value).casefold():
                starts[j] = i
                areas[(i, j)] = []
            if clean(value).upper() == "UNITS":
                positions.append(j)
        for n, j in enumerate(positions):
            if j not in starts:
                warnings.append(f"{sheet.sheet_name}!{addr(i, j)}: Missing Item/Process header.")
                continue
            right = positions[n + 1] if n + 1 < len(positions) else width + 1
            areas[(starts[j], j)].append((i, right))
    for (first, left), headers in areas.items():
        anchor = addr(first, left)
        if len(headers) != 1:
            incomplete.append(_incomplete_scope(sheet, first, left))
            warnings.append(f"{sheet.sheet_name}!{anchor}: Missing or repeated UNITS header.")
            continue
        header, right = headers[0]
        right = next((j for j in range(left + 1, right) if (first, j) in areas), right)
        yield anchor, (first, left, header, right)


def _check_columns(sheet, area):
    first, left, header, right = area
    issues, warnings = [], []
    if "SAMPLE ID" not in clean(at(sheet, header + 1, left)).upper():
        return [], [f"Missing SAMPLE ID header below {addr(header, left)}."]
    supported = {"TΩ", "GΩ", "MΩ", "Ω", "nA", "µA", "μA", "uA", "mA"}
    for col in range(left + 1, right):
        unit = clean(at(sheet, header, col))
        sample = clean(at(sheet, header + 1, col))
        if unit or sample:
            if unit not in supported or not sample or col > len(sheet.rows[header - 1]):
                # electrical_blocks already marks the affected metric when present.
                warnings.append(f"Unknown unit or missing sample at {addr(header, col)}.")
                if col > len(sheet.rows[header - 1]):
                    issues.append(f"Measurement column outside UNITS at {addr(header + 1, col)}.")
            continue
        for row in range(header + 2, len(sheet.rows) + 1):
            if clean(at(sheet, row, left)).casefold() in {"min", "max", "average", "stdev"}:
                break
            if clean(at(sheet, row, col)):
                issues.append(f"Reading without a unit or sample at {addr(row, col)}.")
                break
    return issues, warnings + issues


def _reading(metric, raw, unit, voltage, duration):
    # Reject unbounded text exponents before fixed-point rendering. The existing
    # reader reports this cell as invalid while preserving independent regions.
    text = clean(raw)
    if isinstance(raw, str) and (len(text) > 308 or 'e' in text.lower()):
        match = re.match(r"^[<>≥≤=]*\s*([-+\d.eE]+)", text)
        if match:
            try:
                if len(text) > 400 or not -324 <= Decimal(match[1]).adjusted() <= 308:
                    raise ValueError("Outside the supported workbook number range.")
            except InvalidOperation as exc:
                raise ValueError("Check the numeric value.") from exc
    return electrical_reading(metric, raw, unit, voltage, duration)


def _named_groups(text):
    # The first group in a free-text cell need not own the failure.
    return {g.casefold() for part in re.split(r"(?=\bgroup\s+)", text, flags=re.I)
            if (g := group_label(part))}


def _note_owner(areas, row, col):
    # A footer belongs to the preceding form in its column band. A note above
    # the first form is part of its preamble. _notes already checks its header.
    band = [(first, anchor, header) for anchor, (first, left, header, right) in areas.items()
            if left <= col < right]
    if not band:
        return "", False
    first, anchor, header = max((item for item in band if item[0] <= row), default=min(band))
    return anchor, first <= row < header


def _group(block):
    return (block["group"] or block["sheet_group"]).casefold()


def _locate_findings(text, group):
    findings = list(outside_findings(text))
    if not findings:
        return
    groups = _named_groups(text)
    if len(groups) <= 1:
        for signal in findings:
            yield next(iter(groups), group), explicit_step(text), signal
        return
    # No group can be assumed for an unlabelled continuation in a multi-group cell.
    for clause in re.split(r"[;；\n]", text):
        named = _named_groups(clause)
        for signal in outside_findings(clause):
            yield next(iter(named)) if len(named) == 1 else "", explicit_step(clause), signal


def _apply_finding(local, alerts, title, owner, pos, text, finding):
    anchor, header = owner
    scope, step, (named, repeat, adverse) = finding
    for metric in (named,) if named else ("ir", "dwv"):
        block = local.get((anchor, metric))
        if not named and not block and anchor and not step and not _named_groups(text):
            continue  # A generic verdict on a single-test form cannot implicate the absent test.
        if (not block or (scope and scope != _group(block)) or step is None
                or (step and explicit_step(block["stage"]) != step)
                or (not scope and _named_groups(text))):
            # A position alone cannot disprove an explicit cross-reference.
            alerts.setdefault((scope, metric, step), (f"{title}!{pos}", text))
        elif not header:
            block["facts"][pos] = text
            if repeat:
                block["retest"] = True
            if adverse:
                block["issues"].append(f"Review the recorded failure or anomaly at {pos}.")


def _scan_notes(sheet, areas, local, alerts):
    """Check textual findings even when this sheet also contains valid readings."""
    title = sheet.sheet_name
    group = group_label(title).casefold()
    notes_title = re.search(r"\b(?:notes?|remarks?)\b|备注", title, re.I)
    plain = bool(notes_title) or not (group or step_families({"test_item": title}))
    for named, _, _ in outside_findings(title):
        for metric in (named,) if named else ("ir", "dwv"):
            alerts.setdefault((group, metric, explicit_step(title)), (title, title))
    for i, row in enumerate(sheet.rows, 1):
        for j, value in enumerate(row, 1):
            if value is None:
                continue
            if not isinstance(value, str):
                plain = False
                continue
            text = clean(value)
            if not local and re.search(
                r"sample id|item/process|request no|^units$|^[<>≤≥=]?\s*\d+(?:\.\d*)?\s*(?:[TGM]?Ω|[mnµμu]A)?$",
                text, re.I,
            ):
                plain = False
            for finding in _locate_findings(text, group):
                _apply_finding(local, alerts, title, _note_owner(areas, i, j), addr(i, j), text, finding)
    return plain


def _link_notes(blocks, alerts, warnings):
    # Keep unidentified forms in scope: a later manual mapping must not hide
    # adverse evidence. A partial or conflicting step is not a safe filter.
    for (group, metric, step), (locator, text) in alerts.items():
        candidates = [b for b in blocks if b["metric"] == metric and (not group or _group(b) in ("", group))]
        if step and any(explicit_step(b["stage"]) == step for b in candidates):
            candidates = [b for b in candidates if explicit_step(b["stage"]) in (None, "", step)]
        if not candidates:
            warnings.append(f"Check the unassigned test record at {locator}.")
        for block in candidates:
            block["facts"][locator] = text
            block["issues"].append(f"Check the scope of the abnormal or repeated test at {locator}.")


def extract(tables):
    blocks, warnings, alerts = {}, [], {}
    for sheet in tables:
        incomplete = []
        areas = dict(_areas(sheet, warnings, incomplete))
        try:
            found = electrical_blocks(sheet, read_value=_reading)
        except ArithmeticError:
            warnings.append(f"{sheet.sheet_name}: Numeric values outside the supported range.")
            continue
        checks, local = {}, {}
        found_anchors = {b["anchor"] for b in found}
        for anchor, area in areas.items():
            checks[anchor], messages = _check_columns(sheet, area)
            if anchor not in found_anchors:
                incomplete.append(_incomplete_scope(sheet, area[0], area[1]))
                messages.append("No labelled measurement columns.")
            warnings.extend(f"{sheet.sheet_name}!{anchor}: {m}" for m in messages)
        for block in found:
            anchor = block["anchor"]
            if anchor not in areas:
                continue  # Ambiguous header identities cannot be mapped, even manually.
            key = block["block_id"]
            if key in blocks:
                message = f"{key}: Duplicate source block."
                blocks[key]["issues"].append(message)
                warnings.append(message)
                continue
            block["issues"].extend(checks[anchor])
            group = (block["group"] or block["sheet_group"]).casefold()
            for affected, metrics, origin in incomplete:
                if affected and group and affected != group:
                    continue
                if not metrics or block["metric"] in metrics:
                    block["issues"].append(f"Review the incomplete measurement block at {origin}.")
            _notes(sheet, block, areas[anchor])
            for row in block["records"]:
                complete_condition(row)
            blocks[key] = block
            local[(anchor, block["metric"])] = block
        plain = _scan_notes(sheet, areas, local, alerts)
        if not found and (not plain or areas or incomplete):
            warnings.append(f"{sheet.sheet_name}: No supported IR/DWV block found.")
    if alerts:
        _link_notes(blocks.values(), alerts, warnings)
    return {"blocks": list(blocks.values()), "warnings": list(dict.fromkeys(warnings))}
