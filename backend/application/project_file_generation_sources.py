"""Per-file authority selection for generation in an existing trusted workspace."""
from __future__ import annotations

from pathlib import Path
from backend.application.fee_evaluation_template_resource import resolve_fee_evaluation_template_path
from backend.application.confirmed_fee_pricing_snapshot import edited_values_json_from_confirmed_fee_snapshot
from backend.application.fee_evaluation_pricing_draft_persistence_service import edited_values_from_json
from backend.application.project_output_record_service import RegisterProjectOutputCommand
from backend.application.confirmed_matrix_llcr_cr_record_projection import matrix_record_type
from backend.application.matrix_test_points_authority import electrical_test_kind
from backend.domain import ProjectOutputKind, ProjectOutputSource, ProjectOutputStatus
from backend.application.customer_feedback_template_discovery import CustomerFeedbackTemplateDiscoveryError, discover_customer_feedback_template
from backend.application.test_record_template_resource import resolve_test_record_template_path
from backend.domain import ExternalResourceType
from backend.application.project_application_form_write_back_service import ProjectApplicationFormFieldsError
from backend.application.project_application_form_review import selected_fields
from backend.application.project_file_generation_types import FILE_DEFINITIONS, ProjectFileSource, StagedApplicationForm


class _RecordNotNeeded(ValueError):
    """The confirmed Matrix contains no test of this kind."""


