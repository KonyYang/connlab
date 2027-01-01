"""Application service for Matrix Editor temporary session seed/confirm flow."""

from __future__ import annotations

from datetime import datetime
from dataclasses import replace
from backend.application.matrix_step_text_overrides import updated_step_text_overrides
from backend.application.report_plan_steps import publish_step, report_steps
from typing import Callable, Literal

from backend.application.confirmed_matrix_authority_service import (
    ConfirmedMatrixAuthorityService,
)
from backend.application.matrix_draft_identity import cloned_group_id, cloned_row_id
from backend.application.matrix_import_commit_service import (
    MatrixImportCommitService,
)
from backend.application.matrix_group_identity import (
    find_duplicate_matrix_group_keys,
    format_duplicate_matrix_group_key_message,
)
from backend.application.matrix_sample_quantity_guard import (
    find_selected_sample_quantity_violations,
    format_sample_quantity_violation_message,
)
from backend.application.matrix_step_quantity_authority_comparison import (
    step_quantity_authority_matches,
)
from backend.application.matrix_revision_impact_signature import (
    matching_saved_content, require_replacement_before_save, require_review_signature, review_signature,
)
from backend.application.matrix_revision_flow_service import (
    CreateMatrixRevisionDraftCommand,
    MatrixRevisionFlowConflictError,
    MatrixRevisionFlowService,
)
from backend.application.matrix_fee_pending_rebase_service import (
    DeletePendingRebaseForMatrixDraftCommand,
    RebaseAfterMatrixAutosaveCommand,
)
from backend.application.matrix_test_points_authority import (
    validate_matrix_point_targets, validate_matrix_test_points,
)
from backend.application.contact_point_profile_expression import parse_point_expression
from backend.domain.matrix_contact_measurement_models import MatrixPointCategory, MatrixPointProfile
from backend.application.matrix_fee_rebase_promotion_service import PromoteMatrixFeeRebaseCommand
from backend.application.project_matrix_draft_persistence_service import (
    ProjectMatrixDraftPersistenceService,
)
from backend.application.project_lifecycle_write_guard import (
    LifecycleWriteOperation,
    ProjectLifecycleWriteGuard,
)
from backend.modules.fee_evaluation import load_active_fee_rule_library



from backend.application.matrix_editor_session_contracts import *
from backend.application.matrix_editor_session_projection import (
    _build_editor_draft_from_active,
    _build_editor_draft_from_project_draft,
    _confirm_command_from_save_command,
    _has_any_step_tokens,
    _resolve_source_preview_payload,
)
from backend.application.matrix_editor_session_signature import (
    _build_signature_from_confirmed,
    _build_signature_from_session_payload,
    _has_expected_saved_draft,
    _is_source_lineage_replaced,
    _validate_session_schedule,
    build_project_matrix_draft_payload_signature,
    build_matrix_editor_saved_payload_signature,
)
from backend.application.matrix_editor_session_publication import (
    MatrixEditorSessionPublicationMixin,
    _NullFeeRebasePromotionService,
    _NullPendingFeeRebaseService,
)
from backend.application.matrix_editor_session_draft_state import (
    MatrixEditorSessionDraftStateMixin,
)

