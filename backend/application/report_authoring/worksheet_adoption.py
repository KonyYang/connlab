"""Compare signed steps with the exact Word branch, without changing the signing history."""
from collections import Counter
from functools import cached_property
from hashlib import sha256

from backend.application.current_report_update_service import CurrentReportFileConflictError
from backend.domain.report_authoring import ReportAuthoringConflict as Conflict, ReportSource

from .delivery_scope import STEP_KEYS, step_key
from .first_report import preparing
from .live import bound, latest
from .results_worksheet import (
    _source, read_word_source, saved_worksheet_basis, saved_worksheet_content, saved_worksheet_source,
)
from .worksheet_drafts import _digest, _label, _target

_UNAVAILABLE = 'Cannot verify this Word row. Compare the original in Report.'
_OLD = 'Word still contains the previous result. Review this step before release.'
_CONFLICT = 'The original Word row or test conditions changed. Compare them before confirming.'
_MISSING_CONFIRMATION_BASIS = '旧确认记录的基准版本无法核验'
_ERRORS = (ValueError, LookupError, OSError, CurrentReportFileConflictError)


def current_receipts(state):
    """One owner per step on the actual branch. Text replaces credit, never grants it."""
    from .document_review import ReportDocumentReview
    signed, text = {}, {}
    if state.outputs:
        for item in ReportDocumentReview._ancestors(state, state.outputs[-1]):
            for name, index in (('worksheet_rows', signed), ('worksheet_body', text)):
                for record in item.get('evidence', {}).get(name, ()):
                    key = step_key(record)
                    if key not in signed and key not in text:
                        index[key] = record
    return signed, text


def receipts(state):
    return current_receipts(state)[0]


def _text(value):
    return ' '.join((value or '').split())


def _key(group, row):
    return _label(group), row['token']


def _index(groups, contexts):
    index = {}
    duplicates = Counter(_label(g) for g in groups)
    for group in groups:
        label = _label(group)
        if duplicates[label] != 1:
            continue
        for cells in group['rows']:
            if not cells:
                continue
            key = label, cells[0].strip()
            if key in index or len(cells) != 6:
                index[key] = None
                continue
            context = contexts.get(key, {})
            if context.get('issue'):
                index[key] = None
                continue
            facts = {k: (_text(context[k]) if context.get(k) is not None else None) for k in ('test', 'method', 'requirement', 'condition', 'samples')}
            index[key] = ([_text(c) for c in cells[1:4]], facts, tuple(cells[4:]))
    return index


def saved_row_index(content):
    contexts = {tuple(key): values for key, values in content.get('contexts', ())}
    return _index(content.get('groups', ()), contexts)


def measurement_grid_stamp(state, matrix_id, index):
    """Bind a review to an exact generated layout without retaining unrelated chapter prose."""
    from .internal_state import blank_result_grid
    if (not (state.live or {}).get('current_workspace') or not blank_result_grid(state)
            or not index or any(not row or any(row[2]) for row in index.values())):
        return None
    return _digest([state.project_id, state.base_source_id, matrix_id, sorted(index.items())])


def contains_manual_text(record):
    # Updating just Comment must not delegate consent for an untouched manual Result.
    if 'signature' in record:
        return bool(record.get('verified_manual'))
    return any(record[field] and field not in record['fields'] for field in ('result', 'comment'))


def matches_table(row, entry):
    # A unique Chapter 6 destination is independent of the Chapter 5 limits.
    return bool(entry and entry[0][0].casefold() == _text(row['test']).casefold()
                and entry[0][1:] == [_text(row['requirement']), _text(row['description'])])


def _compatible(row, entry):
    return matches_table(row, entry) and _same_facts(row, entry[1])


def _observation_compatible(row, entry):
    # A controlled measurement can prove which component of a combined
    # Chapter 5 limit it used. Free text cannot establish that on its own.
    return (_compatible(row, entry) and (entry[1].get('requirement') is None
            or _text(entry[1]['requirement']) == _text(row['requirement'])))


