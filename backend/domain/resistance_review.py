"""Project a resistance measurement into a single review and read-only report preview."""
from collections import defaultdict
from decimal import Decimal
import re

from backend.domain.electrical_workbook_blocks import (
    STEP_PUNCTUATION, STEP_REFERENCE, STEP_TOKEN, clean, electrical_step_key, explicit_step, step_families,
)
from backend.domain.llcr_statistics import statistic_matches
from backend.domain.measurement_import_rules import _check_scope
from backend.domain.report_result_semantics import display, number
from backend.domain.resistance_import import resistance_metric_conflict, resistance_stage
from backend.domain.resistance_import_layout import numeric
from backend.domain.resistance_import_statistics import statistics_for
from backend.domain.resistance_review_limits import (
    category_key, cr_specified_currents, measured_millivolts, resistance_limits,
)
from backend.domain.results_worksheet import _execution_issue

_METRIC_CONFLICT = "The Matrix test does not match this measurement."
_GROUP_CONFLICT = "The recorded group differs from the Matrix."
_STAGE_CONFLICT = "The measured stage conflicts with the planned step."
IDENTITY_CONFLICTS = frozenset((_METRIC_CONFLICT, _GROUP_CONFLICT, _STAGE_CONFLICT))


def resistance_point_key(category, point):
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
    pairs = [resistance_point_key(category_key(key), point) for key, points in planned.items() for point in points]
    # Share the IR/DWV assignment and execution safeguards without rewriting
    # original labels or allowing equal point IDs in different categories to collide.
    rows = [dict(pair=resistance_point_key(category_key(row["category"]), row["pair"]), sample_id=row["sample_id"])
            for row in block["records"]]
    return _check_scope(rows, dict(target, pairs=pairs), review, issues, notes)


def _phase(text):
    # The limit selector needs only the timing, even for a prefixed Step.
    markers = re.findall(r"\b(?:initial|after|final)\b", resistance_stage(clean(text)))
    if "initial" in markers and "final" in markers:
        return None  # A single reading cannot represent both endpoints.
    return markers[0] if markers else ""


_STEP_LABEL = re.compile(STEP_REFERENCE.pattern + STEP_TOKEN.pattern)


def _treatment(text):
    # "Final LLCR after X" and "After X" name the same treatment. Keep its
    # qualifiers, but do not compare an already verified Step as part of X.
    stage = resistance_stage(clean(text).translate(STEP_PUNCTUATION))
    marker = re.search(r"\b(after|before)\b", stage)
    if not marker:
        # A delimited endpoint suffix is also an explicit qualification.
        # Leave unqualified legacy captions and bare Step references alone.
        suffix = re.search(r"\b(?:initial|final)\s*(?:[:–—-]\s*|\(\s*)(.+)", stage)
        if not suffix:
            return ""
        name = _STEP_LABEL.sub("", suffix[1]).rstrip(") ").strip()
        return f"after {name}" if name else ""
    name = _STEP_LABEL.sub("", stage[marker.end():])
    # A trailing separator may introduce the Step. A leading minus belongs to the condition.
    name = re.sub(r"\(\s*\)", "", name).lstrip(" ,;:").rstrip(" ,;:.–—-")
    if stage[:marker.start()].rstrip().endswith("("):
        name = name.removesuffix(")").strip()
    if name in {"", "test", "testing"}:
        return ""
    return f"{marker[1]} {name}"


def resistance_phase_issue(block, target):
    labels = (block["stage"], target["description"], target["test_item"])
    token = electrical_step_key(target["step_token"])
    if any(explicit_step(clean(label)) not in ("", token) for label in labels):
        return True
    if resistance_metric_conflict(block["metric"], block["stage"]):
        return True
    if re.search(r"[Δ∆]\s*r\b|\bdelta\s*r\b", clean(target["description"]), re.I) and block["quantity"] != "delta":
        return True

    phases = {_phase(label) for label in labels} - {""}
    if None in phases:
        return True
    if "initial" in phases and (target["stage_index"] != 0 or len(phases) > 1):
        return True
    if "final" in phases and target["stage_index"] != target["stage_count"] - 1:
        return True

    # A generic historical endpoint adds no treatment. Never let it mask
    # explicit disagreements between the source and the Matrix fields.
    treatments = {_treatment(label) for label in (*labels, target.get("condition"))}
    return len(treatments - {""}) > 1


