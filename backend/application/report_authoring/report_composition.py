"""Compose one immutable editor snapshot. Never call a command, retain a file or mint a receipt."""
from base64 import b64decode
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from backend.infrastructure.office.report_authoring.chapters import WordChapters

from . import worksheet_publish
from .chapters import _conclusion_text, conclusion_status
from .conclusion_body import body_conflicts
from .conclusion_consistency import result_issues
from .delivery_scope import step_key
from .isolated_preview import _base
from .live import latest
from .preview_rows import pending_edits, working_rows
from .project_information import digest
from .worksheet_adoption import creation_ticket, project_drafts


def _file_digest(photo):
    # A validity check can send the digest instead of retransmitting a large
    # selection. Never trust a supplied digest during the actual projection.
    if 'content' in photo:
        return sha256(b64decode(photo['content'], validate=True)).hexdigest()
    return photo['content_sha256']


def _conclusion_inputs(service, state):
    # A specification edit or a missing retained measurement can invalidate
    # the conclusion even when the Word revision and worksheet are unchanged.
    try:
        context = service.project_context(state.project_id)
        coverage = service.working_coverage(state, context)
        facts = service.read_information(state.project_id, context) if service.read_information else None
        return context, coverage, facts, ''
    except (LookupError, OSError, ValueError) as exc:
        return None, None, None, str(exc) or 'Evidence unavailable.'


def input_identity(service, snapshot, editor, conclusion_inputs=None):
    state, live, plan, _, source_id = snapshot
    source = latest(state) if live['status'] != 'new' else None
    expected = dict(matrix_id=plan['matrix_id'] if plan else None,
                    output_id=source.source_id if source else None, output_sha256=source.sha256 if source else None)
    if (state.revision != editor['expected_revision']
            or any(k in editor and (editor[k] or None) != v for k, v in expected.items())):
        raise Conflict('Report or Matrix changed. Refresh the editor and preview again.')
    external = None
    if edits := editor.get('chapters'):
        from .chapter_projection import chapter_inputs
        external = chapter_inputs(service, state, edits)
        chapters = [dict(e, files=[(p['name'], _file_digest(p)) for p in e.get('files', [])]) for e in edits]
        editor = dict(editor, chapters=chapters)
    _, coverage, facts, problem = conclusion_inputs or _conclusion_inputs(service, state)
    basis = (facts.signature, facts.basis_review, facts.matrix_basis_conflict) if facts else None
    return digest([source_id, editor, external, coverage, basis, problem])


def _conclusions(service, state, data, info, pending, inputs):
    """Check the composed wording against real evidence, never projected signatures."""
    info['body_conflicts'] = []
    try:
        with TemporaryDirectory(prefix='connlab-conclusion-') as folder:
            source = Path(folder) / 'draft.docx'
            source.write_bytes(data)
            chapters = WordChapters().inspect(source)
            matches = [c for c in chapters if c['number'] == 2]
        if not matches:
            return
        if len(matches) > 1:
            raise ValueError('Multiple Conclusions sections require review.')
        context, coverage, facts, problem = inputs
        if problem:
            raise ValueError(problem)
        if pending and info['mode'] == 'working':
            for row in coverage['rows']:
                if step_key(row) in pending:
                    row.update(applied_result_ids=[], status='needs_review',
                               reasons=['Unsaved result. Verify this step before relying on it.'])
        review = conclusion_status(service, state, context, state.outputs[-1] if state.outputs else {},
                                   matches[0], coverage=coverage, info=facts)
        info['body_conflicts'] = body_conflicts(_conclusion_text(matches[0]), chapters, coverage, review)
        if reason := review.get('conflict'):
            info['warnings'].append('Chapter 2 · Check Conclusions against current Chapter 6 evidence. ' + reason)
            scope = review.get('scope') if review['status'] == 'current' else None
            info['issues'] = list(result_issues(coverage, state, facts, scope))
            for item in info['issues'][:3]:
                info['warnings'].append(f"Group {item['group_label']} · Step {item['step_token']} · {item['reason']}")
    except (LookupError, OSError, ValueError) as exc:
        info['warnings'].append(f'Chapter 2 · Unable to verify Conclusions. Review the original. {exc}')


def _chapter_edits(service, state, data, edits, info, rows=()):
    if not edits:
        return data
    from .chapter_projection import project_chapters
    content, warnings = project_chapters(service, state, data, edits, working=info['mode'] == 'working',
                                         projected_rows=rows)
    info['warnings'].extend(warnings)
    info['edits'] = [edit['kind'] for edit in edits]
    return content


def _worksheet_write(ws, state, plan, editor, data, info):
    plan, current, _, result = worksheet_publish._inputs(ws, state.project_id, plan['matrix_id'])
    if current.revision != state.revision or latest(current) != latest(state):
        raise Conflict('The current Word file changed. Reopen the report.')
    manifest, content, _ = worksheet_publish._build(
        ws, current, plan, result, editor.get('token'), None)
    if editor.get('plan_id') and manifest['plan_id'] != editor['plan_id']:
        raise Conflict('The result selection changed. Review the current worksheet.')
    info.update(manifest)
    if not content:
        info['reason'] = 'No confirmed changes to write. Original retained.'
    return content if content is not None else data


