"""Read Chapter 6 engineering facts independently of execution, publication and release."""
from collections import Counter, defaultdict
from hashlib import sha256
import logging
from unicodedata import normalize

from backend.domain.group_progress import ONGOING_COMMENTS
from backend.domain.report_authoring import ReportAuthoringConflict
from backend.domain.results_worksheet import _ACCEPT, _CURRENT_VERDICT
from . import retest_evidence
from .conclusion_body import explicit_fail
from .coverage import temperature_choice
from .coverage_evidence import measurement
from .delivery_scope import step_key
from .first_report import preparing
from .llcr_projection import applied_dataset_evidence
from .live import latest
from .measurement_summary import measurement_rows
from .ordinary_history import ordinary_confirmation
from .original_records import detail_files, detail_gaps, detail_records, manual_record, original_difference
from .results_worksheet import _source
from .worksheet_adoption import (
    Comparison, _ERRORS, _cells, _compatible, _key, _observation_compatible, _professional, _same_facts, matches_table,
)
from .worksheet_drafts import authored_fields, current_decision

_COMPARE = 'Check the current result and its Matrix conditions in Report.'
_SOURCE = 'Check the measurement source and step mapping.'
_INITIAL = 'Check the initial LLCR reading and specimen assignment for this ΔR.'
_PENDING = 'Review the pending or withdrawn engineering decision.'
_SIGNATURE = 'The previous engineering decision needs review against the current step.'


def _review(row, reason):
    row['review_required'] = True
    if reason not in row['reasons']:
        row['reasons'].append(reason)


def _empty(draft, linked):
    return dict(verified_pass=False, verified_fail=False, reported_fail=False, review_required=False,
                previous_fail=False, reasons=[], not_applicable=False, written=False,
                linked=linked or bool(draft and draft.get('measurement_id')),
                has_entry=bool(draft), draft=False, pending=False, suggestion=False,
                saved_result='', saved_comment='', decision=None, word_state=None, body_basis_review=False)


def _verdict(text):
    value = normalize('NFKC', text).strip().casefold()
    if explicit_fail(value):
        return 'fail'
    if _ACCEPT.match(value):
        return 'accept'
    if value.rstrip('.。') in ('n/a', 'n.a', 'na', 'n a', 'not applicable', '不适用'):
        return 'not_applicable'
    if match := _CURRENT_VERDICT.match(value):
        if any(term in match[0] for term in ('fail', '未通过', '不通过', '不合格')):
            return 'fail'
        return 'pass'
    return ''


def _word(ws, state, plan):
    """Read the actual project document once. An unpublished template has no written rows."""
    try:
        status, path, data, _ = _source(ws.authoring, state)
        pending = preparing(state)
        if pending:
            state = ws.authoring.live.published_state(state)
        if status in ('none', 'preparing'):
            return state, None
        if data:
            # _source has already hashed these exact bytes for a bound current
            # file. Replacement drafts and unbound/changed files need their own basis.
            basis = latest(state).sha256 if status == 'current' and not pending else sha256(data).hexdigest()
            comparison = Comparison(ws, state, plan, data, basis)
            if (state.live or {}).get('internal') or not path or ws.authoring.live.files.read(path) == data:
                return state, comparison
    except _ERRORS as exc:
        logging.getLogger(__name__).warning('Cannot verify Word for project %s Test Status (%s).',
                                            plan['project_id'], type(exc).__name__)
    # A missing or ambiguous report is not equivalent to a project without a Word.
    return state, Comparison(ws, state, plan, None, '')


