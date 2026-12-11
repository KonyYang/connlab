"""Trusted project-ID resolution for saving already-generated reports."""
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import re

from backend.infrastructure.official_workspace_manifest import OfficialWorkspaceManifestGateway, stable_folder_identity
from backend.infrastructure.files.report_delivery_receipt import safe_path, identity
from backend.domain.report_authoring import (
    ReportAuthoringConflict, customer_report_file_name, report_file_at_revision, report_file_revision,
)
from backend.application.current_report_update_service import CurrentReportFileConflictError
from backend.infrastructure.project_library.files import PORTABLE_FILE, read_json, fingerprint
from backend.infrastructure.files.report_publication_gateway import _is_internal_report_name, _is_customer_report_name


def _customer_name_from_history(canonical, level, customers):
    legacy = re.sub(r'(?=_Rev_[A-Z]+\.docx\Z)', '_Customer', canonical, flags=re.IGNORECASE | re.ASCII)
    historical_names = {path.name.casefold() for path in customers}
    older_levels = {prior for path in customers if (prior := report_file_revision(path.name))
                    and (len(prior), prior) < (len(level), level)}
    # Retain the Report_Customer convention for the exact title when older
    # versions used it consistently. Unrelated or shortened titles stay separate.
    if any(report_file_at_revision(canonical, prior).casefold() in historical_names for prior in older_levels):
        return canonical
    if any(report_file_at_revision(legacy, prior).casefold() in historical_names for prior in older_levels):
        return legacy
    return canonical


def _current_customer(folder, number, internal_name, customers):
    canonical = customer_report_file_name(internal_name)
    level = report_file_revision(internal_name)
    if level is not None:
        # Unversioned names belong to the original issue.
        historical = customers
        customers = tuple(path for path in historical if (report_file_revision(path.name) or 'A') == level)
        if level != 'A' and not customers:
            canonical = _customer_name_from_history(canonical, level, historical)
    if len(customers) > 1:
        raise ReportAuthoringConflict('Multiple customer reports match the current report revision.')
    if customers:
        return safe_path(customers[0])
    if not _is_customer_report_name(Path(canonical).stem, number.strip().casefold()):
        if level not in (None, 'A'):
            raise ReportAuthoringConflict('The current Internal Report filename cannot identify its customer revision.')
        canonical = f'{number}-CR Customer Report.docx'
    return safe_path(folder / canonical)


