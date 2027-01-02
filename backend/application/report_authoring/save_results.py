"""Classify Chapter 6 for a disposable document. B1 remains the authority for signatures and Word cells."""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from backend.infrastructure.office.report_authoring import worksheet_writer

from . import worksheet_publish
from .delivery_scope import STEP_KEYS, step_key
from .detail_parents import detail_blocker, retained_parent, retained_workspace
from .internal_state import blank_result_grid
from .preview_rows import pending_edits
from .resistance_targets import retained_dataset_steps
from .worksheet_adoption import Comparison, _compatible, _index, _key, _professional, _cells, matches_table
from .worksheet_drafts import _digest, _target, authored_fields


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
                                       'Local edit not synchronized. Resolve or retry this draft before writing the row.')
    return pending


def _unsigned(row):
    if row.get('revocation'):
        return 'withdrawn', 'Confirmation withdrawn. Check the previous Word result.'
    if (row.get('decision') or {}).get('outcome') == 'pending':
        return 'pending', 'Pending engineering review.'
    if row.get('suggestion_id'):
        return 'suggestion', 'Unconfirmed suggestion.'
    if not any(row.get(k) for k in ('result', 'comment', 'observation')):
        return 'cleared', 'No current engineering decision.'
    return 'draft', 'Report wording only. Engineering review is pending.'


def _body_target(row, original, current, live, previous):
    """The author edits text. A receipt is neither approval nor a specialist source."""
    fields = authored_fields(original)
    if not fields or row.get('measurement_id') or row.get('body_written'):
        return None
    before = original['base_result'], original['base_comment']
    if _cells(original) == before:
        return None
    if not current or current[2] != before or (live['status'] != 'current' and
            (original['basis'] != 'none' or any(before))):
        return None
    if row.get('word_state') == 'conflict' and not row.get('body_editable'):
        return None
    if any(value != base and field not in fields for field, value, base in
           zip(('result', 'comment'), _cells(original), before, strict=True)):
        return None
    # Two independent saves (Result first, Comment later) can own both cells.
    # Only inherit ownership from an exactly matching original and Matrix.
    if (previous and previous['context'] == _digest(current[:2]) and _cells(previous) == before
            and not previous.get('verified_manual')):
        inherited = previous.get('fields', {name: 'set' for name in ('result', 'comment') if previous[name]})
        fields = {**inherited, **fields}
    return dict(row, body_only=True, body_fields=fields)


def _review_measurements(measurements, changed):
    # A pending change to an initial reading invalidates only its actual dependents.
    for item in measurements:
        key = step_key(item)
        if key in changed or (item.get('baseline') and step_key(item['baseline']) in changed):
            changed.add(key)
            item.update(status='review', outcome='pending', basis='')
            if item.get('measurement'):
                item['adopted'] = False


def _projection_row(comparison, row):
    """Bind current text to a unique Chapter 6 slot, without creating a signed result."""
    group, step = _target(comparison.plan, row)
    location = _key(group, step)
    entry = comparison.cache[comparison.basis].get(location)
    if comparison.labels[location[0]] != 1 or not matches_table(step, entry):
        raise Conflict(f"Group {group['label']} · Step {step['token']} · Check the current Chapter 6 destination.")
    return dict(row, word_state='ready', body_only=True, body_fields=authored_fields(row),
                base_result=entry[2][0], base_comment=entry[2][1])


def _retain_body(comparison, rows, current_rows, info):
    """A split elsewhere must not turn an untouched historical cell into a blank."""
    from .ordinary_history import ordinary_confirmation
    keep = set()
    for draft in rows:
        key = step_key(draft)
        proposed = current_rows.get(key)
        if proposed is None or draft.get('historical_version') or ordinary_confirmation(draft):
            continue
        group, step = _target(comparison.plan, draft)
        location = _key(group, step)
        entry = comparison.cache[comparison.basis].get(location)
        if not entry or not any(entry[2]):
            continue
        before = entry[2]
        if not any(_cells(proposed)) and comparison.owns_text(comparison.text.get(key), location, entry):
            # A verified worksheet receipt identifies the pair even when today's scope cannot credit it.
            # Keep masking the pair on the output copy when an unrelated step is split.
            continue
        if (_cells(draft) == before or not any(_cells(proposed))
                or before != (draft['base_result'], draft['base_comment']) or not _compatible(step, entry)):
            if _cells(proposed) != before or not _compatible(step, entry):
                keep.add(key)
                del current_rows[key]
                info['body_review'].append(_notice(draft, 'original', 'Keep the original report text for review.'))
            continue
        fields = authored_fields(draft)
        for field, value in zip(('result', 'comment'), before, strict=True):
            if field not in fields:
                proposed[field] = value
    return keep


