"""Read-only report views of the existing LLCR authority; no duplicate result store."""
from dataclasses import asdict
from decimal import Decimal
from hashlib import sha256
import json

from backend.application.report_authoring.matrix_evidence import invalidated_steps, word_step


def dataset_sha256(dataset):
    def decimal(value):
        if isinstance(value, Decimal):
            return str(value)
        raise TypeError(f'Unsupported dataset value: {type(value).__name__}')
    snapshot = asdict(dataset)
    # Applied report evidence predates raw lineage: older readers substituted the
    # calculated result in these three fingerprint fields. Keep that wire identity
    # here, while leaving absent raw readings unavailable in the workspace.
    for entry in snapshot['payload']['entries']:
        for measurement in entry['measurements']:
            if measurement['raw_value'] is None:
                measurement['raw_value'] = measurement['value']
            if not measurement['raw_unit']:
                measurement['raw_unit'] = measurement['unit']
            if not measurement['raw_source_cell']:
                measurement['raw_source_cell'] = measurement['source_cell']
    return sha256(json.dumps(snapshot, sort_keys=True, separators=(',', ':'),
        ensure_ascii=False, allow_nan=False, default=decimal).encode('utf-8')).hexdigest()


def entry_id(dataset, entry):
    return f'llcr:{dataset.dataset_id}:{entry.result_id}'


def describe_dataset(dataset):
    return {'dataset_id': dataset.dataset_id, 'revision': dataset.revision,
        'source_file_name': dataset.source.file_name, 'source_sha256': dataset.source.sha256,
        'entries': [{'entry_id': entry_id(dataset, item), 'group_id': item.confirmed_group_id,
            'row_id': item.confirmed_row_id, 'group_label': item.group_label,
            'step_token': item.matrix_step_token, 'stage': item.stage, 'stage_label': item.stage_label,
            'outcome': item.confirmed_outcome,
            'summary': {'min': str(item.summary_min), 'max': str(item.summary_max),
                'average': str(item.summary_average), 'unit': item.requirement_unit}}
            for item in dataset.payload.entries]}


def coverage_results(dataset):
    return tuple({'result_id': entry_id(dataset, item), 'kind': 'llcr',
        'target': {'group_id': item.confirmed_group_id, 'row_id': item.confirmed_row_id,
            'group_label': item.group_label, 'step_token': item.matrix_step_token},
        'outcome': 'pending' if item.confirmed_outcome == 'not_determined' else item.confirmed_outcome,
        'data': {'source_file_name': dataset.source.file_name, 'source_range': item.source_range}}
        for item in dataset.payload.entries)


def applied_dataset_evidence(outputs):
    for output in reversed(outputs):
        evidence = output.get('evidence', {})
        if 'current_dataset' in evidence:
            return evidence['current_dataset']
        if output.get('operation') == 'prepare_base':
            return evidence.get('llcr_dataset_reconciliation')
        if output.get('operation') == 'llcr_update':
            return {'dataset_id': evidence.get('dataset_revision_id'),
                    'sha256': evidence.get('llcr_dataset_sha256')}
        if output.get('operation') == 'batch_assembly' and evidence.get('llcr_dataset_id'):
            return {'dataset_id': evidence['llcr_dataset_id'],
                    'sha256': evidence.get('llcr_dataset_sha256')}
    return None


def previously_applied_entries(outputs, dataset):
    """Include only entries actually adopted from this exact dataset revision."""
    if not dataset:
        return set()
    applied = set()
    for output in outputs:
        receipt = applied_dataset_evidence([output])
        if not receipt or receipt.get('dataset_id') != dataset.dataset_id or receipt.get('appendix_issues'):
            continue
        if 'rows' not in receipt:
            return {entry_id(dataset, entry) for entry in dataset.payload.entries}
        applied.update(row['result_id'] for row in receipt['rows'] if not row['issues'])
    return applied


def _worksheet_steps(receipt):
    return {(row['group_id'], row['row_id'], row['step_token'])
            for key in ('worksheet_rows', 'worksheet_body') for row in receipt.get(key, ())}


