"""Load the small block index. Only legacy signatures need their workbook rechecked."""
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from backend.domain.report_authoring import ReportAuthoringConflict
from . import cr_retest, llcr_retest, retest_evidence
from .delivery_scope import step_key
from .force_evidence import check_components, join_force
from .resistance_review import baseline_applies, report_reference
from .resistance_targets import dataset_steps
from .measurement_recheck import SourceChecks
from .measurement_sources import source_index
from .measurement_targets import _different_stage, bind, claim_counts, electrical_targets
from .measurement_review import _digest, _ident, _latest, _prior_versions


def recover(ws, store, project, matrix, overview=False):
    plan = ws._plan(project, matrix)
    result = recover_plan(ws, store, plan, overview)
    return result if overview else ws.editing_context(plan, result)


def recover_plan(ws, store, plan, overview=False):
    result = ws.recover_plan(plan)
    drafts = {step_key(d): d for d in result['rows']}
    blocked = {step_key(d) for d in result['blocked']}
    rows, _ = measurement_rows(ws, store, plan, drafts, blocked, overview=overview)
    # Keep the existing worksheet contract of one projected row per step.
    counts = Counter(step_key(item) for item in rows)
    measured_resistance = {step_key(item) for item in rows if item.get('measurement')}
    measurements = {step_key(item): item for item in rows}
    for key in measured_resistance:
        if counts[key] > 1:
            measurements[key].pop('measurement', None)
            measurements[key].update(status='review', outcome='pending', basis='')
    if overview:
        result['blocked'].extend(_ident(m) for k, m in measurements.items() if k not in blocked)
    elif measurements:
        result['measurements'] = list(measurements.values())
    return result


@dataclass
class ResistanceClaims:
    """Expose assignments for one measurement type from the existing worksheet check."""

    metric: str

    confirmed: dict = field(default_factory=dict)
    mapped: dict = field(default_factory=lambda: defaultdict(list))
    ambiguous: set = field(default_factory=set)
    unmapped: bool = False


def measurement_rows(ws, store, plan, drafts, blocked, *, overview=False, limits=None, reviews=None, resistance_claims=None, unresolved=None):
    """Recheck each claim before collapsing steps. Keep the signed history separate."""
    project, matrix = plan['project_id'], plan['matrix_id']
    sources = store.sources(project, details=False)
    if not sources:
        return [], {}
    if limits is None:
        limits = retest_evidence.boundaries(ws.store, project, matrix)
    identity_ok = not overview
    number = None
    if identity_ok:
        try:
            number = ws.authoring.project_context(project, require_matching_ltr=True)['dl_number']
        except ReportAuthoringConflict:
            identity_ok = False
    # Each small index is produced by the parser on the same immutable row as
    # its readings. Only the specialist view needs the readings themselves.
    for source in sources:
        source['blocks'] = source.get('index', [])
    _, canonical = source_index(sources)
    links = _prior_versions(sources, canonical)
    checks = SourceChecks(ws, project, number, canonical)
    if reviews is None:
        reviews = store.reviews(project, matrix)
    latest = _latest(reviews)
    snapshot = ws.matrices.get_active_by_project(project)
    if (not snapshot or snapshot.version.project_id != project
            or snapshot.version.confirmed_matrix_id != matrix):
        raise ReportAuthoringConflict('The confirmed Matrix changed. Reopen the step from Workbench.')
    targets = electrical_targets(snapshot, plan, ws.read_points)
    if identity_ok and any(b['metric'] == 'llcr' for s in sources for b in s['blocks']):
        blocked = blocked | dataset_steps(ws, project, matrix, targets)
    join_force(canonical, targets)
    mapped = []
    for source in canonical.values():
        if not source['current']:
            continue
        for block in source['blocks']:
            key = source['id'] + ':' + block['block_id']
            old = checks.previous(key, latest, links)
            if old and block['metric'] == 'force' and old.get('source_fingerprint') != block.get('fingerprint'):
                old = None
            row = bind(source, block, targets, old, {})
            mapped.append((source, row, old, block))
    claims = claim_counts(r for _, r, _, _ in mapped)
    stale = _retired_inputs(ws, store, plan, limits, reviews, mapped) if identity_ok else set()
    if identity_ok and limits:
        stale.update(_retired_cr_inputs(store, project, matrix, limits, reviews, mapped))
    measurements, verified = [], {}
    # Independent of worksheet order, verify initial applicability before a delta.
    mapped.sort(key=lambda item: bool(item[1].get('baseline_id')))
    for source, row, previous, block in mapped:
        target = targets.get(row['claim_id'])
        collect_resistance = resistance_claims is not None and block['metric'] == resistance_claims.metric
        if not target or row['excluded']:
            if unresolved is not None and not row['excluded']:
                unresolved.update(step_key(targets[choice]) for choice in row['choices'] if choice in targets)
            if collect_resistance and not row['excluded']:
                resistance_claims.unmapped = True
                resistance_claims.ambiguous.update(step_key(targets[choice]) for choice in row['choices'])
            continue
        key = step_key(target)
        if collect_resistance:
            resistance_claims.mapped[key].append((source['id'], block['block_id']))
        valid = (identity_ok and previous and previous['status']=='confirmed' and key not in blocked
                 and block.get('fingerprint') and previous.get('source_fingerprint') == block['fingerprint']
                 and not _different_stage(block, target)
                 and previous.get('project_dl') == number and previous['target_id'] == target['id'] and previous['target_hash'] == _digest(target)
                 and previous['draft_version'] == drafts.get(key, {}).get('version', 0)
                 and claims[target['id'],row['metric']] == 1)
        if row['id'] in stale or retest_evidence.outdated(limits.get(key), previous):
            valid = False
        initial = verified.get(row.get('baseline_id'))
        if row.get('baseline_id') and not baseline_applies(initial, previous):
            valid = False
        issue = check_components(checks, source, block, block['fingerprint']) if valid else ''
        if issue:
            valid = False
        if valid:
            verified[row['id']] = previous
            if collect_resistance:
                resistance_claims.confirmed[key] = (previous['id'], previous['version'])
        measurement = dict(_ident(target), status='confirmed' if valid else 'review',
                           outcome=previous['suggested'] if valid else 'pending',
                           summary=previous['summary'] if previous else '',
                           source_name=source['name'], basis=previous['word_basis'] if valid else '',
                           confirmed_by=previous['confirmed_by'] if valid else '',
                           confirmed_at=previous['confirmed_at'] if valid else '')
        if issue:
            measurement['source_issue'] = issue
        if valid and (reference := report_reference(previous)):
            measurement['measurement'] = reference
        if valid and previous.get('measurement_grid'):
            measurement['measurement_grid'] = previous['measurement_grid']
        if valid and initial:
            measurement['baseline'] = dict(_ident(initial), draft_version=initial['draft_version'])
        measurements.append(measurement)
    # A removed block must not leave its old draft looking like a naked Pass.
    mapped_keys = {step_key(item) for item in measurements}
    for key, draft in drafts.items():
        if draft.get('measurement_id') and key not in mapped_keys:
            source = canonical.get(draft['measurement_id'].split(':', 1)[0], {})
            measurements.append(dict(_ident(draft), status='review', outcome='pending', summary='Check previous source',
                                     source_name=source.get('name', 'Previous version'), basis='',
                                     confirmed_by='', confirmed_at=''))
    return measurements, latest


