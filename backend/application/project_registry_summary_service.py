"""Read-only Project registry summary rows for the frontend registry."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Protocol

from backend.application.project_basic_information_service import (
    ProjectBasicInformationRecord,
)
from backend.application.project_identity import (
    display_identity_override_from_values,
    resolve_project_identity,
    with_imported_project_identity,
)
from backend.domain import LtrRecord, LtrStatus, Project, ProjectTemporaryContext


class ProjectRegistryProjectStore(Protocol):
    """Project read behavior required by the registry summary service."""

    def list(self) -> list[Project]:
        """Return normal projects."""

    def get(self, project_id: str) -> Project | None:
        """Read an independent project including retained records."""


class ProjectRegistryLtrStore(Protocol):
    """LTR read behavior required by the registry summary service."""

    def list_by_project(self, project_id: str) -> list[LtrRecord]:
        """Return LTR records linked to a project."""


class ProjectRegistryTemporaryContextStore(Protocol):
    """Temporary context read behavior required by the registry summary service."""

    def get_by_project(self, project_id: str) -> ProjectTemporaryContext | None:
        """Return temporary planning context linked to a project."""


class ProjectRegistryBasicInformationStore(Protocol):
    """Basic Information read behavior required by the registry summary service."""

    def get_latest_confirmed(
        self, project_id: str
    ) -> ProjectBasicInformationRecord | None:
        """Return the latest confirmed Basic Information record for one project."""


@dataclass(frozen=True, slots=True)
class ProjectRegistryRow:
    """Single read-only row for the Project registry table."""

    project_id: str
    ltr_number: str | None
    sample_description: str | None
    test_item: str | None
    requestor: str
    business_unit: str | None
    status: str
    progress: int
    notes: str | None
    display_project_id: str
    display_project_id_kind: str
    has_registered_ltr: bool
    temporary_project_id: str | None
    registered_ltr_number: str | None
    temporary_source_asset_ids: tuple[str, ...] = ()
    has_confirmed_matrix: bool = False
    registry_state: str = "active"
    registry_revision: int = 0
    completed_group_count: int | None = None
    total_group_count: int | None = None
    estimated_completion_date: str | None = None
    group_completion_details: tuple[dict, ...] = ()
    test_progress: dict | None = None
    library_member_id: str | None = None
    former_ltr_numbers: tuple[str, ...] = ()


class ProjectRegistryMatrixStore(Protocol):
    """Read active Matrix presence without loading full Matrix aggregates."""

    def list_active_project_ids(self) -> set[str]:
        """Return project ids with an active confirmed Matrix in one read."""


class ProjectRegistryLibraryStore(Protocol):
    def imported_identities(self) -> dict[str, dict[str, str | None]]:
        """Read historical identifiers only through explicit project membership."""


class ProjectRegistrySummaryService:
    """Build display-ready registry rows without frontend data parsing."""

    def __init__(
        self,
        *,
        project_store: ProjectRegistryProjectStore,
        ltr_store: ProjectRegistryLtrStore,
        temporary_context_store: ProjectRegistryTemporaryContextStore | None = None,
        basic_information_store: ProjectRegistryBasicInformationStore | None = None,
        matrix_store: ProjectRegistryMatrixStore | None = None,
        group_completion_service=None,
        project_library_store: ProjectRegistryLibraryStore | None = None,
    ) -> None:
        """Create the service with read-only stores."""
        self._projects = project_store
        self._ltrs = ltr_store
        self._temporary_contexts = temporary_context_store
        self._basic_information = basic_information_store
        self._matrices = matrix_store
        self._group_completion = group_completion_service
        self._library = project_library_store

    def list_rows(self) -> list[ProjectRegistryRow]:
        """Return registry summary rows for normal projects."""
        return self._rows_for(self._projects.list())

    def _rows_for(self, projects: list[Project], *, include_progress=True) -> list[ProjectRegistryRow]:
        rows: list[ProjectRegistryRow] = []
        confirmed_project_ids = self._matrices.list_active_project_ids() if self._matrices else set()
        imported = self._library.imported_identities() if self._library else {}
        scoped = confirmed_project_ids.intersection(p.project_id for p in projects)
        summaries = self._group_completion.read_many(scoped) if include_progress and self._group_completion and scoped else {}
        for project in projects:
            completion = summaries.get(project.project_id)
            basic_information = (
                self._basic_information.get_latest_confirmed(project.project_id)
                if self._basic_information is not None
                else None
            )
            identity_override = display_identity_override_from_values(
                basic_information.values if basic_information else None
            )
            registered_ltrs = [
                record for record in self._ltrs.list_by_project(project.project_id)
                if record.status is LtrStatus.REGISTERED
            ]
            current_ltrs = [record for record in registered_ltrs if record.is_current_owner]
            former_ltrs = [record for record in registered_ltrs if not record.is_current_owner]
            former_numbers = {record.ltr_number for record in former_ltrs}
            current_numbers = {record.ltr_number for record in current_ltrs}
            identity = resolve_project_identity(
                project, current_ltrs or former_ltrs, identity_override=identity_override
            )
            if former_ltrs and not current_ltrs:
                # Keep the old setup metadata available without presenting its LTR as current.
                identity = replace(
                    identity,
                    ltr_number=None,
                    display_project_id=f"Project {project.project_id[:8].upper()}",
                    display_project_id_kind="transferred",
                    has_registered_ltr=False,
                    registered_ltr_number=None,
                )
            else:
                identity = with_imported_project_identity(
                    identity, imported.get(project.project_id, {}).get("ltr_number")
                )
            temporary_context = (
                self._temporary_contexts.get_by_project(project.project_id)
                if self._temporary_contexts is not None
                else None
            )
            rows.append(
                ProjectRegistryRow(
                    library_member_id=imported.get(project.project_id, {}).get("member_id"),
                    completed_group_count=completion["completed_count"] if completion else None,
                    total_group_count=completion["total_count"] if completion else None,
                    estimated_completion_date=completion["estimated_completion_date"] if completion else None,
                    group_completion_details=tuple(completion["groups"]) if completion else (),
                    test_progress=completion["summary"] if completion else None,
                    project_id=project.project_id,
                    registry_state=project.registry_state,
                    registry_revision=project.registry_revision,
                    has_confirmed_matrix=project.project_id in confirmed_project_ids,
                    ltr_number=identity.ltr_number,
                    sample_description=_first_text(
                        identity_override.sample_description if identity_override else None,
                        temporary_context.sample_description if temporary_context else None,
                        identity.sample_description,
                    ),
                    test_item=_first_text(
                        identity_override.test_item if identity_override else None,
                        temporary_context.test_item if temporary_context else None,
                        identity.test_item,
                    ),
                    requestor=project.requestor,
                    business_unit=project.business_unit,
                    status=project.status.value,
                    progress=_status_progress(project.status.value),
                    notes=_first_text(
                        temporary_context.notes if temporary_context else None,
                        identity.operator_note,
                    ),
                    display_project_id=identity.display_project_id,
                    display_project_id_kind=identity.display_project_id_kind,
                    has_registered_ltr=identity.has_registered_ltr,
                    temporary_project_id=identity.temporary_project_id,
                    registered_ltr_number=identity.registered_ltr_number,
                    former_ltr_numbers=tuple(sorted(former_numbers - current_numbers)),
                    temporary_source_asset_ids=(
                        temporary_context.source_asset_ids if temporary_context else ()
                    ),
                )
            )
        return rows

    def get_row(self, project_id: str, *, include_progress=True) -> ProjectRegistryRow | None:
        """Return one registry summary row by project id."""
        project = self._projects.get(project_id)
        return self._rows_for([project], include_progress=include_progress)[0] if project is not None else None


def _status_progress(status: str) -> int:
    """Return display progress for a Project lifecycle status."""
    values = {
        "cancelled": 0,
        "closed": 100,
        "confirmed": 45,
        "draft": 10,
        "folder_created": 100,
        "intake_received": 25,
        "ltr_registered": 70,
        "precheck_failed": 35,
        "precheck_passed": 55,
        "precheck_pending": 30,
    }
    return values.get(status, 20)


def _first_text(*values: str | None) -> str | None:
    for value in values:
        if not isinstance(value, str):
            continue
        text = value.strip()
        if text:
            return text
    return None
