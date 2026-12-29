"""Independent file generation in a trusted, already-created project workspace."""

from contextlib import contextmanager, nullcontext
from pathlib import Path
import logging
from hashlib import sha256
import json
from uuid import uuid4
from threading import Lock

from backend.application.project_application_form_write_back_service import (
    ProjectApplicationFormFieldsError, confirmed_lab_fields_from_receipt,
)
from backend.application.project_file_generation_types import FILE_DEFINITIONS, ProjectFileTargetLockedError, StagedApplicationForm
from backend.application.project_output_record_service import ENGINEER_MANAGED_OUTPUT_KINDS


from backend.shared.office_trace import environment, event, phase, snapshot, trace_scope


logger = logging.getLogger(__name__)
_REPLACEMENT_ACTIONS = {"replace_with_backup", "overwrite"}
_ACTIONS = {"skip", "generate_missing", *_REPLACEMENT_ACTIONS}
_PLAN_FORMS = {"test_record", "llcr_record", "cr_record"}


class _ReviewedApplicationInputsChanged(ValueError):
    """The frozen selection can no longer authorize installation."""


class _ReviewedFormInputsChanged(ValueError):
    """The reviewed form inputs can no longer authorize installation."""


def _requires_application_review(component):
    return bool(getattr(getattr(component, "application", None), "requires_working_request_review", False))


@contextmanager
def _trace_form_item(state, item):
    if item["key"] != "application_form":
        yield
        return
    reviewed_id = (item.get("application_review") or {}).get("review_operation_id")
    with trace_scope(channel="application_form", operation_id=state["operation_id"], preview_id=reviewed_id):
        event("generation", status="started", action=item["action"], **environment())
        try:
            yield
        except Exception as exc:
            event("generation", status="failed", failure=exc)
            raise
        else:
            event("generation", status=item["status"], outcome=item.get("outcome"))


def fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class ProjectFileGenerationService:
    def __init__(self, *, journal, shared, components, submit, check_other_writes, files):
        self.journal, self.shared = journal, shared
        self.components, self.submit = components, submit
        self.check_other_writes = check_other_writes
        self.files, self.owner = files, uuid4().hex
        self._inflight, self._inflight_lock = {}, Lock()

    @contextmanager
    def _components(self):
        value = self.components()
        with value if hasattr(value, "__enter__") else nullcontext(value) as component:
            yield component

    def _preview(self, project_id, component):
        blockers, workspace, items = [], None, []
        try:
            workspace = component.workspace(project_id)
            self.check_other_writes(project_id)
        except (ValueError, OSError, LookupError) as exc:
            blockers.append(str(exc))
        for key, label, _kind in FILE_DEFINITIONS:
            item = {"key": key, "label": label, "target_path": None, "status": "blocked",
                    "default_action": "skip", "source_token": None, "message": "Create or review the project folder first.", "warnings": []}
            if key == "application_form" and _requires_application_review(component):
                item["application_review_required"] = True
            if workspace:
                try:
                    source = component.source(project_id, key)
                    item["target_path"] = self._display_path(source.target, workspace)
                    facts = self.files.facts(source.target)
                    status = "exists" if facts and source.status != "not_applicable" else source.status
                    item.update(status=status,
                        default_action="skip" if facts or source.status == "not_applicable"
                        or item.get("application_review_required") else "generate_missing",
                        source_token=self._review_token(source, facts), message=source.message,
                        warnings=list(source.warnings))
                    if source.application_issues:
                        item["application_issues"] = list(source.application_issues)
                except (ValueError, OSError, LookupError) as exc:
                    item["message"] = str(exc)
            items.append(item)
        backup_available = False
        if workspace:
            try:
                backup_available = self.files.history_with_backups(workspace) is not None
            except (ValueError, OSError):
                logger.warning("Project file backups are unavailable for project=%s", project_id, exc_info=True)
        state = self.journal.read(project_id)
        return {"project_id": project_id, "workspace_token": workspace["token"] if workspace else None,
                "status": "blocked" if blockers else "ready", "items": items, "backup_available": backup_available,
                "blockers": blockers, "warnings": [], "operation": self._view(state) if state else None}

    def preview(self, project_id):
        with self._components() as component:
            return self._preview(project_id, component)

    def backup_location(self, project_id, operation_id=None):
        with self._components() as component:
            workspace = component.workspace(project_id)
        history = self.files.history_with_backups(workspace)
        if history is None:
            raise ValueError("No project file backups are available.")
        if operation_id is None:
            return history, None
        state = self.journal.read(project_id)
        if not state or state["operation_id"] != operation_id:
            state = self.journal.read_archived(project_id, operation_id)
        if not state or state["workspace_token"] != workspace["token"]:
            return history, None
        selected = self.files.operation_backup_directory(state)
        return history, selected if selected is not None and selected.parent == history else None

    def start(self, project_id, request):
        request_id = request.get("request_id")
        if not isinstance(request_id, str) or not request_id.strip() or len(request_id) > 100:
            raise ValueError("A bounded request identity is required.")
        choices = request.get("items", [])
        keys = [item.get("key") for item in choices]
        if not choices or len(keys) != len(set(keys)) or not set(keys) <= {key for key, _, _ in FILE_DEFINITIONS}:
            raise ValueError("Choose each supported file at most once.")
        if any(item.get("action") not in _ACTIONS for item in choices):
            raise ValueError("Unsupported file generation action.")
        if any(item["action"] == "overwrite" and item["key"] != "application_form" for item in choices):
            raise ValueError("Overwrite is available only for the Application Form.")
        signature = fingerprint({"workspace_token": request.get("workspace_token"),
                                 "items": sorted(choices, key=lambda item: item["key"])})
        with self.shared.lock(project_id):
            prior = self.journal.find_request(project_id, request_id)
            if prior:
                if prior["request_signature"] != signature:
                    raise ValueError("This request identity was already used for different file choices.")
                return self._response(prior)
            self.check_other_writes(project_id)
            current = self.journal.read(project_id)
            if current and current["status"] != "completed":
                raise ValueError("Resume the unfinished file operation first.")
            with self._components() as component:
                workspace = component.workspace(project_id)
                if workspace["token"] != request.get("workspace_token"):
                    raise ValueError("Project folder identity changed. Refresh the file preview.")
                items = []
                for choice in choices:
                    if (choice["key"] == "application_form" and choice["action"] != "skip"
                            and _requires_application_review(component)):
                        items.append(self._reviewed_application(project_id, component, choice))
                        continue
                    source = component.source(project_id, choice["key"])
                    facts = None if choice["action"] == "skip" else self.files.facts(source.target)
                    review_token = self._review_token(source, facts)
                    if choice["action"] != "skip" and choice.get("source_token") != review_token:
                        raise ValueError(f"{source.label} sources or target changed. Refresh the preview.")
                    if choice["action"] == "generate_missing" and facts:
                        raise ValueError("An existing target requires an explicit replacement choice.")
                    if choice["action"] in _REPLACEMENT_ACTIONS:
                        if not review_token or source.status != "ready":
                            raise ValueError(f"{source.label} is not ready for replacement. {source.message}")
                        if not facts:
                            raise ValueError("The reviewed replacement target disappeared. Refresh the preview.")
                    # Preserve the request signature for old clients and recovery. Every new replacement
                    # keeps the previous file, including a legacy Application Form "overwrite" request.
                    action = "replace_with_backup" if choice["action"] == "overwrite" else choice["action"]
                    items.append({"key": source.key, "label": source.label, "target": str(source.target) if source.target else None,
                        "output_kind": source.output_kind, "source_token": source.source_token,
                        "review_token": choice.get("source_token"), "prior": facts,
                        "action": action, "status": "pending", "message": source.message,
                        "warnings": list(source.warnings), "outcome": None, "output_record_id": None})
                targets = [item["target"].casefold() for item in items if item["target"] and item["action"] != "skip"]
                if len(targets) != len(set(targets)):
                    raise ValueError("Two selected files share a publication target. Review their selected sources before generating.")
            state = self.journal.create(project_id, request_id, signature, workspace["token"], items,
                                        workspace=workspace, owner=self.owner)
        self._enqueue(project_id, state["operation_id"])
        return self.read(project_id, state["operation_id"])

    def _reviewed_application(self, project_id, component, choice):
        approval = choice.get("application_review")
        item = {
            "key": "application_form", "label": "Application Form", "output_kind": "section2_write_back",
            "action": choice["action"], "target": None, "source_token": None, "prior": None,
            "review_token": None, "status": "needs_input", "message": None, "warnings": [],
            "outcome": None, "output_record_id": None,
        }
        if not approval:
            item["message"] = "Review Application Form differences before updating this file."
            return item
        try:
            source = component.source(project_id, "application_form", application_review=approval)
            if source.status != "ready" or not source.target or not source.source_token:
                raise ValueError(source.message)
            facts = self.files.facts(source.target)
            has_changes, unmet = component.validate_application_review(project_id, approval)
            item.update(target=str(source.target), source_token=source.source_token, prior=facts,
                        review_token=approval["token"], application_review=approval, warnings=list(source.warnings))
            if not has_changes:
                item.update(status="needs_input" if unmet else "skipped", message=(
                    "No changes were selected. Some required Application Form fields still need review."
                    if unmet else "No Application Form updates were selected."
                ))
                return item
            if bool(facts) != (choice["action"] in _REPLACEMENT_ACTIONS):
                raise ValueError("The Application Form destination changed. Review the file again.")
            item.update(status="pending", action="replace_with_backup" if facts else "generate_missing",
                        message="Ready to apply the selected Application Form changes.")
        except (ValueError, OSError, LookupError) as exc:
            item["message"] = str(exc)
        return item

    def read(self, project_id, operation_id):
        current = self.journal.read(project_id)
        state = current if current and current["operation_id"] == operation_id else self.journal.read_archived(project_id, operation_id)
        if state is None:
            raise LookupError("File generation operation not found.")
        return self._view(state)

    def resume(self, project_id, operation_id):
        with self.shared.lock(project_id):
            state = self.journal.read(project_id)
            if not state or state["operation_id"] != operation_id:
                raise ValueError("Only the current file operation may be resumed.")
            if state["status"] == "completed":
                return self._response(state)
            self.check_other_writes(project_id)
            state.update(status="queued", message=None, owner=self.owner)
            self.journal.save(state)
        self._enqueue(project_id, operation_id)
        return self.read(project_id, operation_id)

    def run(self, project_id, operation_id):
        try:
            with self.shared.lock(project_id):
                state = self.journal.read(project_id)
                if not state or state["operation_id"] != operation_id or state["status"] == "completed":
                    return
                self.check_other_writes(project_id)
                state["status"] = "running"
                self.journal.save(state)
                try:
                    # Resolve every frozen filesystem/registration effect before any
                    # current document source is consulted after process loss.
                    for item in state["items"]:
                        if item["key"] in state["effects"] and item["status"] not in {"completed", "failed"}:
                            with _trace_form_item(state, item):
                                self._attempt_recovery(state, item)
                    for item in state["items"]:
                        if item["status"] in {"completed", "skipped", "failed", "needs_input"}:
                            continue
                        if item["key"] in state["effects"]:
                            continue
                        if item["action"] == "skip":
                            item.update(status="skipped", message="File generation skipped.")
                            self.journal.save(state)
                            continue
                        if item.get("stage"):
                            self._recover_incomplete_stage(state, item)
                            continue
                        with _trace_form_item(state, item):
                            self._generate(state, item)
                    pending = any(item["status"] not in {"completed", "skipped", "failed", "needs_input"} for item in state["items"])
                    state.update(status="interrupted" if pending else "completed", outcome=None if pending else
                        "partial" if any(item["status"] in {"failed", "needs_input"} or
                                         item.get("application_backfill", {}).get("needs_review")
                                         for item in state["items"]) else "complete",
                        message="Some files need recovery; other independent files completed." if pending else None)
                    self.journal.save(state)
                except Exception as exc:
                    logger.exception("Project file generation interrupted project=%s operation=%s", project_id, operation_id)
                    state.update(status="interrupted", message=str(exc))
                    self.journal.save(state)
        except Exception:
            logger.exception("Could not acquire/read file generation operation project=%s operation=%s", project_id, operation_id)

    def _verify_workspace(self, state):
        with self._components() as component:
            workspace = component.workspace(state["project_id"])
        if workspace["token"] != state["workspace_token"]:
            raise ValueError("Project folder identity changed; retain generation files for recovery.")

    def _generate(self, state, item):
        project_id, key = state["project_id"], item["key"]
        options = ({"application_review": item["application_review"]} if item.get("application_review") else {})
        self._verify_workspace(state)
        try:
            with self._components() as component:
                source = component.source(project_id, key, **options)
                if source.status != "ready" or not source.source_token:
                    item.update(status="needs_input", message=source.message)
                    if source.application_issues:
                        item["application_issues"] = list(source.application_issues)
                    self.journal.save(state)
                    return
                if source.source_token != item["source_token"]:
                    raise ValueError("File sources changed. Preview a new operation after this batch completes.")
                if self.files.facts(source.target) != item["prior"]:
                    raise ValueError("The reviewed target changed before generation.")
                if item["output_kind"] not in ENGINEER_MANAGED_OUTPUT_KINDS:
                    item["registration"] = component.registration(project_id, key, **options)
                    if item["registration"]["adapter_token"] != source.source_token:
                        raise ValueError("File sources changed while freezing output registration.")
        except ProjectApplicationFormFieldsError as exc:
            item.update(status="needs_input", message=str(exc), application_issues=list(exc.issues))
            self.journal.save(state)
            return
        except (ValueError, LookupError, OSError) as exc:
            item.update(status="failed", message=str(exc))
            self.journal.save(state)
            return
        target = Path(item["target"])
        stage = self.files.prepare_stage(self.journal, state, item)
        if key == "application_form":
            event("prepare_stage", stage=stage, target=snapshot(target))
        try:
            with self._components() as component:
                approval = {"expected_source_token": item["source_token"]} if key in _PLAN_FORMS else {}
                output = component.generate(project_id, key, stage, target.name, **approval, **options)
                generated = Path(output)
                item["warnings"] = list(dict.fromkeys((*item["warnings"], *getattr(output, "warnings", ()))))
        except Exception as exc:
            if key == "application_form":
                event("form_generation", status="failed", failure=exc, publication="blocked")
            self.files.verify_stage(item)
            item.update(status="failed", message=str(exc))
            if isinstance(exc, ProjectApplicationFormFieldsError):
                item["application_issues"] = list(exc.issues)
                if exc.details is not None:
                    item["application_details"] = exc.details
            self.journal.save(state)
            return
        item["unverified_generated_path"] = str(generated)
        self.journal.save(state)
        self.files.verify_generated(item, generated)
        item.pop("unverified_generated_path")
        with self._components() as component:
            current_source = component.source(project_id, key, **options)
        if current_source.source_token != item["source_token"]:
            item.update(status="failed", message="File sources changed during generation; staged output retained.")
            if current_source.application_issues:
                item["application_issues"] = list(current_source.application_issues)
            self.journal.save(state)
            return
        self._verify_workspace(state)
        try:
            effect = self.files.prepare(self.journal, state, item, generated)
            if isinstance(output, StagedApplicationForm):
                with phase("stage_verify", verified_sha256=output.verified_sha256, stage_sha256=effect["sha"]):
                    if effect["sha"] != output.verified_sha256:
                        raise ValueError("The staged Application Form differs from the verified Word file. The project file was kept.")
                item["verified_package_sha256"] = output.verified_sha256
                effect["confirmed_lab_fields"] = output.confirmed_lab_fields
                if output.selected_fields is not None:
                    effect["selected_fields"] = output.selected_fields
                    effect["business_token"] = output.business_token
                item["application_backfill"] = output.summary
                item["application_details"] = output.details
                if output.issues:
                    item["application_issues"] = list(output.issues)
        except (ValueError, OSError) as exc:
            item.update(status="failed", message=str(exc))
            self.journal.save(state)
            return
        state["effects"][key] = effect
        self.journal.save(state)
        self._attempt_recovery(state, item)

    def _attempt_recovery(self, state, item):
        effect = state["effects"][item["key"]]
        try:
            self._recover(state, item)
        except Exception as exc:
            # A failed final journal flush does not undo a durable restoration or
            # registration. Preserve that terminal state for the outer retry.
            if item["status"] in {"completed", "failed"}:
                raise
            form_effect = "confirmed_lab_fields" in effect
            cancelling_record = effect.get("record_form_cancel_pending")
            if not (isinstance(exc, ProjectFileTargetLockedError)
                    or (form_effect or cancelling_record) and isinstance(exc, (ValueError, OSError))
                    or form_effect and item.get("application_review") and item["status"] == "published"):
                raise
            message = str(exc)
            if effect.get("application_verification") == "rollback_pending":
                message = f"Application Form verification failed. Recovery is pending: {exc}"
            if effect.get("application_cancel_pending"):
                message = f"The earlier Application Form review expired. Recovery is pending: {exc}"
            if cancelling_record:
                message = f"The earlier record form review expired. Recovery is pending: {exc}"
            if item["key"] == "application_form":
                event("recovery_pending", status="failed", failure=exc, publication=effect["phase"])
            else:
                logger.warning("Project file recovery pending operation=%s error=%s",
                               state["operation_id"], type(exc).__name__)
            awaiting_check = "confirmed_lab_fields" in effect and effect.get("application_verification") != "passed"
            status = "published" if effect["phase"] == "published" and not awaiting_check else "generating"
            item.update(status=status, message=message)
            self.journal.save(state)

    def _recover(self, state, item):
        effect = state["effects"][item["key"]]
        verify_workspace = lambda: self._verify_workspace(state)
        if effect.get("record_form_cancel_pending"):
            self._cancel_expired_record(state, item, effect, verify_workspace)
            return
        if effect.get("application_cancel_pending"):
            self._cancel_expired_application(state, item, effect, verify_workspace)
            return
        if (item["key"] == "application_form" and "confirmed_lab_fields" not in effect
                and ("application_backfill" in item or Path(effect["target"]).suffix.lower() == ".docx")):
            # Older receipts froze the display rows only. Never substitute current
            # live data for confirmation values from an interrupted operation.
            rows = item.get("application_details", {}).get("section2", [])
            effect["confirmed_lab_fields"] = confirmed_lab_fields_from_receipt(rows)
            effect["legacy_application_verification"] = True
            if effect["confirmed_lab_fields"] is None and effect["phase"] == "ready":
                item.pop("application_details", None)
                item.pop("application_backfill", None)
                item.update(status="failed", message="The earlier operation has no confirmed Section 2 values. Generate a new Application Form.")
                self.journal.save(state)
                return
            self.journal.save(state)
        if effect.get("application_verification") == "rollback_pending":
            self._rollback_form(state, item, effect, verify_workspace)
            return
        if effect.get("application_cleanup") != "pending":
            if "confirmed_lab_fields" in effect:
                with phase("publish", verified_sha256=effect["sha"]):
                    event("before_publish", stage=snapshot(effect["stage"]), target=snapshot(effect["target"]))
                    try:
                        self._publish_application_effect(state, item, effect, verify_workspace)
                    except _ReviewedApplicationInputsChanged:
                        effect["application_cancel_pending"] = True
                        self.journal.save(state)
                        self._cancel_expired_application(state, item, effect, verify_workspace)
                        return
                    event("after_publish", target=snapshot(effect["target"]),
                          backup=snapshot(effect["backup"]) if effect["backup"] else None)
            elif item["key"] in _PLAN_FORMS:
                try:
                    self._publish_record_effect(state, item, effect, verify_workspace)
                except _ReviewedFormInputsChanged:
                    effect["record_form_cancel_pending"] = True
                    self.journal.save(state)
                    self._cancel_expired_record(state, item, effect, verify_workspace)
                    return
            else:
                self.files.publish(self.journal, state, effect, verify_workspace)
        if "confirmed_lab_fields" in effect and effect.get("application_verification") != "passed":
            if not self._verify_published_form(state, item, effect):
                if effect.get("application_verification") == "rollback_pending":
                    self._rollback_form(state, item, effect, verify_workspace)
                return
        if effect.get("application_cleanup") != "pending":
            item["status"] = "published"
            self.journal.save(state)
            if item.get("registration"):
                with self._components() as component:
                    item["output_record_id"] = component.register(state, item, effect)
            if item["key"] == "application_form":
                if effect.get("overwrite_original"):
                    prior_operations = self.journal.completed_operations(state["project_id"])
                    effect["overwrite_aliases"] = self.files.find_overwrite_aliases(state, effect, prior_operations)
                # Registration has committed. Save cleanup intent before removing any owned links.
                effect["application_cleanup"] = "pending"
                self.journal.save(state)
        if effect.get("application_cleanup") == "pending":
            if not item.get("output_record_id"):
                raise ValueError("Cannot clean Application Form staging without a registered replacement.")
            with phase("cleanup", resource="publication"):
                self.files.complete_application_publication(self.journal, state, effect, verify_workspace)
            effect["application_cleanup"] = "complete"
        message = "File generated and registered." if item.get("registration") else "File generated."
        if item.get("application_backfill", {}).get("needs_review"):
            message = "Application Form saved with items to review."
        item.update(status="completed", outcome="replaced" if effect["backup"] else "generated", message=message)
        self.journal.save(state)

    def _publish_record_effect(self, state, item, effect, verify_workspace):
        def require_reviewed_sources():
            with self._components() as component:
                current = component.source(state["project_id"], item["key"])
            if current.status != "ready" or current.source_token != item["source_token"]:
                raise _ReviewedFormInputsChanged("Record form inputs changed before publication.")

        installed = {"sha": effect["sha"], "identity": effect["identity"]}
        # Reconcile an already installed exact artifact. Only a new write needs current plan approval.
        if effect["phase"] == "published" or self.files.facts(Path(effect["target"])) == installed:
            self.files.publish(self.journal, state, effect, verify_workspace)
        else:
            require_reviewed_sources()
            self.files.publish(self.journal, state, effect, verify_workspace, before_install=require_reviewed_sources)

    def _cancel_expired_record(self, state, item, effect, verify_workspace):
        restored = self.files.cancel_uninstalled_record(self.journal, state, item["key"], effect, verify_workspace)
        effect["record_form_cancel_pending"] = False
        message = "Record form inputs changed before publication. Review the current form and generate again."
        if restored:
            message += " The previous file was restored."
        item.update(status="failed", outcome=None, message=message)
        self.journal.save(state)

    def _publish_application_effect(self, state, item, effect, verify_workspace):
        options = {}
        if item.get("application_review") and effect["phase"] != "published":
            facts = self.files.facts(Path(effect["target"]))
            installed = {"sha": effect["sha"], "identity": effect["identity"]}
            if facts != installed:
                self._require_approved_application_inputs(state, item, effect, facts)
                options["before_install"] = lambda: self._require_approved_application_inputs(
                    state, item, effect, self.files.facts(Path(effect["target"])),
                )
        self.files.publish(self.journal, state, effect, verify_workspace, **options)

    def _require_approved_application_inputs(self, state, item, effect, facts):
        prior = {"sha": effect["prior"], "identity": effect["prior_identity"]}
        with self._components() as component:
            if not effect["prior"] or effect["phase"] == "ready" or facts == prior:
                current = component.source(state["project_id"], item["key"], application_review=item["application_review"])
                if current.source_token == item["source_token"]:
                    return
            elif effect.get("business_token"):
                try:
                    current = component.application.publication_business_token(state["project_id"], effect["prior"])
                except (ValueError, LookupError):
                    current = None
                if current == effect["business_token"]:
                    return
        raise _ReviewedApplicationInputsChanged("The Application Form or project inputs changed before publication.")

    def _cancel_expired_application(self, state, item, effect, verify_workspace):
        restored = self.files.cancel_uninstalled_application(self.journal, state, effect, verify_workspace)
        effect["application_cancel_pending"] = False
        message = "The Application Form or project inputs changed before publication. Review again."
        if restored:
            message += " The previous Application Form was restored."
        item.update(status="failed", outcome=None, message=message)
        self.journal.save(state)

    def _verify_published_form(self, state, item, effect):
        target = Path(effect["target"])
        try:
            with phase("published_verify", verified_sha256=effect["sha"]):
                if effect["confirmed_lab_fields"] is None:
                    raise ProjectApplicationFormFieldsError("The earlier operation has no confirmed Section 2 values.", [])
                with self._components() as component:
                    if "selected_fields" in effect:
                        rows = component.application.verify_published_selected_fields(target, effect["selected_fields"])
                    else:
                        rows = component.application.verify_published_lab_fields(target, effect["confirmed_lab_fields"])
                if self.files.facts(target) != {"sha": effect["sha"], "identity": effect["identity"]}:
                    raise ValueError("The published Application Form changed during Section 2 verification. Retain it for review.")
        except ProjectApplicationFormFieldsError as exc:
            registered = item.get("output_record_id")
            if effect.get("legacy_application_verification") and not registered:
                # An older binary could commit registration before journal.save.
                # Never restore an unregistered version over a committed output.
                with self._components() as component:
                    registered = component.registered_output_id(state, item, effect)
            item.pop("application_backfill", None)
            effect["verification_error"] = str(exc)
            item.update(application_issues=list(exc.issues), message=str(exc), application_details={
                "section2": [], **(exc.details or {}), "verification_source": "submitted_material",
            })
            if registered:
                item.update(status="failed", output_record_id=registered,
                            message=f"{exc} The previous operation already registered the file. Review the retained files.")
                effect["application_verification"] = "failed_after_registration"
            else:
                effect["application_verification"] = "rollback_pending"
            event("publication_rejected", artifact=snapshot(target), recovery=effect["application_verification"])
            self.journal.save(state)
            return False
        item["application_details"].update(section2=rows, verification_source="submitted_material")
        # Persist proof before database registration. On recovery publish/register
        # both recheck this same target identity and SHA before reusing the proof.
        effect["application_verification"] = "passed"
        event("published_result", artifact=snapshot(target), verified_sha256=effect["sha"])
        self.journal.save(state)
        return True

    def _rollback_form(self, state, item, effect, verify_workspace):
        with phase("rollback", restore_previous=bool(effect["backup"])):
            self.files.rollback_application_publication(self.journal, state, effect, verify_workspace)
            event("after_rollback", artifact=snapshot(effect["target"]), restored=bool(effect["backup"]))
        effect["application_verification"] = "rolled_back"
        reason = effect.get("verification_error", "Section 2 verification failed.")
        action = "The previous Application Form was restored." if effect["backup"] else "The new Application Form was removed."
        message = f"{reason} {action}"
        item.update(status="failed", outcome=None, message=message)
        self.journal.save(state)

    def _recover_incomplete_stage(self, state, item):
        if item.get("unverified_generated_path"):
            raise ValueError("An unverified generator output needs manual review; retain all files.")
        self.files.verify_incomplete_stage(item)
        item.update(status="failed", message="Generation was interrupted before publication; retained staging was not regenerated.")
        self.journal.save(state)

    @staticmethod
    def _review_token(source, facts):
        return fingerprint({"source": source.source_token, "target": str(source.target), "existing": facts}) if source.source_token else None

    @staticmethod
    def _display_path(target, workspace):
        if target is None:
            return None
        path = Path(target)
        try:
            return path.relative_to(workspace["official"]).as_posix()
        except ValueError:
            return path.name

    def _response(self, state):
        workspace = state.get("workspace", {})
        items = []
        for item in state["items"]:
            effect = state["effects"].get(item["key"], {})
            backup = None if effect.get("overwrite_original") else effect.get("backup")
            items.append({key: item.get(key) for key in ("key", "label", "status", "action", "message", "warnings", "outcome", "output_record_id")})
            items[-1].update(target_path=self._display_path(item.get("target"), workspace),
                backup_path=Path(backup).relative_to(workspace["local"]).as_posix() if backup else None)
            if item.get("application_issues"):
                items[-1]["application_issues"] = item["application_issues"]
            if "application_details" in item and (item["status"] == "completed" or (
                (item["status"] == "failed" or effect.get("application_verification") == "rollback_pending")
                and "updated" not in item["application_details"]
            )):
                items[-1]["application_details"] = item["application_details"]
            if item["status"] == "completed" and "application_backfill" in item:
                items[-1]["application_backfill"] = item["application_backfill"]
        summary = {name: 0 for name in ("generated", "replaced", "skipped", "needs_input", "failed")}
        for item in items:
            bucket = item.get("outcome") or item["status"]
            if bucket in summary:
                summary[bucket] += 1
        return {"project_id": state["project_id"], "operation_id": state["operation_id"],
                "status": state["status"], "outcome": state["outcome"], "items": items,
                "message": state["message"], "warnings": state.get("warnings", []),
                "backup_available": self.files.operation_backup_directory(state) is not None,
                "can_resume": state["status"] in {"queued", "running", "interrupted"}, "summary": summary}

    def _view(self, state):
        response = self._response(state)
        with self._inflight_lock:
            locally_dispatched = self._inflight.get(state["operation_id"], 0) > 0
        if state["status"] == "running" or (state["status"] == "queued" and
                (state.get("owner") != self.owner or not locally_dispatched)):
            try:
                with self.shared.lock(state["project_id"]):
                    response.update(status="interrupted", can_resume=True,
                        message="Generation was interrupted. Resume to verify retained files.")
            except ValueError:
                pass
        return response

    def _enqueue(self, project_id, operation_id):
        with self._inflight_lock:
            self._inflight[operation_id] = self._inflight.get(operation_id, 0) + 1
        def execute():
            try:
                self.run(project_id, operation_id)
            finally:
                self._release_dispatch(operation_id)
        try:
            self.submit(execute)
        except Exception:
            self._release_dispatch(operation_id)
            logger.exception("File generation dispatch failed project=%s operation=%s", project_id, operation_id)

    def _release_dispatch(self, operation_id):
        with self._inflight_lock:
            count = self._inflight[operation_id] - 1
            if count:
                self._inflight[operation_id] = count
            else:
                self._inflight.pop(operation_id)
