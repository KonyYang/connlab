"""Prepare the same Matrix tables for chapter reads and edits as for ordinary output."""
from dataclasses import dataclass, replace
from hashlib import sha256

from backend.domain.report_authoring import ReportAuthoringConflict
from backend.infrastructure.office.report_authoring.project_word import project_matrix_tables
from .internal_state import generated_tables
from .live import latest


def edits_summary(state, request):
    if 'chapters' in request:
        return True
    chapters = (state.live or {}).get('content', {}).get('chapters', ())
    return any(c['number'] in (4, 5) and c['id'] == request['chapter_id'] for c in chapters)


@dataclass(frozen=True)
class SummaryBase:
    data: bytes
    chapters: list
    generated: dict

    def check_request(self, request):
        current = {b['id'] for c in self.chapters if c['number'] in (4, 5)
                   for b in c['blocks'] if b['kind'] == 'table'}
        for section in request.get('chapters', [request]):
            if any(edit.get('rows') is not None and edit['id'] not in current for edit in section['edits']):
                raise ReportAuthoringConflict('The Matrix table changed. Reload the current table before editing.')

    def for_save(self, state):
        # This temporary comparison input stays inside the request. persist() copies
        # only the resulting cell ownership into the current workspace.
        reference = self.generated, dict(chapters=self.chapters)
        return replace(state, live=dict(state.live, _summary_base=reference))


def report_plan_blocker(state):
    generated = generated_tables(state)
    if not generated or 6 not in generated['chapters']:
        return 'Plan edits require a generated Chapter 6 table. Review the current report in Report Editor.'
    for n, field in ((4, 'sequence_cells'), (5, 'method_cells')):
        if n not in generated['chapters'] and not generated.get(field):
            return f'Review the custom Chapter {n} layout before applying a plan change.'
    from .internal_state import blank_result_grid
    if not blank_result_grid(state):
        return 'Keep the existing Chapter 6 results. Review the generated table before changing the plan.'
    return ''


def report_coordinates(state):
    return dict(report_revision=state.revision,
                report_output_id=state.outputs[-1]['output_id'] if state.outputs else '')


def check_plan_source(service, project, change):
    """Compare the exact report read by the editor while holding the Matrix write reservation."""
    state = service.repository.get(project)
    if any(change.get(key) != value for key, value in report_coordinates(state).items()):
        raise ReportAuthoringConflict('The report changed. Keep your edits and review the latest chapters.')
    if reason := report_plan_blocker(state) or service.live.protection(project):
        raise ReportAuthoringConflict(reason)


def check_plan_projection(service, project):
    """Reject a conflicting authored cell inside the same transaction as the plan edit."""
    state = service.repository.get(project)
    if reason := report_plan_blocker(state) or service.live.protection(project):
        raise ReportAuthoringConflict(reason)
    from backend.application.confirmed_matrix_test_record_preview_service import project_confirmed_matrix

    context = service.project_context(project)
    info = service.read_information(project, context)
    # The normal report information reader deliberately uses its own connection.
    # It cannot see an uncommitted plan, so bind only its non-Matrix fields here.
    snapshot = service.worksheet().matrices.get_active_by_project(project)
    groups = tuple(replace(g, scoped_methods=True) for g in project_confirmed_matrix(snapshot).groups)
    info = replace(info, report=replace(info.report, groups=groups))
    current_summary(service, state, context, information=info, strict=True)
    return report_coordinates(state)


def current_summary(service, state, context, *, information=None, source=None, strict=False):
    generated = generated_tables(state)
    if not generated or 6 not in generated['chapters'] or not context.get('matrix_id') or not service.read_information:
        return None
    info = information or service.read_information(state.project_id, context)
    if info.table_signature == generated['signature'] or not service.worksheet().matrices.is_current_copy(context['matrix_id']):
        return None
    if any(n not in generated['chapters'] and not generated.get(field)
           for n, field in ((4, 'sequence_cells'), (5, 'method_cells'))):
        return None
    groups = state.live['content'].get('groups')
    if not groups or any(len(row) != 6 or any(row[4:]) for group in groups for row in group['rows']):
        return None
    data = source if source is not None else service.assets.read(state.project_id, latest(state))
    remapped = dict(generated, signature=info.table_signature)
    try:
        data = project_matrix_tables(data, service.assets.approved_template(), info.report, generated, remap=remapped)
    except ReportAuthoringConflict:
        if strict:
            raise
        # Keep the original editable for correction of orphaned or conflicting
        # cells. The output path still reports the exact conflict.
        return None
    return SummaryBase(data, service.report_chapters(data), remapped)


def current_result_tables(service, state, *, source=None):
    """Check specialist input against the same generated blank grid as the output candidate."""
    from .internal_state import blank_result_grid
    if not blank_result_grid(state):
        return None
    projected = current_summary(service, state, service.project_context(state.project_id),
                                source=source, strict=True)
    if projected:
        return service.read_worksheet(projected.data)
    return None


def chapter_source(service, state, context, request):
    if edits_summary(state, request) and (base := current_summary(service, state, context)):
        base.check_request(request)
        candidate = replace(latest(state), sha256=sha256(base.data).hexdigest(), size_bytes=len(base.data))
        return base.for_save(state), service.assets.stage_report(state.project_id, candidate, base.data)
    return state, None
