"""Project the current confirmed scope without rewriting historical attestations."""

from collections import defaultdict
from dataclasses import asdict
from hashlib import sha256
import json
import logging

from backend.application.matrix_step_cell_projection import confirmed_cell_values
from backend.modules.test_plan.matrix_step_sequence_validation import parse_step_tokens
from backend.application.report_authoring.results_worksheet import plan_for_snapshot
from backend.application.report_authoring.step_execution import execution_snapshot
from backend.application.report_authoring.delivery_scope import step_key
from backend.domain.group_progress import FINISHED_OUTCOMES, group_progress, project_progress, step_progress
from backend.domain.step_execution import validate_history

logger = logging.getLogger(__name__)


_UNSET = object()


def _latest_record(records, snapshot, group, *, current):
    if current:
        # A later revocation must win even if an older draft lineage is reused.
        return next((r for r in records if r.group_key == group.group_key), None)
    record = next((r for r in records if r.group_lineage == group_lineage(snapshot, group)), None)
    return record or next((r for r in records if r.group_key == group.group_key), None)


def group_lineage(snapshot, group):
    source = group.source_group_snapshot_id
    if source and sum(item.source_group_snapshot_id == source for item in snapshot.groups) == 1:
        return source
    return group.draft_group_id


def group_signature(snapshot, group, *, current=False):
    def row_key(row):
        return row.confirmed_row_id if current else row.source_row_snapshot_id or row.draft_row_id

    rows = {row.confirmed_row_id: row for row in snapshot.rows}
    rows_by_draft = {row.draft_row_id: row for row in snapshot.rows}
    content = []
    for cell in snapshot.cells:
        if cell.confirmed_group_id != group.confirmed_group_id:
            continue
        row = rows[cell.confirmed_row_id]
        content.append({"row": [row_key(row), row.test_item, row.source_section, row.method,
                                 row.condition, row.requirement, row.day_expression],
                        "value": cell.cell_value})
    overrides = [{"row": row_key(rows[item.confirmed_row_id]), "sequence": item.step_sequence,
                  "suffix": item.step_suffix_note, "description": item.description,
                  "requirement": item.requirement} for item in snapshot.step_text_overrides
                 if item.confirmed_group_id == group.confirmed_group_id]
    quantities = []
    for item in snapshot.step_quantities:
        if item.confirmed_group_id == group.confirmed_group_id:
            value = asdict(item)
            for key in ("step_id", "execution_scope_id", "confirmed_step_quantity_id", "confirmed_matrix_id", "confirmed_group_id",
                        "confirmed_row_id", "draft_group_id", "draft_row_id", "confirmed_at", "source"):
                value.pop(key, None)
            value["row_lineage"] = row_key(rows[item.confirmed_row_id])
            quantities.append(value)
    durations = []
    for item in snapshot.duration_authorities:
        if item.confirmed_group_id == group.confirmed_group_id:
            value = asdict(item)
            for key in ("confirmed_duration_authority_id", "confirmed_matrix_id", "confirmed_group_id",
                        "confirmed_row_id", "created_at", "updated_at"):
                value.pop(key, None)
            durations.append(value)
    point_overrides = []
    for item in snapshot.version.point_overrides:
        if item.draft_group_id != group.draft_group_id:
            continue
        value = asdict(item)
        value.pop("draft_group_id", None)
        row = rows_by_draft.get(value.pop("draft_row_id"))
        value["row_lineage"] = row_key(row) if row else None
        point_overrides.append(value)
    body = {"lineage": group.confirmed_group_id if current else group_lineage(snapshot, group),
            "samples": [group.sample_quantity_expression, group.sample_note],
            "cells": sorted(content, key=lambda item: json.dumps(item, sort_keys=True)),
            "overrides": sorted(overrides, key=lambda item: json.dumps(item, sort_keys=True)),
            "quantities": sorted(quantities, key=lambda item: json.dumps(item, sort_keys=True, default=str)),
            "durations": sorted(durations, key=lambda item: json.dumps(item, sort_keys=True, default=str)),
            "point_profile": asdict(snapshot.version.point_profile) if snapshot.version.point_profile else None,
            "point_overrides": sorted(point_overrides, key=lambda item: json.dumps(item, sort_keys=True, default=str))}
    return sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


