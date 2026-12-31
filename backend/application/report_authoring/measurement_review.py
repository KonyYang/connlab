"""One read model over immutable source blocks, current plan and independent row revisions."""
from base64 import urlsafe_b64encode, urlsafe_b64decode
import hmac
import json
from secrets import token_bytes
from uuid import uuid4

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from backend.domain.results_worksheet import checked_leader
from . import cr_retest, llcr_retest, retest_evidence
from .retest_diagnostics import rejected_llcr
from .delivery_scope import STEP_KEYS, step_key
from .measurement_recheck import SourceChecks
from .force_evidence import check_components, join_force
from .measurement_sources import RECHECK_PROFILES, needs_expanded_scan, valid_profile, retain, source_index, source_options
from .measurement_targets import BLANK, EDIT, assess, bind, electrical_targets, settle
from .resistance_review import baseline_applies, check_baselines, coverage_warnings, require_initial
from .resistance_targets import dataset_steps
from .results_worksheet import worksheet_word
from .worksheet_drafts import WorksheetLocked, _digest

# Tokens cover only transient previews. Restarting the local server requires
# refreshing the review, never migrating a secret or discarding a signed row.
_SECRET = token_bytes(32)


def _seal(data):
    body = json.dumps(data, separators=(',', ':')).encode()
    return urlsafe_b64encode(hmac.digest(_SECRET, body, 'sha256') + body).decode()


def _open(token):
    try:
        raw = urlsafe_b64decode(token)
        if hmac.compare_digest(raw[:32], hmac.digest(_SECRET, raw[32:], 'sha256')):
            return json.loads(raw[32:])
    except ValueError:
        pass
    raise Conflict('Refresh the review before submitting these measurements.')


def _settings(row):
    return {k: row.get(k, BLANK[k]) for k in EDIT}


def _leader(ws):
    try:
        return checked_leader(ws.read_profile())
    except ValueError:
        return ''


def _assert_editable(ws, project):
    if reason := ws._protection(project):
        raise WorksheetLocked(reason)


def _latest(history):
    return {r['id']: r for command in history for r in command['rows']}


def _ident(target):
    return {k: target[k] for k in STEP_KEYS} if target else {}


def _applies(previous, row, target, dl):
    return (previous and previous.get('project_dl') == dl and previous['status'] == 'confirmed' and _settings(previous) == _settings(row)
            and previous.get('source_fingerprint') == row['source_fingerprint']
            and previous['word_basis'] == row['word_basis'] and previous['target_hash'] == _digest(target)
            and previous['draft_version'] == row['draft_version'] and previous['summary'] == row['summary']
            and previous['suggested'] == row['suggested'] and row['status'] in ('ready', 'fail'))


def _prior_versions(history, canonical):
    """Carry a signature only across consecutive identical blocks in the same file lineage."""
    prior, links = {}, {}
    for source in history:
        key = source.get('ref_id') or source['id']
        older = source.get('reindexed_from') or prior.get(source['origin'])
        if older and older != key and not canonical[older]['current'] and not source.get('ref_id'):
            previous = canonical[older]
            expanded = (source.get('reindexed_from') == older and needs_expanded_scan(previous)
                        and previous['sha256'] == source['sha256'])
            if valid_profile(source) and (previous['profile'] == source['profile'] or expanded
                                          or previous['profile'] in RECHECK_PROFILES):
                by_id = {b['block_id']: b for b in previous['blocks']}
                for block in source['blocks']:
                    part = block['block_id']
                    # Resistance gaps are captured on each affected block. An
                    # unrelated Group's missing stage must not revoke this one.
                    if block['metric'] not in ('llcr', 'cr', 'force'):
                        warnings = previous['warnings'] + source['warnings']
                        if expanded:
                            warnings = [w for w in warnings if not w.endswith('No supported IR/DWV block found.')]
                        if warnings:
                            continue
                    # v1 shared header cells can differ. SourceChecks verifies both
                    # old and new fingerprints before accepting such a link.
                    bridge = (previous['profile'] == 'worksheet.resistance.v1'
                              and source['profile'] not in RECHECK_PROFILES and part in by_id)
                    if bridge or by_id.get(part) == block:
                        links[key + ':' + part] = older + ':' + part
            if expanded:
                prior = {k: key if v == older else v for k, v in prior.items()}
        prior[source['origin']] = key
    return links