def current_dataset_receipt(previous, edit, results):
    """Carry only the current dataset reference and the targets superseded since adoption."""
    if (new := applied_dataset_evidence([edit])) or edit.get('operation') == 'prepare_base':
        return new
    receipt = applied_dataset_evidence([previous])
    if not receipt:
        return None
    evidence = edit.get('evidence', {})
    replaced = {tuple(v) for v in receipt.get('replaced_steps', ())} | _worksheet_steps(evidence)
    ids = set(evidence.get('result_ids', ())) | {evidence.get('result_id')}
    replaced.update(tuple(r['target'][k] for k in ('group_id', 'row_id', 'step_token'))
                    for r in results if r['result_id'] in ids)
    retired = {tuple(v) for v in receipt.get('retired_steps', ())} | invalidated_steps(evidence)
    return dict(receipt, replaced_steps=sorted(replaced), retired_steps=sorted(retired))


def _retained_entries(state, dataset, digest, source_sha):
    """Find the last receipt for these exact bytes, then follow only its own parents."""
    outputs = {item['output_id']: item for item in state.outputs}
    output = next((item for item in reversed(state.outputs)
                   if item.get('artifact', {}).get('sha256') == source_sha), None)
    if output is None:
        return None
    entries = {entry_id(dataset, entry): (entry.confirmed_group_id, entry.confirmed_row_id, entry.matrix_step_token)
               for entry in dataset.payload.entries}
    results = {result['result_id']: result['target'] for result in state.results}
    remaining = set(entries)
    visited = set()
    while output and output['output_id'] not in visited:
        visited.add(output['output_id'])
        operation = output['operation']
        receipt = output.get('evidence', {})
        previous = applied_dataset_evidence([output])
        if previous:
            if previous['dataset_id'] != dataset.dataset_id or previous['sha256'] not in {None, digest}:
                return set()
            replaced = {tuple(v) for v in previous.get('replaced_steps', ())}
            retired = {tuple(v) for v in previous.get('retired_steps', ())}
            remaining.difference_update(key for key, target in entries.items() if target in replaced)
            remaining.difference_update(entry_id(dataset, item) for item in dataset.payload.entries
                                        if word_step(item.group_label, item.matrix_step_token) in retired)
            if operation == 'prepare_base' or 'rows' in previous:
                if previous.get('appendix_issues'):
                    return set()
                return remaining & {row['result_id'] for row in previous.get('rows', []) if not row['issues']}
            # A single or batch LLCR write validates every step and Appendix A before publication.
            return remaining
        if operation == 'result_update':
            written = [receipt.get('result_id')]
        elif operation == 'incremental_save':
            # Ordinary worksheet rows cannot grant or retire LLCR credit for unrelated steps.
            replaced = _worksheet_steps(receipt)
            remaining.difference_update(key for key, target in entries.items() if target in replaced)
            written = []
        elif 'matrix_invalidated_steps' in receipt:
            retired = invalidated_steps(receipt)
            remaining.difference_update(entry_id(dataset, item) for item in dataset.payload.entries
                                        if word_step(item.group_label, item.matrix_step_token) in retired)
            written = []
        elif operation == 'force_update':
            written = receipt.get('result_ids')
        elif operation == 'verdict_restore':
            written = receipt.get('measurement_ids')
        elif operation == 'batch_assembly' and not receipt.get('mapping_snapshots'):
            written = receipt.get('result_ids')
        elif operation in {'equipment_update', 'photo_replacement'} or (
                operation == 'chapter_update' and receipt.get('chapter') in {0, 1, 2, 3, 4, 5, 8}):
            written = []
        else:
            # A new base, an unknown edit or a general text replacement has no preservation guarantee.
            return set()
        if written is None or any(key not in results for key in written):
            return set()
        replaced = {tuple(results[key].get(k) for k in ('group_id', 'row_id', 'step_token')) for key in written}
        if any(None in target for target in replaced):
            return set()
        remaining.difference_update(key for key, target in entries.items() if target in replaced)
        output = outputs.get(output.get('parent_output_id'))
    return set()


def reconcile_dataset(service, state, context, path, source_sha):
    if not service.sections or not hasattr(service.sections, 'current_llcr_dataset'):
        return None
    dataset, _ = service.sections.current_llcr_dataset(state.project_id,context['matrix_id'])
    writer = getattr(service.sections,'writer',None)
    inspect = getattr(writer,'inspect_llcr_adoption',None)
    if not dataset or not inspect:
        return None
    digest = dataset_sha256(dataset)
    prior = any(previous and previous['dataset_id'] == dataset.dataset_id and previous['sha256'] in {None, digest}
                for previous in (applied_dataset_evidence([output]) for output in state.outputs))
    retained = _retained_entries(state, dataset, digest, source_sha)
    try:
        result = inspect(path, dataset, retained_entry_ids=retained)
    except ValueError as exc:
        if not prior:
            return None
        return {'dataset_id':dataset.dataset_id,'sha256':digest,'rows':[], 'appendix_issues':[str(exc)]}
    return result if prior or result['anchored'] else None


