"""Stage sample images and their sources for one chapter revision."""
from dataclasses import replace
from pathlib import Path

from backend.domain.report_authoring import ReportAuthoringConflict
from .photo_evidence import active_photos
from .sample_grid import sample_cells, sample_ids, sample_rows


MAX_PHOTO_BYTES = 20 * 1024 * 1024
MAX_BATCH_BYTES = 50 * 1024 * 1024


def relocate_mapping(mapping, moved):
    target = mapping.report_target
    if not target or target['part'] != 'word/document.xml' or str(target['paragraph']) not in moved:
        return mapping
    index = moved[str(target['paragraph'])]
    if index is None:
        return replace(mapping, report_target=None, status='pending', confirmed_by='', confirmed_at='')
    return replace(mapping, report_target={**target, 'paragraph': index})


def _links(ancestors):
    """Keep imported Word images linkable without inventing an uploaded source."""
    links = {}
    for output in reversed(list(ancestors)):
        evidence = output.get('evidence', {})
        if 'photo_slot_remap' in evidence:
            links = {new: links[old] for old, new in evidence['photo_slot_remap'].items() if old in links}
        for assignment in evidence.get('assignments', []):
            links[assignment['slot_id']] = assignment
        links.update(evidence.get('sample_links', {}))
    return links


def show_sample_links(chapter, ancestors):
    active = _links(ancestors)
    rows = sample_rows(chapter)
    plan = chapter.get('photo_plan', {})
    group_items = [p for g in plan.get('groups', []) for p in g['photos']]
    for target in chapter.get('sample_photos', []) + group_items:
        assignment = active.get(target.get('slot_id'), {})
        if links := assignment.get('sample_rows'):
            target['sample_rows'] = links
            target['links_changed'] = [rows.get(link['row']) for link in links] != assignment.get('linked_values')


def record_sample_links(evidence, chapter, edits, ancestors):
    """A table-only edit must not silently transfer a link to the next row."""
    if not any(edit.get('sample_grid') for edit in edits):
        return
    before = sample_ids(chapter)
    after = {ident: row for row, ident in sample_ids(chapter, edits).items()}
    old_rows, new_rows = sample_rows(chapter), sample_rows(chapter, edits)
    old_cells, new_cells = sample_cells(chapter), sample_cells(chapter, edits)
    for slot_id, assignment in _links(ancestors).items():
        old = assignment.get('sample_rows') or []
        if not old:
            continue
        links, values = [], []
        for link, value in zip(old, assignment['linked_values'], strict=True):
            index = after.get(before.get(link['row']))
            if index is not None:
                links.append({**link, 'row': index})
                # Preserve a previous warning and flag edits to retained cell values.
                # Adding, moving or hiding a column alone is not a sample change.
                prior = old_cells.get(link['row'], {})
                current = new_cells.get(index, {})
                same = value == old_rows.get(link['row']) and all(
                    prior[key] == current[key] for key in prior.keys() & current.keys())
                values.append(new_rows[index] if same else value)
        if links != old or values != assignment['linked_values']:
            evidence.setdefault('sample_links', {})[slot_id] = dict(sample_rows=links, linked_values=values)


def _validate_links(item, rows):
    links = item.get('sample_rows', [])
    if (len({link['row'] for link in links}) != len(links)
            or any(link['row'] not in rows or rows[link['row']][1].strip() != link['part'] for link in links)):
        raise ReportAuthoringConflict('The linked sample changed. Check the photo against the sample table.')
    return dict(sample_rows=links, linked_values=[rows[link['row']] for link in links])


def _prepare_plan(service, state, context, output, plan, files, chapter, edits, staged_photos):
    if 'photo_plan' not in chapter:
        raise ValueError('Review the existing photos and labels in Word before changing the layout.')
    photo_items = [item for group in plan['groups'] for item in group['photos']]
    retained = {item['slot_id'] for item in photo_items if item.get('slot_id')}
    replaced = {p['slot_id'] for p in chapter['sample_photos'] if p.get('slot_id')} - retained
    uploads = [dict(item, target_id=item.get('replaced_slot_id') or f'new-{g}-{i}', group_caption=group['caption'])
               for g, group in enumerate(plan['groups']) for i, item in enumerate(group['photos'])
               if not item.get('slot_id')]
    state, images, assignments, check = _prepare_uploads(
        service, state, context, output, uploads, files, chapter, edits, replacing=replaced,
        staged_photos=staged_photos)
    rows = sample_rows(chapter, edits)
    generated = iter(zip(images, assignments, strict=True))
    groups, decisions = [], []
    for group in plan['groups']:
        photos = []
        for item in group['photos']:
            if item.get('slot_id'):
                photos.append(item)
                decisions.append(_validate_links(item, rows))
            else:
                image, assignment = next(generated)
                photos.append({**image, 'replaced_slot_id': item.get('replaced_slot_id'),
                               'rotation_degrees': item.get('rotation_degrees', 0)})
                decisions.append(assignment)
        groups.append({**group, 'photos': photos})
    return state, {'groups': groups}, decisions, check


