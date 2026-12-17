"""One read projection for Coverage, Conclusions, document checks and delivery.

An observation is an engineer's attestation. It has no synthetic source file, mapping,
or legacy measurement record. A Word receipt identifies an exact immutable version.
"""
from collections import Counter

from backend.domain.report_authoring import ReportSource
from .delivery_scope import step_key
from .worksheet_adoption import Comparison, _active, _digest, _label, _signature, receipts


def stamp(service, state, context):
    if not getattr(service, 'worksheet', None) or not context.get('matrix_id'):
        return ''
    ws = service.worksheet()
    rows = ws.store.rows(state.project_id, context['matrix_id'])
    changes = [_signature(r) for r in rows if not r.get('measurement_id')]
    return _digest(changes) if changes else ''


def _current(service, state, context, records):
    ws = service.worksheet()
    matrix = context['matrix_id']
    originals = [d for d in ws.store.rows(state.project_id, matrix) if not d.get('measurement_id')]
    if not originals:
        return {}
    plan = ws._plan(state.project_id, matrix)
    drafts = ws.recover(state.project_id, matrix)['rows']
    if state.outputs:
        try:
            source = ReportSource(**state.outputs[-1]['artifact'])
            data = service.assets.read(state.project_id, source)
        except (ValueError, LookupError, OSError):
            data = None
        drafts = Comparison(ws, state, plan, data, source.sha256 if data else '').rows(drafts)
    prior = {step_key(d): d for d in originals}
    return {step_key(d): d for d in drafts if step_key(d) in prior and (
        d.get('word_state') or prior[step_key(d)].get('decision') or d.get('revocation') or step_key(d) in records)}


def _entry(row, draft, receipt):
    valid = bool(draft and _active(draft) and draft.get('word_state') in (None, 'written', 'ready'))
    adopted = valid and draft.get('word_state') == 'written'
    reason = (draft or {}).get('word_reason', '')
    if row['result_ids'] or row.get('word_differences') or row.get('evidence'):
        if not receipt:
            return  # an independent source owns this step
        valid = adopted = False
        reason = 'Check the worksheet result against the other evidence for this step.'
    if not valid:
        reason = reason or 'Review the previous worksheet result and its Word content.'
    sign = (draft or {}).get('decision') or {}
    ident = 'worksheet:' + (_signature(draft) if draft else receipt['signature'])
    outcome = sign.get('outcome', 'pending') if valid else 'pending'
    status = ('not_applicable' if outcome == 'not_applicable' else 'ready') if valid else 'needs_review'
    evidence = dict(result_id=ident, component='observation', source='Test observation',
                    locator=' · '.join(v for v in (sign.get('confirmed_by'), sign.get('confirmed_at')) if v),
                    outcome=outcome, status='applied' if adopted else 'available' if valid else 'stale',
                    reason=reason)
    row.update(status=status, reasons=[reason] if reason else [],
               result_ids=[*row['result_ids'], ident], evidence=[*row['evidence'], evidence],
               usable_result_ids=[ident] if valid else [], applied_result_ids=[ident] if adopted else [])


def include(service, state, context, coverage, issues):
    if not getattr(service, 'worksheet', None) or not context.get('matrix_id'):
        return
    records = receipts(state)
    current = _current(service, state, context, records)
    if not current and not records:
        return
    former = {(r['label'], r['step_token']): r for r in records.values() if r['matrix_id'] != context['matrix_id']}
    for row in coverage['rows']:
        key = step_key(row)
        draft, receipt = current.get(key), records.get(key)
        if not receipt:
            # A same-number step on a new Matrix can warn about old Word content,
            # but can never inherit its signature or ownership.
            receipt = former.get((_label({'label': row.get('group_label', '')}), row['step_token']))
        if draft or receipt:
            _entry(row, draft, receipt)
    rows = coverage['rows']
    coverage.update(counts=dict(Counter(row['status'] for row in rows)), complete=bool(rows)
                    and not issues and not coverage['pending_mappings'] and all(
                        r['status'] in {'ready', 'not_applicable'} and r['applied_result_ids'] for r in rows))


def checks(coverage):
    for row in coverage['rows']:
        for item in row.get('evidence', ()):
            if item.get('component') != 'observation' or item['status'] == 'applied':
                continue
            yield {'code': 'worksheet_review', 'location': f"{row['group_label']} / {row['step_token']}",
                   'message': item['reason'] or 'Confirmed observation not yet written to Word.'}
