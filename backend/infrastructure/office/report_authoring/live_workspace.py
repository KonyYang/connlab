"""Resolve a single report inside the registered official folder, never a browser-supplied path."""
from dataclasses import dataclass
from pathlib import Path
import re
from zipfile import is_zipfile

from backend.application.report_authoring.report_candidates import _eligible
from backend.domain.report_authoring import ReportAuthoringConflict, interim_file_number, is_draft_report_file
from backend.infrastructure.files.report_delivery_receipt import safe_path
from backend.infrastructure.files.report_submission_materials import is_lab_report, is_technical
from backend.infrastructure.files.report_publication_gateway import _is_internal_report_name
from backend.infrastructure.official_workspace_manifest import stable_folder_identity


@dataclass(frozen=True)
class Location:
    folder: Path
    number: str
    identity: list

    @property
    def history(self):
        return safe_path(self.folder.parent / 'History' / 'Report')

    def path(self, name):
        if not name or Path(name).name != name or not name.lower().endswith('.docx') or ':' in name:
            raise ValueError('Invalid project report location. Check the registered folder.')
        return safe_path(self.folder / name)

    def binding(self, path):
        return dict(relative_path=path.name, folder_identity=self.identity, dl_number=self.number)

    def bound(self, binding):
        if binding.get('folder_identity') != self.identity or binding.get('dl_number') != self.number:
            raise ReportAuthoringConflict('The registered project folder or report number changed. Verify the original location.')
        return self.path(binding['relative_path'])

    def selected(self, source):
        # Inventory locations start at Local Workspace. A library or local upload is an import.
        if source.source_locator:
            relative = Path(source.source_locator)
            if relative.parent == Path(self.folder.name) and relative.name == source.file_name:
                return self.path(relative.name)
        return None

    def candidates(self, read, inspect):
        found, uncertain, prior_drafts = [], [], []
        for path in self.folder.iterdir():
            if interim_file_number(path.name) is not None or not _eligible(path.name):
                continue
            named = _is_internal_report_name(path.stem, self.number.casefold())
            if named and is_draft_report_file(path.name):
                prior_drafts.append(path.name)
                continue
            try:
                data = read(self.path(path.name))
                number = inspect(path.name, data, 'original', self.number)
            except (OSError, ValueError):
                if named:
                    uncertain.append(path.name)
                elif 'report' in path.stem.casefold():
                    # A supplier report can be a valid attachment. Keep unreadable candidates visible.
                    try:
                        checked = self.path(path.name)
                        if not is_zipfile(checked) or is_lab_report(checked):
                            uncertain.append(path.name)
                    except (OSError, ValueError):
                        uncertain.append(path.name)
                continue
            if number.casefold() == self.number.casefold():
                if is_technical(path):
                    uncertain.append(path.name)
                else:
                    found.append((path, data))
        return found, uncertain if found else [*uncertain, *prior_drafts]


def resolve(workspace, project_id):
    record, _ = workspace._authority(project_id, history=True)
    folder = safe_path(record.official_folder_path)
    identity = stable_folder_identity(folder)
    return Location(folder, record.dl_number, identity or [str(folder)])


def official_name(report):
    parts = (report.report_number, report.product_name, report.test_description)
    clean = [re.sub(r'[<>:"/\\|?*\x00-\x1f]+', '-', ' '.join(value.split())).strip(' .') for value in parts]
    name = ' '.join([*(value for value in clean if value), 'Report_Rev_A.docx'])
    if len(name.encode('utf-16-le')) > 510:
        raise ValueError('The official filename exceeds the Windows limit. Review product and test wording before creating it.')
    return name


def has_project_report(folder, number):
    """Detect unconnected reports even when renamed or present only on the public drive."""
    from backend.infrastructure.files.report_authoring_assets import inspect_upload
    from backend.infrastructure.files.report_publication_gateway import ReportPublicationGateway
    from .live_files import LiveReportFiles

    folder = safe_path(folder)
    gateway = ReportPublicationGateway()
    if (gateway.discover_internal_reports(official_folder=folder, dl_number=number)
            or gateway.discover_customer_reports(folder=folder, dl_number=number)):
        return True
    found, uncertain = Location(folder, number, []).candidates(LiveReportFiles().read, inspect_upload)
    return bool(found or uncertain)
