"""Publication mixin for Matrix Editor sessions."""

from __future__ import annotations

import json

from backend.application.matrix_step_identity import continue_steps

from backend.application.confirmed_matrix_authority_service import (
    ConfirmProjectMatrixDraftCommand,
    ConfirmedMatrixAuthorityConflictError,
    ConfirmedMatrixAuthorityError,
    ConfirmedMatrixAuthorityNotFoundError,
)
from backend.application.matrix_import_commit_service import (
    MatrixImportCommitCommand,
    MatrixImportCommitError,
    MatrixImportCommitNotFoundError,
)
from backend.application.matrix_revision_flow_service import (
    CreateMatrixRevisionDraftCommand,
    MatrixRevisionFlowConflictError,
)
from backend.application.matrix_fee_pending_rebase_service import (
    DeletePendingRebaseForMatrixDraftCommand,
    MatrixFeePendingRebaseResult,
    RebaseAfterMatrixAutosaveCommand,
)
from backend.application.matrix_fee_rebase_promotion_service import (
    MatrixFeeRebasePromotionResult,
    PromoteMatrixFeeRebaseCommand,
)
from backend.domain import (
    ConfirmedMatrixSnapshot,
    ProjectMatrixDraftSnapshot,
)
from backend.application.matrix_editor_session_contracts import (
    MatrixEditorSessionError,
    MatrixEditorSessionActiveChangedError,
    MatrixEditorSessionConfirmCommand,
    MatrixEditorSessionConfirmResult,
)
from backend.application.matrix_editor_confirmed_snapshot_builder import (
    _build_confirmed_snapshot_from_session_draft,
)
from backend.application.matrix_revision_impact_signature import require_replacement_before_save, require_review_signature
from backend.application.matrix_editor_session_signature import (
    _build_manual_preview_payload,
    build_project_matrix_draft_payload_signature,
)