def current_group_records_match(previous, updated, records):
    """Keep notes on their group. Only a live attestation protects its tested scope."""
    before = {group.group_key: group for group in previous.groups}
    after = {group.group_key: group for group in updated.groups}
    latest = {}
    for record in records:  # GroupCompletionRepository returns newest first.
        latest.setdefault(record.group_key, record)
    for key, record in latest.items():
        if not record.completed and not (record.description or '').strip():
            continue
        if key not in before or key not in after or before[key].confirmed_group_id != after[key].confirmed_group_id:
            return False
        if record.completed and (group_signature(previous, before[key], current=True)
                                 != group_signature(updated, after[key], current=True)):
            return False
    return True


def _historical_basis(snapshot, group, record, history, prior_conflicts, current):
    """Notes retain the original attestation's revision. Verify every link from that point."""
    if not record or not record.completed:
        return False, False
    lineage = group_lineage(snapshot, group)
    if not record.completed_at:
        return False, False
    if current:
        return (record.matrix_revision <= snapshot.version.confirmed_revision
                and record.signature == group_signature(snapshot, group, current=True)), False
    # Manual groups get a fresh physical draft key on publication. A group-only
    # attestation still covers an exact, complete set of continuing steps.
    if snapshot.version.confirmed_revision > record.matrix_revision:
        retained = _retained_group_fact(snapshot, group, record, history, prior_conflicts)
        if retained is not None:
            return retained
    if record.group_lineage != lineage:
        return False, False
    revision = record.matrix_revision
    contrary = False
    for old in history:
        if old.version.confirmed_revision < record.matrix_revision:
            continue
        matches = [item for item in old.groups if group_lineage(old, item) == lineage]
        if (old.version.confirmed_revision != revision or len(matches) != 1
                or group_signature(old, matches[0]) != record.signature):
            return False, False
        revision += 1
        # An explicit cancellation contradicts a group-only completion unless undone.
        contrary |= matches[0].confirmed_group_id in prior_conflicts
    return revision == snapshot.version.confirmed_revision + 1, contrary


def _retained_group_fact(snapshot, group, record, history, prior_conflicts):
    from .matrix_step_identity import binding
    target = [q for q in snapshot.step_quantities if q.confirmed_group_id == group.confirmed_group_id]
    if not target or not all(q.execution_scope_id for q in target):
        return None
    expected = {binding(q) for q in target}
    contrary = False
    original = False
    for plan in history:
        if plan.version.confirmed_revision < record.matrix_revision:
            continue
        by_group = defaultdict(set)
        for q in plan.step_quantities:
            by_group[q.confirmed_group_id].add(binding(q))
        matching = [g for g in plan.groups if by_group[g.confirmed_group_id] == expected]
        if len(matching) != 1:
            return False, False
        retained = matching[0]
        # Old packages can omit quantity rows. A subset of the original
        # group cannot carry an attestation for every test in that group.
        members = [(row, token.sequence) for (gid, row), value in confirmed_cell_values(plan).items()
                   if gid == retained.confirmed_group_id and value
                   for token in parse_step_tokens(value)[0]]
        covered = [(q.confirmed_row_id, q.step_sequence) for q in plan.step_quantities
                   if q.confirmed_group_id == retained.confirmed_group_id]
        if sorted(members) != sorted(covered) or len(members) != len(expected):
            return False, False
        if plan.version.confirmed_revision == record.matrix_revision:
            original = (group_lineage(plan, retained) == record.group_lineage
                        and group_signature(plan, retained) == record.signature)
        contrary |= retained.confirmed_group_id in prior_conflicts
    return original, contrary


def _group(snapshot, group, records, history, prior_conflicts, steps, reliable, *, current):
    record = _latest_record(records, snapshot, group, current=current)
    attested, contrary = _historical_basis(snapshot, group, record, history, prior_conflicts, current) if reliable else (False, False)
    stale = bool(record and record.completed and not attested)
    progress = group_progress(steps, attested=attested, prior_conflict=contrary, stale=stale, reliable=reliable)
    return dict(group_id=group.confirmed_group_id, group_key=group.group_key, group_label=group.group_label,
                completed_at=record.completed_at if record and record.completed else None,
                description=record.description if record else None, event_id=record.event_id if record else None,
                steps=steps, **progress)


