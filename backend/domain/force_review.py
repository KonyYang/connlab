"""One engineering review for a mechanical step and all its measured components."""
from collections import defaultdict
import re

from backend.domain.electrical_workbook_blocks import clean
from backend.domain.force_review_limits import force_limits, readings, summarize
from backend.domain.force_review_mapping import (
    components, conditions, force_kind, force_options, force_stage_issue, required_directions, standard_condition,
)
from backend.domain.force_review_observations import observations
from backend.domain.force_semantics import force_verdict
from backend.domain.measurement_import_rules import _check_scope
from backend.domain.results_worksheet import _execution_issue


__all__ = ["force_kind", "force_options", "force_stage_issue", "evaluate_force"]


def _mapping(block, review, issues):
    mapping = review.get("sample_map") or {}
    curves = {clean(r.get("curve")) for r in block["records"] if not clean(r.get("sample_id"))}
    if (not isinstance(mapping, dict) or "" in curves or set(mapping) != curves
            or any(not isinstance(sn, str) or not sn.strip() for sn in mapping.values())):
        issues.append("Assign each unlabelled curve to its specimen without changing existing IDs.")
        return {}
    return mapping


def _coverage(block, target, review, limits, issues, notes):
    mapping = _mapping(block, review, issues)
    rows, channels, curves = [], defaultdict(set), set()
    for record in block["records"]:
        sample = clean(record.get("sample_id")) or mapping.get(clean(record.get("curve")), "")
        direction = record["direction"]
        location = tuple(clean(record.get(key)).casefold() for key in ("colour", "part", "position"))
        if curve := clean(record.get("curve")):
            key = (record.get("source_name"), record.get("sheet_name"), direction, location[1], curve)
            if key in curves:
                issues.append("A curve is assigned more than once in the same source and direction.")
            curves.add(key)
        if direction in limits and limits[direction].per_point and not (location[1] and location[2]):
            issues.append("Check the component and pin or contact position for each retention measurement.")
        channels[direction].add(location)
        rows.append(dict(sample_id=sample, pair="|".join((direction, *location))))
    required = required_directions(target)
    if any(piece.get("requires_hold") for piece in components(block)):
        required.add("hold")
    if not required.issubset(channels):
        issues.append("Measurements are missing for a required direction or component of this step.")
    if required == {"mating", "unmating"} and channels["mating"] != channels["unmating"]:
        issues.append("Mating and withdrawal must cover the same colours, components and test positions.")
    if any(any(location) for locations in channels.values() for location in locations):
        notes.append("Check specimen colours, components and applicable test positions against the test record.")
    # A curve is provenance, never another specimen. Compare the complete channel
    # set for each SN, including colour, end, position and physical direction.
    pairs = sorted({row["pair"] for row in rows})
    return _check_scope(rows, dict(target, pairs=pairs), review, issues, notes)


def _conditions(block, target, review, issues, notes):
    planned, recorded = set(), set()
    if not standard_condition(target):
        issues.append("Verify the additional Matrix conditions separately before confirming peak measurements.")
    for piece in components(block):
        expected, actual, button, source = conditions(piece, target)
        if expected and not actual:
            notes.append("Verify the applied test speed against the Matrix.")
        planned.update(button)
        recorded.update(source)
        if _execution_issue(condition=piece.get("condition"), description=piece.get("stage"),
                            method="", sample_note=""):
            issues.append("The source indicates incomplete testing or coverage.")
    state = review.get("button") or ""
    explicit = (planned | recorded) - {"unspecified"}
    if state and (state not in {"pressed", "released"} or explicit - {state}):
        issues.append("The stated button position conflicts with the plan or the original record.")
    if len(explicit) > 1:
        issues.append("The sources disagree about the button position.")
    needs_button = bool(planned and not recorded - {"unspecified"})
    if needs_button and not state:
        issues.append("Identify whether the button was pressed or released.")
    if planned and not planned - {"unspecified"}:
        notes.append("Check the actual button position against the applicable test instruction.")
    if state and not (planned or recorded):
        issues.append("Remove the button assignment from this unrelated test.")
    return needs_button, state or next(iter(recorded - {"unspecified"}), "")