class ProjectFileGenerationSources:
    def __init__(self, *, workspaces, basic_workspace, confirmed, basic, fees, resources,
                 schedules, input_context, staging, application, llcr, llcr_writer,
                 ir, outputs, commit, files, forms=None):
        self.workspaces, self.basic_workspace = workspaces, basic_workspace
        self.confirmed, self.basic, self.fees = confirmed, basic, fees
        self.resources, self.schedules = resources, schedules
        self.input_context, self.staging = input_context, staging
        self.application, self.llcr, self.llcr_writer, self.ir = application, llcr, llcr_writer, ir
        self.outputs, self.commit, self.forms, self.files = outputs, commit, forms, files

    def _workspace(self, project_id):
        if self.workspaces.get_by_project(project_id) is None:
            raise ValueError("Use an existing linked project directory before generating files.")
        record = self.basic_workspace._record(project_id)
        self.basic_workspace._verify_record(record)
        return record

    def workspace(self, project_id):
        record = self._workspace(project_id)
        local, official, manifest = record.local_workspace_path, record.official_folder_path, record.manifest_path
        directories = (local.parent, local, official)
        facts = {}
        for path in directories:
            self.files.require_safe(path)
            if not self.files.is_dir(path):
                raise ValueError(f"Required project directory is missing: {path}")
            facts[str(path)] = self.files.identity(path)
        self.files.require_safe(manifest)
        token = self.files.fingerprint({"project_id": project_id, "dl_number": record.dl_number,
            "directories": facts, "manifest": str(manifest),
            "manifest_identity": self.files.identity(manifest), "manifest_hash": self.files.hash(manifest)})
        return {"token": token, "official": str(official), "local": str(local), "manifest": str(manifest),
                "stage_parent": str(local.parent / ".connlab-file-staging")}

    def source(self, project_id, key, *, raise_on_field_issue=False, application_review=None,
               test_record_input=None, contact_projection=None):
        definition = next((item for item in FILE_DEFINITIONS if item[0] == key), None)
        if definition is None:
            raise ValueError("Unsupported project file.")
        _, label, kind = definition
        target = None
        try:
            record = self._workspace(project_id)
            if key == "application_form":
                target, token, warnings = self._source(project_id, key, record, application_review=application_review)
            else:
                target = self._target(project_id, key, record)
            self.files.require_safe(target.parent)
            if not self.files.is_dir(target.parent):
                raise ValueError(f"Restore the {target.parent.name} folder in this project, then choose Refresh files.")
            if key != "application_form":
                target, token, warnings = self._source(
                    project_id, key, record, test_record_input=test_record_input, contact_projection=contact_projection,
                )
            token = self.files.fingerprint({"source": token, "parent": str(target.parent),
                                            "parent_identity": self.files.identity(target.parent)})
            return ProjectFileSource(key, label, target, token, kind, "ready", "Ready to generate.", warnings)
        except _RecordNotNeeded as exc:
            return ProjectFileSource(key, label, target, None, kind, "not_applicable", str(exc))
        except ProjectApplicationFormFieldsError as exc:
            if raise_on_field_issue:
                raise
            return ProjectFileSource(key, label, target, None, kind, "blocked", str(exc), application_issues=exc.issues)
        except (ValueError, LookupError, OSError, CustomerFeedbackTemplateDiscoveryError) as exc:
            return ProjectFileSource(key, label, target, None, kind, "blocked", str(exc))

    def _target(self, project_id, key, record):
        root, dl = record.official_folder_path, record.dl_number
        if key == "test_status":
            return root / "Submitted Material" / f"{dl} test status.xlsx"
        if key == "test_record":
            return root / "Submitted Material" / f"{dl} Test Record.docx"
        if key == "fee_form":
            return root / f"{dl} Fee Form.xlsx"
        if key == "customer_feedback_form":
            basic = self.basic.get_latest_confirmed(project_id)
            owner = str(basic.values.get("project_leader", "") or "").strip() if basic else ""
            if not owner and self.forms is not None:
                forms = self.forms.list_by_project(project_id)
                owner = str(getattr(forms[-1], "assigned_personnel", "") or "").strip() if forms else ""
            suffix = "_" + _safe_name(owner) if owner else ""
            return root / f"{dl} Customer Feedback Form{suffix}.xlsx"
        label = {"llcr_record": "LLCR", "cr_record": "CR", "ir_dwv_record": "IR&DWV"}[key]
        return root / "Test results" / f"{dl} {label} Record.xlsx"

    def _source(self, project_id, key, record, *, application_review=None,
                test_record_input=None, contact_projection=None):
        if key == "test_status":
            matrix = self._matrix(project_id)
            token = self.files.fingerprint({"matrix": _matrix_context(matrix), "layout": "test-status-v1"})
            return record.official_folder_path / "Submitted Material" / f"{record.dl_number} test status.xlsx", token, ()
        if key in {"customer_feedback_form", "test_record", "fee_form"}:
            basic = self._basic(project_id)
            if key == "customer_feedback_form":
                resource = self.resources.get_by_type(ExternalResourceType.PROJECT_FOLDER_TEMPLATE)
                if resource is None or not resource.active:
                    raise ValueError("Ask the administrator to restore the managed Template folder with the E-4243 .xlsx form.")
                _template_context(discover_customer_feedback_template(Path(resource.path)), self.files)
                context = self.input_context.context(project_id, key)
                owner = str(basic.values.get("project_leader", "") or "").strip()
                # Preserve the existing form naming fallback when Basic has no leader.
                if not owner and self.forms is not None:
                    forms = self.forms.list_by_project(project_id)
                    owner = str(getattr(forms[-1], "assigned_personnel", "") or "").strip() if forms else ""
                suffix = "_" + _safe_name(owner) if owner else ""
                target = record.official_folder_path / f"{record.dl_number} Customer Feedback Form{suffix}.xlsx"
                return target, self.files.fingerprint({"basic": _basic_context(basic), "inputs": context, "owner": owner}), ()
            matrix = self._matrix(project_id)
            if key == "test_record":
                _template_context(resolve_test_record_template_path(self.resources), self.files)
                context = (test_record_input.context_signature if test_record_input is not None
                           else self.input_context.context(project_id, key))
                target = record.official_folder_path / "Submitted Material" / f"{record.dl_number} Test Record.docx"
                return target, self.files.fingerprint({"matrix": _matrix_context(matrix), "basic": _basic_context(basic), "inputs": context}), ()
            fee = self._fee(project_id)
            template = resolve_fee_evaluation_template_path(self.resources)
            edited_values_from_json(edited_values_json_from_confirmed_fee_snapshot(fee.pricing_snapshot_json))
            target = record.official_folder_path / f"{record.dl_number} Fee Form.xlsx"
            token = self.files.fingerprint({"matrix": _matrix_context(matrix), "basic": _basic_context(basic),
                "fee_id": fee.confirmed_fee_id, "fee_revision": getattr(fee, "confirmed_fee_revision", getattr(fee, "revision", 0)),
                "pricing_edit_id": fee.pricing_draft_edit_id, "pricing_snapshot": fee.pricing_snapshot_json,
                "template": _template_context(template, self.files), "fill_mode": "matrix_basic"})
            return target, token, ()
        if key in {"llcr_record", "cr_record", "ir_dwv_record"}:
            matrix = self._matrix(project_id)
            record_type = key.removesuffix("_record")
            test_name = "IR/DWV" if record_type == "ir_dwv" else record_type.upper()
            if not _has_relevant_steps(matrix, record_type):
                raise _RecordNotNeeded(f"The confirmed Matrix has no {test_name} test steps.")
            if record_type != "ir_dwv":
                profile = getattr(matrix.version, "point_profile", None)
                if profile is None or not profile.categories:
                    raise ValueError(f"In Matrix Editor, open Test points, enter the {record_type.upper()} point IDs in the Point Profile, then confirm the Matrix.")
            projection = contact_projection if contact_projection is not None else (
                self.ir if record_type == "ir_dwv" else self.llcr
            ).preview(project_id, record_type)
            diagnostics = tuple(getattr(projection, "diagnostics", ()))
            warnings = tuple(item.message for item in diagnostics
                if getattr(item, "level", getattr(item, "severity", "info")) not in {"error", "blocker", "blocked", "review_required"})
            if projection.status == "empty":
                raise ValueError(f"In Matrix Editor, check the selected {test_name} steps and sample quantities, then confirm the Matrix.")
            if record_type != "ir_dwv" and not getattr(projection, "point_profile_fingerprint", None):
                raise ValueError(f"In Matrix Editor, check the {test_name} point IDs in Test points, then confirm the Matrix.")
            if (projection.status not in {"ready", "complete", "partial_compatible"}
                    or not projection.preview_fingerprint or not projection.sections):
                errors = " ".join(_record_guidance(item) for item in diagnostics
                    if getattr(item, "level", getattr(item, "severity", "info")) in {"error", "blocker", "blocked", "review_required"})
                raise ValueError(errors or "Review explicit test points and sample quantities before generation.")
            label = "IR&DWV" if record_type == "ir_dwv" else record_type.upper()
            return (record.official_folder_path / "Test results" / f"{record.dl_number} {label} Record.xlsx",
                    self.files.fingerprint({"projection": projection.preview_fingerprint, "layout": "record-v1"}), warnings)
        if key == "application_form":
            options = _application_options(application_review)
            context = self.application.prepare_staging(project_id, path_guard=self.files.require_safe, **options)
            warnings = self.application.unconfirmed_input_warnings(project_id)
            return context["target"], self.files.fingerprint(context), warnings
        raise ValueError("Unsupported project file.")

    def _matrix(self, project_id):
        matrix = self.confirmed.get_active_by_project(project_id)
        if matrix is None:
            raise ValueError("Open Matrix Editor, check the test steps and confirm the Matrix.")
        return matrix

    def generate(self, project_id, key, stage_dir: Path, target_name: str, *, application_review=None,
                 expected_source_token=None) -> Path | StagedApplicationForm:
        """Use the assigned operation stage; never publish or register here."""
        workspace = self.workspace(project_id)
        self.files.require_safe(stage_dir)
        stage_parent = Path(workspace["stage_parent"])
        if (not stage_dir.is_absolute() or not stage_dir.is_relative_to(stage_parent)
                or stage_dir == stage_parent or not self.files.is_dir(stage_dir) or not self.files.is_empty(stage_dir)):
            raise ValueError("Generation requires an empty owned operation staging directory.")
        test_record_input = self.input_context.test_record_input(project_id) if key == "test_record" else None
        contact_projection = (
            self.llcr.preview(project_id, key.removesuffix("_record"))
            if key in {"llcr_record", "cr_record"} else None
        )
        item = self.source(
            project_id, key, raise_on_field_issue=True, application_review=application_review,
            test_record_input=test_record_input, contact_projection=contact_projection,
        )
        if item.status != "ready" or item.target is None:
            raise ValueError(item.message)
        if expected_source_token is not None and item.source_token != expected_source_token:
            raise ValueError("File sources changed before staging. Review the current record evidence and generate again.")
        if target_name != item.target.name or Path(target_name).name != target_name:
            raise ValueError("Staged filename does not match the reviewed target.")
        if key == "application_form":
            context = self.application.prepare_staging(project_id, path_guard=self.files.require_safe,
                                                       **_application_options(application_review))
            options = {"review_approval": application_review} if application_review is not None else {}
            result = self.application.generate_staged(context,
                stage_dir=stage_dir, target_name=target_name, path_guard=self.files.require_safe, **options)
        elif key in {"llcr_record", "cr_record", "ir_dwv_record"}:
            record_type = key.removesuffix("_record")
            projection = contact_projection if contact_projection is not None else (
                self.ir if record_type == "ir_dwv" else self.llcr
            ).preview(project_id, record_type)
            if record_type == "ir_dwv":
                result = self.ir.write(output_path=stage_dir / target_name, projection=projection)
            else:
                result = self.llcr_writer.write(output_path=stage_dir / target_name, projection=projection)
        else:
            approval = {"test_record_input": test_record_input} if test_record_input is not None else {}
            result = self.staging.generate(project_id=project_id, key=key, target_name=target_name,
                basic_information=self._basic(project_id) if key != "test_status" else None,
                confirmed_fee=self._fee(project_id) if key == "fee_form" else None, stage_dir=stage_dir, **approval)
        path = Path(result)
        self.files.require_safe(path)
        if path.parent != stage_dir or not self.files.is_file(path):
            raise ValueError("Generator returned a file outside its operation staging directory.")
        return result

    def registration(self, project_id, key, *, application_review=None):
        """Freeze lineage before publication, independent of later source availability."""
        item = self.source(project_id, key, raise_on_field_issue=True, application_review=application_review)
        if item.status != "ready" or not item.source_token:
            raise ValueError(item.message)
        summary = self.outputs.get_status_summary(project_id)
        return {"draft_id": getattr(summary, "active_draft_id", None), "output_kind": item.output_kind,
                "source_context_signature": f"project-file-generation:{key}:{item.source_token}",
                "adapter_token": item.source_token}

    def validate_application_review(self, project_id, review):
        proposal = self.application.review_working_request(project_id, **_application_options(review))
        if proposal.get("candidates") or proposal.get("can_rebuild"):
            raise ValueError(proposal["message"])
        fields, unmet = selected_fields(proposal, review)
        return bool(fields or proposal["can_create"]), bool(unmet)

    def register(self, state, item, effect):
        """Commit a published output exactly once using its frozen lineage."""
        target = Path(item["target"])
        self.files.require_safe(target)
        if (str(target) != effect["target"] or not self.files.is_file(target)
                or self.files.hash(target) != effect["sha"] or self.files.identity(target) != effect["identity"]):
            raise ValueError("Published output changed before registration.")
        frozen = item["registration"]
        if frozen["output_kind"] != item["output_kind"] or not frozen["source_context_signature"]:
            raise ValueError("Frozen output registration is invalid.")
        size = self.files.size(target)
        command = RegisterProjectOutputCommand(project_id=state["project_id"],
            output_kind=ProjectOutputKind(frozen["output_kind"]),
            status=_registered_status(item), source=ProjectOutputSource.SYSTEM_GENERATED,
            output_path=str(target), draft_id=frozen.get("draft_id"),
            output_sha256=effect["sha"], output_size_bytes=size,
            source_context_signature=frozen["source_context_signature"])
        previous_id = self.registered_output_id(state, item, effect)
        if previous_id is not None:
            self.commit()
            return previous_id
        record = self.outputs.register_output(command)
        if self.files.hash(target) != effect["sha"] or self.files.identity(target) != effect["identity"]:
            raise ValueError("Published output changed during registration.")
        self.commit()
        return str(record.output_record_id)

    def registered_output_id(self, state, item, effect):
        """Recognize a committed publication across the database/journal boundary."""
        frozen = item["registration"]
        for record in self.outputs.list_records(state["project_id"]):
            if (record.output_kind == ProjectOutputKind(frozen["output_kind"])
                    and record.status == _registered_status(item) and record.source == ProjectOutputSource.SYSTEM_GENERATED
                    and record.output_path == effect["target"] and record.output_sha256 == effect["sha"]
                    and record.draft_id == frozen.get("draft_id")
                    and record.output_size_bytes == self.files.size(Path(effect["target"]))
                    and record.source_context_signature == frozen["source_context_signature"]):
                return str(record.output_record_id)
        return None

    def _basic(self, project_id):
        basic = self.basic.get_latest_confirmed(project_id)
        if basic is None:
            raise ValueError("Confirm Basic Information before generating this file.")
        return basic

    def _fee(self, project_id):
        if self.fees is None:
            raise ValueError("Open Fee Evaluation and confirm the fee for the current Matrix.")
        result = self.fees.get_latest(project_id)
        fee = getattr(result, "latest_confirmed_fee", None)
        if getattr(result, "status", None) != "current" or fee is None:
            raise ValueError("Open Fee Evaluation and confirm the fee for the current Matrix.")
        return fee


