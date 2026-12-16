"""Project a resistance measurement into a single review and read-only report preview."""
from collections import defaultdict
from decimal import Decimal
import re

from backend.domain.electrical_workbook_blocks import clean, electrical_step_key, explicit_step, step_families
from backend.domain.llcr_statistics import statistic_matches
from backend.domain.measurement_import_rules import _check_scope
from backend.domain.report_result_semantics import display, number
from backend.domain.resistance_import import resistance_metric_conflict, resistance_stage
from backend.domain.resistance_import_layout import numeric
from backend.domain.resistance_import_statistics import statistics_for
from backend.domain.resistance_review_limits import category_key, resistance_limits
from backend.domain.results_worksheet import _execution_issue


def _point(category, point):
    # A Matrix point may be numeric while the sheet repeats its category
    # prefix. Preserve arbitrary point labels (notably PE) and duplicate rows.
    label = clean(point).casefold()
    match = re.fullmatch(r"([a-z_-]+)([1-9]\d*)", label)
    if match and category_key(match[1]) == category:
        label = match[2]
    return f"{category}:{label}"


def _coverage(block, target, review, issues, notes):
    issues.extend(target.get("point_issues", []))
    planned = target.get("expected_points") or {}
    if (not planned or not all(planned.values()) or not all(map(clean, planned))
            or any(not clean(point) for points in planned.values() for point in points)):
        issues.append("Check the applicable Matrix categories and measurement point IDs.")
    expected = {category_key(key) for key in planned}
    measured = {row["category"] for row in block["records"]}
    active = {category_key(key) for key in measured}
    if len(expected) != len(planned) or len(active) != len(measured):
        issues.append("Ambiguous category labels. Review the original point plan.")
    if active != expected or measured != set(block["categories"]):
        issues.append("The recorded categories differ from the required scope. Check missing or extra categories.")
    pairs = [_point(category_key(key), point) for key, points in planned.items() for point in points]
    # Share the IR/DWV assignment and execution safeguards without rewriting
    # original labels or allowing equal point IDs in different categories to collide.
    rows = [dict(pair=_point(category_key(row["category"]), row["pair"]), sample_id=row["sample_id"])
            for row in block["records"]]
    return _check_scope(rows, dict(target, pairs=pairs), review, issues, notes)


def _phase(text):
    # An explicit step or group may precede the treatment. Keep its identity
    # check separate from comparing the phase and the treatment name.
    stage = resistance_stage(clean(text))
    if match := re.search(r"\b(?:initial|after|final)\b", stage):
        return stage[match.start():]
    return ""


def resistance_phase_issue(block, target):
    source_step = explicit_step(block["stage"])
    if source_step != "" and source_step != electrical_step_key(target["step_token"]):
        return True
    if resistance_metric_conflict(block["metric"], block["stage"]):
        return True
    position = target["stage_index"]
    last = position == target["stage_count"] - 1
    source = _phase(block["stage"])
    plan = _phase(target["description"]) or _phase(target["test_item"])
    if re.search(r"[Δ∆]\s*r\b|\bdelta\s*r\b", clean(target["description"]), re.I) and block["quantity"] != "delta":
        return True
    if re.match(r"initial\b", source):
        return position != 0 or bool(re.match(r"(after|final)\b", plan))
    if re.match(r"final\b", source):
        return not last or bool(re.match(r"initial\b", plan))
    if re.match(r"after\b", source):
        # Chronology alone cannot identify the treatment (two intermediate
        # measurements can have the same numerical limits).
        return bool(re.match(r"initial\b", plan) or re.match(r"after\s+", plan) and source != plan)
    return False


def _identity(block, target, review, issues):
    if block["metric"] not in (target.get("metrics") or step_families(target)):
        issues.append("The Matrix test does not match this measurement.")
    group = re.sub(r"^group\s+", "", target["group_label"].casefold().strip())
    if block["group"] and clean(block["group"]).casefold() != group:
        issues.append("The recorded group differs from the Matrix.")
    if resistance_phase_issue(block, target):
        issues.append("The measured stage conflicts with the planned step.")
    if review.get("observation"):
        issues.append("A DWV observation cannot be applied to a resistance measurement.")
    if _execution_issue(condition="", description=review.get("reason") or "", method="", sample_note=""):
        issues.append("The review note indicates incomplete testing.")


def _delta_matches(row, value):
    cells = row["source_cells"]
    if not cells.get("baseline") or cells["baseline"] == cells.get("value"):
        return False
    try:
        initial = number(row.get("baseline_mohm"))
        corrected = number(row.get("corrected_value"))
    except ValueError:
        return False
    return min(initial, corrected) >= 0 and statistic_matches(value, corrected - initial)


