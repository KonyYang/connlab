from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Protocol
from uuid import uuid4

from backend.application.intake_section1_precheck import evaluate_section1_precheck
from backend.application.intake_data_projection import IntakeDataProjector
from backend.domain import (
    ApplicationForm,
    FileAsset,
    FileAssetType,
    IntakeAsset,
    IntakeAssetRole,
    IntakeCase,
    IntakeCaseStatus,
    IntakeDraft,
    IntakePackage,
    IntakePackageSourceType,
    Project,
    ProjectStatus,
    SampleInfo,
)


class IntakeConfirmationError(ValueError):
    """Raised when an intake case cannot be confirmed into a project."""


class IntakeConfirmationNotFoundError(LookupError):
    """Raised when confirmation prerequisites cannot be found."""


class IntakePackageStore(Protocol):
    def get(self, package_id: str) -> IntakePackage | None: ...


class IntakeAssetStore(Protocol):
    def get(self, asset_id: str) -> IntakeAsset | None: ...

    def list_by_package(self, package_id: str) -> list[IntakeAsset]: ...


class IntakeCaseStore(Protocol):
    def get(self, case_id: str) -> IntakeCase | None: ...

    def update(self, case: IntakeCase) -> IntakeCase: ...


class IntakeDraftStore(Protocol):
    def get_by_case(self, case_id: str) -> IntakeDraft | None: ...


class ProjectStore(Protocol):
    def create(self, project: Project) -> Project: ...

    def get(self, project_id: str) -> Project | None: ...


class ApplicationFormStore(Protocol):
    def register_intake_application_source(self, form, *, asset, asset_id) -> None: ...

    def create(self, form: ApplicationForm) -> ApplicationForm: ...

    def list_by_project(self, project_id: str) -> list[ApplicationForm]: ...


class SampleInfoStore(Protocol):
    def create(self, sample: SampleInfo) -> SampleInfo: ...

    def list_by_project(self, project_id: str) -> list[SampleInfo]: ...


class FileAssetStore(Protocol):
    def create(self, asset: FileAsset) -> FileAsset: ...


@dataclass(frozen=True)
class IntakeConfirmationResult:
    project: Project
    application_form: ApplicationForm
    sample_infos: tuple[SampleInfo, ...]
    file_assets: tuple[FileAsset, ...]
    intake_case: IntakeCase


@dataclass(frozen=True)
class IntakeConfirmationProjection:
    """Read-only Project/Form/Sample values that confirmation would persist."""

    project: Project
    application_form: ApplicationForm
    sample_infos: tuple[SampleInfo, ...]
    intake_case: IntakeCase


