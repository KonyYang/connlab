"""Explicit ownership graph and path contracts for one portable project.

The table list and canonical parent links are a versioned product contract. SQL
foreign keys validate this graph; they do not decide what belongs to a project.
"""
from base64 import b64decode, b64encode
from hashlib import sha256
from datetime import date, datetime
from decimal import Decimal
import json
from pathlib import Path
from sqlalchemy import select, or_, Date, DateTime, Numeric, inspect
from backend.domain.project_library import ProjectLibraryConflict, ProjectLibraryError
from backend.domain.enums import ProjectOutputKind, ProjectOutputStatus, ProjectOutputSource
from backend.infrastructure.storage.database import Base

MEASUREMENT_TABLES = ("measurement_source_revisions", "measurement_review_revisions")
DIRECT_TABLES = (
    "projects", "application_forms", "application_form_originals", "sample_infos", "ltr_records", "project_registry_events",
    "project_temporary_contexts", "project_cleanup_audit_records", "project_lifecycle_events",
    "project_folder_records", "project_official_workspace_records", "file_assets",
    "project_request_material_collections", "project_request_material_collection_items",
    "public_drive_upload_file_records", "project_public_folder_workflow_states",
    "project_public_folder_workflow_operations", "project_public_folder_workflow_file_records",
    "project_test_plan_drafts", "project_output_records", "project_basic_information_records",
    "fee_evaluation_pricing_draft_edits", "matrix_fee_pending_rebases", "confirmed_fee_versions",
    "source_matrix_import_records", "source_matrix_snapshots", "project_matrix_draft_records",
    "confirmed_matrix_versions", "measurement_plan_roots", "contact_point_profile_roots",
    "project_schedule_revisions", "result_dataset_revisions", "report_draft_revisions",
    "report_authoring_revisions",
    "group_completion_events", "report_purpose_revisions", "results_worksheet_revisions",
    "step_execution_revisions", "group_management_events",
    *MEASUREMENT_TABLES,
)
PARENTS = {
    "precheck_results": ("application_forms", "application_form_id", "form_id"),
    "precheck_issues": ("precheck_results", "result_id", "result_id"),
    "source_matrix_row_snapshots": ("source_matrix_snapshots", "snapshot_id", "snapshot_id"),
    "source_matrix_group_snapshots": ("source_matrix_snapshots", "snapshot_id", "snapshot_id"),
    "source_matrix_cell_snapshots": ("source_matrix_snapshots", "snapshot_id", "snapshot_id"),
    "source_matrix_duration_authorities": ("source_matrix_snapshots", "source_snapshot_id", "snapshot_id"),
    **{name: ("project_matrix_draft_records", "project_matrix_draft_id", "project_matrix_draft_id")
       for name in ("project_matrix_draft_groups", "project_matrix_draft_rows", "project_matrix_draft_cells",
                    "project_matrix_draft_step_quantities", "project_matrix_draft_step_text_overrides",
                    "project_matrix_draft_duration_authorities")},
    **{name: ("confirmed_matrix_versions", "confirmed_matrix_id", "confirmed_matrix_id")
       for name in ("confirmed_matrix_groups", "confirmed_matrix_rows", "confirmed_matrix_cells",
                    "confirmed_matrix_step_quantities", "confirmed_matrix_step_text_overrides",
                    "confirmed_matrix_duration_authorities")},
    "measurement_plan_revisions": ("measurement_plan_roots", "measurement_plan_root_id", "measurement_plan_root_id"),
    "measurement_plan_target_snapshots": ("measurement_plan_revisions", "measurement_plan_revision_id", "measurement_plan_revision_id"),
    "measurement_plan_family_snapshots": ("measurement_plan_target_snapshots", "measurement_plan_target_snapshot_id", "measurement_plan_target_snapshot_id"),
    "measurement_plan_impacts": ("measurement_plan_roots", "measurement_plan_root_id", "measurement_plan_root_id"),
    "measurement_plan_audits": ("measurement_plan_roots", "measurement_plan_root_id", "measurement_plan_root_id"),
    "contact_point_profile_revisions": ("contact_point_profile_roots", "contact_point_profile_root_id", "contact_point_profile_root_id"),
    "contact_point_profile_categories": ("contact_point_profile_revisions", "contact_point_profile_revision_id", "contact_point_profile_revision_id"),
    "contact_point_profile_cr_category_selections": ("contact_point_profile_revisions", "contact_point_profile_revision_id", "contact_point_profile_revision_id"),
}
LINEAGE_TABLES = ("intake_packages", "intake_assets", "intake_cases", "intake_drafts", "ltr_association_events")
TABLES = frozenset((*DIRECT_TABLES, *PARENTS, *LINEAGE_TABLES))
EXCLUDED_TABLES = frozenset({"report_chapter_templates", "external_resources", "lookup_options", "legacy_project_records", "existing_project_locations",
                            "ltr_duplicate_resolution_tokens", "frozen_field_revision_requests",
                            "project_library_members", "project_library_batches",
                            # Workstation-wide receipt identities, settings and journals are not project state.
                            "material_receipt_settings", "material_receipt_entries", "material_receipt_batches",
                            "library_report_shortcuts", "material_archive_folders", "material_archive_files"})

