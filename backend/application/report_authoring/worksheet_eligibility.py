"""Resolve result suggestions against current execution facts, independently of report writing."""
from functools import cached_property

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from backend.domain.results_worksheet import check_normal_observation

from .delivery_scope import step_key
from .retest_evidence import completed_steps
from .step_execution import _read, read_execution
from .worksheet_drafts import _digest, _target, reviewed_scope
from .results_worksheet import read_word_source


def execution_issue(fact, *, require_tested):
    if not fact:
        return 'Check the current Matrix step identity.'
    if fact.get('detail_summary') or not fact['eligible']:
        return fact.get('blocked') or 'Check the current execution scope.'
    if fact.get('confirmation_issue'):
        return fact['confirmation_issue']
    if fact.get('skip_next'):
        return 'Review the group history or Matrix identity in Test Status.'
    if require_tested and not fact['effective_tested']:
        return 'Check Tested before using this suggestion.'
    return ''


def quick_check(service, project_id, matrix_id, target, *, restore_version=None):
    """Recheck a pending shortcut, without reserving a draft or authorizing a later write."""
    read = read_execution(service, project_id, matrix_id, conservative_exclusions=True)
    current = read.current
    if current['read_only']:
        raise Conflict(current['read_only'])
    limits = completed_steps(read.management, matrix_id)
    check = SuggestionCheck(service, read.plan, limits, linked=read.linked)
    check.progress = current, {step_key(r): r for r in current['rows']}, read.history
    row = check.quick_step(target)
    if not row['qualitative'] or row.get('metrics') or row.get('execution_issue') or not row.get('normal_result'):
        raise Conflict('Review the current step individually before entering Comment.')
    stamp = dict(revision=current['revision'], management_revision=current['management_revision'],
                 scope=current['scopes'][target['group_id']], review_token=check.review_token)
    # A fast second Tab can precede the first autosave. An existing row must
    # still be the exact untouched shortcut Result, never matching manual text.
    key = step_key(target)
    prior = next((d for d in read.drafts if step_key(d) == key), None)
    if restore_version is not None:
        if not check.can_restore_pass(prior, restore_version, stamp, row['normal_result']):
            raise Conflict('The draft or its source changed. Check Comment before restoring Pass.')
    elif prior and (prior.get('quick_fill') != dict(stamp, field='result') or prior['comment']
                    or prior['result'] != row['normal_result'] or prior['observation'] != prior['result']
                    or prior.get('observation_mode') != 'result' or prior.get('body_fields', {}).get('comment') == 'clear'
                    or _protected(prior) or check.issue(prior)):
        raise Conflict('Keep the existing input. Check this step individually.')
    return dict(project_id=project_id, matrix_id=matrix_id, **target, **stamp)


def _protected(previous):
    return (previous.get('decision') or previous.get('revocation') or previous.get('measurement_id')
            or previous.get('observation_mode') == 'separate' or previous.get('body_written')
            or previous['base_result'] or previous['base_comment'])