def _end(row):
    name = clean(row.get("part")).casefold()
    if re.search(r"\b(?:header|pcb|board)\b|板端", name):
        return "board"
    if re.search(r"\b(?:recept(?:acle)?|rec|cable)\b|线端", name):
        return "cable"
    return ""


def _assignment(block, review, issues, body):
    ends = defaultdict(set)
    for record in block["records"]:
        ends[record["direction"]].add(_end(record))
    choice = review.get("part_assignment", "")
    if not {"retention", "hold"} <= ends.keys():
        if choice:
            issues.append("Check the previous peak and hold assignment for this step.")
        return False
    peak, hold = ends["retention"], ends["hold"]
    ambiguous = "" in peak | hold or bool(peak & hold)
    if ambiguous or choice:
        if choice not in {"peak_board", "peak_cable"} or not clean(review.get("reason")):
            issues.append("Identify the peak and hold ends and explain the source assignment.")
            return True
        board_peak = choice == "peak_board"
    else:
        board_peak = peak == {"board"}
    body.append("Board peak, cable hold" if board_peak else "Cable peak, board hold")
    return ambiguous or bool(choice)


def _identity(block, target, review, issues):
    if force_stage_issue(block, target):
        issues.append("Check the mechanical item, Group, Step, stage and conditions against the Matrix.")
    for piece in components(block):
        issues.extend(piece.get("issues", []))
    if _execution_issue(condition="", description=review.get("reason") or "", method="", sample_note=""):
        issues.append("The review note indicates incomplete testing.")
    if block.get("retest") and not clean(review.get("reason")):
        issues.append("Check the retest or replacement separately and record its basis.")


def evaluate_force(block, target, review):
    issues, notes = list(block.get("issues", [])), []
    _identity(block, target, review, issues)
    needs_button, button = _conditions(block, target, review, issues, notes)
    groups, units, negative = readings(block, review, issues)
    limits, groups, units = force_limits(block, target, groups, units, issues)
    ids, parts, allocation_issues = _coverage(block, target, review, limits, issues, notes)
    table, body, warnings, violations = summarize(groups, units, limits, issues, magnitude=review.get("magnitude") is True)
    if button:
        body.append("Button " + button)
    needs_assignment = _assignment(block, review, issues, body)
    observed = observations(block, target, review, groups, limits, issues, body)
    outcomes = {item["direction"]: item["outcome"] for item in table}
    if "polarisation" in outcomes and not issues:
        outcomes["polarisation"] = observed["outcome"]
        table[0]["outcome"] = outcomes["polarisation"]
    required = set(limits) if limits else required_directions(target)
    decision = force_verdict(required, outcomes).lower()
    if "fail" in outcomes.values() or observed["outcome"] == "fail":
        decision = "fail"
    if decision == "pending" and not issues:
        issues.append("Check all required mechanical components before confirmation.")
    normal = not issues and decision == "pass" and not block.get("retest")
    unassigned = not review.get("allocation") and not review.get("specimens")
    share = normal and all(parts) and len(ids) in parts and (not allocation_issues or unassigned)
    issues.extend(allocation_issues)
    verify = bool(notes) and not review.get("verify_scope")
    if verify:
        issues.append("Verify the specimen scope and applicable test conditions.")
    preview = "\n".join(body)
    return dict(
        summary=preview, preview=preview, statistics=[], force_summary=table,
        suggested="pending" if issues else decision, issues=list(dict.fromkeys(issues)), notes=notes,
        needs_observation=observed["needs_dwv"], observation=observed["dwv"],
        needs_force_observation=observed["needs_force"], needs_button=needs_button,
        needs_assignment=needs_assignment, needs_magnitude=negative,
        needs_scope=bool(notes), sample_ids=ids, allocations=parts,
        limit_warning="\n".join(warnings), force_violations=violations, can_share=share,
        can_verify=normal and verify and not allocation_issues, can_declare=False,
    )
