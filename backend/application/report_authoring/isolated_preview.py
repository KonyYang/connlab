"""Project Word layout preview. A PDF is never a publication or a review receipt."""
from hashlib import sha256
from time import perf_counter
from uuid import uuid4

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from backend.shared.office_trace import event, phase, policy, trace_scope

from . import worksheet_publish
from .internal_state import uses_report_content
from .live import latest
from .project_information import digest
from .worksheet_adoption import creation_ticket
from .worksheet_coverage import stamp


def _check_cancel(cancel):
    if cancel is not None and cancel.is_set():
        event('cancelled', status='failed')
        raise ValueError('Word preview cancelled.')


class DiagnosticReportUnavailable(ValueError):
    """No current report exists for the independent existing-file comparison."""


def _report_state(preparation, project_id):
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
    return state, context, live


def _snapshot(preparation, project_id):
    service = preparation.authoring
    state, context, live = _report_state(preparation, project_id)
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
        if uses_report_content(state):
            try:
                template_sha = sha256(service.assets.approved_template()).hexdigest()
            except (ValueError, OSError):
                template_sha = None
            identity = (*identity, template_sha)
    return state, live, plan, identity, digest([facts, identity])


def _base(preparation, snapshot, *, require_matrix=True):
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

    if policy('channel') == 'report_preview':
        fingerprint = sha256(data).hexdigest()
        event('source_document', source_document_sha256=fingerprint, source_mode=status)
        if policy('diagnostic_candidate'):
            # Preserve the exact pre-composition bytes, including a newly generated draft.
            info['source_document_sha256'] = fingerprint
    reason = live.get('protection_reason') or ws._protection(project_id)
    if reason or live.get('busy') or (require_matrix and plan is None):
        # Never turn a read-only view into an offer to apply changes.
        info.update(mode='source_only', reason=reason or live.get('message') or 'No confirmed Matrix.')
    return data, info


def _project(preparation, snapshot):
    state, live, plan, _, _ = snapshot
    project_id, status = state.project_id, live['status']
    ws = preparation.authoring.worksheet()
    data, info = _base(preparation, snapshot)
    if info['mode'] == 'source_only':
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

    def validate(self, project_id, input_id, *, composition=None):
        if composition and composition['mode'] == 'save':
            from .save_inputs import verify_input
            with self.open_preparation() as preparation:
                verify_input(preparation, project_id, composition, input_id)
            return
        with self.open_preparation() as preparation:
            snapshot = _snapshot(preparation, project_id)
            state, live, _, _, current = snapshot
            if composition is not None:
                from .report_composition import input_identity
                current = input_identity(preparation.authoring, snapshot, composition)
            if current != input_id:
                raise Conflict('Preview inputs changed. Reload the report and preview again.')
            # A retained draft can be lost independently of its immutable SQL metadata.
            if live['status'] != 'new':
                preparation.authoring.assets.read(project_id, latest(state))

    def diagnostic_source(self, project_id):
        """Read only an existing current report. Never create, refresh or publish a file."""
        with self.open_preparation() as preparation:
            # P2 must remain independent of the worksheet and candidate builder.
            with phase('report_identity'):
                state, _, live = _report_state(preparation, project_id)
            if live['status'] != 'current':
                raise DiagnosticReportUnavailable('Select a project with a current internal report.')
            with phase('existing_report'):
                source = latest(state)
                data = preparation.authoring.assets.read(project_id, source)
                fingerprint = sha256(data).hexdigest()
                structured = uses_report_content(state)
                if not structured and fingerprint != source.sha256:
                    raise Conflict('The retained report does not match the current document.')
                event('candidate_docx', input_id=digest([source.source_id, fingerprint]),
                      candidate_source='current', builder='saved_content' if structured else 'retained_document',
                      source_document_sha256=fingerprint, candidate_document_sha256=fingerprint)
                return data

    def diagnostic_candidate(self, project_id):
        """Use the normal save planner with persisted inputs and no browser-only edits."""
        with phase('request_input'), self.open_preparation() as preparation:
            state, live, matrix, _, _ = _snapshot(preparation, project_id)
            source = latest(state) if live['status'] != 'new' else None
            composition = dict(mode='save', action='none', expected_revision=state.revision,
                               matrix_id=matrix['matrix_id'] if matrix else None,
                               output_id=source.source_id if source else None,
                               output_sha256=source.sha256 if source else None,
                               creation_review=live.get('creation_review', ''),
                               worksheet_review=live.get('worksheet_review', ''),
                               chapters=[], worksheet=[], worksheet_versions=None, reason='', token='')
        with trace_scope(channel='report_preview', diagnostic_candidate=True):
            data, info, _ = self._candidate(project_id, composition)
        return data, info, composition

    def _candidate(self, project_id, composition):
        mode = composition['mode'] if composition is not None else 'project'
        builder = 'plan_report' if mode == 'save' else 'compose_report' if composition is not None else 'project'
        with phase(builder, preview_composition_mode=mode), self.open_preparation() as preparation:
            renderer = preparation.authoring.document_review.renderer
            if mode == 'save' and composition.get('current_content'):
                from .current_projection import project
                data, info = project(preparation, project_id, composition)
                info['mode'] = 'save'
            elif mode == 'save':
                from .save_plan import plan_report
                data, info = plan_report(preparation, project_id, composition)
                if data is None:
                    event('plan_unavailable', plan_status=info['status'])
                    raise Conflict(info['reason'])
                info['mode'] = 'save'
            else:
                current = _snapshot(preparation, project_id)
                if composition is None:
                    data, info = _project(preparation, current)
                else:
                    from .report_composition import compose_report
                    data, info = compose_report(preparation, current, composition)
        if not policy('diagnostic_candidate'):
            event('candidate_docx', input_id=info['input_id'], builder=builder, preview_composition_mode=mode,
                  candidate_source=info.get('source_mode', info.get('mode')),
                  candidate_document_sha256=sha256(data).hexdigest())
        return data, info, renderer

    def render(self, project_id, *, cancel=None, composition=None):
        with trace_scope(channel='report_preview', preview_id=policy('preview_id') or uuid4().hex):
            start = perf_counter()
            _check_cancel(cancel)
            data, info, renderer = self._candidate(project_id, composition)
            _check_cancel(cancel)
            built = perf_counter()
            if renderer is None:
                event('renderer_unavailable', status='failed')
                raise ValueError('Microsoft Word preview is not configured on this computer.')
            pdf = renderer.render(data, review={}, cancel=cancel)
            rendered = perf_counter()
            _check_cancel(cancel)
            with phase('post_render_validate', input_id=info['input_id']):
                self.validate(project_id, info['input_id'], composition=composition)
            _check_cancel(cancel)
            if composition is not None:
                info['timing_ms'] = dict(compose=round(1000 * (built - start)),
                                         render=round(1000 * (rendered - built)),
                                         validate=round(1000 * (perf_counter() - rendered)))
            return {**info, 'document_sha256': sha256(data).hexdigest(),
                    'content': pdf['content'], 'page_count': pdf['page_count']}
