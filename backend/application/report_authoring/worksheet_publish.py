"""Use the existing immutable report chain, folder lock, file backup and SQLite publication."""
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict

from .delivery_scope import STEP_KEYS, step_key
from .live import bound, latest
from .ordinary_history import ordinary_confirmation
from .worksheet_adoption import (
    Comparison, _active, _cells, _digest, _index, _key, _signature, _target,
    creation_ticket, project_drafts,
)
from .worksheet_drafts import WorksheetLocked


def _recover(ws, plan):
    store = getattr(ws.authoring, 'measurement_store', None)
    if store:
        from .measurement_summary import recover_plan
        return recover_plan(ws, store, plan)
    return ws.recover_plan(plan)


def _guard(ws, plan, drafts, *, state=None, records=()):
    """Checked again inside the report transaction before the atomic file replacement."""
    project, matrix = plan['project_id'], plan['matrix_id']
    token = ws._review_token(plan)
    versions = [(step_key(d), d['version']) for d in drafts]
    def reviewed(rows):
        return {step_key(d): d.get('quick_issue') for d in rows
                if ordinary_confirmation(d) or d.get('quick_fill') or d.get('tested_confirmation') or d.get('fill_scope')}

    checks = reviewed(drafts)
    measurements = {step_key(r): r['signature'] for r in records if r.get('measurement')}

    def verify():
        current = ws._plan(project, matrix)
        rows = ws.recover_plan(current)['rows'] if checks else ws.store.rows(project, matrix)
        if token != ws._review_token(current) or versions != [(step_key(d), d['version']) for d in rows]:
            raise Conflict('Worksheet or Matrix changed during save. Refresh and review the current steps.')
        if checks and reviewed(rows) != checks:
            raise Conflict('Testing or review changed during save. Check the current results.')
        if measurements:
            projected = project_drafts(ws, _recover(ws, current), state=state, include_measurement_writes=True)
            eligible = {step_key(r): _signature(r) for r in projected.get('measurement_writes', ())
                        if r['word_state'] == 'ready'}
            if any(eligible.get(key) != signature for key, signature in measurements.items()):
                raise Conflict('The confirmed measurements or report rows changed. Review before saving.')

    return verify


def compose(ws, state, plan, items, *, data=None):
    """Construct and read back in memory. Never retain an artifact for a preview."""
    if not items:
        raise Conflict('No reviewed results to write.')
    service = ws.authoring
    if data is None:
        data = service.assets.read(state.project_id, latest(state))
    before = _index(*service.read_worksheet(data))
    targets, records = [], []
    expected = dict(before)
    for item in items:
        group, row = _target(plan, item)
        key = _key(group, row)
        entry = before.get(key)
        if not entry or entry[2] != (item['base_result'], item['base_comment']):
            raise Conflict('The original result changed. Recheck the selected Word rows.')
        targets.append(dict(group_label=group['label'], step_token=row['token'], test=row['test'],
                            requirement=row['requirement'], description=row['description'],
                            base_result=item['base_result'], base_comment=item['base_comment'],
                            result=item['result'], comment=item['comment']))
        expected[key] = (*entry[:2], _cells(item))
        record = {**{k: item[k] for k in STEP_KEYS}, 'matrix_id': plan['matrix_id'], 'label': key[0],
                  'version': item['version'], 'context': _digest(entry[:2]),
                  'result': item['result'], 'comment': item['comment']}
        if item.get('body_only'):
            record.update(draft_hash=_digest(_cells(item)), fields=item['body_fields'])
        else:
            record['signature'] = _signature(item)
        if item.get('measurement'):
            record['measurement'] = item['measurement']
        records.append(record)
        if item.get('verified_manual'):
            records[-1]['verified_manual'] = True
    content = service.write_worksheet(data, targets) if expected != before else data
    if _index(*service.read_worksheet(content)) != expected:
        raise Conflict('Word readback differs from the reviewed rows. The project file was not replaced.')
    return content, records