def _identity(block, target, review, issues):
    if block["metric"] not in (target.get("metrics") or step_families(target)):
        issues.append(_METRIC_CONFLICT)
    group = re.sub(r"^group\s+", "", target["group_label"].casefold().strip())
    if block["group"] and clean(block["group"]).casefold() != group:
        issues.append(_GROUP_CONFLICT)
    if resistance_phase_issue(block, target):
        issues.append(_STAGE_CONFLICT)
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


def _preview(block, groups, partial, drop_current=None):
    # The body and Appendix A share the three-place convention of the Word
    # adapter. Neither the display value nor an Excel cache decides compliance.
    stage = re.sub(r"\s+LLCR$", "", block["stage"].strip(), flags=re.I)
    if block["quantity"] == "delta":
        stage = "∆R"
    body, table = [], []
    # Cached resistance summaries are in mΩ, even for a source voltage grid.
    sources = {} if drop_current else {item["category"]: item for item in block.get("statistics", [])}
    for category, readings in groups.items():
        values = [value for _, value in readings]
        stats = statistics_for(values)
        row = {k: f"{Decimal(v):.3f}" for k, v in stats.items()}
        prefix = f"{category} " if len(groups) > 1 else ""
        if drop_current:
            row.update(min=stats["min"], max=stats["max"])
            prefix = "Partial · " if partial else ""
            body.append(f"{prefix}≤{stats['max']}mV @{drop_current}A")
        elif partial:
            body.append(f"Partial · {prefix}{stage} · max {row['max']} mΩ")
        else:
            body.append(f"{prefix}{stage} ≤{row['max']}mΩ")
        source = sources.get(category, {})
        cache = "cached" if source.get("cached") or not source.get("local_cached") else "local_cached"
        cells = (source.get("summary_cells") if cache == "cached" else None) or source.get("statistic_cells")
        table.append(dict(category=category, quantity="voltage_drop" if drop_current else block["quantity"],
                          unit="mV" if drop_current else "mΩ", count=len(values),
                          values=stats, recorded=source.get(cache, {}), source=_location(cells or {}), **row))
    return "\n".join(body), table


def _check_limits(groups, limits, unit):
    if not limits:
        return ""
    for category, readings in groups.items():
        _, op, threshold = limits[category_key(category)]
        for row, value in readings:
            if value > threshold or op == "<" and value == threshold:
                return (f"Outside limit at {row['sheet_name']}!{row['source_cells']['value']} · "
                        f"{category} {display(value)} {unit} · required {op} {display(threshold)} {unit}")
    return ""


def evaluate_resistance(block, target, review):
    issues, notes = list(block["issues"]), []
    _identity(block, target, review, issues)
    groups = _readings(block, issues)
    # Resolve the limit against the original measured records and current provenance first.
    stage = _phase(block["stage"]) or block["stage"]
    limits = resistance_limits(dict(block, stage=stage), target, groups, issues, notes)
    specified = cr_specified_currents(target, groups) if block["metric"] == "cr" else {}
    drop_current = None
    if any(rule[0] == "voltage_drop" for rule in limits.values()):
        try:
            groups = {name: [(row, measured_millivolts(row)) for row, _ in values]
                      for name, values in groups.items()}
            drop_current = display(next(iter(specified.values())))
        except ValueError as exc:
            issues.append(str(exc))
            limits = {}
    warning = _check_limits(groups, limits, "mV" if drop_current else "mΩ")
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
    preview, statistics = _preview(block, groups, partial=bool(issues), drop_current=drop_current)
    outcome = "pending" if issues else ("fail" if warning else "pass")
    criteria = {category: [quantity, operator, display(threshold)]
                for category, (quantity, operator, threshold) in limits.items()}
    return dict(summary=preview, preview=preview, statistics=statistics, suggested=outcome, criteria=criteria,
                specified_currents={category: display(amperes) for category, amperes in specified.items()},
                issues=list(dict.fromkeys(issues)), notes=notes, observation="", needs_observation=False,
                needs_scope=bool(notes), sample_ids=ids, allocations=parts, limit_warning=warning, can_share=share,
                can_verify=normal and verify and not allocation_issues, can_declare=False)
