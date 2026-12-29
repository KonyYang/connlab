"""Map electrical blocks only onto the current Matrix, retaining full row identity."""
from collections import Counter
import re

from backend.application.confirmed_matrix_test_record_preview_service import project_confirmed_matrix
from backend.application.matrix_test_points_authority import electrical_point_count
from backend.domain.measurement_import import evaluate
from backend.domain.force_review_mapping import force_kind, force_options, force_stage_issue
from backend.domain.force_review import evaluate_force
from .force_evidence import force_readings
from backend.domain.resistance_review import evaluate_resistance, resistance_phase_issue
from backend.domain.results_worksheet import _CURRENT_VERDICT, _execution_issue, _phrase
from backend.domain.report_authoring import ReportAuthoringConflict
from .delivery_scope import step_key
from .resistance_targets import RESISTANCE, add_stage_numbers, contact_plan, options
from .measurement_sources import project_mismatch
from .worksheet_drafts import _check_original, _digest, _target

BLANK = dict(target_id='', observation='', reason='', verify_scope=False, excluded=False,
             allocation=0, specimens=[], magnitude=False, button='', force_observation='',
             sample_map={}, part_assignment='', hold_field='')
EDIT = tuple(BLANK)


def electrical_targets(snapshot, plan, read_points=None):
    profile = snapshot.version.point_profile
    text = profile.electrical_point_pairs if profile else ''
    pairs = [p.strip() for p in re.split('[,，;；、\r\n]', text or '') if p.strip()]
    notes = {g.confirmed_group_id:g.sample_note or '' for g in snapshot.groups}
    targets = {}
    contact = None
    for group, display in zip(project_confirmed_matrix(snapshot).groups, plan['groups'], strict=True):
        group_targets = []
        for step, row in zip(group.steps, display['rows'], strict=True):
            metrics = row.get('metrics', [])
            if not metrics:
                continue
            resistance = RESISTANCE.intersection(metrics)
            item = dict(group_label=group.group_label, group_id=display['id'], row_id=row['row_id'],
                        step_token=row['token'], test_item=step.test_item, condition=step.condition,
                        requirement=row['requirement'], description=row['description'], method=step.method,
                        sample_note=notes[display['id']], samples=group.sample_quantity_expression, pairs=[] if resistance or "force" in metrics else pairs,
                        counts={m: None if m in RESISTANCE or m == "force" else electrical_point_count(profile, m) for m in metrics},
                        metrics=metrics, combined=len(metrics) != 1)
            if 'force' in metrics:
                item['kind'] = force_kind(item)
            if resistance:
                if contact is None:
                    contact = contact_plan(snapshot, plan, read_points)
                item.update(contact(step, sorted(resistance)[0]))
            key = _digest([plan['matrix_id'], step_key(item)])
            if key in targets:
                raise ReportAuthoringConflict('Duplicate electrical step. Check the Matrix.')
            targets[key] = dict(item, id=key)
            group_targets.append(targets[key])
        add_stage_numbers(group_targets)
        sequences = {}
        for item in group_targets:
            if 'force' in item['metrics']:
                sequences.setdefault(item['row_id'], []).append(item)
        for sequence in sequences.values():
            for index, item in enumerate(sequence):
                item.update(stage_index=index, stage_count=len(sequence))
    return targets


def verify_original(plan, word, target, draft):
    group, row = _target(plan, target)
    cells = ['', '']
    if word['basis'] and word['basis'] != 'none':
        from .worksheet_drafts import _label
        cells = next((r[4:6] for g in word['groups'] if _label(g) == _label(group)
                      for r in g['rows'] if r[0].strip() == row['token'] and len(r) == 6), cells)
    original = dict(basis=word['basis'], base_result=cells[0], base_comment=cells[1])
    _check_original(plan, group, row, word, original, normal=True)
    if draft and any(draft[k] != original[k] for k in original):
        raise ReportAuthoringConflict('The draft was based on a different original. Recheck it first.')
    return original


def _different_stage(block, target):
    if block['metric'] == 'force':
        return force_stage_issue(block, target)
    if block['metric'] in RESISTANCE:
        return resistance_phase_issue(block, target)

    def phases(text):
        return set(re.findall(r'\b(initial|after|final)\b', text.lower()))
    source = phases(block['stage'])
    plan = phases(target['description'] + ' ' + target['test_item'])
    return source and plan and source.isdisjoint(plan)


