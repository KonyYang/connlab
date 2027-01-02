"""One read projection for Coverage, Conclusions, document checks and delivery.

An observation is an engineer's attestation. It has no synthetic source file, mapping,
or legacy measurement record. A Word receipt identifies an exact immutable version.
"""
from collections import Counter

from backend.domain.report_authoring import ReportSource
from .coverage import temperature_choice
from .delivery_scope import step_key
from .ordinary_history import ordinary_confirmation
from .worksheet_adoption import Comparison, _active, _digest, _label, _professional, _signature, current_receipts


def stamp(service, state, context):
    if not getattr(service, 'worksheet', None) or not context.get('matrix_id'):
        return ''
    ws = service.worksheet()
    rows = ws.store.rows(state.project_id, context['matrix_id'])
    changes = [_signature(r) for r in rows]
    if any(ordinary_confirmation(r) for r in rows):
        changes.append(ws.store.merge_facts(state.project_id, context['matrix_id']))
    # Reviews and source revisions are append-only. A mapping or a replacement
    # can invalidate a measurement without producing a Word or worksheet row.
    store = getattr(service, 'measurement_store', None)
    if store:
        reviews = [c['request_id'] for c in store.reviews(state.project_id, context['matrix_id']) if c['rows']]
        if reviews:
            sources = [(s['id'], s['version']) for s in store.sources(state.project_id, details=False)
                       if not s.get('ref_id')]
            changes.append([reviews, sources])
    return _digest(changes) if changes else ''


def _current(service, state, context, records):
    ws = service.worksheet()
    matrix = context['matrix_id']
    originals = ws.store.rows(state.project_id, matrix)
    store = getattr(service, 'measurement_store', None)
    if not originals and not (store and store.reviews(state.project_id, matrix)):
        return {}, {}
    plan = ws._plan(state.project_id, matrix)
    if store:
        from .measurement_summary import recover_plan
        result = recover_plan(ws, store, plan)
    else:
        result = ws.recover_plan(plan)
    prior = {step_key(d): d for d in originals if not d.get('measurement_id')}
    drafts = [d for d in result['rows'] if step_key(d) in prior]
    if state.outputs:
        try:
            source = ReportSource(**state.outputs[-1]['artifact'])
            data = service.assets.read(state.project_id, source)
        except (ValueError, LookupError, OSError):
            data = None
        comparison = Comparison(ws, state, plan, data, source.sha256 if data else '')
        drafts = comparison.rows(drafts)
        _professional(result, comparison)
    observations = {step_key(d): d for d in drafts if (
        d.get('word_state') or prior[step_key(d)].get('decision') or d.get('revocation') or step_key(d) in records)}
    return observations, {step_key(item): item for item in result.get('measurements', ())}


def _measurement_issue(row, measurement):
    # A professional import without a Word adoption receipt must not fall back
    # to an apparent Pass in a prior report. Keep independent adopted sources.
    if row['applied_result_ids'] or row['result_ids']:
        return
    if measurement['status'] == 'confirmed':
        code = 'measurement_not_written'
        reason = 'Confirmed measurement. Its adoption in the current Word report is not verified.'
    else:
        code = 'measurement_review'
        reason = measurement.get('source_issue') or 'Check the measurement, source version and current Word content.'
    reasons = [] if row['status'] == 'missing' else row['reasons']
    row.update(status='needs_review', measurement_issue=code, reasons=[reason, *reasons])


def _entry(row, draft, receipt):
    valid = bool(draft and not draft.get('quick_issue') and _active(draft)
                 and draft.get('word_state') in (None, 'written', 'ready'))
    adopted = valid and draft.get('word_state') == 'written'
    reason = (draft or {}).get('quick_issue') or (draft or {}).get('word_reason', '')
    if draft and draft.get('temperature_basis'):
        # This is a transcription of the same measured result, not another
        # observation. Only professional adoption can grant delivery credit.
        source = draft['temperature_basis']['result_id']
        if (valid and not draft.get('quick_issue') and (not receipt or adopted)
                and temperature_choice(row, draft['temperature_basis'])):
            row.update(status='ready', reasons=[], usable_result_ids=[source])
            row.pop('temperature_selection_required', None)
        if (not valid or draft.get('quick_issue') or row['usable_result_ids'] != [source]
                or row.get('word_differences') or (receipt and not adopted)):
            reason = reason or 'Recheck the temperature source and the current result.'
            row.update(status='needs_review', reasons=[reason, *row['reasons']], applied_result_ids=[])
        return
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
    actor = '' if ordinary_confirmation(draft) else ' · '.join(
        v for v in (sign.get('confirmed_by'), sign.get('confirmed_at')) if v)
    evidence = dict(result_id=ident, component='observation', source='Test observation',
                    locator=actor, outcome=outcome, status='applied' if adopted else 'available' if valid else 'stale',
                    reason=reason)
    row.update(status=status, reasons=[reason] if reason else [],
               result_ids=[*row['result_ids'], ident], evidence=[*row['evidence'], evidence],
               usable_result_ids=[ident] if valid else [], applied_result_ids=[ident] if adopted else [])


