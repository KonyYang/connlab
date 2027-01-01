"""Confirmed Matrix authority and compatibility reader for older libraries."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict

from sqlalchemy import select, update
from sqlalchemy.orm import Session
from backend.domain.step_execution import separate_open_retests
from .group_completion import management_history

from backend.domain.matrix_contact_measurement_models import (
    point_overrides_from_json, point_overrides_to_json,
    point_profile_from_json, point_profile_to_json,
)

from backend.domain import (
    contact_plan_from_json,
    contact_plan_to_json,
    ConfirmedMatrixCell,
    ConfirmedMatrixGroup,
    ConfirmedMatrixRow,
    ConfirmedMatrixSnapshot,
    ConfirmedMatrixStatus,
    ConfirmedMatrixStepQuantity,
    ConfirmedMatrixVersion,
    ProjectMatrixDraftStatus,
)
from backend.domain.confirmed_matrix_authority_models import (
    ConfirmedMatrixDurationAuthority,
    ConfirmedMatrixStepTextOverride,
)
from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixCellModel,
    ConfirmedMatrixGroupModel,
    ConfirmedMatrixRowModel,
    ConfirmedMatrixStepQuantityModel,
    ConfirmedMatrixVersionModel,
    ConfirmedMatrixDurationAuthorityModel,
    ConfirmedMatrixStepTextOverrideModel,
)
from backend.infrastructure.storage.models_project_matrix_draft import (
    ProjectMatrixDraftRecordModel,
)


class ConfirmedMatrixAuthorityRepository:
    """Persist and load the active plan and any existing legacy snapshots."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def reserve_active(self, project_id: str, matrix_id: str, revision: int) -> bool:
        return self._reserve(project_id, matrix_id, revision, current_only=False)

    def reserve_current(self, project_id: str, matrix_id: str, revision: int) -> bool:
        return self._reserve(project_id, matrix_id, revision, current_only=True)

    def _reserve(self, project_id, matrix_id, revision, *, current_only):
        """Acquire SQLite's write reservation before reading drafts or worksheet state."""
        root = ConfirmedMatrixVersionModel
        statement = update(root).where(
            root.project_id == project_id, root.confirmed_matrix_id == matrix_id,
            root.confirmed_revision == revision, root.is_active_authority.is_(True),
        )
        if current_only:
            statement = statement.where(root.current_execution_json.is_not(None))
        locked = self._session.execute(statement.values(confirmed_revision=revision))
        return locked.rowcount == 1

    def legacy_plan_blocker(self, project_id: str) -> str:
        from .current_matrix import Conflict, check_current_copy
        try:
            check_current_copy(self._session, project_id, for_editor=True)
        except Conflict as exc:
            return str(exc)
        return ''

    def activate_current_plan(self, project_id: str) -> None:
        from .current_matrix import enable_current_copy
        enable_current_copy(self._session, project_id)

    def create_current_plan(self, snapshot: ConfirmedMatrixSnapshot) -> ConfirmedMatrixSnapshot:
        """First confirmation only. Existing plans retain their original storage format."""
        from .current_matrix import _require_complete_bindings
        _require_complete_bindings(snapshot)
        root = _to_version_model(snapshot.version)
        root.current_execution_json = '[]'
        return self._insert(snapshot, root)

    def create_snapshot(self, snapshot: ConfirmedMatrixSnapshot) -> ConfirmedMatrixSnapshot:
        """Persist a legacy snapshot without switching storage formats."""
        return self._insert(snapshot, _to_version_model(snapshot.version))

    def _insert(self, snapshot: ConfirmedMatrixSnapshot, root: ConfirmedMatrixVersionModel):
        self._session.add(root)
        self._session.add_all(_to_group_models(snapshot.groups))
        self._session.add_all(_to_row_models(snapshot.rows))
        return self._store_details(snapshot)

    def _store_details(self, snapshot):
        self._session.add_all(_to_cell_models(snapshot.cells))
        self._session.add_all(_to_step_quantity_models(snapshot.step_quantities))
        self._session.add_all(_to_duration_authority_models(snapshot.duration_authorities))
        self._session.add_all(ConfirmedMatrixStepTextOverrideModel(
            confirmed_matrix_id=snapshot.version.confirmed_matrix_id, **asdict(item)
        ) for item in snapshot.step_text_overrides)
        self._session.execute(
            update(ProjectMatrixDraftRecordModel)
            .where(
                ProjectMatrixDraftRecordModel.project_matrix_draft_id
                == snapshot.version.project_matrix_draft_id
            )
            .values(status=ProjectMatrixDraftStatus.SUPERSEDED.value)
        )
        self._session.flush()
        return snapshot

    def supersede_active_and_create_snapshot(
        self,
        *,
        previous_active_confirmed_matrix_id: str,
        snapshot: ConfirmedMatrixSnapshot,
        superseded_reason: str | None = None,
        condition_action: str | None = None,
        condition_token: str | None = None,
    ) -> ConfirmedMatrixSnapshot:
        """Supersede previous active version and create new active snapshot atomically."""
        previous_active = self._session.get(
            ConfirmedMatrixVersionModel,
            previous_active_confirmed_matrix_id,
        )
        if previous_active is None or not previous_active.is_active_authority:
            raise LookupError("Previous active confirmed matrix not found.")
        if previous_active.current_execution_json is not None:
            from .current_matrix import publish_current
            return publish_current(self, previous_active, snapshot, condition_action, condition_token)
        if condition_action or condition_token:
            raise LookupError("This project is not a current plan copy.")
        # Retained snapshots may skip revision numbers. Reserve the active row we actually read.
        previous_revision = previous_active.confirmed_revision
        if snapshot.version.confirmed_revision <= previous_revision:
            raise LookupError("The new revision must be newer than the active plan.")
        if not self.reserve_active(snapshot.version.project_id, previous_active_confirmed_matrix_id,
                                   previous_revision):
            raise LookupError("The active plan changed during publication.")
        if any(q.execution_scope_id for q in snapshot.step_quantities):
            project = previous_active.project_id
            events = management_history(self._session, [project]).get(project, [])
            if events:
                previous_steps = self._session.scalars(select(ConfirmedMatrixStepQuantityModel).where(
                    ConfirmedMatrixStepQuantityModel.confirmed_matrix_id == previous_active_confirmed_matrix_id))
                snapshot = separate_open_retests(snapshot, previous_active_confirmed_matrix_id, previous_steps, events)
        from .step_continuity import check_detail_continuity
        check_detail_continuity(self, previous_active, snapshot)
        previous_active.status = ConfirmedMatrixStatus.SUPERSEDED.value
        previous_active.is_active_authority = False
        previous_active.superseded_by_confirmed_matrix_id = snapshot.version.confirmed_matrix_id
        previous_active.superseded_at = snapshot.version.confirmed_at
        previous_active.superseded_reason = _normalize_optional_text(superseded_reason)
        return self.create_snapshot(snapshot)

    def get(self, confirmed_matrix_id: str) -> ConfirmedMatrixSnapshot | None:
        """Return one confirmed authority aggregate by id."""
        version_row = self._session.get(ConfirmedMatrixVersionModel, confirmed_matrix_id)
        if version_row is None:
            return None
        return self._build_snapshot(version_row)

    def is_current_copy(self, matrix_id):
        from .current_execution import is_current_plan
        return is_current_plan(self._session, matrix_id)

    def list_active_project_ids(self) -> set[str]:
        """Read registry authority presence without loading each Matrix aggregate."""
        return set(self._session.scalars(
            select(ConfirmedMatrixVersionModel.project_id).where(
                ConfirmedMatrixVersionModel.is_active_authority.is_(True),
            )
        ))

    def get_active_by_project(self, project_id: str) -> ConfirmedMatrixSnapshot | None:
        """Return one active confirmed authority aggregate in one project."""
        version_row = self._session.scalar(
            select(ConfirmedMatrixVersionModel).where(
                ConfirmedMatrixVersionModel.project_id == project_id,
                ConfirmedMatrixVersionModel.is_active_authority.is_(True),
            )
        )
        if version_row is None:
            return None
        return self._build_snapshot(version_row)

    def list_by_project(self, project_id: str) -> tuple[ConfirmedMatrixSnapshot, ...]:
        """Return all confirmed authority snapshots in one project by revision ascending."""
        version_rows = self._session.scalars(
            select(ConfirmedMatrixVersionModel)
            .where(ConfirmedMatrixVersionModel.project_id == project_id)
            .order_by(ConfirmedMatrixVersionModel.confirmed_revision.asc())
        ).all()
        return tuple(self._build_snapshots(version_rows))

    def progress_snapshots(self, project_ids, with_history):
        """Load the registry's active scope and only the history required for attestations."""
        version = ConfirmedMatrixVersionModel
        versions = self._session.scalars(select(version).where(
            version.project_id.in_(project_ids),
            version.is_active_authority.is_(True) | version.project_id.in_(with_history),
        ).order_by(version.confirmed_revision)).all()
        return self._build_snapshots(versions)

    def _build_snapshot(self, version_row: ConfirmedMatrixVersionModel) -> ConfirmedMatrixSnapshot:
        return self._build_snapshots([version_row])[0]

    def _build_snapshots(self, versions):
        ids = [version.confirmed_matrix_id for version in versions]
        if not ids:
            return []

        def children(model, convert, *order):
            rows = defaultdict(list)
            selected = select(model).where(model.confirmed_matrix_id.in_(ids)).order_by(*order)
            for item in self._session.scalars(selected):
                rows[item.confirmed_matrix_id].append(convert(item))
            return rows

        def override(item):
            return ConfirmedMatrixStepTextOverride(**{
                name: getattr(item, name) for name in ConfirmedMatrixStepTextOverride.__dataclass_fields__
            })

        groups = children(ConfirmedMatrixGroupModel, _to_group_domain, ConfirmedMatrixGroupModel.group_order)
        rows = children(ConfirmedMatrixRowModel, _to_row_domain, ConfirmedMatrixRowModel.row_order)
        cells = children(ConfirmedMatrixCellModel, _to_cell_domain, ConfirmedMatrixCellModel.confirmed_cell_id)
        quantity = ConfirmedMatrixStepQuantityModel
        quantities = children(quantity, _to_step_quantity_domain, quantity.confirmed_group_id, quantity.step_sequence)
        duration = ConfirmedMatrixDurationAuthorityModel
        durations = children(duration, _to_duration_authority_domain, duration.confirmed_group_id,
                             duration.confirmed_row_id, duration.step_sequence, duration.step_suffix_note)
        text = ConfirmedMatrixStepTextOverrideModel
        overrides = children(text, override, text.confirmed_group_id, text.step_sequence)
        snapshots = []
        for version in versions:
            if version.current_execution_json is not None:
                from .current_execution import observe_current_plan
                observe_current_plan(self._session, version)
            key = version.confirmed_matrix_id
            snapshots.append(ConfirmedMatrixSnapshot(
                version=_to_version_domain(version), groups=tuple(groups[key]), rows=tuple(rows[key]),
                cells=tuple(cells[key]), step_quantities=tuple(quantities[key]),
                duration_authorities=tuple(durations[key]), step_text_overrides=tuple(overrides[key]),
            ))
        return snapshots


