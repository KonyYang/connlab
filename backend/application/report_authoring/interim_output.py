"""Materialize the exact non-authoritative Word pair offered for Interim review."""

from dataclasses import asdict, replace
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from backend.domain.report_authoring import ReportAuthoringConflict, ReportSource, report_file_revision
from backend.infrastructure.files.report_delivery_receipt import safe_path
from backend.infrastructure.files.report_authoring_assets import INTERIM_REVIEW_PREFIX
from backend.infrastructure.office.office_protected_document_gateway import ProtectedWordPackageGateway
from backend.infrastructure.office.report_authoring.chapters import WordChapters
from backend.infrastructure.office.report_authoring.live_files import _install_new, _staged
from backend.infrastructure.office.report_authoring.report_watermark import WordReportWatermark
from backend.infrastructure.office.report_authoring.revision import is_revision_history_table
from backend.infrastructure.office.report_authoring.word_headers import WordHeaders


_PREVIEW_KIND = 'connlab.interim-preview.v2'
_CACHE_KIND = 'connlab.interim-sources.v4'
_ROLES = ('internal', 'customer')


def _encode(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()


def _retained_artifact(filename, data, role):
    sha = sha256(data).hexdigest()
    return ReportSource(sha[:32], role, filename, sha, len(data), '')


def _metadata_path(assets, project_id, key, suffix):
    record = ReportSource(key[:32], 'interim_review', f'interim.{suffix}', key, 0, '')
    return safe_path(assets.path(project_id, record))


def _read_metadata(path, *, expected_sha=None):
    with path.open('rb') as stream:
        content = stream.read(32769)
    if len(content) > 32768 or (expected_sha and sha256(content).hexdigest() != expected_sha):
        raise ReportAuthoringConflict('The retained Interim preview changed. Refresh the delivery checks.')
    return json.loads(content)


def _install_once(path, content):
    """Install complete preview bytes without exposing a partial winner."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path = safe_path(path)
    if not path.exists():
        with _staged(path.parent, content) as stage:
            try:
                _install_new(stage, path)
            except FileExistsError:
                pass  # The winning bytes are verified after publication.


def _retain(assets, project_id, artifact, content):
    _install_once(safe_path(assets.path(project_id, artifact)), content)
    assets.read(project_id, artifact)


def _initial_revision(chapters, is_unissued, named_level, dated_draft_rows):
    candidates = [(chapter, block) for chapter in chapters if chapter['number'] == 8
                  for block in chapter['blocks'] if is_revision_history_table(block.get('rows'))]
    if len(candidates) != 1:
        raise ValueError('Check that the Word report has one readable Chapter 8 Revision record table.')
    chapter, table = candidates[0]
    rows = table['rows']
    populated = [(i, row) for i, row in enumerate(rows[1:], 1) if any(value.strip() for value in row)]
    if not is_unissued or named_level not in (None, 'A') or len(populated) != 1:
        return None
    index, original = populated[0]
    if len(original) != 4 or original[0].strip().upper() != 'A':
        return None
    from .revision import _DRAFT_DESCRIPTIONS, _revision_marker
    description = _revision_marker(original[2])
    manual_row = list(original) in dated_draft_rows
    if description in _DRAFT_DESCRIPTIONS:
        if manual_row:
            return None
    elif description not in ('', 'original release') or (original[3].strip() and not manual_row):
        return None
    if not table['editable_cells'][index][2]:
        raise ValueError('Check that the first issue description in Chapter 8 is editable.')
    new_rows = [list(row) for row in rows]
    new_rows[index][2] = 'Original Release Interim'
    if not original[3].strip():
        from .revision import _first_page_values, _iso_report_date
        dates = _first_page_values(chapters, 'report_date')
        if len(dates) == 1 and _iso_report_date(dates[0]):
            if not table['editable_cells'][index][3]:
                raise ValueError('Check the protected revision date in Chapter 8 before Interim delivery.')
            new_rows[index][3] = dates[0]
    return chapter['id'], {'id': table['id'], 'rows': new_rows}


def _mark_document(source_bytes, source_name, is_unissued, dated_draft_rows):
    # Decrypt once, stage both edits on disposable Word files and restore the exact
    # source protection policy before retaining the final preview bytes.
    gateway = ProtectedWordPackageGateway()
    writer = WordChapters()
    with TemporaryDirectory(prefix='connlab-interim-') as directory:
        root = Path(directory)
        original, clear, updated, marked = (root / (name + '.docx') for name in ('source', 'clear', 'updated', 'interim'))
        original.write_bytes(source_bytes)
        protection = gateway.stage_editable_copy(original, clear)
        chapters = writer.inspect(clear, header_reader=WordHeaders())
        revision = _initial_revision(chapters, is_unissued, report_file_revision(source_name), dated_draft_rows)
        # An explicitly retained prior record must never be changed to make a
        # structured report releasable. Require review if we cannot project it.
        if not revision and any(c['number'] in (4, 5) for c in chapters):
            from .release_consistency import ReleaseCopy
            from .revision import _DRAFT_DESCRIPTIONS, _revision_marker
            history = ReleaseCopy(source_name, chapters).history
            if history and len(history[-1]) == 4 and (
                    not history[-1][3] or not history[-1][2] or _revision_marker(history[-1][2]) in _DRAFT_DESCRIPTIONS):
                raise ValueError('Review the retained Chapter 8 draft and date before Interim delivery.')
        if revision:
            chapter_id, edit = revision
            writer.apply(clear, updated, chapter_id, [edit])
        WordReportWatermark().apply(updated if revision else clear, marked, 'interim')
        gateway.restore_password_protection(marked, protection)
        return marked.read_bytes()


def _read_pair(assets, project_id, records):
    if not isinstance(records, dict) or set(records) != set(_ROLES):
        raise ReportAuthoringConflict('The retained Interim preview does not identify both reports.')
    artifacts = {}
    for role, value in records.items():
        artifact = ReportSource(**value)
        if (not re.fullmatch(r'[a-f0-9]{64}', artifact.sha256)
                or artifact.role != 'interim_preview' or Path(artifact.file_name).suffix.lower() != '.docx'):
            raise ReportAuthoringConflict('The retained Interim preview does not identify reviewed Word copies.')
        assets.read(project_id, artifact)
        artifacts[role] = artifact
    return artifacts


def prepare_interim_preview(service, state, output, customer, snapshot, scope_id, basis_sha256, past):
    project_id, assets = state.project_id, service.assets
    formal = any(entry.get('formal_release') is True for entry in (*past, state.delivery or {}))
    dated_draft_rows = [entry['evidence']['initial_revision_row']
                        for entry in service.document_review._ancestors(state, output)
                        if entry['operation'] in ('initial_report_revision', 'incremental_save')
                        and (entry.get('evidence') or {}).get('initial_revision_row')]
    originals = {role: ReportSource(**version['artifact'])
                 for role, version in (('internal', output), ('customer', customer))}
    names = {item['role']: Path(item['target']).name for item in snapshot['items']}
    inputs = {'kind': _CACHE_KIND, 'scope_id': scope_id, 'names': names, 'formal_release': formal,
              'draft_rows': dated_draft_rows, 'sources': {role: artifact.sha256 for role, artifact in originals.items()}}
    if (state.live or {}).get('document_content'):
        return _stage_interim_review(assets, state, originals, names, formal, dated_draft_rows, basis_sha256)
    key = sha256(_encode(inputs)).hexdigest()
    cache = _metadata_path(assets, project_id, key, 'interim-index')
    try:
        retained = _read_metadata(cache)
    except FileNotFoundError:
        prepared = {}
        for role, source in originals.items():
            content = _mark_document(assets.read(project_id, source), source.file_name, not formal, dated_draft_rows)
            artifact = _retained_artifact(names[role], content, 'interim_preview')
            _retain(assets, project_id, artifact, content)
            prepared[role] = asdict(artifact)
        _install_once(cache, _encode({'inputs': inputs, 'files': prepared}))
        retained = _read_metadata(cache)
    if retained.get('inputs') != inputs:
        raise ReportAuthoringConflict('The retained Interim preview source no longer matches the project reports.')
    _read_pair(assets, project_id, retained.get('files'))
    manifest = {'kind': _PREVIEW_KIND, 'project_id': project_id, 'expected_revision': state.revision,
                'basis_sha256': basis_sha256, 'files': retained['files']}
    content = _encode(manifest)
    reference = _retained_artifact('interim.json', content, 'interim_review')
    _retain(assets, project_id, reference, content)
    return reference.sha256


def _stage_interim_review(assets, state, originals, names, formal, draft_rows, basis_sha256):
    prepared, total = {}, 0
    for role, source in originals.items():
        content = _mark_document(assets.read(state.project_id, source), source.file_name, not formal, draft_rows)
        artifact = _retained_artifact(names[role], content, 'interim_preview')
        artifact = replace(artifact, source_id=INTERIM_REVIEW_PREFIX + artifact.sha256)
        total += len(content)
        prepared[role] = artifact, content
    if total > 95 * 1024 * 1024:
        raise ReportAuthoringConflict('The Interim pair is too large for the temporary review. Reduce the Word file sizes.')
    manifest = dict(kind=_PREVIEW_KIND, project_id=state.project_id, expected_revision=state.revision,
                    basis_sha256=basis_sha256, files={role: asdict(artifact) for role, (artifact, _) in prepared.items()})
    raw = _encode(manifest)
    reference = _retained_artifact('interim.json', raw, 'interim_review')
    reference = replace(reference, source_id=INTERIM_REVIEW_PREFIX + reference.sha256)
    assets.stage_interim_review(state.project_id, [*prepared.values(), (reference, raw)])
    return reference.sha256


def retained_interim_preview(assets, project_id, revision, token, *, basis_sha256=None):
    if not re.fullmatch(r'[a-f0-9]{64}', token):
        raise ReportAuthoringConflict('Review the latest Interim preview before saving.')
    manifest_path = _metadata_path(assets, project_id, token, 'json')
    pending_review = getattr(assets, 'pending_review', None)
    try:
        data = None
        if pending_review:
            try:
                _, data = pending_review(project_id, INTERIM_REVIEW_PREFIX + token)
            except LookupError:
                pass  # The previous receipt format stores the manifest on disk.
        if data is None:
            record = _read_metadata(manifest_path, expected_sha=token)
        else:
            if sha256(data).hexdigest() != token:
                raise ReportAuthoringConflict('The Interim preview changed. Refresh the delivery checks.')
            record = json.loads(data)
        if (record.get('kind') != _PREVIEW_KIND or record.get('project_id') != project_id
                or record.get('expected_revision') != revision
                or (basis_sha256 is not None and record.get('basis_sha256') != basis_sha256)):
            raise ReportAuthoringConflict('The reports or delivery checks changed. Review the latest Interim details.')
        return _read_pair(assets, project_id, record.get('files'))
    except (FileNotFoundError, KeyError, TypeError) as exc:
        raise ReportAuthoringConflict('The retained Interim preview is unavailable. Refresh the delivery checks.') from exc