class Review:
    def __init__(self, ws, store, project, matrix, *, signing=False):
        self.ws, self.store, self.project, self.matrix = ws, store, project, matrix
        self.plan = ws._plan(project, matrix)
        self.dl = ws.authoring.project_context(project, require_matching_ltr=True)['dl_number']
        self.leader = _leader(ws)
        self.targets = electrical_targets(ws.matrices.get_active_by_project(project), self.plan, ws.read_points)
        self.word = worksheet_word(ws.authoring, ws.reader, project, matrix,
                                   confirming=signing, include_context=True)
        self.sources = store.sources(project)
        _, self.canonical = source_index(self.sources)
        self.links = _prior_versions(self.sources, self.canonical)
        join_force(self.canonical, self.targets)
        self.history = store.reviews(project, matrix)
        self.latest = _latest(self.history)
        self.drafts = {step_key(d): d for d in ws.store.rows(project, matrix)}
        self.word_diff = None
        if any(r.get('word_basis') != self.word['basis'] and r.get('target_id') for r in self.latest.values()):
            from .worksheet_adoption import measurement_comparison
            self.word_diff = measurement_comparison(ws, self.plan, self.word['basis'])
            if self.word_diff:
                self.drafts = {k: self.word_diff.check(d) if d.get('measurement_id') else d
                               for k, d in self.drafts.items()}
        self.linked = ws.store.associated_steps(project, matrix)
        if any(b['metric'] == 'llcr' for s in self.sources for b in s['blocks']):
            self.linked = self.linked | dataset_steps(ws, project, matrix, self.targets)
        self.limits = retest_evidence.boundaries(ws.store, project, matrix)
        self.prior_inputs = retest_evidence.measurement_history(
            ws, store, self.plan, self.limits, self.history, self.sources)
        self.prior_cr_inputs = cr_retest.prior_inputs(store, project, matrix, self.limits, self.history, self.sources)
        self.inputs = {}
        self.common = _digest([ws._review_token(self.plan, self.limits), self.dl, self.targets, self.word['basis'], self.leader])
        self.checks = SourceChecks(ws, project, self.dl, self.canonical)

    def previous(self, key):
        old = self.checks.previous(key, self.latest, self.links)
        if (old and self.word_diff and old.get('target_id') and old['word_basis'] != self.word['basis']
                and all(k in old for k in STEP_KEYS)):
            from .resistance_review import report_reference
            reference = report_reference(old)
            if ((reference and self.word_diff.adopted_measurement(old, reference))
                    or self.word_diff.unchanged(old, old['word_basis'])):
                return dict(old, word_basis=self.word['basis'])
        return old

    def _retest(self, row, block, source, previous):
        step = step_key(row)
        limit = self.limits.get(step)
        if not limit:
            return
        if block['metric'] == 'llcr' and step in self.prior_inputs:
            # Re-evaluate even a signed row with the current completion ID.
            # Cache only the input, since edits can change the assigned step.
            if row['id'] not in self.inputs:
                self.inputs[row['id']] = llcr_retest.unified_inputs(block)
            reason = llcr_retest.reuse_reason(self.prior_inputs[step], self.inputs[row['id']])
            if reason:
                row['issues'].append(retest_evidence.LLCR_ASSIGNED if reason == 'assigned'
                                     else retest_evidence.LLCR_REVIEW)
                row.update(retest=True, suggested='pending')
                return
        if block['metric'] == 'cr' and step in self.prior_cr_inputs:
            if cr_retest.raw_signature(block) in self.prior_cr_inputs[step]:
                row['issues'].append('The measured CR voltage and current repeat the prior round or a source saved before the retest request. Check the retest source.')
                row.update(retest=True, suggested='pending')
                return
        if retest_evidence.outdated(limit, previous) or previous['status'] != 'confirmed':
            row['retest'] = True
            if retest_evidence.old_readings(limit, source['sha256'], row['source_fingerprint']):
                row['issues'].append(retest_evidence.OLD_SOURCE)
                row['suggested'] = 'pending'
            else:
                row['notes'].append('Retest completed. Check these readings and record why they apply.')

    def compute(self, edits):
        rows = []
        for source in self.canonical.values():
            if not source['current']:
                continue
            for block in source['blocks']:
                key = source['id'] + ':' + block['block_id']
                old = self.previous(key)
                fingerprint = block.get('fingerprint') or _digest(block)
                if old and block['metric'] == 'force' and old.get('source_fingerprint') != fingerprint:
                    old = None
                if old and old['target_id'] and not old['excluded']:
                    current = self.drafts.get(step_key(old))
                    if (old.get('project_dl') != self.dl or old['word_basis'] != self.word['basis'] or
                            old['draft_version'] != (current['version'] if current else 0)):
                        old = dict(old, **{k: v for k, v in BLANK.items() if k != 'target_id'})
                if (old and old.get('target_id') and not old['excluded']
                        and retest_evidence.outdated(self.limits.get(step_key(old)), old)):
                    old = dict(old, reason='')
                row = bind(source, block, self.targets, old, edits)
                target = self.targets.get(row['target_id'])
                if row['target_id'] and row['target_id'] not in row['choices']:
                    raise ValueError('Choose a compatible step in this Matrix.')
                row['source_fingerprint'] = fingerprint
                problem = check_components(self.checks, source, block, fingerprint)
                if problem:
                    row['issues'].append(problem)
                draft = self.drafts.get(step_key(target)) if target else None
                owned = (target and block['metric'] in {'llcr', 'cr'} and self.word_diff
                         and self.word_diff.owns_measurement(target))
                assess(row, block, source, target, self.plan, self.word, draft, self.linked, self.dl,
                       owns_previous_measurement=bool(owned))
                if problem:
                    row['suggested'] = 'pending'
                row.update(_ident(target))
                if target:
                    self._retest(row, block, source, old)
                rows.append(row)
        settle(rows)
        for row in rows:
            old = self.previous(row['id'])
            target = self.targets.get(row['target_id'])
            row['version'] = self.latest.get(row['id'], {}).get('version', 0)
            if row.get('baseline_id') and not baseline_applies(self.previous(row['baseline_id']), old):
                continue
            if target and retest_evidence.outdated(self.limits.get(step_key(target)), old):
                continue
            if _applies(old, row, target, self.dl):
                row.update(status='confirmed', confirmed_by=old['confirmed_by'], confirmed_at=old['confirmed_at'],
                           can_exclude=False, can_verify=False, can_declare=False, carried_from=old['id'])
                if old['id'] != row['id']:
                    row['notes'].append('Unchanged measurements. Original confirmation retained.')
        indexed = {r['id']: r for r in rows}
        check_baselines(indexed)
        return indexed

    def view(self, rows=None, *, warnings=(), skipped=(), saved=0):
        if rows is None:
            rows = self.compute({})
        info = [{k: s[k] for k in ('id','name','sha256','version','current','aliases','warnings')}
                for s in self.canonical.values()]
        stamps = {k: _digest(r) for k, r in rows.items()}
        # An auxiliary file can change without changing the primary row ID
        # or writing a review. Bind preview edits to the evidence the user saw.
        force = {k: row['source_fingerprint'] for k, row in rows.items() if row['metric'] == 'force'}
        token = _seal([self.common, stamps, len(self.history), force])
        warnings = list(warnings) + [s['name'] + ' · ' + m for s in info if s['current']
                                     for m in s['warnings']]
        warnings.extend(coverage_warnings(rows, self.targets))
        available = source_options(self.ws.authoring.repository.get(self.project))
        return dict(project_id=self.project, matrix_id=self.matrix, token=token, leader=self.leader, sources=info,
                    available=available, targets=list(self.targets.values()), rows=list(rows.values()),
                    warnings=list(warnings), skipped=list(skipped), saved=saved)


