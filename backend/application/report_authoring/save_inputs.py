"""Freeze B3-A inputs without invoking any report command or recovery procedure."""
from copy import deepcopy
from dataclasses import dataclass

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict

from . import equipment_review, measurement_summary
from .chapter_projection import _validate, chapter_inputs
from .isolated_preview import _snapshot
from .project_information import digest
from .save_replan import authority
from .report_composition import _conclusion_inputs, _file_digest, input_identity


class Unavailable(Conflict):
    def __init__(self, status, reason):
        super().__init__(reason)
        self.status = status


@dataclass(frozen=True)
class Inputs:
    snapshot: tuple
    editor: dict
    drafts: dict
    chapters: list
    excluded: list
    conclusions: tuple
    input_id: str
    file_name: str
    authority: str
    result_stamp: str = ''


def _check_recovery(service, state):
    try:
        journal = service.assets.worksheet_publication(state.project_id, state.revision)
        pending = journal.read() is not None
    except (ValueError, OSError) as exc:
        raise Unavailable('recovery_required', str(exc)) from exc
    if pending or (state.delivery and state.delivery['status'] != 'completed') or (
            service.delivery.receipts.active(state.project_id)
            or service.worksheet().store.delivery_unfinished(state.project_id)):
        raise Unavailable('recovery_required', 'Resolve the interrupted publication or delivery before saving.')


def _photo_sources(service, state, edit):
    """Bind each complete group to its actual bytes. Never infer a missing upload's position by name."""
    _validate(state, edit)
    request, files = edit['request'], edit.get('files', [])
    groups = (request.get('photo_plan') or {}).get('groups', [])
    legacy = request.get('photos') or []
    selections = [legacy] if legacy else [group['photos'] for group in groups]
    indexes = {p['file_index'] for photos in selections for p in photos if p.get('file_index') is not None}
    issues, signatures = {}, []
    if edit.get('missing_photos') or indexes != set(range(len(files))):
        issues[None] = 'Reselect the original photos. Cannot verify the upload positions.'
    for i, photos in enumerate(selections):
        try:
            # Keep the original chapter validator and retained-source role / byte checks.
            fragment = request if legacy else dict(request, photo_plan=dict(groups=[groups[i]]))
            signatures.append(chapter_inputs(service, state, [dict(edit, request=fragment)]))
            for photo in photos:
                index = photo.get('file_index')
                if index is not None and not issues.get(None):
                    if not files[index].get('content'):
                        raise Conflict('Reselect the original photo. A filename or checksum is not a photo.')
                    _file_digest(files[index])
        except (LookupError, ValueError, OSError) as error:
            issues[i] = str(error)
    # Hash even the unavailable inputs so restoring a file always expires the old plan.
    return dict(edit, photo_issues=issues), (digest(edit), signatures, list(issues.items()))


def _chapter_sources(service, state, changes):
    accepted, excluded, signatures = [], [], []
    for index, edit in enumerate(changes):
        request = edit['request']
        try:
            if edit.get('state', 'current') not in ('current', 'retained'):
                if (edit['kind'] == 'equipment' and edit.get('state') == 'stale'
                        and request.get('catalog_period') is not None):
                    raise Conflict('Check equipment again in Chapter 7 for the current Dates Tested and workbook.')
                raise Conflict('Reconcile or recover this chapter input before using it.')
            if edit['kind'] == 'equipment' and request.get('equipment_rows') and equipment_review.needs_catalog(
                    request['report_ids'], request['equipment_rows']):
                equipment_review.check_draft_period(service, state, changes, request.get('catalog_period'))
            if request.get('review') is not None:
                raise Conflict('Use the separate conclusion review workflow to verify these results.')
            if edit['kind'] == 'revision' and request.get('mode') != 'initial':
                raise Conflict('Use the separate revision workflow.')
            if (edit['kind'] == 'sample' and edit.get('missing_photos')
                    and not request.get('photos') and request.get('photo_plan') is None):
                # After a reload only the buffer and missing filenames may remain.
                edit = dict(edit, kind='chapter')
            if edit['kind'] in ('sample', 'group'):
                selection, signature = _photo_sources(service, state, edit)
                accepted.append((index, selection))
                signatures.append(signature)
                continue
            if edit['kind'] == 'chapter' and edit.get('missing_photos'):
                signature = chapter_inputs(service, state, [edit])
                accepted.append((index, dict(edit, photo_issues={None: 'Reselect the missing sample photos.'})))
                signatures.append((signature, digest(edit)))
                continue
            elif edit.get('missing_photos') or any(not f.get('content') for f in edit.get('files', ())):
                raise Conflict('Reselect the original photo. A filename or checksum is not a photo.')
            signature = chapter_inputs(service, state, [edit])
            files = [(p['name'], _file_digest(p)) for p in edit.get('files', ())]
        except (ValueError, LookupError, OSError) as exc:
            excluded.append(dict(kind=edit['kind'], index=index, reason=str(exc), status='unavailable'))
            signatures.append(digest(edit))
        else:
            signatures.append((signature, dict(edit, files=files)))
            accepted.append((index, edit))
    return accepted, excluded, signatures