class MatrixEditorSessionService(
    MatrixEditorSessionPublicationMixin,
    MatrixEditorSessionDraftStateMixin,
):
    """Load and publish temporary Matrix Editor sessions."""

    def __init__(
        self,
        *,
        project_store: ProjectStore,
        confirmed_store: ConfirmedStore,
        source_store: SourceStore,
        draft_store: DraftStore,
        draft_persistence_service: ProjectMatrixDraftPersistenceService,
        matrix_import_commit_service: MatrixImportCommitService,
        matrix_revision_flow_service: MatrixRevisionFlowService,
        confirmed_matrix_authority_service: ConfirmedMatrixAuthorityService,
        pending_fee_rebase_service: PendingFeeRebaseService | None = None,
        fee_rebase_promotion_service: FeeRebasePromotionService | None = None,
        fee_rule_version_provider: Callable[[], str] | None = None,
        lifecycle_write_guard: ProjectLifecycleWriteGuard | None = None,
        point_profile_adapter=None,
    ) -> None:
        self._projects = project_store
        self._confirmed = confirmed_store
        self._sources = source_store
        self._drafts = draft_store
        self._draft_persistence = draft_persistence_service
        self._matrix_import_commit = matrix_import_commit_service
        self._matrix_revision = matrix_revision_flow_service
        self._confirmed_authority = confirmed_matrix_authority_service
        self._pending_fee_rebase = pending_fee_rebase_service or _NullPendingFeeRebaseService()
        self._fee_rebase_promotion = (
            fee_rebase_promotion_service or _NullFeeRebasePromotionService()
        )
        self._fee_rule_version_provider = (
            fee_rule_version_provider or _active_fee_rule_version_id
        )
        self._lifecycle_write_guard = lifecycle_write_guard
        self._point_profile_adapter = point_profile_adapter

    def _report_plan(self, project_id):
        self._require_project(project_id)
        active = self._confirmed.get_active_by_project(project_id)
        reason = None
        if not active:
            reason = 'Plan edits require a current Matrix. Open Matrix to review this project.'
        elif self._get_current_editor_draft_record(active) or self._has_stale_draft(project_id, active):
            reason = 'A Matrix draft is open. Finish or discard it in Matrix before changing the plan.'
        elif active.version.point_overrides:
            reason = 'Review legacy test point exceptions in Matrix first.'
        elif not self._confirmed.is_current_copy(active.version.confirmed_matrix_id):
            reason = self._confirmed.legacy_plan_blocker(project_id)
        return active, report_steps(active, reason)

    def report_plan(self, project_id):
        return self._report_plan(project_id)[1]

    def apply_report_step(self, project_id, change, *, check_source):
        if not self._confirmed.reserve_active(project_id, change['matrix_id'], change['revision']):
            raise MatrixEditorSessionActiveChangedError('The Matrix changed. Reload the report and check this step.')
        check_source()
        active, plan = self._report_plan(project_id)
        if plan.get('blocked'):
            raise MatrixEditorSessionDraftConflictError(plan['blocked'])
        if not self._confirmed.is_current_copy(change['matrix_id']):
            self._confirmed.activate_current_plan(project_id)
        return publish_step(self, active, change)

    def get_seed(self, *, project_id: str) -> MatrixEditorSessionSeed:
        """Build one Matrix Editor seed from active authority and source snapshot lineage."""
        self._require_project(project_id)
        active = self._confirmed.get_active_by_project(project_id)
        stale_draft_present = self._has_stale_draft(project_id, active)
        current_draft = (
            self._get_current_editor_draft(active)
            if active is not None
            else self._get_unconfirmed_editor_draft(project_id)
        )
        if active is None and current_draft is None:
            _legacy_profile, profile_warning = self._legacy_profile_seed(project_id)
            return MatrixEditorSessionSeed(
                project_id=project_id,
                active_confirmed_matrix_id=None,
                active_confirmed_revision=None,
                active_source_import_id=None,
                active_source_snapshot_id=None,
                editor_source_import_id=None,
                editor_source_snapshot_id=None,
                editor_draft=None,
                source_preview_payload=None,
                source_status="not_required",
                source_unavailable_message=None,
                stale_draft_present=stale_draft_present,
                point_profile_warning=profile_warning,
            )
        if current_draft is not None:
            editor_draft = _build_editor_draft_from_project_draft(current_draft)
            editor_draft_id = current_draft.record.project_matrix_draft_id
            editor_source_import_id = current_draft.record.source_import_id
            editor_source_snapshot_id = current_draft.record.source_snapshot_id
            draft_status: Literal["missing", "current", "stale"] = "current"
            loaded_source: Literal["authority", "draft"] = "draft"
            draft_updated_at = current_draft.record.updated_at
            saved_payload_signature = build_project_matrix_draft_payload_signature(current_draft)
            schedule_source = current_draft.record
        else:
            assert active is not None
            editor_draft = _build_editor_draft_from_active(active)
            editor_draft_id = None
            editor_source_import_id = active.version.source_import_id
            editor_source_snapshot_id = active.version.source_snapshot_id
            draft_status = "missing"
            loaded_source = "authority"
            draft_updated_at = None
            saved_payload_signature = None
            schedule_source = active.version
        point_profile_warning = None
        point_profile_prefilled_from_legacy = False
        if editor_draft.point_profile is None:
            legacy_profile, point_profile_warning = self._legacy_profile_seed(project_id)
            if legacy_profile is not None:
                editor_draft = replace(editor_draft, point_profile=legacy_profile)
                point_profile_prefilled_from_legacy = True
        active_confirmed_matrix_id = (
            active.version.confirmed_matrix_id if active is not None else None
        )
        active_confirmed_revision = (
            active.version.confirmed_revision if active is not None else None
        )
        active_source_import_id = active.version.source_import_id if active is not None else None
        current_plan = bool(active and self._confirmed.is_current_copy(active_confirmed_matrix_id))
        active_source_snapshot_id = active.version.source_snapshot_id if active is not None else None
        source_snapshot = (
            self._sources.get_snapshot(editor_source_snapshot_id)
            if editor_source_snapshot_id
            else None
        )
        if source_snapshot is None:
            return MatrixEditorSessionSeed(
                project_id=project_id,
                current_plan=current_plan,
                active_confirmed_matrix_id=active_confirmed_matrix_id,
                active_confirmed_revision=active_confirmed_revision,
                active_source_import_id=active_source_import_id,
                active_source_snapshot_id=active_source_snapshot_id,
                editor_source_import_id=editor_source_import_id,
                editor_source_snapshot_id=editor_source_snapshot_id,
                editor_draft=editor_draft,
                source_preview_payload=None,
                source_status="unavailable",
                source_unavailable_message=SOURCE_UNAVAILABLE_MESSAGE,
                pre_test_buffer_days=schedule_source.pre_test_buffer_days,
                post_test_buffer_days=schedule_source.post_test_buffer_days,
                sample_received_date=schedule_source.sample_received_date,
                planned_test_start_date=schedule_source.planned_test_start_date,
                planned_test_complete_date=schedule_source.planned_test_complete_date,
                estimated_completion_date=schedule_source.estimated_completion_date,
                editor_draft_id=editor_draft_id,
                draft_status=draft_status,
                loaded_source=loaded_source,
                stale_draft_present=stale_draft_present,
                draft_updated_at=draft_updated_at,
                saved_payload_signature=saved_payload_signature,
                point_profile_warning=point_profile_warning,
                point_profile_prefilled_from_legacy=point_profile_prefilled_from_legacy,
            )
        # Cloned drafts reference the source snapshot without owning the import.
        import_record = self._sources.get_import(source_snapshot.import_id)
        source_preview_payload = _resolve_source_preview_payload(
            source_snapshot=source_snapshot,
            import_record=import_record,
        )
        return MatrixEditorSessionSeed(
            project_id=project_id,
            current_plan=current_plan,
            active_confirmed_matrix_id=active_confirmed_matrix_id,
            active_confirmed_revision=active_confirmed_revision,
            active_source_import_id=active_source_import_id,
            active_source_snapshot_id=active_source_snapshot_id,
            editor_source_import_id=editor_source_import_id,
            editor_source_snapshot_id=editor_source_snapshot_id,
            editor_draft=editor_draft,
            source_preview_payload=source_preview_payload,
            source_status="available",
            source_unavailable_message=None,
            pre_test_buffer_days=schedule_source.pre_test_buffer_days,
            post_test_buffer_days=schedule_source.post_test_buffer_days,
            sample_received_date=schedule_source.sample_received_date,
            planned_test_start_date=schedule_source.planned_test_start_date,
            planned_test_complete_date=schedule_source.planned_test_complete_date,
            estimated_completion_date=schedule_source.estimated_completion_date,
            editor_draft_id=editor_draft_id,
            draft_status=draft_status,
            loaded_source=loaded_source,
            stale_draft_present=stale_draft_present,
            draft_updated_at=draft_updated_at,
            saved_payload_signature=saved_payload_signature,
            point_profile_warning=point_profile_warning,
            point_profile_prefilled_from_legacy=point_profile_prefilled_from_legacy,
        )

    def save_editor_draft(
        self,
        command: MatrixEditorSessionDraftSaveCommand,
    ) -> MatrixEditorSessionDraftSaveResult:
        """Autosave one Matrix Editor payload into the current non-authority draft."""
        self._require_write_allowed(
            command.project_id,
            LifecycleWriteOperation.MATRIX_EDITOR_DRAFT_SAVE,
        )
        self._require_project(command.project_id)
        _validate_session_group_identities(command.groups)
        active = self._confirmed.get_active_by_project(command.project_id)
        expected_command = _confirm_command_from_save_command(command, confirmed_by="autosave")
        self._validate_expected_active(expected_command, active)
        expected_command = self._resolve_point_payload(expected_command, active)
        if active is None:
            draft = self._get_unconfirmed_editor_draft(command.project_id)
            if draft is None and not command.source_import_id and not command.source_snapshot_id:
                draft = self._create_manual_editor_draft(expected_command, tuple(
                    group.group_key for group in command.groups if group.is_selected
                ))
            if draft is None or not self._matches_unconfirmed_editor_draft(command, draft):
                raise MatrixEditorSessionDraftConflictError(
                    "Imported Matrix draft changed. Reload the current draft before saving."
                )
            saved = self._save_payload_to_draft(expected_command, draft.record.project_matrix_draft_id)
            return MatrixEditorSessionDraftSaveResult(
                editor_draft_id=saved.record.project_matrix_draft_id,
                draft_status="current",
                draft_updated_at=saved.record.updated_at,
                saved_payload_signature=build_project_matrix_draft_payload_signature(saved),
                source_import_id=saved.record.source_import_id,
                source_snapshot_id=saved.record.source_snapshot_id,
                active_confirmed_matrix_id=None,
                active_confirmed_revision=None,
            )
        draft_record = self._get_current_editor_draft_record(active)
        if draft_record is None:
            try:
                created = self._matrix_revision.create_revision_draft(
                    CreateMatrixRevisionDraftCommand(project_id=command.project_id)
                )
            except MatrixRevisionFlowConflictError:
                draft_record = self._get_current_editor_draft_record(active)
                if draft_record is None:
                    raise
            else:
                draft_record = created.record
        saved = self._save_payload_to_draft(
            expected_command,
            draft_record.project_matrix_draft_id,
        )
        saved_payload_signature = build_project_matrix_draft_payload_signature(saved)
        fee_rebase_result = self._pending_fee_rebase.rebase_after_matrix_autosave(
            RebaseAfterMatrixAutosaveCommand(
                project_id=command.project_id,
                active_confirmed_matrix_id=active.version.confirmed_matrix_id,
                active_confirmed_revision=active.version.confirmed_revision,
                saved_matrix_draft=saved,
                saved_payload_signature=saved_payload_signature,
                fee_rule_version_id=self._fee_rule_version_provider(),
                generation=_generation_from_updated_at(saved.record.updated_at),
            )
        )
        return MatrixEditorSessionDraftSaveResult(
            editor_draft_id=saved.record.project_matrix_draft_id,
            draft_status="current",
            draft_updated_at=saved.record.updated_at,
            saved_payload_signature=saved_payload_signature,
            active_confirmed_matrix_id=active.version.confirmed_matrix_id,
            active_confirmed_revision=active.version.confirmed_revision,
            fee_rebase_status=fee_rebase_result.status,
            # Replacement drafts own new source lineage; revision drafts instead
            # reference their base authority and intentionally omit source_import_id.
            source_import_id=(saved.record.source_import_id or active.version.source_import_id),
            source_snapshot_id=saved.record.source_snapshot_id,
            fee_rebase_summary=fee_rebase_result.summary,
            fee_rebase_error=fee_rebase_result.error,
        )

    def discard_editor_draft(
        self,
        command: MatrixEditorSessionDraftDiscardCommand,
    ) -> MatrixEditorSessionDraftDiscardResult:
        """Discard the current Matrix Editor non-authority draft."""
        self._require_write_allowed(
            command.project_id,
            LifecycleWriteOperation.MATRIX_EDITOR_DRAFT_DISCARD,
        )
        self._require_project(command.project_id)
        active = self._confirmed.get_active_by_project(command.project_id)
        expected_draft_id = (command.expected_editor_draft_id or "").strip()
        if expected_draft_id:
            draft = self._drafts.get(expected_draft_id)
            if draft is not None and (
                draft.record.project_id != command.project_id
                or draft.record.status != ProjectMatrixDraftStatus.DRAFT
            ):
                raise MatrixEditorSessionDraftConflictError(
                    "Matrix draft changed before cancel. Reload the latest Matrix."
                )
        elif active is not None:
            draft = self._get_current_editor_draft(active)
        else:
            draft = self._get_unconfirmed_editor_draft(command.project_id)
        if draft is None:
            return MatrixEditorSessionDraftDiscardResult(
                discarded=False,
                active_confirmed_matrix_id=(
                    active.version.confirmed_matrix_id if active is not None else None
                ),
                active_confirmed_revision=(
                    active.version.confirmed_revision if active is not None else None
                ),
            )
        self._validate_expected_draft_tokens(
            draft=draft,
            expected_editor_draft_id=command.expected_editor_draft_id,
            expected_saved_payload_signature=command.expected_saved_payload_signature,
        )
        if self._is_draft_referenced_by_confirmed_authority(
            command.project_id,
            draft.record.project_matrix_draft_id,
            active,
        ):
            raise MatrixEditorSessionDraftConflictError(
                "Matrix draft is referenced by confirmed authority and cannot be discarded."
            )
        try:
            self._pending_fee_rebase.delete_for_matrix_draft(
                DeletePendingRebaseForMatrixDraftCommand(
                    project_matrix_draft_id=draft.record.project_matrix_draft_id
                )
            )
        except Exception as exc:  # noqa: BLE001 - operator-facing cancel failure.
            raise MatrixEditorSessionDraftConflictError(
                "Matrix draft pending Fee rebase cleanup failed. "
                "Reload Matrix Editor before continuing."
            ) from exc
        discarded = self._drafts.delete(draft.record.project_matrix_draft_id)
        if discarded:
            try:
                self._pending_fee_rebase.delete_for_matrix_draft(
                    DeletePendingRebaseForMatrixDraftCommand(
                        project_matrix_draft_id=draft.record.project_matrix_draft_id
                    )
                )
            except Exception as exc:  # noqa: BLE001 - post-delete race cleanup.
                raise MatrixEditorSessionDraftConflictError(
                    "Matrix draft pending Fee rebase cleanup failed after discard. "
                    "Reload Matrix Editor before continuing."
                ) from exc
        return MatrixEditorSessionDraftDiscardResult(
            discarded=discarded,
            active_confirmed_matrix_id=(
                active.version.confirmed_matrix_id if active is not None else None
            ),
            active_confirmed_revision=(
                active.version.confirmed_revision if active is not None else None
            ),
        )

    def revision_inputs(
        self,
        draft: MatrixEditorSessionDraftSaveCommand,
    ) -> tuple[ConfirmedMatrixSnapshot | None, MatrixEditorSessionDraftSaveCommand, ProjectMatrixDraftSnapshot | None, str]:
        """Resolve the same optional fields as confirmation without saving the editor."""
        self._require_project(draft.project_id)
        active = self._confirmed.get_active_by_project(draft.project_id)
        command = _confirm_command_from_save_command(draft, confirmed_by="")
        _require_reviewed_version(command, active)
        resolved = self._resolve_editor_fields(command, active)
        draft = replace(draft, point_profile=resolved.point_profile, point_overrides=resolved.point_overrides,
                        step_text_overrides=resolved.step_text_overrides)
        current = self._review_target(resolved, active) if active else None
        replacement = current if active and _is_source_lineage_replaced(resolved, active) else None
        saved = matching_saved_content(resolved, current)
        signature = review_signature(resolved, active, saved, replacement=replacement)
        if saved and not step_quantity_authority_matches(saved, active):
            # Autosave may rebuild the IDs. Once the saved content is proven
            # identical, use its complete ID namespace for the measurement diff.
            editor = _build_editor_draft_from_project_draft(saved)
            draft = replace(draft, groups=editor.groups, rows=editor.rows, cells=editor.cells,
                            step_text_overrides=editor.step_text_overrides, point_overrides=editor.point_overrides,
                            duration_authorities=editor.duration_authorities)
            return active, draft, saved, signature
        return active, draft, None, signature

    def _review_target(self, command, active) -> ProjectMatrixDraftSnapshot | None:
        if _is_source_lineage_replaced(command, active):
            record = self._drafts.get_by_project_and_source_import(command.project_id, command.source_import_id)
        else:
            record = self._drafts.get_by_project_and_base_confirmed_matrix(
                command.project_id, active.version.confirmed_matrix_id,
            )
        if not record or record.status != ProjectMatrixDraftStatus.DRAFT:
            return None
        saved = self._drafts.get(record.project_matrix_draft_id)
        if saved and saved.record.project_id == command.project_id:
            return saved
        return None

    def confirm_session(
        self,
        command: MatrixEditorSessionConfirmCommand,
    ) -> MatrixEditorSessionConfirmResult:
        """Confirm one temporary Matrix Editor session into active authority."""
        self._require_write_allowed(
            command.project_id,
            LifecycleWriteOperation.MATRIX_EDITOR_CONFIRM,
        )
        self._require_project(command.project_id)
        confirmed_by = command.confirmed_by.strip()
        if not confirmed_by:
            raise MatrixEditorSessionError("confirmed_by is required.")
        active = self._confirmed.get_active_by_project(command.project_id)
        if command.reviewed_matrix_id is not None:
            _require_reviewed_version(command, active)
            if not command.reviewed_signature:
                raise MatrixEditorSessionReviewChangedError("Review this Matrix revision before confirming.")
        self._validate_expected_active(command, active)
        command = self._resolve_editor_fields(command, active)
        if len(command.groups) == 0:
            raise MatrixEditorSessionError("At least one group is required.")
        if len(command.rows) == 0:
            raise MatrixEditorSessionError("At least one row is required.")
        _validate_session_group_identities(command.groups)
        selected_group_keys = tuple(
            group.group_key.strip()
            for group in command.groups
            if group.is_selected and group.group_key.strip()
        )
        if len(selected_group_keys) == 0:
            raise MatrixEditorSessionError("At least one selected group is required.")
        sample_violations = find_selected_sample_quantity_violations(command.groups)
        if sample_violations:
            raise MatrixEditorSessionError(
                format_sample_quantity_violation_message(sample_violations)
            )
        if not _has_any_step_tokens(command.cells):
            raise MatrixEditorSessionError("At least one step token is required.")
        if command.step_text_overrides is not None:
            try:
                command = replace(command, step_text_overrides=updated_step_text_overrides(
                    existing=(), incoming=command.step_text_overrides, groups=command.groups,
                    rows=command.rows, cells=command.cells, group_id_map={}, row_id_map={},
                ))
            except ValueError as exc:
                raise MatrixEditorSessionError(str(exc)) from exc
        _validate_session_schedule(command)
        payload_signature = _build_signature_from_session_payload(command)
        if active is not None:
            active_signature = _build_signature_from_confirmed(active)
            if payload_signature == active_signature:
                if command.reviewed_matrix_id is not None and _is_source_lineage_replaced(command, active):
                    # Imported drafts can have autosave tokens without a base revision.
                    require_replacement_before_save(command, active, self._review_target(command, active))
                elif _has_expected_saved_draft(command):
                    saved_draft = self._load_expected_saved_draft(command, active)
                    require_review_signature(command, active, saved_draft)
                    if (command.plan_origins is not None or _editor_identity_changed(command, active, saved_draft)
                            or not step_quantity_authority_matches(saved_draft, active)):
                        if build_matrix_editor_saved_payload_signature(command) != (
                            command.expected_saved_payload_signature or ""
                        ).strip():
                            raise MatrixEditorSessionDraftConflictError(
                                "Confirm payload differs from the saved Matrix draft. Save again before confirming."
                            )
                        return self._publish_saved_revision_result(
                            command=command,
                            project_id=command.project_id,
                            saved_draft=saved_draft,
                            active=active,
                            confirmed_by=confirmed_by,
                        )
                else:
                    require_review_signature(command, active)
                    if not _is_source_lineage_replaced(command, active) and _editor_identity_changed(command, active):
                        raise MatrixEditorSessionDraftConflictError("Save Matrix changes before confirming.")
                return MatrixEditorSessionConfirmResult(
                    publish_status="no_change",
                    message="No Matrix changes to confirm.",
                    confirmed_snapshot=None,
                )
            if _is_source_lineage_replaced(command, active):
                confirmed = self._publish_with_source_replacement(
                    command=command,
                    active=active,
                    confirmed_by=confirmed_by,
                )
                return MatrixEditorSessionConfirmResult(
                    publish_status="published",
                    message="Matrix confirmed.",
                    confirmed_snapshot=confirmed,
                )
            saved_draft = self._load_expected_saved_draft(command, active)
            require_review_signature(command, active, saved_draft)
            if build_matrix_editor_saved_payload_signature(command) != (command.expected_saved_payload_signature or "").strip():
                raise MatrixEditorSessionDraftConflictError(
                    "Confirm payload differs from the saved Matrix draft. Save again before confirming."
                )
            return self._publish_saved_revision_result(
                command=command,
                project_id=command.project_id,
                saved_draft=saved_draft,
                active=active,
                confirmed_by=confirmed_by,
            )
        confirmed = self._publish_as_first_authority(command, selected_group_keys, confirmed_by)
        promotion = self._initialize_fee_after_first_matrix_confirm(
            project_id=command.project_id,
            confirmed=confirmed,
        )
        return MatrixEditorSessionConfirmResult(
            publish_status="published",
            message="Matrix confirmed.",
            confirmed_snapshot=confirmed,
            fee_rebase_promotion_status=promotion.status,
            fee_rebase_promotion_summary=promotion.summary,
            fee_rebase_promotion_error=promotion.error,
        )

    def _resolve_editor_fields(
        self, command: MatrixEditorSessionConfirmCommand, active: ConfirmedMatrixSnapshot | None,
    ) -> MatrixEditorSessionConfirmCommand:
        command = self._resolve_point_payload(command, active)
        if command.point_overrides:
            raise MatrixEditorSessionError(
                "Group/step Test point exceptions are no longer supported. "
                "Use project-wide points in Matrix Editor before confirming."
            )
        if command.step_text_overrides is None and active is not None:
            # Legacy partial clients omit this field. Preserve its existing authority,
            # including the current saved draft, rather than implicitly clearing it.
            current = self._get_current_editor_draft(active)
            previous = (_build_editor_draft_from_project_draft(current) if current is not None
                        else _build_editor_draft_from_active(active))
            draft_id = current.record.project_matrix_draft_id if current else None
            group_map, row_map = _editor_id_maps(previous, command, draft_id)
            command = replace(command, step_text_overrides=updated_step_text_overrides(
                existing=previous.step_text_overrides, incoming=None, groups=command.groups,
                rows=command.rows, cells=command.cells, group_id_map=group_map, row_id_map=row_map,
            ))
        return command

    def _resolve_point_payload(
        self,
        command: MatrixEditorSessionConfirmCommand,
        active: ConfirmedMatrixSnapshot | None,
    ) -> MatrixEditorSessionConfirmCommand:
        current = (
            self._get_current_editor_draft(active) if active is not None
            else self._get_unconfirmed_editor_draft(command.project_id)
        )
        if current is None and command.expected_editor_draft_id:
            candidate = self._drafts.get(command.expected_editor_draft_id)
            if candidate is not None and candidate.record.project_id == command.project_id:
                if active is None or candidate.record.base_confirmed_matrix_id == active.version.confirmed_matrix_id:
                    current = candidate
        profile = command.point_profile
        if profile is None:
            profile = current.record.point_profile if current is not None else None
            if profile is None and active is not None:
                profile = active.version.point_profile
        overrides = command.point_overrides
        if overrides is None:
            overrides = current.record.point_overrides if current is not None else None
            if overrides is None and active is not None:
                overrides = active.version.point_overrides
        try:
            profile, overrides = validate_matrix_test_points(profile, overrides or ())
            validate_matrix_point_targets(
                overrides, profile=profile,
                groups=command.groups, rows=command.rows, cells=command.cells,
            )
        except ValueError as exc:
            raise MatrixEditorSessionError(str(exc)) from exc
        return replace(command, point_profile=profile, point_overrides=overrides)

    def _legacy_profile_seed(self, project_id: str) -> tuple[MatrixPointProfile | None, str | None]:
        if self._point_profile_adapter is None:
            return None, None
        legacy = self._point_profile_adapter.get_effective(project_id)
        if not legacy.is_usable or not legacy.categories:
            warning = (
                "Existing Point Profile needs review before Matrix can use its point IDs."
                if legacy.status in {"authority_corrupt", "stale", "draft"} else None
            )
            return None, warning
        selected = set(legacy.cr_category_ids)
        categories = []
        for category in legacy.categories:
            if not category.get("included", True):
                continue
            expression = category.get("point_expression")
            if not isinstance(expression, str):
                return None, "Legacy Point Profile contains counts without explicit point IDs; enter actual IDs before Confirm Matrix."
            try:
                points = parse_point_expression(expression)
            except ValueError:
                return None, "Legacy Point Profile has invalid point IDs; review before Confirm Matrix."
            if points.count != int(category.get("count_per_sample") or 0):
                return None, "Legacy Point Profile point count conflicts with its IDs; review before Confirm Matrix."
            categories.append(MatrixPointCategory(
                prefix=str(category["record_prefix"]),
                point_expression=points.canonical,
                cr_selected=(not selected or str(category["category_id"]) in selected),
            ))
        if not categories:
            return None, None
        try:
            profile, _ = validate_matrix_test_points(
                MatrixPointProfile(tuple(categories), legacy.delta_r_enabled), (),
            )
        except ValueError:
            return None, "Legacy Point Profile cannot be migrated automatically; review its point IDs."
        return profile, None



