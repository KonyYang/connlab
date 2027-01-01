"""Verify one retained Chapter 6 row without changing the underlying report."""
from hashlib import sha256

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from backend.domain.results_worksheet import MAX_WORKSHEET_CELL_LENGTH
from backend.infrastructure.office.report_authoring.worksheet_writer import read_detail_layout

from .delivery_scope import STEP_KEYS, step_key
from .internal_state import blank_result_grid, is_internal, migrated_layout_origin, ordinary_template_workspace
from .live import latest
from .worksheet_adoption import Comparison, _cells, _compatible, _index, _key, _text, contains_manual_text, saved_row_index
from .worksheet_drafts import _digest, _target


def retained_workspace(state):
    """Only the accepted, non-issued internal copy owns these historical table coordinates."""
    if not state.outputs or not is_internal(state) or ordinary_template_workspace(state):
        return False
    from .document_review import ReportDocumentReview

    live = state.live
    migration = live.get('migration') or {}
    document = live.get('document_content') or {}
    content = live.get('content') or {}
    artifact = latest(state)
    return bool(migration.get('choice') == 'retained' and migrated_layout_origin(state)
                and migration.get('review') and not migration.get('compatibility_reason')
                and not migration.get('prepared_placeholder') and not live.get('preparing')
                and any(item['output_id'] == migration.get('previous_id')
                        for item in ReportDocumentReview._ancestors(state, state.outputs[-1]))
                and not live.get('imported_issued') and not live.get('revision_branch')
                and not any(h.get('issued') for h in live.get('history', ()))
                and not (state.delivery or {}).get('formal_release')
                and state.outputs[-1].get('content_storage')
                and state.outputs[-1].get('base_source_id') == state.base_source_id
                and state.outputs[-1].get('output_id') == artifact.source_id == content.get('source_id')
                and document.get('source_id') == artifact.source_id
                and document.get('source_sha256') == artifact.sha256 and document.get('regions')
                and content.get('groups') and content.get('contexts'))


def detail_blocker(state):
    if blank_result_grid(state) or retained_workspace(state):
        return ''
    live = state.live or {}
    content = live.get('content') or {}
    if (ordinary_template_workspace(state) and content.get('source_id') == latest(state).source_id
            and content.get('groups') and content.get('contexts')):
        return ''
    if (live.get('imported_issued') or live.get('revision_branch') or (state.delivery or {}).get('formal_release')
            or any(h.get('issued') for h in live.get('history', ()))):
        return 'This report has an issued revision. Keep its steps intact and review the signed copy in History.'
    if not is_internal(state):
        return 'No internal report is active. Review and adopt the saved report in Report Workbench first.'
    if not content.get('groups') or not content.get('contexts'):
        return 'The Chapter 6 table cannot be matched. Compare its steps with Chapters 4 and 5 and the Matrix.'
    return 'The saved report source cannot be verified. Check the original in History before changing these steps.'


def _parent_source(comparison, row):
    """A result can be assigned once. Later edits must still match the original receipt."""
    group, step = _target(comparison.plan, row)
    location = _key(group, step)
    entry = comparison.cache[comparison.basis].get(location)
    prefix = f"Group {group['label']} · Step {step['token']} · "
    retained = retained_workspace(comparison.state)
    if (not comparison.basis or comparison.labels[location[0]] != 1 or not entry
            or any(entry[1].get(k) is None for k in ('method', 'condition', 'requirement', 'samples'))):
        raise Conflict(prefix + 'Compare the original Chapter 4–6 tables with the Matrix before adding details.')
    key = step_key(row)
    if row.get('decision') or row.get('historical_version'):
        from .ordinary_history import verified_history
        return verified_history(comparison, row)[1], None
    if key in comparison.records:
        raise Conflict(prefix + 'Keep the signed result. Review the original entry in Details.')
    # The accepted content can be composed into a different DOCX package. The
    # active artifact and the current composition identify the same checked row.
    current = retained and row.get('basis') in (comparison.basis, latest(comparison.state).sha256)
    if retained and row.get('version') and not row.get('current_execution') and any(_cells(row)):
        if (not current or any(
                row[field] and row.get('body_fields', {}).get(field) != 'set' for field in ('result', 'comment'))):
            raise Conflict(prefix + 'Compare the earlier worksheet draft with the current report before splitting.')
    receipt = comparison.text.get(key)
    origin = row.get('detail_origin')
    compatible = _compatible(step, entry)
    condition = entry[1]['condition']
    if not row.get('execution_details') and any(
            len(value or '') > MAX_WORKSHEET_CELL_LENGTH
            for value in (*entry[2], condition, row.get('result'), row.get('comment'))):
        raise Conflict(prefix + f'The original text exceeds the {MAX_WORKSHEET_CELL_LENGTH:,}-character detail limit. '
                       'Keep this row intact and add details on another step.')
    if not compatible and not (retained and receipt and any(entry[2])
                               and _compatible(dict(step, condition=condition), entry)):
        raise Conflict(prefix + 'Compare the original Chapter 4–6 tables with the Matrix before adding details.')
    if not receipt and not any(entry[2]) and not origin:
        if row.get('base_result') or row.get('base_comment'):
            raise Conflict(prefix + 'Check the previous report result before splitting this step.')
        return None, None
    if (receipt or not retained) and (not comparison.owns_text(receipt, location, entry) or contains_manual_text(receipt)
            or receipt.get('measurement') or receipt.get('verified_manual')
            or receipt.get('draft_hash') != _digest(entry[2])):
        raise Conflict(prefix + 'Keep the original Chapter 6 text. Review its source in Details before splitting.')
    stamp = (_digest([comparison.state.base_source_id, comparison.plan['matrix_id'], key, location,
                      entry, receipt, _text(step.get('condition'))]) if retained else _digest(receipt))
    if row.get('execution_details'):
        if origin == stamp:
            return stamp, None
    elif retained and any(entry[2]):
        has_draft = bool(row.get('result') or row.get('comment'))
        baseline = row.get('base_result'), row.get('base_comment')
        if row.get('version') and not (
                receipt and row['version'] == receipt['version'] and _cells(row) == entry[2]
                or current and baseline == entry[2]
                and (not receipt or row['version'] >= receipt['version'])):
            raise Conflict(prefix + 'Compare this draft with the current report before assigning either result.')
        same = has_draft and _cells(row) == entry[2]
        if same and receipt and row['version'] == receipt['version'] and compatible and row.get('current_execution'):
            return stamp, None
        return stamp, dict(result=entry[2][0], comment=entry[2][1], condition=condition,
                           plan_condition=_text(step.get('condition')), same_draft=same, has_draft=has_draft)
    elif (receipt and row.get('current_execution') and row.get('version') == receipt['version']
          and _cells(row) == entry[2]):
        return stamp, None
    raise Conflict(prefix + 'The saved result and the original report differ. Compare them before splitting.')


