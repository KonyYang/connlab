"""Inventory of registered, historical evidence. No filesystem or Office access."""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import InvalidOperation

from backend.application.matrix_result_intent import llcr_dataset_issue
from backend.application.report_authoring.llcr_projection import applied_dataset_evidence
from backend.application.report_authoring.service import ReportAuthoringService
from backend.domain.enums import ProjectOutputKind
from backend.domain.report_authoring import ReportAuthoringState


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


def _report_inventory(review, matrix_id, state: ReportAuthoringState, latest_word):
    mappings = [m for m in state.mappings if m.matrix_id == matrix_id]
    for item in mappings:
        review.link((item.group_id, item.row_id, item.step_token), f"{item.kind} · {item.status}")
    photos = 0
    for output in state.outputs:
        evidence = output.get("evidence", {})
        if (evidence.get("photo_plan") or {}).get("matrix_id") != matrix_id:
            continue
        for photo in evidence.get("assignments", []):
            key = tuple(photo.get(k) for k in ("group_id", "row_id", "step_token"))
            if all(key):
                photos += 1
                review.link(key, "Photo · Word history")
    review.describe("Evidence", f"{len(mappings)} mappings · {photos} step photo receipts for this Matrix")
    results = [r for r in state.results if r.get("matrix_id") == matrix_id]
    applied = set(ReportAuthoringService.active_result_ids(state))
    for result in results:
        key = tuple(result["target"].get(k) for k in ("group_id", "row_id", "step_token"))
        review.link(key, f"{result.get('kind', 'Result')} · {result.get('outcome') or 'pending'}")
        if result["result_id"] in applied:
            review.link(key, "Word · result receipt")
    review.describe("Judgements", f"{len(results)} stored results for this Matrix · "
                    f"{sum(r['result_id'] in applied for r in results)} linked to Word")
    word = f"{len(state.outputs)} project Word updates · {len(state.customer_outputs)} customer reports"
    if latest_word:
        scope = "this Matrix" if latest_word.confirmed_matrix_id == matrix_id else "another Matrix"
        word += f" · draft r{latest_word.revision} for {scope}"
    if state.delivery:
        word += " · delivery history"
    review.describe("Word", word)


def _llcr_inventory(review, active, dataset, state, latest_word):
    receipt = applied_dataset_evidence(state.outputs) or {}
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
    malformed = (KeyError, TypeError, ValueError, InvalidOperation)
    try:
        _record_inventory(review, version, outputs.list_by_project(project_id))
    except malformed:
        review.warnings.append("Test Record and workbook metadata could not be verified. Check the project files.")
    state = ReportAuthoringState(project_id)
    latest_word = None
    try:
        state = reports.get(project_id)
        latest_word = datasets.latest_report_revision(project_id)
        _report_inventory(review, version.confirmed_matrix_id, state, latest_word)
    except malformed:
        review.warnings.append("Some report links could not be verified. Check evidence, results and Word manually.")
    try:
        _llcr_inventory(review, active, datasets.latest_dataset(project_id), state, latest_word)
    except malformed:
        review.warnings.append("LLCR data could not be verified. Check the workbook and Appendix A manually.")
    return review