def _word_cells(result, comparison, group, step, key, former):
    if comparison is None:
        return ()
    location = _key(group, step)
    entry = comparison.cache[comparison.basis].get(location)
    unique = comparison.labels[location[0]] == 1
    body = None
    measurement = comparison.records.get(key, {}).get('measurement')
    if not unique or not (_compatible if measurement else _observation_compatible)(step, entry):
        # A historical table can differ from the Matrix wording even before any
        # engineering work. Ordinary blanks and unsigned Pass are still pending.
        if (key in comparison.records or key in comparison.text or location in former
                or (entry and any(_verdict(v) in ('fail', 'accept', 'not_applicable') for v in entry[2]))):
            _review(result, _COMPARE)
        # A Word-only read can omit the worksheet draft. Only its current text
        # receipt can establish authorship across a Chapter 5 criteria difference.
        # A present draft must go through Comparison.check, including withdrawals.
        body = comparison.text.get(key)
        if (not unique or result['has_entry'] or not body or not matches_table(step, entry)
                or not _same_facts(step, {**entry[1], 'requirement': None})
                or not comparison.owns_text(body, location, entry)):
            return ()
        result['body_basis_review'] = True
    result['written'] = any(value.strip() for value in entry[2])
    if body:
        # Current, independently authored fields take precedence over an older
        # Matrix that used the same group label, step token and wording.
        return _authored_values(body, body['fields'])
    receipt = comparison.records.get(key) or former.get(location)
    if receipt and _cells(receipt) == entry[2]:
        # A superseded signed Word row is not newly authored manual text.
        if receipt['matrix_id'] != comparison.plan['matrix_id']:
            _review(result, _COMPARE)
        if any(_verdict(v) == 'fail' for v in entry[2]):
            result['previous_fail'] = True
        return ()
    return entry[2]


def _authored_values(row, fields):
    return tuple(row[name] for name, action in fields.items() if action == 'set')


def _reviewed_body(result, checked, comparison, location, draft):
    # Comparison verified the exact receipt or unchanged Chapter 6 original.
    # A pending Result edit can leave a previously written Fail in Comment.
    original = checked['base_result'], checked['base_comment']
    result['written'] = any(value.strip() for value in original)
    if not result['written'] or draft.get('revocation'):
        return ()
    # An original may also contain an old signature or a retired measurement.
    # Only a current body receipt can attribute unchanged fields to the author.
    receipt = comparison.text.get(step_key(draft))
    entry = comparison.cache[comparison.basis][location]
    if comparison.owns_text(receipt, location, entry):
        return _authored_values(receipt, receipt['fields'])
    return ()


