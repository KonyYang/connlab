"""Project Word layout preview. A PDF is never a publication or a review receipt."""
from hashlib import sha256

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict

from . import worksheet_publish
from .live import latest
from .project_information import digest
from .worksheet_adoption import creation_ticket
from .worksheet_coverage import stamp


def _check_cancel(cancel):
    if cancel is not None and cancel.is_set():
        raise ValueError('Word preview cancelled.')


def _snapshot(preparation, project_id):
    service = preparation.authoring
    state = service.repository.get(project_id)
    context = service.project_context(project_id)
    live = service.live.status(state, context=context)
    if live['status'] not in ('current', 'preparing', 'new'):
        raise Conflict(live.get('message') or 'Review the current Word source before previewing.')
    binding = state.live or {}
    if (live.get('replacement_pending') or live.get('creation_replace_sha256')
            or binding.get('replacement') or binding.get('selected_legacy')):
        raise Conflict('Resolve the template replacement or file selection before previewing.')
    matrix = context.get('matrix_id')
    ws = service.worksheet()
    plan = ws._plan(project_id, matrix) if matrix else None
    # Include unsigned edits as well as B1's adoption inputs. A signature can
    # change without a new report revision, and vice versa.
    facts = [project_id, state.revision, context, live, ws._review_token(plan) if plan else None,
             stamp(service, state, context), ws._protection(project_id)]
    if live['status'] == 'new':
        identity = preparation.initial_identity(project_id, state.revision)
    else:
        source = latest(state)
        identity = (source.source_id, source.sha256)
    return state, live, plan, identity, digest([facts, identity])


def _project(preparation, snapshot):
    state, live, plan, identity, input_id = snapshot
    project_id = state.project_id
    service = preparation.authoring
    ws = service.worksheet()
    status = live['status']
    info = dict(input_id=input_id, project_id=project_id, revision=state.revision,
                matrix_id=plan['matrix_id'] if plan else None, targets=[], excluded=[],
                mode='initial' if status == 'new' else status, draft=True,
                output_id=None if status == 'new' else latest(state).source_id)
    if status == 'new':
        data, generated_identity = preparation.preview_initial(project_id, state.revision)
        if generated_identity != identity:
            raise Conflict('Template or project facts changed. Preview again.')
    else:
        data = service.assets.read(project_id, latest(state))

    reason = live.get('protection_reason') or ws._protection(project_id)
    if reason or live.get('busy') or plan is None:
        # Never turn a read-only view into an offer to apply changes.
        info.update(mode='source_only', reason=reason or live.get('message') or 'No confirmed Matrix.')
        return data, info

    if status == 'current':
        plan, current, _, result = worksheet_publish._inputs(ws, project_id, plan['matrix_id'])
        if current.revision != state.revision or latest(current) != latest(state):
            raise Conflict('The report changed. Preview again.')
        manifest, projected, _ = worksheet_publish._build(
            ws, current, plan, result, result['adoption']['token'], None)
        return projected if projected is not None else data, {**info, **manifest}

    # A hypothetical template has no creation authority. Only an actual retained
    # draft can provide a ticket for the existing first-creation path.
    result = ws.recover_plan(plan)
    ticket = creation_ticket(ws, state, result)
    if status == 'preparing' and not live.get('can_create'):
        return data, dict(info, mode='source_only', reason=live.get('message'))
    content, records, scope = worksheet_publish.creation_projection(ws, state, plan, result, data, ticket)
    if status == 'preparing':
        if ticket and not records:
            info.update(mode='source_only', reason=worksheet_publish.NO_CREATION_MATCH)
        else:
            info.update(worksheet_review=ticket, creation_review=live.get('creation_review', ''))
    return content, {**info, **scope}


class IsolatedReportPreview:
    """Open a fresh read session for each snapshot. Hold no SQL session across Office."""

    def __init__(self, open_preparation):
        self.open_preparation = open_preparation

    def validate(self, project_id, input_id):
        with self.open_preparation() as preparation:
            state, live, _, _, current = _snapshot(preparation, project_id)
            if current != input_id:
                raise Conflict('Preview inputs changed. Reload the report and preview again.')
            # A retained draft can be lost independently of its immutable SQL metadata.
            if live['status'] != 'new':
                preparation.authoring.assets.read(project_id, latest(state))

    def render(self, project_id, *, cancel=None):
        _check_cancel(cancel)
        with self.open_preparation() as preparation:
            renderer = preparation.authoring.document_review.renderer
            if renderer is None:
                raise ValueError('Microsoft Word preview is not configured on this computer.')
            snapshot = _snapshot(preparation, project_id)
            data, info = _project(preparation, snapshot)
        _check_cancel(cancel)
        pdf = renderer.render(data, review={}, cancel=cancel)
        _check_cancel(cancel)
        self.validate(project_id, info['input_id'])
        _check_cancel(cancel)
        return {**info, 'document_sha256': sha256(data).hexdigest(),
                'content': pdf['content'], 'page_count': pdf['page_count']}
