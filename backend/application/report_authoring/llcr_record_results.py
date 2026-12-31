"""Derive ordinary contact-resistance outputs from reviewed Worksheet evidence."""

from collections import defaultdict

from backend.application.matrix_record_sample_quantity import resolve_matrix_record_sample_count
from backend.domain.group_management import active_events
from backend.domain.llcr_record_results import (
    CrRecordReading, CrRecordResults, LlcrRecordReading, LlcrRecordResults, LlcrRecordRun, LlcrRecordStep,
)
from backend.domain.report_authoring import ReportAuthoringConflict
from backend.domain.report_result_semantics import number
from backend.domain.resistance_review import evaluate_resistance, resistance_point_key
from backend.domain.resistance_review_limits import category_key, measured_millivolts
from backend.shared.operation_diagnostics import emit

from . import retest_evidence
from .delivery_scope import step_key
from .measurement_recheck import SourceChecks
from .measurement_summary import ResistanceClaims, measurement_rows
from .measurement_targets import electrical_targets
from .resistance_targets import dataset_steps
from .results_worksheet import plan_for_snapshot
from .worksheet_drafts import _digest


def read_llcr_record_results(worksheet, sources, project_id: str, matrix_id: str) -> LlcrRecordResults:
    return _read_record_results(worksheet, sources, project_id, matrix_id, "llcr")


def read_cr_record_results(worksheet, sources, project_id: str, matrix_id: str) -> CrRecordResults:
    return _read_record_results(worksheet, sources, project_id, matrix_id, "cr")


def _read_record_results(worksheet, sources, project_id, matrix_id, metric):
    """Read one Matrix's signed runs without opening ordinary outputs."""
    result_type = LlcrRecordResults if metric == "llcr" else CrRecordResults
    label_name = metric.upper()
    snapshot = worksheet.matrices.get_active_by_project(project_id)
    if (not snapshot or snapshot.version.project_id != project_id
            or snapshot.version.confirmed_matrix_id != matrix_id):
        raise ReportAuthoringConflict("The confirmed Matrix changed. Preview the test records again.")
    plan = plan_for_snapshot(snapshot)
    step_rows = {
        (group["id"], row["row_id"], row["token"]): group["label"]
        for group in plan["groups"] for row in group["rows"] if metric in row.get("metrics", ())
    }
    if not step_rows:
        return result_type(project_id, matrix_id, plan["revision"], "", ())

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
    execution = registry.progress_states(project_id, matrix_id)
    targets = electrical_targets(snapshot, plan, worksheet.read_points)
    contact_targets = {step_key(target): target for target in targets.values() if metric in target["metrics"]}
    linked = registry.associated_steps(project_id, matrix_id)
    if metric == "llcr":
        linked |= dataset_steps(worksheet, project_id, matrix_id, targets)
    reviews = sources.reviews(project_id, matrix_id)
    claims = ResistanceClaims(metric)
    measurement_rows(worksheet, sources, plan, drafts, linked, limits=limits, reviews=reviews, resistance_claims=claims)
    attempts = defaultdict(list)
    for receipt in reviews:
        for row in receipt["rows"]:
            if (row["metric"] == metric and row["status"] == "confirmed"
                    and row["suggested"] in {"pass", "fail"} and step_key(row) in step_rows):
                attempts[step_key(row)].append((receipt["request_id"], row))

    source_ids = {row["source_id"] for history in attempts.values() for _, row in history}
    source_ids.update(source_id for mapped in claims.mapped.values() for source_id, _ in mapped)
    originals = {source["id"]: source for source in sources.sources(project_id, source_ids=source_ids)} if source_ids else {}
    blocks = {(source["id"], block["block_id"]): block
              for source in originals.values() for block in source["blocks"] if block["metric"] == metric}
    try:
        ltr = worksheet.authoring.project_context(project_id, require_matching_ltr=True)["dl_number"]
    except ReportAuthoringConflict:
        ltr = ""
    checks = SourceChecks(worksheet, project_id, ltr, originals)
    steps, warnings = [], []
    if claims.unmapped:
        article = "An" if metric == "llcr" else "A"
        warnings.append(f"{article} {label_name} source needs a unique Matrix step assignment in Results Worksheet.")
        emit(f"{metric}_record_review_required", cause="unassigned_measurement")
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
            warnings.append(f"{label} / {key[2]}: a previous {label_name} receipt or retained original could not be verified.")
            emit(f"{metric}_record_review_required", cause="original_or_receipt_unavailable")
        status, message = _step_status(
            current, history, unverified, claims, key, blocks, contact_targets[key],
            execution.get(key), key in limits, key in pending, key in linked,
        )
        steps.append(LlcrRecordStep(*key, label, status, message, current, tuple(history)))
    return result_type(project_id, matrix_id, plan["revision"], ltr, tuple(steps), tuple(warnings))


