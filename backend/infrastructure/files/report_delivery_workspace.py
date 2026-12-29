"""Trusted project-ID resolution for saving already-generated reports."""
from dataclasses import asdict
from contextlib import ExitStack, contextmanager
from hashlib import sha256
import json
from pathlib import Path
import re

from backend.infrastructure.official_workspace_manifest import OfficialWorkspaceManifestGateway, stable_folder_identity
from backend.infrastructure.files.report_delivery_receipt import safe_path, identity
from backend.domain.report_authoring import (
    ReportAuthoringConflict, customer_report_file_name, interim_file_number, is_draft_report_file,
    report_file_at_revision, report_file_revision,
)
from backend.application.current_report_update_service import CurrentReportFileConflictError
from backend.infrastructure.project_library.files import PORTABLE_FILE, read_json, fingerprint
from backend.infrastructure.files.report_publication_gateway import _is_internal_report_name, _is_customer_report_name
from backend.infrastructure.files.customer_report_destination import pin_save_folder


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


_INTERIM_ROLES = {'internal': 'Internal Report', 'customer': 'Customer Report'}
_INTERIM_SCOPE = re.compile(r'scope-[0-9a-f]{24}\Z')
_INTERIM_REVISION = re.compile(r'R[0-9]{4,12}\Z')


def _legacy_interim_name(number, role, revision_id):
    return f'{number} Interim {revision_id} {_INTERIM_ROLES[role]}.docx'


def _interim_project_file(name, number, role=None):
    if name.casefold().endswith('.docx'):
        stem = Path(name).stem
        normalized_number = number.casefold()
        return ((role != 'customer' and _is_internal_report_name(stem, normalized_number))
                or (role != 'internal' and _is_customer_report_name(stem, normalized_number)))
    return False


def _interim_name(number, role, source_name, sequence):
    if (_interim_project_file(source_name, number, role)
            and not any(c in source_name for c in '<>:"/\\\\|?*\0')):
        stem = re.sub(r'_Rev_[A-Z]+\Z', '', Path(source_name).stem, flags=re.I | re.ASCII)
    else:
        prefix = f'{number}-CR' if role == 'customer' else number
        stem = f'{prefix} {_INTERIM_ROLES[role]}'
    return f'{stem}_Interim_{sequence}.docx'


def _final_candidates(paths):
    return tuple(path for path in paths if interim_file_number(path.name) is None and not is_draft_report_file(path.name))