def _active_fee_rule_version_id() -> str:
    return load_active_fee_rule_library().version.version_id


def _validate_session_group_identities(
    groups: tuple[MatrixEditorSessionGroup, ...],
) -> None:
    duplicate_group_keys = find_duplicate_matrix_group_keys(groups)
    if duplicate_group_keys:
        raise MatrixEditorSessionError(
            format_duplicate_matrix_group_key_message(duplicate_group_keys)
        )

_build_signature_from_project_draft = build_project_matrix_draft_payload_signature


def _editor_identity_changed(
    command: MatrixEditorSessionConfirmCommand,
    active: ConfirmedMatrixSnapshot,
    saved: ProjectMatrixDraftSnapshot | None = None,
) -> bool:
    """Equal display values can conceal a replacement or two identical rows changing places."""
    draft_id = saved.record.project_matrix_draft_id if saved else None
    original = (
        tuple(g.draft_group_id for g in sorted(active.groups, key=lambda g: g.group_order)),
        tuple(r.draft_row_id for r in sorted(active.rows, key=lambda r: r.row_order)),
    )

    def retained(payload):
        group_ids, row_ids = _editor_id_maps(payload, active, draft_id)
        return (
            tuple(group_ids.get(g.draft_group_id)
                  for g in sorted(payload.groups, key=lambda g: g.group_order) if g.is_selected),
            tuple(row_ids.get(r.draft_row_id)
                  for r in sorted(payload.rows, key=lambda r: r.row_order) if not r.is_sample_row),
        )

    incoming = retained(command)
    if saved and retained(saved) != incoming:
        raise MatrixEditorSessionDraftConflictError(
            "Confirm payload differs from the saved Matrix draft. Save again before confirming."
        )
    return incoming != original


