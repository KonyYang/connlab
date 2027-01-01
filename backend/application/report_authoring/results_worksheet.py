"""Chapter 6 has a plan even without a Word. Neither read adopts files or results."""
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
import json

from backend.domain.confirmed_matrix_authority_models import ConfirmedMatrixSnapshot

from backend.application.confirmed_matrix_test_record_preview_service import project_confirmed_matrix
from backend.application.current_report_update_service import CurrentReportFileConflictError
from backend.application.matrix_step_output_fields import report_methods, report_results, report_step_numbers
from backend.application.test_report_template_resource import TestReportTemplateResourceError
from backend.domain.report_authoring import ReportAuthoringConflict, ReportTemplateContentConflict
from backend.domain.force_review_mapping import force_kind
from .resistance_targets import RESISTANCE, step_metrics
from backend.domain.results_worksheet import ENGAGEMENT_WORDINGS, current_inspection, inspection_intent, normal_inspection
from .result_templates import result_templates
from backend.domain.worksheet_sample_notes import step_sample_notes
from .first_report import check_folder, preparing
from .live import bound, latest


def worksheet_plan(matrices, project_id, *, read_transfer=None, include_templates=False):
    snapshot = matrices.get_active_by_project(project_id)
    if snapshot is None:
        raise LookupError('No confirmed Matrix.')
    plan = plan_for_snapshot(snapshot, read_transfer=read_transfer)
    if include_templates:
        # Menu content must not change the review token or the report identity.
        for group in plan['groups']:
            numbers = report_step_numbers(group['rows'])
            for row in group['rows']:
                if row['token'] in numbers:
                    row['display_number'] = numbers[row['token']]
                if choices := result_templates(row):
                    row['result_templates'] = choices
                    continue
                current = current_inspection(row)
                if options := current.get('current_observation_options'):
                    row['current_observation_options'] = options
                if not row['qualitative'] and current.get('normal_result'):
                    row['current_normal_result'] = current['normal_result']
                elif row['qualitative'] and not current.get('normal_result'):
                    row.pop('normal_result', None)
                    row.pop('normal_alternatives', None)
    return plan


def plan_for_snapshot(snapshot, *, read_transfer=None, execution_only=False):
    if execution_only:
        # A registry row without verifiable decisions needs Matrix wording, not
        # inspection suggestions or measurement targets. Never cache a partial plan.
        return _project_plan(snapshot, execution_only=True)[0]
    # Only the pure planning projection is reusable. The complete immutable
    # snapshot (including notes and overrides) must compare equal, never just
    # the project/version id. Read external prompts and decisions independently.
    if isinstance(snapshot, ConfirmedMatrixSnapshot):
        plan, shocks = deepcopy(_last_projection(snapshot))
    else:
        plan, shocks = _project_plan(snapshot)
    if shocks and read_transfer and (transfer := read_transfer()):
        for row in shocks:
            row['condition_review'] = (
                f'Application form: transfer time {transfer}. Verify the Matrix and the actual transfer time.'
            )
    return plan


@lru_cache(maxsize=1)
def _last_projection(snapshot):
    return _project_plan(snapshot)


