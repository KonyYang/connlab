"""Recoverable Chapter 6 edits share the report's protection and Matrix identity.

Only an explicit confirmation records an observation. It is not a file-backed
report result, an appendix instruction, a Word update or a completion event.
"""
from functools import cache
from hashlib import sha256
import json
import re

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from backend.domain.results_worksheet import authored_fields as authored_fields, checked_leader, validate_observation
from . import retest_evidence
from .delivery_scope import STEP_KEYS, step_key
from .results_worksheet import worksheet_plan, worksheet_word


class WorksheetLocked(ValueError):
    pass


_EDIT_FIELDS = (*STEP_KEYS, 'result', 'comment', 'observation', 'basis', 'base_result', 'base_comment')


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _values(request):
    values = {field: request[field] for field in _EDIT_FIELDS}
    mode = request.get('observation_mode')
    if mode:
        if mode == 'result' and request['observation'] != request['result']:
            raise ValueError('Update the linked observation or enter a separate observation.')
        values['observation_mode'] = mode
    return values


def _change_applicability(request, previous, values, step):
    from .current_results import na_placeholder, temperature_conflict
    # Applicability masks the result. It never replaces an observation or records a test.
    saved = dict(previous) if previous else dict(values, body_fields={})
    # Reopening a worksheet can advance the editor's internal baseline independently
    # of the saved cells. Keep the same baseline as an ordinary edit and its receipt.
    saved.update({key: values[key] for key in ('basis', 'base_result', 'base_comment')})
    excluded = bool(saved.get('excluded_from_execution'))
    reason = (request.get('exclusion_reason') or '').strip()
    if request['applicability'] == 'exclude':
        if not reason:
            raise ValueError('Enter a reason for N/A.')
        if excluded:
            raise Conflict('This step is already marked N/A. Reload the step.')
        saved.update(excluded_from_execution=True, exclusion_reason=reason)
    else:
        if not excluded:
            raise Conflict('This step is already applicable. Reload the step.')
        fields = saved['body_fields'] = dict(saved.get('body_fields', {}))
        if not saved.get('exclusion_reason') and na_placeholder(saved['result']):
            # Older exclusions could put the marker in Result.
            saved['result'] = ''
            fields.pop('result', None)
        if na_placeholder(saved['comment']):
            prior = saved.pop('na_previous_comment', None)
            saved['comment'] = prior or ''
            if prior is None:
                fields.pop('comment', None)
            else:
                fields['comment'] = 'set' if prior else 'clear'
            if saved.pop('na_previous_auto', False):
                saved['auto_comment'] = True
            if temperature_conflict(step, saved):
                saved['temperature_conflict'] = True
        saved.pop('excluded_from_execution')
        saved.pop('exclusion_reason', None)
    saved.update(current_execution=True, decision=None)
    return saved


def same_body_edit(previous, values):
    # An explicit save of the exact wording shown as a candidate still adopts text.
    candidate = previous and (previous.get('measurement_id') or (
        previous.get('suggestion_id') and 'body_fields' not in previous))
    return (previous and not candidate and previous.get('quick_fill') == values.get('quick_fill')
            and _values(previous) == _values(values))


def record_body(values, previous, *, comment_edited=False, result_selected=False):
    """Persist authorship separately from the decision. Missing keys are untouched."""
    edits = {}
    for field in ('result', 'comment'):
        value = values[field]
        # Writing the same value to the internal text must not erase its origin.
        maintained = values.get('current_execution') and (
            field in (previous or {}).get('body_fields', {})
            or field == 'result' and result_selected
            or field == 'comment' and (comment_edited or values.get('auto_comment')))
        if maintained or value != values['base_' + field]:
            edits[field] = 'set' if value else 'clear'
        elif previous and not value and (previous.get(field) or
                                         previous.get('body_fields', {}).get(field) == 'clear'):
            edits[field] = 'clear'
    values['body_fields'] = edits
    return values


def preserve_withdrawal(values, previous):
    # A subsequent text edit does not authorize group re-confirmation.
    if previous and previous.get('revocation'):
        values['revocation'] = previous['revocation']
    return values


def ordinary_history_keys(service, plan, drafts):
    """A legacy command needs the editor projection only before the first ordinary write."""
    protected, candidates = set(), set()
    for row in drafts:
        if not row:
            continue
        if row.get('historical_version'):
            protected.add(step_key(row))
        elif ((row.get('decision') or {}).get('outcome') in ('pass', 'fail')
              and not row.get('temperature_basis') and not row.get('measurement_id')):
            candidates.add(step_key(row))
    if candidates:
        from .internal_state import is_internal
        from .worksheet_adoption import worksheet_check
        state = service.authoring.repository.get(plan['project_id'])
        if state.outputs and is_internal(state):
            view = worksheet_check(service, service.authoring.measurement_store, plan['project_id'], plan['matrix_id'])
            protected.update(step_key(row) for row in view['drafts']['rows']
                             if row.get('historical_decision') and step_key(row) in candidates)
    return protected


