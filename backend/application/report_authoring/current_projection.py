"""Build the same editor view for preview and explicit output, never for an approval."""
from dataclasses import dataclass
from hashlib import sha256
from typing import Callable

from backend.application.matrix_step_output_fields import report_step_numbers
from backend.domain.group_progress import FINISHED_OUTCOMES, step_progress
from backend.domain.report_authoring import ReportAuthoringConflict as Conflict, report_draft_file_name
from backend.infrastructure.office.report_authoring.report_watermark import WordReportWatermark

from . import retest_evidence, save_inputs, worksheet_coverage
from .current_results import authored_ordinary_entry, supports_ordinary_entry
from .delivery_scope import step_key
from .detail_parents import retained_workspace
from .internal_state import blank_result_grid, is_internal
from .ordinary_history import ordinary_confirmation
from .project_information import digest
from .result_templates import missing_reading, result_templates
from .save_plan import _check_summary_tables, _construct
from .save_results import include_receipt_values
from .status_evidence import _verdict, step_evidence
from .step_execution import read_execution
from .worksheet_adoption import _cells, _compatible, _index, _key, matches_table, saved_row_index
from .worksheet_drafts import _target, authored_fields


def result_identity(service, state):
    """An uncommitted body edit, execution change or retest can outdate an otherwise identical report."""
    project = state.project_id
    context = service.project_context(project)
    matrix = context.get('matrix_id')
    if not matrix:
        return digest([project, None])
    ws = service.worksheet()
    return digest([project, matrix, ws._review_token(ws._plan(project, matrix)),
                   worksheet_coverage.stamp(service, state, context),
                   ws.store.merge_facts(project, matrix)])


class OutputStepReview(Conflict):
    """Only an unambiguous physical row can offer a jump back to the editor."""

    def __init__(self, plan, group, step, reason):
        super().__init__(f"Group {group['label']} · Step {step['token']} · {reason}")
        self.target = dict(matrix_id=plan['matrix_id'], group_id=group['id'],
                           row_id=step['row_id'], step_token=step['token'])


def _check_omissions(inputs, info, cells, drafts):
    """Never claim old text is the latest. A review flag alone need not block a matching draft."""
    plan = inputs.snapshot[2]
    for notice in info['excluded']:
        if notice['kind'] != 'worksheet' or not plan:
            raise Conflict(notice['reason'])
        group, step = _target(plan, notice)
        entry = cells.get(_key(group, step))
        draft = drafts.get(step_key(notice))
        if (notice['status'] in {'editing', 'figure_pending', 'protected_row'} or not draft or not entry
                or _cells(draft) != entry[2] or not _compatible(step, entry)):
            raise OutputStepReview(plan, group, step, notice['reason'])


def _confirmed(fact, evidence):
    if fact.get('confirmation_issue') or evidence.get('review_required'):
        return False
    if evidence.get('not_applicable'):
        return True
    return bool(fact.get('effective_tested') and (evidence.get('verified_pass') or evidence.get('verified_fail')))


