"""Bind the approval of a Matrix revision to its content, including separately saved measurements."""

from dataclasses import replace
from hashlib import sha256

from backend.application.matrix_editor_session_contracts import (
    MatrixEditorSessionConfirmCommand,
    MatrixEditorSessionReviewChangedError,
)
from backend.application.matrix_editor_session_signature import (
    build_matrix_editor_saved_payload_signature,
    build_project_matrix_draft_payload_signature,
)
from backend.application.matrix_step_quantity_authority_comparison import canonical_draft_step_quantities
from backend.domain import ConfirmedMatrixSnapshot, ProjectMatrixDraftSnapshot, ProjectMatrixDraftStatus


def _empty_placeholder(item):
    # Recovering a missing draft can create blank measurement rows. They
    # carry no settings and cannot authorize a count, plan or judgement.
    return (
        item.source in {"manual_required", "confirmed_matrix_carry_forward"}
        and item.review_required and item.review_reason == "Quantity setup not confirmed."
        and not item.test_points_per_sample and not item.readings_per_point
        and not item.contact_points_per_sample and item.contact_plan is None
    )


def _replacement_state(draft: ProjectMatrixDraftSnapshot | None):
    if draft is None:
        return None
    record = draft.record
    return (
        record.project_matrix_draft_id, record.project_id, record.status.value,
        record.source_import_id, record.source_snapshot_id, record.base_confirmed_matrix_id,
        build_project_matrix_draft_payload_signature(draft), canonical_draft_step_quantities(draft),
        tuple((g.draft_group_id, g.source_group_snapshot_id) for g in draft.groups),
        tuple((r.draft_row_id, r.source_row_snapshot_id) for r in draft.rows),
    )


def matching_saved_content(command, draft):
    if draft and build_project_matrix_draft_payload_signature(draft) == build_matrix_editor_saved_payload_signature(command):
        return draft
    return None


def review_signature(
    command: MatrixEditorSessionConfirmCommand,
    active: ConfirmedMatrixSnapshot | None,
    saved: ProjectMatrixDraftSnapshot | None,
    *, replacement: ProjectMatrixDraftSnapshot | None = None,
) -> str:
    """Use the same normalized text as autosave, plus Matrix and measurement authority."""
    version = active.version if active else None
    quantities = ()
    # Revision creation assigns new draft IDs. Retain the stable provenance,
    # so swapping equal-looking source rows invalidates their prior review.
    origin = saved or command
    groups = sorted(origin.groups, key=lambda item: item.group_order)
    rows = sorted(origin.rows, key=lambda item: item.row_order)
    if saved is not None:
        retained = tuple(item for item in saved.step_quantities if not _empty_placeholder(item))
        quantities = canonical_draft_step_quantities(replace(saved, step_quantities=retained))
    reviewed = (
        command.project_id,
        version.confirmed_matrix_id if version else None,
        version.confirmed_revision if version else None,
        command.source_import_id or (version.source_import_id if version else None),
        command.source_snapshot_id or (version.source_snapshot_id if version else None),
        tuple(group.source_group_snapshot_id for group in groups),
        tuple(row.source_row_snapshot_id for row in rows),
        build_matrix_editor_saved_payload_signature(command),
        quantities,
        _replacement_state(replacement),
    )
    return sha256(repr(reviewed).encode("utf-8")).hexdigest()


def require_review_signature(
    command: MatrixEditorSessionConfirmCommand,
    active: ConfirmedMatrixSnapshot,
    saved: ProjectMatrixDraftSnapshot | None = None,
    *, replacement: ProjectMatrixDraftSnapshot | None = None,
) -> None:
    if command.reviewed_matrix_id is None:
        return
    if (not command.reviewed_signature
            or command.reviewed_signature != review_signature(command, active, saved, replacement=replacement)
            or (saved is not None and not matching_saved_content(command, saved))):
        raise MatrixEditorSessionReviewChangedError(
            "The Matrix definition or measurement setup changed. Review the revision again before confirming."
        )


def require_replacement_before_save(command, active, target: ProjectMatrixDraftSnapshot | None) -> None:
    """A fresh import may have no autosave tokens. Its reviewed source draft is still mandatory."""
    record = target.record if target else None
    expected_id = (command.expected_editor_draft_id or "").strip()
    expected_payload = (command.expected_saved_payload_signature or "").strip()
    if (not record or record.status != ProjectMatrixDraftStatus.DRAFT
            or record.project_id != command.project_id or record.base_confirmed_matrix_id is not None
            or record.source_import_id != (command.source_import_id or "").strip()
            or record.source_snapshot_id != (command.source_snapshot_id or "").strip()
            or ((expected_id or expected_payload)
                and (expected_id != record.project_matrix_draft_id
                     or expected_payload != build_project_matrix_draft_payload_signature(target)))):
        raise MatrixEditorSessionReviewChangedError(
            "The imported Matrix draft changed. Reload the current draft and review it before confirming."
        )
    require_review_signature(command, active, matching_saved_content(command, target), replacement=target)