def _basis_reason(row, entry):
    # An observed difference alone does not establish which side was edited.
    # Label both values rather than claiming a chronological change.
    if not matches_table(row, entry):
        return 'Check the test, requirement and Step Description against the Matrix.'
    for field, label in (('condition', 'Test condition'), ('samples', 'Samples'),
                         ('method', 'Test method'), ('requirement', 'Requirement')):
        original = entry[1].get(field)
        current = _text(row.get(field))
        if original is None or _text(original) == current:
            continue
        if max(len(original), len(current)) > 48:
            return f'{label} differs. Compare the report and Matrix before confirming.'
        return f'{label} · Report {original or "(blank)"} · Matrix {current or "(blank)"}. Check this step.'
    return 'Compare the report and Matrix before confirming this step.'


def _same_facts(row, facts):
    # Chapter 5 groups repeated LLCR steps with the same method and condition,
    # while Chapter 6 displays each step's criterion. Require the exact Matrix wording.
    return all(value is None or _text(value) == _text(row.get(k))
               or (k == 'requirement' and 'method_requirement' in row and _text(value) == _text(row['method_requirement']))
               for k, value in facts.items() if k != 'test')


def check_conditions(word, group, row):
    if 'contexts' not in word:
        return
    facts = word['contexts'].get(_key(group, row))
    if (not facts or facts.get('issue') or not _same_facts(row, {
            k: facts.get(k) for k in ('method', 'condition', 'requirement', 'samples')})):
        raise Conflict('Compare the Chapter 4 samples and Chapter 5 conditions with the Matrix.')


def _active(draft):
    return (draft.get('decision') or {}).get('outcome') in {'pass', 'fail', 'not_applicable'}


def _reviewed_exclusion(draft):
    # The independent reason, not an invented test result, documents N/A.
    # An existing result may only be blanked by a recorded, explicit edit.
    return (draft.get('internal_confirmation') and draft.get('reviewed_individually')
            and (draft.get('decision') or {}).get('outcome') == 'not_applicable'
            and draft.get('observation_mode') == 'separate' and bool(draft['observation'].strip())
            and draft['comment'].strip().casefold().rstrip('.。') in ('n/a', 'not applicable')
            and draft['result'] == ''
            and (not draft['base_result'] or draft.get('body_fields', {}).get('result') == 'clear'))


def _cells(item):
    return item['result'], item['comment']


def _same_signed_base(receipt, draft, entry, previous):
    """Only an identical row, context and original pair can survive an unrelated chapter edit."""
    if contains_manual_text(receipt) or receipt.get('measurement') or draft.get('measurement_id'):
        return False
    if receipt['version'] == draft['version']:
        return entry[2] == _cells(draft)
    return (draft['version'] > receipt['version'] and previous == entry
            and entry[2] == (draft['base_result'], draft['base_comment'])
            and 'body_fields' in draft and (draft['body_fields'] or entry[2] == _cells(draft))
            and not draft.get('decision') and not draft.get('revocation') and not draft.get('suggestion_id'))


def _signature(draft):
    values = [step_key(draft), draft['version'], draft.get('decision'), _cells(draft)]
    if draft.get('measurement'):
        values.append(draft['measurement'])
    return _digest(values)


def _measurement_item(item, reference, original):
    return dict({key: item[key] for key in STEP_KEYS}, version=reference['draft_version'],
                result=item['summary'], comment=reference['suggested'].title(), decision=None,
                measurement=reference, base_result=original[0], base_comment=original[1])