PATH_COLUMNS = {
    "project_folder_records": ("folder_path",),
    "project_official_workspace_records": ("local_workspace_path", "source_book_path", "official_folder_path", "manifest_path"),
    "file_assets": ("path",),
    "project_request_material_collection_items": ("source_path", "target_path"),
    "public_drive_upload_file_records": ("public_path",),
    "project_public_folder_workflow_states": ("local_official_folder_path", "public_open_path", "public_closed_path"),
    "project_public_folder_workflow_operations": ("public_root", "local_official_folder_path", "public_open_path", "public_closed_path", "target_path"),
    "project_public_folder_workflow_file_records": ("public_path",),
    "intake_packages": ("source_stored_path",),
    "intake_assets": ("stored_path",),
    "project_test_plan_drafts": ("source_document_path",),
    "project_output_records": ("output_path",),
    "source_matrix_import_records": ("source_document_path",),
    "report_draft_revisions": ("file_path",),
}
JSON_PATH_KEYS = frozenset({"path", "file_path", "output_path", "source_path", "target_path",
                            "source_document_path", "folder_path", "report_path", "draft_path"})
JSON_PATH_COLUMNS = {
    "report_authoring_revisions": ("payload_json",),
    "project_output_records": ("metadata_json", "source_context_json"),
    "project_basic_information_records": ("payload_json",),
    "project_test_plan_drafts": ("payload_json",),
    "source_matrix_import_records": ("preview_payload_json",),
}
IMPLICIT_ASSET_COLUMNS = {
    "file_assets": ("source_intake_asset_id",),
    "project_test_plan_drafts": ("source_asset_id",),
    "source_matrix_import_records": ("source_asset_id",),
    "project_request_material_collection_items": ("source_asset_id",),
}


def plain(value):
    if isinstance(value, bytes):
        return b64encode(value).decode("ascii")
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [plain(item) for item in value]
    return value


def table(name):
    if name not in TABLES:
        raise ProjectLibraryError("The snapshot contains an unsupported record family.")
    if name not in Base.metadata.tables:
        raise ProjectLibraryError(f"The installed version does not support {name}.")
    return Base.metadata.tables[name]


def rows_where(session, name, condition):
    model = table(name)
    return [plain(dict(row)) for row in session.execute(select(model).where(condition)).mappings()]


def selected(session, name, column, values):
    values = {value for value in values if value is not None}
    if not values:
        return []
    model = table(name)
    return rows_where(session, name, model.c[column].in_(values))


def capture(session, project_id, *, validate_history=True, current_copy=False):
    if session.new or session.dirty or session.deleted:
        raise ProjectLibraryConflict("Finish the current project update before preparing a snapshot.")
    connection = session.connection()
    if not connection.connection.driver_connection.in_transaction:
        connection.exec_driver_sql("BEGIN")
    try:
        known = set(inspect(connection).get_table_names())
        unknown = known - TABLES - EXCLUDED_TABLES - {"sqlite_sequence"}
        if unknown:
            raise ProjectLibraryError("This database contains record families not covered by the portable contract: " + ", ".join(sorted(unknown)))
        result = {}
        for name in DIRECT_TABLES:
            if name not in known:
                result[name] = []
                continue
            model = table(name)
            result[name] = rows_where(session, name, model.c.project_id == project_id)
        if len(result["projects"]) != 1:
            raise LookupError("The managed project no longer exists.")
        remaining = dict(PARENTS)
        while remaining:
            progressed = False
            for name, (parent, column, parent_column) in list(remaining.items()):
                if parent not in result:
                    continue
                result[name] = selected(session, name, column, [row[parent_column] for row in result[parent]]) if name in known else []
                del remaining[name]
                progressed = True
            if not progressed:
                raise ProjectLibraryError("The portable ownership contract has an unresolved dependency.")
        _capture_intake(session, project_id, result)
        events = table("ltr_association_events")
        result["ltr_association_events"] = rows_where(session, "ltr_association_events",
            or_(events.c.old_project_id == project_id, events.c.new_project_id == project_id))
        for row in result["application_forms"]:
            if row.get("transfer_time_hint") is None:
                row.pop("transfer_time_hint", None)
        # Keep the byte-level shape of restored packets from earlier storage formats.
        for row in result["confirmed_matrix_versions"]:
            if row.get("current_execution_json") is None:
                row.pop("current_execution_json", None)
        for row in result["confirmed_matrix_step_quantities"]:
            for column in ("step_id", "execution_scope_id"):
                if row.get(column) is None:
                    row.pop(column, None)
        for row in result["report_authoring_revisions"]:
            row.pop("id", None)  # Storage-local autoincrement identity is not a report revision.
        issues = validate_relations(result) if validate_history or current_copy else []
        if issues:
            raise ProjectLibraryError("Project history has unresolved references; review before taking it to another computer: " + "; ".join(issues[:5]))
        if current_copy:
            # Capture and the compatibility reads must share this SQLite read transaction.
            from .current_copy import extract_plan
            extract_plan(session, result)
        return {name: sorted(rows, key=lambda value: json.dumps(value, sort_keys=True, ensure_ascii=False)) for name, rows in result.items()}
    finally:
        session.rollback()