class ReportDeliveryWorkspace:
    def __init__(self, metadata, files, read_metadata=None):
        self.metadata, self.files = metadata, files
        self.read_metadata = read_metadata or metadata

    def _authority(self, project_id, *, history=False):
        data = (self.read_metadata if history else self.metadata)(project_id)
        workspace, configured = data['workspace'], data['configured_root']
        if workspace is None or configured is None:
            raise ValueError('Create or link the registered project folder before saving reviewed reports.')
        root = safe_path(configured)
        local, official, manifest_path = map(safe_path, (workspace.local_workspace_path,
            workspace.official_folder_path, workspace.manifest_path))
        if (not root.is_dir() or not local.is_dir() or not official.is_dir() or not manifest_path.is_file()
                or local == root or not local.is_relative_to(root) or official.parent != local
                or workspace.source_book_path != local / 'Source Book'
                or manifest_path != local / '.connlab' / 'manifest.json'):
            raise ValueError('The registered project folder is unavailable or no longer matches Settings. Restore or link it before saving.')
        manifest = OfficialWorkspaceManifestGateway().read(manifest_path)
        if (manifest.get('project_id') != project_id or manifest.get('dl_number') != workspace.dl_number
                or manifest.get('local_workspace_path') != str(local)
                or manifest.get('official_project_folder_path') != str(official)
                or (manifest.get('official_folder_identity') is not None
                    and manifest['official_folder_identity'] != stable_folder_identity(official))):
            raise ValueError('The project folder identity changed. Link the correct folder before saving.')
        facts = {'workspace': asdict(workspace), 'root': str(root), 'root_identity': identity(root),
            'local_identity': identity(local), 'official_identity': identity(official),
            'manifest_sha256': sha256(manifest_path.read_bytes()).hexdigest(), 'project_context': data.get('context')}
        signature = sha256(json.dumps(facts, sort_keys=True, default=str).encode()).hexdigest()
        return workspace, signature

    def snapshot(self, project_id):
        workspace, signature = self._authority(project_id)
        folder, history = Path(workspace.official_folder_path), Path(workspace.local_workspace_path) / 'History' / 'Report'
        safe_path(history)
        internal = self.files.discover_internal_reports(official_folder=folder, dl_number=workspace.dl_number)
        customer = self.files.discover_customer_reports(folder=folder, dl_number=workspace.dl_number)
        if len(internal) > 1 or len(customer) > 1:
            raise ValueError('Multiple current reports were found. Keep one Internal Report and one customer report before saving.')
        items = []
        for role, candidates, name in [('internal', internal, f'{workspace.dl_number} Internal Report.docx'),
                                      ('customer', customer, f'{workspace.dl_number}-CR Customer Report.docx')]:
            current = safe_path(candidates[0]) if candidates else None
            target = current or folder / name
            items.append({'role': role, 'current': str(current) if current else None, 'target': str(target),
                'old_sha256': self.files.fingerprint(current) if current else None,
                'old_identity': identity(current) if current else None, 'history_root': str(history)})
        return {'authority_sha256': signature, 'items': items}

    def live_snapshot(self, project_id, relative_path):
        workspace, signature = self._authority(project_id)
        folder = Path(workspace.official_folder_path)
        history = safe_path(Path(workspace.local_workspace_path) / 'History' / 'Report')
        relative = Path(relative_path)
        if relative.anchor or '..' in relative.parts or relative.suffix.lower() != '.docx':
            raise ReportAuthoringConflict('Check the registered Internal Report location.')
        internal = safe_path(folder / relative)
        customers = self.files.discover_customer_reports(folder=folder, dl_number=workspace.dl_number)
        customer = _current_customer(folder, workspace.dl_number, internal.name, customers)
        if customer == internal:
            raise ReportAuthoringConflict('The internal and customer reports must have distinct locations.')
        items = []
        for role, path in [('internal', internal), ('customer', customer)]:
            current = path.is_file()
            items.append(dict(role=role, current=str(path) if current else None, target=str(path),
                              old_sha256=self.files.fingerprint(path) if current else None,
                              old_identity=identity(path) if current else None, history_root=str(history)))
        return dict(authority_sha256=signature, items=items, live=True)

    @staticmethod
    def _interim_folder(workspace, scope_id, revision_id):
        if not re.fullmatch(r'scope-[0-9a-f]{24}', scope_id) or not re.fullmatch(r'R[0-9]{4,12}', revision_id):
            raise ValueError('Invalid Interim delivery identity.')
        return safe_path(Path(workspace.local_workspace_path) / 'Interim Reports' / scope_id / revision_id)

    def interim_snapshot(self, project_id, scope_id, revision_id):
        workspace, signature = self._authority(project_id)
        local = Path(workspace.local_workspace_path)
        folder = self._interim_folder(workspace, scope_id, revision_id)
        items = []
        for role, suffix in [('internal', 'Internal Report'), ('customer', 'Customer Report')]:
            name = f'{workspace.dl_number} Interim {revision_id} {suffix}.docx'
            items.append({'role': role, 'current': None, 'target': str(folder / name),
                'old_sha256': None, 'old_identity': None, 'history_root': str(local / 'History' / 'Report')})
        return {'authority_sha256': signature, 'interim_folder': str(folder), 'items': items}

    def open_interim_folder(self, project_id, scope, revision_id, snapshot):
        expected = self.interim_snapshot(project_id, scope['scope_id'], revision_id)
        if snapshot != expected:
            raise ReportAuthoringConflict('The registered Interim destination changed during saving.')
        safe_path(expected['interim_folder']).mkdir(parents=True, exist_ok=True)

    def _expected_target(self, workspace, entry, item):
        name = item['file_name']
        if not name or Path(name).name != name or Path(name).suffix.lower() != '.docx':
            raise ReportAuthoringConflict('The saved document name is invalid.')
        scope = entry.get('scope') or {'kind': 'final'}
        if scope['kind'] == 'interim':
            folder = self._interim_folder(workspace, scope['scope_id'], entry['revision_id'])
            suffix = 'Internal Report' if item['role'] == 'internal' else 'Customer Report'
            target = folder / f"{workspace.dl_number} Interim {entry['revision_id']} {suffix}.docx"
            if name != target.name:
                raise ReportAuthoringConflict('The Interim document name differs from its delivery record.')
            return target
        return Path(workspace.official_folder_path) / name

    @staticmethod
    def _candidates(workspace, entry, target):
        yield target
        if (entry.get('scope') or {}).get('kind', 'final') == 'final':
            try:
                history = safe_path(Path(workspace.local_workspace_path) / 'History' / 'Report')
            except CurrentReportFileConflictError:
                return
            if history.is_dir():
                yield from history.glob('*.docx')

    @staticmethod
    def _unique(paths):
        if len(paths) != 1:
            raise ReportAuthoringConflict('The saved Word file is missing, changed or has more than one verified location.')
        return paths[0]

    def issued_file(self, project_id, record, item):
        workspace, _ = self._authority(project_id, history=True)
        entry = record['context']
        target = self._expected_target(workspace, entry,
            {'role': item['role'], 'file_name': Path(item['target']).name})
        # Registered folders can move. Only files currently inside the trusted
        # project with the originating file identity and bytes prove a local save.
        matches = []
        for candidate in self._candidates(workspace, entry, target):
            try:
                path = safe_path(candidate)
            except CurrentReportFileConflictError:
                continue
            if path.is_file() and identity(path) == item['target_identity'] and self.files.fingerprint(path) == item['sha256']:
                matches.append(path)
        return self._unique(matches)

    def portable_inventory(self, project_id):
        workspace, _ = self._authority(project_id, history=True)
        path = safe_path(Path(workspace.local_workspace_path) / PORTABLE_FILE)
        if not path.is_file():
            return {}
        envelope = read_json(path)
        body = envelope.get('body') if isinstance(envelope, dict) else None
        if (not isinstance(body, dict) or body.get('format_version') != 1 or body.get('project_id') != project_id
                or fingerprint(body) != envelope.get('checksum')):
            raise ReportAuthoringConflict('The portable report inventory cannot be verified.')
        keys = ('project_id', 'ltr_number', 'title', 'rows', 'files', 'assets', 'operation_history')
        if not all(key in body for key in keys) or fingerprint({key: body[key] for key in keys}) != body.get('source_signature'):
            raise ReportAuthoringConflict('The portable report inventory no longer matches its prepared revision.')
        inventory = {}
        for item in body['files']:
            if not isinstance(item, dict) or not isinstance(item.get('relative_path'), str):
                raise ReportAuthoringConflict('The portable report inventory is incomplete.')
            name = item['relative_path']
            if item.get('directory') is False and name.lower().endswith('.docx'):
                if name in inventory or not re.fullmatch(r'[a-f0-9]{64}', str(item.get('sha256', ''))):
                    raise ReportAuthoringConflict('The portable inventory has ambiguous report files.')
                inventory[name] = item['sha256']
        return inventory

    def restored_file(self, project_id, entry, item, inventory):
        """Use the restored inventory only for copies which have lost the originating machine's inode."""
        workspace, _ = self._authority(project_id, history=True)
        target = self._expected_target(workspace, entry, item)
        local = Path(workspace.local_workspace_path)
        check_name = _is_internal_report_name if item['role'] == 'internal' else _is_customer_report_name
        matches = []
        for candidate in self._candidates(workspace, entry, target):
            if candidate != target and not check_name(candidate.stem, workspace.dl_number.casefold()):
                continue
            if inventory.get(candidate.relative_to(local).as_posix()) != item['sha256']:
                continue
            try:
                path = safe_path(candidate)
            except CurrentReportFileConflictError:
                continue
            if path.is_file() and self.files.fingerprint(path) == item['sha256']:
                matches.append(path)
        return self._unique(matches)

    def revalidate(self, project_id, snapshot):
        _, signature = self._authority(project_id)
        if signature != snapshot['authority_sha256']:
            raise ReportAuthoringConflict('Project folder registration or identity changed during report saving. Retain files and review recovery.')