def _observation(result, group, step, draft, linked, comparison, has_word):
    if not draft:
        return ()
    if has_word and comparison is None:
        # Projects advertises evidence_pending once. The batch read cannot
        # tell an unchanged Word from a hand edit or a revoked receipt.
        return ()
    from .quick_temperature import current_temperature
    valid = bool(draft.get('temperature_basis') and comparison and current_temperature(comparison.ws, comparison.plan, group, step, draft))
    current = current_decision(draft, step, linked, temperature_checked=valid)
    decision = (current.get('decision') or {}).get('outcome')
    fields = authored_fields(draft)
    receipt = comparison.records.get(step_key(draft)) if comparison else None
    unchanged = not (draft.get('decision') or fields or draft.get('revocation') or draft.get('measurement_id')
                     or (comparison and step_key(draft) in comparison.text))
    if unchanged:
        result['draft'] = bool(draft.get('observation') or draft.get('suggestion_id'))
        result['suggestion'] = bool(draft.get('suggestion_id'))
        if not receipt or 'body_fields' not in draft:
            return ()
    prior = draft.get('decision') or {}
    checked = comparison.check(current, had_confirmation=bool(prior)) if comparison else current
    if checked.get('confirmation_basis_missing'):
        result['previous_fail'] |= prior.get('outcome') == 'fail'
        _review(result, checked['word_reason'])
        return ()
    # Re-entering the original text removes the delta, not a basis difference.
    held = checked.get('body_basis_review') and checked.get('word_state') == 'conflict'
    if unchanged and not held:
        return ()
    result.update(word_state=checked.get('word_state'), body_basis_review=bool(checked.get('body_basis_review')))
    if draft.get('measurement_id'):
        return ()
    # Pending is an explicit observation. Preserve its identity when a
    # separate document conflict makes the decision unusable as evidence.
    pending = decision == 'pending' or (
        not decision and bool(fields) and not draft.get('revocation')
        and normalize('NFKC', draft['comment']).strip().casefold().rstrip('.。') in ('pending', 'pending*'))
    if pending:
        result['pending'] = True
    conflict = (result['word_state'] == 'conflict' or checked.get('body_incomplete')
                or (not has_word and draft['basis'] != 'none'))
    # An incomplete pair of output fields need not withdraw the exclusion itself.
    result['not_applicable'] = bool(decision == 'not_applicable' and checked.get('decision')
                                    and (not conflict or checked.get('body_incomplete')))
    if conflict or result['body_basis_review']:
        _review(result, _COMPARE)
    if draft.get('decision') and (not checked.get('decision') or conflict):
        result['previous_fail'] |= draft['decision']['outcome'] == 'fail'
        _review(result, _SIGNATURE)
        return ()
    revoked = draft.get('revocation')
    if pending or revoked:
        _review(result, _PENDING)
    if conflict:
        # A held signed row cannot prove a decision. A newer, attributable
        # manual failure on that exact row must still be visible in Workbench.
        if held and fields and not revoked and receipt and receipt['version'] < draft['version']:
            result.update(draft=True, saved_result=draft['result'] if 'result' in fields else '',
                          saved_comment=draft['comment'] if 'comment' in fields else '')
            return _authored_values(draft, fields)
        return ()
    if ordinary_confirmation(draft):
        # The old signature belongs to the archived observation. Only the current
        # execution ledger plus compatible result cells can finish this step.
        result.update(decision=None, current_result=True, saved_result=checked['result'],
                      saved_comment=checked['comment'], previous_fail=False)
        from .current_results import result_conflict
        if reason := result_conflict(step, checked):
            result['result_conflict'] = reason
            _review(result, reason)
        return ()
    result.update(decision=decision, pending=pending, saved_result=checked['result'],
                  suggestion=bool(draft.get('suggestion_id') and not decision),
                  verified_pass=decision == 'pass', verified_fail=decision == 'fail')
    if not revoked and (decision or not result['suggestion'] and fields):
        result['saved_comment'] = checked['comment']
    result['draft'] = bool(not decision and not checked.get('body_written') and
                           (fields or draft.get('observation') or draft.get('suggestion_id')))
    if revoked and revoked['version'] == draft['version'] - 1:
        return ()  # Withdrawal itself is not a new manual declaration.
    authored = _authored_values(draft, fields)
    if result['body_basis_review']:
        return authored + _reviewed_body(result, checked, comparison, _key(group, step), draft)
    return authored


