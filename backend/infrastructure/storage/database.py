"""SQLite database foundation for ConnLab."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from backend.infrastructure.storage.matrix_schedule_schema_migration import (
    migrate_matrix_schedule_planning_columns,
)
from backend.infrastructure.storage.matrix_contact_measurement_schema_migration import (
    migrate_matrix_contact_measurement_columns,
)
from backend.infrastructure.storage.contact_measurement_plan_authority_schema_migration import (
    migrate_contact_measurement_plan_authority_schema,
)
from backend.infrastructure.storage.contact_point_profile_schema_migration import (
    bootstrap_contact_point_profile_schema, migrate_contact_point_profile_schema,
)
from backend.infrastructure.storage.project_schedule_schema_migration import (
    bootstrap_project_schedule_schema,
)
from backend.infrastructure.storage.database_general_migrations import (
    _migrate_temporary_project_intake_snapshot,
    _migrate_application_form_transfer_hint,
    _migrate_file_asset_provenance_columns,
    _migrate_ltr_duplicate_resolution_tables,
    _migrate_project_basic_information_records_table,
    _migrate_report_sample_authority_columns,
    _migrate_project_lifecycle_columns,
    _migrate_project_no_optional,
    _migrate_project_output_record_file_metadata,
)
from backend.infrastructure.storage.matrix_draft_lifecycle_migration import (
    reconcile_project_matrix_draft_lifecycle,
)
from backend.infrastructure.storage.database_matrix_migrations import (
    migrate_step_identity_columns,
    _migrate_confirmed_matrix_supersession_columns,
    _migrate_project_matrix_draft_lineage_columns_optional,
    _migrate_project_matrix_draft_record_revision_columns,
    _migrate_project_matrix_draft_row_detail_columns,
    _migrate_source_matrix_import_commit_fingerprint,
    _migrate_source_matrix_import_preview_payload,
    _migrate_source_matrix_row_detail_columns,
)
from backend.shared.config import Settings
from backend.infrastructure.storage.standard_record_method_sync_schema_migration import (
    migrate_standard_record_method_sync_schema,
)
from backend.infrastructure.storage.group_completion_schema_migration import migrate_group_completion_description


class Base(DeclarativeBase):
    """Base class for future SQLAlchemy ORM models."""


def build_sqlite_url(database_path: Path) -> str:
    """Build a SQLAlchemy SQLite URL from a filesystem path."""
    return f"sqlite:///{database_path.as_posix()}"


def create_database_engine(
    settings: Settings | None = None,
    **engine_options: Any,
) -> Engine:
    """Create a SQLAlchemy engine using the configured SQLite database path."""
    resolved_settings = settings or Settings.load()
    lease = None
    if resolved_settings.library_root is not None:
        from backend.infrastructure.project_library.runtime import claim_runtime
        lease = claim_runtime(resolved_settings)
    try:
        resolved_settings.database_path.parent.mkdir(parents=True, exist_ok=True)
        engine = create_engine(
            build_sqlite_url(resolved_settings.database_path), future=True, **engine_options,
        )
        if lease is not None:
            from backend.infrastructure.project_library.runtime import bind_engine_lease
            bind_engine_lease(engine, lease)
        return engine
    except Exception:
        if lease is not None:
            lease.release()
        raise


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create the application session factory for a SQLAlchemy engine."""
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def register_models() -> None:
    """Register the supported ORM definitions without opening or changing a database."""
    from backend.infrastructure.storage import models  # noqa: F401
    from backend.infrastructure.storage import models_application_original  # noqa: F401
    from backend.infrastructure.storage import models_legacy_projects  # noqa: F401
    from backend.infrastructure.storage import models_project_library  # noqa: F401
    from backend.infrastructure.storage import models_group_completion  # noqa: F401
    from backend.infrastructure.storage import models_confirmed_matrix_authority  # noqa: F401
    from backend.infrastructure.storage import models_project_matrix_draft  # noqa: F401
    from backend.infrastructure.storage import models_matrix_source  # noqa: F401
    from backend.infrastructure.storage import models_contact_measurement_plan_authority  # noqa: F401
    from backend.infrastructure.storage import models_contact_point_profile  # noqa: F401
    from backend.infrastructure.storage import models_result_dataset  # noqa: F401
    from backend.infrastructure.storage import models_report_authoring  # noqa: F401
    from backend.infrastructure.storage import models_report_purpose  # noqa: F401
    from backend.infrastructure.storage import models_project_schedule  # noqa: F401


def init_db(engine: Engine) -> None:
    """Create all registered SQLAlchemy tables for the supplied engine."""
    register_models()
    from backend.infrastructure.storage.matrix_duration_authority_schema import (
        MATRIX_DURATION_AUTHORITY_TABLES,
        bootstrap_matrix_duration_authority_schema,
    )
    from backend.infrastructure.storage.result_dataset_schema import (
        RESULT_DATASET_TABLES,
        bootstrap_result_dataset_schema,
    )

    dedicated_tables = {
        "contact_point_profile_roots", "contact_point_profile_revisions", "contact_point_profile_categories",
        "contact_point_profile_cr_category_selections",
        "project_schedule_revisions",
        *MATRIX_DURATION_AUTHORITY_TABLES,
        *RESULT_DATASET_TABLES,
    }
    # Fail closed on an incompatible authority shape before generic startup DDL.
    bootstrap_matrix_duration_authority_schema(engine)
    bootstrap_result_dataset_schema(engine)
    bootstrap_project_schedule_schema(engine)
    general_tables = [
        table for table in Base.metadata.tables.values() if table.name not in dedicated_tables
    ]
    Base.metadata.create_all(bind=engine, tables=general_tables)
    from backend.infrastructure.storage.report_purpose_migration import migrate_purpose_provenance
    migrate_purpose_provenance(engine)
    from backend.infrastructure.storage.project_folder_schema_migration import migrate_project_folder_schema
    migrate_project_folder_schema(engine)
    _migrate_temporary_project_intake_snapshot(engine)
    _migrate_application_form_transfer_hint(engine)
    migrate_group_completion_description(engine)
    migrate_standard_record_method_sync_schema(engine)
    _migrate_project_no_optional(engine)
    _migrate_file_asset_provenance_columns(engine)
    _migrate_project_output_record_file_metadata(engine)
    _migrate_confirmed_matrix_supersession_columns(engine)
    _migrate_project_matrix_draft_record_revision_columns(engine)
    _migrate_project_matrix_draft_lineage_columns_optional(engine)
    _migrate_project_matrix_draft_row_detail_columns(engine)
    migrate_matrix_schedule_planning_columns(engine)
    migrate_matrix_contact_measurement_columns(engine)
    migrate_step_identity_columns(engine)
    migrate_contact_measurement_plan_authority_schema(engine)
    bootstrap_contact_point_profile_schema(engine)
    _migrate_source_matrix_import_commit_fingerprint(engine)
    _migrate_source_matrix_import_preview_payload(engine)
    _migrate_source_matrix_row_detail_columns(engine)
    _migrate_project_basic_information_records_table(engine)
    _migrate_report_sample_authority_columns(engine)
    _migrate_project_lifecycle_columns(engine)
    from backend.infrastructure.storage.project_registry_schema_migration import migrate_project_registry_schema
    migrate_project_registry_schema(engine)
    _migrate_ltr_duplicate_resolution_tables(engine)
    reconcile_project_matrix_draft_lifecycle(engine)