def _capture_intake(session, project_id, result):
    case_ids = {row.get("source_case_id") for row in result["project_test_plan_drafts"] if row.get("source_case_id")}
    cases = table("intake_cases")
    result["intake_cases"] = rows_where(session, "intake_cases",
        or_(cases.c.confirmed_project_id == project_id, cases.c.case_id.in_(case_ids)))
    if any(row.get("confirmed_project_id") not in (None, project_id) for row in result["intake_cases"]):
        raise ProjectLibraryError("A required intake case belongs to a different project. Review its lineage.")
    draft_ids = {row.get("source_draft_id") for row in result["project_test_plan_drafts"] if row.get("source_draft_id")}
    drafts = table("intake_drafts")
    result["intake_drafts"] = rows_where(session, "intake_drafts",
        or_(drafts.c.case_id.in_([row["case_id"] for row in result["intake_cases"]]), drafts.c.draft_id.in_(draft_ids)))
    asset_ids = {row.get("selected_form_asset_id") for row in result["intake_cases"]}
    for name, columns in IMPLICIT_ASSET_COLUMNS.items():
        asset_ids.update(row.get(column) for row in result[name] for column in columns)
    for row in result["project_temporary_contexts"]:
        if row.get("source_asset_ids_json"):
            asset_ids.update(json.loads(row["source_asset_ids_json"]))
    result["intake_assets"] = selected(session, "intake_assets", "asset_id", asset_ids)
    package_ids = {row["package_id"] for row in result["intake_cases"] + result["intake_assets"]}
    package_ids.update(row.get("source_package_id") for row in result["file_assets"])
    result["intake_packages"] = selected(session, "intake_packages", "package_id", package_ids)
    for package in result["intake_packages"]:
        all_asset_ids = {row["asset_id"] for row in selected(session, "intake_assets", "package_id", [package["package_id"]])}
        if all_asset_ids - {row["asset_id"] for row in result["intake_assets"]}:
            # Preserve package provenance, not a container that embeds unrelated attachments.
            package["source_stored_path"] = "shared-package-provenance:" + package["package_id"]


def validate_relations(rows):
    issues = []
    for name, records in rows.items():
        model = table(name)
        for constraint in model.foreign_key_constraints:
            elements = list(constraint.elements)
            parent_name = elements[0].column.table.name
            if parent_name not in rows:
                continue
            child_names = [element.parent.name for element in elements]
            parent_names = [element.column.name for element in elements]
            parents = {tuple(parent.get(key) for key in parent_names) for parent in rows[parent_name]}
            for row in records:
                value = tuple(row.get(key) for key in child_names)
                if any(item is None for item in value):
                    continue
                if value not in parents:
                    issues.append(f"{name} refers to a missing {parent_name} record")
                    break
    for record in rows.get("application_form_originals", []):
        try:
            _application_bytes(record)
        except ProjectLibraryError as exc:
            issues.append(str(exc))
    for record in rows.get("project_output_records", []):
        for column, enum in (("output_kind", ProjectOutputKind), ("status", ProjectOutputStatus), ("source", ProjectOutputSource)):
            value = record.get(column)
            try:
                enum(value)
            except (TypeError, ValueError):
                issues.append(f"project_output_records {record.get('output_record_id')} has unsupported {column}: {value!r}")
    issues.extend(validate_explicit_references(rows))
    return issues