def _project_plan(snapshot, *, execution_only=False):
    from .current_results import supports_current_result
    preview = project_confirmed_matrix(snapshot)
    allocations = {g.confirmed_group_id: g.sample_note for g in snapshot.groups if g.sample_note}
    groups = []
    shocks = []
    metrics_for = None if execution_only else step_metrics(snapshot)
    method_requirements = {} if execution_only else report_methods(preview.groups)
    for group in preview.groups:
        rows = []
        # Canonical identity uses the sequence, even if a source displays a leading zero.
        tokens = [str(step.sequence) + (step.suffix_note or '') for step in group.steps]
        group_note = allocations.get(group.steps[0].confirmed_group_id, '')
        notes = step_sample_notes(group_note, tokens)
        for step, fields, token, note in zip(group.steps, report_results(group), tokens, notes, strict=True):
            if metrics_for is None:
                rows.append(dict(row_id=step.confirmed_row_id, token=token, description=fields[3],
                                 method=step.method, condition=step.condition))
                continue
            intent = inspection_intent(step)
            criterion = intent.criterion if intent else ''
            row = dict(row_id=step.confirmed_row_id, token=token,
                       test=fields[1], requirement=fields[2], description=fields[3], qualitative=bool(criterion))
            metrics = metrics_for(step)
            if RESISTANCE.intersection(metrics):
                method_requirement = method_requirements[(step.test_item, step.method, step.condition)]
                if method_requirement != row['requirement']:
                    row['method_requirement'] = method_requirement
            # A stated insertion load alone does not turn a qualitative check into a measurement.
            if not criterion and force_kind(step) and not metrics:
                metrics = ['force']
            if metrics:
                row['metrics'] = metrics
            row['samples'] = group.sample_quantity_expression
            if step.method:
                row['method'] = step.method
            if criterion == 'environment':
                row['condition_review'] = 'Verify exposure conditions against the application form and the actual test.'
                if 'shock' in row['test'].lower() or '冲击' in row['test']:
                    row['condition_review'] = 'Check transfer time against the application form and the actual test.'
                    shocks.append(row)
            if step.condition:
                row['condition'] = step.condition
            if criterion in ENGAGEMENT_WORDINGS:
                row['wordings'] = ENGAGEMENT_WORDINGS[criterion]
            row.update(normal_inspection(
                step, intent, len(rows), len(group.steps), group.sample_quantity_expression,
                sample_note=note,
            ))
            if supports_current_result(row):
                row['current_applicability'] = True
            # Measurement rows have no inspection intent. The same per-step
            # allocation still constrains their evidence and subsequent reviews.
            if note and not criterion:
                row['sample_note'] = note
            if criterion and note != group_note:
                row['group_sample_note'] = group_note
            rows.append(row)
        groups.append(dict(id=group.steps[0].confirmed_group_id, label=group.group_label, rows=rows))
    return dict(project_id=preview.project_id, matrix_id=preview.confirmed_matrix_id,
                revision=snapshot.version.confirmed_revision, groups=groups), shocks


def _unbound_source(authoring, state, *, preparing_first=False):
    live = authoring.live
    if not preparing_first and not state.outputs and not authoring.sections.workspaces.get_by_project(state.project_id):
        return 'none', None, None, ''
    location = live._location(state)
    if preparing_first:
        check_folder(state, location)
    candidates, uncertain = live._discover(location)
    if not candidates and not uncertain:
        if preparing_first:
            # A standard/similar template has no original Word. An explicitly
            # imported project original awaiting publication still needs review.
            imported = state.live.get('selected_legacy') or any(
                item.get('live_reason') == 'Imported report' and item.get('base_source_id') == state.base_source_id
                for item in state.outputs)
            if not imported:
                return 'preparing', None, None, 'Report in preparation. No published Word results are shown.'
        elif not state.outputs:
            return 'none', None, None, ''
    if len(candidates) == 1 and not uncertain:
        path, data = candidates[0]
        # The unpublished template digest says nothing about a newly arrived project Word.
        if preparing_first or not state.outputs or latest(state).sha256 == sha256(data).hexdigest():
            return 'unbound', path, data, 'Unlinked Word preview. Verify the file in Report before using it.'
    return 'unbound', None, None, 'Select the current Word in Report. Only the Matrix plan is shown.'


def _source(authoring, state):
    live = authoring.live
    if (state.live or {}).get('internal'):
        item = latest(state)
        from pathlib import Path
        return 'current', Path(item.file_name), authoring.assets.read(state.project_id, item), ''
    if preparing(state):
        pending = state.live.get('replacement')
        if not pending:
            return _unbound_source(authoring, state, preparing_first=True)
        # A replacement draft holds a different output. Only its original binding is authoritative.
        target = next((item for item in state.outputs if item['output_id'] == pending['output_id']), None)
        if target is None or target['artifact']['sha256'] != pending['sha256']:
            raise ReportAuthoringConflict('The original report version is no longer available.')
        binding, expected = pending['binding'], pending['sha256']
    elif bound(state):
        binding, expected = state.live, latest(state).sha256
    else:
        return _unbound_source(authoring, state)

    location = live._location(state)
    path = location.bound(binding)
    data = live.files.read(path)
    if sha256(data).hexdigest() == expected:
        return 'current', path, data, ''
    # A file at a trusted name can have been replaced by a different project's report.
    authoring.inspect_upload(path.name, data, 'original', location.number)
    return 'changed', path, data, 'Word changed outside ConnLab. Displaying the saved file without syncing.'


def saved_worksheet_content(state):
    """The independently saved result rows must belong to the active content."""
    from .internal_state import uses_report_content

    content = (state.live or {}).get('content') or {}
    if uses_report_content(state) and content.get('source_id') == latest(state).source_id:
        return content
    return {}


