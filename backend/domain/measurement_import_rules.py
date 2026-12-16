"""Conservative IR/DWV comparisons in the canonical units of electrical_measurement."""
from decimal import Decimal
import re

from backend.domain.electrical_workbook_blocks import clean, electrical_reading, step_families
from backend.domain.electrical_workbook_summary import result_text
from backend.domain.report_result_semantics import display
from backend.domain.results_worksheet import _execution_issue

_NUM = r"(?:\d+(?:\.\d+)?|\.\d+)"
_IR = re.compile(
    rf"(?:(?i:ir|insulation resistance)\s*:?\s*)?(>=|≥|>)?\s*({_NUM})\s*([TGM]?Ω)"
    r"\s*((?i:min(?:imum)?))?\.?"
)
_CONDITION = re.compile(
    rf"(?i)(?:(?:[0-9]+[.)]\s*)?(?:ir|dwv)(?:\s+testing)?\s*[:/]\s*(?:[0-9]+\s*#\s*)?)?"
    rf"({_NUM})\s*V\s*(AC|DC)?[\s,;]*({_NUM})\s*(min(?:utes?)?|s(?:ec(?:onds?)?)?)"
    r"[\s,.;]*((?:un)?mated)?\.?"
)


_DUAL = re.compile(
    rf"(?i)(?:(?:[0-9]+[.)]\s*)?dwv(?:\s+testing)?\s*[:/]\s*(?:[0-9]+\s*#\s*)?)?"
    rf"power\s*pin\s*({_NUM})\s*V\s*(AC|DC)\s*[,;]\s*"
    rf"signal\s*pin\s*({_NUM})\s*V\s*(AC|DC)\s*[,;]\s*"
    rf"({_NUM})\s*(min(?:utes?)?|s(?:ec(?:onds?)?)?)\.?"
)


def _condition(text, pair):
    if match := _CONDITION.fullmatch(clean(text)):
        seconds = Decimal(match[3]) * (60 if match[4].lower().startswith("m") else 1)
        return Decimal(match[1]), (match[2] or "").lower(), seconds, (match[5] or "").lower()
    # Historical dual-voltage sheets label each circuit, not each column.
    # Never apply a voltage to a mixed pair or to an unknown label.
    if match := _DUAL.fullmatch(clean(text)):
        if re.fullmatch(r"P\d+\s*&\s*P(?:E|\d+)", pair, re.I):
            offset = 1
        elif re.fullmatch(r"S\d+\s*&\s*S\d+", pair, re.I):
            offset = 3
        else:
            return None
        seconds = Decimal(match[5]) * (60 if match[6].lower().startswith("m") else 1)
        return Decimal(match[offset]), match[offset + 1].lower(), seconds, ""
    return None


def complete_condition(row):
    if row["measurement"] == "dwv" and _DUAL.fullmatch(clean(row["raw_condition"])):
        data = _condition(row["raw_condition"], row["pair"])
        if data and data[0] > 0 and data[2] > 0:
            row.update(voltage_v=display(data[0]), duration_s=display(data[2]))


def _check_conditions(rows, target, issues, notes):
    for row in rows:
        planned = _condition(target["condition"], row["pair"])
        actual = _condition(row["raw_condition"], row["pair"])
        if (not actual or not planned or not row["voltage_v"] or not row["duration_s"]
                or actual[0] != planned[0] or actual[2] != planned[2]
                or (planned[1] and actual[1] != planned[1])
                or (planned[3] and actual[3] != planned[3])):
            issues.append("Check voltage, waveform, duration and mating state against the Matrix.")
            return
        if (not planned[1] or not planned[3] and actual[3]) and not notes:
            notes.append("Verify the applied test conditions for every specimen.")


def _key(text):
    return re.sub(r"\s+", "", clean(text)).casefold()


def _assignment(samples, ids, review, issues, notes):
    """A count expression describes separate allocations. It never assigns a metric."""
    if not re.fullmatch(r"\d{1,6}(?:\s*\+\s*\d{1,6})*", samples):
        issues.append("Check the specimen quantity in the Matrix.")
        return []
    parts = [int(piece) for piece in samples.split("+")]
    selected = review.get("allocation", 0)
    expected = review.get("specimens", [])
    if len(parts) == 1:
        if selected or expected:
            issues.append("Clear the previous assignment for this single-quantity step.")
        if not parts[0] or parts[0] != len(ids):
            issues.append("The number of measured specimens does not match the Matrix.")
        return []
    notes.append("Verify the assigned specimens and their IDs against the test record.")
    if not all(parts) or type(selected) is not int or not 1 <= selected <= len(parts):
        issues.append("Choose the applicable Matrix allocation and check its specimen IDs.")
    elif (len(ids) != parts[selected - 1] or not isinstance(expected, list)
          or len(expected) != len(ids) or not all(isinstance(sn, str) for sn in expected)
          or set(expected) != set(ids)):
        issues.append("The selected allocation and expected specimen IDs must match the complete measured set.")
    return parts