def import_files(ws, store, read_tables, project, matrix, request_id, files, selection):
    ws._plan(project, matrix)
    _assert_editable(ws, project)
    dl = ws.authoring.project_context(project, require_matching_ltr=True)['dl_number']
    warnings = retain(store, ws.authoring, read_tables, project, dl, files, selection, request_id)
    return Review(ws, store, project, matrix).view(warnings=warnings)


def readings(ws, store, project, matrix, key):
    plan = ws._plan(project, matrix)
    _, canonical = source_index(store.sources(project))
    if any(b['metric'] == 'force' for s in canonical.values() for b in s['blocks']):
        targets = electrical_targets(ws.matrices.get_active_by_project(project), plan, ws.read_points)
        join_force(canonical, targets)
    for source in canonical.values():
        for block in source['blocks']:
            if source['id'] + ':' + block['block_id'] == key:
                dl = fingerprint = None
                if source['profile'] in RECHECK_PROFILES:
                    dl = ws.authoring.project_context(project, require_matching_ltr=True)['dl_number']
                    fingerprint = _digest(block)
                checks = SourceChecks(ws, project, dl, canonical)
                if issue := check_components(checks, source, block, fingerprint):
                    raise Conflict(issue)
                if block['metric'] == 'force':
                    return dict(records=block['records'], source_fingerprint=block.get('fingerprint') or _digest(block))
                return {'records':block['records']}
    raise ValueError('This source block is unavailable.')

