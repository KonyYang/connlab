"""Derive ordinary LLCR outputs from the Results Worksheet's reviewed evidence."""

from collections import defaultdict

from backend.application.matrix_record_sample_quantity import resolve_matrix_record_sample_count
from backend.domain.group_management import active_events
from backend.domain.llcr_record_results import LlcrRecordReading, LlcrRecordResults, LlcrRecordRun, LlcrRecordStep
from backend.domain.report_authoring import ReportAuthoringConflict
from backend.domain.report_result_semantics import number
from backend.domain.resistance_review import evaluate_resistance, resistance_point_key
from backend.domain.resistance_review_limits import category_key
from backend.domain.step_execution import validate_history
from backend.shared.operation_diagnostics import emit

from . import retest_evidence
from .delivery_scope import step_key
from .measurement_recheck import SourceChecks
from .measurement_summary import LlcrClaims, measurement_rows
from .measurement_targets import electrical_targets
from .resistance_targets import dataset_steps
from .results_worksheet import plan_for_snapshot
from .worksheet_drafts import _digest


def read_llcr_record_results(worksheet, sources, project_id: str, matrix_id: str) -> LlcrRecordResults:
    """Read one Matrix's current and prior signed runs without opening ordinary outputs."""
    snapshot = worksheet.matrices.get_active_by_project(project_id)
    if (not snapshot or snapshot.version.project_id != project_id
            or snapshot.version.confirmed_matrix_id != matrix_id):
        raise ReportAuthoringConflict("The confirmed Matrix changed. Preview the test records again.")
    plan = plan_for_snapshot(snapshot)
    step_rows = {
        (group["id"], row["row_id"], row["token"]): group["label"]
        for group in plan["groups"] for row in group["rows"] if "llcr" in row.get("metrics", ())
    }
    if not step_rows:
        return LlcrRecordResults(project_id, matrix_id, plan["revision"], "", ())

    registry = worksheet.store
    drafts = {step_key(draft): draft for draft in registry.rows(project_id, matrix_id)}
    events = registry.management_events(project_id)
    limits = retest_evidence.completed_steps(events, matrix_id)
    pending = {
        (event['group_id'], step['row_id'], step['step_token'])
        for retest_id, event in active_events(events).items()
        if event['action'] == 'request' and event['matrix_id'] == matrix_id
        for step in event['steps'] if step['retest_id'] == retest_id
    }
    execution = validate_history(registry.progress_history(project_id, matrix_id))
    targets = electrical_targets(snapshot, plan, worksheet.read_points)
    llcr_targets = {step_key(target): target for target in targets.values() if "llcr" in target["metrics"]}
    linked = registry.associated_steps(project_id, matrix_id) | dataset_steps(worksheet, project_id, matrix_id, targets)
    reviews = sources.reviews(project_id, matrix_id)
    claims = LlcrClaims()
    measurement_rows(worksheet, sources, plan, drafts, linked, limits=limits, reviews=reviews, llcr_claims=claims)
    attempts = defaultdict(list)
    for receipt in reviews:
        for row in receipt["rows"]:
            if (row["metric"] == "llcr" and row["status"] == "confirmed"
                    and row["suggested"] in {"pass", "fail"} and step_key(row) in step_rows):
                attempts[step_key(row)].append((receipt["request_id"], row))

    source_ids = {row["source_id"] for history in attempts.values() for _, row in history}
    source_ids.update(source_id for mapped in claims.mapped.values() for source_id, _ in mapped)
    originals = {source["id"]: source for source in sources.sources(project_id, source_ids=source_ids)} if source_ids else {}
    blocks = {(source["id"], block["block_id"]): block
              for source in originals.values() for block in source["blocks"] if block["metric"] == "llcr"}
    try:
        ltr = worksheet.authoring.project_context(project_id, require_matching_ltr=True)["dl_number"]
    except ReportAuthoringConflict:
        ltr = ""
    checks = SourceChecks(worksheet, project_id, ltr, originals)
    steps, warnings = [], []
    if claims.unmapped:
        warnings.append("An LLCR source needs a unique Matrix step assignment in Results Worksheet.")
        emit("llcr_record_review_required", cause="unassigned_measurement")
    for key, label in step_rows.items():
        history, current, unverified = [], None, False
        for request_id, row in attempts[key]:
            source = originals.get(row["source_id"])
            block = blocks.get((row["source_id"], row["id"].removeprefix(row["source_id"] + ":")))
            run = _signed_run(request_id, row, source, block, targets.get(row["target_id"]), checks, ltr)
            if run is None:
                unverified = True
            elif ((run.review_id, run.version) == claims.confirmed.get(key)
                  and _agrees_with_signed_verdict(run)
                  and (key not in pending or run.verdict == "fail")
                  and execution.get(key) != "not_tested"):
                current = run
            else:
                history.append(run)
        if unverified:
            warnings.append(f"{label} / {key[2]}: a previous LLCR receipt or retained original could not be verified.")
            emit("llcr_record_review_required", cause="original_or_receipt_unavailable")
        status, message = _step_status(
            current, history, unverified, claims, key, blocks, llcr_targets[key],
            execution.get(key), key in limits, key in pending, key in linked,
        )
        steps.append(LlcrRecordStep(*key, label, status, message, current, tuple(history)))
    return LlcrRecordResults(project_id, matrix_id, plan["revision"], ltr, tuple(steps), tuple(warnings))


