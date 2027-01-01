"""Resolve result suggestions against current execution facts, independently of report writing."""
from functools import cached_property

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict

from .delivery_scope import step_key
from .step_execution import _read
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
        return 'Mark the step Done to use its current result.'
    return ''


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