def _check_scope(rows, target, review, issues, notes):
    execution = _execution_issue(**{k: target.get(k) or "" for k in (
        "condition", "description", "method", "sample_note")})
    if execution:
        issues.append(execution)
    group = re.sub(r"^group\s*", "", target["group_label"].strip().casefold())
    by_id = {}
    labels = {}
    for row in rows:
        if _execution_issue(condition="", description=row["pair"], method="", sample_note=row["sample_id"]):
            issues.append("The sample or pair label indicates incomplete testing.")
        sample = _key(row["sample_id"])
        match = re.fullmatch(r"(?:group([\w.]+)-)?(?:#(\d+)|(\d+)#?)", sample)
        if match:
            if match[1] and match[1] != group:
                issues.append("Sample group differs from the Matrix.")
            sample = (match[2] or match[3]).lstrip("0") or "0"
        label = "#" + sample if match else clean(row["sample_id"])
        if not label or labels.setdefault(sample, label) != label:
            issues.append("Check the specimen identifiers in the source.")
        key = _key(row["pair"])
        pairs = by_id.setdefault(sample, set())
        if key in pairs:
            issues.append("Repeated specimen and measurement pair.")
        pairs.add(key)
    samples = clean(target.get("samples"))
    ids = list(labels.values())
    assignment_issues = []
    allocations = _assignment(samples, ids, review, assignment_issues, notes)
    if not allocations and (set(by_id) != {str(n + 1) for n in range(len(by_id))} or target.get("sample_note")):
        notes.append("Verify which specimens the Matrix assigns to this step.")
    expected = {_key(p) for p in target.get("pairs", ())}
    if not expected:
        notes.append("Verify the measurement pairs. No explicit Matrix list is available.")
    elif len(expected) != len(target["pairs"]) or any(pairs != expected for pairs in by_id.values()):
        issues.append("Measured pairs differ from the Matrix.")
    if len({frozenset(pairs) for pairs in by_id.values()}) > 1:
        issues.append("The measured specimens do not cover the same pairs.")
    return ids, allocations, assignment_issues


_DIELECTRIC = r"(?:arc[- ]?over|flash[- ]?over|(?:insulation\s+)?break[\s-]?down)"
_NONE = re.compile(rf"no (?:evidence of )?{_DIELECTRIC}"
                   rf"(?:\s*(?:,\s*(?:or |and )?| or | and |/)(?:no )?{_DIELECTRIC})*", re.I)
_LEAKAGE = re.compile(
    rf"(?:(?i:leakage(?: current)?|current|LC)\s*:?\s*)?"
    rf"(<=|≤|<)?\s*({_NUM})\s*(mA|[uμµ]A|nA)\s*((?i:max(?:imum)?))?"
)
_NEGATED_LEAKAGE = re.compile(
    rf"(.+?)\s*,?\s+or leakage(?: current)?\s*(>|≥|>=)\s*({_NUM})\s*(mA|[uμµ]A|nA)", re.I
)


def _limit(metric, requirement):
    text = clean(requirement).rstrip(".")
    if metric == "ir":
        match = _IR.fullmatch(text)
        if match:
            value = electrical_reading("ir", match[2], match[3], None, None)["value"]
            return (match[1] or "≥", Decimal(value))
        return None
    # "No evidence of ... or leakage current >1mA" negates the over-limit clause.
    negated = _NEGATED_LEAKAGE.fullmatch(text)
    if negated and _NONE.fullmatch(negated[1]):
        op = "≤" if negated[2] == ">" else "<"
        value, unit = negated[3], negated[4]
    elif _NONE.fullmatch(text):
        return ()  # A purely qualitative DWV criterion still needs an actual observation.
    else:
        parts = re.split(r"\s*[,;]\s*|\s+(?:and|with)\s+", text)
        quantitative = [part for part in parts if not _NONE.fullmatch(part)]
        if len(quantitative) != 1 or len(parts) > 2:
            return None
        leakage = _LEAKAGE.fullmatch(quantitative[0])
        if not leakage or not (leakage[1] or leakage[4]):
            return None
        op, value, unit = leakage[1] or "≤", leakage[2], leakage[3]
    if unit not in {"nA", "mA", "uA", "µA", "μA"}:
        return None
    return op, Decimal(electrical_reading("dwv", value, unit, None, None)["value"])