def validate_explicit_references(rows):
    """Validate supported semantic links that SQLite deliberately does not own."""
    issues = []
    def values(name, key):
        return {row.get(key) for row in rows.get(name, [])}
    def require(owner, value, allowed, label):
        if value not in (None, "") and value not in allowed:
            issues.append(owner + " refers to missing " + label + ": " + str(value))
    matrix = values("confirmed_matrix_versions", "confirmed_matrix_id")
    sources = values("file_assets", "asset_id") | values("intake_assets", "asset_id")
    refs = {
        "file_assets": (("source_package_id", "intake_packages", "package_id"), ("source_intake_asset_id", "intake_assets", "asset_id")),
        "project_test_plan_drafts": (("source_case_id", "intake_cases", "case_id"), ("source_draft_id", "intake_drafts", "draft_id")),
        "result_dataset_revisions": (("confirmed_matrix_id", "confirmed_matrix_versions", "confirmed_matrix_id"),),
        "report_draft_revisions": (("confirmed_matrix_id", "confirmed_matrix_versions", "confirmed_matrix_id"), ("base_report_revision_id", "report_draft_revisions", "report_revision_id")),
        "fee_evaluation_pricing_draft_edits": (("confirmed_matrix_id", "confirmed_matrix_versions", "confirmed_matrix_id"),),
        "matrix_fee_pending_rebases": (("base_confirmed_matrix_id", "confirmed_matrix_versions", "confirmed_matrix_id"),),
        "confirmed_fee_versions": (("confirmed_matrix_id", "confirmed_matrix_versions", "confirmed_matrix_id"), ("pricing_draft_edit_id", "fee_evaluation_pricing_draft_edits", "draft_edit_id")),
    }
    for name, links in refs.items():
        for row in rows.get(name, []):
            for key, parent, parent_key in links:
                require(name, row.get(key), values(parent, parent_key), parent)
    embedded_requests = {
        (entry["project_id"], entry["form_id"], entry["sha256"])
        for entry in rows.get("application_form_originals", []) if not entry.get("source_asset_id")
    }
    for name in ("project_test_plan_drafts", "source_matrix_import_records", "project_request_material_collection_items"):
        for row in rows.get(name, []):
            # A directly uploaded DOCX can have no legacy external FileAsset.
            # Only its own request collection can cite that embedded revision.
            if (name == "project_request_material_collection_items"
                    and row.get("source_asset_type") == "application_form"
                    and (row.get("project_id"), row.get("source_asset_id"), row.get("sha256")) in embedded_requests):
                continue
            require(name, row.get("source_asset_id"), sources, "source asset")
    for row in rows.get("project_temporary_contexts", []):
        for asset_id in json.loads(row.get("source_asset_ids_json") or "[]"):
            require("project_temporary_contexts", asset_id, sources, "source asset")
    for row in rows.get("result_dataset_revisions", []):
        owner = "result_dataset_revisions"
        version = next((v for v in rows["confirmed_matrix_versions"] if v["confirmed_matrix_id"] == row["confirmed_matrix_id"]), None)
        if version and version["confirmed_revision"] != row["confirmed_matrix_revision"]:
            issues.append(owner + " refers to a different confirmed Matrix revision")
        payload = json.loads(row["payload_json"])
        groups = {g["confirmed_group_id"] for g in rows["confirmed_matrix_groups"] if g["confirmed_matrix_id"] == row["confirmed_matrix_id"]}
        row_ids = {r["confirmed_row_id"] for r in rows["confirmed_matrix_rows"] if r["confirmed_matrix_id"] == row["confirmed_matrix_id"]}
        for entry in payload.get("entries", []):
            require(owner, entry.get("confirmed_group_id"), groups, "Matrix group")
            require(owner, entry.get("confirmed_row_id"), row_ids, "Matrix row")
    for record in rows.get("report_authoring_revisions", []):
        owner = "report_authoring_revisions"
        payload = json.loads(record["payload_json"])
        local_sources = {source["source_id"] for source in payload.get("sources", [])}
        require(owner, payload.get("base_source_id"), local_sources, "report evidence source")
        for section in ("mappings", "results", "photos"):
            for item in payload.get(section, []):
                require(owner, item.get("source_id"), local_sources, "report evidence source")
                matrix_id = item.get("matrix_id")
                require(owner, matrix_id, matrix, "Matrix")
                if matrix_id:
                    require(owner, item.get("group_id"), {g["confirmed_group_id"] for g in rows["confirmed_matrix_groups"] if g["confirmed_matrix_id"] == matrix_id}, "Matrix group")
                    require(owner, item.get("row_id"), {r["confirmed_row_id"] for r in rows["confirmed_matrix_rows"] if r["confirmed_matrix_id"] == matrix_id}, "Matrix row")
    if any(rows.get(table_name) for table_name in MEASUREMENT_TABLES):
        try:
            _validate_measurements(rows)
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            issues.append("Invalid measurement source or review history: " + str(exc))
    if rows.get("group_management_events"):
        try:
            _validate_management(rows)
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            issues.append("Invalid group management history: " + str(exc))
    current = any(v.get("current_execution_json") is not None for v in rows.get("confirmed_matrix_versions", ()))
    if current:
        try:
            _validate_current_plan(rows)
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            issues.append("Invalid current Matrix step data: " + str(exc))
    elif rows.get("confirmed_matrix_step_quantities"):
        try:
            _validate_step_bindings(rows)
        except (KeyError, TypeError, ValueError) as exc:
            issues.append("Invalid Matrix step binding: " + str(exc))
    if not current and rows.get("results_worksheet_revisions"):
        try:
            _validate_legacy_details(rows)
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            issues.append("Invalid execution detail history: " + str(exc))
    if not current and rows.get("step_execution_revisions"):
        try:
            _validate_step_execution(rows)
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            issues.append("Invalid step execution history: " + str(exc))
    return issues