def capture(preparation, project, editor):
    """Called again in a new read session before accepting a preview or handing off a plan."""
    service = preparation.authoring
    state = service.repository.get(project)
    if state.project_id != project:
        raise Unavailable('blocked', 'Check the project identity.')
    _check_recovery(service, state)
    release = service.live.release(state)
    if release['protected']:
        raise Unavailable('protected', release['protection_reason'])
    snapshot = _snapshot(preparation, project)
    state, live, matrix, _, _ = snapshot
    if live.get('busy') or (live['status'] == 'preparing' and not live.get('can_create')):
        raise Unavailable('blocked', live.get('message') or 'Check access to the current report.')
    ws = service.worksheet()
    if reason := ws._protection(project):
        raise Unavailable('protected', reason)
    # A proposed long display name cannot replace the retained document identity.
    name = state.outputs[-1]['artifact']['file_name'] if live.get('internal') else live.get('file_name')
    if live['status'] == 'new':
        context = service.project_context(project)
        name = service.live.filename(service.read_information(project, context).report)
    from .internal_state import destination as save_destination
    destination = save_destination(service, state, name)
    editor = deepcopy(editor)
    chapters, excluded, sources = _chapter_sources(service, state, editor.get('chapters', []))
    conclusions = _conclusion_inputs(service, state)
    # The same P2 identity includes project context, original, Matrix, worksheet,
    # coverage and specification. An unavailable photo excludes only its own edit.
    binding = dict(editor, chapters=[])
    if editor.get('mode') == 'save':
        # The chapter 6 reader unmounts when navigating. Its optional CAS
        # token is checked below, but the worksheet authority itself is bound
        # by the snapshot and drafts, regardless of the currently visible tab.
        binding.pop('token', None)
        # Optional UI guards; drafts below already bind every persisted row.
        binding.pop('worksheet_versions', None)
    identity = input_identity(service, snapshot, binding, conclusions)
    store = getattr(service, 'measurement_store', None)
    drafts = {}
    if matrix:
        drafts = measurement_summary.recover_plan(ws, store, matrix) if store else ws.recover_plan(matrix)
        if not drafts['editable']:
            raise Unavailable('protected', drafts['reason'])
    if editor.get('mode') == 'save':
        if live['status'] == 'preparing' and (
                editor.get('worksheet_review', '') != live.get('worksheet_review', '')
                or editor.get('creation_review', '') != live.get('creation_review', '')):
            raise Conflict('The project or confirmed results changed. Refresh before creating the report.')
        versions = editor.get('worksheet_versions')
        if versions is not None:
            from .delivery_scope import step_key
            if sorted((step_key(r), r['version']) for r in versions) != sorted(
                    (step_key(r), r['version']) for r in drafts.get('rows', ())):
                raise Conflict('The worksheet changed in another window. Reload before saving.')
        # A current-content preview uses the exact versions above. It cannot adopt a signed row.
        if (matrix and live['status'] == 'current' and editor.get('token')
                and not (editor.get('current_content') and versions is not None)):
            from .worksheet_adoption import project_drafts
            adoption = project_drafts(ws, deepcopy(drafts), state=state).get('adoption') or {}
            if editor['token'] != adoption.get('token'):
                raise Conflict('The worksheet changed. Refresh the current results before saving.')
    base = authority(service, snapshot, conclusions, drafts, destination, editor, sources)
    proof = [identity, sources, excluded, drafts, state.live, destination, base]
    result_stamp = ''
    if editor.get('current_content'):
        from .current_projection import result_identity
        result_stamp = result_identity(service, state)
        proof.append(result_stamp)
    return Inputs(snapshot, editor, drafts, chapters, excluded, conclusions, digest(proof), name, base, result_stamp)


def verify_input(preparation, project, editor, input_id, *, changed='Editor or report changed. Discard the previous projection.'):
    current = capture(preparation, project, editor)
    if current.input_id != input_id:
        raise Conflict(changed)
    state, live, _, _, _ = current.snapshot
    if live['status'] != 'new':
        from .live import latest
        preparation.authoring.assets.read(project, latest(state))
