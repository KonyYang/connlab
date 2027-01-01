"""Verify one retained Chapter 6 row without changing the underlying report."""
from backend.domain.report_authoring import ReportAuthoringConflict as Conflict

from .delivery_scope import step_key
from .internal_state import blank_result_grid, ordinary_template_workspace
from .live import latest
from .worksheet_adoption import Comparison, _cells, _compatible, _index, _key, contains_manual_text
from .worksheet_drafts import _digest, _target


def detail_blocker(state):
    if blank_result_grid(state):
        return ''
    content = (state.live or {}).get('content') or {}
    if (ordinary_template_workspace(state) and content.get('source_id') == latest(state).source_id
            and content.get('groups') and content.get('contexts')):
        return ''
    return 'Open the editable template report and check its Chapter 6 table before adding details.'


def retained_parent(comparison, row):
    """A result can be assigned once. Later edits must still match the original receipt."""
    group, step = _target(comparison.plan, row)
    location = _key(group, step)
    entry = comparison.cache[comparison.basis].get(location)
    prefix = f"Group {group['label']} · Step {step['token']} · "
    if (not comparison.basis or comparison.labels[location[0]] != 1 or not _compatible(step, entry)
            or any(entry[1].get(k) is None for k in ('method', 'condition', 'requirement', 'samples'))):
        raise Conflict(prefix + 'Compare the original Chapter 4–6 tables with the Matrix before adding details.')
    key = step_key(row)
    if key in comparison.records:
        raise Conflict(prefix + 'Keep the signed result. Review the original entry in Details.')
    receipt = comparison.text.get(key)
    origin = row.get('detail_origin')
    if not receipt and not any(entry[2]) and not origin:
        return None
    if (not comparison.owns_text(receipt, location, entry) or contains_manual_text(receipt)
            or receipt.get('measurement') or receipt.get('verified_manual')
            or receipt.get('draft_hash') != _digest(entry[2])):
        raise Conflict(prefix + 'Keep the original Chapter 6 text. Review its source in Details before splitting.')
    stamp = _digest(receipt)
    if row.get('execution_details'):
        if origin == stamp:
            return stamp
    elif (row.get('current_execution') and row.get('version') == receipt['version']
          and _cells(row) == entry[2]):
        return stamp
    raise Conflict(prefix + 'The saved result and the original report differ. Compare them before splitting.')


def detail_origin(ws, state, plan, request, previous):
    if reason := detail_blocker(state):
        raise Conflict(reason)
    if blank_result_grid(state) and ws.matrices.is_current_copy(plan['matrix_id']) and not previous.get('detail_origin'):
        return None
    # A retained body has no global generated-layout guarantee. Check the actual
    # package, not just the cached table and never a user-edited external file.
    source = latest(state)
    data = ws.authoring.assets.read(state.project_id, source)
    index = _index(*ws.authoring.read_worksheet(data))
    comparison = Comparison(ws, state, plan, data, source.sha256, current_index=index)
    return retained_parent(comparison, previous or request)