def _validate_current_plan(rows):
    """A self-contained plan owns every step, execution and worksheet coordinate directly."""
    from backend.domain.step_execution import validate_history
    from backend.infrastructure.storage.repositories.current_execution import decode_start

    versions = rows["confirmed_matrix_versions"]
    if len(versions) != 1:
        raise ValueError("A current project must contain exactly one Matrix.")
    version = versions[0]
    matrix = version["confirmed_matrix_id"]
    if (version["is_active_authority"] is not True or version["status"] != "confirmed"
            or type(version["confirmed_revision"]) is not int or version["confirmed_revision"] < 1
            or version.get("superseded_by_confirmed_matrix_id") is not None):
        raise ValueError("The current Matrix is not active.")
    groups = {g["confirmed_group_id"]: g["draft_group_id"] for g in rows["confirmed_matrix_groups"]}
    lines = {r["confirmed_row_id"]: r["draft_row_id"] for r in rows["confirmed_matrix_rows"]}
    keys, identities, scopes = set(), set(), set()
    bindings = {}
    for item in rows["confirmed_matrix_step_quantities"]:
        physical = item["confirmed_step_quantity_id"]
        identity = item.get("step_id", physical)
        scope = item.get("execution_scope_id", physical)
        group, line = item["confirmed_group_id"], item["confirmed_row_id"]
        key = group, line, str(item["step_sequence"]) + (item["step_suffix_note"] or "").strip()
        if (not all(isinstance(value, str) and value.strip() for value in (identity, scope, physical))
                or (item.get("execution_scope_id") is not None and not item.get("step_id"))
                or identity in identities or scope in scopes or key in keys
                or (groups[group], lines[line]) != (item["draft_group_id"], item["draft_row_id"])):
            raise ValueError("A step has an invalid or duplicate identity, scope or position.")
        keys.add(key)
        identities.add(identity)
        scopes.add(scope)
        bindings[key] = identity, scope
    if keys != _execution_step_keys(rows, version):
        raise ValueError("The current step bindings do not match the Matrix cells.")
    start = decode_start(version["current_execution_json"])
    history = _execution_histories(rows, {matrix: version}).get(matrix, ())
    if validate_history(history, initial=start).keys() - keys:
        raise ValueError("An execution does not belong to the current Matrix.")
    details, latest = [], {}
    for record in rows.get("results_worksheet_revisions", ()):
        key = record["group_id"], record["row_id"], record["step_token"]
        data = json.loads(record["payload_json"])
        if key not in keys or key != (data["group_id"], data["row_id"], data["step_token"]):
            raise ValueError("A worksheet entry does not belong to its current step.")
        latest[key] = max(latest.get(key, 0), record["version"])
        if "execution_details" in data or "historical_version" in data:
            if data["version"] != record["version"]:
                raise ValueError("Execution detail revision mismatch.")
            details.append((key, data))
    if details:
        from .worksheet_details import validate_details
        validate_details(rows, details, bindings, latest)