def _prepare(ws, state, path, request_id, token, content, records, plan_id, manual_review=None):
    previous = latest(state)
    if (state.live or {}).get('internal'):
        path = Path(previous.file_name)
    artifact = ws.authoring.live._artifact(state, path, content)
    evidence = dict(worksheet_rows=records, worksheet_request=request_id, worksheet_token=token,
                    expected_sha256=previous.sha256, worksheet_plan=plan_id)
    if manual_review:
        evidence['manual_review'] = manual_review
    record = dict(output_id=artifact.source_id, artifact=asdict(artifact), parent_output_id=previous.source_id,
                  base_source_id=state.base_source_id, operation='worksheet_update',
                  live_reason='Confirmed test observations', status='needs_review',
                  issues=state.outputs[-1].get('issues', []), evidence=evidence)
    return replace(state, outputs=(*state.outputs, record))


NO_CREATION_MATCH = 'No matching empty Word result rows. Check the template and Matrix before creating.'


def for_creation(service, state, path, review, *, replacing=False):
    if not getattr(service, 'worksheet', None):
        return state, None
    ws = service.worksheet()
    token = '' if replacing else creation_ticket(ws, state)
    if token != review:
        raise Conflict('Confirmed worksheet results changed. Refresh the worksheet before creating the report.')
    if not token:
        return state, None
    if reason := ws._protection(state.project_id):
        raise Conflict(reason)
    matrix = service.project_context(state.project_id)['matrix_id']
    plan = ws._plan(state.project_id, matrix)
    result = ws.recover_plan(plan)
    if token != creation_ticket(ws, state, result):
        raise Conflict('Worksheet changed while preparing the report. Review the updated results.')
    data = service.assets.read(state.project_id, latest(state))
    content, records, _ = creation_projection(ws, state, plan, result, data, token)
    if not records:
        raise Conflict(NO_CREATION_MATCH)
    return (_prepare(ws, state, path, 'first-' + token, token, content, records, _digest([token, records])),
            _guard(ws, plan, result['rows']))


def creation_projection(ws, state, plan, result, data, token):
    comparison = Comparison(ws, state, plan, data, sha256(data).hexdigest())
    checked = comparison.rows([d for d in result['rows'] if _active(d) and d['basis'] == 'none'])
    targets, excluded = _scope(plan, checked, token, None)
    content, records = compose(ws, state, plan, targets, data=data) if targets else (data, [])
    return content, records, dict(targets=_target_manifest(targets), excluded=excluded)


def _inputs(ws, project, matrix, *, recover=False):
    service = ws.authoring
    plan = ws._plan(project, matrix)
    if reason := ws._protection(project):
        raise WorksheetLocked(reason)
    state = service.repository.get(project)
    if recover:
        state = service.live.recover_worksheet(state)
    if not bound(state):
        raise Conflict('Create or select this project report before saving confirmed results.')
    path = service.live.ensure_current(state)
    result = project_drafts(ws, _recover(ws, plan), state=state, include_measurement_writes=True)
    approval = result.get('adoption')
    if not approval or approval['basis'] != latest(state).sha256:
        raise Conflict('Reopen the current worksheet and review its Word source.')
    return plan, state, path, result


def _scope(plan, drafts, token, manual_review):
    """Normal publication covers every ready row. A manual override covers only its reviewed row."""
    rows = {step_key(row): row for row in drafts}
    targets, excluded = [], []
    for group in plan['groups']:
        for step in group['rows']:
            identity = dict(group_id=group['id'], row_id=step['row_id'], step_token=step['token'])
            row = rows.get(step_key(identity), {})
            status = row.get('word_state', 'unconfirmed')
            notice = dict(identity, status=status)
            if row.get('manual_candidate'):
                key = _digest([token, identity, _signature(row), row['base_result'], row['base_comment']])
                if key == manual_review:
                    targets.append(row)
                    continue
                notice.update(status='manual', manual_review=key)
            if status == 'ready' and not manual_review:
                targets.append(row)
            else:
                excluded.append(notice)
    if len({step_key(item) for item in targets}) != len(targets):
        raise Conflict('Duplicate Matrix identity. Check the selected Word rows.')
    if manual_review is not None and (not manual_review or len(targets) != 1):
        raise Conflict('Review the current manual Word cells and explicitly authorize this change again.')
    return targets, excluded


