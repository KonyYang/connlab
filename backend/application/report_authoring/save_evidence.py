"""Server-only evidence for the exact document that survived the composition retries."""
from dataclasses import replace

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from backend.infrastructure.office.report_authoring.chapters import WordChapters

from .delivery_scope import step_key
from .sample_photos import relocate_mapping
from .worksheet_adoption import _cells, _digest, _index
from .worksheet_publish import _guard


def _coordinates(original, changes):
    """Paragraph and figure maps are sparse. Preserve deletions across later insertions."""
    combined = dict(changes)
    for key, current in original.items():
        combined[key] = changes.get(str(current), current) if current is not None else None
    return {key: value for key, value in combined.items() if key != str(value)}


def _move_photos(evidence, edit):
    # A slot map, unlike a paragraph map, is complete: omission means removal.
    moved = edit['photo_slot_remap']
    old = evidence.get('photo_slot_remap', {key: key for key in moved})
    evidence['photo_slot_remap'] = {key: moved[slot] for key, slot in old.items() if slot in moved}
    for key, slot in old.items():
        for field, values in edit.get('sample_slot_changes', {}).get(slot, {}).items():
            changes = evidence.setdefault('sample_slot_changes', {}).setdefault(key, {})
            if field in changes and changes[field][1] != values[0]:
                raise Conflict('The original photo changed during report composition.')
            changes[field] = [changes.get(field, values)[0], values[1]]
    if 'sample_links' in evidence:
        evidence['sample_links'] = {moved[k]: v for k, v in evidence['sample_links'].items() if k in moved}
    for key in ('assignments', 'applied_photo_slots'):
        for item in evidence.get(key, ()):
            if item['slot_id'] not in moved:
                raise Conflict('A later chapter removed a selected photograph.')
            item['slot_id'] = moved[item['slot_id']]
    for group in evidence.get('result_groups', ()):
        if not set(group['slot_ids']) <= moved.keys():
            raise Conflict('A later chapter changed a selected Group photograph.')
        group['slot_ids'] = [moved[key] for key in group['slot_ids']]


def _verify_photos(service, path, evidence):
    if groups := evidence.get('result_groups'):
        chapters = [c for c in WordChapters().inspect(path) if c['number'] == 6]
        for group in groups:
            matches = [g for c in chapters for g in c.get('result_photos', ())
                       if g['group_label'] == group['group_label']]
            if len(chapters) != 1 or len(matches) != 1 or matches[0].get('issue') or not matches[0].get('photo_plan'):
                raise Conflict('Cannot verify the final Group photograph location.')
            slots = [p['slot_id'] for g in matches[0]['photo_plan']['groups'] for p in g['photos']]
            if slots != group['slot_ids']:
                raise Conflict('Group photo order changed in the final report.')
    # Re-read all assignments at their final coordinates after the last insertion.
    # EXIF correction can normalize an upload. Compare the embedded media from
    # the first successful readback, not the original retained file's digest.
    expected = {s['slot_id']: s['media_sha256'] for s in evidence.get('applied_photo_slots', ())}
    service.check_photo_slots(path, evidence)
    if expected != {s['slot_id']: s['media_sha256'] for s in evidence.get('applied_photo_slots', ())}:
        raise Conflict('The final Word photograph differs from its reviewed insertion.')
    if groups and len(groups) == 1:
        evidence['result_group'] = groups[0]


def _merge_chapters(plans):
    """Keep the established keys consumed by review, sample links, coverage and revision history."""
    evidence, chapters = {}, []
    for plan in plans:
        edit = plan.evidence
        number = edit.get('chapter', 7 if 'report_ids' in edit else None)
        chapters.extend(edit.get('affected_chapters', [number]))
        if 'photo_slot_remap' in edit:
            _move_photos(evidence, edit)
        for key, value in edit.items():
            if key in {'chapter', 'affected_chapters', 'block_remap',
                       'sample_slot_changes', 'photo_slot_remap'}:
                continue
            if key in {'figure_remap', 'paragraph_remap'}:
                evidence[key] = _coordinates(evidence.get(key, {}), value)
            elif key == 'result_group':
                evidence.setdefault('result_groups', []).append(dict(value))
            elif key in {'assignments', 'applied_photo_slots'}:
                evidence.setdefault(key, []).extend(dict(a) for a in value)
            elif key in {'wording', 'sample_links', 'wording_templates'}:
                evidence.setdefault(key, {}).update(value)
            elif key in {'figure_result_changes', 'target_blocks', 'method_sources', 'table_wording', 'worksheet_rows', 'worksheet_body'}:
                evidence.setdefault(key, []).extend(value)
            elif key != 'chapter_title' or len(plans) == 1:
                evidence[key] = value
    if chapters:
        evidence['affected_chapters'] = list(dict.fromkeys(chapters))
        if len(evidence['affected_chapters']) == 1:
            evidence['chapter'] = chapters[0]
    return evidence


def _verified_rows(service, data, previous, records, targets):
    """Never infer ownership from Word. Move only an existing receipt or an actual B1 decision."""
    if not previous and not records:
        return []
    index = _index(*service.read_worksheet(data))
    rows = {step_key(row): row for row in previous}
    for record, target in zip(records, targets, strict=True):
        if step_key(record) != step_key(target):
            raise Conflict('The final worksheet selection changed.')
        rows[step_key(record)] = dict(record, result=target['result'], comment=target['comment'])
    for row in rows.values():
        entry = index.get((row['label'], row['step_token']))
        if not entry or entry[2] != _cells(row) or _digest(entry[:2]) != row['context']:
            raise Conflict('The final Word row differs from its reviewed result or conditions.')
    return list(rows.values())


class Publication:
    """Transient handoff only. No callbacks, upload bodies or generated IDs enter the public plan."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.state, self.evidence = None, {}
        self._plans, self._guard = (), None

    def take(self, proposed):
        self.state, self.evidence = proposed.state, proposed.evidence
        self._plans, self._guard = proposed._plans, proposed._guard

    def chapters(self, service, path, plans):
        self._plans = tuple(plans)
        self.evidence = _merge_chapters(plans)
        _verify_photos(service, path, self.evidence)

    def finish(self, service, inputs, data, records, targets):
        state, _, matrix, _, _ = inputs.snapshot
        self.state = self._plans[-1].state if self._plans else state
        if moved := self.evidence.get('paragraph_remap'):
            self.state = replace(self.state, mappings=tuple(relocate_mapping(m, moved) for m in self.state.mappings))
        previous = self.evidence.pop('worksheet_rows', ())
        for row in _verified_rows(service, data, [*previous, *self.evidence.pop('worksheet_body', ())],
                                  records, targets):
            kind = 'worksheet_rows' if 'signature' in row else 'worksheet_body'
            self.evidence.setdefault(kind, []).append(row)
        if matrix:
            self._guard = _guard(service.worksheet(), matrix, inputs.drafts['rows'])

    def verify(self):
        if self.state is None:
            raise Conflict('No verified report candidate.')
        if self._guard:
            self._guard()
        for plan in self._plans:
            plan.revalidate()
            if plan.before_commit:
                plan.before_commit()

    def retain(self):
        if self.state is None:
            raise Conflict('No verified report candidate.')
        for plan in self._plans:
            if plan.retain:
                plan.retain()