def saved_worksheet_basis(state, content):
    # Stable across a save in another chapter, absent from any verified DOCX receipt.
    values = ['saved-report-worksheet', state.project_id, content.get('groups'), content.get('contexts')]
    return sha256(json.dumps(values, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def saved_worksheet_source(state, error):
    """Expose the bound business rows for drafting when Word cannot be composed."""
    if not isinstance(error, (ReportTemplateContentConflict, TestReportTemplateResourceError, OSError)):
        return None
    content = saved_worksheet_content(state)
    if not content.get('groups'):
        return None
    return dict(status='saved_content', file_name=latest(state).file_name,
                basis=saved_worksheet_basis(state, content), groups=content['groups'],
                notice=('You can edit and save worksheet drafts. Restore the approved template '
                        'to verify results or generate the report.'))


def _assert_same_authority(authoring, state, matrix_id):
    if (authoring.project_context(state.project_id)['matrix_id'] != matrix_id
            or authoring.repository.get(state.project_id).revision != state.revision):
        raise ReportAuthoringConflict('The Matrix or report changed while loading. Reopen the step from Workbench.')


def worksheet_word(authoring, reader, project_id, matrix_id, *, confirming=False, include_context=False):
    word, state, source = read_word_source(authoring, reader, project_id, matrix_id,
                                          confirming=confirming, include_context=include_context)
    if (include_context or confirming) and source and word['status'] == 'current':
        from .summary_workspace import current_result_tables
        # Preserve the exact source receipt. The target separately binds the
        # current test, position, condition, sample and measurement scope.
        if grid := current_result_tables(authoring, state, source=source[2]):
            word['groups'], word['contexts'] = grid
            _assert_same_authority(authoring, state, matrix_id)
        if include_context and (state.live or {}).get('current_workspace'):
            from .worksheet_adoption import _index, measurement_grid_stamp
            word['measurement_grid'] = measurement_grid_stamp(
                state, matrix_id, _index(word['groups'], word.get('contexts', {})))
    return word


def read_word_source(authoring, reader, project_id, matrix_id, *, confirming=False, include_context=False):
    """Keep the exact source and report revision available for same-request draft checks."""
    if not matrix_id or authoring.project_context(project_id)['matrix_id'] != matrix_id:
        raise ReportAuthoringConflict('The confirmed Matrix changed. Reopen the step from Workbench.')
    result = dict(project_id=project_id, matrix_id=matrix_id, groups=[], file_name='', basis='')
    state = authoring.repository.get(project_id)
    try:
        source = _source(authoring, state)
        status, path, data, notice = source
        if status in {'none', 'preparing'}:
            result['basis'] = 'none'
        if path is not None:
            try:
                if (state.live or {}).get('internal'):
                    content = state.live['content']
                    if content['source_id'] != latest(state).source_id:
                        raise ValueError('Review the current internal version.')
                    groups = content.get('groups', [])
                    if include_context or confirming:
                        result['contexts'] = {tuple(key): values for key,values in content.get('contexts', [])}
                elif (include_context or confirming) and getattr(reader, 'with_context', None):
                    groups, result['contexts'] = reader.with_context(data)
                else:
                    groups = reader(data)
            except ValueError:
                # Never expose a partial set of results as uniquely matched.
                groups = []
            if groups:
                # Word can save externally during a slow parse. Recheck only a
                # signed observation, never an ordinary worksheet autosave.
                if confirming and not (state.live or {}).get('internal') and authoring.live.files.read(path) != data:
                    raise ReportAuthoringConflict('Word changed during confirmation. Review the current report.')
                result.update(file_name=path.name, groups=groups, basis=sha256(data).hexdigest())
            else:
                status = 'unavailable'
                notice = ('Word result rows, symbols or cell contents cannot be read reliably. '
                          'Only the Matrix plan is shown. Review the original Word in Report.')
    except (ValueError, OSError, CurrentReportFileConflictError) as error:
        if not confirming and (saved := saved_worksheet_source(state, error)):
            _assert_same_authority(authoring, state, matrix_id)
            return dict(result, **saved), state, None
        notice = 'Cannot verify the current Word or its results tables. Check the original in Report.'
        word = dict(result, basis='', status='unavailable', notice=notice)
        return word, state, None
    # A large, protected document may have taken longer to read than a simultaneous revision.
    if path is not None:
        _assert_same_authority(authoring, state, matrix_id)
    return dict(result, status=status, notice=notice), state, source