def _verify_legacy_rows(comparison, originals, projected, linked):
    """A current output can mask or reuse only attributable legacy cells on its disposable copy."""
    from .ordinary_history import ordinary_confirmation
    for row in originals:
        key = step_key(row)
        if key not in projected or row.get('execution_details'):
            continue
        signed = ordinary_confirmation(row)
        if row.get('current_execution') and not signed:
            continue
        if key in linked:
            del projected[key]
            continue
        group, step = _target(comparison.plan, row)
        location = _key(group, step)
        entry = comparison.cache[comparison.basis].get(location)
        prefix = f"Group {group['label']} · Step {step['token']} · "
        if not signed:
            if not _compatible(step, entry) or (any(entry[2]) and not comparison.owns_text(
                    comparison.text.get(key), location, entry)):
                raise Conflict(prefix + 'Compare the saved Word cells with the current observation.')
            continue
        # Clearing Done makes the old verdict unusable. Its original receipt can still identify the cells to clear.
        source = row if any(_cells(projected[key])) else dict(row, quick_issue=None)
        checked = comparison.check(source)
        if (checked.get('decision') or {}).get('outcome') == 'pending':
            if (not checked.get('word_state') and _compatible(step, entry) and
                    (not any(entry[2]) or checked.get('body_written') and _cells(checked) == entry[2])):
                continue
        if checked.get('word_state') not in ('ready', 'written') or not checked.get('decision'):
            reason = checked['word_reason'] if checked.get('confirmation_basis_missing') else (
                'Compare the original observation with Chapter 6.')
            raise Conflict(prefix + reason)


