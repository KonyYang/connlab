"""Request-material preview and collection service for Project Folder preparation."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from tempfile import TemporaryDirectory
from pathlib import Path
from typing import Sequence
from uuid import uuid4

from backend.application.official_project_workspace_service import OfficialWorkspaceRecord
from backend.application.project_application_form_target_selection import selected_application_assets
from backend.application.project_application_form_write_back_support import APPLICATION_FORM_OUTPUT_MODE
from backend.application.project_request_material_collection_helpers import (
    application_form_authority_priority,
    canonical_path,
    candidate_from_asset,
    dedupe_target_names,
    is_application_form,
    is_request_email,
    preview_status,
    role_priority,
    safe_material_filename,
    same_content,
    target,
)
from backend.application.project_request_material_collection_types import (
    FileAssetRepositoryPort,
    MISSING_APPLICATION_SOURCE,
    OfficialWorkspaceRepositoryPort,
    PlannedTarget,
    ProjectRepositoryPort,
    ProjectRequestMaterialCollectionConflictError,
    ProjectRequestMaterialCollectionCopyFailureError,
    ProjectRequestMaterialCollectionError,
    ProjectRequestMaterialCollectionItemRecord,
    ProjectRequestMaterialCollectionNotFoundError,
    ProjectRequestMaterialCollectionRecord,
    RequestMaterialCollectResult,
    RequestMaterialCollectionRepositoryPort,
    RequestMaterialCopyGatewayPort,
    RequestMaterialPreview,
    RequestMaterialPreviewItem,
    SourceCandidate,
)
from backend.domain import (
    FileAsset,
    FileAssetType,
    ProjectOutputKind,
    ProjectOutputRecord,
    ProjectOutputSource,
    ProjectOutputStatus,
)

_ARCHIVE_DIFFERENCE = ": existing file differs; retained without replacement."
_BATCH_FORM_CONTEXT = "project-file-generation:application_form:"


def _archive_asset_filename(asset: FileAsset) -> str:
    return safe_material_filename(asset.original_name or asset.path.name, asset.asset_id)


def _current_system_backfill(record: ProjectOutputRecord) -> bool:
    return (record.status is ProjectOutputStatus.CURRENT
            and record.source is ProjectOutputSource.SYSTEM_GENERATED
            and bool(record.output_sha256 and record.source_context_signature))


def _standalone_form_source(record: ProjectOutputRecord, form_id: str, source_sha: str) -> bool:
    signature = record.source_context_signature or ""
    prefix = f"application-form:{form_id}@source:{source_sha}|"
    return (signature.startswith(prefix)
            and (signature.endswith(f"|{APPLICATION_FORM_OUTPUT_MODE}")
                 or ("|retained-original:v2|verified-lab:v1|" in signature
                     and f"|{APPLICATION_FORM_OUTPUT_MODE}|schedule:" in signature)))


def _verified_archive_backfill(
    records: list[ProjectOutputRecord], form_id: str, source_sha: str, target_sha: str,
    workspace: OfficialWorkspaceRecord, target: Path, file_receipts,
) -> bool:
    if not records:
        return False
    records.sort(key=lambda record: (record.created_at, record.output_record_id), reverse=True)
    current = records[0]
    if not _current_system_backfill(current) or current.output_sha256 != target_sha:
        return False
    if _standalone_form_source(current, form_id, source_sha):
        return True
    if not (current.source_context_signature or "").startswith(_BATCH_FORM_CONTEXT):
        return False

    batch_records = {record.output_record_id: record for record in records
                     if _current_system_backfill(record)
                     and (record.source_context_signature or "").startswith(_BATCH_FORM_CONTEXT)}
    previous_hashes = {}
    for receipt in file_receipts(workspace.project_id):
        recorded_workspace = receipt["workspace"]
        if (receipt["status"] != "completed" or receipt["project_id"] != workspace.project_id
                or recorded_workspace.get("official") != str(workspace.official_folder_path)
                or recorded_workspace.get("local") != str(workspace.local_workspace_path)):
            continue
        item = next((entry for entry in receipt["items"] if entry["key"] == "application_form"), {})
        record_id = item.get("output_record_id")
        record = batch_records.get(record_id) if isinstance(record_id, str) else None
        effect = receipt["effects"].get("application_form", {})
        registration = item.get("registration")
        if (record is None or item.get("status") != "completed" or item.get("outcome") not in {"generated", "replaced"}
                or item.get("output_kind") != ProjectOutputKind.SECTION2_WRITE_BACK.value
                or item.get("target") != str(target) or not isinstance(registration, dict)
                or registration.get("source_context_signature") != record.source_context_signature
                or effect.get("phase") != "published" or effect.get("target") != str(target)
                or effect.get("sha") != record.output_sha256):
            continue
        prior = effect.get("prior")
        if not isinstance(prior, str) or len(prior) != 64 or any(char not in "0123456789abcdef" for char in prior):
            continue
        if record_id in previous_hashes and previous_hashes[record_id] != prior:
            return False
        previous_hashes[record_id] = prior

    # A later backfill may update a previous form. Walk older recorded output hashes
    # in order until the verified lineage reaches the selected original.
    expected = target_sha
    for record in records:
        if record.output_sha256 != expected:
            continue
        if not _current_system_backfill(record):
            return False
        if _standalone_form_source(record, form_id, source_sha):
            return True
        prior = previous_hashes.get(record.output_record_id)
        if prior is None:
            return False
        if prior == source_sha:
            return True
        expected = prior
    return False



class ProjectRequestMaterialCollectionService:
    """Preview and collect request material into the local Project Folder."""

    def __init__(
        self,
        *,
        project_repository: ProjectRepositoryPort,
        workspace_repository: OfficialWorkspaceRepositoryPort,
        file_asset_repository: FileAssetRepositoryPort,
        collection_repository: RequestMaterialCollectionRepositoryPort,
        copy_gateway: RequestMaterialCopyGatewayPort,
        original_reader=None,
    ) -> None:
        """Create the service with application-layer ports."""
        self._projects = project_repository
        self._workspaces = workspace_repository
        self._assets = file_asset_repository
        self._collections = collection_repository
        self._copy_gateway = copy_gateway
        self._originals = original_reader

    def _original(self, project_id):
        return self._originals.current_original(project_id) if self._originals else None

    def _archive_assets(self, project_id):
        """Give one retained request precedence over every legacy attachment alias."""
        assets = self._assets.list_by_project(project_id)
        original = self._original(project_id)
        if not original:
            return assets
        selected = next((a for a in assets if a.asset_id == original.source_asset_id), None)
        if selected is None:
            # An explicit DOCX upload may have no external FileAsset. This logical
            # path is used only for collection identity, never opened as a file.
            selected = FileAsset(original.source_asset_id or original.form_id, project_id,
                                 FileAssetType.APPLICATION_FORM,
                                 Path("Application originals") / original.form_id / original.output_name,
                                 original_name=original.output_name, source_role="selected_application_form")
        selected = replace(selected, asset_type=FileAssetType.APPLICATION_FORM,
                           original_name=original.output_name, source_role="selected_application_form")
        return [selected, *(a for a in assets if a.asset_type != FileAssetType.APPLICATION_FORM
                            and (a.source_role or "").casefold() != "selected_application_form"
                            and canonical_path(a.path) != canonical_path(selected.path))]

    def _candidate(self, asset, key):
        if asset.asset_type == FileAssetType.APPLICATION_FORM or asset.source_role == "selected_application_form":
            original = self._original(asset.project_id)
            if original is not None:
                valid = ((original.source_asset_id or original.form_id) == asset.asset_id and original.project_id == asset.project_id
                         and sha256(original.data).hexdigest() == original.sha256)
                return SourceCandidate(asset=asset, dedupe_key=key, role=asset.source_role, name=original.output_name,
                    path=asset.path, source_exists=valid, size_bytes=len(original.data), sha256=original.sha256)
        return candidate_from_asset(asset, key)

    @contextmanager
    def _archive_sources(self, project_id, items):
        """Materialize retained DOCX bytes only for an explicitly requested file copy."""
        original = self._original(project_id)
        selected = [item for item in items if original and item.source_asset_id == (original.source_asset_id or original.form_id)]
        if not selected:
            yield items
            return
        if sha256(original.data).hexdigest() != original.sha256 or any(i.sha256 != original.sha256 for i in selected):
            raise ProjectRequestMaterialCollectionConflictError("The imported Application Form changed. Refresh the preview.")
        with TemporaryDirectory(prefix="connlab-original-") as directory:
            source = Path(directory) / "original.docx"
            source.write_bytes(original.data)
            yield [replace(item, source_path=source) if item in selected else item for item in items]

    def preview(self, project_id: str, *, planned_workspace=None, rebuilding=False, allow_missing_sources=False) -> RequestMaterialPreview:
        """Return a read-only preview of request-material collection."""
        project = self._projects.get(project_id)
        if project is None:
            raise ProjectRequestMaterialCollectionNotFoundError(
                f"Project not found: {project_id}"
            )
        workspace = planned_workspace or self._workspaces.get_by_project(project_id)
        if workspace is None or (planned_workspace is None and not workspace.official_folder_path.is_dir()):
            return RequestMaterialPreview(
                project_id=project_id,
                local_workspace_path=None,
                source_book_path=None,
                official_project_folder_path=None,
                status="blocked",
                items=tuple(),
                blockers=("Create local project folder before collecting request material.",),
                warnings=tuple(),
            )

        candidates = self._dedupe_candidates(self._archive_assets(project_id))
        blockers: list[str] = []
        warnings: list[str] = []
        email_candidates = [candidate for candidate in candidates if is_request_email(candidate)]
        if len(email_candidates) > 1:
            blockers.append("Multiple request email candidates need review")
        if not email_candidates:
            warnings.append("Request email missing")

        application_forms = [
            candidate for candidate in candidates if is_application_form(candidate)
        ]
        application_forms.sort(
            key=lambda candidate: application_form_authority_priority(
                candidate.asset.asset_type,
                candidate.role,
            )
        )
        if not application_forms:
            blockers.append(MISSING_APPLICATION_SOURCE)
        form_candidate = application_forms[0] if application_forms else None
        if form_candidate and not form_candidate.source_exists:
            blockers.append(MISSING_APPLICATION_SOURCE)

        planned = self._plan_targets(
            workspace,
            email_candidates[:1],
            form_candidate,
            [
                candidate
                for candidate in candidates
                if candidate not in email_candidates and candidate is not form_candidate
            ],
        )
        replaced_root = None
        if rebuilding:
            replaced_root = (workspace.local_workspace_path
                             if getattr(workspace, "conflict_paths", ()) == (workspace.local_workspace_path,)
                             else workspace.official_folder_path)
        items = self._materialize_items(planned, blockers, replaced_root=replaced_root)
        if any(
            item.status == "needs_review" and item.action == "copy" for item in items
        ):
            warnings.append(
                "Attachment candidates need review before Submitted Material placement"
            )
        status = preview_status(items, blockers, warnings)
        if (allow_missing_sources and set(blockers) == {MISSING_APPLICATION_SOURCE}
                and not any(item.status == "conflict" for item in items)):
            # Only the known missing-source prerequisite is local to that file.
            # Ambiguous sources, target conflicts and unknown blockers stay strict.
            status = "partial"
        return RequestMaterialPreview(
            project_id=project_id,
            local_workspace_path=workspace.local_workspace_path,
            source_book_path=workspace.source_book_path,
            official_project_folder_path=workspace.official_folder_path,
            status=status,
            items=items,
            blockers=tuple(blockers),
            warnings=tuple(dict.fromkeys(warnings)),
        )

    def collect(self, project_id: str, recovery=None, collection_id=None, *, allow_missing_sources=False) -> RequestMaterialCollectResult:
        """Copy request material after re-running preview and conflict checks."""
        if allow_missing_sources and recovery is None:
            raise ProjectRequestMaterialCollectionConflictError("Partial source collection requires recoverable publication.")
        preview = self.preview(project_id, allow_missing_sources=allow_missing_sources)
        if preview.status in {"blocked", "conflict"}:
            detail = preview.blockers[0] if preview.blockers else "Target file conflict"
            raise ProjectRequestMaterialCollectionConflictError(detail)
        assert preview.local_workspace_path is not None
        collection_id = collection_id or uuid4().hex
        staging_root = (
            preview.local_workspace_path
            / ".connlab"
            / "tmp"
            / f"request-material-{collection_id}"
        )
        copy_items = [
            item
            for item in preview.items
            if item.action == "copy" and item.status in {"planned", "needs_review"}
        ]
        try:
            with self._archive_sources(project_id, copy_items) as inputs:
                if recovery is None:
                    copied_paths = self._copy_gateway.copy_items(items=inputs, staging_root=staging_root)
                else:
                    copied_paths = []
                    for item in inputs:
                        recovery.publish_file(item.dedupe_key + item.target_area, item.source_path, item.target_path, None)
                        copied_paths.append(item.target_path)
        except ProjectRequestMaterialCollectionCopyFailureError as exc:
            if recovery is not None:
                raise
            after = self.preview(project_id)
            copied_paths = _copied_paths_after_partial_failure(
                before=copy_items,
                after=after.items,
                explicit_copied=exc.copied_paths,
            )
            result = _collect_result_from_preview(
                project_id=project_id,
                collection_id=collection_id,
                before=preview,
                after=after,
                copied_paths=copied_paths,
                status="partial",
                warnings=(
                    *after.warnings,
                    f"Request material collection stopped after a file copy failure: {exc}",
                ),
            )
            self._persist_result(result)
            return result
        except OSError as exc:
            if recovery is not None:
                raise
            after = self.preview(project_id)
            copied_paths = _copied_paths_after_partial_failure(
                before=copy_items,
                after=after.items,
                explicit_copied=tuple(),
            )
            result = _collect_result_from_preview(
                project_id=project_id,
                collection_id=collection_id,
                before=preview,
                after=after,
                copied_paths=copied_paths,
                status="partial",
                warnings=(
                    *after.warnings,
                    f"Request material collection stopped after a file copy failure: {exc}",
                ),
            )
            self._persist_result(result)
            return result
        after = self.preview(project_id, allow_missing_sources=allow_missing_sources)
        result = _collect_result_from_preview(
            project_id=project_id,
            collection_id=collection_id,
            before=preview,
            after=after,
            copied_paths=tuple(copied_paths),
        )
        self._persist_result(result)
        return result

    def _dedupe_candidates(self, assets: list[FileAsset]) -> list[SourceCandidate]:
        """Return one source candidate per canonical source path."""
        best_by_path: dict[str, FileAsset] = {}
        for asset in assets:
            key = canonical_path(asset.path)
            current = best_by_path.get(key)
            if current is None or role_priority(asset.source_role) < role_priority(
                current.source_role
            ):
                best_by_path[key] = asset
        return [
            self._candidate(asset, f"path:{canonical_path(asset.path)}")
            for asset in best_by_path.values()
        ]

    def visible_basic_issues(
        self, workspace: OfficialWorkspaceRecord, issues: list[str], *,
        list_forms, list_outputs, file_receipts,
    ) -> list[str]:
        """Keep the saved archive audit, displaying only issues that still require attention."""
        if not any(issue.endswith(_ARCHIVE_DIFFERENCE) for issue in issues):
            return issues
        project_id = workspace.project_id
        assets = self._archive_assets(project_id)
        selected = selected_application_assets(assets)
        if not selected:
            return issues
        original = selected[0]
        priority = application_form_authority_priority(original.asset_type, original.source_role)
        name = _archive_asset_filename(original)
        if any((asset.path != original.path or _archive_asset_filename(asset) != name)
               and application_form_authority_priority(asset.asset_type, asset.source_role) == priority
               for asset in selected[1:]):
            return issues
        message = name + _ARCHIVE_DIFFERENCE
        target_path = workspace.official_folder_path / "Submitted Material" / name
        if (issues.count(message) != 1 or target_path.suffix.lower() not in {".doc", ".docx"}
                or original.path == target_path):
            return issues
        # Basic collection chooses one record per path by role before classifying its destination.
        original_key = canonical_path(original.path)
        first_for_path = min((asset for asset in assets if canonical_path(asset.path) == original_key),
                             key=lambda asset: role_priority(asset.source_role))
        if (application_form_authority_priority(first_for_path.asset_type, first_for_path.source_role) > 1
                or _archive_asset_filename(first_for_path) != name):
            return issues
        # Old issues store only a filename, so an E-mail copy or another material can be ambiguous.
        for asset in assets:
            is_email = (asset.source_role or "").casefold() == "email_source"
            is_other_material = (canonical_path(asset.path) != original_key
                                 and asset.asset_type in {FileAssetType.ATTACHMENT, FileAssetType.APPLICATION_FORM})
            if (is_email or is_other_material) and _archive_asset_filename(asset).casefold() == name.casefold():
                return issues

        from backend.infrastructure.files.recoverable_output_publisher import file_hash, require_safe_output_path
        try:
            forms = list_forms(project_id)
            if len(forms) != 1 or forms[0].project_id != project_id:
                return issues
            require_safe_output_path(target_path)
            retained = self._original(project_id)
            if retained:
                source_sha = sha256(retained.data).hexdigest()
                if ((retained.source_asset_id or retained.form_id) != original.asset_id or retained.sha256 != source_sha
                        or retained.output_name != name):
                    return issues
            else:
                require_safe_output_path(original.path)
                source_sha = file_hash(original.path)
                if not source_sha or (original.sha256 and original.sha256 != source_sha):
                    return issues
            target_sha = file_hash(target_path)
            records = [record for record in list_outputs(project_id)
                       if record.project_id == project_id and record.output_kind is ProjectOutputKind.SECTION2_WRITE_BACK
                       and record.output_path and Path(record.output_path) == target_path]
            if target_sha and _verified_archive_backfill(records, forms[0].form_id, source_sha, target_sha,
                                                       workspace, target_path, file_receipts):
                return [issue for issue in issues if issue != message]
        except (OSError, ValueError, LookupError):
            # If proof is unavailable, retain the existing operator warning.
            pass
        return issues

    def collect_available(self, project_id, journal, state, verify_context):
        """Best-effort basic archive; no existing target is ever replaced.

        This deliberately leaves the strict generation collection API unchanged.
        Source access and ordinary copy failures are local issues; identity and
        redirected output failures still stop writes.
        """
        from backend.infrastructure.files.recoverable_output_publisher import (
            file_hash, require_safe_output_path,
        )
        from backend.infrastructure.files.basic_project_workspace_publisher import BasicMaterialPublisher
        workspace = self._workspaces.get_by_project(project_id)
        if workspace is None:
            raise ProjectRequestMaterialCollectionNotFoundError("Project folder association is missing.")
        publisher = BasicMaterialPublisher(journal, state, "materials", verify_context)
        # Frozen approved intents survive current source deletion/reclassification.
        # Recover them before today's planner can skip an unavailable source.
        publisher.recover_files(lambda _: None)
        issues, candidates, seen = [], [], set()
        for asset in sorted(self._archive_assets(project_id), key=lambda item: role_priority(item.source_role)):
            key = canonical_path(asset.path)
            if key in seen:
                continue
            seen.add(key)
            try:
                candidates.append(self._candidate(asset, "path:" + key))
            except OSError as exc:
                issues.append(f"{asset.path.name}: source could not be read: {exc}")
        emails = [item for item in candidates if is_request_email(item)]
        forms = sorted((item for item in candidates if is_application_form(item)),
                       key=lambda item: application_form_authority_priority(item.asset.asset_type, item.role))
        if len(emails) > 1:
            issues.append("Request email is ambiguous; email sources were skipped for manual review.")
        form = forms[0] if forms else None
        plans = self._plan_targets(workspace, emails if len(emails) == 1 else [], form,
                                   [item for item in candidates if item not in emails and item not in forms])
        for plan in plans:
            verify_context()
            require_safe_output_path(plan.target_path)
            item = plan.candidate
            publication_key = item.dedupe_key + plan.target_area
            try:
                retained = self._original(project_id) if is_application_form(item) else None
                if not item.source_exists or (not retained and file_hash(item.path) != item.sha256):
                    issues.append(f"{item.name}: source is missing or changed; skipped.")
                    continue
                if plan.target_path.exists() and not plan.target_path.is_file():
                    issues.append(f"{plan.target_path.name}: target is not a regular file; retained without replacement.")
                    continue
                existing = file_hash(plan.target_path)
                if existing is not None:
                    if existing != item.sha256:
                        issues.append(plan.target_path.name + _ARCHIVE_DIFFERENCE)
                    continue
                if retained:
                    copy = _preview_item(item, plan, "copy", "planned", "Ready to copy.")
                    with self._archive_sources(project_id, [copy]) as inputs:
                        publisher.publish_file(publication_key, inputs[0].source_path, plan.target_path, None)
                else:
                    publisher.publish_file(publication_key, item.path, plan.target_path, None)
            except OSError as exc:
                verify_context()
                publisher.skip_failed_file(publication_key)
                issues.append(f"{item.name}: archive failed; other materials continued: {exc}")
        return issues

    def _plan_targets(
        self,
        workspace: OfficialWorkspaceRecord,
        email_candidates: Sequence[SourceCandidate],
        application_form: SourceCandidate | None,
        attachments: Sequence[SourceCandidate],
    ) -> tuple[PlannedTarget, ...]:
        """Build target-copy plans from classified source candidates."""
        plans: list[PlannedTarget] = []
        for email in email_candidates:
            plans.append(
                target(
                    email,
                    "official_email",
                    workspace.official_folder_path / "E-mail",
                    False,
                )
            )
        if application_form is not None:
            plans.append(
                target(
                    application_form,
                    "submitted_material",
                    workspace.official_folder_path / "Submitted Material",
                    False,
                )
            )
        for attachment in attachments:
            if attachment.asset.asset_type is not FileAssetType.ATTACHMENT:
                continue
            is_msg = _is_msg_attachment(attachment)
            if is_msg:
                plans.append(
                    target(
                        attachment,
                        "official_email",
                        workspace.official_folder_path / "E-mail",
                        False,
                    )
                )
            else:
                plans.append(
                    target(
                        attachment,
                        "submitted_material",
                        workspace.official_folder_path / "Submitted Material",
                        False,
                    )
                )
        return dedupe_target_names(plans)

    def _materialize_items(
        self,
        plans: tuple[PlannedTarget, ...],
        blockers: list[str],
        replaced_root=None,
    ) -> tuple[RequestMaterialPreviewItem, ...]:
        """Convert target plans into preview items with file-system status."""
        items: list[RequestMaterialPreviewItem] = []
        for plan in plans:
            candidate = plan.candidate
            action = "copy"
            status = "planned"
            message = "Ready to copy."
            if not candidate.source_exists:
                action = "skip"
                status = "missing_source"
                message = "Source file is missing."
            elif plan.target_path.exists() and not (replaced_root is not None and plan.target_path.is_relative_to(replaced_root)):
                if same_content(candidate, plan.target_path):
                    action = "already_present"
                    status = "needs_review" if plan.review_required else "already_present"
                    message = "Already collected."
                elif (
                    candidate.asset.asset_type is FileAssetType.APPLICATION_FORM
                    and plan.target_area == "submitted_material"
                ):
                    action = "already_present"
                    status = "already_present"
                    message = "Application Form is already collected and may include ConnLab write-back."
                else:
                    action = "block"
                    status = "conflict"
                    message = "Target file already exists with different content."
                    if "Target file conflict" not in blockers:
                        blockers.append("Target file conflict")
            elif plan.review_required:
                action = "skip"
                status = "needs_review"
                message = "Needs review before Submitted Material placement."
            items.append(_preview_item(candidate, plan, action, status, message))
        return tuple(items)

    def _persist_result(self, result: RequestMaterialCollectResult) -> None:
        """Persist a collection run summary and item rows."""
        now = datetime.now(UTC).replace(microsecond=0).isoformat()
        collection = ProjectRequestMaterialCollectionRecord(
            collection_id=result.collection_id,
            project_id=result.project_id,
            workspace_id=None,
            status=result.status,
            item_count=len(result.items),
            copied_count=len(result.copied_paths),
            already_present_count=len(result.already_present_paths),
            conflict_count=len(result.conflict_paths),
            skipped_count=len(result.skipped_paths),
            missing_source_count=len(result.missing_source_paths),
            created_at=now,
            updated_at=now,
            warnings=result.warnings,
        )
        rows = tuple(
            ProjectRequestMaterialCollectionItemRecord(
                item_id=uuid4().hex,
                collection_id=result.collection_id,
                project_id=result.project_id,
                source_asset_id=item.source_asset_id,
                source_asset_type=item.source_asset_type,
                source_role=item.source_role,
                dedupe_key=item.dedupe_key,
                source_path=item.source_path,
                original_name=item.source_name,
                target_area=item.target_area,
                target_path=item.target_path,
                status=("copied" if item.target_path in result.copied_paths
                        and item.source_asset_type == FileAssetType.APPLICATION_FORM.value else item.status),
                action=item.action,
                review_required=item.review_required,
                size_bytes=item.size_bytes,
                sha256=item.sha256,
            )
            for item in result.items
        )
        self._collections.save_collection(collection, rows)


def _preview_item(
    candidate: SourceCandidate,
    plan: PlannedTarget,
    action: str,
    status: str,
    message: str,
) -> RequestMaterialPreviewItem:
    """Build one preview item from a candidate, target plan, and status."""
    return RequestMaterialPreviewItem(
        source_asset_id=candidate.asset.asset_id,
        source_asset_type=candidate.asset.asset_type.value,
        source_role=candidate.role,
        source_name=candidate.name,
        source_path=candidate.path,
        dedupe_key=candidate.dedupe_key,
        target_area=plan.target_area,
        target_path=plan.target_path,
        action=action,
        status=status,
        message=message,
        review_required=plan.review_required,
        size_bytes=candidate.size_bytes,
        sha256=candidate.sha256,
    )


def _is_msg_attachment(candidate: SourceCandidate) -> bool:
    """Return whether a confirmed attachment is an Outlook message file."""
    return candidate.name.lower().endswith(".msg") or candidate.path.suffix.lower() == ".msg"


def _review_required_source_paths(
    items: tuple[RequestMaterialPreviewItem, ...],
) -> tuple:
    """Return source paths for request attachments that still need review."""
    return tuple(
        item.source_path
        for item in items
        if item.review_required and item.target_area == "review_attachment"
    )


def _collect_result_from_preview(
    *,
    project_id: str,
    collection_id: str,
    before: RequestMaterialPreview,
    after: RequestMaterialPreview,
    copied_paths: tuple,
    status: str | None = None,
    warnings: tuple[str, ...] | None = None,
) -> RequestMaterialCollectResult:
    """Build a collect result from the post-copy preview state."""
    return RequestMaterialCollectResult(
        project_id=project_id,
        local_workspace_path=after.local_workspace_path,
        source_book_path=after.source_book_path,
        official_project_folder_path=after.official_project_folder_path,
        collection_id=collection_id,
        status=status or after.status,
        items=after.items,
        copied_paths=tuple(copied_paths),
        already_present_paths=tuple(
            item.target_path for item in after.items if item.action == "already_present"
        ),
        skipped_paths=_review_required_source_paths(before.items),
        missing_source_paths=tuple(
            item.source_path for item in after.items if item.status == "missing_source"
        ),
        conflict_paths=tuple(
            item.target_path for item in after.items if item.status == "conflict"
        ),
        blockers=after.blockers,
        warnings=warnings or after.warnings,
    )


def _copied_paths_after_partial_failure(
    *,
    before: Sequence[RequestMaterialPreviewItem],
    after: tuple[RequestMaterialPreviewItem, ...],
    explicit_copied: tuple,
) -> tuple:
    """Infer placed target paths after a partial copy failure."""
    copied = list(explicit_copied)
    copied_set = {path for path in copied}
    after_by_target = {item.target_path: item for item in after}
    for item in before:
        if item.target_path in copied_set:
            continue
        after_item = after_by_target.get(item.target_path)
        if after_item and after_item.action == "already_present":
            copied.append(item.target_path)
            copied_set.add(item.target_path)
    return tuple(copied)