def _observation(block, target, review, issues, required):
    if block["metric"] != "dwv":
        return ""
    manual = review.get("observation") or ""
    if manual not in {"", "no_breakdown", "breakdown"}:
        issues.append("Use the recorded observation, not a verdict.")
        return ""
    sources = list(block["breakdown_sources"].values())
    outcomes = {item["observation"] for item in sources}
    if len(outcomes) > 1 or (manual and outcomes and manual not in outcomes):
        issues.append("Conflicting breakdown observations. Review the original records.")
        return ""
    if not manual and outcomes == {"no_breakdown"}:
        for hazard in (r"arc[- ]?over", r"flash[- ]?over", r"break[\s-]?down"):
            if re.search(hazard, target["requirement"], re.I) and not any(
                    re.search(hazard, item["raw"], re.I) for item in sources):
                required.append("Verify all required DWV observations.")
                return ""
    observation = manual or next(iter(outcomes), "")
    if not observation:
        required.append("Confirm the DWV observation.")
    return observation


def _within(row, limit):
    """A censored reading is an interval. Return None if it straddles the limit."""
    comparator, threshold = limit
    actual, op = Decimal(row["value"]), row["comparator"]
    direction = 1 if comparator in {">", "≥", ">="} else -1
    margin = (actual - threshold) * direction
    inclusive = comparator not in {">", "<"}
    limit_ok = margin > 0 or (margin == 0 and inclusive)
    if op == "=":
        return limit_ok
    lower = op in {">", "≥", ">="}
    if lower == (direction == 1):
        return True if limit_ok or (margin == 0 and op in {">", "<"}) else None
    return False if not limit_ok or (margin == 0 and op in {">", "<"}) else None


def _limit_warning(rows, limit):
    """Show a definite violation even while other evidence is unresolved."""
    if not limit:
        return ""
    op, threshold = limit
    for row in rows:
        if row["value"] is None or _within(row, limit) is not False:
            continue
        value = Decimal(row["value"])
        unit = row["unit"]
        if unit == "µA" and threshold >= 1000:
            value, threshold, unit = value / 1000, threshold / 1000, "mA"
        symbol = "" if row["comparator"] == "=" else row["comparator"]
        return (f'Outside limit at {row["source_cells"]["value"]} · {symbol}{display(value)} {unit}'
                f' · required {op} {display(threshold)} {unit}')
    return ""


def evaluate(block, target, review):
    rows = block["records"]
    metric = block["metric"]
    issues = list(block["issues"])
    summary = result_text({"workbook_metric": metric, "rows": rows})
    required = []
    observation = _observation(block, target, review, issues, required)
    missing_observation = metric == "dwv" and not observation
    if metric not in step_families(target):
        issues.append("The Matrix test does not match this measurement.")
    if _execution_issue(condition="", description=review.get("reason") or "", method="", sample_note=""):
        issues.append("The review note indicates incomplete testing.")
    if not rows or any(row["value"] is None for row in rows):
        issues.append("Missing readings.")
    notes = []
    _check_conditions(rows, target, issues, notes)
    ids, allocations, assignment_issues = _check_scope(rows, target, review, issues, notes)
    retest = bool(block.get("retest"))
    if retest and not (review.get("reason") or "").strip():
        required.append("Check the retest or replacement separately and record its basis.")
    if metric == "ir" and (match := _IR.fullmatch(clean(target["requirement"]))) and not match[1] and not match[4]:
        notes.append("Confirm the unsigned IR limit is a minimum.")
    limit = _limit(metric, target["requirement"])
    if limit is None:
        issues.append("Review the requirement.")
    for position, source in block.get("specifications", {}).items():
        # A generated specification is evidence of the plan used, never an observation.
        if source == clean(target["requirement"]):
            continue
        if metric == "ir" and limit and _limit(metric, source) == limit:
            continue
        issues.append(f"Check the recorded requirement at {position} against the Matrix.")
    warning = _limit_warning(rows, limit)
    decisions = [_within(row, limit) for row in rows] if limit and not issues else []
    if None in decisions:
        issues.append("The recorded bound does not establish compliance or failure.")
    # Scope and observation can be supplied together. Neither can remedy a conflict,
    # convert a failed measurement or override a breakdown in the original.
    evidence_ok = not issues and all(decisions) and observation != "breakdown"
    unassigned = not review.get("allocation") and not review.get("specimens")
    can_share = (evidence_ok and not retest and all(allocations) and len(ids) in allocations
                 and (not assignment_issues or unassigned))
    issues.extend(assignment_issues)
    normal = evidence_ok and not assignment_issues
    verify = bool(notes) and not review.get("verify_scope")
    if verify:
        required.append("Verify the specimen scope, test conditions and stated assumptions.")
    issues.extend(required)
    outcome = "pending" if issues else ("pass" if normal else "fail")
    return {"summary": summary, "suggested": outcome, "issues": list(dict.fromkeys(issues)), "notes": notes,
            "observation": observation, "needs_observation": missing_observation, "needs_scope": bool(notes),
            "sample_ids": ids, "allocations": allocations, "limit_warning": warning, "can_share": can_share,
            "can_verify": normal and verify and not retest,
            "can_declare": normal and missing_observation and not retest}