def check_legacy_action(protected, key):
    if key in protected:
        raise Conflict('This step now uses ordinary results. Edit it directly in Chapter 6 to keep its history.')


def _normalized(text):
    return ' '.join(text.lower().split())


def _label(group):
    return re.sub(r'^(?:group\s+)?#?', '', _normalized(group['label']))


def _target(plan, request):
    groups = [g for g in plan['groups'] if g['id'] == request['group_id']]
    if len(groups) == 1:
        rows = [row for row in groups[0]['rows'] if row['token'] == request['step_token']]
        if len(rows) == 1 and rows[0]['row_id'] == request['row_id']:
            return groups[0], rows[0]
    raise Conflict('This step is missing or ambiguous. Reopen the exact step from Workbench.')


def _check_original(plan, group, row, word, request, *, normal=False, internal=False):
    label = 'current report' if internal else 'original Word'
    if not word['basis'] or word['basis'] != request['basis']:
        if internal:
            raise Conflict('Check this step in the current report before confirming.')
        raise Conflict('Word changed or could not be checked. Compare the original before confirming.')
    original = ['', '']
    if word['basis'] != 'none':
        # Match the same six-column row as the read-only comparison. A token
        # duplicated under another test must not disappear during filtering.
        from .worksheet_adoption import check_conditions
        check_conditions(word, group, row)
        group_label = _label(group)
        sources = [g for g in word['groups'] if _label(g) == group_label]
        if len(sources) != 1 or sum(_label(g) == group_label for g in plan['groups']) != 1:
            raise Conflict(f'The {label} group is missing or ambiguous. Review it in Report.')
        matches = [cells for cells in sources[0]['rows'] if cells[0].strip() == row['token']]
        if (len(matches) != 1 or len(matches[0]) != 6
                or _normalized(matches[0][1]) != _normalized(row['test'])
                or matches[0][2].strip() != row['requirement'].strip()):
            raise Conflict(f'The {label} step or requirement differs. Review it in Report.')
        if normal and matches[0][3] != row['description']:
            raise Conflict('Check the original Step Description separately.')
        original = matches[0][4:6]
    if [request['base_result'], request['base_comment']] != list(original):
        raise Conflict(f'The {label} values differ. Review Result and Comment before confirming.')


def _validate(request, row):
    if not row['qualitative'] or row.get('metrics'):
        raise ValueError('Use the specialist result workflow for this test or combined requirement.')
    validate_observation(request, row['requirement'], condition=row.get('condition', ''),
                         sample_note=row.get('sample_note', ''), description=row.get('description', ''),
                         method=row.get('method', ''), environment=row.get('category') == 'Environment')


def reviewed_scope(row):
    return {key: row.get(key, '') for key in (
        'test', 'method', 'description', 'category', 'phase', 'samples', 'sample_note', 'condition', 'requirement',
    )}


def current_decision(draft, row, linked, *, temperature_checked=False):
    # Recheck old decisions on read. Never rewrite the saved row or its audit history.
    if draft['decision']:
        if draft.get('temperature_basis'):
            # A retained professional source must be revalidated by the owning service.
            if not temperature_checked or not draft.get('reviewed_scope'):
                return dict(draft, decision=None)
        elif step_key(draft) in linked:
            return dict(draft, decision=None)
        scope = draft.get('reviewed_scope')
        # Older batch receipts have fewer fields. Compare every fact they
        # did capture; a change to default prose alone is not a changed fact.
        # Earlier signatures captured the entire group note. An identical original
        # still requires the same row-level execution checks below.
        if scope and any(row.get(key, '') != value and
                         not (key == 'sample_note' and value == row.get('group_sample_note'))
                         for key, value in scope.items()):
            return dict(draft, decision=None)
        if draft.get('temperature_basis'):
            return draft
        if (scope and draft.get('batch_id') and not draft.get('continued_from') and not row.get('normal_result')
                and not draft.get('reviewed_individually') and draft['decision']['outcome'] == 'pass'):
            return dict(draft, decision=None)
        try:
            _validate({**draft, **draft['decision']}, row)
        except ValueError:
            return dict(draft, decision=None)
    return draft