def changed_dataset_targets(service, state, context, path, previous_sha):
    """Recheck Appendix A against the adopted dataset, retaining links from the previous Word."""
    applied = applied_dataset_evidence(state.outputs)
    if not applied:
        return []
    dataset, _ = service.sections.current_llcr_dataset(state.project_id, context['matrix_id'])
    if not dataset or dataset.dataset_id != applied['dataset_id']:
        return []
    checked = reconcile_dataset(service, state, context, path, previous_sha)
    valid = set()
    if checked and not checked.get('appendix_issues'):
        valid = {row['result_id'] for row in checked['rows'] if not row['issues']}
    return [item['target'] for item in coverage_results(dataset) if item['result_id'] not in valid]


def coverage_adoption(state, dataset, applied, projected):
    """A subsequent write to a result row supersedes that row's prior dataset adoption."""
    evidence = applied_dataset_evidence(state.outputs)
    if not dataset or not evidence or evidence['dataset_id'] != dataset.dataset_id:
        return applied, {}
    def target(item):
        return tuple(item['target'][k] for k in ('group_id','row_id','step_token'))
    steps = {item['result_id']:target(item) for item in projected}
    records = {item['result_id']:item for item in state.results}
    if evidence['sha256'] not in {None, dataset_sha256(dataset)}:
        # Changed bytes remain a candidate. They cannot prove what was written.
        adopted = set()
        problems = {key: ['LLCR has changed since the Word copy was written. Review and reapply it.']
                    for key in steps}
    elif 'rows' in evidence:
        details = {item['result_id']:item['issues'] for item in evidence['rows']}
        problems = {key:[*details.get(key,[]),*evidence.get('appendix_issues',[])] for key in steps}
        adopted = {key for key in steps if key in details and not problems[key]}
    else:
        adopted, problems = set(steps), {}
    replaced = {tuple(v) for v in evidence.get('replaced_steps', ())}
    retired = {tuple(v) for v in evidence.get('retired_steps', ())}
    if retired:
        replaced.update(target(item) for item in projected
                        if word_step(item['target']['group_label'], item['target']['step_token']) in retired)
    for output in reversed(state.outputs):
        if applied_dataset_evidence([output]) or output.get('operation')=='prepare_base':
            break
        receipt = output.get('evidence',{})
        replaced.update(_worksheet_steps(receipt))
        retired = invalidated_steps(receipt)
        if retired:
            replaced.update(target(item) for item in projected
                            if word_step(item['target']['group_label'], item['target']['step_token']) in retired)
        ids = receipt.get('result_ids',[]) if output.get('operation') in {'batch_assembly','force_update'} else []
        if output.get('operation')=='result_update':
            ids = [receipt['result_id']]
        replaced.update(target(records[key]) for key in ids if key in records)
    adopted = {key for key in adopted if steps[key] not in replaced}
    authoritative = {steps[key] for key in adopted}
    if 'rows' not in evidence:
        # A full dataset write superseded older ordinary results even if its digest later changed.
        authoritative.update(set(steps.values()) - replaced)
    applied = [key for key in applied if key not in records or target(records[key]) not in authoritative]
    return [*applied,*sorted(adopted)], {key:issues for key,issues in problems.items() if issues and steps[key] not in replaced}


def word_coverage(state, current, projected, store, applied):
    """Separate the current candidates from a superseded dataset still present in Word."""
    receipt = applied_dataset_evidence(state.outputs)
    if not receipt:
        return applied, {}, ()
    if current and receipt['dataset_id'] == current.dataset_id:
        adopted, issues = coverage_adoption(state, current, applied, projected)
        return adopted, issues, ()
    previous = store.get_dataset(receipt['dataset_id']) if store else None
    if previous is None or previous.project_id != state.project_id:
        return applied, {}, ()
    historical = coverage_results(previous)
    retained, issues = coverage_adoption(state, previous, applied, historical)
    stale = tuple(item for item in historical if item['result_id'] in retained or item['result_id'] in issues)
    return [key for key in applied if key in retained], {}, stale
