"""Read existing report inputs and reuse section writers, never official publication."""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

from backend.domain.report_authoring import ReportAuthoringConflict
from backend.application.report_authoring.llcr_projection import dataset_sha256
from backend.application.tools_service import ToolsError


class WorkingReportSections:
    def __init__(self, *, sources, datasets, writer, workspaces, drafts, equipment_reader, equipment_copies, dataset_store=None):
        self.sources = sources
        self.datasets = datasets
        self.writer = writer
        self.workspaces = workspaces
        self.drafts = drafts
        self.equipment_reader = equipment_reader
        self.equipment_copies = equipment_copies
        self.dataset_store = dataset_store

    def current_llcr_dataset(self, project_id, matrix_id):
        datasets = self.dataset_store.list_datasets(project_id) if self.dataset_store else ()
        if not datasets:
            return None, 'No confirmed LLCR dataset is available. Import and confirm LLCR results first.'
        latest = datasets[-1]
        try:
            # Read all rows so unaffected steps remain usable in coverage.
            dataset = self.datasets.require_current_llcr_dataset(project_id, latest.dataset_id, for_adoption=False)
            if dataset.confirmed_matrix_id != matrix_id:
                raise ValueError('The LLCR dataset belongs to another confirmed Matrix.')
        except ValueError as exc:
            return None, str(exc)
        return dataset, ''

    def selected_llcr_dataset(self, project_id, dataset_id, matrix_id):
        dataset, reason = self.current_llcr_dataset(project_id, matrix_id)
        if dataset is None:
            raise ReportAuthoringConflict(reason)
        if issue := self.datasets.llcr_retest_issue(dataset):
            raise ReportAuthoringConflict(issue)
        if dataset.dataset_id != dataset_id:
            raise ReportAuthoringConflict('A newer confirmed LLCR dataset is available. Review and select it explicitly.')
        return dataset

    def llcr_review_context(self, project_id, dataset_id, matrix_id):
        applied = self.dataset_store.get_dataset(dataset_id) if self.dataset_store else None
        if applied is not None and applied.project_id != project_id:
            applied = None
        current, reason = self.current_llcr_dataset(project_id, matrix_id)
        return {'applied_dataset_id': dataset_id,
            'applied_sha256': dataset_sha256(applied) if applied else None,
            'current_dataset_id': current.dataset_id if current else None,
            'current_sha256': dataset_sha256(current) if current else None,
            'unavailable_reason': reason,
            'pending': any(item.confirmed_outcome == 'not_determined' for item in applied.payload.entries) if applied else True}

    def current_source(self, project_id):
        source = self.sources.get_current_report(project_id)
        return replace(source, mode='download_draft') if source.status == 'ready' and source.mode != 'official' else source

    def read_source(self, project_id, expected_sha256, expected_mode):
        source = self.current_source(project_id)
        if source.status != 'ready' or not source.file_path:
            raise ValueError('Select a readable Internal Report before preparing its working copy.')
        if (source.file_sha256, source.mode) != (expected_sha256, expected_mode):
            raise ReportAuthoringConflict('The Internal Report source changed. Reload before selecting it.')
        content = source.file_path.read_bytes()
        if sha256(content).hexdigest() != expected_sha256:
            raise ReportAuthoringConflict('The Internal Report changed while reading it.')
        return source, content

    def llcr(self, project_id, dataset_id, matrix_id):
        dataset = self.datasets.require_current_llcr_dataset(project_id, dataset_id, for_adoption=False)
        if issue := self.datasets.llcr_retest_issue(dataset):
            raise ReportAuthoringConflict(issue)
        if dataset.confirmed_matrix_id != matrix_id:
            raise ReportAuthoringConflict('The LLCR dataset belongs to another confirmed Matrix.')
        def generate(source, output):
            render = getattr(self.writer, 'synchronize_tracked_llcr_results', self.writer.synchronize_llcr_results)
            return render(source_path=source, output_path=output, dataset=dataset)
        def revalidate():
            if self.datasets.require_current_llcr_dataset(project_id, dataset_id) != dataset:
                raise ReportAuthoringConflict('LLCR data changed during the update. Reload and try again.')
        return generate, revalidate, {'dataset_revision_id': dataset_id, 'matrix_id': matrix_id,
                                     'llcr_dataset_sha256': dataset_sha256(dataset)}

    def equipment_path(self, project_id, *, internal=False):
        workspace = self.workspaces.get_by_project(project_id)
        paths = [Path(workspace.local_workspace_path) / 'EquipmentID.docx'] if workspace else []
        if not internal:
            current = self.sources.get_current_report(project_id)
            if current.mode == 'download_draft' and current.report_revision_id:
                paths.append(self.drafts.read_revision(project_id, current.report_revision_id).file_path.parent / 'EquipmentID.docx')
        for path in paths:
            try:
                self.equipment_reader.validate_path(path)
                if path.is_file():
                    return path
            except FileNotFoundError:
                continue
        return None

    def equipment_seed(self, project_id, *, internal=False):
        selected = self.equipment_path(project_id, internal=internal)
        if selected is None:
            return None
        return self.equipment_reader.read_editor_ids(selected)

    def equipment(self, project_id, *, content=None, references_text=None, retained=False, report_ids=None,
                  catalog_sha256=None, replace_reviewed=False, equipment_rows=None, catalog_period=None, internal=False):
        if report_ids is not None:
            if content is not None or references_text is not None:
                raise ValueError('Choose the report equipment IDs or a legacy equipment selection.')
            evidence = {'report_ids': list(report_ids), 'statistics': {}}
            validate_calibration = None

            def generate(source, output):
                nonlocal validate_calibration
                options = (dict(equipment_rows=equipment_rows, catalog_period=catalog_period)
                           if equipment_rows is not None else {})
                result = self.equipment_copies.update(
                    source_path=source, output_path=output, report_ids=report_ids,
                    catalog_sha256=catalog_sha256, replace_reviewed=replace_reviewed, **options,
                )
                evidence['statistics'] = result.statistics
                validate_calibration = result.revalidate_catalog

            def revalidate():
                if validate_calibration:
                    try:
                        validate_calibration()
                    except ToolsError as exc:
                        raise ReportAuthoringConflict(str(exc)) from exc

            return generate, revalidate, evidence
        selected = self.equipment_path(project_id, internal=internal)
        if content is not None and references_text:
            raise ValueError('Choose an equipment document or equipment IDs, not both.')
        if selected is not None and (content is not None or references_text) and not retained:
            raise ValueError('An equipment selection is available for this project. Retry without importing it.')
        if selected is None and content is None and not references_text:
            return None
        selected_hash = sha256(selected.read_bytes()).hexdigest() if selected else None
        evidence = {'selection_sha256': selected_hash, 'statistics': {}}
        def generate(source, output):
            selection = selected
            if selection is None and content is not None:
                selection = output.parent / 'EquipmentID.docx'
                self.equipment_reader.save_missing(selection, content=content)
            result = self.equipment_copies.update(source_path=source, output_path=output,
                equipment_path=selection, references_text=references_text if selection is None else None)
            evidence['statistics'] = result.statistics
        def revalidate():
            now = self.equipment_path(project_id, internal=internal)
            if now != selected or (selected and sha256(selected.read_bytes()).hexdigest() != selected_hash):
                raise ReportAuthoringConflict('The equipment selection changed during the update.')
        return generate, revalidate, evidence
