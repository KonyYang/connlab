"""Application form and sample repositories."""

from __future__ import annotations

from dataclasses import fields, replace
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path

from backend.domain.application_original import ApplicationOriginal
from backend.infrastructure.storage.models_application_original import ApplicationOriginalModel

from sqlalchemy import literal_column, select
from sqlalchemy.orm import Session

from backend.domain import ApplicationForm, SampleInfo
from backend.infrastructure.storage.models import ApplicationFormModel, SampleInfoModel


class ApplicationFormRepository:
    """Persist and load application form domain records."""

    def __init__(self, session: Session) -> None:
        """Create a repository bound to a SQLAlchemy session."""
        self._session = session

    def current_original(self, project_id: str, revision: int | None = None) -> ApplicationOriginal | None:
        """Project-scoped version lookup, never a lookup of the external pathname."""
        model = ApplicationOriginalModel
        query = select(model).where(model.project_id == project_id)
        if revision is not None:
            query = query.where(model.revision == revision)
        row = self._session.scalar(query.order_by(model.revision.desc()).limit(1))
        if row is None:
            return None
        return ApplicationOriginal(**{item.name: getattr(row, item.name) for item in fields(ApplicationOriginal)})

    def original_history(self, project_id: str) -> list[dict]:
        model = ApplicationOriginalModel
        query = select(model.revision, model.source_name, model.output_name, model.sha256,
                       model.imported_at, model.form_id).where(model.project_id == project_id)
        return [dict(row) for row in self._session.execute(query.order_by(model.revision.desc())).mappings()]

    def capture_intake_original(self, form: ApplicationForm, *, asset, values: dict, asset_id: str | None) -> None:
        """Copy only from the managed Intake upload, once, in the project creation transaction."""
        from backend.application.project_request_material_collection_helpers import safe_material_filename

        if not asset or Path(asset.original_name).suffix.casefold() != ".docx":
            return
        try:
            data = asset.stored_path.read_bytes()
        except OSError as exc:
            raise ValueError("The imported request is unavailable. Import the Application Form again.") from exc
        if asset.sha256 and sha256(data).hexdigest() != asset.sha256:
            raise ValueError("The request changed during import. Review the Application Form again.")
        if asset_id is None:
            from uuid import uuid4
            from backend.domain import FileAsset, FileAssetType
            from backend.infrastructure.storage.repositories.records import FileAssetRepository

            asset_id = uuid4().hex
            FileAssetRepository(self._session).create(FileAsset(
                asset_id, form.project_id, FileAssetType.APPLICATION_FORM, asset.stored_path,
                original_name=asset.original_name, sha256=asset.sha256,
                source_role="selected_application_form", source_package_id=asset.package_id,
                source_intake_asset_id=asset.asset_id,
            ))
        self.retain_original(form, data=data, source_name=asset.original_name, values=values,
                             output_name=safe_material_filename(asset.original_name, asset.asset_id),
                             source_asset_id=asset_id, expected_revision=0)

    def retain_original(self, form: ApplicationForm, *, data: bytes, source_name: str, output_name: str,
                        source_asset_id: str | None, values: dict, expected_revision: int) -> ApplicationOriginal:
        current = self.current_original(form.project_id)
        if current and current.form_id == form.form_id and current.sha256 == sha256(data).hexdigest():
            return current
        if (current.revision if current else 0) != expected_revision:
            raise ValueError("The Application Form changed. Review the import again.")
        if not data or self.get(form.form_id) != form:
            raise ValueError("Review the project and the selected Application Form before importing.")
        if Path(output_name).name != output_name or Path(output_name).suffix.casefold() != ".docx":
            raise ValueError("An Application Form output must be a DOCX file name.")
        original = ApplicationOriginal(
            project_id=form.project_id, revision=expected_revision + 1, form_id=form.form_id,
            source_name=source_name, output_name=output_name, source_asset_id=source_asset_id,
            data=data, sha256=sha256(data).hexdigest(),
            fields_json=json.dumps(values, sort_keys=True, ensure_ascii=False, default=str),
            imported_at=datetime.now(timezone.utc).isoformat(),
        )
        self._session.add(ApplicationOriginalModel(**{f.name: getattr(original, f.name) for f in fields(original)}))
        self._session.flush()
        return original

    def create(self, form: ApplicationForm) -> ApplicationForm:
        """Persist a new application form."""
        self._session.add(_form_to_model(form))
        self._session.flush()
        return form

    def create_with_samples(
        self,
        form: ApplicationForm,
        samples: tuple[SampleInfo, ...],
    ) -> ApplicationForm:
        """Persist an application form and its project sample rows together."""
        self._session.add(_form_to_model(form))
        self._session.add_all(
            _sample_to_model(
                sample
                if sample.source_form_id is not None
                else replace(sample, source_form_id=form.form_id)
            )
            for sample in samples
        )
        self._session.flush()
        return form

    def get(self, form_id: str) -> ApplicationForm | None:
        """Return an application form by ID, or None when missing."""
        row = self._session.get(ApplicationFormModel, form_id)
        return _form_to_domain(row) if row else None

    def list_by_project(self, project_id: str) -> list[ApplicationForm]:
        """Return application forms for a project."""
        rows = self._session.scalars(
            select(ApplicationFormModel)
            .where(ApplicationFormModel.project_id == project_id)
            .order_by(ApplicationFormModel.form_id)
        ).all()
        return [_form_to_domain(row) for row in rows]

    def update(self, form: ApplicationForm) -> ApplicationForm:
        """Update an existing application form."""
        row = self._session.get(ApplicationFormModel, form.form_id)
        if row is None:
            raise ValueError(f"Application form not found: {form.form_id}")
        row.project_id = form.project_id
        row.form_no = form.form_no
        row.revision = form.revision
        row.requester = form.requester
        row.request_date = form.request_date
        row.phone = form.phone
        row.email = form.email
        row.business_unit = form.business_unit
        row.manufacturing_site = form.manufacturing_site
        row.requested_testing = form.requested_testing
        row.subcontract_allowed = form.subcontract_allowed
        row.reference_doc = form.reference_doc
        row.lab_test_request_number = form.lab_test_request_number
        row.project_number = form.project_number
        row.requested_completion_date = form.requested_completion_date
        row.results_format = form.results_format
        row.test_type = form.test_type
        row.sample_status = form.sample_status
        row.project_type = form.project_type
        row.post_testing_disposition = form.post_testing_disposition
        row.confidential = form.confidential
        row.subcontract = form.subcontract
        row.additional_information = form.additional_information
        row.send_copies_recipients = form.send_copies_recipients
        row.lab = form.lab
        row.assigned_personnel = form.assigned_personnel
        row.received_date = form.received_date
        row.estimated_completion_date = form.estimated_completion_date
        row.sample_condition = form.sample_condition
        self._session.flush()
        return form


