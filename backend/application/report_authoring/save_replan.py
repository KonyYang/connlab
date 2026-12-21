"""A rendered plan is an optimistic baseline, never permission to overwrite a new source."""
from collections import defaultdict
import json

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from .delivery_scope import step_key
from .project_information import digest


def authority(service, snapshot, conclusions, drafts, destination, editor, sources):
    """Keep file, project, professional and external source checks outside editable text."""
    state, live, _, original, _ = snapshot
    context, coverage, facts, issue = conclusions
    legacy = ((coverage or {}).get('llcr_dataset'), (coverage or {}).get('llcr_unavailable_reason'))
    location = {k: v for k, v in live.items() if k != 'worksheet_review'}
    store = getattr(service, 'measurement_store', None)
    measurements = []
    if store and context and context.get('matrix_id'):
        measurements = [[(s['id'], s['version']) for s in store.sources(state.project_id, details=False)],
                        [r['request_id'] for r in store.reviews(state.project_id, context['matrix_id'])]]
    # Text inside a sample edit can change. Keep its gallery, external identities,
    # file hashes and source availability bound independently of those paragraphs.
    protected = []
    for edit, signature in zip(editor.get('chapters', ()), sources, strict=True):
        if edit['kind'] in ('sample', 'group'):
            request = dict(edit['request'], edits=[])
            protected.append([dict(edit, request=request), signature[1:] if isinstance(signature, tuple) else signature])
        elif edit['kind'] == 'equipment' and edit['request'].get('equipment_rows') is None:
            # Legacy ID-only edits resolve live catalog fields implicitly. Explicit rows
            # are editable text: the composer separately rechecks every adopted row
            # against its workbook hash, whole certificate and current testing period.
            protected.append(signature)
    return digest([state.project_id, state.revision, state.live, original, location, destination,
                   context, drafts.get('review_token'), drafts.get('blocked'), measurements, legacy,
                   (facts.signature, facts.basis_review, facts.matrix_basis_conflict) if facts else None,
                   issue, protected])


def _rows(inputs):
    rows = {}
    for item in inputs.drafts.get('rows', ()):
        rows[digest(step_key(item))] = [item['version'], digest(item)]
    return rows


def _chapter_outputs(inputs, info):
    # An untouched chapter cannot silently acquire additional targets when a dependency changes.
    applied = defaultdict(list)
    for item in info['applied']:
        # A later cell edit changes the hashed paragraph relocation map. It does
        # not grant another chapter, photo slot or figure reference permission.
        scope = {k: v for k, v in item.items() if k not in ('index', 'block_remap')}
        applied[item['index']].append(digest(scope))
    return {digest(edit): sorted(applied[index]) for index, edit in enumerate(inputs.editor.get('chapters', ()))}


def bind(inputs, info):
    guard = dict(exact=info['plan_id'], authority=inputs.authority, rows=_rows(inputs),
                 targets=sorted(digest(t) for t in info['targets']),
                 chapters=_chapter_outputs(inputs, info))
    info['save_guard'] = json.dumps(guard, sort_keys=True, separators=(',', ':'))
    info['plan_id'] = digest(info['save_guard'])


def _changed_rows(service, inputs, earlier, edits):
    now = _rows(inputs)
    changed = {k for k in set(earlier) | set(now) if now.get(k) != earlier.get(k)}
    by_row = defaultdict(list)
    for edit in edits:
        by_row[digest(step_key(edit))].append(edit)
    if changed != by_row.keys():
        raise Conflict('Worksheet edits changed elsewhere. Compare the latest results before saving.')
    if not changed:
        return changed
    state, _, matrix, _, _ = inputs.snapshot
    if not matrix:
        raise Conflict('The Matrix changed. Reload the report.')
    records = service.repository.worksheet_edits(
        state.project_id, matrix['matrix_id'], [e['request_id'] for e in edits])
    for key, history in by_row.items():
        expected = earlier.get(key, [0])[0]
        for item in history:
            expected += 1
            if item['version'] != expected:
                raise Conflict('Another worksheet version intervened. Compare the saved draft.')
            receipt = records.get(item['request_id'])
            if (not receipt or step_key(receipt) != step_key(item) or receipt['version'] != expected
                    or receipt.get('decision') or receipt.get('measurement_id')):
                raise Conflict('The worksheet edit receipt no longer matches. Check the saved results.')
        if key not in now or now[key][0] != expected:
            raise Conflict('The worksheet changed again. Review the saved results.')
    return changed


def validate_replan(service, inputs, info, replan):
    """Always recompose. Only this window's acknowledged edits may introduce new result writes."""
    if digest(replan['guard']) != replan['plan_id']:
        raise Conflict('Could not verify the previous preview. Reload the report.')
    try:
        old = json.loads(replan['guard'])
        if (old['authority'] != inputs.authority or inputs.editor.get('worksheet')
                or not isinstance(old['rows'], dict) or not isinstance(old['chapters'], dict)):
            raise Conflict('The report, photos or evidence changed. Compare the current sources.')
        changed = _changed_rows(service, inputs, old['rows'], replan['edits'])
        for row in info['targets']:
            if digest(row) in old['targets']:
                continue
            if digest(step_key(row)) not in changed or not row.get('body_only') or row['mode'] != 'write':
                raise Conflict('The result write scope increased. Check the proposed changes.')
        for key, outputs in _chapter_outputs(inputs, info).items():
            if key in old['chapters'] and not set(outputs).issubset(old['chapters'][key]):
                raise Conflict('The chapter write scope increased. Check the proposed changes.')
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise Conflict('Check the previous preview and current report.') from exc
    info['replaces_plan_id'] = replan['plan_id']
