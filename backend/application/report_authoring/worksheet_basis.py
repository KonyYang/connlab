"""Read-only, step-scoped evidence. A comparison never grants write authority."""
from hashlib import sha256

from backend.application.group_completion_service import group_lineage, group_signature
from backend.domain.group_management import active_events
from backend.domain.step_execution import validate_history
from backend.domain.report_authoring import ReportAuthoringConflict as Conflict, ReportSource

from .delivery_scope import step_key
from .document_review import ReportDocumentReview
from .results_worksheet import plan_for_snapshot, read_word_source
from .worksheet_adoption import _ERRORS, _cells, _index, _key, _signature, _text, current_receipts
from .worksheet_drafts import _digest, _label, _target, current_decision, reviewed_scope


def _one(items):
    items = list(items)
    return items[0] if len(items) == 1 else None


def _word_values(groups, contexts, group, row):
    target = _one(item for item in groups if _label(item) == _label(group))
    if not target:
        return None
    cells = _one(c for c in target['rows'] if c and c[0].strip() == row['token'])
    if not cells or len(cells) != 6 or _text(cells[1]).casefold() != _text(row['test']).casefold():
        return None
    facts = contexts.get(_key(group, row), {})
    return dict(test=cells[1], requirement=cells[2], description=cells[3], result=cells[4], comment=cells[5],
                method=facts.get('method'), condition=facts.get('condition'), samples=facts.get('samples'),
                method_requirement=facts.get('requirement'), method_table=facts.get('method_table'),
                method_row=facts.get('method_row'), issue=facts.get('issue', ''))


def confirmation_issue(ws, plan, group, step, word):
    """Confirm project and Matrix identity only. Word protection stays in the existing write guard."""
    if (word.get('project_id') != plan['project_id'] or word.get('matrix_id') != plan['matrix_id']
            or _one(g for g in plan['groups'] if _label(g) == _label(group)) != group
            or _one(r for r in group['rows'] if r['token'] == step['token']) != step):
        return 'Check the project, Matrix group and step identity.'
    return ''


def basis_differences(group, step, word):
    """Read-only Word comparison. Never turn a document change into a new execution rule."""
    if word['status'] == 'changed':
        return 'Word changed outside ConnLab. Review the Word copy separately from the Matrix.'
    if word['status'] in {'none', 'preparing'} and word['basis'] == 'none':
        return ''
    if word['status'] != 'current' or not word['basis']:
        return 'Unable to verify the current Word file.'
    values = _word_values(word['groups'], word.get('contexts', {}), group, step)
    if not values:
        return 'Check the Chapter 6 group, step and test.'
    if values['issue']:
        return values['issue']
    for name, target, label in (
        ('samples', 'samples', 'Chapter 4 sample allocation'),
        ('method', 'method', 'Chapter 5 method'),
        ('condition', 'condition', 'Chapter 5 condition'),
        ('method_requirement', 'requirement', 'Chapter 5 requirement'),
        ('requirement', 'requirement', 'Chapter 6 requirement'),
        ('description', 'description', 'Step Description'),
    ):
        expected = step.get(target, '')
        if values[name] is None and expected:
            return f'Cannot verify {label}. Review the step individually.'
        if _text(values[name]) != _text(expected):
            return f'{label} differs from the Matrix.'
    return ''


def _snapshot_target(snapshot, group_id, row_id):
    group = _one(g for g in snapshot.groups if g.confirmed_group_id == group_id)
    row = _one(r for r in snapshot.rows if r.confirmed_row_id == row_id)
    if not group or not row:
        raise Conflict('Check the Matrix identity before reviewing this step.')
    return group, row


def _lineage(row):
    return row.source_row_snapshot_id or row.draft_row_id


def _previous_target(snapshot, lineage, row_source, token):
    group = _one(g for g in snapshot.groups if group_lineage(snapshot, g) == lineage)
    row = _one(r for r in snapshot.rows if _lineage(r) == row_source)
    if not group or not row:
        return None
    plan = plan_for_snapshot(snapshot)
    try:
        projected, step = _target(plan, dict(group_id=group.confirmed_group_id, row_id=row.confirmed_row_id,
                                            step_token=token))
    except Conflict:
        return None
    return group, projected, step


