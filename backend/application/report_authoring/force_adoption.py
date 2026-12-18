"""Read the current Word adoption ledger without changing reviewed source evidence."""
from dataclasses import replace
from .submission import save_metadata
from backend.application.report_authoring.matrix_evidence import invalidated_results, retained_decisions
from backend.domain.report_authoring import ReportAuthoringConflict


def current_differences(state):
    differences = {}
    for output in state.outputs:
        evidence = output.get('evidence', {})
        if output['operation'] == 'prepare_base':
            rows = [*evidence.get('force_reconciliation', []), *evidence.get('electrical_reconciliation', [])]
            differences = {item['result_id']:item for item in rows if not item['matches']}
        elif 'matrix_invalidated_steps' in evidence:
            for key in invalidated_results(state.results, evidence):
                differences.pop(key, None)
        elif output['operation'] == 'result_update':
            differences.pop(evidence['result_id'], None)
        elif output['operation'] in {'force_update', 'batch_assembly'}:
            for key in evidence.get('result_ids', []):
                differences.pop(key, None)
    return differences


def reconcile(service, state, context, path):
    # An anchor only has meaning if ConnLab previously wrote that exact evidence
    # for this project and current Matrix. File names are never identity.
    prior = {rid for output in state.outputs if output['operation'] in {'force_update', 'batch_assembly'}
             for rid in output.get('evidence', {}).get('result_ids', [])}
    candidates = [r for r in state.results if r.get('data', {}).get('force_component') and r['result_id'] in prior and r['matrix_id'] == context['matrix_id']]
    if not candidates:
        return []
    rows = service.result_writer.inspect_force(path, candidates)
    accepted = {(e['result_id'], e['actual']) for e in retained_decisions(state, 'force_reconciliation')
                if e.get('resolution') == 'keep_word'}
    return [{**row, **({'resolution':'keep_word'} if not row['matches'] and (row['result_id'], row['actual']) in accepted else {})} for row in rows]


def electrical_reconciliation(service, state, context, path):
    from backend.domain.electrical_workbook_blocks import component_key
    prior = set()
    for output in state.outputs:
        evidence = output.get('evidence', {})
        if output['operation'] == 'result_update':
            prior.add(evidence['result_id'])
        elif output['operation'] == 'batch_assembly':
            prior.update(evidence.get('result_ids', []))
    candidates = [r for r in state.results if component_key(r) and r['result_id'] in prior and r['matrix_id'] == context['matrix_id']]
    if not candidates:
        return []
    rows = service.result_writer.inspect_electrical(path, candidates)
    accepted = {(e['result_id'], e['actual']) for e in retained_decisions(state, 'electrical_reconciliation')
                if e.get('resolution') == 'keep_word'}
    return [{**row, **({'resolution':'keep_word'} if not row['matches'] and (row['result_id'], row['actual']) in accepted else {})} for row in rows]


def write_selected(service, project_id, request):
    state, context, output = service._section_copy(project_id, request)
    results = [service._confirmed_result(state, context, key) for key in dict.fromkeys(request['result_ids'])]
    if not results or any(not r.get('data',{}).get('force_component') for r in results):
        raise ValueError('Select reviewed force components.')
    def key(result):
        t = result['target']
        return t['group_id'], t['row_id'], t['step_token'], result['data']['force_component']
    if len({key(r) for r in results}) != len(results):
        raise ValueError('Select only one measurement per step and direction.')
    active = set(service.active_result_ids(state))
    differences = current_differences(state)
    results = [r for r in results if r['result_id'] not in active or r['result_id'] in differences]
    if not results:
        return state
    evidence = {'result_ids': [r['result_id'] for r in results],
                'resolved': [{**differences[r['result_id']], 'resolution':'restore_source'} for r in results if r['result_id'] in differences]}
    def check():
        current, now = service._editable(project_id, state.revision)
        for result in results:
            service._confirmed_result(current, now, result['result_id'])
    return service._updated_copy(state, context, output, 'force_update', state.revision,
        lambda source, target: service.result_writer.write_force(source, target, results),
        check, evidence)


def keep_word(service, project_id, request):
    state, _, output = service._section_copy(project_id, request)
    differences = current_differences(state)
    from backend.application.report_authoring.word_verdicts import current
    item = differences.get(request['result_id']) or current(state).get(request['result_id'])
    if not item or item['actual'] != request['actual']:
        raise ReportAuthoringConflict('The selected Word difference changed. Review the current text.')
    if not item['actual'].strip():
        raise ValueError('The Word measurement is missing. Restore it before marking this step as written.')
    if item.get('resolution') == 'keep_word':
        return state
    # Attach the decision to its retained working copy; do not manufacture a new DOCX.
    outputs = list(state.outputs)
    base_index = max(i for i, out in enumerate(outputs) if out['operation'] == 'prepare_base')
    base = outputs[base_index]
    evidence = base.get('evidence', {})
    family = 'electrical_reconciliation' if any(r['result_id'] == item['result_id'] for r in evidence.get('electrical_reconciliation', [])) else 'force_reconciliation'
    if item['direction'] == 'verdict':
        family = 'word_verdicts'
    rows = [{**row, 'resolution':'keep_word', 'reviewed_at':service._now(), 'decision_output_id':output['output_id'],
             'confirmed_by':request['confirmed_by']} if row['result_id'] == item['result_id'] else row
            for row in evidence[family]]
    outputs[base_index] = {**base, 'evidence': {**evidence, family:rows}}
    return save_metadata(service, replace(state, outputs=tuple(outputs)), state.revision)