class Comparison:
    """Read each retained version at most once per request. No shared document cache."""

    def __init__(self, ws, state, plan, data, basis, *, current_index=None):
        self.ws, self.state, self.plan = ws, state, plan
        self.basis = basis
        self._source_data = data
        self.labels = Counter(map(_label, plan['groups']))
        self.records, self.text = current_receipts(state)
        content = (state.live or {}).get('content') or {}
        if (current_index is None and (state.live or {}).get('internal') and data
                and basis == latest(state).sha256 and content.get('source_id') == latest(state).source_id):
            current_index = saved_row_index(content)
        if current_index is None:
            current_index = self._read(data) if data else {}
        self.cache = {basis: current_index}
        self.artifacts = {i['artifact']['sha256']: i['artifact'] for i in state.outputs}
        self._measurement_grid_checked = False

    def _read(self, data):
        try:
            return _index(*self.ws.authoring.read_worksheet(data))
        except _ERRORS:
            return {}

    def check_measurement_grid(self):
        """Resolve only the current, untouched layout. Never rebase an older signed receipt."""
        from .internal_state import blank_result_grid
        from .summary_workspace import current_result_tables
        if self._measurement_grid_checked:
            return
        self._measurement_grid_checked = True
        if not self.basis or self.records or self.text or not blank_result_grid(self.state):
            return
        original = latest(self.state).sha256
        index = self.cache.get(original)
        if index and all(_compatible(row, index.get(_key(group, row)))
                         for group in self.plan['groups'] for row in group['rows']):
            return
        try:
            if grid := current_result_tables(self.ws.authoring, self.state):
                self.cache[original] = _index(*grid)
        except (*_ERRORS, Conflict):
            # Keep the evidence for review. Do not credit a stale physical row.
            self.cache[original] = {}

    def _previous(self, basis, key):
        if basis not in self.cache and basis in self.artifacts:
            from .internal_state import uses_report_content

            if uses_report_content(self.state):
                content = self.ws.authoring.repository.worksheet_content_at(
                    self.state.project_id, basis, self.state.revision)
                self.cache[basis] = saved_row_index(content)
            else:
                try:
                    raw = self.ws.authoring.assets.read(self.state.project_id, ReportSource(**self.artifacts[basis]))
                    self.cache[basis] = self._read(raw)
                except _ERRORS:
                    self.cache[basis] = {}
        return self.cache.get(basis, {}).get(key)

    @cached_property
    def saved_draft_projection(self):
        content = saved_worksheet_content(self.state)
        return saved_worksheet_basis(self.state, content), saved_row_index(content)

    def _draft_original(self, draft, key):
        if draft.get('measurement_id') and self.same_measurement_grid(draft):
            return self.cache[self.basis].get(key)
        previous = self._previous(draft['basis'], key)
        if previous is not None or any(draft.get(field) for field in (
                'decision', 'measurement_id', 'temperature_basis', 'tested_confirmation', 'fill_scope', 'quick_fill')):
            return previous
        basis, index = self.saved_draft_projection
        return index.get(key) if basis == draft['basis'] else None

    @cached_property
    def measurement_stamp(self):
        self.check_measurement_grid()
        return measurement_grid_stamp(self.state, self.plan['matrix_id'], self.cache[self.basis])

    def same_measurement_grid(self, item):
        return bool(item.get('measurement_grid') and item['measurement_grid'] == self.measurement_stamp)

    def unchanged(self, item, basis):
        if not self.basis:
            return False
        try:
            group, row = _target(self.plan, item)
        except Conflict:
            return False
        key = _key(group, row)
        verified_layout = self.same_measurement_grid(item)
        current = self.cache[self.basis].get(key)
        if not _compatible(row, current):
            return False
        return not any(current[2]) if basis == 'none' or verified_layout else current == self._previous(basis, key)

    def reviewed_cells(self, item, previous):
        """Same-time autosave may change the internal revision, never the engineer's selection."""
        group, row = _target(self.plan, item)
        key = _key(group, row)
        before = self._previous(item['basis'], key)
        current = self.cache[self.basis].get(key)
        if (self.labels[key[0]] != 1 or not _compatible(row, current) or not before
                or before[:2] != current[:2] or before[2] != (item['base_result'], item['base_comment'])):
            raise Conflict('Check the current result, samples and conditions before confirming.')
        if current[2] != before[2]:
            # A body change is safe only if this exact row version was
            # incorporated, not merely because the visible text is similar.
            if not previous or previous['version'] != item['expected_version']:
                raise Conflict('This result changed. Compare the latest input before confirming.')
            checked = self.check(previous)
            if ((not checked.get('body_written') and checked.get('word_state') != 'written')
                    or checked.get('body_basis_review') or current[2] != _cells(previous)):
                raise Conflict('Check the current observation before confirming this step.')
        return dict(item, basis=self.basis, base_result=current[2][0], base_comment=current[2][1])

    def owns_text(self, body, key, entry):
        """Check the Word receipt independently of any newer, unsaved draft."""
        return (body and body['matrix_id'] == self.plan['matrix_id']
                and body['label'] == key[0] and body['context'] == _digest(entry[:2])
                and _cells(body) == entry[2])

    def owns_measurement(self, item):
        """Recognize managed text without granting a current engineering decision."""
        group, row = _target(self.plan, item)
        key = _key(group, row)
        entry = self.cache[self.basis].get(key)
        receipt = self.records.get(step_key(item))
        if (self.labels[key[0]] == 1 and self.basis and _compatible(row, entry)
                and receipt and receipt.get('measurement') and not receipt.get('verified_manual')
                and receipt['matrix_id'] == self.plan['matrix_id'] and receipt['label'] == key[0]
                and receipt['context'] == _digest(entry[:2]) and entry[2] == _cells(receipt)):
            return receipt

    def adopted_measurement(self, item, reference):
        receipt = self.owns_measurement(item)
        return bool(receipt and receipt['signature'] == _signature(_measurement_item(item, reference, _cells(receipt))))

    def measurement_rows(self, result):
        drafts = {step_key(d): d for d in result['rows']}
        rows = {}
        for item in result.get('measurements', ()):
            reference = item.get('measurement')
            if not reference or item['status'] != 'confirmed':
                continue
            group, row = _target(self.plan, item)
            key = _key(group, row)
            entry = self.cache[self.basis].get(key)
            if self.labels[key[0]] != 1 or not _compatible(row, entry):
                continue
            identity = step_key(item)
            draft = drafts.get(identity)
            candidate = _measurement_item(item, reference, entry[2])
            if item.get('adopted'):
                candidate['word_state'] = 'written'
            elif draft and not draft.get('measurement_id'):
                candidate.update(word_state='conflict', word_reason='Protect the existing editor draft. Review the measurement separately.')
            elif (any(entry[2]) or identity in self.records or identity in self.text) and not self.owns_measurement(item):
                candidate.update(word_state='conflict', word_reason='Protected manual report result. Review the measurement separately.')
            elif all(text.strip() for text in _cells(candidate)):
                candidate['word_state'] = 'ready'
            else:
                continue
            rows[identity] = candidate
        return rows

    def _conflict(self, draft, compatible):
        reason = _CONFLICT
        if (self.state.live or {}).get('internal'):
            reason = ('The internal result or its basis changed. Review both before confirming.'
                      if compatible else
                      draft.get('word_reason') or 'Check the current engineering basis before confirming.')
        return dict(draft, decision=None, word_state='conflict', word_reason=reason)

    def check(self, draft, *, had_confirmation=False):
        group, row = _target(self.plan, draft)
        key = _key(group, row)
        receipt = self.records.get(step_key(draft))
        body = self.text.get(step_key(draft))
        entry = self.cache[self.basis].get(key)
        internal = (self.state.live or {}).get('internal')
        if self.labels[key[0]] != 1 or not entry or not self.basis:
            reason = 'Check which group and step this result belongs to.' if internal else _UNAVAILABLE
            return dict(draft, decision=None, word_state='conflict', word_reason=reason)
        original = (draft['base_result'], draft['base_comment'])
        values = entry[2]
        if internal and draft.get('historical_version') and draft.get('current_execution') and not draft.get('decision'):
            return dict(draft, basis=self.basis, base_result=values[0], base_comment=values[1])
        if draft.get('execution_details') and internal:
            from .detail_parents import retained_parent
            try:
                retained_parent(self, draft)
            except Conflict as exc:
                return dict(draft, decision=None, word_state='conflict', word_reason=str(exc))
            return dict(draft, basis=self.basis, base_result=values[0], base_comment=values[1])
        exclusion = internal and _reviewed_exclusion(draft)
        owned = (receipt and receipt['matrix_id'] == self.plan['matrix_id']
                 and values == _cells(receipt) and receipt['context'] == _digest(entry[:2]))
        text_owned = self.owns_text(body, key, entry)
        compatible = (_compatible if draft.get('measurement_id') else _observation_compatible)(row, entry)
        if internal and not compatible:
            draft = dict(draft, word_reason=_basis_reason(row, entry))
        if text_owned and matches_table(row, entry) and (
                (draft['version'] == body['version'] and body['draft_hash'] == _digest(_cells(draft)))
                or (draft['version'] > body['version'] and original == values == _cells(draft)
                    and self._previous(draft['basis'], key) == entry)):
            # A later engineering review can verify these exact cells without rewriting them.
            current = dict(draft, basis=self.basis, base_result=values[0], base_comment=values[1],
                           result=values[0], comment=values[1], body_written=True, body_manual=contains_manual_text(body))
            if not compatible:
                current.update(decision=None, body_basis_review=True)
            elif _active(draft) and not exclusion and not all(text.strip() for text in values):
                current.update(decision=None, body_incomplete=True)
            elif _active(draft) and not draft.get('quick_issue'):
                current.update(word_state='ready')
                if current['body_manual']:
                    current['verified_manual'] = True
            return current
        if body and not text_owned and (body['matrix_id'] != self.plan['matrix_id']
                                      or draft['version'] <= body['version'] or draft['basis'] != self.basis):
            return self._conflict(draft, compatible)
        previous = self._draft_original(draft, key)
        # A cleared row is an external edit, even when its values happen to
        # match the blanks observed before publication.
        if receipt and not owned and (receipt['matrix_id'] != self.plan['matrix_id']
                or draft['version'] <= receipt['version'] or draft['basis'] != self.basis):
            return self._conflict(draft, compatible)
        if not owned and (values != original or (draft['basis'] != 'none' and previous != entry)):
            from .internal_state import uses_report_content

            archived = draft.get('historical_decision') or {}
            confirmed_here = (had_confirmation or bool(draft.get('decision'))
                              or archived.get('version') == draft['version'])
            if (compatible and values == original and previous is None and confirmed_here
                    and uses_report_content(self.state)):
                return dict(draft, decision=None, word_state='conflict', confirmation_basis_missing=True,
                            word_reason=_MISSING_CONFIRMATION_BASIS)
            return self._conflict(draft, compatible)
        updated = dict(draft, basis=self.basis, base_result=values[0], base_comment=values[1])
        if not compatible:
            # An exact signed receipt can still identify the two cells after
            # a Matrix change. Expose them for editing, never as a decision,
            # a write permit or an automatic choice between different texts.
            if (internal and owned and matches_table(row, entry) and receipt['label'] == key[0]
                    and _same_signed_base(receipt, draft, entry, self._previous(draft['basis'], key))):
                return dict(updated, decision=None, word_state='conflict', body_basis_review=True)
            if matches_table(row, entry) and original == values and not owned:
                return dict(updated, decision=None, body_basis_review=True)
            return self._conflict(draft, compatible)
        if _active(draft):
            if owned and receipt['signature'] == _signature(draft):
                return dict(updated, word_state='written')
            if draft.get('quick_issue'):
                return dict(updated, word_state='conflict', word_reason=draft['quick_issue'])
            # Verifying a matching human result grants credit, never future write ownership.
            manual = not owned or receipt.get('verified_manual')
            if manual and any(values) and values != _cells(draft):
                # The current editor may sign exactly the fields it has just
                # edited. Unchanged imported text stays protected. Never grant
                # this permission to a legacy file, old signature or projection.
                if (internal and draft.get('internal_confirmation')
                        and original == values and previous == entry
                        and (exclusion or all(value.strip() for value in _cells(draft)))
                        and all(draft.get('body_fields', {}).get(name) == ('set' if draft[name] else 'clear')
                                for name in ('result', 'comment') if draft[name] != draft['base_' + name])):
                    return dict(updated, word_state='ready', verified_manual=True)
                # Only a fresh, individual engineering decision on this exact original
                # can be offered for a separate, explicit manual replacement.
                return dict(updated, word_state='conflict', body_editable=True,
                            word_reason=('Check the protected original result before replacing it.' if internal
                                         else 'Protected manual Word result. Review in Report.'),
                            manual_candidate=(draft['basis'] == self.basis and not draft.get('batch_id')
                                              and not draft.get('measurement_id') and
                                              (not receipt or owned) and original == values
                                              and all(t.strip() for t in _cells(draft))))
            if not exclusion and not all(text.strip() for text in _cells(draft)):
                return dict(updated, word_state='conflict', body_editable=True, body_incomplete=True,
                            word_reason='Complete Result and Comment for engineering adoption.')
            if manual and any(values):
                return dict(updated, word_state='ready', verified_manual=True)
            return dict(updated, word_state='ready')
        if receipt or (any(values) and not draft.get('measurement_id')):
            if owned and draft.get('revocation') and _cells(draft) == values:
                updated['body_written'] = True
            return dict(updated, word_state='outdated',
                        word_reason='Check the new result before confirming.' if internal else _OLD)
        return updated

    def rows(self, drafts):
        return [self.check(draft) for draft in drafts]

    @cached_property
    def generated_layout(self):
        from .internal_state import blank_result_grid
        if (self.records or self.text or not blank_result_grid(self.state)
                or not self.ws.matrices.is_current_copy(self.plan['matrix_id'])):
            return False
        if self.basis == latest(self.state).sha256:
            return True
        # Recomposing the same empty worksheet from an approved template can change
        # the DOCX bytes. Verify every saved row and its context before using Matrix order.
        content = saved_worksheet_content(self.state)
        if not content or not self._source_data:
            return False
        try:
            groups, contexts = self.ws.authoring.read_worksheet(self._source_data)
        except _ERRORS:
            return False
        if groups != content['groups']:
            return False
        index = _index(groups, contexts)
        return (len(index) == sum(len(group['rows']) for group in groups)
                and bool(index) and all(index.values()) and index == saved_row_index(content))

    def independent_steps(self, result):
        # An empty generated table does not own an observation. The current step
        # is already resolved by recover_plan, even after a reorder or insert.
        if not self.generated_layout:
            return set()
        protected = {step_key(item) for field in ('blocked', 'measurements', 'retest_reviews')
                     for item in result.get(field, ())}
        return {step_key(row) for row in result['rows']
                if row.get('current_execution') and step_key(row) not in protected
                and not any(row.get(field) for field in (
                    'base_result', 'base_comment', 'decision', 'measurement_id', 'temperature_basis',
                    'tested_confirmation', 'quick_fill', 'fill_scope', 'retest_review'))}

    def editor_rows(self, result):
        if result.get('measurements'):
            self.check_measurement_grid()
        independent = self.independent_steps(result)
        return [dict(row, basis=self.basis) if step_key(row) in independent else self.check(row)
                for row in result['rows']]