def _retired_inputs(ws, store, plan, limits, reviews, mapped):
    # A pre-fix confirmation can carry the right completion ID but old inputs.
    # Fetch only its immutable payload, once per group of sources, never XLSX.
    if not limits:
        return set()
    candidates = {}
    for _, row, previous, block in mapped:
        if (block['metric'] != 'llcr' or row['excluded'] or not previous
                or previous['status'] != 'confirmed' or previous.get('source_fingerprint') != block.get('fingerprint')):
            continue
        key = step_key(previous)
        if key in limits and not retest_evidence.outdated(limits[key], previous):
            candidates[row['id']] = key
    if not candidates:
        return set()
    subset = {key: limits[key] for key in candidates.values()}
    prior = retest_evidence.measurement_history(ws, store, plan, subset, reviews)
    pending = {ident for ident, key in candidates.items() if key in prior}
    if pending:
        ids = {ident.split(':', 1)[0] for ident in pending}
        for source in store.sources(plan['project_id'], source_ids=ids):
            for block in source['blocks']:
                ident = source['id'] + ':' + block['block_id']
                if ident in pending and not llcr_retest.indistinguishable(
                        prior[candidates[ident]], llcr_retest.unified_inputs(block)):
                    pending.remove(ident)
    return pending


def _retired_cr_inputs(store, project, matrix, limits, reviews, mapped):
    candidates = {
        (source["id"], block["block_id"]): (row["id"], step_key(previous))
        for source, row, previous, block in mapped
        if (block["metric"] == "cr" and previous and previous["status"] == "confirmed"
            and step_key(previous) in limits and not retest_evidence.outdated(limits[step_key(previous)], previous))
    }
    if not candidates:
        return set()
    previous_inputs = cr_retest.prior_inputs(store, project, matrix, limits, reviews)
    if not previous_inputs:
        return set()
    retired = set()
    for source in store.sources(project, source_ids={source_id for source_id, _ in candidates}):
        for block in source["blocks"]:
            candidate = candidates.get((source["id"], block["block_id"]))
            if candidate is not None:
                row_id, key = candidate
                if cr_retest.raw_signature(block) in previous_inputs.get(key, ()):
                    retired.add(row_id)
    return retired