def _agrees_with_signed_verdict(run: LlcrRecordRun) -> bool:
    outcomes = {reading.outcome for reading in run.readings}
    return bool(outcomes and "" not in outcomes and run.verdict == ("fail" if "fail" in outcomes else "pass"))


def _step_status(current, history, unverified, claims, key, blocks, target, execution, retest, pending, linked):
    if pending:
        verdict = current.verdict if current else "review_required"
        return verdict, "Retest requested. Confirm the applicable readings after the new round."
    if current:
        return current.verdict, ""
    mapped = claims.mapped.get(key, ())
    if not retest and not linked and (key in claims.ambiguous or len(mapped) > 1):
        return "review_required", "Check the competing or unassigned LLCR measurements in Results Worksheet."
    if any(_missing_readings(blocks[identity], target) for identity in mapped if identity in blocks):
        return "missing_data", "The LLCR source is missing required readings. Check the original in Results Worksheet."
    if retest or mapped or history or unverified or linked:
        return "review_required", "Verify and confirm the applicable LLCR measurements in Results Worksheet."
    if execution == "tested":
        return "missing_data", "The step is marked Tested. Confirm the LLCR measurements in Results Worksheet."
    return "not_measured", ""


def _missing_readings(block, target):
    records = block["records"]
    if not records or any(row["missing"] or row["value"] is None for row in records):
        return True
    planned = {resistance_point_key(category_key(category), point)
               for category, points in target["expected_points"].items() for point in points}
    measured = defaultdict(set)
    for row in records:
        measured[row["sample_id"]].add(resistance_point_key(category_key(row["category"]), row["pair"]))
    if planned and all(pairs <= planned for pairs in measured.values()) and any(
        pairs < planned for pairs in measured.values()
    ):
        return True
    samples = resolve_matrix_record_sample_count(target["samples"], target["sample_note"], "llcr")
    if samples is not None and len(measured) < samples:
        return True
    return False


def _signed_run(request_id, receipt, source, block, target, checks, ltr):
    if (not source or not block or not ltr or receipt.get("project_dl") != ltr
            or receipt.get("source_sha256") != source["sha256"]
            or receipt.get("source_fingerprint") != _digest(block)
            or checks.issue(source, block["block_id"], receipt["source_fingerprint"])):
        return None
    criteria = receipt.get("applied_limits") or {}
    if not criteria and target and receipt["target_hash"] == _digest(target):
        # Earlier receipts used this same Matrix evaluator without saving the limits.
        evaluation = evaluate_resistance(block, target, receipt)
        if evaluation["suggested"] == receipt["suggested"]:
            criteria = evaluation["criteria"]
    readings = tuple(_reading(row, criteria, receipt.get("applied_requirement", ""))
                     for row in block["records"] if not row["missing"] and row["value"] is not None)
    if not readings or len(readings) != len(block["records"]):
        return None
    baseline = receipt.get("initial_revision")
    return LlcrRecordRun(
        receipt["id"], request_id, receipt["version"], receipt.get("retest_completion", ""),
        source["id"], source["name"], source["sha256"], block["stage"], block["quantity"],
        receipt["suggested"], receipt["confirmed_by"], receipt["confirmed_at"], receipt["reason"],
        readings, f"{baseline[0]} v{baseline[1]}" if baseline else "",
    )


def _reading(row, criteria, historical_requirement):
    limit = criteria.get(category_key(row["category"]))
    criterion = historical_requirement or "Historical criterion unavailable"
    outcome = ""
    if limit:
        quantity, operator, threshold = limit
        marker = "\u0394R" if quantity == "delta" else "R"
        criterion = f"{marker} {operator} {threshold} {row['unit']}"
        value, maximum = number(row["value"]), number(threshold)
        outcome = "fail" if value > maximum or (operator == "<" and value == maximum) else "pass"
    return LlcrRecordReading(
        row["sample_id"], row["category"], row["pair"], row["value"], row["unit"], row["raw_value"],
        row["source_unit"], row.get("corrected_value"), row.get("baseline_mohm"), row["sheet_name"],
        tuple(sorted((key, address) for key, address in row["source_cells"].items() if address)), criterion, outcome,
    )