def managed_cells(service, project_id, matrix_id):
    state = service.authoring.repository.get(project_id)
    if not bound(state):
        return {}
    data = service.authoring.assets.read(project_id, latest(state))
    plan = service._plan(project_id, matrix_id)
    comparison = Comparison(service, state, plan, data, latest(state).sha256)
    return {k: _cells(record) for k, record in {**comparison.records, **comparison.text}.items()
            if not contains_manual_text(record) and record['matrix_id'] == matrix_id and (entry := comparison.cache[comparison.basis].get(
                (record['label'], record['step_token']))) and entry[2] == _cells(record)
            and _digest(entry[:2]) == record['context']}


def _professional(result, comparison):
    items = result.get('measurements', [])
    if items:
        comparison.check_measurement_grid()
    verified = set()
    for item in items:
        if item['status'] != 'confirmed':
            continue
        reference = item.get('measurement')
        adopted = bool(reference and comparison.adopted_measurement(item, reference))
        if reference:
            item['adopted'] = adopted
        if adopted or comparison.unchanged(item, item['basis']):
            item['basis'] = comparison.basis
            verified.add(step_key(item))
        else:
            item.update(status='review', outcome='pending', basis='')
    for item in items:
        if item.get('baseline') and step_key(item['baseline']) not in verified:
            item.update(status='review', outcome='pending', basis='')
            if item.get('measurement'):
                item['adopted'] = False