def select_rows(service, inputs, data, info, *, current_rows=None):
    state, live, matrix, _, _ = inputs.snapshot
    changes = inputs.editor.get('worksheet', [])
    if not matrix:
        info['excluded'].extend(_notice(c, 'stale', 'No confirmed Matrix.') for c in changes)
        return [], None
    ws = service.worksheet()
    basis = sha256(data).hexdigest()
    result = deepcopy(inputs.drafts)
    comparison = Comparison(ws, state, matrix, data, basis)
    parents = [r for r in result['rows'] if r.get('execution_details')
               or r.get('historical_version') and (state.live or {}).get('internal')]
    adopted = []
    if parents and (not blank_result_grid(state) or any(r.get('detail_origin') for r in parents)):
        if reason := detail_blocker(state):
            raise Conflict(reason)
        for row in parents:
            if retained_parent(comparison, row) and row.get('execution_details') and current_rows is not None:
                # Clear only the verified parent on the disposable output copy.
                # The writer checks its exact original pair before expansion.
                adopted.append(_projection_row(comparison, row))
    if current_rows is None and parents:
        # A chapter edit, e.g. an MFG footnote, must not write unrelated
        # signed measurements into the generated blank grid. Project them
        # together with the execution details on preview and generation.
        if changes:
            raise Conflict('Review the current Chapter 6 worksheet before saving these changes.')
        return [], comparison
    # Execution details are rendered only on the verified output copy. Their
    # empty parent may never overwrite a manually filled six-column row.
    result['rows'] = [r for r in result['rows'] if not r.get('execution_details')]
    pending = _buffer_status(matrix, result['rows'], changes, basis if live['status'] == 'current' else 'none')
    # In a preparation there is no current Word to rebase the measurement against.
    # Keep its actual revalidated signature distinct from permission to adopt it.
    if live['status'] == 'current':
        _professional(result, comparison)
    measurements = {step_key(m): m for m in result.get('measurements', [])}
    affected = set(pending)
    _review_measurements(measurements.values(), affected)
    linked = {step_key(item) for item in result['blocked']}
    if result['rows']:
        linked.update(retained_dataset_steps(ws, matrix))
    if current_rows:
        _verify_legacy_rows(comparison, result['rows'], current_rows, linked)
    # A chapter save must not install independently saved results into the template's
    # original step order. Preview and generation project them onto the current plan.
    independent = comparison.independent_steps(result) if current_rows is None and live['status'] == 'current' else set()
    if parents and current_rows is not None and retained_workspace(state):
        independent = _retain_body(comparison, result['rows'], current_rows, info)
    checked = [_projection_row(comparison, current_rows[step_key(row)])
               if current_rows and step_key(row) in current_rows else comparison.check(row)
               for row in result['rows'] if step_key(row) not in independent]
    if live['status'] != 'current':
        # Match B1 creation_projection: no prior binding can grant authority on a new document.
        for original, projected in zip(result['rows'], checked, strict=True):
            if projected.get('word_state') in ('ready', 'written') and original['basis'] != 'none':
                projected.update(word_state='conflict', word_reason='Check the original report binding.')
    specialist_rows = comparison.measurement_rows(result) if live['status'] == 'current' else {}
    drafts = {step_key(r): r for r in checked}
    originals = {step_key(r): r for r in result['rows']}
    selected, retained = worksheet_publish._scope(
        matrix, [*checked, *specialist_rows.values()], result['review_token'], None)
    ready = {step_key(r): r for r in selected}
    coverage = {step_key(row): row for row in (inputs.conclusions[1] or {}).get('rows', ())}
    info['measurements'] = list(measurements.values())
    info['excluded'].extend(pending.values())
    for item in [*selected, *retained]:
        key = step_key(item)
        if key in pending or key in independent:
            ready.pop(key, None)
            continue
        if measurement := specialist_rows.get(key):
            if measurement['word_state'] == 'ready':
                continue
            if measurement['word_state'] == 'written':
                info['retained'].append(_notice(item, 'written', 'Confirmed resistance result already in Report Editor.'))
                continue
        row = drafts.get(key)
        if (row and row.get('quick_issue') and not row.get('body_written')
                and row.get('word_state') != 'written'):
            ready.pop(key, None)
            # Use the same verified comparison as the worksheet. A changed
            # scope can invalidate the confirmation even before the user edits.
            basis_review = row.get('body_basis_review') or row.get('confirmation_basis_missing')
            reason = basis_review and row.get('word_reason')
            info['excluded'].append(_notice(item, 'stale', reason or row['quick_issue']))
            continue
        measure = measurements.get(key)
        specialist = key in linked or measure or (row and row.get('measurement_id'))
        if row and row.get('temperature_basis'):
            # Only an explicitly confirmed, still-current transcription may supply
            # this pair. A stale professional Pass must not fall through as plain text.
            if not row.get('decision') or measure or row.get('word_state') not in ('ready', 'written'):
                ready.pop(key, None)
                info['excluded'].append(_notice(item, 'conflict', 'Review the temperature source and current result.'))
                continue
            # The linked source remains the sole professional authority for coverage.
            specialist = False
        if key in ready and not specialist:
            continue
        ready.pop(key, None)
        if row and row.get('word_state') == 'written' and not specialist:
            info['retained'].append(_notice(item, 'written', 'Already verified in Word.'))
            continue
        if row:
            group, step = _target(matrix, item)
            entry = comparison.cache[basis].get(_key(group, step))
            previous = comparison.text.get(key) or comparison.records.get(key)
            if previous and previous['matrix_id'] != matrix['matrix_id']:
                previous = None
            target = _body_target(row, originals[key], entry, live, previous)
            if (target and specialist and entry and any(entry[2])
                    and (key in linked or measure and measure.get('status') == 'confirmed')):
                info['excluded'].append(_notice(item, 'conflict',
                    'Review the linked measurement before using a manual result for this step.'))
                continue
            if target and matches_table(step, entry):
                ready[key] = target
            elif row.get('word_state') == 'conflict' and not row.get('measurement_id'):
                info['excluded'].append(_notice(item, 'conflict', row.get('word_reason') or 'Compare Word.'))
                continue
            elif (not row.get('measurement_id') and not row.get('body_written') and
                  _cells(row) != (row['base_result'], row['base_comment']) and
                  not row.get('removed_from') and
                  (row.get('body_fields') or not (row.get('suggestion_id') or row.get('undo_of')))):
                info['excluded'].append(_notice(item, 'conflict', 'Review the exact original cells and template.'))
                continue
        if specialist and key not in ready and key not in affected and coverage.get(key, {}).get('applied_result_ids'):
            info['retained'].append(_notice(item, 'evidence', 'Retain the existing evidence channel.'))
        elif row or specialist:
            status, reason = _unsigned(row or {})
            if specialist:
                confirmed = measure and measure['status'] == 'confirmed'
                status = 'measurement_not_written' if confirmed else 'measurement_review'
                reason = 'Review specialist adoption.' if confirmed else 'Check evidence, stage and baseline.'
            elif row.get('body_incomplete'):
                status, reason = 'incomplete', 'Complete both fields for engineering adoption.'
            elif row.get('body_basis_review'):
                status, reason = 'basis_changed', 'Review the Chapter 5 criteria against this stage.'
            elif row.get('suggestion_id') and row.get('body_fields'):
                status, reason = 'draft', 'Filled wording needs engineering review.'
            info['body_review'].append(_notice(item, status, reason))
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
    _review_measurements(measurements.values(), {k for k, item in ready.items() if item.get('body_only')})
    return [*ready.values(), *adopted], comparison