def _execution_rows(inputs, read):
    """Use only the current execution. A cancelled test retains its text in the editor."""
    plan = inputs.snapshot[2]
    limits = retest_evidence.completed_steps(read.management, plan['matrix_id'])
    linked = read.linked | {step_key(row) for row in inputs.drafts.get('measurements', ())}
    facts = {step_key(row): row for row in read.current['rows']}
    rows = {}
    for draft in inputs.drafts['rows']:
        key = step_key(draft)
        if draft.get('execution_details'):
            group, step = _target(plan, draft)
            if key in linked or key in limits or draft.get('decision'):
                raise OutputStepReview(plan, group, step, 'Check the evidence linked to these execution details.')
            rows[key] = draft
            continue
        historical = ordinary_confirmation(draft)
        if (not draft.get('decision') and draft.get('quick_issue')
                and (draft.get('historical_decision') or {}).get('version') == draft['version']):
            # A held original revision may carry the old current_execution flag. It is not a new edit.
            continue
        _, step = _target(plan, draft)
        manual = key not in limits and authored_ordinary_entry(step, draft)
        if (key in linked or draft.get('temperature_basis') or draft.get('measurement_id')
                or not historical and (draft.get('decision') or not (draft.get('current_execution') or manual))):
            continue
        if historical:
            if key in limits or step.get('metrics'):
                continue
            # select_rows checks the original receipt on the actual table before projecting these cells.
            draft = dict(draft, decision=None, quick_issue=None, body_fields={'result': 'set', 'comment': 'set'})
        # A partially filled format is recoverable in the editor only. An
        # unchecked historical DWV phrase must not assert an observation.
        if (not draft.get('excluded_from_execution') and
                (missing_reading(step, draft['result']) or not facts[key]['effective_tested'] and result_templates(step))):
            rows[key] = dict(draft, result='', comment='')
            continue
        # Explicit partial coverage can itself prevent Visual classification.
        # Keep the same exclusion from output even in that case.
        if not supports_ordinary_entry(step) and facts[key]['restriction'] not in ('incomplete', 'conflict'):
            continue
        if draft.get('excluded_from_execution'):
            # Only the applicability marker is public. Keep the original cells and reason in the editor.
            draft = dict(draft, result='', comment='N/A')
        elif (not facts[key]['effective_tested'] or draft.get('suggestion_id')
              or key in limits and draft['version'] <= limits[key]['version']):
            draft = dict(draft, result='', comment='')
        else:
            # Baseline text sent with a partial edit is not itself an adopted result.
            fields = authored_fields(draft)
            draft = dict(draft, **{field: '' for field in ('result', 'comment') if field not in fields})
            if not draft['result'].strip() and _verdict(draft['comment']) in ('pass', 'accept'):
                draft['comment'] = ''
        rows[key] = draft
    return rows


def _complete(row, fact, evidence):
    # Done acknowledges the entry. Only a finished Workbench outcome and
    # both authored cells can supply an ordinary report row.
    if not evidence.get('current_result') or not {'result', 'comment'} <= authored_fields(row).keys():
        return False
    for value in _cells(row):
        if (value.strip().casefold().rstrip('.。') in ('', 'pending', 'pending*', 'on-going', 'ongoing')
                or _verdict(value) == 'not_applicable'):
            return False
    return step_progress(fact | evidence, ordinary=True) in FINISHED_OUTCOMES


def _check_measurement_verdicts(plan, status, read_cells):
    cells = None
    for (group_id, row_id, token), evidence in status.items():
        if not (evidence.get('linked') and evidence.get('verified_fail')):
            continue
        group, step = _target(plan, dict(group_id=group_id, row_id=row_id, step_token=token))
        if cells is None:
            cells = read_cells()
        entry = cells.get(_key(group, step))
        if not matches_table(step, entry):
            raise OutputStepReview(plan, group, step, 'Check the Chapter 6 row for the failed measurement.')
        if _verdict(entry[2][1]) in ('pass', 'accept'):
            raise OutputStepReview(plan, group, step,
                                   'The linked measurement failed. Compare this result and Comment with its evidence.')


def check_retained_results(service, project, matrix, content, drafts):
    ws = service.worksheet()
    plan = ws._plan(project, matrix)
    status, _ = step_evidence(ws, service.measurement_store, plan, drafts=drafts)
    from functools import cache

    @cache
    def cells():
        return _index(*service.read_worksheet(content))

    _check_measurement_verdicts(plan, status, cells)
    historical = [draft for draft in drafts if not status[step_key(draft)]['linked'] and (
        ordinary_confirmation(draft) or authored_ordinary_entry(_target(plan, draft)[1], draft))]
    if historical:
        read = read_execution(ws, project, matrix)
        facts = {step_key(row): row for row in read.current['rows']}
        for draft in historical:
            key = step_key(draft)
            group, step = _target(plan, draft)
            evidence = status[key]
            entry = cells().get(_key(group, step))
            if (not evidence.get('current_result') or not _compatible(step, entry) or _cells(draft) != entry[2]
                    or step_progress(facts[key] | evidence, ordinary=True) not in FINISHED_OUTCOMES):
                raise OutputStepReview(plan, group, step, 'Check the current Done, Result and Comment in Chapter 6.')