def measurement_comparison(ws, plan, basis):
    """Bind a specialist review only to the Word bytes checked by its caller."""
    if not basis or basis == 'none':
        return None
    try:
        state = ws.authoring.repository.get(plan['project_id'])
        _, _, data, _ = _source(ws.authoring, state)
        if data and sha256(data).hexdigest() == basis:
            return Comparison(ws, state, plan, data, basis)
    except _ERRORS:
        return None
    return None


def _ticket(state, result, basis, measurement_rows=()):
    return _digest([state.project_id, state.revision, result['review_token'], basis, result.get('blocked', []),
                    [(step_key(d), d['version'], _signature(d), d.get('word_state'))
                     for d in (*result['rows'], *measurement_rows) if _active(d) or d.get('word_state')]])


def creation_ticket(ws, state, result=None, *, context=None):
    if not preparing(state) or state.live.get('replacement') or state.live.get('selected_legacy'):
        return ''
    if result is None:
        if context is None:
            context = ws.authoring.project_context(state.project_id)
        matrix = context['matrix_id']
        if not matrix or not ws.store.rows(state.project_id, matrix):
            return ''
        result = ws.recover(state.project_id, matrix)
    if any(_active(d) and not d.get('quick_issue') and d['basis'] == 'none' for d in result['rows']):
        return _ticket(state, result, 'none')
    return ''


