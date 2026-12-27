"""Compare the adopted Word row's overall engineering verdict independently of its readings."""
from dataclasses import replace
import json
from hashlib import sha256
from backend.domain.force_semantics import force_direction, force_directions, force_issue, force_row_verdict
from backend.domain.electrical_workbook_blocks import component_key, step_families
from backend.application.report_authoring.matrix_evidence import invalidated_results, retained_decisions
from backend.domain.report_authoring import ReportAuthoringConflict


def row_key(result):
    step = result['target']
    return tuple(step[k] for k in ('group_id','row_id','step_token'))


def row_id(step):
    return 'verdict-' + sha256(json.dumps(step).encode()).hexdigest()[:32]


def expected_verdict(results):
    sample = results[0]
    if any(force_issue(sample['target'], r, retained=True) for r in results):
        return 'Pending'
    if len(force_directions(sample['target']['test_item'])) > 1 and not all(map(force_direction, results)):
        return 'N/A' if len(results) == 1 and sample['outcome'] == 'not_applicable' else 'Pending'
    if force_direction(sample):
        return force_row_verdict(sample, results, include_peers=False)
    family = {r['data'].get('force_component') or component_key(r) for r in results}
    required = set().union(*(r.get('profile', {}).get('required_components', []) for r in results))
    required.update(step_families(sample['target']) & {'ir','dwv'})
    outcomes = {r['outcome'] for r in results}
    if required - family:
        return 'Pending'
    if 'fail' in outcomes:
        return 'Fail'
    if 'pending' in outcomes:
        return 'Pending'
    return 'Pass' if 'pass' in outcomes else 'N/A'


def record_written(service, state, record, path):
    """Freeze the actual generated row verdict and the adopted component combination."""
    evidence = record.get('evidence', {})
    changed = set(evidence.get('result_ids', []))
    if evidence.get('result_id'):
        changed.add(evidence['result_id'])
    if not changed:
        return
    results = {r['result_id']:r for r in state.results if r.get('data', {}).get('force_component') or component_key(r)}
    steps = {row_key(results[i]) for i in changed if i in results}
    if not steps:
        return
    groups = {}
    pending = replace(state, outputs=(*state.outputs, record))
    for identifier in service.active_result_ids(pending):
        r = results.get(identifier)
        if r and row_key(r) in steps:
            groups.setdefault(row_key(r), []).append(r)
    if not groups:
        return
    values = service.result_writer.inspect_verdicts(path, {k:items[0] for k,items in groups.items()})
    manual = current(state)
    evidence['written_verdicts'] = [
        {'result_id':row_id(step), 'measurement_ids':sorted(r['result_id'] for r in members),
         'expected':manual.get(row_id(step), {}).get('expected', values[step]), 'word_verdict':values[step]}
        for step,members in groups.items()]


def reconcile(service, state, path, measurements):
    groups = {}
    adopted = {d['result_id'] for d in measurements}
    changed = {d['result_id'] for d in measurements if not d['matches']}
    for result in state.results:
        if result['result_id'] in adopted:
            groups.setdefault(row_key(result), []).append(result)
    if not groups:
        return []
    prior = [d for d in retained_decisions(state, 'word_verdicts') if d.get('resolution') == 'keep_word']
    actual = service.result_writer.inspect_verdicts(path, {step:records[0] for step,records in groups.items()})
    differences = []
    saved = list(retained_decisions(state, 'written_verdicts'))
    for step, results in groups.items():
        ids = sorted(r['result_id'] for r in results)
        recorded = next((d for d in reversed(saved) if d['result_id'] == row_id(step) and d['measurement_ids'] == ids), None)
        force = force_direction(results[0]) or len(force_directions(results[0]['target']['test_item'])) > 1
        expected = recorded['expected'] if recorded and not force else expected_verdict(results)
        value = actual[step]
        if value.strip().casefold() == expected.casefold():
            continue
        # A recorded source outcome cannot be offered as a restoration while
        # either force measurement is missing or has been edited in Word.
        if force and changed.intersection(ids):
            expected = 'Pending'
            if value.strip().casefold() == 'pending':
                continue
        target = results[0]['target']
        item = {'result_id':row_id(step), 'direction':'verdict', 'target':target, 'measurement_ids':ids,
                'actual':value, 'expected':expected, 'source_cell':f"Group {target['group_label']} / Step {target['step_token']} / Comment",
                'matches':False}
        accepted = next((p for p in reversed(prior) if all(p[k] == item[k] for k in ('result_id','actual','expected','measurement_ids'))), None)
        if accepted:
            item = {**item, 'resolution':'keep_word', 'reviewed_at':accepted.get('reviewed_at'), 'confirmed_by':accepted.get('confirmed_by')}
        differences.append(item)
    return differences


def current(state):
    differences = {}
    for out in state.outputs:
        evidence = out.get('evidence', {})
        if out['operation'] == 'prepare_base':
            differences = {d['result_id']:d for d in evidence.get('word_verdicts', [])}
        elif 'matrix_invalidated_steps' in evidence:
            retired = invalidated_results(state.results, evidence)
            differences = {key: row for key, row in differences.items()
                           if retired.isdisjoint(row['measurement_ids'])}
        elif out['operation'] == 'verdict_restore':
            differences.pop(evidence['result_id'], None)
    return differences


def editable_result(state, result):
    difference = current(state).get(row_id(row_key(result)))
    if not difference:
        return result
    return {**result, 'profile':{**result.get('profile', {}), 'word_verdict_decision':difference}}


def restore(service, project_id, request):
    state, context, output = service._section_copy(project_id, request)
    item = current(state).get(request['result_id'])
    if not item or item['actual'] != request['actual']:
        raise ReportAuthoringConflict('The Word verdict changed. Review the current report.')
    representative = next(r for r in state.results if r['result_id'] in item['measurement_ids'])
    force = force_direction(representative) or len(force_directions(representative['target']['test_item'])) > 1

    def validate(snapshot, authority):
        if force:
            return service._confirmed_results(snapshot, authority, item['measurement_ids'], include_peers=False)
        from .retest_evidence import retained_errors
        retired = retained_errors(service, snapshot, authority)
        for identifier in item['measurement_ids']:
            if reason := retired.get(identifier):
                raise ReportAuthoringConflict(reason)

    reviewed = validate(state, context)
    if force:
        from backend.application.report_authoring.force_adoption import current_differences
        changed = set(item['measurement_ids']).intersection(current_differences(state))
        expected = 'Pending' if changed else expected_verdict(reviewed)
        if expected != item['expected']:
            raise ReportAuthoringConflict('The saved force verdict is stale. Review both directions before restoring it.')

    def revalidate():
        current_state, now = service._editable(project_id, state.revision)
        validate(current_state, now)

    evidence = {**item, 'resolution':'restore_source', 'confirmed_by':request['confirmed_by'], 'reviewed_at':service._now()}
    return service._updated_copy(state, context, output, 'verdict_restore', state.revision,
        lambda source, target: service.result_writer.restore_verdict(source, target, representative, item['actual'], item['expected']),
        revalidate, evidence)