def _validate_step_bindings(rows):
    """Each inherited step and scope must still be live in the same project's preceding plan."""
    from backend.application.matrix_draft_identity import cloned_group_id, cloned_row_id
    from backend.application.matrix_step_cell_projection import occurrence_counts

    groups = {(g["confirmed_matrix_id"], g["confirmed_group_id"]): g["draft_group_id"]
              for g in rows["confirmed_matrix_groups"]}
    lines = {(r["confirmed_matrix_id"], r["confirmed_row_id"]): r["draft_row_id"]
             for r in rows["confirmed_matrix_rows"]}
    by_matrix = {}
    occurrences = occurrence_counts((cell["confirmed_group_id"], cell["confirmed_row_id"], cell["cell_value"])
                                    for cell in rows["confirmed_matrix_cells"])
    for item in rows["confirmed_matrix_step_quantities"]:
        by_matrix.setdefault(item["confirmed_matrix_id"], []).append(item)
    previous = {}
    for version in sorted(rows["confirmed_matrix_versions"], key=lambda v: v["confirmed_revision"]):
        project = version["project_id"]
        revision = version["confirmed_revision"]
        if type(revision) is not int or (project in previous and previous[project][0] >= revision):
            raise ValueError("The order of the confirmed plans is ambiguous.")
        _, prior = previous.get(project, (None, {}))
        current = {}
        matrix = version["confirmed_matrix_id"]
        draft = version["project_matrix_draft_id"]
        for item in by_matrix.pop(matrix, []):
            physical = item["confirmed_step_quantity_id"]
            identity = item.get("step_id")
            scope = item.get("execution_scope_id")
            group = groups[matrix, item["confirmed_group_id"]]
            line = lines[matrix, item["confirmed_row_id"]]
            numbers = occurrences[item["confirmed_group_id"], item["confirmed_row_id"]]
            number = item["step_sequence"]
            if not isinstance(physical, str) or not physical.strip():
                raise ValueError("The step quantity has no identity.")
            if identity is None:
                if scope is not None:
                    raise ValueError("A new step cannot inherit another execution scope.")
                identity = physical
            elif identity not in prior:
                raise ValueError("The original step is missing or no longer belongs to this project.")
            else:
                previous_scope, old_group, old_line, old_numbers, old_number = prior[identity]
                if scope is not None and scope != previous_scope:
                    raise ValueError("The execution scope belongs to another step or is no longer current.")
                if (group != cloned_group_id(draft, old_group) or line != cloned_row_id(draft, old_line)
                        or (group, line) != (item["draft_group_id"], item["draft_row_id"])):
                    raise ValueError("The step does not belong to the original Matrix group and row.")
                # Only a single occurrence in both cells can be renumbered unambiguously.
                if (numbers[number] != 1 or old_numbers[old_number] != 1
                        or (old_number != number and (numbers.total() > 1 or old_numbers.total() > 1))):
                    raise ValueError("The step cannot be identified among repeated tests in this cell.")
            if identity in current:
                raise ValueError("Two steps in one plan claim the same identity.")
            # A condition change starts a fresh scope, even if the text later changes back.
            current[identity] = (physical if scope is None else scope, group, line, numbers, number)
        previous[project] = revision, current
    if by_matrix:
        raise ValueError("The confirmed plan for this step is missing.")


def _validate_legacy_details(rows):
    """Resolve a detail against its original snapshot, never the active row at the same number."""
    from .worksheet_details import validate_details

    entries = []
    for record in rows["results_worksheet_revisions"]:
        data = json.loads(record["payload_json"])
        if "execution_details" not in data and "historical_version" not in data:
            continue
        key = record["group_id"], record["row_id"], record["step_token"]
        if (key != (data["group_id"], data["row_id"], data["step_token"])
                or data["version"] != record["version"]):
            raise ValueError("Execution detail coordinates or revision mismatch.")
        entries.append(((record["matrix_id"], *key), data))
    if not entries:
        return

    needed = {key for key, _ in entries}
    bindings = {}
    for item in rows["confirmed_matrix_step_quantities"]:
        token = str(item["step_sequence"]) + (item["step_suffix_note"] or "").strip()
        key = item["confirmed_matrix_id"], item["confirmed_group_id"], item["confirmed_row_id"], token
        if key not in needed:
            continue
        if key in bindings:
            raise ValueError("Ambiguous execution detail parent.")
        physical = item["confirmed_step_quantity_id"]
        bindings[key] = item.get("step_id") or physical, item.get("execution_scope_id") or physical
    if bindings.keys() != needed:
        raise ValueError("Missing execution detail parent.")
    versions = {v["confirmed_matrix_id"]: v for v in rows["confirmed_matrix_versions"]}
    for matrix in {key[0] for key in needed}:
        locations = {key[1:] for key in needed if key[0] == matrix}
        if not locations <= _execution_step_keys(rows, versions[matrix]):
            raise ValueError("The execution detail parent is missing from its original Matrix cells.")
    validate_details(rows, entries, bindings, versions=None)