def _uncertain_groups(snapshot):
    """The report projection omits unparseable tokens. Do not attest the remaining subset."""
    matrix = snapshot.version.confirmed_matrix_id
    rows = {r.confirmed_row_id for r in snapshot.rows}
    groups = {g.confirmed_group_id for g in snapshot.groups}
    if (len(rows) != len(snapshot.rows) or len(groups) != len(snapshot.groups)
            or any(x.confirmed_matrix_id != matrix for x in (*snapshot.rows, *snapshot.groups))):
        return groups
    uncertain, seen = set(), set()
    for cell in snapshot.cells:
        key = cell.confirmed_group_id, cell.confirmed_row_id
        if cell.confirmed_matrix_id != matrix or key[0] not in groups:
            return groups
        if key[1] not in rows or key in seen:
            uncertain.add(key[0])
        seen.add(key)
    for (group, _), value in confirmed_cell_values(snapshot).items():
        if value and value.strip() and parse_step_tokens(value)[1]:
            uncertain.add(group)
    return uncertain


def _project(snapshot, history, records, facts, detailed, *, registry=False, worksheet=None):
    version = snapshot.version
    matrix = version.confirmed_matrix_id
    histories = facts['histories']
    events = histories.get(matrix, [])
    grouped = defaultdict(list)
    uncertain = _uncertain_groups(snapshot)
    reliable = True
    word_unverified = False
    try:
        if facts.get('inconsistent'):
            raise ValueError('The saved progress identity is inconsistent.')
        from backend.application.report_authoring.status_evidence import checked_exclusions, has_exclusion_candidates
        # The registry defers Word verification, except when the denominator
        # could change. Unpublished draft signatures also need the complete plan.
        execution_only = (registry and (not facts['drafts'] or facts['has_word'])
                          and not any(d.get('current_execution') for d in facts['drafts'])
                          and not has_exclusion_candidates(facts['drafts'], facts['professional']))
        plan = plan_for_snapshot(snapshot, execution_only=execution_only)
        prior_conflicts = {
            key[0] for mid, entries in histories.items() if mid != matrix
            for key, state in validate_history(entries, initial=facts.get('initial', {}).get(mid)).items()
            if state == 'not_tested'
        }
        from .report_authoring.detail_references import has_references, refresh_references
        if has_references(facts['drafts']) and (detailed or worksheet):
            refresh_references(detailed[0] if detailed else worksheet(), version.project_id, facts['drafts'])
        evidence, word_unverified = _evidence(plan, facts, detailed)
        if (detailed or worksheet) and any(d.get('execution_details') for d in facts['drafts']):
            from .report_authoring.resistance_targets import retained_dataset_steps
            claims = retained_dataset_steps(detailed[0] if detailed else worksheet(), plan)
            for draft in facts['drafts']:
                if draft.get('execution_details') and step_key(draft) in claims:
                    fact = evidence[step_key(draft)]
                    fact.update(linked=True, review_required=True)
                    fact['reasons'].append('Review this step with its existing LLCR dataset.')
        if not detailed and worksheet:
            active = checked_exclusions(worksheet, plan, facts['drafts'], facts['linked'], facts['professional'])
        else:
            active = {key for key, row in evidence.items() if row['not_applicable']}
        notes = {g.confirmed_group_id: g.sample_note for g in snapshot.groups}
        execution = execution_snapshot(plan, events, notes, active, facts['exclusions'], facts['professional'],
                                       initial=facts.get('initial', {}).get(matrix), drafts=facts['drafts'])
    except ValueError:
        logger.warning('Cannot match execution history to the confirmed Matrix for %s', version.project_id,
                       exc_info=True)
        reliable = False
    if reliable:
        # Undo can restore Unknown. Only joint confirmations depend on
        # positive execution evidence, unlike standalone engineering reviews.
        joint = {step_key(d) for d in facts['drafts'] if d.get('tested_confirmation')}
        # A pre-switch group with only historical Tested events has no Done records.
        current_groups = {d['group_id'] for d in facts['drafts'] if d.get('current_execution')}
        for row in execution['rows']:
            identity = step_key(row)
            result = evidence[identity]
            item = dict(row, evidence_review_required=result['review_required'], **result)
            if row['restriction'] in ('incomplete', 'conflict'):
                item.update(review_required=True, verified_pass=False, reasons=[row['blocked'], *item['reasons']])
            cleared = row['state'] == 'not_tested'
            if item['verified_pass'] and (cleared or (identity in joint and not row['effective_tested'])):
                reason = ('Check the previous Pass against the Not tested record.' if cleared
                          else 'Check Tested before using the previous joint confirmation.')
                item.update(verified_pass=False, review_required=True, evidence_review_required=True,
                            reasons=[reason, *item['reasons']])
            if (facts.get('current_plan') or facts.get('internal_editor') or item.get('current_result')
                    or row['group_id'] in current_groups):
                _current_progress(item)
            grouped[row['group_id']].append(item)
    groups = []
    for group in snapshot.groups:
        unique = group.group_key and sum(g.group_key == group.group_key for g in snapshot.groups) == 1
        valid = reliable and bool(unique) and group.confirmed_group_id not in uncertain
        steps = grouped[group.confirmed_group_id]
        groups.append(_group(snapshot, group, records, history, prior_conflicts if valid else set(), steps, valid,
                             current=facts.get('current_plan', False)))
    from .group_management import project_management
    management = project_management(snapshot, history, groups, facts.get('management', []))
    if facts.get('management_error'):
        management['management_review'] = True
    result = project_progress(groups)
    result.update(management)
    if registry:
        result['summary']['management_review'] = management['management_review']
        # Only current N/A candidates warrant source checks in the registry.
        result['summary']['evidence_pending'] = bool(facts['has_sources'] or facts['linked'] or
                                                     facts['has_word'] or uncertain or not reliable)
        groups = [{k: g[k] for k in ('group_label', 'completed', 'needs_review', 'status', 'historical')}
                  for g in groups]
    return dict(project_id=version.project_id, confirmed_matrix_id=matrix,
                revision=execution['revision'] if reliable else len(events),
                word_unverified=word_unverified,
                estimated_completion_date=version.estimated_completion_date, groups=groups, **result)


