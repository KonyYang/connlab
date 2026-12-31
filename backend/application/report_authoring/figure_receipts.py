"""Keep verified Word cell receipts aligned without altering signed observations."""

from backend.domain.report_authoring import ReportAuthoringConflict
from .delivery_scope import STEP_KEYS, step_key
from .worksheet_adoption import _cells, _index, _signature, current_receipts
from .worksheet_drafts import _digest, _label


def pending_references(service, state, context, moves):
    """Use the proposed document's remap, never a total ready count or the selected group."""
    from backend.infrastructure.office.report_authoring.sample_photo_numbers import has_changed_reference

    if not moves or not getattr(service, 'worksheet', None):
        return
    matrix = context['matrix_id']
    published, texts = current_receipts(state)
    for row in service.worksheet().store.rows(state.project_id, matrix):
        for index, item in enumerate(row.get('execution_details', ()), 1):
            if any(has_changed_reference(item.get(field, ''), moves)
                   for field in ('description', 'requirement', 'result', 'comment')):
                yield {**{k: row[k] for k in STEP_KEYS}, 'detail': index}
        text = texts.get(step_key(row))
        if (text and text['matrix_id'] == matrix and text['version'] == row['version']
                and text['draft_hash'] == _digest(_cells(row))):
            continue
        record = published.get(step_key(row))
        if record and record['matrix_id'] == matrix and record['signature'] == _signature(row):
            continue
        if any(has_changed_reference(value, moves) for value in _cells(row)):
            yield {k: row[k] for k in STEP_KEYS}


def guard_drafts(service, state, context, evidence, *, projected=()):
    pending = next((row for row in pending_references(service, state, context, evidence.get('figure_remap'))
                    if row.get('detail') or step_key(row) not in projected), None)
    if pending:
        group = next((s['group_label'] for s in context['steps'] if s['group_id'] == pending['group_id']), '')
        if pending.get('detail'):
            raise ReportAuthoringConflict(
                f"Group {group} Step {pending['step_token']}-{pending['detail']} mentions a moved figure. "
                "Review its text or link the figure before moving photos.")
        raise ReportAuthoringConflict(
            f"Group {group} Step {pending['step_token']} has an unpublished figure reference. "
            "Save the reviewed result to Word or edit the reference before moving photos.")


def _projected_changes(service, context, source, target, projected_rows, changes):
    """Only a row actually overlaid in this private copy can follow a temporary move."""
    labels = {step_key(row): _label({'label': row['group_label']}) for row in context['steps']}
    before, after = (_index(*service.read_worksheet(path.read_bytes())) for path in (source, target))
    verified = set()
    for row in projected_rows:
        identity = step_key(row)
        key = labels.get(identity), row['step_token']
        entry = before.get(key)
        if not entry or entry[2] != _cells(row):
            continue
        expected = _updated_cells(entry, changes.get(key, {}))
        current = after.get(key)
        # Method edits have their own applicability check. The physical six-column
        # result cells must still match the proposed renumbering exactly.
        if not current or current[0] != entry[0] or current[2] != expected:
            raise ReportAuthoringConflict(f"Check the figure reference at Step {row['step_token']} before regrouping.")
        # These are private projection values, never the stored draft or a receipt.
        row['result'], row['comment'] = expected
        verified.add(identity)
    return verified


def _updated_cells(entry, changes):
    expected = list(entry[2])
    for i, field in enumerate(('result', 'comment')):
        change = changes.get(field)
        if change and change['before'] == expected[i]:
            expected[i] = change['after']
    return tuple(expected)


def record_references(service, state, context, source, target, result, evidence, *,
                      projected_rows=(), prior_rows=()):
    if not result.get('figure_remap'):
        return ()
    evidence['figure_remap'] = result['figure_remap']
    changes = result.get('figure_result_changes') or []
    rows = {}
    for change in changes:
        key = _label({'label': change['group_label']}), change['step']
        rows.setdefault(key, {})[change['field']] = change
    verified = _projected_changes(service, context, source, target, projected_rows, rows) if projected_rows else ()
    guard_drafts(service, state, context, evidence, projected=verified)
    if not changes:
        return verified
    evidence['figure_result_changes'] = changes

    # A manual result or a different Matrix must never acquire a receipt.
    # The source of a later chapter is the preceding private copy. Only carry
    # forward receipts that already passed the exact Word comparison there.
    current, texts = current_receipts(state)
    current.update(texts)
    current.update((step_key(row), row) for row in prior_rows)
    relevant = [(key, receipt) for receipt in current.values()
                if receipt['matrix_id'] == context.get('matrix_id')
                and (key := (receipt['label'], receipt['step_token'])) in rows]
    if not relevant:
        return verified
    before, after = (_index(*service.read_worksheet(path.read_bytes())) for path in (source, target))
    for key, receipt in relevant:
        entry = before.get(key)
        if not entry or entry[2] != _cells(receipt) or _digest(entry[:2]) != receipt['context']:
            continue
        expected = _updated_cells(entry, rows[key])
        if after.get(key) != (*entry[:2], expected):
            raise ReportAuthoringConflict('Word result changed beyond figure references. Review the Group in Word.')
        destination = 'worksheet_rows' if 'signature' in receipt else 'worksheet_body'
        evidence.setdefault(destination, []).append(dict(receipt, result=expected[0], comment=expected[1]))
    return verified
