"""Bind note changes to the selected Word edition and, for Group notes, the actual Matrix identity."""
from hashlib import sha256

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from backend.infrastructure.office.report_authoring.report_notes import write_notes
from .group_photos import bind_groups


def _scope(matrix, group):
    return 'G' + sha256(f'{matrix}/{group}'.encode()).hexdigest()[:16]


def projects_current_steps(service, state, context):
    from .internal_state import blank_result_grid
    return bool(context.get('matrix_id') and blank_result_grid(state)
                and service.worksheet().matrices.is_current_copy(context['matrix_id']))


def check_note_groups(chapter, context, *, generated=False):
    bind_groups(chapter, context)
    tables = {int(b['id'].split('-')[0]): b for b in chapter['blocks'] if b['kind'] == 'table'}
    for group in chapter.get('result_photos', []):
        group_id = group.get('group_id')
        if not group_id or 'grid_index' not in group:
            continue
        scope = _scope(context.get('matrix_id'), group_id)
        expected = [s['step_token'] for s in context.get('steps', []) if s['group_id'] == group_id]
        table = tables.get(group['grid_index'])
        tokens = [row[0].strip() for row in table['rows'][1:] if row] if table else []
        # A group note belongs to the group, even when the generated empty grid
        # still shows the old sequence. A hand-authored table must match exactly.
        placeholder = generated and table and all(len(row) == 6 and not any(row[4:]) for row in table['rows'][1:])
        if (not expected or not tokens or not all(tokens) or len(set(tokens)) != len(tokens)
                or (not placeholder and sorted(tokens) != sorted(expected))
                or group.get('note_scope', scope) != scope):
            group['notes_issue'] = 'Check this Group’s Matrix and Word steps before editing its notes.'


def resolve_notes(chapter, context, request, *, generated=False):
    number = chapter['number']
    group = request.get('group_id')
    if group is not None or request.get('matrix_id') is not None:
        if number != 6 or not group or not context.get('matrix_id') or request.get('matrix_id') != context['matrix_id']:
            raise Conflict('Open the current Matrix before changing Group notes.')
        check_note_groups(chapter, context, generated=generated)
        matches = [g for g in chapter.get('result_photos', []) if g.get('group_id') == group]
        if len(matches) != 1:
            raise Conflict('Check the unique Group and results table in Chapter 6.')
        area, scope = matches[0], _scope(context['matrix_id'], group)
    else:
        area, scope = chapter, 'Chapter' if number == 6 else 'Table'
    if number not in (3, 6, 7) or 'report_notes' not in area or area.get('notes_issue'):
        raise Conflict(area.get('notes_issue') or 'Check the table and its notes in Word.')
    return area, scope


def prepare_notes(state, context, request, number, *, generated=False):
    from .chapters import ChapterEdit

    evidence = {'chapter': number}

    def generate(source, target):
        def resolve(chapter):
            if chapter['number'] != number:
                raise Conflict('Check the chapter for these notes.')
            return resolve_notes(chapter, context, request, generated=generated)

        return write_notes(source, target, request['chapter_id'], resolve, request['notes'], evidence)

    return ChapterEdit(state, evidence, generate, lambda: None)