def _current_progress(item):
    """Use current authored cells for progress only. No release or engineering signature is created."""
    if summary := item.get('detail_summary'):
        from .report_authoring.detail_outcomes import detail_complete, parent_outcome
        blocked = bool(item['restriction'] or item['review_required'] or item['linked'])
        outcome = 'review' if blocked else parent_outcome(summary)
        if blocked:
            item.pop('missing_records', None)
        item.update(outcome=outcome, finished=not blocked and detail_complete(summary),
                    verified_pass=outcome in ('pass', 'acceptable') and not item.get('requires_original'),
                    verified_fail=bool(item.get('verified_fail') or summary['failed']),
                    pending=outcome == 'pending', review_required=outcome == 'review')
        return
    ordinary = item.pop('current_result', False)
    if ordinary and item['reported_fail'] and not item['effective_tested']:
        item['review_required'] = True
        item['reasons'].append('Check the reported failure and mark Done when the observation is complete.')
    if (item['effective_tested'] and not item['has_entry'] and not item['linked']
            and not item['written'] and not item['review_required']):
        # The blank editor shows Pending. Never persist the prompt as a reading.
        item['pending'] = True
    if (not item['effective_tested'] or item['review_required'] or item['restriction']
            or item['linked'] or item.get('confirmation_issue')):
        item.pop('missing_records', None)
    # A checked manual transcription is the operator's conclusion, never a measurement attestation.
    current_reference = item.pop('current_reference', False)
    outcome = step_progress(item, ordinary=ordinary or current_reference or bool(item.get('missing_records')))
    reading_hint = item.pop('unverified_reading_hint', '')
    if outcome == 'review' and reading_hint and not item['reasons']:
        item['reasons'].append(reading_hint)
    if outcome == 'ongoing':
        item.update(verified_pass=False, reported_fail=False, review_required=False, evidence_review_required=False,
                    reasons=[], word_state=None, body_basis_review=False)
        item.pop('result_conflict', None)
    if ordinary and item['effective_tested'] and not item['review_required']:
        if outcome in ('pass', 'acceptable', 'fail') and not item.get('word_unverified'):
            item.update(verified_pass=outcome != 'fail', verified_fail=outcome == 'fail')
            if outcome == 'fail':
                item['reported_fail'] = False
        if outcome in FINISHED_OUTCOMES or outcome in ('pending', 'ongoing'):
            item['draft'] = False
    item.update(outcome=outcome, finished=outcome in FINISHED_OUTCOMES)