def _prior_matrix(ws, plan, group, step, history):
    """Stop at the first broken link, including edits later undone in another revision."""
    snapshot = history[-1]
    original, row = _snapshot_target(snapshot, group['id'], step['row_id'])
    lineage, row_source = group_lineage(snapshot, original), _lineage(row)
    if (not lineage or not row_source or len(history) < 2 or
            _one(r for r in snapshot.rows if _lineage(r) == row_source) != row or
            _one(g for g in snapshot.groups if group_lineage(snapshot, g) == lineage) != original):
        return None
    revision = snapshot.version.confirmed_revision
    signature = group_signature(snapshot, original)
    current_key = group['id'], step['row_id'], step['token']
    stable = validate_history(ws.store.progress_history(
        plan['project_id'], plan['matrix_id'])).get(current_key) != 'not_tested'
    for old in reversed(history[:-1]):
        revision -= 1
        target = _previous_target(old, lineage, row_source, step['token'])
        if not target or old.version.confirmed_revision != revision or old.version.project_id != plan['project_id']:
            break
        old_group, projected, old_step = target
        stable &= (group_signature(old, old_group) == signature and
                   reviewed_scope(old_step) == reviewed_scope(step))
        matrix = old.version.confirmed_matrix_id
        key = projected['id'], old_step['row_id'], old_step['token']
        saved = ws.store.current(plan['project_id'], matrix, key)[2]
        if validate_history(ws.store.progress_history(plan['project_id'], matrix)).get(key) == 'not_tested':
            stable = False
        if saved or not stable or revision == history[0].version.confirmed_revision:
            return dict(matrix_id=matrix, revision=revision, stable=stable, key=key, lineage=lineage,
                        group=projected, step=old_step, saved=saved)
    return None


def _continue(ws, plan, group, step, word, prior, events):
    if (not prior or not prior['stable'] or not prior['saved'] or word['status'] != 'current'
            or not step['qualitative'] or step.get('metrics') or step.get('execution_issue')
            or confirmation_issue(ws, plan, group, step, word)):
        return None
    project, matrix, key = plan['project_id'], prior['matrix_id'], prior['key']
    group_events = [e for e in events if e['lineage'] == prior['lineage']]
    if any(e['lineage'] == prior['lineage'] for e in active_events(events).values()):
        return None
    if any(event['action'] == 'complete' and event['matrix_revision'] >= prior['revision']
           and any(s['step_token'] == step['token'] for s in event['steps']) for event in group_events):
        return None
    saved = prior['saved']
    if (not saved.get('decision') or saved['decision']['outcome'] != 'pass'
            or saved.get('reviewed_scope') != reviewed_scope(step)
            or saved.get('revocation') or saved.get('measurement_id')
            or not current_decision(saved, step, ws.store.associated_steps(project, matrix))['decision']
            or (group['id'], step['row_id'], step['token']) in ws.store.associated_steps(project, plan['matrix_id'])):
        return None
    # A current receipt must establish the same Word branch, scope and exact signed text.
    state = ws.authoring.repository.get(project)
    receipt = current_receipts(state)[0].get(key)
    entry = _index(word['groups'], word.get('contexts', {})).get(_key(group, step))
    if (not entry or not receipt or receipt['matrix_id'] != matrix or receipt['signature'] != _signature(saved)
            or receipt['context'] != _digest(entry[:2]) or _cells(saved) != entry[2]
            or _cells(receipt) != entry[2]):
        return None
    return dict(saved, matrix_id=matrix)


def continuity(ws, plan, group, step, word):
    """Return the proven observation and whether unsigned text has an intact physical lineage."""
    project = plan['project_id']
    key = group['id'], step['row_id'], step['token']
    if ws.store.current(project, plan['matrix_id'], key)[2]:
        return None, False
    history = ws.matrices.list_by_project(project)
    if not history or history[-1].version.confirmed_matrix_id != plan['matrix_id']:
        return None, False
    if len(history) == 1:
        return None, history[0].version.confirmed_revision == 1
    prior = _prior_matrix(ws, plan, group, step, history)
    if not prior or not prior['stable']:
        return None, False
    events = ws.store.management_events(project)
    if not prior['saved']:
        # Never infer an unseen predecessor's approval. With a complete
        # chain of unedited steps the group gesture is a new attestation.
        known = (prior['revision'] == 1 and prior['key'] not in ws.store.associated_steps(project, prior['matrix_id'])
                 and not any(e['lineage'] == prior['lineage'] and e['action'] == 'complete'
                             and any(s['step_token'] == step['token'] for s in e['steps']) for e in events))
        return None, known
    return _continue(ws, plan, group, step, word, prior, events), False


