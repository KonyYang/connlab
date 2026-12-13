"""Stage sample images and their sources for one chapter revision."""
from dataclasses import replace
from pathlib import Path
import re

from backend.domain.report_authoring import ReportAuthoringConflict
from .photo_evidence import active_photos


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


def _samples(chapter, edits=()):
    updates = {e['id']: e['rows'] for e in edits if e.get('rows')}
    tables = [updates.get(b['id'], b['rows']) for b in chapter['blocks'] if b['kind'] == 'table']
    tables = [t for t in tables if t and len(t[0]) >= 2 and t[0][0].strip().casefold() == 'description'
              and re.fullmatch(r'part\s*(?:#|number|no\.?)|p/n', t[0][1].strip(), re.I)]
    if len(tables) != 1:
        return {}
    return {n: row for n, row in enumerate(tables[0][1:], 1) if len(row) >= 2 and row[1].strip()}


def show_sample_links(chapter, ancestors):
    active = active_photos(ancestors)
    rows = _samples(chapter)
    for target in chapter.get('sample_photos', []):
        if target.get('slot_id') not in active:
            continue
        assignment = active[target['slot_id']][0]
        if links := assignment.get('sample_rows'):
            target['sample_rows'] = links
            target['links_changed'] = [rows.get(link['row']) for link in links] != assignment.get('linked_values')


def prepare_photos(service, state, context, output, selections, files, chapter, edits):
    if state.delivery and state.delivery.get('status') != 'completed':
        raise ReportAuthoringConflict('Resume the unfinished report save before changing sample photos.')
    indexes = {item['file_index'] for item in selections if item.get('file_index') is not None}
    if indexes != set(range(len(files))):
        raise ValueError('Match every uploaded photo to a sample location.')
    rows = _samples(chapter, edits)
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
        if content is None:
            content = service.assets.read(state.project_id, source)
        images.append(dict(target_id=item['target_id'], content=content, caption=item['caption'],
                           group_caption=item['group_caption']))
        links = item.get('sample_rows', [])
        if (len({link['row'] for link in links}) != len(links)
                or any(link['row'] not in rows or rows[link['row']][1].strip() != link['part'] for link in links)):
            raise ReportAuthoringConflict('The linked sample changed. Check the photo against the sample table.')
        assignments.append(dict(source_id=source.source_id, source_sha256=source.sha256,
                                target_id=item['target_id'], scope='sample_overview',
                                sample_rows=links, linked_values=[rows[link['row']] for link in links],
                                caption=item['caption'], group_caption=item['group_caption']))

    def retain_and_check():
        for _, source in selected:
            if source.source_id in pending:
                service.assets.retain(state.project_id, source, pending[source.source_id])
            service.assets.read(state.project_id, source)

    return state, images, assignments, retain_and_check