class SampleInfoRepository:
    """Persist and load sample information records."""

    def __init__(self, session: Session) -> None:
        """Create a repository bound to a SQLAlchemy session."""
        self._session = session

    def create(self, sample: SampleInfo) -> SampleInfo:
        """Persist a new sample info record."""
        self._session.add(_sample_to_model(sample))
        self._session.flush()
        return sample

    def get(self, sample_id: str) -> SampleInfo | None:
        """Return a sample by ID, or None when missing."""
        row = self._session.get(SampleInfoModel, sample_id)
        return _sample_to_domain(row) if row else None

    def list_by_project(self, project_id: str) -> list[SampleInfo]:
        """Return sample rows for a project."""
        rows = self._session.scalars(
            select(SampleInfoModel)
            .where(SampleInfoModel.project_id == project_id)
            .order_by(SampleInfoModel.row_index, literal_column("rowid"))
        ).all()
        return [_sample_to_domain(row) for row in rows]

    def update(self, sample: SampleInfo) -> SampleInfo:
        """Update an existing sample info record."""
        row = self._session.get(SampleInfoModel, sample.sample_id)
        if row is None:
            raise ValueError(f"Sample info not found: {sample.sample_id}")
        row.project_id = sample.project_id
        row.product_name = sample.product_name
        row.part_number = sample.part_number
        row.revision = sample.revision
        row.lot_or_traceability = sample.lot_or_traceability
        row.material = sample.material
        row.plating = sample.plating
        row.lubricant = sample.lubricant
        row.housing_material = sample.housing_material
        row.quantity = sample.quantity
        row.row_index = sample.row_index
        row.source_form_id = sample.source_form_id
        self._session.flush()
        return sample


