"""Version boundaries for engineering evidence after a completed retest.

Only immutable identities are captured. The live validity checks still own the
decision, the source, and whether the exact Word row was adopted.
"""
from collections import defaultdict

from backend.domain.report_authoring import ReportAuthoringConflict
from . import cr_retest, llcr_assignments, llcr_retest
from .delivery_scope import step_key
from .llcr_projection import entry_id
from .retest_diagnostics import rejected_llcr

REVIEW = 'Retest completed. Verify the new observation or confirm the applicable measurements in Report.'
SOURCE = 'Retest completed. Import and confirm the retest measurements, then check their Word adoption.'
INITIAL = 'The initial LLCR was retested. Recheck its confirmation and the dependent ΔR.'
OLD_SOURCE = 'These readings predate the retest. Import the retest measurements before confirming.'
LLCR_REVIEW = ('Some raw LLCR readings cannot be distinguished from measurements before the retest. '
               'Check the samples and import the retest workbook before adopting these results.')
LLCR_ASSIGNED = ('These LLCR readings match a source assigned to this step before the retest request. '
                 'Check the samples and import the actual retest measurements.')


def _datasets(ws, plan):
    sections = ws.authoring.sections
    store = sections and sections.dataset_store
    if not store:
        return []
    return [d for d in store.list_datasets(plan['project_id']) if d.confirmed_matrix_id == plan['matrix_id']]


def _delta(result):
    data = result['data']
    return result['kind'] in ('cr', 'resistance_stages') and any(
        item.get('quantity', data.get('quantity')) == 'delta' for item in data.get('rows', ()))


def capture(ws, measurement_store, plan, event, events=()):
    project, matrix, group = plan['project_id'], plan['matrix_id'], event['group_id']
    selected = {(group, step['row_id'], step['step_token']) for step in event['steps']}
    drafts = {step_key(d): d for d in ws.store.rows(project, matrix)}
    affected = set(selected)
    ids, sources, fingerprints = defaultdict(list), defaultdict(set), defaultdict(set)
    if measurement_store:
        from .measurement_summary import measurement_rows

        linked = ws.store.associated_steps(project, matrix)
        reviews = measurement_store.reviews(project, matrix)
        measurements, _ = measurement_rows(ws, measurement_store, plan, drafts, linked, reviews=reviews)
        affected.update(step_key(item) for item in measurements
                        if item.get('baseline') and step_key(item['baseline']) in selected)
        windows = llcr_assignments.cutoffs(event, llcr_assignments.requests(events))
        cr_windows = {key: windows[key] for group in plan["groups"] for row in group["rows"]
                      if (key := (group["id"], row["row_id"], row["token"])) in windows
                      and "cr" in row.get("metrics", ())}
        for key, signature in cr_retest.assigned_inputs(measurement_store, project, matrix, reviews, cr_windows):
            fingerprints[key].add(signature)
        for key, samples in llcr_retest.reviewed_inputs(
                measurement_store, project, matrix, reviews, selected, windows):
            fingerprints[key].update(samples)
        for item in (row for review in reviews for row in review['rows']):
            if item['status'] == 'confirmed':
                if digest := item.get('source_sha256'):
                    sources[step_key(item)].add(digest)
                if fingerprint := item.get('source_fingerprint'):
                    fingerprints[step_key(item)].add(fingerprint)

    # Follow the LLCR order used by the importer. A later absolute reading
    # is independent, even when the legacy dataset calls it "initial".
    stages = [(group, s['row_id'], s['token']) for g in plan['groups'] if g['id'] == group
              for s in g['rows'] if 'llcr' in s.get('metrics', ())]
    initial_retested = bool(stages and stages[0] in selected)
    for key in selected.intersection(stages):
        fingerprints[key].add(llcr_retest.POINT_HISTORY)
    for result in ws.authoring.repository.get(project).results:
        if result['matrix_id'] != matrix:
            continue
        key = step_key(result['target'])
        ids[key].append(result['result_id'])
        if digest := result.get('source_sha256'):
            sources[key].add(digest)
        if key in selected and key in stages and result['kind'] == 'resistance_stages':
            data = result['data']
            fingerprints[key].update(llcr_retest.block_inputs(data.get('sheet_name'), data['rows']))
        if initial_retested and key in stages[1:] and _delta(result):
            affected.add(key)
    datasets = _datasets(ws, plan)
    for dataset in datasets:
        for _, source, samples in llcr_retest.dataset_inputs(dataset, selected):
            fingerprints[source].update(samples)
        for entry in dataset.payload.entries:
            key = llcr_retest.entry_key(entry)
            ids[key].append(entry_id(dataset, entry))
            sources[key].add(dataset.source.sha256)
            if dataset is datasets[-1] and initial_retested and key in stages[1:] and entry.stage == 'delta':
                affected.add(key)
    return dict(rows=[dict(row_id=key[1], step_token=key[2], dependent=key not in selected,
                           dataset_revision=datasets[-1].revision if datasets else 0,
                           version=drafts.get(key, {}).get('version', 0), result_ids=ids[key],
                           sources=sorted(sources[key]), fingerprints=sorted(fingerprints[key]))
                      for key in sorted(affected)])