class MatrixEditorSessionPublicationMixin:
    def _initialize_fee_after_first_matrix_confirm(
        self,
        *,
        project_id: str,
        confirmed: ConfirmedMatrixSnapshot,
    ) -> MatrixFeeRebasePromotionResult:
        try:
            return self._fee_rebase_promotion.initialize_after_first_matrix_confirm(
                project_id=project_id,
                new_confirmed_matrix=confirmed,
                fee_rule_version_id=self._fee_rule_version_provider(),
            )
        except Exception as exc:  # noqa: BLE001 - non-fatal Matrix Confirm hook.
            return MatrixFeeRebasePromotionResult(
                status="failed",
                error=f"Fee default promotion failed: {exc}",
            )

    def _promote_fee_rebase_after_matrix_confirm(
        self,
        *,
        project_id: str,
        saved_draft: ProjectMatrixDraftSnapshot,
        previous_active: ConfirmedMatrixSnapshot,
        confirmed: ConfirmedMatrixSnapshot,
    ) -> MatrixFeeRebasePromotionResult:
        try:
            return self._fee_rebase_promotion.promote_after_matrix_confirm(
                PromoteMatrixFeeRebaseCommand(
                    project_id=project_id,
                    saved_matrix_draft=saved_draft,
                    saved_matrix_draft_payload_signature=(
                        build_project_matrix_draft_payload_signature(saved_draft)
                    ),
                    previous_confirmed_matrix=previous_active,
                    new_confirmed_matrix=confirmed,
                    fee_rule_version_id=self._fee_rule_version_provider(),
                )
            )
        except Exception as exc:  # noqa: BLE001 - non-fatal Matrix Confirm hook.
            return MatrixFeeRebasePromotionResult(
                status="failed",
                error=f"Fee rebase promotion failed: {exc}",
            )

    def _publish_saved_revision_result(
        self,
        *,
        command: MatrixEditorSessionConfirmCommand,
        project_id: str,
        saved_draft: ProjectMatrixDraftSnapshot,
        active: ConfirmedMatrixSnapshot,
        confirmed_by: str,
    ) -> MatrixEditorSessionConfirmResult:
        confirmed = self._publish_saved_revision(
            command=command,
            draft=saved_draft,
            active=active,
            confirmed_by=confirmed_by,
        )
        promotion = self._promote_fee_rebase_after_matrix_confirm(
            project_id=project_id,
            saved_draft=saved_draft,
            previous_active=active,
            confirmed=confirmed,
        )
        return MatrixEditorSessionConfirmResult(
            publish_status="published",
            message=f"Matrix confirmed (v{confirmed.version.confirmed_revision}).",
            confirmed_snapshot=confirmed,
            fee_rebase_promotion_status=promotion.status,
            fee_rebase_promotion_summary=promotion.summary,
            fee_rebase_promotion_error=promotion.error,
        )

    def _publish_saved_revision(
        self,
        *,
        command: MatrixEditorSessionConfirmCommand,
        draft: ProjectMatrixDraftSnapshot,
        active: ConfirmedMatrixSnapshot,
        confirmed_by: str,
    ) -> ConfirmedMatrixSnapshot:
        revision_snapshot = _build_confirmed_snapshot_from_session_draft(
            draft=draft,
            confirmed_by=confirmed_by,
            confirmed_revision=active.version.confirmed_revision + 1,
            source_import_id=active.version.source_import_id,
            source_snapshot_id=active.version.source_snapshot_id,
        )
        try:
            return self._confirmed.supersede_active_and_create_snapshot(
                previous_active_confirmed_matrix_id=active.version.confirmed_matrix_id,
                snapshot=continue_steps(active, revision_snapshot),
                superseded_reason="Matrix Editor saved draft confirm.",
                condition_action=command.condition_action,
                condition_token=command.condition_token,
            )
        except LookupError as exc:
            raise MatrixEditorSessionActiveChangedError(
                "Matrix was updated. Reload the latest Matrix to continue."
            ) from exc

    def _publish_as_revision(
        self,
        command: MatrixEditorSessionConfirmCommand,
        active: ConfirmedMatrixSnapshot,
        confirmed_by: str,
    ) -> ConfirmedMatrixSnapshot:
        draft_record = self._drafts.get_by_project_and_base_confirmed_matrix(
            command.project_id,
            active.version.confirmed_matrix_id,
        )
        if draft_record is None:
            try:
                created = self._matrix_revision.create_revision_draft(
                    CreateMatrixRevisionDraftCommand(project_id=command.project_id)
                )
            except MatrixRevisionFlowConflictError as exc:
                raise MatrixEditorSessionActiveChangedError(
                    "Matrix was updated. Reload the latest Matrix to continue."
                ) from exc
            draft_id = created.record.project_matrix_draft_id
        else:
            draft_id = draft_record.project_matrix_draft_id
        saved_snapshot = self._save_payload_to_draft(command, draft_id)
        revision_snapshot = _build_confirmed_snapshot_from_session_draft(
            draft=saved_snapshot,
            confirmed_by=confirmed_by,
            confirmed_revision=active.version.confirmed_revision + 1,
            source_import_id=active.version.source_import_id,
            source_snapshot_id=active.version.source_snapshot_id,
        )
        try:
            return self._confirmed.supersede_active_and_create_snapshot(
                previous_active_confirmed_matrix_id=active.version.confirmed_matrix_id,
                snapshot=continue_steps(active, revision_snapshot),
                superseded_reason="Matrix Editor session confirm.",
            )
        except LookupError as exc:
            raise MatrixEditorSessionActiveChangedError(
                "Matrix was updated. Reload the latest Matrix to continue."
            ) from exc

    def _publish_with_source_replacement(
        self,
        *,
        command: MatrixEditorSessionConfirmCommand,
        active: ConfirmedMatrixSnapshot,
        confirmed_by: str,
    ) -> ConfirmedMatrixSnapshot:
        source_import_id = (command.source_import_id or "").strip()
        source_snapshot_id = (command.source_snapshot_id or "").strip()
        if not source_import_id or not source_snapshot_id:
            raise MatrixEditorSessionError(
                "Source matrix lineage is required after changing source."
            )
        draft_record = self._drafts.get_by_project_and_source_import(
            command.project_id,
            source_import_id,
        )
        target = None
        if command.reviewed_matrix_id is not None:
            # Saving here rewrites the import. Check its prior state while it
            # still contains any newer changes made by a different editor.
            target = self._drafts.get(draft_record.project_matrix_draft_id) if draft_record else None
            require_replacement_before_save(command, active, target)
        if draft_record is None:
            raise MatrixEditorSessionError(
                "Source matrix draft is not available. Re-import and select groups again."
            )
        saved_snapshot = self._save_payload_to_draft(
            command,
            draft_record.project_matrix_draft_id,
        )
        require_review_signature(command, active, saved_snapshot, replacement=target)
        replacement_snapshot = _build_confirmed_snapshot_from_session_draft(
            draft=saved_snapshot,
            confirmed_by=confirmed_by,
            confirmed_revision=active.version.confirmed_revision + 1,
            source_import_id=source_import_id,
            source_snapshot_id=source_snapshot_id,
        )
        try:
            return self._confirmed.supersede_active_and_create_snapshot(
                previous_active_confirmed_matrix_id=active.version.confirmed_matrix_id,
                snapshot=replacement_snapshot,
                superseded_reason="Matrix Editor source replacement confirm.",
            )
        except LookupError as exc:
            raise MatrixEditorSessionActiveChangedError(
                "Matrix was updated. Reload the latest Matrix to continue."
            ) from exc

    def _publish_as_first_authority(
        self,
        command: MatrixEditorSessionConfirmCommand,
        selected_group_keys: tuple[str, ...],
        confirmed_by: str,
    ) -> ConfirmedMatrixSnapshot:
        # Import already established source/method authority. Confirm its working draft
        # instead of importing it again and losing lineage or requiring source files anew.
        existing = self._get_unconfirmed_editor_draft(command.project_id)
        if existing is not None and self._matches_unconfirmed_editor_draft(command, existing):
            draft_id = existing.record.project_matrix_draft_id
            self._save_payload_to_draft(command, draft_id)
            try:
                return self._confirmed_authority.confirm_draft(
                    ConfirmProjectMatrixDraftCommand(
                        project_id=command.project_id,
                        project_matrix_draft_id=draft_id,
                        confirmed_by=confirmed_by,
                    )
                )
            except (
                ConfirmedMatrixAuthorityError,
                ConfirmedMatrixAuthorityConflictError,
                ConfirmedMatrixAuthorityNotFoundError,
            ) as exc:
                raise MatrixEditorSessionError(str(exc)) from exc
        draft = self._create_manual_editor_draft(command, selected_group_keys)
        draft_id = draft.record.project_matrix_draft_id
        self._save_payload_to_draft(command, draft_id)
        try:
            return self._confirmed_authority.confirm_draft(
                ConfirmProjectMatrixDraftCommand(
                    project_id=command.project_id,
                    project_matrix_draft_id=draft_id,
                    confirmed_by=confirmed_by,
                )
            )
        except (
            ConfirmedMatrixAuthorityError,
            ConfirmedMatrixAuthorityConflictError,
            ConfirmedMatrixAuthorityNotFoundError,
        ) as exc:
            raise MatrixEditorSessionError(str(exc)) from exc

    def _matches_unconfirmed_editor_draft(self, command, draft) -> bool:
        if (draft.record.source_import_id == command.source_import_id
                and draft.record.source_snapshot_id == command.source_snapshot_id):
            return True
        if command.source_import_id or command.source_snapshot_id:
            return False
        source = self._sources.get_import(draft.record.source_import_id) if draft.record.source_import_id else None
        return source is not None and source.source_format == "manual"

    def _create_manual_editor_draft(self, command, selected_group_keys):
        preview_payload = _build_manual_preview_payload(command)
        source_document_path = (
            (command.source_document_path or "").strip() or "manual://matrix-editor"
        )
        source_document_name = (
            (command.source_document_name or "").strip() or "Matrix Editor Manual Draft"
        )
        source_format = (command.source_format or "").strip() or "manual"
        try:
            committed = self._matrix_import_commit.commit(
                MatrixImportCommitCommand(
                    project_id=command.project_id,
                    source_document_path=source_document_path,
                    source_document_name=source_document_name,
                    source_format=source_format,
                    preview_payload=preview_payload,
                    selected_group_keys=selected_group_keys,
                    # A manual working draft already contains operator-entered Methods;
                    # storing it must not require an external import catalog to be online.
                    standard_version_unavailable_action=(
                        "preserve_imported_methods" if source_format == "manual" else "prompt_if_unavailable"
                    ),
                )
            )
        except (MatrixImportCommitError, MatrixImportCommitNotFoundError) as exc:
            raise MatrixEditorSessionError(str(exc)) from exc
        return committed.project_matrix_draft


class _NullPendingFeeRebaseService:
    """Default no-op pending rebase hook for tests and narrow callers."""

    def rebase_after_matrix_autosave(
        self, command: RebaseAfterMatrixAutosaveCommand
    ) -> MatrixFeePendingRebaseResult:
        return MatrixFeePendingRebaseResult(status="not_required")

    def delete_for_matrix_draft(
        self, command: DeletePendingRebaseForMatrixDraftCommand
    ) -> object:
        return None


class _NullFeeRebasePromotionService:
    """Default no-op Matrix Confirm promotion hook for narrow callers."""

    def initialize_after_first_matrix_confirm(
        self,
        *,
        project_id: str,
        new_confirmed_matrix: ConfirmedMatrixSnapshot,
        fee_rule_version_id: str,
    ) -> MatrixFeeRebasePromotionResult:
        return MatrixFeeRebasePromotionResult(status="not_required")
    def promote_after_matrix_confirm(
        self, command: PromoteMatrixFeeRebaseCommand
    ) -> MatrixFeeRebasePromotionResult:
        return MatrixFeeRebasePromotionResult(status="not_required")