def retained_parent(comparison, row):
    return _parent_source(comparison, row)[0]


def _require_free_row(blocks, group, step):
    if reason := blocks.get(_key(group, step)):
        raise Conflict(f"Group {group['label']} · Step {step['token']} · {reason} "
                       "Keep this row intact. Add details to an unprotected step.")


def _require_result_cells(blocks, group, step):
    if reason := blocks.get(_key(group, step)):
        raise Conflict(f"Group {group['label']} · Step {step['token']} · {reason} "
                       "Keep the original cells intact and review this step in Details.")


def project_detail_sources(comparison, result, data, originals):
    """Describe explicit assignments from the same verified table used to open the editor."""
    state = comparison.state
    history = any(row.get('decision') or row.get('historical_version') for row in result['rows'])
    if not result.get('details_editable') or (not history and blank_result_grid(state)
            and comparison.ws.matrices.is_current_copy(comparison.plan['matrix_id'])):
        return
    try:
        _, _, blocks, result_blocks = read_detail_layout(data)
    except ValueError as error:
        result.update(details_editable=False, details_blocked=str(error))
        return
    retained = retained_workspace(state)
    if not retained and not blocks and not history:
        return
    from .ordinary_history import editor_row
    drafts = {step_key(d): d for d in originals}
    display = {step_key(d): dict(d) for d in result['rows']}
    result['rows'] = list(display.values())
    linked = {step_key(row) for field in ('blocked', 'measurements', 'retest_reviews')
              for row in result.get(field, ())}
    for group in comparison.plan['groups']:
        for step in group['rows']:
            coordinate = dict(group_id=group['id'], row_id=step['row_id'], step_token=step['token'])
            key = step_key(coordinate)
            row = drafts.get(key, coordinate)
            try:
                if key not in linked and (row.get('decision') or row.get('historical_version')):
                    _require_result_cells(result_blocks, group, step)
                    current = editor_row(comparison, row)
                    display[key].clear()
                    display[key].update(current)
                    _require_free_row(blocks, group, step)
                    continue
                _require_free_row(blocks, group, step)
                if not retained:
                    continue
                if key in linked or any(row.get(f) for f in (
                        'decision', 'tested_confirmation', 'temperature_basis', 'measurement_id', 'revocation')):
                    raise Conflict('Keep the signed result, measurement or retest. Review the original in Details.')
                _, source = _parent_source(comparison, row)
            except Conflict as exc:
                result.setdefault('detail_blocks', []).append(dict(coordinate, reason=str(exc)))
            else:
                if source:
                    result.setdefault('detail_originals', []).append(dict(coordinate, **source))


def detail_comparison(ws, state, plan, request, *, results_only=False):
    # A retained body has no global generated-layout guarantee. Check the actual
    # package, not just the cached table and never a user-edited external file.
    source = latest(state)
    data = ws.authoring.assets.read(state.project_id, source)
    try:
        groups, contexts, blocks, result_blocks = read_detail_layout(data)
    except ValueError as error:
        raise Conflict(str(error)) from error
    target = _target(plan, request)
    if results_only:
        _require_result_cells(result_blocks, *target)
    else:
        _require_free_row(blocks, *target)
    index = _index(groups, contexts)
    if retained_workspace(state):
        location = _key(*target)
        if index.get(location) != saved_row_index(state.live['content']).get(location):
            raise Conflict('The original report row or its conditions changed. Compare them before adding details.')
    return Comparison(ws, state, plan, data, sha256(data).hexdigest(), current_index=index)


def detail_origin(ws, state, plan, request, previous):
    if reason := detail_blocker(state):
        raise Conflict(reason)
    if (blank_result_grid(state) and ws.matrices.is_current_copy(plan['matrix_id'])
            and not any(previous.get(k) for k in ('decision', 'historical_version', 'detail_origin'))):
        return None, None
    comparison = detail_comparison(ws, state, plan, request)
    stamp, source = _parent_source(comparison, previous or {k: request[k] for k in STEP_KEYS})
    if source and (not request.get('original_into') or source['result'] != request.get('original_result')
                   or source['comment'] != request.get('original_comment')
                   or source['condition'] != request.get('original_condition')):
        raise Conflict('Check the original Chapter 6 result and condition. Choose a detail to receive it.')
    return stamp, source