def _registered_status(item):
    if item.get("application_review") and item.get("application_backfill", {}).get("needs_review"):
        return ProjectOutputStatus.STALE
    return ProjectOutputStatus.CURRENT


def _application_options(review):
    if review is None:
        return {}
    return {"candidate": review.get("candidate"), "rebuild": review.get("rebuild", False)}


def _has_relevant_steps(matrix, record_type):
    if not hasattr(matrix, "rows") or not hasattr(matrix, "step_quantities"):
        return True
    rows = {row.confirmed_row_id: row for row in matrix.rows}
    groups = {group.confirmed_group_id for group in matrix.groups}
    for quantity in matrix.step_quantities:
        row = rows.get(quantity.confirmed_row_id)
        if row is None or quantity.confirmed_group_id not in groups:
            continue
        if record_type == "ir_dwv":
            if electrical_test_kind(row.test_item):
                return True
        elif matrix_record_type(row, quantity) == record_type:
            return True
    return False


def _template_context(template, files):
    files.require_safe(template)
    if not files.is_file(template):
        raise ValueError(f"Restore the configured template “{template.name}” in the “{template.parent.name}” folder, then choose Refresh files.")
    return {"path": str(template), "sha256": files.hash(template), "identity": files.identity(template)}


def _record_guidance(diagnostic):
    if getattr(diagnostic, "code", "") == "missing_measurement_pairs":
        return "In Matrix Editor, open Test points, enter the two points for each IR/DWV measurement pair, then confirm the Matrix."
    return diagnostic.message


def _basic_context(basic):
    return {"version": basic.version, "signature": basic.source_signature_hash, "values": basic.values}


def _safe_name(value):
    return "".join(ch if ch.isalnum() or ch in {"-", " "} else " " for ch in value).strip(" .")


def _matrix_context(matrix):
    return {"confirmed_matrix_id": matrix.version.confirmed_matrix_id,
            "confirmed_revision": matrix.version.confirmed_revision}