_current_decision = current_decision


def draft_baseline(service, plan, *, confirming_internal=False):
    """Resolve unchanged content against a newer Word only on demand, once per request."""
    @cache
    def projected():
        from .worksheet_adoption import project_drafts
        drafts = service.recover(plan['project_id'], plan['matrix_id'])
        return {step_key(item): item for item in project_drafts(service, drafts, overview=True)['rows']}

    def original(previous, request):
        # A new Word fingerprint alone is neither an edit nor a new signature.
        # Ordinary typing and same-basis retries never trigger a document read.
        if (not previous or previous['version'] != request['expected_version']
                or previous['basis'] == request['basis']):
            return previous
        # Autosave may publish a typed Result just before an explicit click
        # accepts the proposed Comment. Verify the same physical draft and its
        # exact stored cells first. The confirmation still checks the proposal.
        proposal = (confirming_internal and not previous.get('decision') and previous['result'] == request['result']
                    and (previous['comment'] == request['comment']
                         or not previous['comment'] and request['comment'] == 'Pass'))
        same_input = all(previous.get(k) == request.get(k)
                         for k in ('result', 'comment', 'observation', 'observation_mode'))
        if not (proposal or same_input):
            return previous
        checked = projected().get(step_key(previous))
        if (not checked or checked['version'] != previous['version']
                or checked.get('word_state') == 'conflict'):
            return previous
        if same_input and _values(checked) == _values(request):
            return checked
        if (proposal and checked.get('body_written') and not checked.get('body_basis_review')
                and all(checked[name] == previous[name] for name in ('result', 'comment'))
                and all(checked[name] == request[name] for name in ('basis', 'base_result', 'base_comment'))):
            return checked
        return previous

    return original