def _to_version_model(version: ConfirmedMatrixVersion) -> ConfirmedMatrixVersionModel:
    return ConfirmedMatrixVersionModel(
        confirmed_matrix_id=version.confirmed_matrix_id,
        project_id=version.project_id,
        project_matrix_draft_id=version.project_matrix_draft_id,
        source_import_id=version.source_import_id,
        source_snapshot_id=version.source_snapshot_id,
        confirmed_revision=version.confirmed_revision,
        is_active_authority=version.is_active_authority,
        status=version.status.value,
        confirmed_by=version.confirmed_by,
        confirmed_at=version.confirmed_at,
        superseded_by_confirmed_matrix_id=version.superseded_by_confirmed_matrix_id,
        superseded_at=version.superseded_at,
        superseded_reason=version.superseded_reason,
        pre_test_buffer_days=version.pre_test_buffer_days,
        post_test_buffer_days=version.post_test_buffer_days,
        sample_received_date=version.sample_received_date,
        planned_test_start_date=version.planned_test_start_date,
        planned_test_complete_date=version.planned_test_complete_date,
        estimated_completion_date=version.estimated_completion_date,
        point_profile_json=point_profile_to_json(version.point_profile),
        point_overrides_json=point_overrides_to_json(version.point_overrides),
    )


