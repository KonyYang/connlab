"""Resolve explicit links by retained source or unique table content, never by display number."""
from collections import Counter
import re

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from .detail_outcomes import detail_complete, detail_summary, mentions
from .measurement_sources import source_index
from .photo_evidence import active_photos
from .project_information import digest
from .worksheet_drafts import _target

_TITLE = re.compile(r'(?i)^Table\s+(\d+)(?:[.:：)\-–— ]+(.+))?$')
_FILES = {'photo', 'temperature', 'cr', 'mechanical', 'evidence', 'tools_result_package', 'acceptance'}


def _tables(chapters):
    for chapter in chapters:
        blocks = chapter['blocks']
        for index, block in enumerate(blocks):
            if block['kind'] != 'table' or not block.get('rows') or not block['rows'][0]:
                continue
            rows = block['rows']
            first = _TITLE.fullmatch(rows[0][0].strip())
            if first:
                rows = [[first[2] or '', *rows[0][1:]], *rows[1:]]
            elif index and blocks[index - 1]['kind'] == 'paragraph':
                first = _TITLE.fullmatch(blocks[index - 1].get('text', '').strip())
            if first and any(c.strip() for row in rows for c in row):
                # The old number cannot identify a new table. Ambiguity or a change of
                # underlying data requires an explicit re-selection.
                title = ' '.join((first[2] or '').split()).casefold()
                yield dict(kind='table', id=digest(['table', title, rows]), label='Table ' + first[1])


def _figures(state, chapters):
    from .save_parts import original_photos
    active = active_photos(reversed(state.outputs))
    numbered = original_photos(chapters)
    for chapter in chapters:
        for source in [chapter, *chapter.get('result_photos', ())]:
            plan = source.get('photo_plan')
            if not plan:
                continue
            photos = (p for g in plan['groups'] for p in g['photos'])
            for number, photo in enumerate(photos, plan['start']):
                retained = active.get(photo.get('slot_id'))
                if retained and number in numbered and retained[0].get('source_id'):
                    yield dict(kind='figure', id=retained[0]['source_id'], label=f'Fig. {number}')


def catalog(state, measurements, *, chapters=None):
    if chapters is None:
        chapters = (state.live or {}).get('content', {}).get('chapters', ())
    numbered = [*_tables(chapters), *_figures(state, chapters)]
    ids = Counter((r['kind'], r['id']) for r in numbered)
    labels = Counter(r['label'] for r in numbered)
    result = [r for r in numbered if ids[r['kind'], r['id']] == 1 and labels[r['label']] == 1]
    retained = {(s.role, s.file_name.casefold(), s.source_locator): s for s in state.sources if s.role in _FILES}
    for source in retained.values():
        result.append(dict(kind='source', id=source.source_id,
                           label=f'{source.role.title()} · {source.file_name}'))
    if measurements:
        _, files = source_index(measurements.sources(state.project_id, details=False))
        for source in files.values():
            if source['current']:
                result.append(dict(kind='source', id='measurement-' + source['id'],
                                   label='Measurement · ' + source['name']))
    return result


def available(ws, store, project, request):
    _target(ws._plan(project, request['matrix_id']), request)
    return dict(references=catalog(ws.authoring.repository.get(project), store))


def resolve_references(options, entries):
    by_key = {(r['kind'], r['id']): r['label'] for r in options}
    for i, entry in enumerate(entries, 1):
        resolved, seen = [], set()
        for reference in entry.get('references', ()):
            key = reference['kind'], reference['id']
            section = reference.get('section', '').strip()
            if key not in by_key:
                raise Conflict(f'Execution detail {i} has a changed or ambiguous reference. Select it again.')
            if (key, section) in seen:
                raise ValueError(f'Execution detail {i} repeats the same reference and stage.')
            seen.add((key, section))
            resolved.append(dict(reference, label=by_key[key], section=section))
        if resolved:
            entry['references'] = resolved


def has_references(drafts):
    return any(item.get('references') for row in drafts for item in row.get('execution_details', ()))


def check_manual_numbers(item, earlier, *, persist=False):
    """Keep the last acknowledged number until its literal text is corrected or unlinked."""
    labels = {(r['kind'], r['id']): r['label'] for r in earlier if r['kind'] != 'source'}
    problems = []
    for ref in item.get('references', ()):
        prior = labels.get((ref['kind'], ref['id']))
        if not prior or prior == ref['label']:
            continue
        if any(mentions(item.get(field, ''), prior) for field in ('result', 'comment', 'description', 'requirement')):
            problems.append(prior + ' → ' + ref['label'])
            if persist:
                # Store the last approved label on the same stable object. On read the
                # current label is projected again, even after an unrelated autosave.
                ref['label'] = prior
    if problems:
        item['issue'] = 'Check the earlier number in the manual text. ' + ', '.join(dict.fromkeys(problems))
        if not item.get('exclusion_reason'):
            item['outcome'] = 'review'
        return True
    return False


def refresh_references(ws, project, drafts):
    """Reassess explicit links in a read projection only, leaving ordinary rows on their fast path."""
    if not has_references(drafts):
        return
    service = ws.authoring
    options = catalog(service.repository.get(project), service.measurement_store)
    for draft in drafts:
        children = draft.get('execution_details', ())
        if not any(row.get('references') for row in children):
            continue
        for item in children:
            links = item.get('references')
            if not links:
                continue
            try:
                resolve_references(options, [item])
            except (Conflict, ValueError):
                item['issue'] = 'A linked table, figure or source changed. Review its link or choose a new one.'
                if not item.get('exclusion_reason'):
                    item['outcome'] = 'review'
            else:
                check_manual_numbers(item, links)
        draft['detail_summary'] = detail_summary(children)
        draft['done'] = detail_complete(draft['detail_summary'])