def _worksheet(plan, drafts, linked, *, comparison=None, has_word=False, internal_editor=False,
               check_file=None, workspace_progress=False):
    from .current_results import authored_ordinary_entry, result_conflict, supports_ordinary_entry
    from .result_templates import missing_reading
    by_key = {step_key(d): d for d in drafts}
    if comparison and any(d.get('measurement_id') for d in by_key.values()):
        comparison.check_measurement_grid()
    groups = Counter(group['id'] for group in plan['groups'])
    former = {(r['label'], r['step_token']): r for r in (
        *comparison.records.values(), *comparison.text.values()
    ) if r['matrix_id'] != plan['matrix_id']} if comparison else {}
    results = {}
    for group in plan['groups']:
        tokens = Counter(step['token'] for step in group['rows'])
        for step in group['rows']:
            key = group['id'], step['row_id'], step['token']
            draft = by_key.get(key)
            row = results[key] = _empty(draft, key in linked)
            if groups[key[0]] != 1 or tokens[key[2]] != 1:
                _review(row, 'Check the Matrix group and step identity.')
                continue
            if (draft and draft.get('current_execution') and not draft.get('revocation')
                    and _verdict(draft['comment']) == 'not_applicable' and authored_fields(draft).get('comment') == 'set'):
                row['reported_not_applicable'] = True
            if draft and draft.get('execution_details'):
                if row['linked']:
                    _review(row, 'Check linked evidence against the execution details.')
                else:
                    required = list(detail_records(step, draft))
                    if required:
                        row['requires_original'] = True
                        missing, issue = detail_gaps(required, check_file)
                        if issue:
                            _review(row, issue)
                        elif missing:
                            row['missing_records'] = missing
                    for detail in draft['execution_details']:
                        if detail['done'] and detail.get('outcome') == 'review':
                            from .detail_outcomes import detail_step
                            if reason := result_conflict(detail_step(detail, step), detail):
                                row['result_conflict'] = reason
                                _review(row, reason)
                                break
                continue
            if draft and draft.get('excluded_from_execution') and draft.get('current_execution') and not row['linked']:
                row.update(not_applicable=True, saved_result='', saved_comment='N/A')
                continue
            if draft and draft.get('current_execution') and not row['linked'] and missing_reading(step, draft['result']):
                comment = draft['comment'].strip().rstrip('.。').casefold()
                row.update(saved_result=draft['result'], saved_comment=draft['comment'], draft=True,
                           pending=comment not in ONGOING_COMMENTS)
                if reason := result_conflict(step, draft):
                    row['result_conflict'] = reason
                    _review(row, reason)
                continue
            manual = draft and not any(draft.get(k) for k in ('decision', 'suggestion_id', 'revocation', 'temperature_basis'))
            current_entry = (manual and (draft.get('current_execution') or authored_ordinary_entry(step, draft))
                    and not row['linked'] and supports_ordinary_entry(step)
                    and _verdict(draft['comment']) != 'not_applicable')
            workspace_fields = (authored_fields(draft) if workspace_progress and manual and draft.get('current_execution')
                                and not any(draft.get(k) for k in ('quick_fill', 'measurement_id', 'retest_completion')) else {})
            workspace_comment = workspace_fields.get('comment') == 'set'
            ongoing = workspace_comment and draft['comment'].strip().rstrip('.。').casefold() in ONGOING_COMMENTS
            workspace_entry = ongoing or (workspace_comment and not row['linked'] and not draft.get('historical_version'))
            independent = (draft and draft.get('current_execution') and
                           (internal_editor or comparison and (comparison.state.live or {}).get('internal')))
            unverified_word = has_word and comparison is None and not internal_editor
            if workspace_entry or (current_entry and (not has_word or independent
                                                       or unverified_word and draft.get('current_execution'))):
                fields = workspace_fields if workspace_entry else authored_fields(draft)
                row.update(saved_result=draft['result'] if 'result' in fields else '',
                           saved_comment=draft['comment'] if 'comment' in fields else '',
                           draft=True, current_result='comment' in fields and supports_ordinary_entry(step))
                if (workspace_entry and not row['linked'] and {'result', 'comment'} <= fields.keys()
                        and row['saved_comment'].strip().rstrip('.。').casefold() in ('refer', 'ref')):
                    row['current_reference'] = True
                if workspace_entry and comparison:
                    # Report text is useful for the saved-in-report count. Its comparison cannot replace this draft.
                    document = _empty(draft, row['linked'])
                    _word_cells(document, comparison, group, step, key, former)
                    row['written'] = document['written']
                if unverified_word and not workspace_entry:
                    row['word_unverified'] = True
                verdicts = {_verdict(v) for v in _authored_values(draft, fields)}
                row.update(na_text='not_applicable' in verdicts, reported_fail='fail' in verdicts)
                if 'accept' in verdicts:
                    _review(row, 'Review Accept. separately with the engineer.')
                if row['saved_comment'].strip().casefold() == 'pending':
                    row['pending'] = True
                reason = result_conflict(step, draft) if {'result', 'comment'} <= fields.keys() else None
                if workspace_entry and not reason:
                    reason = manual_record(step, draft, row, explain_unverified=True)
                if reason:
                    row['result_conflict'] = reason
                    _review(row, reason)
                continue
            original = _word_cells(row, comparison, group, step, key, former)
            changed = _observation(row, group, step, draft, linked, comparison, has_word)
            if (current_entry and comparison and row['word_state'] != 'conflict'
                    and not row['body_basis_review'] and 'comment' in authored_fields(draft)):
                row['current_result'] = True
            # An automatic Comment is only worksheet wording. Preserve all the
            # specialist checks and do not make this a verified measurement.
            if (draft and draft.get('current_execution') and not row['linked']
                    and not draft.get('decision') and not draft.get('temperature_basis')
                    and {'result', 'comment'} <= authored_fields(draft).keys()
                    and (reason := result_conflict(step, draft))):
                row['result_conflict'] = reason
                _review(row, reason)
            if issue := manual_record(step, draft, row):
                row['result_conflict'] = issue
                _review(row, issue)
            # Applicability follows an unchanged execution scope, not a new signature.
            if draft and draft.get('excluded_from_execution'):
                row['not_applicable'] = True
            verdicts = {_verdict(value) for value in (*changed, *original)}
            if 'accept' in verdicts:
                _review(row, 'Review Accept. separately with the engineer.')
            row['na_text'] = 'not_applicable' in verdicts
            # A signed failure is not its own manual observation. Preserve
            # independent changes to Word even after retiring the signature.
            row['reported_fail'] = (any(_verdict(v) == 'fail' for v in original)
                                    if row['verified_fail'] else 'fail' in verdicts)
    return results