def _evidence(plan, facts, detailed):
    from backend.application.report_authoring.status_evidence import draft_evidence, step_evidence

    previous = facts.get('previous_failures', ())
    if detailed:
        worksheet, measurements = detailed
        return step_evidence(worksheet, measurements, plan, drafts=facts['drafts'], linked=facts['linked'],
                             previous_failures=previous, management_events=facts.get("management", []),
                             workspace_progress=True)
    return draft_evidence(plan, facts['drafts'], facts['linked'], has_word=facts['has_word'],
                          internal_editor=facts.get('internal_editor', False),
                          previous_failures=previous, management_events=facts.get("management", [])), False


class GroupCompletionService:
    def __init__(self, matrices, records, guard, clock, *, detailed=None, worksheet=None):
        self.matrices, self.records, self.guard, self.clock = matrices, records, guard, clock
        self.detailed = detailed
        self.worksheet = worksheet

    def inputs(self, snapshot):
        project_id = snapshot.version.project_id
        records = self.records.list_by_project(project_id)
        management = self.records.management([project_id]).get(project_id, [])
        need_history = any(r.completed for r in records) or any(
            e['matrix_id'] != snapshot.version.confirmed_matrix_id for e in management)
        matrix = snapshot.version.confirmed_matrix_id
        history = (self.matrices.list_by_project(project_id)
                   if need_history and not self.matrices.is_current_copy(matrix) else [snapshot])
        facts = self.records.progress_inputs({project_id: matrix}, [s.version.confirmed_matrix_id for s in history],
                                            detailed=bool(self.detailed))
        facts[project_id]['management'] = management
        return history, records, facts[project_id]

    def read(self, project_id):
        snapshot = self.matrices.get_active_by_project(project_id)
        if snapshot is None:
            return None
        result = _project(snapshot, *self.inputs(snapshot), self.detailed)
        if self.detailed:
            result['read_only'] = self.detailed[0]._protection(project_id) or None
        return result

    def read_many(self, project_ids):
        if not project_ids:
            return {}
        records = self.records.list_many(project_ids)
        attested = [key for key, events in records.items() if any(event.completed for event in events)]
        management = self.records.management(project_ids, registry=True)
        snapshots = self.matrices.progress_snapshots(project_ids, [*attested, *management])
        active = {}
        history = defaultdict(list)
        for snapshot in snapshots:
            project = snapshot.version.project_id
            history[project].append(snapshot)
            if snapshot.version.is_active_authority:
                active[project] = snapshot
        facts = self.records.progress_inputs(
            {key: value.version.confirmed_matrix_id for key, value in active.items()},
            [s.version.confirmed_matrix_id for s in snapshots], detailed=False)
        for key in active:
            stream = management.get(key, [])
            if stream is None:
                facts[key]['inconsistent'] = facts[key]['management_error'] = True
            else:
                facts[key]['management'] = stream
        return {key: _project(value, history[key], records.get(key, []), facts[key], None, registry=True,
                              worksheet=self.worksheet)
                for key, value in active.items()}

    def update(self, project_id, matrix_id, group_key, completed=None, *, description=_UNSET, expected_event_id=_UNSET):
        self.guard(project_id)
        if self.detailed and (reason := self.detailed[0]._protection(project_id)):
            raise ValueError(reason)
        if completed is None and description is _UNSET:
            raise ValueError("Provide completion or a description to save.")
        if description is not _UNSET and description is not None and (not isinstance(description, str) or len(description) > 2000):
            raise ValueError("Description must contain at most 2000 characters.")
        snapshot = self.matrices.get_active_by_project(project_id)
        if snapshot is None or snapshot.version.confirmed_matrix_id != matrix_id:
            raise ValueError("Matrix changed. Reload before updating group completion.")
        matches = [group for group in snapshot.groups if group.group_key == group_key]
        if len(matches) != 1:
            raise LookupError("Confirmed Matrix group was not found.")
        group = matches[0]
        current = self.matrices.is_current_copy(matrix_id)
        record = _latest_record(self.records.list_by_project(project_id), snapshot, group, current=current)
        if expected_event_id is not _UNSET and expected_event_id != (record.event_id if record else None):
            raise ValueError('Group note changed in another window. Reload and compare your changes.')
        saved_description = (record.description if record else None) if description is _UNSET else description
        if completed is None and record is not None:
            # A note must never re-attest changed/uncertain Matrix content or reset
            # the history window that detects changes followed by reversions.
            self.records.save(project_id, record.group_lineage, record.group_key, record.matrix_revision,
                              record.signature, record.completed, record.completed_at, saved_description)
        else:
            signature = group_signature(snapshot, group, current=current)
            self.records.save(project_id, group_lineage(snapshot, group), group.group_key, snapshot.version.confirmed_revision, signature,
                              bool(completed), self.clock() if completed else None, saved_description)
        return self.read(project_id)