class WorksheetDrafts:
    def __init__(self, store, matrices, authoring, reader, read_profile=None, read_points=None,
                 *, measurement_tables=None):
        self.store, self.matrices, self.authoring, self.reader = store, matrices, authoring, reader
        self.read_profile = read_profile
        self.read_points = read_points
        self.measurement_tables = measurement_tables

    def _leader(self, expected):
        name = checked_leader(self.read_profile() if self.read_profile else None)
        if name != (expected or '').strip():
            raise Conflict('Project Leader changed. Review the current name before confirming.')
        return name

    def _review_token(self, plan, limits=None):
        # Independent worksheet writes also increment registry_revision, so it
        # cannot be used as the common baseline for a partially valid scope.
        if limits is None:
            limits = retest_evidence.boundaries(self.store, plan['project_id'], plan['matrix_id'])
        facts = [self.store.project_identity(plan['project_id']), plan]
        if limits:
            facts.append(sorted((key, limit['completion']) for key, limit in limits.items()))
        return _digest(facts)

    def merge_token(self, project_id, matrix_id, review_token):
        return _digest([review_token, self.store.merge_facts(project_id, matrix_id)])

    def editing_context(self, plan, result):
        from .quick_temperature import temperature_checks
        result['merge_token'] = self.merge_token(plan['project_id'], plan['matrix_id'], result['review_token'])
        if checks := list(temperature_checks(self, plan, result['rows'])):
            # A new linked reading leaves the ordinary observation review list,
            # but the operator must still review it individually after a retest.
            if 'retest_reviews' in result:
                completed = retest_evidence.boundaries(self.store, plan['project_id'], plan['matrix_id'])
                for check in checks:
                    if step_key(check) in completed:
                        check['after_retest'] = True
            result['temperature_checks'] = checks
        return result

    def check_merge(self, request, token):
        # The version still guards the actual text. A merge of disjoint edits
        # also needs the exact source, execution and retest context inspected.
        if request.get('merge_token') and (
                request['merge_token'] != token or request.get('quick_fill')):
            raise Conflict('Testing or evidence changed. Compare both inputs before saving.')

    def _plan(self, project_id, matrix_id):
        try:
            plan = worksheet_plan(self.matrices, project_id)
        except LookupError as exc:
            raise Conflict('No active Matrix. Reopen the step from Workbench.') from exc
        if not matrix_id or plan['matrix_id'] != matrix_id or plan['project_id'] != project_id:
            raise Conflict('The confirmed Matrix changed. Reopen the step from Workbench.')
        return plan

    def _protection(self, project_id):
        if not self.store.active_project(project_id):
            return 'Restore this project before editing test results.'
        if reason := self.authoring.live.protection(project_id):
            return reason
        if self.authoring.delivery.receipts.active(project_id) or self.store.delivery_unfinished(project_id):
            return 'Finish or recover the interrupted delivery before editing results.'
        return ''

    def recover(self, project_id, matrix_id):
        return self.recover_plan(self._plan(project_id, matrix_id))

    def recover_plan(self, plan):
        project_id, matrix_id = plan['project_id'], plan['matrix_id']
        reason = self._protection(project_id)
        linked = self.store.associated_steps(project_id, matrix_id)
        limits = retest_evidence.boundaries(self.store, project_id, matrix_id)
        from .worksheet_eligibility import SuggestionCheck
        suggestions = SuggestionCheck(self, plan, limits, linked=linked)
        rows = []
        for draft in self.store.rows(project_id, matrix_id):
            group, row = _target(plan, draft)
            if draft.get('execution_details'):
                from .detail_outcomes import recheck_details
                recheck_details(draft, row)
            from .quick_temperature import current_temperature
            checked = current_temperature(self, plan, group, row, draft)
            current = _current_decision(draft, row, linked, temperature_checked=checked)
            if draft.get('quick_fill') or draft.get('tested_confirmation') or draft.get('fill_scope'):
                if issue := suggestions.issue(draft):
                    current = dict(current, quick_issue=issue)
            rows.append(retest_evidence.observation(current, limits))
        from .detail_references import refresh_references
        refresh_references(self, project_id, rows)
        result = dict(project_id=project_id, matrix_id=matrix_id, editable=not reason, reason=reason, rows=rows,
                      current_execution=True, result_confirmation=True, review_token=self._review_token(plan, limits),
                      blocked=[dict(zip(STEP_KEYS, key)) for key in sorted(linked)])
        if limits:
            signed = {step_key(row) for row in rows if row.get('decision')}
            result['retest_reviews'] = [dict(zip(STEP_KEYS, key)) for key in sorted(limits.keys() - signed - linked)]
        return result

    def save(self, project_id, request, *, confirm=False):
        digest = _digest(request)
        original = request
        if not confirm and not request.get('merge_token') and not request.get('quick_fill'):
            from backend.application.matrix_step_identity import current_target
            request = current_target(self.matrices, project_id, request)
        saved = self._save_target(project_id, request, confirm, digest)
        if request.get('current_execution') and request is not original:
            return dict(saved, matrix_id=request['matrix_id'], retargeted_request_id=request['request_id'])
        return saved

    def _check_applicability(self, project_id, request, row, previous):
        from .step_execution import read_execution
        if (not request.get('current_execution') or request.get('merge_token')
                or request.get('quick_fill') or not row.get('current_applicability')):
            raise ValueError('Change applicability on an ordinary inspection or manual temperature step.')
        key, matrix_id = step_key(request), request['matrix_id']
        execution = read_execution(self, project_id, matrix_id, conservative_exclusions=True)
        fact = next(item for item in execution.current['rows'] if step_key(item) == key)
        if fact.get('confirmation_issue') and request['applicability'] == 'exclude':
            raise Conflict(fact['confirmation_issue'])
        protected = ('decision', 'measurement_id', 'temperature_basis', 'quick_fill')
        # A source linked after an ordinary exclusion must not strand the N/A marker.
        # Restoration removes only that marker, never a measurement or its review.
        restoring = (request['applicability'] == 'restore' and previous
                     and previous.get('current_execution') and previous.get('excluded_from_execution'))
        if ((key in execution.linked and not restoring)
                or key in retest_evidence.completed_steps(execution.management, matrix_id)
                or previous and any(previous.get(k) for k in protected)):
            raise Conflict('Check the linked measurement, confirmed result or retest before changing applicability.')

    def _save_target(self, project_id, request, confirm, digest):
        matrix_id = request['matrix_id']
        plan = self._plan(project_id, matrix_id)
        if reason := self._protection(project_id):
            raise WorksheetLocked(reason)
        group, row = _target(plan, request)
        key = step_key(request)
        values = _values(request)
        previous_id, previous_digest, previous = self.store.current(project_id, matrix_id, key)
        if previous and previous.get('execution_details'):
            raise Conflict('Edit the execution details for this step instead of the summary.')
        version = previous['version'] if previous else 0
        retry = previous_id == request['request_id']
        if retry and previous_digest != digest:
            raise Conflict('This request ID was already used. Reload the saved version.')
        if not retry and request['expected_version'] != version:
            raise Conflict('Another edit was saved first. Compare the saved version before retrying.')
        # An old client can omit current_execution even on its first edit.
        # Do not turn a projected ordinary observation back into an unlinked draft.
        current_edit = bool(request.get('current_execution')) and not confirm
        if not current_edit or request.get('quick_fill'):
            protected = ordinary_history_keys(self, plan, (previous,))
            if confirm or request.get('quick_fill'):
                if not retry:
                    check_legacy_action(protected, key)
            else:
                current_edit = key in protected

        if request.get('applicability'):
            if retry:
                return previous
            self._check_applicability(project_id, request, row, previous)
            saved = _change_applicability(request, previous, values, row)
            saved['version'] = version + 1
            self.store.append(project_id, matrix_id, saved, request['request_id'], digest, self.authoring._now())
            return saved
        if request.get('exclusion_reason') is not None:
            raise ValueError('Choose N/A before entering a reason.')
        if previous and previous.get('current_execution') and previous.get('excluded_from_execution'):
            raise Conflict('Restore applicability before editing this step.')
        limits = retest_evidence.boundaries(self.store, project_id, matrix_id)
        if not retry and request.get('merge_token'):
            if confirm:
                raise Conflict('Check the merged result before confirming it.')
            self.check_merge(request, self.merge_token(project_id, matrix_id, self._review_token(plan, limits)))
        if confirm:
            if key in limits and request.get('review_token') != self._review_token(plan, limits):
                raise Conflict('A retest was completed. Reload the step and verify the current observation.')
            _validate(request, row)
            word = worksheet_word(self.authoring, self.reader, project_id, matrix_id, confirming=True)
            _check_original(plan, group, row, word, request)
            linked = self.store.associated_steps(project_id, matrix_id)
            if key in linked:
                raise Conflict('An existing source is linked to this step. Review the evidence in Report.')
        # Keep retries and unchanged writes idempotent, including on a legacy row.
        if current_edit:
            from .current_results import apply_current_edit
            from .ordinary_history import ordinary_edit, remember_history, with_history
            from .result_templates import result_templates
            if previous and (previous.get('decision') or previous.get('historical_version')):
                previous = ordinary_edit(self, plan, previous)
                if retry:
                    return previous
                if ((values['base_result'], values['base_comment']) != (
                        previous['base_result'], previous['base_comment']) or values['basis'] != previous['basis']
                        and (values['basis'] != 'none' or previous.get('detail_origin'))):
                    raise Conflict('The original result changed. Reload and compare the saved observation.')
                values['basis'] = previous['basis']
                remember_history(values, previous)
            check_source = request.get('result_selected') or result_templates(row)
            linked = bool(check_source) and key in self.store.associated_steps(project_id, matrix_id)
            apply_current_edit(row, values, previous, request, linked=linked)
        else:
            previous = draft_baseline(self, plan)(previous, request)
        previous = retest_evidence.observation(previous, limits)
        if not retry and not confirm and (request.get('quick_fill') or (previous or {}).get('quick_fill')):
            from .worksheet_eligibility import SuggestionCheck
            SuggestionCheck(self, plan, limits).record_edit(values, request, previous)
        unchanged = same_body_edit(previous, values)
        if current_edit:
            record_body(values, previous, comment_edited=request.get('comment_edited'),
                        result_selected=request.get('result_selected'))
        if unchanged and current_edit:
            unchanged = all(previous.get(k) == values.get(k)
                            for k in ('auto_comment', 'customer_exemption', 'temperature_conflict',
                                      'current_execution', 'body_fields', 'historical_version'))
        if retry or unchanged:
            if not confirm:
                if previous['decision']:
                    return _current_decision(previous, row, self.store.associated_steps(project_id, matrix_id))
                return previous
            signed = previous['decision']
            if signed and previous.get('reviewed_scope'):
                # A fresh request or a renamed leader must not revive an invalid signature.
                if not _current_decision(previous, row, linked)['decision']:
                    raise ValueError('The reviewed scope changed. Check the samples and observation before confirming.')
            if (signed and signed['outcome'] == request['outcome']
                    and signed['confirmed_by'] == request['confirmed_by'].strip()):
                return previous

        # Any new draft supersedes the current decision, never its audit trail.
        now = self.authoring._now()
        decision = (dict(outcome=request['outcome'], confirmed_by=self._leader(request['confirmed_by']),
                         confirmed_at=now) if confirm else None)
        if not current_edit:
            record_body(values, previous)
        saved = values if confirm else preserve_withdrawal(values, previous)
        if decision:
            saved['reviewed_scope'] = reviewed_scope(row)
        saved.update(version=version + 1, decision=decision)
        self.store.append(project_id, matrix_id, saved, request['request_id'], digest, now)
        return with_history(self, plan, saved) if current_edit else saved