def _execution_step_keys(rows, version):
    """Use the same suffix authorities as the worksheet, including for superseded versions."""
    from types import SimpleNamespace
    from backend.application.matrix_step_cell_projection import confirmed_cell_values
    from backend.domain.matrix_contact_measurement_models import point_overrides_from_json
    from backend.modules.test_plan.matrix_step_sequence_validation import parse_step_tokens

    matrix_id = version["confirmed_matrix_id"]

    def members(name):
        return [SimpleNamespace(**row) for row in rows[name] if row["confirmed_matrix_id"] == matrix_id]

    snapshot = SimpleNamespace(
        version=SimpleNamespace(confirmed_matrix_id=matrix_id,
                                point_overrides=point_overrides_from_json(version.get("point_overrides_json"))),
        groups=members("confirmed_matrix_groups"), rows=members("confirmed_matrix_rows"),
        cells=members("confirmed_matrix_cells"), step_quantities=members("confirmed_matrix_step_quantities"),
        step_text_overrides=members("confirmed_matrix_step_text_overrides"),
        duration_authorities=members("confirmed_matrix_duration_authorities"),
    )
    groups = {group.confirmed_group_id for group in snapshot.groups}
    row_ids = {row.confirmed_row_id for row in snapshot.rows}
    return {(group, row, str(token.sequence) + (token.suffix_note or ""))
            for (group, row), value in confirmed_cell_values(snapshot).items()
            if group in groups and row in row_ids
            for token in parse_step_tokens(value)[0]}


def _execution_histories(rows, versions):
    histories, receipts = {}, set()
    for record in sorted(rows.get("step_execution_revisions", ()), key=lambda row: row["revision"]):
        matrix_id = record["matrix_id"]
        if matrix_id not in versions or versions[matrix_id]["project_id"] != record["project_id"]:
            raise ValueError("The Matrix does not belong to this project.")
        history = histories.setdefault(matrix_id, [])
        event = json.loads(record["payload_json"])
        command = event["command"]
        if (type(record["revision"]) is not int or record["revision"] != len(history) + 1
                or command["matrix_id"] != matrix_id or command["request_id"] != record["request_id"]
                or record["request_id"] in receipts):
            raise ValueError("An execution revision or request is missing, duplicated or inconsistent.")
        receipts.add(record["request_id"])
        history.append(event)
    return histories


def _validate_step_execution(rows):
    from backend.domain.step_execution import replay_bound_steps

    versions = {v["confirmed_matrix_id"]: v for v in rows["confirmed_matrix_versions"]}
    histories = _execution_histories(rows, versions)
    bindings = {}
    for q in rows["confirmed_matrix_step_quantities"]:
        key = q["confirmed_group_id"], q["confirmed_row_id"], str(q["step_sequence"]) + (q["step_suffix_note"] or "")
        bindings.setdefault(q["confirmed_matrix_id"], {})[key] = q.get("execution_scope_id") or q["confirmed_step_quantity_id"]
    ordered = sorted(versions, key=lambda mid: versions[mid]["confirmed_revision"])
    replay_bound_steps(ordered, bindings, histories)
    for matrix_id, history in histories.items():
        keys = {(c["group_id"], c["row_id"], c["step_token"]) for e in history for c in e["changes"]}
        if not keys <= _execution_step_keys(rows, versions[matrix_id]):
            raise ValueError("The recorded step does not exist in its original Matrix.")


def _validate_measurements(rows):
    """Replay references by revision, independent of portable JSON's lexical ordering."""
    from backend.infrastructure.storage.repositories.measurement_import import (
        block_keys, step_keys, validate_command, validate_sources,
    )

    sources = []
    blocks = set()
    for row in sorted(rows.get("measurement_source_revisions", ()), key=lambda r: r["version"]):
        data = dict(json.loads(row["metadata_json"]), id=row["source_id"],
                    version=row["version"], blocks=json.loads(row["blocks_json"]))
        sources.append(data)
        blocks.update(block_keys(data["id"], data["blocks"]))
    validate_sources([], sources)

    cells = {}
    for cell in rows.get("confirmed_matrix_cells", ()):
        cells.setdefault(cell["confirmed_matrix_id"], set()).update(
            step_keys(cell["confirmed_group_id"], cell["confirmed_row_id"], cell["cell_value"]))
    versions, revisions, receipts = {}, {}, set()
    for row in sorted(rows.get("measurement_review_revisions", ()), key=lambda r: r["revision"]):
        matrix_id = row["matrix_id"]
        if row["revision"] != revisions.get(matrix_id, 0) + 1 or row["request_id"] in receipts:
            raise ValueError("Measurement review history is incomplete or duplicated.")
        revisions[matrix_id] = row["revision"]
        receipts.add(row["request_id"])
        validate_command(json.loads(row["payload_json"]), versions.setdefault(matrix_id, {}),
                         blocks, cells.get(matrix_id, set()))


