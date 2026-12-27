"""Reverse exactly the successful rows of one normal confirmation, never the whole group."""
from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from .delivery_scope import step_key
from .worksheet_drafts import _check_original, _target, _values, authored_fields, current_decision


def remember_accept(saved, previous, context):
    if (saved['base_result'] or saved['base_comment']) and (not previous or previous.get('revocation')):
        return
    # Store only the changed inputs. Never nest the previous version, audit or signature.
    before = previous or dict(result='', comment='', observation='', observation_mode='result')
    if previous and 'body_fields' not in previous and (edits := authored_fields(previous)):
        before = dict(previous, body_fields=edits)
    fields = ('result', 'comment', 'observation', 'observation_mode', 'suggestion_id', 'removed_from',
              'revocation', 'body_fields', 'quick_fill', 'quick_scope', 'fill_scope', 'fill_revision')
    saved['undo_restore'] = {k: before.get(k) for k in fields
                             if before.get(k) != saved.get(k) or k in ('fill_scope', 'fill_revision') and k in before}
    saved['undo_context'] = context


def _restore(previous, item, row, linked, signer, timestamp, command):
    decision = current_decision(previous, row, linked)['decision']
    signed = _values(previous)
    if (not decision or decision['outcome'] != 'pass' or decision['confirmed_by'] != signer
            or previous.get('batch_id') != command['undo_batch_id'] or 'undo_restore' not in previous
            or previous.get('measurement_id') or previous['version'] != item['expected_version']
            or any(item.get(key) != value for key, value in signed.items())):
        raise Conflict('The signed results changed. Reload this group before continuing.')
    # Intent is server-owned, absent from _values, and unchanged fields are absent from the delta.
    values = {**signed, 'body_fields': previous.get('body_fields'), **previous['undo_restore']}
    if values.get('body_fields') is None:
        values.pop('body_fields', None)
    if values.get('observation_mode') is None:
        values.pop('observation_mode', None)
    return dict(values, version=previous['version'] + 1, decision=None, batch_id=command['batch_id'],
                undo_of=command['undo_batch_id'], undone_at=timestamp, undone_by=signer,
                undo_context=previous['undo_context'])


def undo_accept(store, command, plan, current, word, context, linked, signer, timestamp, history, digest):
    project_id, matrix_id = plan['project_id'], plan['matrix_id']
    # The ledger (including superseded versions) defines membership, not the client selection.
    expected = history or store.batch_records(project_id, command['undo_batch_id'])
    rows = command['rows']
    if len(expected) != len(rows):
        raise Conflict('Undo requires every successful step of the original confirmation.')
    restored = []
    for item in rows:
        key = step_key(item)
        request_id, source_digest, previous = current.get(key, (None, None, None))
        if (not previous or request_id not in expected or expected[request_id] != source_digest
                or previous.get('undo_context') != context or key in linked):
            raise Conflict('The confirmation, report or evidence changed. Refresh the worksheet.')
        group, row = _target(plan, item)
        _check_original(plan, group, row, word, item, normal=True)
        if history:
            if (request_id != item['request_id'] or previous.get('undo_of') != command['undo_batch_id']
                    or previous['version'] != item['expected_version'] + 1):
                raise Conflict('A newer edit superseded this Undo. Reload the worksheet.')
            restored.append(previous)
        else:
            restored.append(_restore(previous, item, row, linked, signer, timestamp, command))
    if not history:
        changes = [(saved, item['request_id'], digest) for saved, item in zip(restored, rows, strict=True)]
        store.append_many(project_id, matrix_id, changes, timestamp)
    return dict(batch_id=command['batch_id'], rows=restored, skipped=[])