def _llcr_matches(row, value):
    if not row["source_cells"].get("value") or row.get("source_unit") not in {"Ω", "mΩ"}:
        return False
    factor = 1000 if row["source_unit"] == "Ω" else 1
    try:
        raw = numeric(row.get("raw_value"))
        bulk = numeric(row.get("bulk_value", 0))
        corrected = numeric(row.get("corrected_value"))
        if bulk < 0 or corrected != (raw - bulk) * factor:
            return False
        if row["quantity"] == "absolute":
            return value == corrected
        # Cancel the common correction before subtracting. Repeating decimal
        # bulk means otherwise introduce a false difference at the limit.
        if row.get("baseline_raw_value") is not None:
            baseline = numeric(row["baseline_raw_value"])
            if value != (raw - baseline) * factor or numeric(row["baseline_mohm"]) != (baseline - bulk) * factor:
                return False
    except ValueError:
        return False
    return _delta_matches(row, value)


def _readings(block, issues):
    groups = defaultdict(list)
    for row in block["records"]:
        try:
            value = number(row["value"])
        except ValueError:
            issues.append("Check missing or invalid resistance readings.")
            continue
        if row.get("missing") or row["unit"] != "mΩ" or row["quantity"] != block["quantity"]:
            issues.append("Check the recorded unit, quantity and measurement completeness.")
        if block["quantity"] == "absolute" and value < 0:
            issues.append("Negative corrected resistance. Review the reading and bulk correction.")
        if block["metric"] == "llcr" and not _llcr_matches(row, value):
            issues.append("Check the corrected reading and its initial reference for each specimen and point.")
        groups[row["category"]].append((row, value))
    if not groups:
        issues.append("No valid resistance measurements.")
    return groups


def _location(cells):
    addresses = list(cells.values())
    if len(addresses) == 4:
        refs = [re.fullmatch(r"(.+!)([A-Z])(\d+)", addr) for addr in addresses]
        if all(refs) and len({(ref[1], ref[3]) for ref in refs}) == 1:
            if all(ord(ref[2]) == ord(refs[0][2]) + i for i, ref in enumerate(refs)):
                return f"{addresses[0]}:{refs[-1][2]}{refs[-1][3]}"
    return " · ".join(addresses)


def _preview(block, groups, partial):
    # The body and Appendix A share the three-place convention of the Word
    # adapter. Neither the display value nor an Excel cache decides compliance.
    stage = re.sub(r"\s+LLCR$", "", block["stage"].strip(), flags=re.I)
    if block["quantity"] == "delta":
        stage = "∆R"
    body, table = [], []
    sources = {item["category"]: item for item in block.get("statistics", [])}
    for category, readings in groups.items():
        values = [value for _, value in readings]
        stats = statistics_for(values)
        row = {k: f"{Decimal(v):.3f}" for k, v in stats.items()}
        prefix = f"{category} " if len(groups) > 1 else ""
        if partial:
            body.append(f"Partial · {prefix}{stage} · max {row['max']} mΩ")
        else:
            body.append(f"{prefix}{stage} ≤{row['max']}mΩ")
        source = sources.get(category, {})
        cache = "cached" if source.get("cached") or not source.get("local_cached") else "local_cached"
        cells = (source.get("summary_cells") if cache == "cached" else None) or source.get("statistic_cells")
        table.append(dict(category=category, quantity=block["quantity"], unit="mΩ", count=len(values),
                          values=stats, recorded=source.get(cache, {}), source=_location(cells or {}), **row))
    return "\n".join(body), table


def _check_limits(block, target, groups, issues, notes):
    # Strip any Step reference only for resolving the applicable requirement.
    # The original caption and complete token remain on the evidence.
    phase = _phase(block["stage"])
    limits = resistance_limits(dict(block, stage=phase or block["stage"]), target, groups, issues, notes)
    if not limits:
        return ""
    for category, readings in groups.items():
        _, op, threshold = limits[category_key(category)]
        for row, value in readings:
            if value > threshold or op == "<" and value == threshold:
                return (f"Outside limit at {row['sheet_name']}!{row['source_cells']['value']} · "
                        f"{category} {display(value)} mΩ · required {op} {display(threshold)} mΩ")
    return ""


def evaluate_resistance(block, target, review):
    issues, notes = list(block["issues"]), []
    _identity(block, target, review, issues)
    groups = _readings(block, issues)
    warning = _check_limits(block, target, groups, issues, notes)
    ids, parts, allocation_issues = _coverage(block, target, review, issues, notes)
    retest = bool(block.get("retest"))
    normal = not issues and not warning and not retest
    share = normal and bool(parts) and all(parts) and len(ids) in parts and (
        not allocation_issues or not review.get("allocation") and not review.get("specimens"))
    issues.extend(allocation_issues)
    if retest and not clean(review.get("reason")):
        issues.append("Check the retest or replacement separately and record its basis.")
    verify = bool(notes) and not review.get("verify_scope")
    if verify:
        issues.append("Verify the specimen scope, test conditions and stated assumptions.")
    preview, statistics = _preview(block, groups, partial=bool(issues))
    outcome = "pending" if issues else ("fail" if warning else "pass")
    return dict(summary=preview, preview=preview, statistics=statistics, suggested=outcome,
                issues=list(dict.fromkeys(issues)), notes=notes, observation="", needs_observation=False,
                needs_scope=bool(notes), sample_ids=ids, allocations=parts, limit_warning=warning, can_share=share,
                can_verify=normal and verify and not allocation_issues, can_declare=False)