def _unconfirmed(service, inputs, info, data, read, current_rows):
    """Reuse the Workbench decisions and physical row matcher. Never infer Pass from a string."""
    plan = inputs.snapshot[2]
    drafts = {step_key(row): row for row in inputs.drafts.get('rows', [])}
    cells = _index(*service.read_worksheet(data)) if plan else {}
    _check_omissions(inputs, info, cells, drafts)
    if not plan:
        return True, {}
    ws = service.worksheet()
    previous = ws.store.unresolved_signed_failures(plan['project_id'], plan['matrix_id'], current_rows.values())
    status, uncertain = step_evidence(ws, service.measurement_store, plan, drafts=read.drafts,
                                      linked=read.linked, previous_failures=previous, management_events=read.management)
    _check_measurement_verdicts(plan, status, lambda: cells)
    pending = {step_key(row) for row in [*info['body_review'], *info['excluded']]}
    pending.update(step_key(row) for row in info['targets'] if row.get('body_only'))
    working = uncertain or not read.current['rows'] or bool(info['body_conflicts'])
    state = inputs.snapshot[0]
    original = saved_row_index(state.live['content']) if retained_workspace(state) else {}
    written = {}
    for fact in read.current['rows']:
        key = step_key(fact)
        group, step = _target(plan, fact)
        entry = cells.get(_key(group, step))
        evidence = status[key]
        if key in current_rows:
            row = current_rows[key]
            if not matches_table(step, entry) or _cells(row) != entry[2]:
                raise OutputStepReview(plan, group, step, 'Check the current Chapter 6 result and destination.')
            if row.get('execution_details'):
                if not blank_result_grid(state) and not _compatible(step, entry):
                    prior = original.get(_key(group, step))
                    if not row.get('detail_origin') or not prior or entry[:2] != prior[:2]:
                        raise OutputStepReview(plan, group, step, 'Check the conditions and samples for these details.')
                    # An explicitly compared older condition is not evidence that today's plan was met.
                    working = True
                if evidence['linked']:
                    raise OutputStepReview(plan, group, step, 'Review the existing measurement and execution details.')
                if (evidence.get('requires_original') or not row['done'] or not fact.get('effective_tested') or fact.get('confirmation_issue')
                        or evidence['review_required']):
                    working = True
                continue
            excluded = row.get('excluded_from_execution') and fact['restriction'] == 'not_applicable'
            if (not fact.get('confirmation_issue') and not evidence['linked']
                    and (excluded or _complete(row, fact, evidence))):
                continue
            working = True
            if any(entry[2]):
                written[_key(group, step)] = {name: row[name] for name in ('result', 'comment') if row[name]}
            continue
        if (key not in pending and _confirmed(fact, evidence) and _compatible(step, entry)
                and (any(entry[2]) or evidence.get('not_applicable'))):
            continue
        working = True
        # Mark authored cells only. For professional rows require explicit
        # provenance, never infer an edit from the projected measurement.
        draft = drafts.get(key)
        if draft and _compatible(step, entry) and _cells(draft) == entry[2]:
            professional = key in read.linked or step.get('metrics')
            fields = draft.get('body_fields', {}) if professional else authored_fields(draft)
            values = {name: draft[name] for name in ('result', 'comment') if name in fields and draft[name]}
            if values:
                written[_key(group, step)] = values
    return working, written