def _require_reviewed_version(
    command: MatrixEditorSessionConfirmCommand, active: ConfirmedMatrixSnapshot | None,
) -> None:
    # A new authority can share its predecessor's source. That never carries
    # forward a revision impact review of an older set of steps.
    matrix_id = active.version.confirmed_matrix_id if active else None
    revision = active.version.confirmed_revision if active else None
    if (matrix_id != command.expected_active_confirmed_matrix_id
            or revision != command.expected_active_confirmed_revision
            or (command.reviewed_matrix_id is not None and command.reviewed_matrix_id != matrix_id)):
        raise MatrixEditorSessionActiveChangedError(
            "The Matrix changed. Reload it and review the revision impact again."
        )


def _editor_id_maps(items, originals, draft_id):
    """Match seeded IDs or their saved clones. Older imports can have an exact source link."""
    def resolve(entries, origins, clone):
        by_id, by_source = {}, {}
        for key, source in origins:
            by_id[key] = key
            if draft_id:
                by_id[clone(draft_id, key)] = key
            if source:
                by_source[source] = key
        matches = {}
        for key, source in entries:
            origin = by_id.get(key) or by_source.get(source)
            if origin:
                matches[key] = origin
        return matches

    return (
        resolve(((g.draft_group_id, g.source_group_snapshot_id) for g in items.groups),
                ((g.draft_group_id, g.source_group_snapshot_id) for g in originals.groups), cloned_group_id),
        resolve(((r.draft_row_id, r.source_row_snapshot_id) for r in items.rows),
                ((r.draft_row_id, r.source_row_snapshot_id) for r in originals.rows), cloned_row_id),
    )


def _generation_from_updated_at(updated_at: str) -> int:
    value = updated_at.strip()
    return int(datetime.fromisoformat(value).timestamp() * 1_000_000)