def _form_to_model(form: ApplicationForm) -> ApplicationFormModel:
    """Convert an application form domain record to an ORM row."""
    return ApplicationFormModel(
        form_id=form.form_id,
        project_id=form.project_id,
        form_no=form.form_no,
        revision=form.revision,
        requester=form.requester,
        request_date=form.request_date,
        phone=form.phone,
        email=form.email,
        business_unit=form.business_unit,
        manufacturing_site=form.manufacturing_site,
        requested_testing=form.requested_testing,
        subcontract_allowed=form.subcontract_allowed,
        reference_doc=form.reference_doc,
        lab_test_request_number=form.lab_test_request_number,
        project_number=form.project_number,
        requested_completion_date=form.requested_completion_date,
        results_format=form.results_format,
        test_type=form.test_type,
        sample_status=form.sample_status,
        project_type=form.project_type,
        post_testing_disposition=form.post_testing_disposition,
        confidential=form.confidential,
        subcontract=form.subcontract,
        additional_information=form.additional_information,
        send_copies_recipients=form.send_copies_recipients,
        lab=form.lab,
        assigned_personnel=form.assigned_personnel,
        received_date=form.received_date,
        estimated_completion_date=form.estimated_completion_date,
        sample_condition=form.sample_condition,
    )


def _form_to_domain(row: ApplicationFormModel) -> ApplicationForm:
    """Convert an application form ORM row to a domain record."""
    return ApplicationForm(
        form_id=row.form_id,
        project_id=row.project_id,
        form_no=row.form_no,
        revision=row.revision,
        requester=row.requester,
        request_date=row.request_date,
        phone=row.phone,
        email=row.email,
        business_unit=row.business_unit,
        manufacturing_site=row.manufacturing_site,
        requested_testing=row.requested_testing,
        subcontract_allowed=row.subcontract_allowed,
        reference_doc=row.reference_doc,
        lab_test_request_number=row.lab_test_request_number,
        project_number=row.project_number,
        requested_completion_date=row.requested_completion_date,
        results_format=row.results_format,
        test_type=row.test_type,
        sample_status=row.sample_status,
        project_type=row.project_type,
        post_testing_disposition=row.post_testing_disposition,
        confidential=row.confidential,
        subcontract=row.subcontract,
        additional_information=row.additional_information,
        send_copies_recipients=row.send_copies_recipients,
        lab=row.lab,
        assigned_personnel=row.assigned_personnel,
        received_date=row.received_date,
        estimated_completion_date=row.estimated_completion_date,
        sample_condition=row.sample_condition,
    )


def _sample_to_model(sample: SampleInfo) -> SampleInfoModel:
    """Convert a sample domain record to an ORM row."""
    return SampleInfoModel(
        sample_id=sample.sample_id,
        project_id=sample.project_id,
        product_name=sample.product_name,
        part_number=sample.part_number,
        revision=sample.revision,
        lot_or_traceability=sample.lot_or_traceability,
        material=sample.material,
        plating=sample.plating,
        lubricant=sample.lubricant,
        housing_material=sample.housing_material,
        quantity=sample.quantity,
        row_index=sample.row_index,
        source_form_id=sample.source_form_id,
    )


def _sample_to_domain(row: SampleInfoModel) -> SampleInfo:
    """Convert a sample ORM row to a domain record."""
    return SampleInfo(
        sample_id=row.sample_id,
        project_id=row.project_id,
        product_name=row.product_name,
        part_number=row.part_number,
        revision=row.revision,
        lot_or_traceability=row.lot_or_traceability,
        material=row.material,
        plating=row.plating,
        lubricant=row.lubricant,
        housing_material=row.housing_material,
        quantity=row.quantity,
        row_index=row.row_index,
        source_form_id=row.source_form_id,
    )
