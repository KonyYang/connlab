"""Concrete short-session execution for the dedicated Project Folder operation."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import os

from backend.api import dependencies as deps
from backend.api.project_folder_preflight import package_preflight
from backend.application.ir_dwv_template_discovery import is_ir_dwv_template_name
from backend.application.test_record_template_resource import discover_test_record_template
from backend.application.project_folder_generation_service import (
    ProjectFolderGenerationService,
    basic_information_generation_blocker,
)
from backend.application.project_folder_generation_outcome import (
    ProjectFolderOutputUnavailable, record_output_issue,
)
from backend.application.project_folder_required_forms_service import GenerateRequiredFormsCommand, RequiredFormsGenerateTarget
from backend.application.project_output_record_service import ENGINEER_MANAGED_OUTPUT_KINDS, RegisterProjectOutputCommand
from backend.application.project_lifecycle_write_guard import LifecycleWriteOperation
from backend.domain import ExternalResourceType, ProjectOutputKind, ProjectOutputSource, ProjectOutputStatus
from backend.infrastructure.files.generation_journal import GenerationJournal, fingerprint
from backend.infrastructure.files.recoverable_output_publisher import RecoverableOutputPublisher, file_hash, file_identity, require_safe_output_path
from backend.infrastructure.files.recoverable_workspace_publisher import RecoverableWorkspacePublisher, tree_hash
from backend.infrastructure.files.project_folder_required_forms_gateway import RecoverableContactRecordPublisher
from backend.infrastructure.files.report_revision_archive_receipt import require_report_revision_archive_clear
from backend.infrastructure.office.llcr_cr_specialized_record_workbook_gateway import LlcrCrSpecializedRecordWorkbookGateway
from uuid import uuid4


PROJECT_SCHEDULE_GENERATION_BLOCKER = (
    "Confirmed Matrix plan dates are incomplete or historical Project Schedule dates "
    "have not been migrated. Open Matrix Editor, review the plan dates, and click "
    "Confirm Matrix before generating Project Folder outputs."
)


class ProjectFolderGenerationRunner:
    def __init__(self, sessions, settings):
        self.sessions, self.settings = sessions, settings
        self.journal = GenerationJournal(settings.data_dir / "project_folder_generation")
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="project-folder")

    def service(self):
        return ProjectFolderGenerationService(
            self.journal, self.context, self.run_step, self.pool.submit,
            self.preview_context, self.preview, self.finalize, self._prepare_start,
            recovery_context=self.context, recovery_preview=self.preview,
        )

    def _prepare_start(self, project_id, strategy, preview):
        if strategy != "backup_and_recreate":
            return
        old_paths = preview.get("workspace_preview", {}).get("conflict_paths") or []
        if len(old_paths) != 1:
            return
        with self.sessions() as session:
            deps.get_official_folder_relocation_service(
                session, self.settings,
            ).abandon_unmoved_for_rebuild(project_id, Path(old_paths[0]))

    def finalize(self, state):
        def verify_context():
            if self.context(state["project_id"], state) != state["context"]:
                raise ValueError("Generation inputs changed before final cleanup.")

        verify_context()
        with self.sessions() as session:
            workspace = deps.ProjectOfficialWorkspaceRepository(session).get_by_project(state["project_id"])
            if workspace is not None:
                RecoverableContactRecordPublisher(
                    self.journal, state, workspace.local_workspace_path, verify_context,
                ).verify_completed()
        RecoverableWorkspacePublisher(self.journal, state, verify_context=verify_context).finalize()

    def context(self, project_id, recovery=None):
        require_report_revision_archive_clear(self.settings.data_dir, project_id)
        from backend.application.project_file_generation_guard import require_project_file_generation_clear
        from backend.infrastructure.files.project_file_generation_journal import ProjectFileGenerationJournal
        require_project_file_generation_clear(ProjectFileGenerationJournal(self.settings.data_dir / "project_file_generation"), project_id)
        basic = GenerationJournal(self.settings.data_dir / "basic_project_workspace").read(project_id)
        if basic and basic["status"] != "completed":
            raise ValueError("Basic project folder creation is unfinished. Resume it before generating files.")
        with self.sessions() as session:
            deps.get_project_lifecycle_write_guard(session).require_write_allowed(project_id, LifecycleWriteOperation.REQUIRED_FORMS_GENERATE)
            assets = deps.FileAssetRepository(session).list_by_project(project_id)
            original = (deps.ApplicationFormRepository(session).current_original(project_id)
                        if recovery and recovery.get("input_context_version", 1) < 3 else None)
            if original:
                assets = [asset for asset in assets if asset.asset_id != original.source_asset_id
                          and asset.asset_type.value != "application_form"
                          and (asset.source_role or "").casefold() != "selected_application_form"]
            resources = deps.ExternalResourceRepository(session).list_all()
            try:
                fee_template = deps.resolve_fee_evaluation_template_path(deps.ExternalResourceRepository(session))
            except ValueError:
                # Missing/ambiguous templates remain a Required Forms business blocker, not a folder-creation blocker.
                fee_template = None
            matrix = deps.ConfirmedMatrixAuthorityRepository(session).get_active_by_project(project_id)
            schedule = deps.get_project_schedule_output_reader(session).get_latest_confirmed(project_id)
            managed_types = {
                ExternalResourceType.PROJECT_FOLDER_TEMPLATE,
                ExternalResourceType.PROJECT_OUTPUT_ROOT,
                ExternalResourceType.OFFICIAL_PUBLIC_DRIVE_ROOT,
            }
            relevant_resources = [item for item in resources if item.resource_type in managed_types]
            template_files = [
                (str(item.path), self._template_context(item.path, fee_template))
                for item in relevant_resources if item.active and item.resource_type is ExternalResourceType.PROJECT_FOLDER_TEMPLATE
            ]
            inputs = {
                "project": deps.ProjectRepository(session).get(project_id),
                "assets": assets,
                "source_files": [
                    (str(asset.path), file_hash(Path(asset.path))) for asset in assets
                ] + ([("application_original", original.form_id, original.revision, original.sha256,
                       original.output_name, original.source_asset_id)] if original else []),
                "forms": deps.ApplicationFormRepository(session).list_by_project(project_id),
                "ltrs": deps.LtrRecordRepository(session).list_by_project(project_id),
                "matrix": matrix,
                "schedule": schedule,
                "basic": deps.ProjectBasicInformationSnapshotReader(deps.ProjectBasicInformationRepository(session)).get_latest_confirmed(project_id),
                "fee": (deps.get_confirmed_fee_version_service(session).get_latest(project_id)
                        if matrix is not None else deps.ConfirmedFeeAuthorityRepository(session).get_latest_by_project(project_id)),
                "resources": relevant_resources, "templates": template_files,
                # Keep the digest shape of journals created without an external override.
                "test_record_template": ("None", None),
            }
            current = fingerprint(inputs)
            if (recovery and recovery.get("input_context_version", 1) == 1
                    and recovery["status"] != "completed" and current != recovery["context"]
                    and self._matches_old_template_inputs(recovery, inputs, resources, fee_template)):
                return recovery["context"]
            return current

    def _matches_old_template_inputs(self, state, inputs, resources, fee_template):
        # Old approvals hashed unused single-file registrations alongside the managed tree.
        # Reproduce that digest only for a verified equivalent set of effective sources.
        singles = {ExternalResourceType.APPLICATION_FORM_TEMPLATE, ExternalResourceType.IR_DWV_RECORD_TEMPLATE}
        old_resources = [item for item in resources if item.resource_type in singles or item in inputs["resources"]]
        managed = dict(inputs["templates"])
        folder = next((Path(path) for path in managed), None)
        approved_ir = (state.get("contact_record_targets") or {}).get("ir_dwv") or {}
        uses_ir = state.get("preview_context_version") == 4 and approved_ir.get("action") in {"generate", "archive_generate"}
        old_templates = []
        try:
            for item in old_resources:
                if not item.active:
                    continue
                path = item.path
                if item.resource_type in singles:
                    if item.resource_type is ExternalResourceType.IR_DWV_RECORD_TEMPLATE and uses_ir:
                        # The former resolver already used managed discovery for these registrations.
                        if path.parent != folder or not is_ir_dwv_template_name(path):
                            return False
                    require_safe_output_path(path)
                    old_templates.append((str(path), self._template_context(path, fee_template)))
                elif item.resource_type is ExternalResourceType.PROJECT_FOLDER_TEMPLATE:
                    old_templates.append((str(path), managed[str(path)]))
            previous = {**inputs, "resources": old_resources, "templates": old_templates}
            if fingerprint(previous) == state["context"]:
                return True
            if folder is not None:
                # An old explicit Word path is equivalent only when it is today's discovered file.
                word = discover_test_record_template(folder)
                previous["test_record_template"] = (str(word), file_hash(word))
                return fingerprint(previous) == state["context"]
        except (OSError, ValueError):
            # Inaccessible old files cannot prove an old approval. New operations never read them.
            pass
        return False

    @staticmethod
    def _template_context(path, fee_template):
        if not path.is_dir():
            return file_hash(path)
        values = []
        for item in sorted(path.rglob("*")):
            if item.is_symlink():
                raise ValueError("Template contains a symbolic link; review it before generation.")
            if item == fee_template and item.suffix.lower() == ".xls":
                # Preserve the existing controlled-form revision/path/size policy for Excel OLE metadata churn.
                value = deps._fee_form_template_context(item)
            else:
                value = file_hash(item) if item.is_file() else "directory"
            values.append((str(item.relative_to(path)), value))
        return fingerprint(values)

    def preview_context(self, project_id, intent="create"):
        return self.preview(project_id, intent)["expected_context"]

    def preview_context_matches(self, project_id, expected_context, intent="create", *, allow_legacy=False, allow_contact=False, recovery=None):
        preview = self.preview(project_id, intent, recovery)
        if preview["expected_context"] == expected_context:
            return True
        if allow_contact and preview.get("contact_expected_context") == expected_context:
            return True
        if recovery and expected_context in preview.get("legacy_contact_layout_contexts", ()):
            return True
        return allow_legacy and expected_context in {
            preview.get("legacy_expected_context"),
            preview.get("previous_expected_context"),
        }

    def preview(self, project_id, intent="create", recovery_state=None):
        if intent not in {"create", "backup_rebuild", "update_in_place"}:
            raise ValueError("Unsupported project folder preview intent.")
        require_report_revision_archive_clear(self.settings.data_dir, project_id)
        rebuilding = intent == "backup_rebuild"
        from backend.api.routes_official_project_workspace import _preview_response
        with self.sessions() as session:
            workspace_service = deps.get_official_project_workspace_service(session, self.settings)
            preview = (workspace_service.preview_for_rebuild(project_id)
                       if rebuilding else workspace_service.preview(project_id))
            # First-use directory initialization must outlive this short read session.
            # No business output has been generated at this point.
            session.commit()
            basic_information = deps.get_project_basic_information_service(session).get(project_id)
            basic_information_blocker = basic_information_generation_blocker(
                status=basic_information.status,
                missing_required_labels=basic_information.missing_required_labels,
            )
            confirmed_matrix = deps.ConfirmedMatrixAuthorityRepository(session).get_active_by_project(project_id)
            schedule_blocker = None
            if basic_information_blocker is None and confirmed_matrix is not None:
                confirmed_schedule = deps.get_project_schedule_output_reader(session).get_latest_confirmed(project_id)
                if confirmed_schedule is None:
                    schedule_blocker = PROJECT_SCHEDULE_GENERATION_BLOCKER
            start_blockers = list(
                dict.fromkeys(
                    [
                        *(
                            preview.blockers
                            if preview.status == "blocked"
                            else tuple()
                        ),
                        *(
                            blocker
                            for blocker in (
                                basic_information_blocker,
                                schedule_blocker,
                            )
                            if blocker is not None
                        ),
                    ]
                )
            )
            paths = (
                preview.conflict_paths
                or ((preview.official_folder_path,) if preview.official_folder_path else ())
                if rebuilding
                else ()
            )
            current_context = self.context(project_id, recovery_state)
            saved_operation = self.journal.read(project_id)
            recovery = None
            if saved_operation and saved_operation["status"] != "completed":
                inputs_match = saved_operation["context"] == current_context
                if not inputs_match and recovery_state is None and saved_operation.get("input_context_version", 1) == 1:
                    inputs_match = self.context(project_id, saved_operation) == saved_operation["context"]
                recovery = {
                    "operation_id": saved_operation["operation_id"],
                    "inputs_match": inputs_match,
                    "rebuild_pending": saved_operation.get("strategy") in {"backup_and_recreate", "overwrite_rebuild"}
                        and "workspace" not in saved_operation["completed_steps"],
                }
            try:
                target_facts = (
                    [(str(path), file_identity(path)) for path in paths]
                    if rebuilding
                    else None
                )
            except OSError:
                # Keep file readiness visible, but never authorize a write with
                # an incomplete target fingerprint. Start rechecks this blocker.
                target_facts = None
                start_blockers.append("Cannot verify the existing folder identity. Check folder access before generation.")
            workspace_preview = _preview_response(preview).model_dump()
            file_preflight = package_preflight(
                project_id, preview, session, self.settings, rebuilding=rebuilding
            )
            contact_record_targets = file_preflight.pop("contact_record_targets", {})
            token_payload = {
                "context": current_context,
                "preview": preview,
                "targets": target_facts,
                "manifest": file_hash(preview.manifest_path) if preview.manifest_path else None,
                # Diagnostic text is not a new publication approval. Keep v4 tokens
                # recoverable for journals created before per-output reporting.
                "contact_record_targets": {
                    kind: {key: value for key, value in item.items()
                           if key not in {"message", "safety_blocker"}}
                    for kind, item in contact_record_targets.items()
                },
            }
            legacy_payload = {key: value for key, value in token_payload.items()
                              if key != "contact_record_targets"}
            legacy_token = fingerprint(legacy_payload)
            previous_token = fingerprint({**legacy_payload, "intent": intent})
            # v3 reviewed LLCR/CR only. Its token must remain recoverable without
            # adding an electrical target to the persisted publication approval.
            contact_token = fingerprint({**token_payload, "intent": intent,
                "contact_record_targets": {kind: item for kind, item in token_payload["contact_record_targets"].items()
                                           if kind in {"llcr", "cr"}}})
            if (rebuilding and saved_operation is not None
                    and saved_operation["status"] != "completed"
                    and saved_operation.get("preview_context_version") is None):
                # Only a historical unfinished journal may demand its original
                # content-bound token. New archive approvals never read old files.
                try:
                    old_preview = workspace_service.preview(project_id)
                    old_paths = (old_preview.conflict_paths or
                                 ((old_preview.official_folder_path,) if old_preview.official_folder_path else ()))
                    legacy_token = fingerprint({
                        **legacy_payload,
                        "preview": old_preview,
                        "targets": [(str(path), tree_hash(path)) for path in old_paths],
                    })
                except (OSError, ValueError):
                    legacy_token = None
            token = fingerprint({**token_payload, "intent": intent})
            if rebuilding and len(preview.conflict_paths) == 1:
                archived_source = preview.conflict_paths[0]
                archived_root = archived_source.resolve()

                def source_will_be_archived(source_path):
                    path = Path(source_path)
                    return (path.is_relative_to(archived_source)
                            or path.resolve().is_relative_to(archived_root))

                registered_source_inside = any(
                    source_will_be_archived(asset.path)
                    for asset in deps.FileAssetRepository(session).list_by_project(project_id)
                )
                material_preview = deps.get_project_request_material_collection_service(session).preview(
                    project_id, planned_workspace=preview, rebuilding=True,
                )
                material_source_inside = any(
                    item.source_path is not None
                    and source_will_be_archived(item.source_path)
                    for item in material_preview.items
                )
                if registered_source_inside or material_source_inside:
                    detail = (
                        "A registered or selected source is inside the folder being archived. "
                        "Provide an independent source before rebuilding."
                    )
                    start_blockers.append(detail)
                    file_preflight["package_ready"] = False
                    if material_source_inside:
                        for item in file_preflight["items"]:
                            if item["key"] == "materials":
                                item.update(status="blocked", action="blocked", message=detail)
            file_blockers = [
                f"{item['label']}: {item['message']}"
                for item in file_preflight["items"] if item.get("safety_blocker")
            ]
            review_conflicts = [
                f"{item['label']}: {item['message']}"
                for item in file_preflight["items"] if item["status"] == "conflict"
            ]
            start_blockers.extend(file_blockers)
            # Generation inputs can be missing while a separate, identity-only
            # Link existing folder action remains valid for this workspace.
            if start_blockers and preview.status != "adoptable":
                workspace_preview["status"] = "blocked"
                workspace_preview["blockers"] = list(
                    dict.fromkeys(
                        [*workspace_preview["blockers"], *start_blockers]
                    )
                )
            return {
                "expected_context": token,
                "legacy_expected_context": legacy_token,
                "previous_expected_context": previous_token,
                "contact_expected_context": contact_token,
                "legacy_contact_layout_contexts": self._legacy_contact_layout_contexts(token_payload, intent, recovery_state),
                "recovery": recovery,
                "start_blockers": start_blockers,
                "review_conflicts": review_conflicts,
                "workspace_preview": {
                    **workspace_preview,
                    "generation_context": token,
                    "file_preflight": file_preflight,
                },
                "contact_record_targets": contact_record_targets,
            }

    @staticmethod
    def _legacy_contact_layout_contexts(token_payload, intent, recovery):
        """Allow only the unchanged folder approval to finish across the input form change."""
        if not recovery or recovery.get("preview_context_version") not in {3, 4}:
            return ()
        approved = recovery.get("contact_record_targets") or {}
        current = token_payload["contact_record_targets"]
        compatible = dict(current)
        for kind in ("llcr", "cr"):
            old, candidate = approved.get(kind), current.get(kind)
            if not old or old.get("plan_only") or not candidate:
                continue
            frozen = {key: value for key, value in old.items()
                      if key not in {"message", "safety_blocker", "plan_only"}}
            current_identity = {key: value for key, value in candidate.items() if key != "plan_only"}
            if {**frozen, "preview_fingerprint": candidate["preview_fingerprint"]} == current_identity:
                compatible[kind] = frozen
        if recovery["preview_context_version"] == 3:
            compatible = {kind: item for kind, item in compatible.items() if kind in {"llcr", "cr"}}
        return (fingerprint({**token_payload, "intent": intent, "contact_record_targets": compatible}),)

    def run_step(self, state, name):
        project_id = state["project_id"]
        with self.sessions() as session:
            try:
                deps.get_project_lifecycle_write_guard(session).require_write_allowed(project_id, LifecycleWriteOperation.REQUIRED_FORMS_GENERATE)
                def verify_context():
                    if self.context(project_id, state) != state["context"]:
                        raise ValueError("Generation inputs changed before publication. No further target was written.")
                    if name != "workspace":
                        if workspace_record is None:
                            raise ValueError("A registered project folder is required before generating files.")
                        RecoverableWorkspacePublisher(self.journal, state).verify_directories(workspace_record)
                        for relative in ("E-mail", "Submitted Material", "Photos", "Test results", "Test results/Final Examination"):
                            require_safe_output_path(workspace_record.official_folder_path / relative)
                workspace_record = deps.ProjectOfficialWorkspaceRepository(session).get_by_project(project_id)
                if name != "workspace":
                    verify_context()
                publication_root = (workspace_record.local_workspace_path / ".connlab" / "generation" / state["operation_id"]
                                    if workspace_record is not None and name != "workspace" else None)
                publisher = RecoverableOutputPublisher(self.journal, state, name, verify_context, publication_root)
                contact_publisher = (
                    RecoverableContactRecordPublisher(
                        self.journal, state, workspace_record.local_workspace_path, verify_context,
                    ) if workspace_record is not None and name != "workspace" else None
                )
                publisher.verify_completed_files()
                if contact_publisher is not None:
                    contact_publisher.verify_completed()
                outputs = deps.get_project_output_record_service(session)
                publisher.recover_files(lambda payload: self._register_once(outputs, payload))
                if contact_publisher is not None:
                    contact_publisher.recover(lambda payload: self._register_once(outputs, payload))
                if name == "workspace":
                    def verify_initial_preview():
                        intent = (
                            "backup_rebuild"
                            if state.get("strategy") in {
                                "backup_and_recreate",
                                "continue_existing",
                                "overwrite_rebuild",
                            }
                            else "update_in_place" if state.get("strategy") == "update_in_place"
                            else "create"
                        )
                        if not self.preview_context_matches(
                            project_id,
                            state["preview_context"],
                            intent,
                            allow_legacy=state.get("preview_context_version") in {None, 2},
                            allow_contact=state.get("preview_context_version") == 3,
                            recovery=state,
                        ):
                            raise ValueError("Workspace preview or target changed. Refresh and review before generating.")
                    workspace = RecoverableWorkspacePublisher(self.journal, state, verify_context, verify_initial_preview)
                    if "workspace" in state["effects"]:
                        workspace.recover(deps.ProjectOfficialWorkspaceRepository(session))
                    else:
                        verify_initial_preview()
                        deps.get_official_project_workspace_service(session, self.settings).create(
                            project_id,
                            None if state["strategy"] == "update_in_place" else state["strategy"],
                            recovery=workspace,
                        )
                elif name == "materials":
                    latest = deps.ProjectRequestMaterialCollectionRepository(session).latest_by_project(project_id)
                    if latest is None or latest.collection_id != state["operation_id"]:
                        materials = deps.get_project_request_material_collection_service(session)
                        preview = materials.preview(project_id, allow_missing_sources=True)
                        if preview.status == "conflict":
                            raise ValueError("Request material targets changed. Review conflicts before continuing.")
                        if preview.status == "blocked":
                            verify_context()
                            record_output_issue(state, "materials", "Request materials",
                                "; ".join(preview.blockers) or "Some request material targets need review.")
                            self.journal.save(state)
                            session.commit()
                            return
                        result = materials.collect(project_id, recovery=publisher, collection_id=state["operation_id"],
                                                   allow_missing_sources=True)
                        # A missing optional request email is a retained warning, not a failed copy.
                        # Check concrete placement outcomes rather than the warning-bearing "partial" label.
                        if (result.blockers or result.missing_source_paths or result.conflict_paths or result.skipped_paths
                                or any(item.action != "already_present" for item in result.items)):
                            verify_context()
                            for item in result.items:
                                if item.action != "already_present":
                                    record_output_issue(state, "materials", item.source_path.name, item.message)
                            if result.blockers and not any(item.action != "already_present" for item in result.items):
                                record_output_issue(state, "materials", "Request materials", "; ".join(result.blockers))
                elif name == "check":
                    result = deps.get_official_project_folder_check_service(session).preview(project_id)
                    # Required-form files are expected to be absent at this stage; its own preview owns readiness.
                elif name == "application_form":
                    # recover_files already revalidated and registered this exact publication.
                    # A partial result remains reviewable and must not be generated again on resume.
                    effect = state["effects"].get("application_form:application_form", {})
                    published = effect.get("record") or {}
                    if published.get("status") == ProjectOutputStatus.STALE.value and published.get("note"):
                        record_output_issue(state, name, "Application Form", published["note"])
                    else:
                        application = deps.get_project_application_form_write_back_service(session, self.settings)
                        try:
                            result = application.write_back(project_id, recovery=publisher)
                            if result.status == "needs_review":
                                record_output_issue(state, name, "Application Form", " ".join(result.warnings))
                        except ProjectFolderOutputUnavailable as exc:
                            verify_context()
                            record_output_issue(state, exc.key, exc.label, exc.reason)
                elif name == "llcr_cr_records":
                    self._generate_contact_records(
                        state, session, workspace_record, outputs, contact_publisher,
                    )
                else:
                    # Generated Office inputs are reproducible; they do not need the
                    # durable journal's deep project-hash path. Keep operation isolation
                    # while preserving all existing journal/recovery locations.
                    operation_settings = replace(
                        self.settings,
                        data_dir=self.settings.data_dir / "stage" / state["operation_id"],
                    )
                    service = deps._build_project_folder_required_forms_service(
                        session, operation_settings,
                    )
                    preview = service.preview(project_id, inspect_ordinary_targets=True)
                    selected = next((item for item in preview.items if item.key == name), None)
                    if selected is None:
                        raise ValueError("Required form target needs review before generation.")
                    if selected.safety_blocker:
                        raise ValueError(selected.message)
                    if selected.action == "conflict" and selected.output_kind not in ENGINEER_MANAGED_OUTPUT_KINDS:
                        raise ValueError(selected.message)
                    if selected.status in {"blocked", "conflict"}:
                        verify_context()
                        record_output_issue(state, name, selected.label, selected.message)
                    elif selected.action != "skip":
                        command = GenerateRequiredFormsCommand(
                            project_id=project_id,
                            expected_official_project_folder_path=preview.official_project_folder_path,
                            expected_confirmed_matrix_id=preview.confirmed_matrix_id,
                            expected_confirmed_revision=preview.confirmed_revision,
                            expected_confirmed_fee_id=preview.confirmed_fee_id,
                            expected_confirmed_fee_revision=preview.confirmed_fee_revision,
                            expected_confirmed_fee_pricing_draft_edit_id=preview.confirmed_fee_pricing_draft_edit_id,
                            expected_confirmed_basic_information_version=preview.confirmed_basic_information_version,
                            expected_confirmed_basic_information_source_signature_hash=preview.confirmed_basic_information_source_signature_hash,
                            expected_customer_feedback_template_path=preview.customer_feedback_template_path,
                            expected_targets=(RequiredFormsGenerateTarget(
                                name, selected.target_path,
                                source_context_signature=selected.source_context_signature if name == "test_record" else None,
                            ),),
                        )
                        try:
                            self._require_result(service.generate(command, recovery=publisher))
                        except ProjectFolderOutputUnavailable as exc:
                            verify_context()
                            record_output_issue(state, exc.key, exc.label, exc.reason)
                # Any publication/registration gap is reconciled before committing this step.
                publisher.recover_files(lambda payload: self._register_once(outputs, payload))
                if contact_publisher is not None:
                    contact_publisher.recover(lambda payload: self._register_once(outputs, payload))
                session.commit()
                self.journal.save(state)
            except BaseException:
                session.rollback()
                raise

    def _generate_contact_records(self, state, session, workspace, outputs, publisher):
        """Publish only the reviewed, Matrix-confirmed blank forms at chain end."""
        if publisher is None or workspace is None:
            raise ValueError("Project folder must be ready before contact record generation.")
        approved = state.get("contact_record_targets")
        if approved is None:
            # A journal begun by an older release never approved a newly added step.
            state.setdefault("warnings", []).append(
                "LLCR/CR forms were not generated by this older operation; review a new preview."
            )
            self.journal.save(state)
            return
        kinds = ("llcr", "cr", "ir_dwv") if state.get("preview_context_version") == 4 else ("llcr", "cr")
        for kind in kinds:
            item = approved.get(kind)
            if item is None:
                continue
            if item["action"] in {"skip", "blocked"} and not item.get("safety_blocker"):
                warning = item.get("warning") or item.get("message") or f"{kind.upper()} blank form was not generated."
                reason = item.get("message") or warning
                record_output_issue(state, f"{kind}_record",
                                    f"{'IR&DWV' if kind == 'ir_dwv' else kind.upper()} blank record", reason)
                if warning not in state.setdefault("warnings", []):
                    state["warnings"].append(warning)
                    self.journal.save(state)
                continue
            if item["action"] not in {"generate", "archive_generate"}:
                raise ValueError("Contact record target was not approved for generation.")
            effect = state["effects"].get(f"llcr_cr_records:{kind}")
            if effect is not None:
                if effect.get("retired"):
                    record_output_issue(state, f"{kind}_record", f"{kind.upper()} blank record",
                                        "The earlier candidate was retained. Review and generate a new blank form.")
                continue  # recover() already reconciled publication and registration.
            generation = (deps.get_matrix_editor_ir_dwv_record_generation_service(session, self.settings)
                          if kind == "ir_dwv" else None)
            projection = (generation.preview(state["project_id"]) if generation else
                          deps.get_llcr_cr_record_workbook_preview_service(session, self.settings).preview(state["project_id"], kind))
            if projection.status != "ready" or projection.preview_fingerprint != item["preview_fingerprint"]:
                if kind in {"llcr", "cr"} and not item.get("plan_only"):
                    record_output_issue(state, f"{kind}_record", f"{kind.upper()} blank record",
                                        "The earlier form approval expired. Review and generate a new blank form.")
                    self.journal.save(state)
                    continue
                raise ValueError("Confirmed Matrix record sources changed. Review the blank forms again.")
            target = Path(item["target"])
            if target.parent != workspace.official_folder_path / "Test results":
                raise ValueError("Contact record target does not belong to the official Test results folder.")
            stage_root = self.settings.data_dir / "stage" / state["operation_id"]
            stage_root.mkdir(parents=True, exist_ok=True)
            source = stage_root / f"{kind}-{uuid4().hex}.xlsx"
            if os.path.lexists(source):
                raise ValueError("Contact record stage path unexpectedly exists.")
            writer = generation or LlcrCrSpecializedRecordWorkbookGateway()
            try:
                writer.write(output_path=source, projection=projection)
            except Exception as exc:
                # This writer owns only its unique staging file. Once publish starts,
                # every error instead remains subject to the durable recovery rules.
                publisher.verify_context()
                publisher.verify_completed()
                record_output_issue(state, f"{kind}_record",
                                    f"{'IR&DWV' if kind == 'ir_dwv' else kind.upper()} blank record", str(exc))
                self.journal.save(state)
                continue
            source_parent_identity = file_identity(stage_root)
            source_identity = file_identity(source)
            source_sha = file_hash(source)
            source_size = source.stat().st_size
            try:
                if generation:
                    current = generation.preview(state["project_id"])
                    if current.status != "ready" or current.preview_fingerprint != projection.preview_fingerprint:
                        raise ValueError("IR/DWV sources changed during generation. Review the blank form again.")
                elif kind in {"llcr", "cr"}:
                    current = deps.get_llcr_cr_record_workbook_preview_service(session, self.settings).preview(
                        state["project_id"], kind,
                    )
                    if current.status != "ready" or current.preview_fingerprint != item["preview_fingerprint"]:
                        raise ValueError(f"{kind.upper()} record inputs changed during generation. Review the contact form again.")
                publisher.publish(kind, source, target, item["prior"])
            finally:
                # Only the freshly generated, unchanged source belongs to this runner.
                if (file_identity(stage_root) == source_parent_identity
                        and os.path.lexists(source) and not source.is_symlink()
                        and source.is_file() and file_identity(source) == source_identity
                        and file_hash(source) == source_sha and source.stat().st_size == source_size):
                    source.unlink()
        publisher.recover(lambda payload: self._register_once(outputs, payload))
        # A resumed contact step may now finish a source that failed earlier.
        # Only clear its issue after publication and registration both reconcile.
        recovered_keys = {f"{effect['record_type']}_record" for effect in state["effects"].values()
                          if effect.get("type") == "contact_record" and effect.get("step") == "llcr_cr_records"
                          and not effect.get("retired")}
        state["issues"] = [issue for issue in state.get("issues", ()) if issue["key"] not in recovered_keys]

    @staticmethod
    def _register_once(outputs, payload):
        data = dict(payload)
        data["output_kind"] = ProjectOutputKind(data["output_kind"])
        data["source"] = ProjectOutputSource(data["source"])
        data["status"] = ProjectOutputStatus(data["status"])
        command = RegisterProjectOutputCommand(**data)
        for record in outputs.list_records(command.project_id):
            if all(getattr(record, key) == getattr(command, key) for key in (
                "output_kind", "output_path", "source", "status", "draft_id", "output_sha256", "output_size_bytes", "source_context_signature")):
                return record
        return outputs.register_output(command)

    @staticmethod
    def _require_result(result):
        if result.status in {"blocked", "conflict", "partial"}:
            blockers = getattr(result, "blockers", ())
            raise ValueError("; ".join(blockers) if blockers else "Project folder generation needs review before continuing.")