def _save_row(ctx, row, signing, now):
    target = ctx.targets.get(row['target_id'])
    record = dict(row, project_dl=ctx.dl, version=row['version'] + 1, target_hash=_digest(target),
                  source_sha256=ctx.canonical[row['source_id']]['sha256'])
    if target and (limit := ctx.limits.get(step_key(target))):
        record['retest_completion'] = limit['completion']
    draft_change = None
    if signing:
        record.update(status='confirmed', confirmed_at=now, confirmed_by=ctx.leader)
        if stamp := ctx.word.get('measurement_grid'):
            record['measurement_grid'] = stamp
        draft = ctx.drafts.get(step_key(target))
        # Even an intentionally cleared manual draft is the engineer's property.
        if not (row.get('word_result') or row.get('word_comment')) and (not draft or draft.get('measurement_id')):
            draft = dict(_ident(target), version=row['draft_version'] + 1, basis=row['word_basis'],
                         result=row['summary'], comment=row['suggested'].title(), observation='',
                         base_result='', base_comment='', decision=None, measurement_id=row['id'])
            if stamp:
                draft['measurement_grid'] = stamp
            draft_change = (draft, str(uuid4()), _digest(draft))
            record['draft_version'] = draft['version']
    else:
        record['status'] = 'review'
    return record, draft_change


def _decide(ctx, rows, edits, selected, stamps, now):
    skipped, accepted, changes = [], [], []
    for key, row in rows.items():
        if key not in edits and key not in selected:
            continue
        old = ctx.previous(key)
        if row['status'] == 'confirmed':
            if key in selected:
                skipped.append(key + ' · Already confirmed.')
            continue
        if _digest(row) != stamps.get(key):
            skipped.append(key + ' · Changed during review. Refresh this step.')
            continue
        signing = key in selected
        if signing:
            # A concurrent re-sign can leave identical ΔR readings but a
            # different initial approval. A preview cannot adopt it silently.
            base = row.get('baseline_id')
            if base and rows[base]['status'] == 'confirmed' and _digest(rows[base]) != stamps.get(base):
                skipped.append(key + ' · Initial confirmation changed. Check the reference again.')
                continue
            if row['status'] not in ('ready', 'fail'):
                skipped.append(key + ' · Resolve the measurement issues first.')
                continue
            if row['retest'] and (len(selected) != 1 or not row['reason']):
                skipped.append(key + ' · Review the retest separately and record its basis.')
                continue
            if row['status'] == 'fail' and (len(selected) != 1 or not row['reason']):
                raise ValueError('Review the failed test individually and record the reason.')
        elif old and _settings(old) == _settings(row):
            continue
        if row['excluded'] and not row['reason']:
            raise ValueError('Record why this measurement is excluded.')
        record, change = _save_row(ctx, row, signing, now)
        accepted.append(record)
        if change:
            changes.append(change)
    require_initial(rows, accepted, changes, skipped, ctx.previous)
    return skipped, accepted, changes


