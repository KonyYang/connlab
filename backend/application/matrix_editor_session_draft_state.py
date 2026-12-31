"""Draft-state mixin for Matrix Editor sessions."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
import json

from backend.application.project_matrix_draft_persistence_service import (
    ProjectMatrixDraftCellInput,
    ProjectMatrixDraftGroupInput,
    ProjectMatrixDraftPersistenceError,
    ProjectMatrixDraftPersistenceNotFoundError,
    ProjectMatrixDraftRowInput,
    ProjectMatrixDurationAuthorityInput,
    UpdateProjectMatrixDraftCommand,
)
from backend.application.project_lifecycle_write_guard import (
    LifecycleWriteOperation,
)
from backend.domain import (
    ConfirmedMatrixSnapshot,
    ConfirmedMatrixVersion,
    ProjectMatrixDraftRecord,
    ProjectMatrixDraftSnapshot,
    ProjectMatrixDraftStatus,
)
from backend.application.matrix_editor_session_contracts import (
    MatrixEditorSessionError,
    MatrixEditorSessionNotFoundError,
    MatrixEditorSessionActiveChangedError,
    MatrixEditorSessionDraftConflictError,
    MatrixEditorSessionConfirmCommand,
)
from backend.application.matrix_editor_confirmed_snapshot_builder import (
    _normalize_group_label,
)
from backend.application.matrix_editor_session_signature import (
    _is_same_source_lineage,
    build_project_matrix_draft_payload_signature,
)


def _parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.strip().replace("Z", "+00:00"))


def select_current_matrix_editor_draft_record(
    records: Iterable[ProjectMatrixDraftRecord], active: ConfirmedMatrixVersion,
) -> ProjectMatrixDraftRecord | None:
    """Select the newest working copy eligible for the current Matrix Editor."""
    eligible = (
        record for record in records
        if record.status == ProjectMatrixDraftStatus.DRAFT
        and (
            record.base_confirmed_matrix_id == active.confirmed_matrix_id
            or (
                record.base_confirmed_matrix_id is None
                and record.source_import_id != active.source_import_id
                and _parse_timestamp(record.updated_at) > _parse_timestamp(active.confirmed_at)
            )
        )
    )
    return max(eligible, key=lambda record: (record.updated_at, record.project_matrix_draft_id), default=None)


class MatrixEditorSessionDraftStateMixin:
    def _get_current_editor_draft_record(
        self,
        active: ConfirmedMatrixSnapshot,
    ) -> ProjectMatrixDraftRecord | None:
        return select_current_matrix_editor_draft_record(
            self._drafts.list_by_project(active.version.project_id), active.version,
        )

    def _get_current_editor_draft(
        self,
        active: ConfirmedMatrixSnapshot,
    ) -> ProjectMatrixDraftSnapshot | None:
        record = self._get_current_editor_draft_record(active)
        if record is None:
            return None
        draft = self._drafts.get(record.project_matrix_draft_id)
        if draft is None or draft.record.project_id != active.version.project_id:
            return None
        return draft
    def _get_unconfirmed_editor_draft(
        self,
        project_id: str,
    ) -> ProjectMatrixDraftSnapshot | None:
        records = [
            record
            for record in self._drafts.list_by_project(project_id)
            if record.base_confirmed_matrix_id is None
            and record.status == ProjectMatrixDraftStatus.DRAFT
        ]
        if not records:
            return None
        record = sorted(
            records,
            key=lambda item: (item.updated_at, item.project_matrix_draft_id),
            reverse=True,
        )[0]
        draft = self._drafts.get(record.project_matrix_draft_id)
        if draft is None or draft.record.project_id != project_id:
            return None
        return draft

    def _has_stale_draft(
        self,
        project_id: str,
        active: ConfirmedMatrixSnapshot | None,
    ) -> bool:
        active_id = active.version.confirmed_matrix_id if active is not None else None
        return any(
            record.base_confirmed_matrix_id is not None
            and record.base_confirmed_matrix_id != active_id
            and record.status == ProjectMatrixDraftStatus.DRAFT
            for record in self._drafts.list_by_project(project_id)
        )

    def _load_expected_saved_draft(
        self,
        command: MatrixEditorSessionConfirmCommand,
        active: ConfirmedMatrixSnapshot,
    ) -> ProjectMatrixDraftSnapshot:
        expected_id = (command.expected_editor_draft_id or "").strip()
        expected_signature = (command.expected_saved_payload_signature or "").strip()
        if not expected_id or not expected_signature:
            raise MatrixEditorSessionDraftConflictError(
                "Save Matrix changes before confirming."
            )
        draft = self._drafts.get(expected_id)
        if draft is None:
            raise MatrixEditorSessionDraftConflictError(
                "Saved Matrix draft is no longer available. Reload the latest Matrix."
            )
        if draft.record.project_id != command.project_id:
            raise MatrixEditorSessionDraftConflictError(
                "Saved Matrix draft project lineage mismatch."
            )
        if draft.record.base_confirmed_matrix_id != active.version.confirmed_matrix_id:
            raise MatrixEditorSessionDraftConflictError(
                "Saved Matrix draft is stale relative to current active Matrix."
            )
        if build_project_matrix_draft_payload_signature(draft) != expected_signature:
            raise MatrixEditorSessionDraftConflictError(
                "Saved Matrix draft changed. Reload or save again before confirming."
            )
        return draft

    def _validate_expected_draft_tokens(
        self,
        *,
        draft: ProjectMatrixDraftSnapshot,
        expected_editor_draft_id: str | None,
        expected_saved_payload_signature: str | None,
    ) -> None:
        expected_id = (expected_editor_draft_id or "").strip()
        expected_signature = (expected_saved_payload_signature or "").strip()
        if expected_id and expected_id != draft.record.project_matrix_draft_id:
            raise MatrixEditorSessionDraftConflictError(
                "Matrix draft changed before cancel. Reload the latest Matrix."
            )
        if expected_signature and build_project_matrix_draft_payload_signature(draft) != expected_signature:
            raise MatrixEditorSessionDraftConflictError(
                "Matrix draft changed before cancel. Reload the latest Matrix."
            )

    def _is_draft_referenced_by_confirmed_authority(
        self,
        project_id: str,
        project_matrix_draft_id: str,
        active: ConfirmedMatrixSnapshot | None,
    ) -> bool:
        if active is not None and self._confirmed.is_current_copy(active.version.confirmed_matrix_id):
            return active.version.project_matrix_draft_id == project_matrix_draft_id
        return any(
            snapshot.version.project_matrix_draft_id == project_matrix_draft_id
            for snapshot in self._confirmed.list_by_project(project_id)
        )

    def _save_payload_to_draft(
        self,
        command: MatrixEditorSessionConfirmCommand,
        draft_id: str,
    ) -> ProjectMatrixDraftSnapshot:
        try:
            return self._draft_persistence.update_draft(
                UpdateProjectMatrixDraftCommand(
                    project_id=command.project_id,
                    project_matrix_draft_id=draft_id,
                    groups=tuple(
                        ProjectMatrixDraftGroupInput(
                            draft_group_id=group.draft_group_id,
                            source_group_snapshot_id=group.source_group_snapshot_id,
                            group_order=group.group_order,
                            group_key=group.group_key,
                            group_label=_normalize_group_label(
                                group.group_label, fallback=str(group.group_order)
                            ),
                            is_selected=group.is_selected,
                            sample_quantity_expression=group.sample_quantity_expression,
                            sample_note=group.sample_note,
                        )
                        for group in command.groups
                    ),
                    rows=tuple(
                        ProjectMatrixDraftRowInput(
                            draft_row_id=row.draft_row_id,
                            source_row_snapshot_id=row.source_row_snapshot_id,
                            row_order=row.row_order,
                            test_item=row.test_item,
                            source_section=row.source_section,
                            method=row.method,
                            condition=row.condition,
                            requirement=row.requirement,
                            day_expression=row.day_expression,
                            is_sample_row=row.is_sample_row,
                        )
                        for row in command.rows
                    ),
                    cells=tuple(
                        ProjectMatrixDraftCellInput(
                            draft_row_id=cell.draft_row_id,
                            draft_group_id=cell.draft_group_id,
                            cell_value=cell.cell_value,
                        )
                        for cell in command.cells
                    ),
                    duration_authorities_present=True,
                    plan_origins=command.plan_origins,
                    step_text_overrides=command.step_text_overrides,
                    duration_authorities=tuple(
                        ProjectMatrixDurationAuthorityInput(
                            draft_duration_authority_id=(
                                item.draft_duration_authority_id
                            ),
                            draft_group_id=item.draft_group_id,
                            draft_row_id=item.draft_row_id,
                            step_sequence=item.step_sequence,
                            step_suffix_note=item.step_suffix_note,
                            duration_value=item.duration_value,
                            duration_unit=item.duration_unit,
                            source_kind=item.source_kind,
                            source_field=item.source_field,
                            source_import_id=item.source_import_id,
                            source_fingerprint=item.source_fingerprint,
                            lineage_fingerprint=item.lineage_fingerprint,
                            authority_revision=item.authority_revision,
                        )
                        for item in command.duration_authorities
                    ),
                    pre_test_buffer_days=command.pre_test_buffer_days,
                    post_test_buffer_days=command.post_test_buffer_days,
                    sample_received_date=command.sample_received_date,
                    planned_test_start_date=command.planned_test_start_date,
                    planned_test_complete_date=command.planned_test_complete_date,
                    estimated_completion_date=command.estimated_completion_date,
                    point_profile=command.point_profile,
                    point_overrides=command.point_overrides,
                )
            )
        except (
            ProjectMatrixDraftPersistenceError,
            ProjectMatrixDraftPersistenceNotFoundError,
            LookupError,
        ) as exc:
            raise MatrixEditorSessionError(str(exc)) from exc

    def _validate_expected_active(
        self,
        command: MatrixEditorSessionConfirmCommand,
        active: ConfirmedMatrixSnapshot | None,
    ) -> None:
        expected_active_id = (command.expected_active_confirmed_matrix_id or "").strip()
        if not expected_active_id:
            if active is not None:
                raise MatrixEditorSessionActiveChangedError(
                    "Matrix was updated. Reload the latest Matrix to continue."
                )
            return
        if active is None:
            raise MatrixEditorSessionActiveChangedError(
                "Matrix was updated. Reload the latest Matrix to continue."
            )
        same_id = active.version.confirmed_matrix_id == expected_active_id
        expected = command.expected_active_confirmed_revision
        if same_id and active.version.confirmed_revision == expected:
            return
        # A stable ID or an unchanged import cannot prove which plan the editor saw.
        if not self._confirmed.is_current_copy(active.version.confirmed_matrix_id):
            if (same_id and expected is None) or _is_same_source_lineage(command, active):
                return
        raise MatrixEditorSessionActiveChangedError(
            "Matrix was updated. Reload the latest Matrix to continue."
        )

    def _require_project(self, project_id: str) -> None:
        project = self._projects.get(project_id)
        if project is None:
            raise MatrixEditorSessionNotFoundError(f"Project not found: {project_id}")

    def _require_write_allowed(
        self,
        project_id: str,
        operation: LifecycleWriteOperation,
    ) -> None:
        if self._lifecycle_write_guard is not None:
            self._lifecycle_write_guard.require_write_allowed(project_id, operation)
