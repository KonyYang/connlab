"""Compare the exact Word copy with current project facts before delivery."""
from collections import Counter
from hashlib import sha256

from .chapters import _unfilled
from .matrix_evidence import word_step
from .product_models import model_differences
from .purpose_wording import PENDING
from .wording_workflow import text_of
from .project_information import digest, last_sync
from backend.domain.report_authoring import ReportAuthoringConflict
from backend.infrastructure.office.report_authoring.project_word import prepare_word


def _chapter(change):
    key = change['id']
    if key.startswith('header.'):
        return 0
    if key == 'purpose':
        return 1
    if key.startswith('matrix:'):
        return {'matrix:4': 4, 'matrix:5': 5}.get(key, 6)
    return 3


def _in_scope(item, scope):
    if scope['kind'] != 'interim' or not item.get('group_label'):
        return True
    group, token = word_step(item['group_label'], item.get('step_token') or '')
    return any(g == group and (not token or t == token)
               for g, t in (word_step(s['group_label'], s['step_token']) for s in scope['steps']))


def _item(key, chapter, label, current='', proposed='', *, blocking=True):
    return dict(id=key, chapter=chapter, label=label, current=current, proposed=proposed,
                blocking=blocking, reason='')


def _differences(plan, scope):
    # A method change can propose an identical, still-empty result row. Explain
    # the affected step beside the method instead of asking twice about it.
    affected = {c['id']: f"Group {c['group_label']} / Step {c['step_token']}"
                for c in plan['changes'] if c.get('step_token') and c.get('invalidates_results')
                and not c.get('blocking') and _in_scope(c, scope)}
    linked = set()
    for change in plan['changes']:
        if change['id'] == 'matrix:5':
            linked.update(change.get('requires', []))
    for change in plan['changes']:
        number = _chapter(change)
        if not _in_scope(change, scope):
            continue
        if change['id'] in linked and change['id'] in affected and change['current'] == change['proposed']:
            continue
        for field in change.get('fields') or [change]:
            hard = (field.get('blocking', False) or change['id'].endswith('.report_number')
                    or (number == 6 and change.get('invalidates_results', False)
                        and 'blocking' not in change))
            label = field['label']
            steps = [affected[k] for k in field.get('requires', []) if k in affected]
            if steps:
                label += ' · Check ' + ', '.join(steps)
            if field['id'] in affected:
                label = affected[field['id']] + ' · Verify that the recorded results still apply to the Chapter 5 method'
            yield _item(field['id'], number, label, field['current'], field['proposed'], blocking=hard)
    for issue in plan.get('blocking_issues', []):
        if _in_scope(issue, scope):
            yield _item('layout-' + digest(issue), issue['chapter'], issue['message'])


def _wording_checks(sections, information):
    for model, references in model_differences(sections):
        yield _item(f'product-model-{model}', 2, 'Check the product model in Conclusions.',
                    f'Conclusions · {model}', references, blocking=False)
    for section in sections:
        number = section['number']
        if number not in (1, 2):
            continue
        missing = _unfilled(section)
        current = text_of(section)
        if number == 1 and PENDING.casefold() in current.casefold():
            missing.append(PENDING)
        if missing:
            yield _item(f'unfilled-{number}', number, f'Complete the Chapter {number} fields before delivery.',
                        ', '.join(missing))
        if number == 1 and getattr(information, 'basis_review', ''):
            # A filename is a hint. A contradictory Matrix number or revision
            # needs reconciliation at source, not a wording-equivalence waiver.
            hard = information.matrix_basis_conflict
            label = ('Resolve the specification mismatch in Basic Information or the Matrix.'
                     if hard else 'Check the test basis against the original documents.')
            if missing and not hard:
                label = 'Complete the Purpose fields before recording the test basis.'
            yield _item('specification-basis', 1, label, current, information.basis_review,
                        blocking=hard or bool(missing))


def valid_usage(item, reason):
    from backend.domain.report_equipment import test_period
    window = item.get('usage_window')
    if not window:
        return True
    actual, _, source = reason.partition('|')
    dates = test_period(actual)
    return bool(dates and window[0] <= dates[0].isoformat() <= dates[1].isoformat() <= window[1]
                and _specific(source))


def _specific(value):
    token = ''.join(c for c in value.casefold() if c.isalnum())
    return len(token) > 1 and token not in {
        'ok', 'na', 'none', 'tbd', 'checked', 'verified', 'approved', 'reviewed', 'confirmed',
        '确认', '已确认', '已核对', '已检查', '已审核'}


def _valid_reason(key, reason):
    if not key.startswith('product-model-'):
        return bool(reason.strip())
    source, _, explanation = reason.partition('|')
    fields = [''.join(c for c in value.casefold() if c.isalnum()) for value in (source, explanation)]
    return fields[0] != fields[1] and all(_specific(field) for field in fields)