def record_sample_photos(evidence, assignments, result, *, group=False):
    remap = result['remap']
    links = {remap[s]: value for s, value in evidence.pop('sample_links', {}).items() if s in remap}
    uploaded = []
    for assignment, slot_id in zip(assignments, result['slot_ids'], strict=True):
        if 'source_id' in assignment:
            uploaded.append({**assignment, 'slot_id': slot_id})
        elif not group:
            links[slot_id] = assignment
    if links:
        evidence['sample_links'] = links
    if result.get('slot_changes'):
        evidence['sample_slot_changes'] = result['slot_changes']
    if result.get('block_remap'):
        evidence['block_remap'] = result['block_remap']
    evidence.update(assignments=uploaded, photo_slot_remap=remap, paragraph_remap=result['paragraph_remap'])


def prepare_photos(service, state, context, output, selections, files, chapter, edits, *, staged_photos=None):
    if state.delivery and state.delivery.get('status') != 'completed':
        raise ReportAuthoringConflict('Resume the unfinished report save before changing sample photos.')
    if isinstance(selections, dict):
        return _prepare_plan(service, state, context, output, selections, files, chapter, edits, staged_photos)
    return _prepare_uploads(service, state, context, output, selections, files, chapter, edits,
                            staged_photos=staged_photos)


def _prepare_uploads(service, state, context, output, selections, files, chapter, edits, *,
                     replacing=None, staged_photos=None):
    indexes = {item['file_index'] for item in selections if item.get('file_index') is not None}
    if indexes != set(range(len(files))):
        raise ValueError('Match every uploaded photo to a sample location.')
    rows = sample_rows(chapter, edits)
    pending = {}
    selected = []
    total = 0
    for item in selections:
        index = item.get('file_index')
        if index is None:
            source = service._source(state, item['source_id'])
        else:
            name, content = files[index]
            source = service._source_candidate(state, context, 'photo', name, content, '')
            if source is None:
                source = next(s for s in reversed(state.sources)
                              if service._source_family(s) == ('photo', name.casefold(), ''))
            else:
                # Reuse a renamed copy only if it does not replace a named version.
                origins = {service._source_family(s): s for s in state.sources if s.role == 'photo'}
                alias = next((s for s in origins.values() if s.sha256 == source.sha256), None)
                if alias and service._source_family(source) not in origins:
                    source = alias
                else:
                    prior = origins.get(service._source_family(source))
                    if prior and staged_photos and prior.source_id in staged_photos:
                        raise ValueError('This filename already identifies a different selected photo. Rename it.')
                    state = service._with_source(state, source)
                    pending[source.source_id] = content
        if source.role != 'photo' or Path(source.file_name).suffix.lower() not in {'.png', '.jpg', '.jpeg'}:
            raise ValueError('Select a retained project photo or upload a PNG or JPEG.')
        total += source.size_bytes
        if source.size_bytes > MAX_PHOTO_BYTES or total > MAX_BATCH_BYTES:
            raise ValueError('Use photos up to 20 MB each and 50 MB in total.')
        selected.append((item, source))

    latest = {service._source_family(s): s.source_id for s in state.sources}
    if pending:
        if replacing is None:
            replacing = {item['target_id'] for item in selections}
        active = active_photos(service.document_review._ancestors(state, output))
        for slot, (assignment, _, _) in active.items():
            if slot in replacing:
                continue
            old = service._source(state, assignment['source_id'])
            if latest[service._source_family(old)] in pending:
                raise ValueError(f'{old.file_name} is still used at {slot}. Rename the new photo or replace all affected photos together.')
    images, assignments = [], []
    for item, source in selected:
        if latest[service._source_family(source)] != source.source_id:
            raise ValueError('Choose the latest photo version. Give different photos distinct filenames.')
        content = pending.get(source.source_id)
        if content is None and staged_photos:
            content = staged_photos.get(source.source_id)
        if content is None:
            content = service.assets.read(state.project_id, source)
        if staged_photos is not None:
            staged_photos[source.source_id] = content
        images.append(dict(target_id=item['target_id'], content=content, caption=item['caption'],
                           group_caption=item['group_caption']))
        assignments.append(dict(source_id=source.source_id, source_sha256=source.sha256,
                                target_id=item['target_id'], scope='sample_overview',
                                **_validate_links(item, rows),
                                caption=item['caption'], group_caption=item['group_caption']))

    def retain_and_check():
        for _, source in selected:
            if source.source_id in pending:
                service.assets.retain(state.project_id, source, pending[source.source_id])
            service.assets.read(state.project_id, source)

    return state, images, assignments, retain_and_check