def worksheet_body_receipts(comparison, snapshot, projected):
    """Read the current text receipts without manufacturing worksheet drafts or signatures."""
    if not comparison.text:
        return []
    plan = comparison.plan
    linked = {step_key(item) for item in snapshot['blocked']}
    drafts = {step_key(d): d for d in projected}
    facts = _worksheet(plan, snapshot['rows'], linked, comparison=comparison, has_word=True)
    rows = []
    for group in plan['groups']:
        for step in group['rows']:
            key = group['id'], step['row_id'], step['token']
            # A verified previous Word row is still an original in Workspace.
            # Never credit it to a newer draft that the save plan excluded.
            draft = drafts.get(key)
            if draft and not draft.get('body_written'):
                continue
            row = facts[key]
            receipt = comparison.text.get(key)
            location = _key(group, step)
            entry = comparison.cache[comparison.basis].get(location)
            if (not row['written'] or not receipt or row['linked'] or row['word_state'] == 'conflict'
                    or not entry or not comparison.owns_text(receipt, location, entry)):
                continue
            rows.append(dict(group_id=key[0], row_id=key[1], step_token=key[2],
                             draft_version=draft['version'] if draft else None, written=True,
                             reported_fail=row['reported_fail'] and not row['verified_fail'],
                             body_basis_review=row['body_basis_review']))
    return rows


def _measurements(rows, ws, store, plan, drafts, linked, comparison, limits):
    unresolved = set()
    items, history = measurement_rows(ws, store, plan, drafts, linked, limits=limits, unresolved=unresolved)
    for key in unresolved:
        if key in rows and rows[key].get('missing_records'):
            _review(rows[key], 'Check the original measurement assignment in Chapter 6.')
    verified = {step_key(item) for item in items if item['status'] == 'confirmed'}
    if comparison:
        _professional({'measurements': items}, comparison)
    confirmed = set()
    for item in items:
        key = step_key(item)
        row = rows[key]
        row['linked'] = True
        if item['status'] != 'confirmed' or (not comparison and item['basis'] != 'none'):
            _review(row, _COMPARE if key in verified else item.get('source_issue') or _SOURCE)
        else:
            confirmed.add(key)
            row['verified_fail'] |= item['outcome'] == 'fail'
            row['verified_pass'] |= item['outcome'] == 'pass'
    for previous in history.values():
        if previous['status'] != 'confirmed':
            continue
        key = step_key(previous)
        if key in rows and key not in confirmed:
            row = rows[key]
            row['linked'] = True
            row['previous_fail'] |= previous['suggested'] == 'fail'
            if previous.get('initial_revision'):
                _review(row, _INITIAL)
            elif not row['review_required']:
                _review(row, _SOURCE)