def _to_group_models(
    groups: tuple[ConfirmedMatrixGroup, ...],
) -> list[ConfirmedMatrixGroupModel]:
    return [
        ConfirmedMatrixGroupModel(
            confirmed_group_id=group.confirmed_group_id,
            confirmed_matrix_id=group.confirmed_matrix_id,
            draft_group_id=group.draft_group_id,
            source_group_snapshot_id=group.source_group_snapshot_id,
            group_order=group.group_order,
            group_key=group.group_key,
            group_label=group.group_label,
            sample_quantity_expression=group.sample_quantity_expression,
            sample_note=group.sample_note,
        )
        for group in groups
    ]


def _to_row_models(rows: tuple[ConfirmedMatrixRow, ...]) -> list[ConfirmedMatrixRowModel]:
    return [
        ConfirmedMatrixRowModel(
            confirmed_row_id=row.confirmed_row_id,
            confirmed_matrix_id=row.confirmed_matrix_id,
            draft_row_id=row.draft_row_id,
            source_row_snapshot_id=row.source_row_snapshot_id,
            row_order=row.row_order,
            test_item=row.test_item,
            source_section=row.source_section,
            method=row.method,
            condition=row.condition,
            requirement=row.requirement,
            day_expression=row.day_expression,
        )
        for row in rows
    ]