def _expand_details(service, state, matrix, rows, data, written):
    from .detail_outcomes import checked_detail, output_values
    from .detail_parents import detail_blocker
    # Resolve every reading and evidence reference against its original Matrix token
    # before numbering the disposable Chapter 6 output. Never renumber a retained body.
    numbers = {}
    for group in matrix['groups'] if matrix else ():
        aliases = report_step_numbers(group['rows'])
        for step in group['rows']:
            if step['token'] in aliases:
                numbers[_key(group, step)] = aliases[step['token']]
    expansions, options = {}, None
    for draft in rows.values():
        if not draft.get('execution_details'):
            continue
        group, step = _target(matrix, draft)
        if reason := detail_blocker(state):
            raise OutputStepReview(matrix, group, step, reason)
        key = _key(group, step)
        if key in expansions:
            raise OutputStepReview(matrix, group, step, 'Check the duplicate Chapter 6 step.')
        entries = [checked_detail(dict(item), step) for item in draft['execution_details']]
        if any(item.get('references') for item in entries):
            from .detail_references import catalog, check_manual_numbers, resolve_references
            if options is None:
                options = catalog(state, service.measurement_store, chapters=service.report_chapters(data))
            try:
                resolve_references(options, entries)
            except Conflict as exc:
                raise OutputStepReview(matrix, group, step, str(exc)) from exc
            for item, original in zip(entries, draft['execution_details'], strict=True):
                if check_manual_numbers(item, original.get('references', ())) and original['outcome'] != 'review':
                    raise OutputStepReview(matrix, group, step, item['issue'])
        values = []
        for i, item in enumerate(entries, 1):
            token = f"{numbers.get(key, step['token'])}-{i}"
            result, comment = output_values(item)
            values.append([token, item['test'], item['requirement'], item['description'], result, comment])
            if item['outcome'] in ('pending', 'ongoing'):
                written[key[0], token] = dict(result=result, comment=comment)
        expansions[key] = values
    if numbers and blank_result_grid(state):
        for key, number in numbers.items():
            if key in written:
                written[key[0], number] = written.pop(key)
        return service.expand_worksheet_details(data, expansions, numbers=numbers)
    return service.expand_worksheet_details(data, expansions) if expansions else data


def project(preparation, project_id, editor):
    """Render from verified chapters and draft rows; publish no body, result or delivery receipt."""
    inputs = save_inputs.capture(preparation, project_id, editor)
    service = preparation.authoring
    state, _, matrix, _, _ = inputs.snapshot
    if not is_internal(state):
        raise Conflict('Open the current draft in Report Editor first.')
    service.live.require_migrated_content(state)
    if editor.get('worksheet'):
        raise Conflict('Finish saving the current worksheet inputs before previewing.')
    read = read_execution(service.worksheet(), project_id, matrix['matrix_id']) if matrix else None
    current_rows = _execution_rows(inputs, read) if read else {}
    data, info, _, comparison, summary = _construct(preparation, inputs, current_rows=current_rows)
    if current_rows:
        # An ordinary report never supplies a release receipt, even when its text was saved before.
        info['projection_only'] = True
    include_receipt_values(inputs, comparison, info)
    working, written = _unconfirmed(service, inputs, info, data, read, current_rows)
    if summary is not None:
        _check_summary_tables(service.report_chapters(data), summary)
    data = _expand_details(service, state, matrix, current_rows, data, written)
    if working:
        data = WordReportWatermark.working_copy(data, unconfirmed=written)
        info['file_name'] = report_draft_file_name(info['file_name'])
    info.update(working_copy=working, document_sha256=sha256(data).hexdigest(), result_stamp=inputs.result_stamp)
    return data, info


@dataclass(frozen=True)
class OutputView:
    """Bind an inspection and its original request, but never require a new render to check a receipt."""
    open_preparation: Callable
    versions: list | None

    def editor(self, expected):
        return dict(mode='save', action='none', expected_revision=expected, worksheet_versions=self.versions,
                    current_content=True, chapters=[], worksheet=[])

    def render(self, project_id, expected):
        with self.open_preparation() as preparation:
            return project(preparation, project_id, self.editor(expected))

    def verify(self, project_id, expected, input_id):
        with self.open_preparation() as preparation:
            save_inputs.verify_input(preparation, project_id, self.editor(expected), input_id,
                                     changed='The report or results changed. Check the latest entries and generate again.')

    def request(self, target_review):
        return digest([target_review, self.versions])