def _retained_row(row, coverage, comparison, basis, scoped, adopted):
    """Select each independent component once, never promote competing alternatives."""
    row['linked'] = True
    active = coverage['applied_result_ids']
    if any(not d.get('resolution') for d in coverage.get('word_differences', ())):
        row['result_conflict'] = 'The report differs from the original. Compare the values in View result sources.'
        _review(row, row['result_conflict'])
    elif coverage['status'] == 'needs_review':
        _review(row, 'Review the required measurements and their sources in Report.')
    if active and comparison and comparison.basis != basis and not comparison.unchanged(coverage, basis):
        _review(row, _COMPARE)
        row['previous_fail'] |= any(item['outcome'] == 'fail' and item['result_id'] in active
                                    for item in coverage['evidence'])
        return
    if active and comparison and comparison.basis:
        row['written'] = True
    components = defaultdict(list)
    whole_step = any(result_id not in scoped for result_id in active)
    for item in coverage['evidence']:
        if item['status'] == 'stale':
            if item['outcome'] == 'fail' and coverage['status'] == 'needs_review':
                row['previous_fail'] = True
                if (item['result_id'] in adopted and comparison and comparison.basis == basis
                        and not row['draft']):
                    # The generated verdict is still visible. Its retired source
                    # cannot supply a fresh manual report on the same Word.
                    row['reported_fail'] = False
            continue
        # A whole-step selection supersedes the alternatives. Directional
        # results own just their component, leaving other components visible.
        if active and item['status'] != 'applied' and (whole_step or item['result_id'] not in scoped):
            continue
        component = item['component'] if item['result_id'] in scoped else ''
        components[component].append(item)
    if '' in components and len(components) > 1:
        _review(row, 'Resolve competing whole-step and component results in Report.')
        return
    outcomes = set()
    for alternatives in components.values():
        selected = [item for item in alternatives if item['status'] == 'applied'] or alternatives
        if len(selected) != 1 or selected[0]['reason']:
            _review(row, _SOURCE)
            row['previous_fail'] |= any(item['outcome'] == 'fail' for item in selected)
        else:
            outcomes.add(selected[0]['outcome'])
    if outcomes == {'not_applicable'} and coverage['status'] == 'not_applicable':
        row['not_applicable'] = not (row['verified_fail'] or row['reported_fail'])
    row['verified_fail'] |= 'fail' in outcomes
    row['verified_pass'] |= outcomes == {'pass'} and coverage['status'] == 'ready'


def _dataset(rows, service, plan):
    sections = service.sections
    if not sections or not sections.dataset_store:
        return None
    latest = sections.dataset_store.latest_dataset(plan['project_id'])
    if not latest or latest.confirmed_matrix_id != plan['matrix_id']:
        return None
    dataset, _ = sections.current_llcr_dataset(plan['project_id'], plan['matrix_id'])
    if not dataset:
        # A retained revision can fail today's checks even before any Word adoption.
        for entry in latest.payload.entries:
            key = entry.confirmed_group_id, entry.confirmed_row_id, entry.matrix_step_token
            if key in rows:
                rows[key]['linked'] = True
                rows[key]['previous_fail'] |= entry.confirmed_outcome == 'fail'
                _review(rows[key], 'Recheck the retained LLCR dataset and its Matrix revision.')
    return dataset