def bind(source, block, targets, previous, edits):
    if block['metric'] == 'force':
        candidates, suggested, reason = force_options(block, [t for t in targets.values() if 'force' in t['metrics']])
    else:
        candidates, suggested, reason = options(block, list(targets.values()))
    key = source['id'] + ':' + block['block_id']
    default = suggested['id'] if suggested else ''
    if suggested and _different_stage(block, suggested):
        default = ''
        reason = 'The measurement and planned stages differ. Review the stage.'
    edit = {**BLANK, 'target_id': default}
    if previous:
        edit.update({k:previous[k] for k in EDIT if k in previous})
    if key in edits:
        edit.update(edits[key])
        edit['reason'] = edit['reason'].strip()
    row = dict(id=key, source_id=source['id'], count=len(block['records']),
               choices=[t['id'] for t in candidates], confirmed_by='', confirmed_at='',
               issues=[], notes=[], suggested='pending', summary='', status='review',
               draft_version=0, word_basis='', needs_scope=False, needs_observation=False,
               can_exclude=True, **{k:block[k] for k in ('sheet_name','anchor','metric','stage','group')})
    prior_claim = (previous or {}).get('claim_id') or (previous or {}).get('target_id') or default
    row['claim_id'] = edit['target_id'] or prior_claim
    row['sheet_group'] = block.get('sheet_group', '')
    if baseline := block.get('baseline_id'):
        row['baseline_id'] = source['id'] + ':' + baseline
    if block['metric'] == 'force':
        row.update(kind=block['kind'], condition=block.get('condition', ''),
                   directions=block['directions'], curves=block.get('curves', []),
                   component_sources=block.get('component_sources', []),
                   needs_hold_field=bool(block.get('needs_hold_field')))
        if not previous and key not in edits:
            edit['magnitude'] = block.get('tools_magnitude', False)
            edit['hold_field'] = block.get('tools_field', '')
    row.update(edit)
    row.update(facts=block.get('facts', {}), retest=bool(block.get('retest')),
               limit_warning='', sample_ids=[], allocations=[], scope_key='')
    row['breakdown_sources'] = block.get('breakdown_sources', {})
    row.update(can_verify=False, can_declare=False, actual_observation='')
    row['needs_mapping_reason'] = False
    if row['excluded']:
        row['issues'].append('Excluded from this review.' if row['reason'] else 'Record why this block is excluded.')
    elif row['target_id'] not in row['choices']:
        row['issues'].append(reason or 'Choose an applicable measurement step.')
    elif row['target_id'] != default and not row['reason']:
        # An unfinished reassignment must not release the previous step.
        row['claim_id'] = prior_claim or row['target_id']
        row['needs_mapping_reason'] = True
        row['issues'].append('Explain the source and step mapping.')
    return row


def _scope_key(target, block, review):
    """Only offer to copy a checked assignment, never an observation or a decision."""
    if not review['can_share']:
        return ''
    if block['metric'] == 'force':
        if block.get('curves') or block.get('retest'):
            return ''
        scope = {k: target[k] for k in ('group_id', 'row_id', 'samples', 'sample_note', 'condition',
                                       'method', 'requirement')}
        positions = sorted(tuple(r.get(key, '') for key in ('direction', 'sample_id', 'colour', 'part', 'position'))
                           for r in block['records'])
        return _digest([scope, block['metric'], block.get('condition'), positions])
    if block['metric'] in RESISTANCE:
        actual = sorted((r['sample_id'], r['pair'], r['category'], str(r.get('current_a') or ''))
                        for r in block['records'])
        scope = {k: target[k] for k in ('group_id', 'samples', 'sample_note', 'method', 'condition', 'expected_points')}
        return _digest([scope, block['metric'], actual])
    actual = sorted((r['sample_id'], r['pair'], r['raw_condition'], r['voltage_v'], r['duration_s'])
                    for r in block['records'])
    scope = {k:target[k] for k in ('group_id','samples','sample_note','condition','method',
                                    'requirement','counts','pairs')}
    return _digest([scope, block['metric'], actual])