def _next_interim_number(workspace, prior):
    """Reserve a project-wide display number without changing internal scope revisions."""
    numbered, legacy = set(), set()

    def observe(names, legacy_key=None, revision_id=None):
        for name in names:
            if legacy_key is not None and any(
                    name.casefold() == _legacy_interim_name(workspace.dl_number, role, revision_id).casefold()
                    for role in _INTERIM_ROLES):
                legacy.add(legacy_key)
                continue
            if _interim_project_file(name, workspace.dl_number):
                sequence = interim_file_number(name)
                if sequence is not None:
                    numbered.add(sequence)

    for entry in prior:
        scope = entry.get('scope') or {}
        revision_id = entry.get('revision_id') or ''
        if scope.get('kind') == 'interim' and _INTERIM_REVISION.fullmatch(revision_id):
            observe((item['file_name'] for item in entry['items']),
                    (scope.get('scope_id'), revision_id), revision_id)

    local = Path(workspace.local_workspace_path)

    def files(folder):
        checked = safe_path(folder)
        return (path.name for path in checked.glob('*.docx') if not path.name.startswith(('~$', '.'))
                and path.is_file()) if checked.is_dir() else ()

    for folder in (local, Path(workspace.official_folder_path), local / 'History' / 'Report'):
        observe(files(folder))
    root = safe_path(local / 'Interim Reports')
    if root.is_dir():
        for scope_folder in root.iterdir():
            if not _INTERIM_SCOPE.fullmatch(scope_folder.name) or not safe_path(scope_folder).is_dir():
                continue
            for revision in scope_folder.iterdir():
                if _INTERIM_REVISION.fullmatch(revision.name):
                    observe(files(revision), (scope_folder.name, revision.name), revision.name)

    return max(max(numbered, default=0), len(legacy) + (1 in numbered)) + 1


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
        internal, customer = _final_candidates(internal), _final_candidates(customer)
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
        customer = _current_customer(folder, workspace.dl_number, internal.name, _final_candidates(customers))
        if customer == internal:
            raise ReportAuthoringConflict('The internal and customer reports must have distinct locations.')
        items = []
        for role, path in [('internal', internal), ('customer', customer)]:
            current = path.is_file()
            items.append(dict(role=role, current=str(path) if current else None, target=str(path),
                              old_sha256=self.files.fingerprint(path) if current else None,
                              old_identity=identity(path) if current else None, history_root=str(history)))
        return dict(authority_sha256=signature, items=items, live=True)

    def customer_snapshot(self, project_id, internal_name):
        workspace, signature = self._authority(project_id)
        folder = Path(workspace.official_folder_path)
        history = safe_path(Path(workspace.local_workspace_path) / 'History' / 'Report')
        if (Path(internal_name).name != internal_name or Path(internal_name).suffix.lower() != '.docx'):
            raise ReportAuthoringConflict('Check the saved report name before generating the customer report.')
        customers = self.files.discover_customer_reports(folder=folder, dl_number=workspace.dl_number)
        path = _current_customer(folder, workspace.dl_number, internal_name, _final_candidates(customers))
        current = path.is_file()
        target = dict(role='customer', current=str(path) if current else None, target=str(path),
                      old_sha256=self.files.fingerprint(path) if current else None,
                      old_identity=identity(path) if current else None, history_root=str(history),
                      history_identity=[identity(part) if part.is_dir() else None for part in (history.parent, history)])
        return dict(authority_sha256=signature, items=[target])

    @contextmanager
    def pin_customer_publication(self, project_id, snapshot):
        """Keep the reviewed project and backup directories stable through publication."""
        target = snapshot['items'][-1]
        history = Path(target['history_root'])
        with ExitStack() as handles:
            pinned = set()

            def pin(folder, *, create=False, reviewed=None):
                for parent in (*reversed(folder.parents), folder):
                    if parent in pinned or parent == parent.parent:
                        continue
                    safe_path(parent)
                    previous = identity(parent) if parent.is_dir() else None
                    if reviewed is not None and parent in reviewed and previous != reviewed[parent]:
                        raise ReportAuthoringConflict('The customer report History folder changed. Review the destination again.')
                    if previous is None and create:
                        parent.mkdir()
                        previous = identity(safe_path(parent))
                    handles.enter_context(pin_save_folder(parent))
                    if previous is None or identity(safe_path(parent)) != previous:
                        raise ReportAuthoringConflict('The customer report folder changed. Review the destination again.')
                    pinned.add(parent)

            pin(Path(target['target']).parent)
            self.revalidate(project_id, snapshot)

            def pin_backup(folder):
                review = dict(zip((history.parent, history), target['history_identity'])) if folder == history else None
                pin(folder, create=True, reviewed=review)

            yield pin_backup

    @staticmethod
    def _interim_folder(workspace, scope_id, revision_id):
        if not _INTERIM_SCOPE.fullmatch(scope_id) or not _INTERIM_REVISION.fullmatch(revision_id):
            raise ValueError('Invalid Interim delivery identity.')
        return safe_path(Path(workspace.local_workspace_path) / 'Interim Reports' / scope_id / revision_id)

    def _interim_snapshot(self, workspace, signature, scope_id, revision_id, source_names=None, sequence=None):
        local = Path(workspace.local_workspace_path)
        folder = self._interim_folder(workspace, scope_id, revision_id)
        items = []
        for role in _INTERIM_ROLES:
            if sequence is None:
                name = _legacy_interim_name(workspace.dl_number, role, revision_id)
            else:
                source_name = source_names[role]
                if role == 'customer' and (not _interim_project_file(source_name, workspace.dl_number, role)
                        or source_name.casefold() == f'{workspace.dl_number}-CR Customer Report.docx'.casefold()):
                    source_name = customer_report_file_name(source_names['internal'])
                name = _interim_name(workspace.dl_number, role, source_name, sequence)
            items.append({'role': role, 'current': None, 'target': str(safe_path(folder / name)),
                'old_sha256': None, 'old_identity': None, 'history_root': str(local / 'History' / 'Report')})
        result = {'authority_sha256': signature, 'interim_folder': str(folder), 'items': items}
        if sequence is not None:
            result.update(interim_number=sequence, source_names=source_names)
        return result

    def interim_snapshot(self, project_id, scope_id, revision_id, *, source_names=None, prior=()):
        workspace, signature = self._authority(project_id)
        sequence = _next_interim_number(workspace, prior) if source_names is not None else None
        return self._interim_snapshot(workspace, signature, scope_id, revision_id, source_names, sequence)

    def open_interim_folder(self, project_id, scope, revision_id, snapshot):
        workspace, signature = self._authority(project_id)
        sequence = snapshot.get('interim_number')
        if sequence is not None and (type(sequence) is not int or sequence < 1):
            raise ReportAuthoringConflict('The Interim delivery has an invalid saved number.')
        expected = self._interim_snapshot(workspace, signature, scope['scope_id'], revision_id,
                                          snapshot.get('source_names'), sequence)
        if snapshot != expected:
            raise ReportAuthoringConflict('The registered Interim destination changed during saving.')
        safe_path(expected['interim_folder']).mkdir(parents=True, exist_ok=True)

    def _expected_target(self, workspace, entry, item):
        name = item['file_name']
        if (not name or Path(name).name != name or Path(name).suffix.lower() != '.docx'
                or any(c in name for c in '<>:"/\\\\|?*\0')):
            raise ReportAuthoringConflict('The saved document name is invalid.')
        scope = entry.get('scope') or {'kind': 'final'}
        if scope['kind'] == 'interim':
            folder = self._interim_folder(workspace, scope['scope_id'], entry['revision_id'])
            old_name = _legacy_interim_name(workspace.dl_number, item['role'], entry['revision_id'])
            sequence = interim_file_number(name)
            intended = entry.get('interim_number')
            if name != old_name and (sequence is None or intended not in (None, sequence)
                    or not _interim_project_file(name, workspace.dl_number, item['role'])):
                raise ReportAuthoringConflict('The Interim document name differs from its delivery record.')
            return folder / name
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