def _retained(rows, service, state, plan, comparison, *, only_keys=None, drafts=None):
    dataset = _dataset(rows, service, plan)
    for mapping in getattr(state, 'mappings', ()):
        if (mapping.matrix_id != plan['matrix_id'] or mapping.status == 'confirmed'
                or mapping.kind not in ('temperature', 'cr', 'mechanical', 'acceptance')):
            continue
        target = rows.get((mapping.group_id, mapping.row_id, mapping.step_token))
        if target and target.get('missing_records'):
            _review(target, 'Check the pending original measurement assignment in Chapter 6.')
    if not state.results and not dataset and not applied_dataset_evidence(state.outputs):
        return
    context = service.project_context(state.project_id)
    if context['matrix_id'] != plan['matrix_id']:
        raise ReportAuthoringConflict('The Matrix changed. Refresh the project.')
    coverage, _, adopted = service.retained_coverage(
        state, context, dataset, only_keys=only_keys, exclude_retired=True)
    basis = state.outputs[-1]['artifact']['sha256'] if state.outputs else ''
    scoped = {item['result_id'] for item in state.results if measurement(item)}
    sources = {r['result_id']: r for r in state.results if r['matrix_id'] == plan['matrix_id']}
    for item in coverage['rows']:
        key = step_key(item)
        if key in rows and item['evidence']:
            if drafts and key in drafts and rows[key]['decision'] == 'pass' and rows[key]['verified_pass']:
                temperature = drafts[key].get('temperature_basis') or {}
                if selected := temperature_choice(item, temperature):
                    item = dict(item, status='ready', reasons=[],
                                evidence=[e for e in item['evidence'] if e['result_id'] == selected])
                elif temperature.get('alternatives'):
                    _review(rows[key], 'Check the current temperature source and its use in the report.')
            _retained_row(rows[key], item, comparison, basis, scoped, adopted)
            ids = item['usable_result_ids']
            if drafts and key in drafts and item['status'] == 'ready' and len(ids) == 1:
                from .worksheet_drafts import _target
                source = sources.get(ids[0])
                if source and step_key(source['target']) == key:
                    _, step = _target(plan, drafts[key])
                    if issue := original_difference(step, drafts[key], source):
                        rows[key]['result_conflict'] = issue
                        _review(rows[key], issue)


def has_exclusion_candidates(drafts, professional):
    return bool(professional) or any((d.get('decision') or {}).get('outcome') == 'not_applicable' for d in drafts)


def checked_exclusions(worksheet, plan, drafts, linked, professional):
    """Inspect only live exclusion candidates, without constructing a report or running full coverage."""
    if not has_exclusion_candidates(drafts, professional):
        return {step_key(d) for d in drafts if d.get('excluded_from_execution')}
    ws = worksheet()
    state, comparison = _word(ws, ws.authoring.repository.get(plan['project_id']), plan)
    rows = _worksheet(plan, drafts, linked, comparison=comparison, has_word=comparison is not None)
    if professional:
        _retained(rows, ws.authoring, state, plan, comparison, only_keys=professional.keys())
    return {key for key, row in rows.items() if row['not_applicable']}


def _finish(rows):
    for row in rows.values():
        # The same text may be backed by a retained whole-step result.
        if row.pop('na_text', False) and not row['not_applicable']:
            _review(row, 'Confirm the N/A decision in Report. This step still counts as applicable.')
        if (row['verified_fail'] and not row['decision']
                and _verdict(row['saved_comment']) in ('pass', 'accept')):
            row['result_conflict'] = 'The original measurement failed. Check the reported verdict.'
            _review(row, row['result_conflict'])
        if row['verified_fail']:
            row.update(previous_fail=False, reported_fail=False)
        elif row['previous_fail']:
            _review(row, _SIGNATURE)
        elif row['reported_fail'] and not row.get('current_result') and not row.get('missing_records'):
            _review(row, 'Confirm the reported failure in Report.')
        elif row['linked'] and not row['not_applicable'] and not row['verified_pass'] and not row['review_required']:
            _review(row, _SOURCE)
        if row['linked'] or row['review_required']:
            row.pop('missing_records', None)
        if row['pending']:
            row['pending_only'] = row['reasons'] == [_PENDING]
        if row['review_required'] or row['verified_fail']:
            row['verified_pass'] = False
            if row['decision'] == 'pass':
                row['decision'] = None
    return rows


def _with_history(rows, previous_failures):
    for key in previous_failures:
        row = rows.get(key)
        if row and not (row['verified_pass'] or row['verified_fail'] or row['not_applicable']):
            row['previous_fail'] = True
    return _finish(rows)


def draft_evidence(plan, drafts, linked, *, has_word=False, internal_editor=False, previous_failures=(), management_events=()):
    """Projects can show signed observations and authored text without parsing Word."""
    rows = _worksheet(plan, drafts, linked, has_word=has_word, internal_editor=internal_editor)
    if management_events:
        limits = retest_evidence.completed_steps(management_events, plan['matrix_id'])
        _retire_decisions(rows, {step_key(d): d for d in drafts}, limits)
        _retest_review(rows, limits)
    return _with_history(rows, previous_failures)


