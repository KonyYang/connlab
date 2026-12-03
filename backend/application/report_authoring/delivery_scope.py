"""Freeze the applicable Matrix steps at the point a reviewed pair is saved."""
from hashlib import sha256
import json

from backend.domain.report_authoring import ReportAuthoringConflict

STEP_KEYS = ('group_id', 'row_id', 'step_token')


def step_key(step):
    return tuple(step[key] for key in STEP_KEYS)


def resolve_delivery_scope(coverage, selection):
    rows = coverage['rows']
    matrix_id = coverage['matrix_id']
    if selection:
        if not matrix_id or matrix_id != selection['matrix_id']:
            raise ReportAuthoringConflict('The selected Matrix changed. Select the Interim scope again.')
        requested = [step_key(step) for step in selection['steps']]
        known = {step_key(row) for row in rows}
        selected = set(requested)
        if not selected or len(requested) != len(selected) or not selected <= known:
            raise ValueError('Select distinct existing Matrix steps for this Interim report.')
        mode = 'interim'
    else:
        selected = {step_key(row) for row in rows}
        mode = 'final'

    included, outstanding, outside = [], [], []
    for row in rows:
        step = {key: row[key] for key in (*STEP_KEYS, 'group_label', 'test_item')}
        in_scope = step_key(step) in selected
        if in_scope:
            included.append(step)
        if row['status'] not in {'ready', 'not_applicable'} or not row['applied_result_ids']:
            if in_scope:
                reasons = row.get('reasons') or []
                if not reasons:
                    reasons = ['Write the reviewed result into this Word copy.' if row['status'] in {'ready', 'not_applicable'}
                               else 'Confirm the evidence for this step.']
                outstanding.append((step, ' '.join(reasons)))
            else:
                outside.append(step)
    pending = []
    for mapping in coverage.get('pending_mappings', []):
        if not selection or any(all(not mapping.get(key) or mapping[key] == step[key]
                for key in STEP_KEYS) for step in included):
            pending.append(mapping['label'])
    issues = [{'code': 'coverage_incomplete', 'message':
        f"Group {step['group_label']} / Step {step['step_token']} ({step['test_item']}): {reason}"}
        for step, reason in outstanding]
    issues += [{'code': 'coverage_incomplete', 'message': f"Confirm the pending report mapping: {label}."} for label in pending]
    if not included:
        issues.append({'code': 'coverage_incomplete', 'message': 'No confirmed Matrix steps are available for delivery.'})
    signature = json.dumps([matrix_id, sorted(selected)], ensure_ascii=False).encode()
    scope_id = 'scope-' + sha256(signature).hexdigest()[:24] if selection else 'final'
    return {'kind': mode, 'matrix_id': matrix_id, 'scope_id': scope_id, 'steps': included}, issues, outside
