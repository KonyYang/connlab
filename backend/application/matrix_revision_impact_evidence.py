"""Inventory of registered, historical evidence. No filesystem or Office access."""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import InvalidOperation

from backend.application.matrix_result_intent import llcr_dataset_issue
from backend.application.report_authoring.llcr_projection import applied_dataset_evidence
from backend.application.report_authoring.service import ReportAuthoringService
from backend.domain.enums import ProjectOutputKind
from backend.domain.force_semantics import force_direction, force_directions
from backend.domain.report_authoring import ReportAuthoringState


_MALFORMED = (KeyError, TypeError, ValueError, InvalidOperation)


@dataclass
class RevisionEvidence:
    links: dict[tuple[str, str, str], list[str]] = field(default_factory=lambda: defaultdict(list))
    inventory: list[dict[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def describe(self, label, detail):
        self.inventory.append({"label": label, "detail": detail})

    def link(self, key, label):
        if all(key) and label not in self.links[key]:
            self.links[key].append(label)


def _record_inventory(review, version, records):
    matrix_key = f"matrix:{version.confirmed_matrix_id}@{version.confirmed_revision}"
    categories = {
        "Test Record": {ProjectOutputKind.TEST_RECORD_FORM},
        "Test Status": {ProjectOutputKind.TEST_STATUS},
        "Workbooks": {ProjectOutputKind.LLCR_RECORD_FORM, ProjectOutputKind.CR_RECORD_FORM,
                      ProjectOutputKind.IR_DWV_RECORD_FORM},
    }
    for label, kinds in categories.items():
        selected = [record for record in records if record.output_kind in kinds]
        bound = [record for record in selected
                 if matrix_key in (record.source_context_signature or "").removeprefix("test-status:").split("|")]
        statuses = ", ".join(f"{count} {key}" for key, count in Counter(r.status for r in bound).items())
        detail = f"{len(bound)} registered for this Matrix" + (f" ({statuses})" if statuses else "")
        if len(selected) > len(bound):
            detail += f" · {len(selected) - len(bound)} older or unverified"
        review.describe(label, detail)


def _receipt(output):
    # A new base with no reconciliations legitimately omits evidence. Explicit
    # null or a non-object is unreadable, not evidence of an empty history.
    if not isinstance(output, dict) or not isinstance(output.get("operation"), str):
        return None
    evidence = output.get("evidence", {})
    return evidence if isinstance(evidence, dict) else None


def _step_key(target):
    if isinstance(target, dict):
        key = tuple(target.get(k) for k in ("group_id", "row_id", "step_token"))
        if all(isinstance(value, str) and value for value in key):
            return key
    return None


def _photo_receipts(review, matrix_id, outputs):
    photos = 0
    complete = True
    for output in outputs:
        evidence = _receipt(output)
        if evidence is None:
            complete = False
            continue
        plan = evidence.get("photo_plan")
        if plan is None:
            continue
        if not isinstance(plan, dict) or not plan.get("matrix_id"):
            complete = False
            continue
        if plan["matrix_id"] != matrix_id:
            continue
        assignments = evidence.get("assignments", [])
        if not isinstance(assignments, (list, tuple)):
            complete = False
            continue
        for photo in assignments:
            if isinstance(photo, dict) and photo.get("scope", "step") != "step":
                continue
            key = _step_key(photo)
            if not key:
                complete = False
                continue
            photos += 1
            review.link(key, "Photo · Word history")
    if not complete:
        review.warnings.append("Word photo receipts could not be verified. Check the step photos manually.")
        return "photo receipts unverified"
    return f"{photos} step photo receipts for this Matrix"


def _direction_label(result):
    if result.get("kind") != "mechanical":
        return ""
    data = result.get("data")
    # Paired workbooks use force_component. Individually reviewed results
    # use test_type and workbook_component. A step label alone proves neither.
    fields = ("force_component", "test_type", "workbook_component")
    if not isinstance(data, dict) or any(data.get(k) is not None and not isinstance(data[k], str) for k in fields):
        return "direction unknown"
    direction = force_direction(result) or data.get("workbook_component")
    if (data.get("test_type") == "retention" and not direction
            and not force_directions(str(result["target"].get("test_item") or ""))):
        return ""
    if any(data.get(k) and data[k] != direction for k in fields):
        return "direction unknown"
    return {"mating": "Mating", "unmating": "Withdraw"}.get(direction, "direction unknown")


def _word_result_ids(state):
    if any(_receipt(output) is None for output in state.outputs):
        return None
    try:
        return set(ReportAuthoringService.active_result_ids(state))
    except (*_MALFORMED, AttributeError):
        # A broken reconciliation or invalidation entry can retire earlier
        # results. Never skip it and revive the earlier Word links.
        return None


def _result_inventory(review, matrix_id, state):
    results = [r for r in state.results if isinstance(r, dict) and r.get("matrix_id") == matrix_id]
    applied = _word_result_ids(state)
    if applied is None:
        review.warnings.append("Word result receipts could not be verified. Check the stored results against Word.")
    for result in results:
        key = _step_key(result.get("target"))
        if not key:
            review.warnings.append("A result target could not be verified. Check the original Matrix step.")
            continue
        direction = _direction_label(result)
        suffix = f" · {direction}" if direction else ""
        review.link(key, f"{result.get('kind', 'Result')}{suffix} · {result.get('outcome') or 'pending'}")
        if applied is not None and result["result_id"] in applied:
            review.link(key, f"Word{suffix} · result receipt")
    links = ("Word links unverified" if applied is None else
             f"{sum(r['result_id'] in applied for r in results)} linked to Word")
    review.describe("Judgements", f"{len(results)} stored results for this Matrix · {links}")


def _report_inventory(review, matrix_id, state: ReportAuthoringState, latest_word):
    mappings = [m for m in state.mappings if m.matrix_id == matrix_id]
    for item in mappings:
        review.link((item.group_id, item.row_id, item.step_token), f"{item.kind} · {item.status}")
    photos = _photo_receipts(review, matrix_id, state.outputs)
    review.describe("Evidence", f"{len(mappings)} mappings · {photos}")
    _result_inventory(review, matrix_id, state)
    word = f"{len(state.outputs)} project Word updates · {len(state.customer_outputs)} customer reports"
    if latest_word:
        scope = "this Matrix" if latest_word.confirmed_matrix_id == matrix_id else "another Matrix"
        word += f" · draft r{latest_word.revision} for {scope}"
    if state.delivery:
        word += " · delivery history"
    review.describe("Word", word)


def _llcr_inventory(review, active, dataset, state, latest_word):
    receipt = None
    if state is not None and all(_receipt(output) is not None for output in state.outputs):
        receipt = applied_dataset_evidence(state.outputs)
        if receipt is None:
            receipt = {}
    if not isinstance(receipt, dict):
        review.warnings.append("LLCR Word receipts could not be verified. Check Appendix A manually.")
        receipt = {}
    if dataset is None:
        detail = "No registered LLCR dataset"
    elif (dataset.confirmed_matrix_id != active.version.confirmed_matrix_id
          or dataset.confirmed_matrix_revision != active.version.confirmed_revision):
        detail = f"Latest LLCR dataset r{dataset.revision} belongs to another Matrix"
    else:
        issue = llcr_dataset_issue(active, dataset)
        if issue:
            review.warnings.append(issue)
        detail = f"LLCR r{dataset.revision} · {len(dataset.payload.entries)} results"
        linked = receipt.get("dataset_id") == dataset.dataset_id
        if linked:
            detail += " · Word receipt"
        if latest_word and latest_word.result_dataset_id == dataset.dataset_id:
            detail += " · draft receipt"
        for entry in dataset.payload.entries:
            outcome = "review" if issue else entry.confirmed_outcome or "pending"
            review.link((entry.confirmed_group_id, entry.confirmed_row_id, entry.matrix_step_token),
                        f"LLCR · Appendix A · {outcome}" + (" · Word receipt" if linked else ""))
    review.describe("Appendix A", detail)


def revision_evidence(active, outputs, reports, datasets) -> RevisionEvidence:
    review = RevisionEvidence()
    if active is None:
        return review
    version = active.version
    project_id = version.project_id
    # Incomplete older metadata must not appear as a successful zero-count review.
    try:
        _record_inventory(review, version, outputs.list_by_project(project_id))
    except _MALFORMED:
        review.warnings.append("Test Record and workbook metadata could not be verified. Check the project files.")
    state = None
    latest_word = None
    try:
        state = reports.get(project_id)
        latest_word = datasets.latest_report_revision(project_id)
        _report_inventory(review, version.confirmed_matrix_id, state, latest_word)
    except _MALFORMED:
        review.warnings.append("Some report links could not be verified. Check evidence, results and Word manually.")
    try:
        _llcr_inventory(review, active, datasets.latest_dataset(project_id), state, latest_word)
    except _MALFORMED:
        review.warnings.append("LLCR data could not be verified. Check the workbook and Appendix A manually.")
    return review