def _retire_decisions(rows, drafts, limits):
    for key, limit in limits.items():
        if key not in rows:
            continue
        row = rows[key]
        draft = drafts.get(key)
        if draft and draft['version'] <= limit['version']:
            row['saved_comment'] = ''
            row.pop('reported_not_applicable', None)
        if draft and draft.get('decision') and draft['version'] <= limit['version']:
            # This text was authored as part of the former decision, not a
            # separate manual failure reported after the retest.
            if draft['decision']['outcome'] == 'fail':
                row['previous_fail'] = True
            row.update(verified_fail=False, verified_pass=False, decision=None, not_applicable=False)


def _prior_llcr_failures(rows, limits, service, plan):
    # A later import can supersede the displayed LLCR dataset without
    # resolving an old failure. Read the recorded version, never a stored count.
    affected = {key: boundary['dataset_revision'] for key, boundary in limits.items()
                if boundary.get('dataset_revision') and key in rows and rows[key].get('retest_review')}
    if not affected or not service.sections or not service.sections.dataset_store:
        return
    for dataset in service.sections.dataset_store.list_datasets(plan['project_id']):
        if dataset.confirmed_matrix_id != plan['matrix_id']:
            continue
        for entry in dataset.payload.entries:
            key = entry.confirmed_group_id, entry.confirmed_row_id, entry.matrix_step_token
            if affected.get(key) == dataset.revision and entry.confirmed_outcome == 'fail':
                rows[key]['previous_fail'] = True


def _retest_review(rows, limits):
    for key, limit in limits.items():
        row = rows.get(key)
        if not row or row['verified_pass'] or row['verified_fail'] or row['not_applicable']:
            continue
        row['retest_review'] = True
        reason = retest_evidence.SOURCE if row['linked'] else retest_evidence.REVIEW
        _review(row, retest_evidence.INITIAL if limit['dependent'] else reason)


def step_evidence(ws, store, plan, *, drafts=None, linked=None, previous_failures=(), management_events=None,
                  workspace_progress=False):
    """Read engineering evidence. Only the Workspace projection prefers current operator cells to Word."""
    project, matrix = plan['project_id'], plan['matrix_id']
    if drafts is None:
        drafts = ws.store.rows(project, matrix)
    if linked is None:
        linked = ws.store.associated_steps(project, matrix)
    state, comparison = _word(ws, ws.authoring.repository.get(project), plan)
    rows = _worksheet(plan, drafts, linked, comparison=comparison, has_word=comparison is not None,
                      check_file=detail_files(ws, state, store), workspace_progress=workspace_progress)
    if management_events is None:
        management_events = ws.store.management_events(project)
    limits = retest_evidence.completed_steps(management_events, matrix)
    by_key = {step_key(d): d for d in drafts}
    _retire_decisions(rows, by_key, limits)
    _measurements(rows, ws, store, plan, by_key, linked, comparison, limits)
    _retained(rows, ws.authoring, state, plan, comparison, drafts=by_key)
    for key, draft in by_key.items():
        row = rows.get(key)
        # A verified measurement is evidence for the calculation. It cannot
        # sign an unconfirmed, possibly different observation in this cell.
        if (row and row['verified_pass'] and not row['decision'] and not draft.get('measurement_id')
                and ('body_fields' in draft or authored_fields(draft) or draft.get('revocation'))):
            _review(row, 'Check the current result against the measurement before confirming.')
    _retest_review(rows, limits)
    _prior_llcr_failures(rows, limits, ws.authoring, plan)
    unverified = comparison is not None and not comparison.cache[comparison.basis]
    if unverified:
        # One project alert is sufficient for an unreadable legacy table. Do not
        # attach a fabricated issue to every blank step or attest a group Pass.
        for row in rows.values():
            if row['verified_pass']:
                _review(row, _COMPARE)
    return _with_history(rows, previous_failures), unverified