def _needs_projection(service, result):
    return (bool(result.get('measurements')) or any(d['basis'] != 'none' for d in result['rows'])
            or service.store.has_outputs(result['project_id']))


def _drafts_without_word_evidence(result):
    # The saved observations and audit stay available. A previously signed
    # draft does not establish that the current approved layout can show it.
    return dict(result, rows=[dict(row, decision=None) for row in result['rows']])


def _plan_access(service, result, state):
    """Use the exact report already read for this worksheet, including large embedded content."""
    from .detail_parents import detail_blocker
    from .summary_workspace import report_plan_blocker

    reason = result.get('reason') or ''
    if not reason and not service.matrices.is_current_copy(result['matrix_id']):
        reason = service.matrices.legacy_plan_blocker(result['project_id'])
    reason = reason or report_plan_blocker(state)
    details = result.get('reason') or detail_blocker(state)
    result.update(plan_editable=not reason, plan_blocked=reason,
                  details_editable=not details, details_blocked=details)


def worksheet_check(service, store, project, matrix):
    """Share only this request's checked Matrix and Word between preview and recovery."""
    from .measurement_summary import recover_plan

    plan = service._plan(project, matrix)
    snapshot = result = recover_plan(service, store, plan)
    service.editing_context(plan, result)
    word, state, source = read_word_source(service.authoring, service.reader, project, matrix,
                                           include_context=True)
    needs_projection = _needs_projection(service, result)
    if needs_projection:
        _plan_access(service, result, state)
    if word['status'] == 'saved_content':
        return dict(word=word, drafts=_drafts_without_word_evidence(result))
    contexts = word.pop('contexts', None)
    comparison = None
    if source and word['status'] == 'current' and not preparing(state):
        # Reuse the checked bytes and row contexts even when no draft has survived.
        index = _index(word['groups'], contexts) if contexts is not None else None
        comparison = Comparison(service, state, plan, source[2], word['basis'], current_index=index)
    if needs_projection:
        # Never retry unreadable rows with a weaker parser. An adapter without
        # context on a readable file still requires the normal adoption reader.
        index = {} if not word['groups'] else None
        if not comparison and contexts is not None:
            index = _index(word['groups'], contexts)
        result = _project(service, result, state, source, plan=plan, current_index=index, comparison=comparison)
    if comparison:
        from .status_evidence import worksheet_body_receipts

        receipts = worksheet_body_receipts(comparison, snapshot, result['rows'])
        if receipts:
            word['body_receipts'] = receipts
    if source:
        _, path, data, _ = source
        if not (state.live or {}).get('internal') and path is not None and service.authoring.live.files.read(path) != data:
            raise Conflict('Word changed while loading. Reopen the step to review the current report.')
    if comparison and comparison.generated_layout:
        word['generated_layout'] = True
    return dict(word=word, drafts=result)


