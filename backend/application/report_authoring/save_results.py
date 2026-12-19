"""Classify Chapter 6 for a disposable document. B1 remains the authority for signatures and Word cells."""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from backend.infrastructure.office.report_authoring import worksheet_writer

from . import worksheet_publish
from .delivery_scope import STEP_KEYS, step_key
from .preview_rows import pending_edits
from .worksheet_adoption import Comparison, _compatible, _index, _key, _professional
from .worksheet_drafts import _target


def _notice(row, status, reason):
    return dict({k: row[k] for k in STEP_KEYS}, kind='worksheet', status=status, reason=reason)


def _buffer_status(matrix, rows, changes, basis):
    pending = {}
    for change in changes:
        key = step_key(change)
        try:
            pending_edits(matrix, rows, [change], basis)
        except Conflict as exc:
            pending[key] = _notice(change, 'stale', str(exc))
        else:
            if key in pending:
                pending[key] = _notice(change, 'stale', 'Multiple edits for one result. Review the current draft.')
            else:
                pending[key] = _notice(change, change.get('state', 'editing'),
                                       'Unconfirmed editor input. Retain the Word cells.')
    return pending


def _unsigned(row):
    if row.get('revocation'):
        return 'withdrawn', 'Confirmation withdrawn. Check the previous Word result.'
    if (row.get('decision') or {}).get('outcome') == 'pending':
        return 'pending', 'Pending engineering review.'
    if row.get('suggestion_id'):
        return 'suggestion', 'Unconfirmed suggestion.'
    if not any(row.get(k) for k in ('result', 'comment', 'observation')):
        return 'cleared', 'Empty draft. No authority to clear the Word original.'
    return 'draft', 'Unconfirmed draft. Retain the Word cells.'


def _review_measurements(measurements, changed):
    # A pending change to an initial reading invalidates only its actual dependents.
    for item in measurements:
        key = step_key(item)
        if key in changed or (item.get('baseline') and step_key(item['baseline']) in changed):
            changed.add(key)
            item.update(status='review', outcome='pending', basis='')


def select_rows(service, inputs, data, info):
    state, live, matrix, _, _ = inputs.snapshot
    changes = inputs.editor.get('worksheet', [])
    if not matrix:
        info['excluded'].extend(_notice(c, 'stale', 'No confirmed Matrix.') for c in changes)
        return []
    ws = service.worksheet()
    basis = sha256(data).hexdigest()
    result = deepcopy(inputs.drafts)
    pending = _buffer_status(matrix, result['rows'], changes, basis if live['status'] == 'current' else 'none')
    comparison = Comparison(ws, state, matrix, data, basis)
    # In a preparation there is no current Word to rebase the measurement against.
    # Keep its actual revalidated signature distinct from permission to adopt it.
    if live['status'] == 'current':
        _professional(result, comparison)
    measurements = {step_key(m): m for m in result.get('measurements', [])}
    affected = set(pending)
    _review_measurements(measurements.values(), affected)
    linked = {step_key(item) for item in result['blocked']}
    checked = comparison.rows(result['rows'])
    if live['status'] != 'current':
        # Match B1 creation_projection: no prior binding can grant authority on a new document.
        for original, projected in zip(result['rows'], checked, strict=True):
            if projected.get('word_state') in ('ready', 'written') and original['basis'] != 'none':
                projected.update(word_state='conflict', word_reason='Check the original report binding.')
    drafts = {step_key(r): r for r in checked}
    selected, retained = worksheet_publish._scope(matrix, checked, result['review_token'], None)
    ready = {step_key(r): r for r in selected}
    coverage = {step_key(row): row for row in (inputs.conclusions[1] or {}).get('rows', ())}
    info['measurements'] = list(measurements.values())
    info['excluded'].extend(pending.values())
    for item in [*selected, *retained]:
        key = step_key(item)
        if key in pending:
            ready.pop(key, None)
            continue
        row = drafts.get(key)
        measure = measurements.get(key)
        if key in linked or measure or (row and row.get('measurement_id')):
            ready.pop(key, None)
            if key not in affected and coverage.get(key, {}).get('applied_result_ids'):
                info['retained'].append(_notice(item, 'evidence', 'Retain the existing evidence channel.'))
            else:
                confirmed = measure and measure['status'] == 'confirmed'
                status = 'measurement_not_written' if confirmed else 'measurement_review'
                reason = 'Use the specialist adoption review.' if confirmed else 'Check evidence, stage and baseline.'
                info['excluded'].append(_notice(item, status, reason))
        elif key in ready:
            continue
        elif row and row.get('word_state') == 'written':
            info['retained'].append(_notice(item, 'written', 'Already verified in Word.'))
        elif row:
            status, reason = _unsigned(row)
            issue = _notice(item, row.get('word_state', status), row.get('word_reason') or reason)
            issue.update(draft_state=status, version=row['version'])
            info['excluded'].append(issue)
        else:
            group, step = _target(matrix, item)
            entry = comparison.cache[basis].get(_key(group, step))
            if not entry or not _compatible(step, entry):
                notice = _notice(item, 'unverified', 'Cannot verify this Word row. Preserve the original.')
            elif any(entry[2]):
                notice = _notice(item, 'original', 'Original Word text is not a worksheet signature.')
            elif step.get('metrics'):
                notice = _notice(item, 'professional', 'No reviewed measurement available.')
            else:
                status = 'suggestion' if step.get('normal_result') else 'blank'
                notice = _notice(item, status, 'No recorded decision.')
            info['retained'].append(notice)
    return list(ready.values())