def _prior_word(ws, state, word, group, step):
    if not state.outputs:
        return None
    for item in ReportDocumentReview._ancestors(state, state.outputs[-1]):
        source = item['artifact']
        if source['sha256'] == word['basis']:
            continue
        prior = dict(sha256=source['sha256'], values=None, issue='')
        try:
            raw = ws.authoring.assets.read(state.project_id, ReportSource(**source))
            if sha256(raw).hexdigest() != source['sha256']:
                raise ValueError('Incorrect snapshot.')
            groups, contexts = ws.reader.with_positions(raw)
            prior['values'] = _word_values(groups, contexts, group, step)
            if not prior['values']:
                prior['issue'] = 'No unique row in the previous Word file.'
        except _ERRORS:
            prior['issue'] = 'Previous Word file unavailable.'
        return prior
    return None


def _rounds(events, history, group, step):
    from backend.application.group_management import _continuous
    current, _ = _snapshot_target(history[-1], group['id'], step['row_id'])
    lineage = group_lineage(history[-1], current)
    rounds = {}
    for event in events:
        if event['lineage'] != lineage or event['action'] not in ('request', 'complete', 'cancel'):
            continue
        for target in event['steps']:
            if target['step_token'] != step['token']:
                continue
            if event['matrix_id'] == history[-1].version.confirmed_matrix_id and (
                    event['group_id'] != group['id'] or target['row_id'] != step['row_id']):
                continue
            if not _continuous(event, history):
                continue
            rounds[target['retest_id']] = dict(id=target['retest_id'], state=event['action'],
                                               occurred_at=event['occurred_at'], recorded_at=event['recorded_at'],
                                               sequence=event['sequence'])
    return sorted(rounds.values(), key=lambda item: item['sequence'])


def _measurement_sources(store, project, matrix, key):
    sources = []
    expected = _digest([matrix, key])
    for review in store.reviews(project, matrix):
        for row in review['rows']:
            if row.get('status') == 'confirmed' and row.get('target_id') == expected:
                sources.append({name: row.get(name) for name in (
                    'source_sha256', 'source_fingerprint', 'summary', 'confirmed_at', 'retest_completion',
                    'metric', 'baseline_id', 'target_id', 'baseline_source_sha256')})
    # These are historical references, not a fresh professional validation.
    return sources


def _temperature_records(state, matrix, key):
    names = {item.source_id: item.file_name for item in state.sources}
    for item in state.results:
        if item['kind'] == 'temperature' and item['matrix_id'] == matrix and step_key(item['target']) == key:
            yield dict(metric='temperature', source_sha256=item['source_sha256'], confirmed_at=item['confirmed_at'],
                       summary=names.get(item['source_id']), sample_ids=item['data'].get('sample_ids', []),
                       result_id=item['result_id'])


def compare_step(ws, store, project, matrix, target):
    plan = ws._plan(project, matrix)
    group, row = _target(plan, target)
    if not _one(g for g in plan['groups'] if _label(g) == _label(group)):
        raise Conflict('Check the Matrix group identity.')
    word, state, _ = read_word_source(ws.authoring, ws.reader, project, matrix, include_context=True, locate=True)
    history = ws.matrices.list_by_project(project)
    if not history or history[-1].version.confirmed_matrix_id != matrix:
        raise Conflict('The Matrix changed. Reopen the exact step from Workbench.')
    key = step_key(target)
    draft = ws.store.current(project, matrix, key)[2]
    previous = _prior_matrix(ws, plan, group, row, history)
    events = ws.store.management_events(project)
    continued = not draft and bool(_continue(ws, plan, group, row, word, previous, events))
    signed = ws.store.last_confirmation(project, matrix, key)
    source = matrix
    if previous and not signed:
        source = previous['matrix_id']
        signed = ws.store.last_confirmation(project, source, previous['key'])
    signature = None
    if signed:
        signature = dict(matrix_id=source, version=signed['version'], decision=signed['decision'],
                         scope=signed.get('reviewed_scope'), result=signed['result'], comment=signed['comment'])
    records = _measurement_sources(store, project, matrix, key) if row.get('metrics') else []
    records.extend(_temperature_records(state, matrix, key))
    baseline = None
    if previous:
        baseline = dict(matrix_id=previous['matrix_id'], revision=previous['revision'],
                        scope=reviewed_scope(previous['step']), stable=previous['stable'])
    return dict(project_id=project, matrix_id=matrix, group_label=group['label'], **target,
                revision=plan['revision'], matrix=reviewed_scope(row), previous=baseline,
                status=word['status'], basis=word['basis'], file_name=word['file_name'],
                word=_word_values(word['groups'], word.get('contexts', {}), group, row),
                issue=basis_differences(group, row, word),
                history=signature, continued=continued, draft_version=draft['version'] if draft else 0,
                prior=_prior_word(ws, state, word, group, row), rounds=_rounds(events, history, group, row),
                metrics=row.get('metrics', []),
                measurements=records)
