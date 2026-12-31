"""Internal chapter and row data, kept alongside the immutable layout/attachment package."""
import json


def current_record(state):
    """Keep the current fields and their sources, without retaining prior documents."""
    from .delivery_scope import step_key
    from .document_review import _region_history
    from .llcr_projection import current_dataset_receipt
    from .photo_evidence import active_photos
    from .sample_photos import _links
    from .service import ReportAuthoringService

    previous, edit = state.outputs[-2:]
    before, changes = previous.get('evidence', {}), edit.get('evidence', {})
    facts = {**before, **changes}
    for key in ('initial_template', 'incremental_save', 'target_blocks', 'affected_chapters',
                'chapter', 'chapter_title', 'figure_remap', 'paragraph_remap', 'figure_result_changes'):
        if key not in changes:
            facts.pop(key, None)
    for key in ('wording', 'wording_templates'):
        if key in changes:
            facts[key] = {**before.get(key, {}), **changes[key]}
    if changes.get('conclusion_edited') and not changes.get('conclusion_review'):
        facts.pop('conclusion_review', None)
    elif previous.get('conclusion_review') and 'conclusion_review' not in changes:
        facts['conclusion_review'] = previous['conclusion_review']

    # A manual cell replaces any former signed credit for that same step.
    rows = ('worksheet_rows', 'worksheet_body')
    touched = {step_key(row) for key in rows for row in changes.get(key, ())}
    if touched:
        for key in rows:
            facts[key] = [row for row in before.get(key, ()) if step_key(row) not in touched]
            facts[key].extend(changes.get(key, ()))
    if any(key in changes for key in ('assignments', 'sample_links', 'photo_slot_remap')):
        photos = active_photos((edit, previous))
        facts['assignments'] = [dict(a, slot_id=k) for k, (a, _, _) in photos.items()]
        facts['photo_matrices'] = {k: matrix for k, (_, _, matrix) in photos.items()}
        facts['applied_photo_slots'] = [slot for _, slot, _ in photos.values() if slot]
        facts['sample_links'] = _links((edit, previous))
        for key in ('photo_slot_remap', 'sample_slot_changes'):
            facts.pop(key, None)
    record = dict(edit, evidence=facts)
    record.pop('parent_output_id', None)
    decisions, applied = _region_history([edit, previous])
    if decisions:
        record['region_decisions'] = list(decisions.values())
    for key in ('paragraph_remap', 'applied_region_index', 'applied_regions'):
        facts.pop(key, None)
    if applied:
        facts['applied_regions'] = list(applied.values())
    if state.results:
        active, used = ReportAuthoringService._result_adoptions(state, track_history=True)
        visible = ReportAuthoringService.active_result_ids(state, include_retained_regions=True)
        facts.update(current_result_ids=active, disclosure_only_ids=[i for i in visible if i not in active],
                     withdrawn_result_ids=sorted(used.difference(active)))
    if receipt := current_dataset_receipt(previous, edit, state.results):
        facts['current_dataset'] = receipt
    return record


def project_content(service, state, artifact, data):
    from backend.infrastructure.office.report_authoring.chapters import WordChapters
    path = service.assets.path(state.project_id, artifact)
    chapters, numbers = WordChapters().report_outline(path, data)
    # Persist parsed business content independently of any export location. Complex
    # objects remain in the retained package, never round-tripped through plain text.
    payload = dict(schema=1, source_id=artifact.source_id, chapters=chapters, numbers=numbers)
    try:
        groups, contexts = service.read_worksheet(data)
    except (LookupError, ValueError):
        payload['results_unavailable'] = True
    else:
        payload.update(groups=groups, contexts=[[list(k), v] for k, v in contexts.items()])
    return json.loads(json.dumps(payload, ensure_ascii=False))


def chapters(state):
    from copy import deepcopy
    content = state.live['content']
    if content['source_id'] != state.outputs[-1]['output_id']:
        raise ValueError('The internal document version changed. Reload this report.')
    return deepcopy(content['chapters']), list(content['numbers'])