def check_targets(service, matrix, data, targets):
    """A later method/sample edit can invalidate the exact cells verified by the result writer."""
    if not targets:
        return []
    index = _index(*service.read_worksheet(data))
    invalid = []
    for target in targets:
        group, step = _target(matrix, target)
        entry = index.get(_key(group, step))
        if entry and entry[2] != (target['result'], target['comment']):
            raise Conflict('Final Word cells do not match the proposed results and Figure references.')
        if not _compatible(step, entry):
            invalid.append(_notice(target, 'basis_changed', 'Review the edited Matrix or test conditions.'))
    return invalid


def recheck_preserved(service, matrix, data, info):
    """Retain original values when proposed tables change their evidence, never the old credit."""
    if not matrix or not any(e['kind'] == 'tables' or e.get('chapter') in (4, 5) for e in info['applied']):
        return
    index = _index(*service.read_worksheet(data))

    def compatible(item):
        group, step = _target(matrix, item)
        return _compatible(step, index.get(_key(group, step)))

    changed = {step_key(m) for m in info['measurements'] if m['status'] == 'confirmed' and not compatible(m)}
    _review_measurements(info['measurements'], changed)
    for row in info['excluded']:
        if row['kind'] == 'worksheet' and step_key(row) in changed:
            row.update(status='measurement_review', reason='Review the changed measurement basis.')
    keep = []
    for item in info['retained']:
        if item.get('status') in ('written', 'evidence') and (
                step_key(item) in changed or not compatible(item)):
            info['excluded'].append(_notice(item, 'basis_changed', 'Review the changed conditions in Word.'))
        else:
            keep.append(item)
    info['retained'] = keep


def protected_rows(data, matrix, items):
    """Diagnose a rejected batch on disposable XML, using the writer's own physical row checks."""
    with ZipFile(BytesIO(data)) as archive:
        tables = []
        groups = worksheet_writer._groups(worksheet_writer._root(archive), physical_tables=tables)
    blocked = []
    for item in items:
        group, step = _target(matrix, item)
        label, _ = _key(group, step)
        matches = [(g, t) for g, t in zip(groups, tables, strict=True)
                   if worksheet_writer.group_key(g['label']) == label]
        if len(matches) != 1:
            raise Conflict('Cannot isolate an ambiguous Word results table.')
        original, table = matches[0]
        candidate = dict(item, test=step['test'], requirement=step['requirement'], description=step['description'])
        try:
            worksheet_writer._update(original, table, candidate, worksheet_writer.visible_rows(table))
        except ValueError as error:
            blocked.append(_notice(item, 'protected_row', str(error)))
    return blocked