def project_drafts(service, result, *, overview=False, state=None, include_measurement_writes=False):
    """Only verified projections change the client baseline. The original audit rows remain immutable."""
    rows = result['rows']
    project = result['project_id']
    if not rows and not result.get('measurements') and overview:
        return result
    if state is None:
        if not _needs_projection(service, result):
            # Without a report there is no plan-editing context to advertise.
            return result
        state = service.authoring.repository.get(project)
        if not overview:
            _plan_access(service, result, state)
    try:
        source = _source(service.authoring, state)
    except _ERRORS as error:
        if saved_worksheet_source(state, error):
            return _drafts_without_word_evidence(result)
        source = None
    return _project(service, result, state, source, overview=overview,
                    include_measurement_writes=include_measurement_writes)


def _project(service, result, state, source, *, overview=False, plan=None, current_index=None, comparison=None,
             include_measurement_writes=False):
    rows = result['rows']
    measurements = {}
    status, path, data, message = source or ('unavailable', None, None, _UNAVAILABLE)
    if status == 'none' and all(d['basis'] == 'none' for d in rows):
        return result
    basis = sha256(data).hexdigest() if data else ('none' if status == 'preparing' else '')
    if data or basis != 'none':
        if plan is None:
            plan = service._plan(result['project_id'], result['matrix_id'])
        diff = comparison or Comparison(service, state, plan, data, basis, current_index=current_index)
        originals = rows
        rows = diff.editor_rows(result)
        _professional(result, diff)
        measurements = diff.measurement_rows(result)
    result = dict(result, rows=rows)
    if include_measurement_writes:
        result['measurement_writes'] = list(measurements.values())
    if overview:
        return result
    eligible = {**{step_key(row): row for row in rows}, **measurements}
    stats = Counter(row.get('word_state') for row in eligible.values())
    ready = stats['ready']
    if status == 'preparing' and not data:
        ready = sum(_active(r) and not r.get('quick_issue') and r['basis'] == 'none' for r in rows)
    reason = result.get('reason') or ''
    if status != 'current' or not bound(state):
        reason = reason or message or 'Open Report and check or create the project Word first.'
    elif any(row.get('execution_details') for row in rows):
        reason = reason or 'Preview or generate the report to include the reviewed measurements and execution details.'
    elif path and not (state.live or {}).get('internal') and service.authoring.live.files.busy(path):
        reason = reason or 'Save and close the report in Word, then retry.'
    write_blocker = reason
    token = _ticket(state, result, basis, measurements.values())
    evidence_token = _digest([token, result.get('measurements', [])])
    if not ready:
        reason = reason or ('Review the flagged steps first.' if stats['conflict'] + stats['outdated']
                            else 'No confirmed changes to save.')
    result = dict(result, adoption=dict(token=token, basis=basis, evidence_token=evidence_token,
                worksheet_review=creation_ticket(service, state, result), ready=ready, written=stats['written'],
                conflicts=stats['conflict'], outdated=stats['outdated'], can_save=not reason, write_blocker=write_blocker, message=reason))
    if result.get('details_editable') and status == 'current' and data:
        from .detail_parents import project_detail_sources
        project_detail_sources(diff, result, data, originals)
    return result