def compare(state, output, path, information, scope, sections, *, release_items=()):
    chapters = [section['number'] for section in sections]
    previous = last_sync(state)
    structured = bool(previous.get('template') or set(chapters).intersection({4, 5}))
    items, notices = list(_wording_checks(sections, information)), []
    items.extend(release_items)
    for number, count in Counter(chapters).items():
        if number in range(1, 9) and count > 1:
            items.append(_item(f'duplicate-{number}', number,
                               f'Multiple Chapter {number} headings found. Resolve the duplicate sections in Word.'))
    template_hash = None
    if information:
        if information.basis_review and 1 not in chapters:
            items.append(_item('specification-basis', 1, 'Locate Chapter 1 and verify the test basis.',
                               proposed=information.basis_review))
        template = information.template if structured else None
        try:
            from .report_facts import discrepancies, wrong_numbers
            from backend.infrastructure.office.report_authoring.word_headers import document_numbers
            for number in wrong_numbers(information.report, document_numbers(path)):
                items.append(_item('identity-' + number, 0, 'Correct the report number in the header or footer.',
                                   number, information.report.report_number))
            for chapter, note in dict.fromkeys(discrepancies(sections, information.report)):
                items.append(_item('fact-' + digest([chapter, note]), chapter, note, blocking=False))
            notices.extend(information.application_notes)
            if template:
                template_hash = sha256(template.read_bytes()).hexdigest()
            plan = prepare_word(path, template, None, information.report, 'update', None,
                                previous.get('baseline', {}))
            if template and sha256(template.read_bytes()).hexdigest() != template_hash:
                raise ReportAuthoringConflict('The approved template changed during comparison. Check again.')
            if structured:
                notices.extend(plan['field_warnings'])
                from .document_review import ReportDocumentReview
                from .table_comparison import retained, retained_wording
                kept = retained(ReportDocumentReview._ancestors(state, output))
                items.extend(i for i in _differences(plan, scope)
                             if not retained_wording(i, information.table_signature, kept)
                             if not (information.basis_review and i['id'] == 'purpose' and not i['blocking']))
                for number in (1, 2, 3, 4, 5, 6):
                    if number not in chapters:
                        items.append(_item(f'missing-{number}', number, f'Locate or restore Chapter {number} in Word.'))
            else:
                # Older same-project reports may have no numbered sequence or methods.
                # Keep their exact-content and visual checks, and still enforce identity.
                items.extend(i for i in _differences(plan, scope) if i['id'].endswith('.report_number'))
                notices.append('No standard Chapter 4 or 5 was identified. Check the sequence, methods and requirements in Word during retained-content review.')
        except (OSError, ValueError) as exc:
            items.append(_item('unreadable', None, f'Cannot compare the working report. Check the template and Word layout. {exc}'))
    stamp = digest([output['artifact']['sha256'], information and information.signature, template_hash,
                    scope['scope_id'], items, notices])
    saved = output.get('consistency_reviews', {}).get(scope['scope_id'], {})
    reasons = saved.get('reasons', {}) if saved.get('sha256') == stamp else {}
    for item in items:
        reason = reasons.get(item['id'], '')
        if not item['blocking'] and _valid_reason(item['id'], reason) and valid_usage(item, reason):
            item['reason'] = reason
    return {'sha256': stamp, 'items': items, 'notices': notices}


def confirm(delivery, project_id, request):
    service = delivery.authoring
    state, _ = service._editable(project_id, request['expected_revision'])
    output = service._current_output(state, request['output_id'])
    preview = delivery.preview(project_id, request)
    check = preview['consistency']
    if check['sha256'] != request['consistency_sha256']:
        raise ReportAuthoringConflict('The report comparison changed. Review the current differences again.')
    expected = {i['id'] for i in check['items'] if not i['blocking']}
    reasons = {d['id']: d['reason'].strip() for d in request['decisions']}
    if (not reasons or set(reasons) != expected or len(reasons) != len(request['decisions'])
            or not all(reasons.values())):
        raise ValueError('Give a reason for each equivalent difference. Resolve blocking conflicts in the report or Matrix.')
    if not all(valid_usage(item, reasons[item['id']]) for item in check['items'] if not item['blocking']):
        raise ValueError('Record the equipment usage dates within testing and calibration and cite the certificate or log.')
    if not all(_valid_reason(key, reason) for key, reason in reasons.items()):
        raise ValueError('Cite the supporting document and explain the verified model difference in Chapter 2.')
    records = dict(output.get('consistency_reviews', {}))
    records[preview['scope']['scope_id']] = dict(sha256=check['sha256'], reasons=reasons, confirmed_at=service._now())
    return service.document_review._save_output(state, output, consistency_reviews=records)