def submit(ws, store, project, action, command):
    matrix, request = command['matrix_id'], command['request_id']
    signing = action == 'confirm'
    digest = _digest([action, command])
    if action != 'preview':
        if prior := store.receipt(project, request):
            if prior['digest'] != digest:
                raise Conflict('This request already has a different receipt. Refresh the review.')
            return Review(ws, store, project, matrix).view(saved=prior['saved'], skipped=prior['skipped'])
        _assert_editable(ws, project)
    ctx = Review(ws, store, project, matrix, signing=signing)
    common, stamps, revision, force = _open(command['token'])
    if ctx.common != common or ctx.leader != command['leader']:
        raise Conflict('Project, Matrix, Word or Project Leader changed. Review again.')
    edits = {r['id']: _settings(r) for r in command['rows']}
    selected = set(command['selected'])
    if (len(edits) != len(command['rows']) or len(selected) != len(command['selected'])
            or signing != bool(selected) or not (set(edits) | selected) <= stamps.keys()):
        raise ValueError('Choose distinct measurements from the current review.')
    if signing:
        ws._leader(command['leader'])
    base = ctx.compute({})
    missing = (edits.keys() | selected) - base.keys()
    if action == 'preview' and any(
            key in force and force[key] != base[key]['source_fingerprint'] for key in edits.keys() - missing):
        raise Conflict('The mechanical evidence changed. Reload before editing the measurements.')
    if action == 'preview' and missing:
        raise Conflict('A source changed. Reopen this review before editing.')
    for key, edit in edits.items():
        if key not in missing and base[key]['status'] == 'confirmed' and edit != _settings(base[key]):
            raise Conflict('A confirmed measurement changed. Review its source before remapping.')
    if action == 'preview':
        if revision != len(ctx.history):
            raise Conflict('The saved review changed. Reopen it before editing.')
        return ctx.view(ctx.compute(edits))
    rows = ctx.compute(edits)
    now = ws.authoring._now()
    skipped, records, changes = _decide(ctx, rows, edits, selected, stamps, now)
    issues = {issue for k in selected & rows.keys() for issue in rows[k]['issues']}
    if issues.intersection((retest_evidence.LLCR_REVIEW, retest_evidence.LLCR_ASSIGNED)):
        rejected_llcr('llcr_measurement_confirmation', assigned=retest_evidence.LLCR_ASSIGNED in issues)
    skipped.extend(key + ' · Source replaced. Review the new measurements.' for key in sorted(missing))
    # Never let an unsaved or stale exclusion release a competing claim.
    committed = ctx.compute({r['id']: _settings(r) for r in records})
    if any(_digest(committed[r['id']]) != stamps[r['id']] for r in records):
        raise Conflict('A dependent source or mapping changed. Recheck competing measurements.')
    saved = sum(r['status']=='confirmed' for r in records) if signing else len(records)
    if records or skipped:
        receipt = dict(request_id=request, digest=digest, action=action, saved_at=now, rows=records,
                       saved=saved, skipped=skipped)
        store.append_review(project, matrix, receipt, expected_revision=len(ctx.history))
        if changes:
            ws.store.append_many(project, matrix, changes, now)
        _assert_editable(ws, project)
        if signing:
            ws._leader(ctx.leader)
            authority = ws.authoring.project_context(project, require_matching_ltr=True)
            if authority['dl_number'] != ctx.dl or authority['matrix_id'] != matrix:
                raise Conflict('Project identity changed during confirmation.')
        ctx.history.append(receipt)
        ctx.latest.update({r['id']: r for r in records})
        ctx.drafts.update({step_key(d):d for d, _, _ in changes})
    return ctx.view(saved=saved, skipped=skipped)