class IntakeConfirmationService:
    """Confirms reviewed intake draft data into formal MVP project records."""

    def __init__(
        self,
        package_store: IntakePackageStore,
        intake_asset_store: IntakeAssetStore,
        intake_case_store: IntakeCaseStore,
        intake_draft_store: IntakeDraftStore,
        project_store: ProjectStore,
        application_form_store: ApplicationFormStore,
        sample_store: SampleInfoStore,
        file_asset_store: FileAssetStore,
    ) -> None:
        self._package_store = package_store
        self._intake_asset_store = intake_asset_store
        self._intake_case_store = intake_case_store
        self._intake_draft_store = intake_draft_store
        self._project_store = project_store
        self._application_form_store = application_form_store
        self._sample_store = sample_store
        self._file_asset_store = file_asset_store

    def confirm_case(self, case_id: str) -> IntakeConfirmationResult:
        intake_case = self._get_case(case_id)
        if intake_case.status is not IntakeCaseStatus.NEEDS_REVIEW:
            raise IntakeConfirmationError("Only reviewed intake cases can be confirmed.")
        if intake_case.confirmed_project_id:
            raise IntakeConfirmationError("Intake case is already confirmed.")

        package = self._get_package(intake_case.package_id)
        selected_asset = self._get_selected_asset(intake_case, package)
        draft_data = self._confirmed_fields(intake_case.case_id, received_form=selected_asset is not None)

        project_id = uuid4().hex
        project = self._project_store.create(self._to_project(project_id, draft_data))
        form = self._application_form_store.create(
            self._to_application_form(project.project_id, draft_data)
        )
        samples = tuple(
            self._sample_store.create(sample)
            for sample in self._to_sample_infos(
                project.project_id,
                form.form_id,
                draft_data,
            )
        )
        assets = tuple(
            self._file_asset_store.create(asset)
            for asset in self._to_file_assets(project.project_id, package, selected_asset)
        )
        if selected_asset is not None:
            try:
                self._application_form_store.register_intake_application_source(
                    form, asset=selected_asset, asset_id=assets[0].asset_id,
                )
            except ValueError as exc:
                raise IntakeConfirmationError(str(exc)) from exc
        confirmed_case = self._intake_case_store.update(
            replace(
                intake_case,
                status=IntakeCaseStatus.CONFIRMED,
                confirmed_project_id=project.project_id,
                selected_form_asset_id=selected_asset.asset_id if selected_asset else None,
            )
        )

        return IntakeConfirmationResult(
            project=project,
            application_form=form,
            sample_infos=samples,
            file_assets=assets,
            intake_case=confirmed_case,
        )

    def preview_case(self, case_id: str) -> IntakeConfirmationProjection:
        """Project the current reviewed draft without creating or updating records."""
        intake_case = self._get_case(case_id)
        if intake_case.confirmed_project_id:
            return self._confirmed_projection(intake_case)
        if intake_case.status is not IntakeCaseStatus.NEEDS_REVIEW:
            raise IntakeConfirmationError("Only reviewed intake cases can be previewed.")

        package = self._get_package(intake_case.package_id)
        selected_asset = self._get_selected_asset(intake_case, package)
        draft_data = self._confirmed_fields(intake_case.case_id, received_form=selected_asset is not None)

        # Stable preview IDs are never persisted; the same transformers used by
        # confirm_case produce the exact domain values that a later write maps.
        project_id = f"intake-preview-{intake_case.case_id}"
        form = self._to_application_form(project_id, draft_data)
        return IntakeConfirmationProjection(
            project=self._to_project(project_id, draft_data),
            application_form=form,
            sample_infos=self._to_sample_infos(
                project_id,
                form.form_id,
                draft_data,
            ),
            intake_case=intake_case,
        )

    def _confirmed_projection(self, intake_case: IntakeCase) -> IntakeConfirmationProjection:
        """Rebuild the same no-write projection after an earlier partial completion."""
        if intake_case.status is not IntakeCaseStatus.CONFIRMED:
            raise IntakeConfirmationError(
                "Intake case has a confirmed project but is not in confirmed status."
            )
        project_id = intake_case.confirmed_project_id
        assert project_id is not None
        project = self._project_store.get(project_id)
        if project is None:
            raise IntakeConfirmationNotFoundError(
                f"Confirmed project not found: {project_id}"
            )
        forms = self._application_form_store.list_by_project(project_id)
        if not forms:
            raise IntakeConfirmationNotFoundError(
                f"Application form not found for confirmed project: {project_id}"
            )
        return IntakeConfirmationProjection(
            project=project,
            application_form=forms[-1],
            sample_infos=tuple(self._sample_store.list_by_project(project_id)),
            intake_case=intake_case,
        )

    def _get_case(self, case_id: str) -> IntakeCase:
        intake_case = self._intake_case_store.get(case_id)
        if intake_case is None:
            raise IntakeConfirmationNotFoundError(f"Intake case not found: {case_id}")
        return intake_case

    def _get_package(self, package_id: str) -> IntakePackage:
        package = self._package_store.get(package_id)
        if package is None:
            raise IntakeConfirmationNotFoundError(f"Intake package not found: {package_id}")
        return package

    def _get_selected_asset(self, intake_case: IntakeCase, package: IntakePackage) -> IntakeAsset | None:
        if not intake_case.selected_form_asset_id:
            if package.source_type in {IntakePackageSourceType.MANUAL, IntakePackageSourceType.OUTLOOK_MSG}:
                return None
            raise IntakeConfirmationError("Intake case has no selected application form asset.")
        asset = self._intake_asset_store.get(intake_case.selected_form_asset_id)
        if asset is None:
            raise IntakeConfirmationNotFoundError(
                f"Selected intake asset not found: {intake_case.selected_form_asset_id}"
            )
        if asset.package_id != intake_case.package_id:
            raise IntakeConfirmationError("Selected asset does not belong to the intake package.")
        if (package.source_type is IntakePackageSourceType.MANUAL
                and asset.stored_path == package.source_stored_path
                and asset.extension.casefold() == ".json"):
            # Earlier manual drafts labelled their structured receipt as an attachment.
            return None
        if Path(asset.original_name).suffix.casefold() != ".docx":
            raise IntakeConfirmationError("The selected application form must be a DOCX file.")
        return asset

    def _get_draft(self, case_id: str) -> IntakeDraft:
        draft = self._intake_draft_store.get_by_case(case_id)
        if draft is None:
            raise IntakeConfirmationNotFoundError(f"Intake draft not found for case: {case_id}")
        return draft

    def _merged_draft_data(self, draft: IntakeDraft) -> dict[str, Any]:
        parsed = self._load_json_object(draft.parsed_fields_json, "parsed_fields_json")
        overrides = (
            self._load_json_object(draft.manual_overrides_json, "manual_overrides_json")
            if draft.manual_overrides_json
            else {}
        )
        return {**parsed, **{key: value for key, value in overrides.items() if value not in (None, "")}}

    def _load_json_object(self, raw: str, field_name: str) -> dict[str, Any]:
        try:
            value = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise IntakeConfirmationError(f"{field_name} must be valid JSON.") from exc
        if not isinstance(value, dict):
            raise IntakeConfirmationError(f"{field_name} must be a JSON object.")
        return value

    def _confirmed_fields(self, case_id: str, *, received_form: bool) -> dict[str, Any]:
        data = self._merged_draft_data(self._get_draft(case_id))
        blockers = [
            issue.message
            for issue in evaluate_section1_precheck(data, received_form=received_form)
            if issue.level == "error"
        ]
        if blockers:
            raise IntakeConfirmationError(
                "SECTION 1 precheck blockers: " + "; ".join(blockers)
            )
        if not received_form:
            data.pop("form_no", None)
            data.pop("revision", None)
        return data

    def _to_project(self, project_id: str, data: dict[str, Any]) -> Project:
        return Project(
            project_id=project_id,
            project_no=self._optional_text(data, "project_no"),
            product_name=self._text(data, "product_name"),
            requestor=self._text(data, "requester"),
            status=ProjectStatus.INTAKE_RECEIVED,
            business_unit=self._optional_text(data, "business_unit"),
        )

    def _to_application_form(self, project_id: str, data: dict[str, Any]) -> ApplicationForm:
        try:
            return IntakeDataProjector().application_form(project_id, data)
        except ValueError as exc:
            raise IntakeConfirmationError(str(exc)) from exc

    def _to_sample_infos(self, project_id: str, source_form_id: str, data: dict[str, Any]) -> tuple[SampleInfo, ...]:
        try:
            return IntakeDataProjector().sample_infos(project_id, source_form_id, data)
        except ValueError as exc:
            raise IntakeConfirmationError(str(exc)) from exc

    def _to_file_assets(
        self,
        project_id: str,
        package: IntakePackage,
        selected_asset: IntakeAsset | None,
    ) -> tuple[FileAsset, ...]:
        assets = []
        if selected_asset:
            assets.append(FileAsset(
                asset_id=uuid4().hex,
                project_id=project_id,
                asset_type=FileAssetType.APPLICATION_FORM,
                path=selected_asset.stored_path,
                original_name=selected_asset.original_name,
                source_package_id=package.package_id,
                source_intake_asset_id=selected_asset.asset_id,
                source_role="selected_application_form",
                sha256=selected_asset.sha256,
            ))
        if package.source_type is IntakePackageSourceType.OUTLOOK_MSG:
            assets.append(FileAsset(
                asset_id=uuid4().hex,
                project_id=project_id,
                asset_type=FileAssetType.ATTACHMENT,
                path=package.source_stored_path,
                original_name=package.source_original_name,
                source_package_id=package.package_id,
                source_role="email_source",
            ))
        for asset in self._intake_asset_store.list_by_package(package.package_id):
            if ((selected_asset and asset.asset_id == selected_asset.asset_id)
                    or (package.source_type is IntakePackageSourceType.MANUAL
                        and asset.stored_path == package.source_stored_path)):
                continue
            assets.append(
                FileAsset(
                    asset_id=uuid4().hex,
                    project_id=project_id,
                    asset_type=FileAssetType.ATTACHMENT,
                    path=asset.stored_path,
                    original_name=asset.original_name,
                    source_package_id=package.package_id,
                    source_intake_asset_id=asset.asset_id,
                    source_role=(
                        IntakeAssetRole.APPLICATION_FORM_CANDIDATE.value
                        if asset.asset_role is IntakeAssetRole.SELECTED_APPLICATION_FORM
                        else asset.asset_role.value
                    ),
                    sha256=asset.sha256,
                )
            )
        return _dedupe_file_assets(assets)

    def _text(self, data: dict[str, Any], key: str) -> str:
        value = self._optional_text(data, key)
        if value is None:
            raise IntakeConfirmationError(f"Missing required field: {key}")
        return value

    def _optional_text(self, data: dict[str, Any], key: str) -> str | None:
        value = data.get(key)
        if value is None:
            return None
        text = str(value).strip()
        return text or None



def _dedupe_file_assets(assets: list[FileAsset]) -> tuple[FileAsset, ...]:
    """Return one project file asset per canonical source path with best provenance."""
    best_by_key: dict[str, FileAsset] = {}
    for asset in assets:
        key = _canonical_path_key(asset.path)
        current = best_by_key.get(key)
        if current is None or _role_priority(asset.source_role) < _role_priority(current.source_role):
            best_by_key[key] = asset
    return tuple(best_by_key.values())


def _canonical_path_key(path: Path) -> str:
    """Return a stable, case-insensitive source path key."""
    return str(path).replace("/", "\\").casefold()


def _role_priority(role: str | None) -> int:
    """Return lower numbers for higher-confidence source roles."""
    return {
        "selected_application_form": 0,
        "email_source": 1,
        "supporting_attachment": 2,
        "specification": 3,
    }.get(role or "", 10)