def _measurement_entry(row, measurement, receipt, matrix_id):
    """Grant coverage only while the specialist review still owns these exact report cells."""
    review = receipt['measurement']
    ident = 'worksheet:' + receipt['signature']
    current = bool(measurement and measurement.get('adopted') and receipt['matrix_id'] == matrix_id)
    competing = bool(row['result_ids'] or row['word_differences'] or row['evidence'])
    adopted = current and not competing
    reason = ''
    if competing:
        reason = 'Check the adopted measurements against the other evidence for this step.'
    elif not current:
        reason = 'The saved resistance measurement is out of date. Review its evidence and the current report.'
    evidence = dict(result_id=ident, component=review['metric'],
                    source=(measurement or {}).get('source_name') or 'Resistance measurement',
                    locator=' · '.join(text for text in (review.get('confirmed_by'), review.get('confirmed_at')) if text),
                    outcome=measurement['outcome'] if adopted else review.get('suggested', 'pending'),
                    status='applied' if adopted else 'stale', reason=reason)
    row.update(status='ready' if adopted else 'needs_review',
               reasons=[] if adopted else [reason, *row['reasons']],
               result_ids=[*row['result_ids'], ident], evidence=[*row['evidence'], evidence],
               usable_result_ids=[ident] if adopted else [], applied_result_ids=[ident] if adopted else [])
    if not adopted:
        row['measurement_issue'] = 'measurement_review'


def include(service, state, context, coverage, issues):
    if not getattr(service, 'worksheet', None) or not context.get('matrix_id'):
        return
    records, text = current_receipts(state)
    current, measurements = _current(service, state, context, records)
    if not current and not measurements and not records and not text:
        return
    former = {(r['label'], r['step_token']): r for r in records.values() if r['matrix_id'] != context['matrix_id']}
    old_text = {(r['label'], r['step_token']) for r in text.values() if r['matrix_id'] != context['matrix_id']}
    for row in coverage['rows']:
        key = step_key(row)
        draft, receipt = current.get(key), records.get(key)
        if not receipt:
            # A same-number step on a new Matrix can warn about old Word content,
            # but can never inherit its signature or ownership.
            receipt = former.get((_label({'label': row.get('group_label', '')}), row['step_token']))
        if receipt and receipt.get("measurement"):
            _measurement_entry(row, measurements.get(key), receipt, context["matrix_id"])
            continue
        body = key in text or (_label({'label': row.get('group_label', '')}), row['step_token']) in old_text
        if body and not (draft and _active(draft)) and not row['applied_result_ids']:
            # In particular, never fall back to a Word-only Pass for this row.
            reason = 'Internal report wording only. Verify the observation or measurement before release.'
            row.update(status='needs_review', reasons=[reason], usable_result_ids=[], applied_result_ids=[],
                       body_review=reason)
        elif draft or receipt:
            _entry(row, draft, receipt)
        if key in measurements:
            _measurement_issue(row, measurements[key])
    rows = coverage['rows']
    coverage.update(counts=dict(Counter(row['status'] for row in rows)), complete=bool(rows)
                    and not issues and not coverage['pending_mappings'] and all(
                        r['status'] in {'ready', 'not_applicable'} and r['applied_result_ids'] for r in rows))


def checks(coverage):
    for row in coverage['rows']:
        if row.get("body_review"):
            yield dict(code='worksheet_review', location=f"{row['group_label']} / {row['step_token']}",
                       message=row['body_review'])
        if row.get('measurement_issue') == 'measurement_review':
            for item in row.get('evidence', ()):
                if item['result_id'].startswith('worksheet:') and item['component'] in {'llcr', 'cr'}:
                    yield dict(code='worksheet_review', location=f"{row['group_label']} / {row['step_token']}",
                               message=item['reason'])
        for item in row.get('evidence', ()):
            if item.get('component') != 'observation' or item['status'] == 'applied':
                continue
            yield {'code': 'worksheet_review', 'location': f"{row['group_label']} / {row['step_token']}",
                   'message': item['reason'] or 'Confirmed observation not yet written to Word.'}