def map_json_paths(value, replace):
    if isinstance(value, dict):
        return {key: replace(item) if key in JSON_PATH_KEYS and isinstance(item, str)
                else map_json_paths(item, replace) for key, item in value.items()}
    if isinstance(value, list):
        return [map_json_paths(item, replace) for item in value]
    return value


def transform_paths(rows, replace):
    result = {}
    for name, records in rows.items():
        result[name] = []
        for original in records:
            row = dict(original)
            for column in PATH_COLUMNS.get(name, ()):
                if column in row and isinstance(row[column], str):
                    row[column] = replace(row[column])
            for column in JSON_PATH_COLUMNS.get(name, ()):
                if row.get(column):
                    payload = json.loads(row[column])
                    row[column] = json.dumps(map_json_paths(payload, replace), sort_keys=True, ensure_ascii=False)
            result[name].append(row)
    return result


def _application_bytes(row):
    try:
        data = b64decode(row["data"], validate=True)
    except (KeyError, TypeError, ValueError) as exc:
        raise ProjectLibraryError("Invalid Application Form original in the snapshot.") from exc
    if not data or sha256(data).hexdigest() != row.get("sha256"):
        raise ProjectLibraryError("The Application Form original does not match the imported version.")
    return data


def typed_record(name, row):
    model = table(name)
    result = dict(row)
    if name == "application_form_originals":
        result["data"] = _application_bytes(row)
    if set(result) - set(model.c.keys()):
        raise ProjectLibraryError(f"The snapshot has unsupported fields in {name}.")
    for column in model.c:
        value = result.get(column.name)
        if value is not None and isinstance(value, str):
            if isinstance(column.type, DateTime):
                result[column.name] = datetime.fromisoformat(value)
            elif isinstance(column.type, Date):
                result[column.name] = date.fromisoformat(value)
            elif isinstance(column.type, Numeric):
                result[column.name] = Decimal(value)
    return result


def rebind_project_paths(session, project_id, source, target, extra_maps=()):
    # Moving a known project updates only its path fields. Historical reference
    # gaps remain intact and continue to block export, not ordinary file access.
    rows = capture(session, project_id, validate_history=False)
    source, target = Path(source), Path(target)
    mappings = sorted([(source, target), *[(Path(a), Path(b)) for a, b in extra_maps]], key=lambda pair: len(pair[0].parts), reverse=True)
    def replace(value):
        try:
            path = Path(value)
            for old, new in mappings:
                if path.is_absolute() and path.is_relative_to(old):
                    return str(new / path.relative_to(old))
        except (OSError, ValueError):
            pass
        return value
    changed = transform_paths(rows, replace)
    for name, records in changed.items():
        model = table(name)
        for original, current in zip(rows[name], records):
            values = {key: value for key, value in current.items() if value != original.get(key)}
            if not values:
                continue
            keys = [column.name for column in model.primary_key]
            if name == "report_authoring_revisions":
                condition = (model.c.project_id == project_id) & (model.c.revision == current["revision"])
            else:
                condition = None
                for key in keys:
                    predicate = model.c[key] == original[key]
                    condition = predicate if condition is None else condition & predicate
            session.execute(model.update().where(condition).values(**values))


def _validate_management(rows):
    from backend.domain.group_management import closed_management_ids, decode_events
    records = sorted(rows["group_management_events"], key=lambda r: r["sequence"])
    events = decode_events(rows["projects"][0]["project_id"], records)
    closed = closed_management_ids(events)
    versions = {v["confirmed_matrix_id"]: v for v in rows["confirmed_matrix_versions"]}
    groups = {(g["confirmed_matrix_id"], g["confirmed_group_id"]) for g in rows["confirmed_matrix_groups"]}
    keys = {}
    for event in events:
        matrix = event["matrix_id"]
        group = event["group_id"]
        version = versions[matrix]
        earlier_closed = (version.get("current_execution_json") is not None and event["request_id"] in closed
                          and 0 < event["matrix_revision"] < version["confirmed_revision"])
        if ((matrix, group) not in groups or version["project_id"] != event["project_id"]
                or (not earlier_closed and event["matrix_revision"] != version["confirmed_revision"])):
            raise ValueError("Group event does not belong to its recorded Matrix.")
        if matrix not in keys:
            keys[matrix] = _execution_step_keys(rows, version)
        for target in [*event["steps"], *event["basis"].get("rows", [])]:
            if (group, target["row_id"], target["step_token"]) not in keys[matrix]:
                raise ValueError("Retest step is absent from its recorded scope.")
