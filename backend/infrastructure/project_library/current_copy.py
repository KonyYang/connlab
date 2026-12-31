"""One-way projection of a validated legacy capture. Only the detached row dictionaries change."""
import json

from backend.application.report_authoring.internal_state import ordinary_template_workspace
from backend.domain.group_progress import restrictions, test_times
from backend.domain.project_library import ProjectLibraryConflict
from backend.domain.step_execution import ExecutionStart, validate_history
from backend.infrastructure.storage.repositories.current_execution import encode_start
from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
from backend.infrastructure.storage.repositories.results_worksheet import WorksheetRepository
from .ownership import PARENTS


def _require(condition, reason):
    if not condition:
        raise ProjectLibraryConflict(f"Cannot extract a current copy. {reason} Keep the original project.")


def _execution(store, rows, project, matrix, targets):
    for record in rows["step_execution_revisions"]:
        for change in json.loads(record["payload_json"])["changes"]:
            key = record["matrix_id"], change["group_id"], change["row_id"], change["step_token"]
            _require(key in targets, "An execution has no unambiguous current step.")
    initial = store.initial_progress(matrix)
    history = store.progress_history(project, matrix)
    states = validate_history(history, initial=initial)
    times = test_times(history, initial=initial)
    for key, at in store.last_exclusions(project, matrix).items():
        restriction, _ = restrictions((None, None), False, states.get(key), times.get(key), at)
        _require(not restriction, "A previous exclusion conflicts with a later result.")
    # All existing actions predate this standalone copy. Start its optimistic counters
    # together, without manufacturing execution actions or dates.
    start = ExecutionStart(states, times, dict.fromkeys(states, 1))
    rows["step_execution_revisions"] = []
    return encode_start(start)


def _results(store, rows, project, matrix, targets):
    originals, expected = {}, set()
    for record in rows["results_worksheet_revisions"]:
        key = record["matrix_id"], record["group_id"], record["row_id"], record["step_token"]
        _require(key in targets, "A result has no unambiguous current step.")
        expected.add(targets[key])
        originals[record["request_id"]] = record
    latest = store.latest(project, matrix)
    _require(latest.keys() == expected, "A worksheet cannot be carried safely.")
    projected = []
    for key, (request, _, data) in latest.items():
        record = originals[request]
        _require(not any(data.get(k) for k in ("decision", "measurement_id", "temperature_basis",
                                              "revocation", "reviewed_scope")),
                 "A worksheet has a protected review or measurement.")
        projected.append(dict(record, matrix_id=matrix, group_id=key[0], row_id=key[1], step_token=key[2],
                              payload_json=json.dumps(data, ensure_ascii=False)))
    rows["results_worksheet_revisions"] = projected


def _sources(session, rows, project, matrix, targets):
    reports = ReportAuthoringRepository(session)
    report = reports.get(project)
    _require(not (report.outputs and not ordinary_template_workspace(report)
                  or report.delivery or report.results or report.customer_outputs or report.assembly_plan
                  or any(d.get("formal_release") for d in reports.completed_deliveries(project))),
             "This project contains protected report or delivery records.")
    for revision in rows["report_authoring_revisions"]:
        payload = json.loads(revision["payload_json"])
        for item in payload.get("mappings", ()):
            if not item.get("matrix_id"):
                continue
            key = item["matrix_id"], item["group_id"], item["row_id"], item["step_token"]
            _require(key in targets and item["kind"] in ("photo", "temperature") and not item.get("report_target"),
                     "A source mapping cannot be moved safely.")
            group, line, token = targets[key]
            item.update(matrix_id=matrix, group_id=group, row_id=line, step_token=token)
        revision["payload_json"] = json.dumps(payload, ensure_ascii=False, sort_keys=True)


def _fees(rows, root):
    # Keep the real rebased quote, including operator edits. Never transfer the sign-off
    # from a different plan onto that quote. Those receipts remain in the original.
    for name in ("fee_evaluation_pricing_draft_edits", "confirmed_fee_versions"):
        current = [r for r in rows[name] if r["confirmed_matrix_id"] == root["confirmed_matrix_id"]
                   and r["confirmed_revision"] == root["confirmed_revision"]]
        if name == "fee_evaluation_pricing_draft_edits":
            _require(not rows[name] or current, "There is no current pricing draft.")
        rows[name] = current
    # Automatic pricing can leave a pending calculation on an already published scratch
    # draft. Only ignore it if the current quote for that rule actually exists.
    published = {r["project_matrix_draft_id"] for r in rows["confirmed_matrix_versions"]}
    rules = {r["fee_rule_version_id"] for r in rows["fee_evaluation_pricing_draft_edits"]}
    for entry in rows["matrix_fee_pending_rebases"]:
        _require(entry["project_matrix_draft_id"] in published and entry["fee_rule_version_id"] in rules,
                 "A pricing calculation was not published.")
    rows["matrix_fee_pending_rebases"] = []


def extract_plan(session, rows):
    active = [r for r in rows["confirmed_matrix_versions"] if r["is_active_authority"]]
    _require(len(active) == 1 and active[0].get("current_execution_json") is None,
             "Select a legacy project with one active plan.")
    root = active[0]
    project, matrix = root["project_id"], root["confirmed_matrix_id"]
    owner, = rows["projects"]
    _require(owner["lifecycle_state"] == owner["registry_state"] == "active",
             "The project is not active.")
    _require(not any(r["submitted_at"] or r["submit_operation_id"]
                     for r in rows["project_public_folder_workflow_states"]),
             "A submitted project must retain its original approval data.")
    for name in ("group_management_events", "group_completion_events", "measurement_review_revisions",
                 "result_dataset_revisions", "report_draft_revisions"):
        _require(not rows[name], f"Protected or pending records in {name} need their original plan.")
    _require(all(r["status"] == "superseded" for r in rows["project_matrix_draft_records"]),
             "Finish the open Matrix edit before extracting.")
    store = WorksheetRepository(session)
    targets = store.current_step_references(project, matrix)
    for step in rows["confirmed_matrix_step_quantities"]:
        if step["confirmed_matrix_id"] == matrix:
            key = (step["confirmed_group_id"], step["confirmed_row_id"],
                   str(step["step_sequence"]) + (step["step_suffix_note"] or ""))
            targets[matrix, *key] = key
    root["current_execution_json"] = _execution(store, rows, project, matrix, targets)
    _results(store, rows, project, matrix, targets)
    _sources(session, rows, project, matrix, targets)
    _fees(rows, root)
    rows["confirmed_matrix_versions"] = [root]
    rows["project_matrix_draft_records"] = [
        dict(r, base_confirmed_matrix_id=None) for r in rows["project_matrix_draft_records"]
        if r["project_matrix_draft_id"] == root["project_matrix_draft_id"]]
    for name, (parent, foreign_key, primary_key) in PARENTS.items():
        if parent in ("confirmed_matrix_versions", "project_matrix_draft_records"):
            rows[name] = [r for r in rows[name] if r[foreign_key] == root[primary_key]]