def _to_cell_models(
    cells: tuple[ConfirmedMatrixCell, ...],
) -> list[ConfirmedMatrixCellModel]:
    return [
        ConfirmedMatrixCellModel(
            confirmed_cell_id=cell.confirmed_cell_id,
            confirmed_matrix_id=cell.confirmed_matrix_id,
            confirmed_row_id=cell.confirmed_row_id,
            confirmed_group_id=cell.confirmed_group_id,
            draft_row_id=cell.draft_row_id,
            draft_group_id=cell.draft_group_id,
            cell_value=cell.cell_value,
        )
        for cell in cells
    ]


def _to_step_quantity_models(
    quantities: tuple[ConfirmedMatrixStepQuantity, ...],
) -> list[ConfirmedMatrixStepQuantityModel]:
    return [
        ConfirmedMatrixStepQuantityModel(
            confirmed_step_quantity_id=quantity.confirmed_step_quantity_id,
            step_id=quantity.step_id,
            execution_scope_id=quantity.execution_scope_id,
            confirmed_matrix_id=quantity.confirmed_matrix_id,
            confirmed_group_id=quantity.confirmed_group_id,
            confirmed_row_id=quantity.confirmed_row_id,
            draft_group_id=quantity.draft_group_id,
            draft_row_id=quantity.draft_row_id,
            step_sequence=quantity.step_sequence,
            step_suffix_note=_suffix_identity_value(quantity.step_suffix_note),
            raw_token=quantity.raw_token,
            test_points_per_sample=quantity.test_points_per_sample,
            readings_per_point=quantity.readings_per_point,
            contact_points_per_sample=quantity.contact_points_per_sample,
            source=quantity.source,
            review_required=quantity.review_required,
            review_reason=quantity.review_reason,
            contact_plan_json=contact_plan_to_json(quantity.contact_plan),
            confirmed_at=quantity.confirmed_at,
        )
        for quantity in quantities
    ]


def _to_duration_authority_models(
    authorities: tuple[ConfirmedMatrixDurationAuthority, ...],
) -> list[ConfirmedMatrixDurationAuthorityModel]:
    return [
        ConfirmedMatrixDurationAuthorityModel(
            **{
                column.name: getattr(item, column.name)
                for column in ConfirmedMatrixDurationAuthorityModel.__table__.columns
            }
        )
        for item in authorities
    ]


