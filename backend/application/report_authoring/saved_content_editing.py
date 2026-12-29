"""Save editable report content even when a standard template cannot be opened."""
from collections import Counter
from copy import deepcopy
from dataclasses import asdict, replace
from uuid import uuid4

from .delivery_scope import STEP_KEYS, step_key
from .internal_state import persist
from .live import latest
from .project_information import digest
from .results_worksheet import saved_worksheet_content
from .worksheet_adoption import _cells, _key, saved_row_index
from .worksheet_drafts import _target, authored_fields


_TEMPLATE_REQUIRED = 'Restore the approved report template to apply this change.'


def _values(request):
    for item in request['edits']:
        if any(value is not None and name not in {'id', 'text', 'paragraphs', 'rows', 'layout'}
               for name, value in item.items()):
            raise ValueError(_TEMPLATE_REQUIRED)
        paragraphs = item.get('paragraphs')
        value = item.get('text')
        rows = item.get('rows')
        if rows is not None:
            if value is not None or paragraphs is not None:
                raise ValueError('Choose either an existing table or a paragraph change.')
            yield item['id'], 'rows', rows, item.get('layout')
            continue
        if paragraphs is not None:
            if len(paragraphs) != 1 or value is not None and value != paragraphs[0]:
                raise ValueError(_TEMPLATE_REQUIRED)
            value = paragraphs[0]
        if not isinstance(value, str):
            raise ValueError('Choose the existing paragraph and supply its current text.')
        # Empty text clears a paragraph's contents. Its physical position and
        # styles stay in the reviewed region, unlike an explicit deletion.
        yield item['id'], 'text', value, item.get('layout')


def _edit(assets, storage, chapter, request):
    accepted = {'expected_revision', 'chapter_id', 'edits'}
    if chapter is None or any(value for name, value in request.items() if name not in accepted):
        raise ValueError(_TEMPLATE_REQUIRED)
    blocks = {block['id']: block for block in chapter['blocks']}
    updated = storage
    changes = []
    seen = set()
    for block_id, field, value, layout in _values(request):
        block = blocks.get(block_id)
        if (block is None or block_id in seen or block['kind'] != ('paragraph' if field == 'text' else 'table')
                or not block['editable'] or block.get('source_ids', [block_id]) != [block_id]
                or layout is not None and layout != block.get('layout')):
            raise ValueError('Reload the report to review this block before saving.')
        seen.add(block_id)
        updated, new_id = assets.edit_report_block(updated, chapter['id'], block_id, **{field: value})
        if new_id != block_id:
            changes.append((block, block_id, new_id, field, value))
    return updated, changes


def _pending_worksheet(inputs, state):
    pending = {step_key(row): row for row in inputs.editor.get('worksheet', ())}
    matrix = inputs.snapshot[2]
    if matrix:
        index = saved_row_index(saved_worksheet_content(state))
        for draft in inputs.drafts.get('rows', ()):
            if draft.get('measurement_id') or not authored_fields(draft):
                continue
            group, row = _target(matrix, draft)
            entry = index.get(_key(group, row))
            if not entry or _cells(draft) != entry[2]:
                pending.setdefault(step_key(draft), draft)
    return [dict(zip(STEP_KEYS, key, strict=True), kind='worksheet', status='unavailable', reason=_TEMPLATE_REQUIRED)
            for key in pending]


def save_without_template(service, inputs, request_id, fingerprint, authority, guard):
    state = inputs.snapshot[0]
    current = latest(state)
    projection = deepcopy(state.live['content'])
    stored = state.live['document_content']
    layout = stored['regions']
    chapters = {chapter['id']: chapter for chapter in projection['chapters']}
    applied, excluded = [], list(inputs.excluded)
    claims = Counter(edit['request'].get('chapter_id') for _, edit in inputs.chapters)
    evidence = {}
    for index, edit in inputs.chapters:
        request = edit['request']
        chapter = chapters.get(request.get('chapter_id'))
        owner = dict(kind=edit['kind'], index=index)
        try:
            if (edit['kind'] != 'chapter' or edit.get('files') or edit.get('missing_photos')
                    or claims[request.get('chapter_id')] != 1):
                raise ValueError(_TEMPLATE_REQUIRED)
            candidate, changes = _edit(service.assets, layout, chapter, request)
        except ValueError as exc:
            excluded.append(dict(owner, status='unavailable', reason=str(exc)))
            continue
        if not changes:
            continue
        layout = candidate
        remap = {}
        for block, old_id, new_id, field, value in changes:
            block.update(id=new_id, source_ids=[new_id], **{field: value})
            remap[old_id] = [new_id]
        applied.append(dict(owner, chapter=chapter['number'], chapter_id=chapter['id'],
                            chapter_title=chapter['title'], block_remap=remap))
        if chapter['number'] in (1, 2):
            evidence[str(chapter['number'])] = dict(origin='manual', text='\n'.join(
                block['text'] for block in chapter['blocks'] if block['kind'] == 'paragraph'))
    excluded.extend(_pending_worksheet(inputs, state))
    plan = dict(status=('partial' if excluded else 'ready') if applied else ('pending_only' if excluded else 'unchanged'),
                action='update', content_only=True, project_id=state.project_id, revision=state.revision,
                output_id=current.source_id,
                matrix_id=inputs.editor.get('matrix_id'), file_name=current.file_name, input_id=inputs.input_id,
                plan_id=digest([inputs.input_id, applied, excluded]), targets=[], applied=applied, excluded=excluded,
                body_review=[], retained=[], measurements=[], warnings=[], issues=[], word_changed=bool(applied))
    if not applied:
        guard()
        return plan, False
    artifact = replace(current, source_id=uuid4().hex, sha256=digest(layout), created_at=service._now())
    output = dict(output_id=artifact.source_id, artifact=asdict(artifact), base_source_id=state.base_source_id,
                  parent_output_id=current.source_id, status='needs_review', issues=state.outputs[-1]['issues'],
                  operation='incremental_save', evidence=dict(wording=evidence, incremental_save=dict(
                      id=request_id, request=fingerprint, revision=state.revision + 1, authority=authority,
                      plan=plan, content_only=True)))
    projection['source_id'] = artifact.source_id
    stored = dict(stored, source_id=artifact.source_id, source_sha256=artifact.sha256, regions=layout)
    updated = replace(state, outputs=(*state.outputs, output))
    persist(service.live, state, updated, 'Saved report content', check=guard, saved_projection=(projection, stored))
    return plan, False