class SuggestionCheck:
    """One read per request, including a multi-row save. No cache survives the write guard."""

    def __init__(self, service, plan, limits, *, linked=None, review_token=None):
        self.ws = service
        self.plan = plan
        self.ids = plan['project_id'], plan['matrix_id']
        self.limits = limits
        self._linked = linked
        self._token = review_token

    @cached_property
    def linked(self):
        return self._linked if self._linked is not None else self.ws.store.associated_steps(*self.ids)

    @cached_property
    def review_token(self):
        return self._token or self.ws._review_token(self.plan, self.limits)

    @cached_property
    def progress(self):
        snapshot, history, _ = _read(self.ws, *self.ids)
        facts = {step_key(r): r for r in snapshot['rows']}
        return snapshot, facts, history

    @cached_property
    def reference(self):
        return read_word_source(self.ws.authoring, self.ws.reader, *self.ids, confirming=True)

    @property
    def word(self):
        return self.reference[0]

    @property
    def internal(self):
        return bool((self.reference[1].live or {}).get('internal'))

    @cached_property
    def comparison(self):
        from .worksheet_adoption import Comparison
        word, state, source = self.reference
        if word['status'] != 'current' or not word['basis'] or not source:
            raise Conflict('The current report is unavailable. Check this step before confirming.')
        return Comparison(self.ws, state, self.plan, source[2], word['basis'])

    @cached_property
    def project(self):
        return self.ws.store.project_identity(self.ids[0])

    def scope(self, item):
        group, row = _target(self.plan, item)
        return _digest([self.project, self.ids, group['id'], row['row_id'], row['token'], reviewed_scope(row)])

    def record_edit(self, values, item, previous):
        stamp = item.get('quick_fill')
        prior = (previous or {}).get('quick_fill')
        if stamp and item.get('comment_edited'):
            raise Conflict('Review the Comment source before saving.')
        # A Result edit alone cannot claim authorship of an unchanged
        # automatic Pass. Older clients may omit the provenance entirely.
        if (not stamp and prior and prior['field'] in ('comment', 'retained')
                and not item.get('comment_edited') and previous['comment'] == item['comment'] == 'Pass'
                and (previous['result'] != item['result'] or prior['field'] == 'retained')):
            stamp = dict(prior, field='retained')
        if not stamp:
            return
        if stamp['field'] == 'retained':
            if item['comment'] != 'Pass':
                raise Conflict('Review the retained Comment before saving.')
            # Draft preservation only. This origin can never authorize output.
            values.update(quick_fill=stamp, quick_scope=(previous or {}).get('quick_scope'))
            return
        self.check_edit(item, previous)
        values.update(quick_fill=stamp, quick_scope=self.scope(item))

    def quick_step(self, item):
        key = step_key(item)
        if issue := execution_issue(self.progress[1].get(key), require_tested=True):
            raise Conflict(issue)
        if key in self.limits or key in self.linked:
            raise Conflict('Review the specialist evidence or retest individually.')
        return _target(self.plan, item)[1]

    def can_restore_pass(self, draft, version, stamp, result):
        if draft is None:
            return version == 0
        if (draft['version'] != version or _protected(draft) or draft.get('observation_mode') != 'result'
                or draft['observation'] != draft['result']):
            return False
        source = draft
        if not draft.get('quick_fill'):
            # Only the immediately preceding automatic Pass can explain a
            # withdrawal. Never reach through a later manual Comment or review.
            if (draft['comment'] or draft['result'] == result
                    or draft.get('body_fields', {}).get('comment') != 'clear'):
                return False
            source = self.ws.store.last_quick_edit(*self.ids, step_key(draft), 'comment')
            if (not source or source['version'] + 1 != version or source['basis'] != draft['basis']
                    or step_key(source) != step_key(draft) or _protected(source)):
                return False
        field = 'result' if not source['comment'] else 'comment'
        return (source.get('quick_fill') == dict(stamp, field=field) and source['comment'] in ('', 'Pass')
                and source.get('observation_mode') == 'result' and source['observation'] == result
                and self._restorable(dict(result=result, quick_fill=dict(stamp, field='comment')), source))

    def check_edit(self, item, previous):
        """Only the explicit shortcut carries these fields. Manual typing never parses Word."""
        stamp = item['quick_fill']
        current = self.progress[0]
        if (stamp['revision'] != current['revision'] or stamp['management_revision'] != current['management_revision']
                or stamp['scope'] != current['scopes'].get(item['group_id']) or stamp['review_token'] != self.review_token):
            raise Conflict('Testing or review changed. Refresh this step before using the suggestion.')
        row = self.quick_step(item)
        # Keep the editable draft independent of file I/O. Only confirmation
        # or publication checks the original Word and owns any replacement.
        if item['base_result'] or item['base_comment']:
            raise Conflict('Original Word content is protected.')
        if (item['result'] != row.get('normal_result') or
                item['comment'] != ('Pass' if stamp['field'] == 'comment' else '')):
            raise Conflict('Check the planned wording and the current result.')
        check_normal_observation(row, dict(item, comment='Pass'))
        if previous:
            if (_protected(previous) or previous['basis'] != item['basis']
                    or not self._restorable(item, previous)):
                raise Conflict('Keep the existing input. Check this step individually.')

    def _restorable(self, item, previous):
        # Undo may arrive after the temporary abnormal edit has already been
        # saved. Require the exact historical source and the current CAS version.
        stamp = item['quick_fill']
        if previous.get('quick_fill'):
            return previous['result'] == item['result'] and not self.issue(previous)
        restored = self.ws.store.last_quick_edit(*self.ids, step_key(item), stamp['field'])
        return (restored and restored['quick_fill'] == stamp and not self.issue(restored)
                and all(restored[key] == item[key] for key in ('result', 'comment', 'basis', 'observation')))

    def issue(self, draft):
        """Recheck the exact row, not unrelated changes to the project-wide revision counters."""
        key = step_key(draft)
        if (draft.get('quick_fill') or {}).get('field') == 'retained':
            return 'Review the retained Pass. Edit Comment explicitly before using this result.'
        current, rows, history = self.progress
        if issue := execution_issue(rows.get(key), require_tested=True):
            return issue
        if draft.get('fill_scope'):
            if (key in self.limits or key in self.linked or draft['fill_scope'] != self.scope(draft)
                    or any(step_key(c) == key and c['after'] != 'tested'
                           for event in history[draft['fill_revision']:] for c in event['changes'])):
                return 'Review this result after the latest change to testing or evidence.'
            return ''
        if draft.get('tested_confirmation'):
            completion = self.limits.get(key, {}).get('completion')
            if (completion != draft.get('retest_completion') or draft.get('confirmation_scope') != self.scope(draft)
                    or (key in self.linked and not draft.get('temperature_basis'))):
                return 'Review the current test scope and evidence before saving.'
            return ''
        stamp = draft.get('quick_fill')
        if not stamp:
            return ''
        if (key in self.limits or key in self.linked or draft.get('quick_scope') != self.scope(draft)
                or stamp['revision'] > current['revision'] or stamp['management_revision'] > current['management_revision']
                or any(step_key(c) == key for event in history[stamp['revision']:] for c in event['changes'])):
            return 'Check the current evidence and Tested before using this suggestion.'
        return ''