def _to_version_domain(row: ConfirmedMatrixVersionModel) -> ConfirmedMatrixVersion:
    return ConfirmedMatrixVersion(
        confirmed_matrix_id=row.confirmed_matrix_id,
        project_id=row.project_id,
        project_matrix_draft_id=row.project_matrix_draft_id,
        source_import_id=row.source_import_id,
        source_snapshot_id=row.source_snapshot_id,
        confirmed_revision=row.confirmed_revision,
        is_active_authority=row.is_active_authority,
        status=ConfirmedMatrixStatus(row.status),
        confirmed_by=row.confirmed_by,
        confirmed_at=row.confirmed_at,
        superseded_by_confirmed_matrix_id=row.superseded_by_confirmed_matrix_id,
        superseded_at=row.superseded_at,
        superseded_reason=row.superseded_reason,
        pre_test_buffer_days=row.pre_test_buffer_days,
        post_test_buffer_days=row.post_test_buffer_days,
        sample_received_date=row.sample_received_date,
        planned_test_start_date=row.planned_test_start_date,
        planned_test_complete_date=row.planned_test_complete_date,
        estimated_completion_date=row.estimated_completion_date,
        point_profile=point_profile_from_json(row.point_profile_json),
        point_overrides=point_overrides_from_json(row.point_overrides_json),
    )


def _to_group_domain(row: ConfirmedMatrixGroupModel) -> ConfirmedMatrixGroup:
    return ConfirmedMatrixGroup(
        confirmed_group_id=row.confirmed_group_id,
        confirmed_matrix_id=row.confirmed_matrix_id,
        draft_group_id=row.draft_group_id,
        source_group_snapshot_id=row.source_group_snapshot_id,
        group_order=row.group_order,
        group_key=row.group_key,
        group_label=row.group_label,
        sample_quantity_expression=row.sample_quantity_expression,
        sample_note=row.sample_note,
    )


def _to_row_domain(row: ConfirmedMatrixRowModel) -> ConfirmedMatrixRow:
    return ConfirmedMatrixRow(
        confirmed_row_id=row.confirmed_row_id,
        confirmed_matrix_id=row.confirmed_matrix_id,
        draft_row_id=row.draft_row_id,
        source_row_snapshot_id=row.source_row_snapshot_id,
        row_order=row.row_order,
        test_item=row.test_item,
        source_section=row.source_section,
        method=row.method,
        condition=row.condition,
        requirement=row.requirement,
        day_expression=row.day_expression,
    )


def _to_cell_domain(row: ConfirmedMatrixCellModel) -> ConfirmedMatrixCell:
    return ConfirmedMatrixCell(
        confirmed_cell_id=row.confirmed_cell_id,
        confirmed_matrix_id=row.confirmed_matrix_id,
        confirmed_row_id=row.confirmed_row_id,
        confirmed_group_id=row.confirmed_group_id,
        draft_row_id=row.draft_row_id,
        draft_group_id=row.draft_group_id,
        cell_value=row.cell_value,
    )


def _to_step_quantity_domain(
    row: ConfirmedMatrixStepQuantityModel,
) -> ConfirmedMatrixStepQuantity:
    return ConfirmedMatrixStepQuantity(
        confirmed_step_quantity_id=row.confirmed_step_quantity_id,
        step_id=row.step_id,
        execution_scope_id=row.execution_scope_id,
        confirmed_matrix_id=row.confirmed_matrix_id,
        confirmed_group_id=row.confirmed_group_id,
        confirmed_row_id=row.confirmed_row_id,
        draft_group_id=row.draft_group_id,
        draft_row_id=row.draft_row_id,
        step_sequence=row.step_sequence,
        step_suffix_note=_normalize_optional_text(row.step_suffix_note),
        raw_token=row.raw_token,
        test_points_per_sample=row.test_points_per_sample,
        readings_per_point=row.readings_per_point,
        contact_points_per_sample=row.contact_points_per_sample,
        source=row.source,
        review_required=row.review_required,
        review_reason=row.review_reason,
        confirmed_at=row.confirmed_at,
        contact_plan=contact_plan_from_json(row.contact_plan_json),
    )


def _to_duration_authority_domain(
    row: ConfirmedMatrixDurationAuthorityModel,
) -> ConfirmedMatrixDurationAuthority:
    return ConfirmedMatrixDurationAuthority(
        **{
            column.name: getattr(row, column.name)
            for column in ConfirmedMatrixDurationAuthorityModel.__table__.columns
        }
    )


def _normalize_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.strip()
    return text or None


def _suffix_identity_value(value: str | None) -> str:
    return _normalize_optional_text(value) or ""