def _target_manifest(items, manual_review=None):
    targets = []
    for row in items:
        fields = {k: row[k] for k in (*STEP_KEYS, 'version', 'base_result', 'base_comment', 'result', 'comment')}
        if row.get('body_only'):
            fields['body_only'] = True
        mode = 'verify' if _cells(row) == (row['base_result'], row['base_comment']) else 'write'
        targets.append(dict(fields, mode='replace_manual' if manual_review else mode))
    return targets


def _build(ws, state, plan, result, token, manual_review):
    ws.authoring.live.require_migrated_content(state)
    approval = result['adoption']
    if not token or token != approval['token']:
        raise Conflict('The report, Matrix or worksheet changed. Review the current rows before saving.')
    items, excluded = _scope(plan, [*result['rows'], *result.get('measurement_writes', ())], token, manual_review)
    if not manual_review and len(items) != approval['ready']:
        raise Conflict('The reviewed worksheet scope is ambiguous. Refresh the Matrix.')
    if items and approval['write_blocker']:
        raise Conflict(approval['write_blocker'])
    if items and not approval['can_save'] and not manual_review:
        raise Conflict(approval['message'])
    content, records = compose(ws, state, plan, items) if items else (None, [])
    targets = _target_manifest(items, manual_review)
    manifest = dict(plan_id=_digest([token, manual_review, records]), targets=targets, excluded=excluded,
                    token=token, revision=state.revision, output_id=latest(state).source_id)
    return manifest, content, records


def preview(ws, project_id, matrix, token, manual_review=None):
    plan, state, path, result = _inputs(ws, project_id, matrix)
    manifest, _, records = _build(ws, state, plan, result, token, manual_review)
    _guard(ws, plan, result['rows'], state=state, records=records)()
    if ws.authoring.repository.get(project_id).revision != state.revision:
        raise Conflict('The report changed during preview. Refresh the worksheet.')
    ws.authoring.live.ensure_current(state)
    return manifest


def _receipt(state, saved, written):
    evidence = state.outputs[-1].get('evidence', {})
    return dict(saved=saved, written=written, token=evidence.get('worksheet_token'), revision=state.revision, output_id=latest(state).source_id,
                plan_id=evidence.get('worksheet_plan'))


def apply(ws, project_id, request):
    token, op = request['token'], request['request_id']
    manual = request.get('manual_review')
    if manual and not request.get('plan_id'):
        raise Conflict('Compare the manual Word original with the proposed replacement before authorizing it.')
    plan, state, path, result = _inputs(ws, project_id, request['matrix_id'], recover=True)
    adoption = result['adoption']
    for output in reversed(state.outputs):
        evidence = output.get('evidence', {})
        if evidence.get('worksheet_request') == op:
            written = {(step_key(d), _signature(d)) for d in (*result['rows'], *result.get('measurement_writes', ()))
                       if d.get('word_state') == 'written'}
            if (evidence.get('worksheet_token') != token or output != state.outputs[-1]
                    or evidence.get('manual_review') != manual
                    or (request.get('plan_id') and request['plan_id'] != evidence.get('worksheet_plan'))
                    or any((step_key(old), old['signature']) not in written for old in evidence['worksheet_rows'])):
                raise Conflict('The saved report or request has changed. Refresh the worksheet.')
            return _receipt(state, 0, adoption['written'])
    manifest, content, records = _build(ws, state, plan, result, token, manual)
    if request.get('plan_id') and request['plan_id'] != manifest['plan_id']:
        raise Conflict('The preview no longer matches this write. Review the current results.')
    if not records:
        if adoption['written'] and not adoption['outdated'] and not adoption['conflicts']:
            return _receipt(state, 0, adoption['written'])
        raise Conflict(adoption['message'])
    updated = _prepare(ws, state, path, op, token, content, records, manifest['plan_id'], manual)
    guard = _guard(ws, plan, result['rows'], state=state, records=records)
    saved = ws.authoring.live.commit(updated, state.revision, before_commit=guard)
    return _receipt(saved, len(records), len(records) + adoption['written'])