def completed_steps(events, matrix):
    """Last completion per exact step. Cancellation of a later round cannot erase it."""
    result = {}
    requested = llcr_assignments.requests(events)
    for event in events:
        if event['matrix_id'] != matrix or event['action'] != 'complete':
            continue
        windows = llcr_assignments.cutoffs(event, requested)
        for row in event['basis']['rows']:
            key = event['group_id'], row['row_id'], row['step_token']
            prior = result.get(key, {})
            result[key] = dict(row, completion=event['request_id'],
                               legacy_basis=llcr_retest.legacy_basis(row, prior, windows.get(key)),
                               sources=set(row['sources']).union(prior.get('sources', ())),
                               fingerprints=set(row['fingerprints']).union(prior.get('fingerprints', ())))
    return result


def boundaries(store, project, matrix):
    return completed_steps(store.management_events(project), matrix)


def observation(draft, limits):
    limit = draft and limits.get(step_key(draft))
    if limit and draft.get('decision') and draft['version'] <= limit['version']:
        return dict(draft, decision=None, retest_review=True)
    return draft


def outdated(limit, measurement):
    return limit and (not measurement or measurement.get('retest_completion') != limit['completion'])


def old_readings(limit, digest, fingerprint=None):
    return digest in limit['sources'] or fingerprint in limit['fingerprints']


def measurement_history(ws, store, plan, limits, reviews, sources=None):
    """Share direct LLCR boundaries between the review and the worksheet index."""
    if not limits:
        return {}
    affected = {(g['id'], s['row_id'], s['token']) for g in plan['groups']
                for s in g['rows'] if 'llcr' in s.get('metrics', ())}
    relevant = {key: limits[key] for key in affected.intersection(limits)}
    if any(row['legacy_basis'] for row in relevant.values()):
        project = plan['project_id']
        llcr_retest.restore_history(relevant, affected, project, plan['matrix_id'],
                                    getattr(ws.authoring.sections, 'dataset_store', None),
                                    lambda: ws.authoring.repository.get(project).results,
                                    store, reviews=reviews, sources=sources)
    return llcr_retest.prior_inputs(relevant)


def report_limits(service, project, matrix, *, context=None, state=None):
    if not getattr(service, 'worksheet', None) or not matrix:
        return {}
    events = service.worksheet().store.management_events(project)
    limits = completed_steps(events, matrix)
    if limits and context:
        if state:
            llcr_retest.restore_vi_history(limits, events, matrix, context.get('llcr_intents', ()), state.results)
        targets = {step_key(step) for step in context.get('llcr_intents', ())}
        llcr_retest.restore_history(limits, targets, project, matrix, getattr(service.sections, 'dataset_store', None),
                                    lambda: (state or service.repository.get(project)).results,
                                    getattr(service, 'measurement_store', None))
    return limits


def check_source(limits, target, source_sha256, *, data=None, context=None):
    if data and limits and llcr_retest.stale_result(limits, target, data, context):
        rejected_llcr('llcr_result_confirmation')
        raise ReportAuthoringConflict(LLCR_REVIEW)
    if limit := limits.get(step_key(target)):
        if old_readings(limit, source_sha256):
            raise ReportAuthoringConflict(OLD_SOURCE)
        return limit['completion']


def dataset_errors(limits, dataset):
    if not dataset or not limits:
        return
    prior = llcr_retest.prior_inputs(limits)
    errors = {}
    for target, source, samples in llcr_retest.dataset_inputs(dataset, prior):
        if llcr_retest.indistinguishable(prior[source], samples):
            errors[target] = INITIAL if target != source else LLCR_REVIEW
    for entry in dataset.payload.entries:
        key = llcr_retest.entry_key(entry)
        limit = limits.get(key)
        if limit and (dataset.revision <= limit.get('dataset_revision', 0)
                      or old_readings(limit, dataset.source.sha256)):
            errors.setdefault(key, INITIAL if limit['dependent'] else OLD_SOURCE)
        if key in errors:
            yield entry_id(dataset, entry), errors[key]


def dataset_issue(events, dataset, store, reports, measurements):
    limits = completed_steps(events, dataset.confirmed_matrix_id)
    if limits:
        targets = {llcr_retest.entry_key(entry) for entry in dataset.payload.entries}
        llcr_retest.restore_history(limits, targets, dataset.project_id, dataset.confirmed_matrix_id, store,
                                    lambda: reports.get(dataset.project_id).results, measurements)
    issue = next((reason for _, reason in dataset_errors(limits, dataset)), None)
    if issue:
        rejected_llcr('llcr_dataset_adoption')
    return issue


def retained_errors(service, state, context, dataset=None):
    limits = report_limits(service, state.project_id, context.get('matrix_id'), context=context, state=state)
    errors = {ident: INITIAL if limit['dependent'] else SOURCE
              for limit in limits.values() for ident in limit['result_ids']}
    if limits:
        for result in state.results:
            limit = limits.get(step_key(result['target']))
            if limit and old_readings(limit, result.get('source_sha256')):
                errors.setdefault(result['result_id'], OLD_SOURCE)
            elif result['matrix_id'] == context['matrix_id'] and llcr_retest.stale_result(
                    limits, result['target'], result['data'], context):
                errors.setdefault(result['result_id'], LLCR_REVIEW)
    errors.update(dataset_errors(limits, dataset))
    return errors