def navigation(result, versions, records, prior, events, *, current=False):
    """Share the execution projection without loading engineering evidence on Tested writes."""
    from .group_management import project_management
    from .report_authoring.worksheet_drafts import _digest

    snapshot = versions[-1]
    if snapshot.version.confirmed_matrix_id != result['matrix_id']:
        raise ValueError('Matrix changed. Refresh the worksheet.')
    uncertain = _uncertain_groups(snapshot)
    if not events and not any(record.completed for record in records):
        # A clean project only needs the Matrix identity check. There is no
        # historical or management state to project on each Tested click.
        for group in snapshot.groups:
            if not group.group_key or sum(g.group_key == group.group_key for g in snapshot.groups) != 1:
                uncertain.add(group.confirmed_group_id)
        for row in result['rows']:
            row['skip_next'] = row['group_id'] in uncertain
        return
    grouped = defaultdict(list)
    for row in result['rows']:
        grouped[row['group_id']].append(dict(row, verified_pass=False, verified_fail=False,
                                              reported_fail=False, review_required=False))
    groups = [_group(snapshot, g, records, versions, prior, grouped[g.confirmed_group_id],
                     g.confirmed_group_id not in uncertain and bool(g.group_key)
                     and sum(item.group_key == g.group_key for item in snapshot.groups) == 1, current=current)
              for g in snapshot.groups]
    project_management(snapshot, versions, groups, events)
    skip = set()
    pending = set()
    confirmation_issues = {}
    for group in groups:
        mgmt = group['management']
        key = group['group_id']
        pending.update((key, t['row_id'], t['step_token']) for t in mgmt['pending'])
        if mgmt['revision'] or mgmt['resolve_ids']:
            result['scopes'][key] = _digest([result['scopes'][key], [e['request_id'] for e in mgmt['history']], mgmt['resolve_ids']])
        if mgmt['mode']:
            confirmation_issues[key] = 'Check the group hold or stop in Test Status. Record earlier testing separately.'
        elif mgmt['review'] or mgmt['resolve_ids'] or group['status'] == 'check_matrix':
            confirmation_issues[key] = 'Check the group identity and unresolved history in Test Status.'
        if mgmt['mode'] or mgmt['historical_basis'] or mgmt['review'] or group['status'] == 'check_matrix':
            skip.add(key)
    for row in result['rows']:
        row['skip_next'] = row['group_id'] in skip or step_key(row) in pending
        if step_key(row) in pending:
            row['confirmation_issue'] = 'Retest required. Check the outstanding retest in Test Status.'
        elif row['group_id'] in confirmation_issues:
            row['confirmation_issue'] = confirmation_issues[row['group_id']]
