"""Use the existing immutable report chain, folder lock, file backup and SQLite publication."""
from dataclasses import asdict, replace

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict

from .delivery_scope import STEP_KEYS, step_key
from .live import bound, latest
from .worksheet_adoption import (
    Comparison, _active, _cells, _digest, _index, _key, _signature, _target,
    creation_ticket, project_drafts,
)
from .worksheet_drafts import WorksheetLocked


def _guard(ws, plan, drafts):
    """Checked again inside the report transaction before the atomic file replacement."""
    project, matrix = plan['project_id'], plan['matrix_id']
    token = ws._review_token(plan)
    versions = [(step_key(d), d['version']) for d in drafts]

    def verify():
        current = ws._plan(project, matrix)
        rows = ws.store.rows(project, matrix)
        if token != ws._review_token(current) or versions != [(step_key(d), d['version']) for d in rows]:
            raise Conflict('Worksheet or Matrix changed during save. Refresh and review the current steps.')

    return verify


def _prepare(ws, state, plan, items, path, request_id, token):
    service = ws.authoring
    previous = latest(state)
    data = service.assets.read(state.project_id, previous)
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
        records.append({**{k: item[k] for k in STEP_KEYS}, 'matrix_id': plan['matrix_id'], 'label': key[0],
                        'version': item['version'], 'signature': _signature(item), 'context': _digest(entry[:2]),
                        'result': item['result'], 'comment': item['comment']})
    content = service.write_worksheet(data, targets) if expected != before else data
    if _index(*service.read_worksheet(content)) != expected:
        raise Conflict('Word readback differs from the reviewed rows. The project file was not replaced.')
    artifact = service.live._artifact(state, path, content)
    evidence = dict(worksheet_rows=records, worksheet_request=request_id, worksheet_token=token,
                    expected_sha256=previous.sha256)
    record = dict(output_id=artifact.source_id, artifact=asdict(artifact), parent_output_id=previous.source_id,
                  base_source_id=state.base_source_id, operation='worksheet_update',
                  live_reason='Confirmed test observations', status='needs_review',
                  issues=state.outputs[-1].get('issues', []), evidence=evidence)
    return replace(state, outputs=(*state.outputs, record))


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
    result = ws.recover(state.project_id, matrix)
    if token != creation_ticket(ws, state, result):
        raise Conflict('Worksheet changed while preparing the report. Review the updated results.')
    data = service.assets.read(state.project_id, latest(state))
    comparison = Comparison(ws, state, plan, data, latest(state).sha256)
    checked = comparison.rows([d for d in result['rows'] if _active(d) and d['basis'] == 'none'])
    targets = [d for d in checked if d.get('word_state') == 'ready']
    if not targets:
        raise Conflict('No matching empty Word result rows. Check the template and Matrix before creating.')
    return (_prepare(ws, state, plan, targets, path, 'first-' + token, token),
            _guard(ws, plan, result['rows']))


def apply(ws, project_id, request):
    service = ws.authoring
    matrix, token, op = request['matrix_id'], request['token'], request['request_id']
    plan = ws._plan(project_id, matrix)
    if reason := ws._protection(project_id):
        raise WorksheetLocked(reason)
    state = service.live.recover_worksheet(service.repository.get(project_id))
    if not bound(state):
        raise Conflict('Create or select this project report before saving confirmed results.')
    path = service.live.ensure_current(state)
    result = project_drafts(ws, ws.recover(project_id, matrix), state=state)
    adoption = result.get('adoption')
    if not adoption or adoption['basis'] != latest(state).sha256:
        raise Conflict('Reopen the current worksheet and review its Word source.')
    for output in reversed(state.outputs):
        evidence = output.get('evidence', {})
        if evidence.get('worksheet_request') == op:
            written = {(step_key(d), _signature(d)) for d in result['rows'] if d.get('word_state') == 'written'}
            if (evidence.get('worksheet_token') != token or output != state.outputs[-1] or adoption['ready']
                    or any((step_key(old), old['signature']) not in written for old in evidence['worksheet_rows'])):
                raise Conflict('The saved report or request has changed. Refresh the worksheet.')
            return dict(saved=0, written=adoption['written'], revision=state.revision)
    if token != adoption['token']:
        raise Conflict('The report, Matrix or worksheet changed. Review the current rows before saving.')
    if not adoption['ready'] and adoption['written'] and not adoption['outdated'] and not adoption['conflicts']:
        return dict(saved=0, written=adoption['written'], revision=state.revision)
    if not adoption['can_save']:
        raise Conflict(adoption['message'])
    targets = [d for d in result['rows'] if d.get('word_state') == 'ready']
    updated = _prepare(ws, state, plan, targets, path, op, token)
    saved = service.live.commit(updated, state.revision, before_commit=_guard(ws, plan, result['rows']))
    return dict(saved=len(targets), written=len(targets) + adoption['written'], revision=saved.revision)