def _agrees_with_signed_verdict(run: LlcrRecordRun) -> bool:
    outcomes = {reading.outcome for reading in run.readings}
    return bool(outcomes and "" not in outcomes and run.verdict == ("fail" if "fail" in outcomes else "pass"))


def _step_status(current, history, unverified, claims, key, blocks, target, execution, retest, pending, linked):
    label_name = claims.metric.upper()
    if pending:
        verdict = current.verdict if current else "review_required"
        return verdict, "Retest requested. Confirm the applicable readings after the new round."
    if current:
        return current.verdict, ""
    mapped = claims.mapped.get(key, ())
    if not retest and not linked and (key in claims.ambiguous or len(mapped) > 1):
        return "review_required", f"Check the competing or unassigned {label_name} measurements in Results Worksheet."
    if any(_missing_readings(blocks[identity], target, claims.metric) for identity in mapped if identity in blocks):
        return "missing_data", f"The {label_name} source is missing required readings. Check the original in Results Worksheet."
    if retest or mapped or history or unverified or linked:
        return "review_required", f"Verify and confirm the applicable {label_name} measurements in Results Worksheet."
    if execution == "tested":
        return "missing_data", f"The step is marked Tested. Confirm the {label_name} measurements in Results Worksheet."
    return "not_measured", ""


def _missing_readings(block, target, metric):
    records = block["records"]
    if not records or any(row["missing"] or row["value"] is None for row in records):
        return True
    if metric == "cr" and any(not row.get("current_a") for row in records):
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
    samples = resolve_matrix_record_sample_count(target["samples"], target["sample_note"], metric)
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
    specified = receipt.get("applied_currents") or {}
    cr = block["metric"] == "cr"
    if (cr or not criteria) and target and receipt["target_hash"] == _digest(target):
        # Recheck CR arithmetic and current provenance. Older receipts did not capture these applied limits.
        evaluation = evaluate_resistance(block, target, receipt)
        if evaluation["suggested"] == receipt["suggested"]:
            criteria = evaluation["criteria"]
            specified = evaluation["specified_currents"]
        elif cr:
            # Preserve readable history, but never project an unverified verdict into the current grid.
            criteria = {}
    readings = tuple(
        _reading(row, criteria, receipt.get("applied_requirement", ""),
                 specified=specified if cr else None)
        for row in block["records"] if not row["missing"] and row["value"] is not None
    )
    if not readings or len(readings) != len(block["records"]):
        return None
    baseline = receipt.get("initial_revision")
    return LlcrRecordRun(
        receipt["id"], request_id, receipt["version"], receipt.get("retest_completion", ""),
        source["id"], source["name"], source["sha256"], block["stage"], block["quantity"],
        receipt["suggested"], receipt["confirmed_by"], receipt["confirmed_at"], receipt["reason"],
        readings, f"{baseline[0]} v{baseline[1]}" if baseline else "",
    )


def _reading(row, criteria, historical_requirement, *, specified=None):
    limit = criteria.get(category_key(row["category"]))
    criterion = historical_requirement or "Historical criterion unavailable"
    outcome = ""
    if limit:
        quantity, operator, threshold = limit
        maximum = number(threshold)
        if quantity == "voltage_drop":
            criterion = f"Voltage drop {operator} {threshold} mV"
            value = measured_millivolts(row)
        else:
            marker = "\u0394R" if quantity == "delta" else "R"
            criterion = f"{marker} {operator} {threshold} {row['unit']}"
            value = number(row["value"])
        outcome = "fail" if value > maximum or (operator == "<" and value == maximum) else "pass"
    values = (
        row["sample_id"], row["category"], row["pair"], row["value"], row["unit"], row["raw_value"],
        row["source_unit"], row.get("corrected_value"), row.get("baseline_mohm"), row["sheet_name"],
        tuple(sorted((key, address) for key, address in row["source_cells"].items() if address)), criterion, outcome,
    )

    if specified is None:
        return LlcrRecordReading(*values)
    actual = row.get("current_a") if row.get("current_source") == "measured" else None
    required = specified.get(category_key(row["category"]))
    bulk = row.get("bulk_value")
    calculation = None
    if actual and row["source_unit"] in {"V", "mV"}:
        scale = " × 1000" if row["source_unit"] == "V" else ""
        correction = f" - {bulk}" if bulk is not None else ""
        calculation = f"({row['raw_value']}{correction}) {row['source_unit']} / {actual} A{scale} = {row['value']} mΩ"
    if not (required and actual and calculation):
        values = (*values[:-1], "")
    return CrRecordReading(
        *values, specified_current_a=required, actual_current_a=actual, bulk_voltage=bulk,
        calculation=calculation, source_specified_current_a=row.get("specified_current_a"),
    )