def include_receipt_values(inputs, comparison, info):
    """Describe omissions from the checked source. Never substitute a stale draft base for Word."""
    if not comparison or inputs.snapshot[1]['status'] != 'current':
        return
    matrix = comparison.plan
    drafts = {step_key(row): row for row in inputs.drafts['rows']}
    index = comparison.cache[comparison.basis]
    for row in [*info['excluded'], *info['body_review'], *info['targets']]:
        if row.get('kind', 'worksheet') != 'worksheet':
            continue
        key = step_key(row)
        draft = drafts.get(key)
        if not draft:
            continue
        group, step = _target(matrix, draft)
        physical = _key(group, step)
        original = index.get(physical)
        if comparison.labels[physical[0]] != 1 or not matches_table(step, original):
            continue
        prior = comparison.records.get(key)
        if (prior and prior.get('signature') and prior['matrix_id'] == matrix['matrix_id']
                and _cells(prior) == original[2] and prior['context'] == _digest(original[:2])):
            row['previous_confirmation'] = True
        if row.get('status') in {'conflict', 'figure_pending', 'basis_changed', 'editing', 'stale'}:
            row['word_value'] = dict(zip(('result', 'comment'), original[2], strict=True))
            # Only already-recorded worksheet text. Unsynchronized data stays in the editor.
            row['draft_value'] = {name: draft[name] for name in ('result', 'comment')}


def check_targets(service, matrix, data, targets, records=None):
    """A later method/sample edit can invalidate the exact cells verified by the result writer."""
    if not targets:
        return []
    index = _index(*service.read_worksheet(data))
    invalid = []
    for i, target in enumerate(targets):
        group, step = _target(matrix, target)
        entry = index.get(_key(group, step))
        if entry and entry[2] != (target['result'], target['comment']):
            raise Conflict('Final Word cells do not match the proposed results and Figure references.')
        if records and target.get('body_only') and matches_table(step, entry):
            # Bind wording to the *final* context after simultaneous chapter edits.
            # This never moves the authority of an engineering decision.
            records[i]['context'] = _digest(entry[:2])
        appropriate = matches_table if target.get('body_only') else _compatible
        if not appropriate(step, entry):
            notice = _notice(target, 'basis_changed', 'Review the edited Matrix or test conditions.')
            if matches_table(step, entry) and target['mode'] == 'write':
                notice['can_keep_text'] = True
            invalid.append(notice)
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
            info['body_review'].append(_notice(item, 'basis_changed', 'Review the changed conditions in Word.'))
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