def assess(row, block, source, target, plan, word, draft, linked, dl, *, owns_previous_measurement=False):
    if not target or row['excluded'] or target['id'] not in row['choices']:
        return
    if block['metric'] == 'force':
        review = evaluate_force(force_readings(block, row), target, row)
        row.update({k: value for k, value in review.items() if k.startswith(('force_', 'needs_')) or k == 'preview'})
        if row['needs_hold_field'] and not row['hold_field']:
            row.update(force_summary=[], force_violations=[], preview='')
            review.update(summary='', limit_warning='')
    elif block['metric'] in RESISTANCE:
        review = evaluate_resistance(block, target, row)
        row.update(preview=review['preview'], statistics=review['statistics'],
                   expected_points=target['expected_points'], quantity=block.get('quantity', 'absolute'))
        row.update(applied_limits=review['criteria'], applied_requirement=target['requirement'])
        if block['metric'] == 'cr':
            row['applied_currents'] = review['specified_currents']
    else:
        review = evaluate(block, target, row)
    row.update({k:review[k] for k in ('notes', 'summary', 'suggested', 'needs_observation', 'needs_scope')})
    row.update(sample_ids=review['sample_ids'], allocations=review['allocations'],
               limit_warning=review['limit_warning'], actual_observation=review['observation'])
    hard_before = len(row['issues'])
    row['issues'].extend(review['issues'])
    if project_mismatch(block, [source['name'], *source['aliases']], dl):
        row['issues'].append('Another project is identified. Review applicability as related-report evidence.')
    if step_key(target) in linked:
        row['issues'].append('An existing specialist record or mapping needs review in Report.')
    if target['combined']:
        row['issues'].append('Combined requirements need joint specialist review.')
    count = target['counts'][block['metric']]
    if count:
        pairs = {r['pair'] for r in block['records']}
        if len(pairs) != int(count):
            row['issues'].append('The number of measured pairs differs from the Matrix.')
    row.update(word_basis=word['basis'], draft_version=draft['version'] if draft else 0)
    try:
        original = verify_original(plan, word, target, draft)
    except ReportAuthoringConflict as exc:
        row['issues'].append(str(exc))
        return
    row.update(word_result=original['base_result'], word_comment=original['base_comment'],
               draft_result=draft['result'] if draft else '', draft_comment=draft['comment'] if draft else '')
    original_text = original['base_result'] or original['base_comment']
    if original_text and not owns_previous_measurement:
        row['notes'].append('Word contains manual text. It will be preserved.')
        if not row['reason']:
            row['issues'].append('Compare the Word result and record why this evidence applies.')
    if draft and (draft['result'] or draft['comment'] or draft['observation']) and not draft.get('measurement_id'):
        row['notes'].append('Your existing draft will be preserved.')
        if not row['reason']:
            row['issues'].append('Check your draft and record the reason for keeping it separately.')
    texts = [row['reason']] if owns_previous_measurement else [original['base_result'], original['base_comment'], row['reason']]
    if draft and not draft.get('measurement_id'):
        texts.extend([draft['result'], draft['comment'], draft['observation']])
    for text in filter(None, texts):
        declared = _CURRENT_VERDICT.match(_phrase(text))
        incomplete = _execution_issue(condition='', description=text, method='', sample_note='')
        if incomplete:
            row['issues'].append('The manual text indicates incomplete testing. Review the original evidence.')
            break
        if declared and row['suggested'] != 'pending':
            failed = re.search(r'fail|未通过|不通过|不合格', declared[0])
            if bool(failed) != (row['suggested'] == 'fail'):
                row['issues'].append('The manual verdict conflicts with these measurements. Review separately.')
                break
    if block['metric'] not in RESISTANCE and _different_stage(block, target):
        row['issues'].append('The planned and measured stages conflict. Check the original source.')
    if row['metric'] not in ('dwv', 'force') and row['observation']:
        row['issues'].append('A DWV observation cannot be applied to this measurement.')
    if not hard_before and len(row['issues']) == len(review['issues']):
        row.update(can_verify=review['can_verify'], can_declare=review['can_declare'])
        row['scope_key'] = _scope_key(target, block, review)


def claim_counts(rows):
    return Counter((target, r['metric']) for r in rows if not (r['excluded'] and r['reason'])
                   for target in {r['claim_id'], r['target_id']} if target)


def settle(rows):
    claims = claim_counts(rows)
    for row in rows:
        if row['target_id'] and not row['excluded'] and claims[row['target_id'],row['metric']] > 1:
            row['issues'].insert(0, 'Competing measurements. Reassign or exclude the alternative with a reason.')
            row.update(can_verify=False, can_declare=False, scope_key='')
        if row['issues'] and row['metric'] == 'force':
            row['suggested'] = 'pending'
        if not row['issues'] and row['suggested'] in ('pass','fail'):
            row['status'] = 'ready' if row['suggested']=='pass' else 'fail'