def _first_write(ws, state, live, plan, result, data, editor, info):
    ticket = creation_ticket(ws, state, result) if plan else ''
    if (editor.get('worksheet_review', '') != ticket
            or editor.get('creation_review', '') != live.get('creation_review', '')):
        raise Conflict('The creation review changed. Recheck the current draft.')
    info.update(worksheet_review=ticket, creation_review=live.get('creation_review', ''))
    if not plan:
        return data
    content, records, scope = worksheet_publish.creation_projection(ws, state, plan, result, data, ticket)
    if ticket and not records:
        raise Conflict(worksheet_publish.NO_CREATION_MATCH)
    info.update(scope)
    return content


def _project_action(service, state, live, plan, data, result, pending, editor, info):
    ws = service.worksheet()
    edits = editor.get('chapters', [])
    successor = any(e['kind'] == 'revision' and e['request'].get('mode') == 'successor' for e in edits)
    if info['mode'] == 'working':
        rows = []
        if plan and not successor:
            data, rows = working_rows(ws, state, plan, data, result, pending, info)
        return _chapter_edits(service, state, data, edits, info, rows)
    action = info['action']
    if action == 'none':
        info['reason'] = editor.get('reason') or 'No Word update selected. Original retained.'
        return data
    if action in ('worksheet', 'create') and pending:
        raise Conflict('Wait for worksheet changes to save before previewing this write.')
    if action == 'worksheet':
        if not plan or live['status'] != 'current' or edits:
            raise Conflict('Recheck the current worksheet action and Word file.')
        return _worksheet_write(ws, state, plan, editor, data, info)
    if action == 'create':
        if any(e['kind'] not in {'chapter', 'sample', 'tables'} for e in edits):
            raise Conflict('Keep independent photo, equipment and revision actions separate from creation.')
        if live['status'] != 'preparing' or not live.get('can_create'):
            raise Conflict(live.get('message') or 'Prepare the internal draft before previewing creation.')
        data = _chapter_edits(service, state, data, edits, info)
        return _first_write(ws, state, live, plan, result, data, editor, info)
    allowed = {'photos': {'group'}, 'chapter': {'chapter', 'tables', 'sample'}, 'revision': {'revision'}}
    if len(edits) != 1 or edits[0]['kind'] not in allowed.get(action, set()):
        raise Conflict('Check the pending chapter action and preview again.')
    return _chapter_edits(service, state, data, edits, info)


def _explain_retained(plan, result, pending, info):
    """Use the worksheet's current evidence channel, without changing B1 selection."""
    drafts = {step_key(r): r for r in result['rows']}
    professional = {step_key(r) for r in result['blocked']}
    professional.update((g['id'], r['row_id'], r['token'])
                        for g in plan['groups'] for r in g['rows'] if r.get('metrics'))
    for notice in info['excluded']:
        key = step_key(notice)
        saved = drafts.get(key, {})
        if key in pending:
            notice['reason'] = 'Unsaved edit · Word original retained'
        elif key in professional or saved.get('measurement_id'):
            notice['reason'] = 'Professional evidence · use its adoption review'
        elif saved.get('word_reason'):
            notice['reason'] = saved['word_reason']
        elif saved.get('revocation'):
            notice['reason'] = 'Confirmation withdrawn'
        elif (saved.get('decision') or {}).get('outcome') == 'pending':
            notice['reason'] = 'Pending review'
        elif notice['status'] == 'ready':
            notice['reason'] = 'Confirmed · outside this action'


def compose_report(preparation, snapshot, editor):
    service = preparation.authoring
    state, live, plan, _, _ = snapshot
    inputs = _conclusion_inputs(service, state)
    identity = input_identity(service, snapshot, editor, inputs)
    data, info = _base(preparation, snapshot, require_matrix=False)
    info.update(source_mode=info['mode'], mode=editor['mode'], action=editor['action'],
                input_id=identity, warnings=[], edits=[], issues=[])
    pending = {}
    if info['source_mode'] == 'source_only':
        info['action'] = 'none'
        info['warnings'].append(info['reason'] or 'Protected Word original. Changes are excluded.')
    elif not plan:
        if editor.get('worksheet') or editor['action'] == 'worksheet':
            raise Conflict('No confirmed Matrix. Refresh the result worksheet.')
        data = _project_action(service, state, live, plan, data, None, pending, editor, info)
    else:
        ws = service.worksheet()
        result = ws.recover_plan(plan)
        basis = sha256(data).hexdigest() if live['status'] == 'current' else 'none'
        pending = pending_edits(plan, result['rows'], editor.get('worksheet', []), basis)
        data = _project_action(service, state, live, plan, data, result, pending, editor, info)
        if info['mode'] == 'write':
            if info['action'] not in ('worksheet', 'create'):
                if live['status'] == 'current':
                    result = project_drafts(ws, result, state=state)
                # A chapter-only save retains even ready, unrelated worksheet rows.
                ready, excluded = worksheet_publish._scope(plan, result['rows'], '', None)
                info['excluded'] = excluded + [
                    dict(group_id=r['group_id'], row_id=r['row_id'], step_token=r['step_token'], status='ready')
                    for r in ready]
            _explain_retained(plan, result, pending, info)
    _conclusions(service, state, data, info, pending, inputs)
    return data, info
