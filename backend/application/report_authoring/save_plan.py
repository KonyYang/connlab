"""Build one private candidate. Only the caller can retain or publish the verified projection."""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from zipfile import BadZipFile, ZipFile

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict, ReportTemplateContentConflict
from backend.infrastructure.office.report_authoring.project_word import project_matrix_tables
from backend.infrastructure.office.report_authoring.worksheet_writer import _check_package

from . import save_replan, worksheet_publish
from .delivery_scope import STEP_KEYS, step_key
from .internal_state import generated_tables, ordinary_template_workspace
from .isolated_preview import _base
from .project_information import digest
from .report_composition import _conclusions
from .save_chapters import compose_edits
from .save_evidence import Publication
from .save_inputs import Unavailable, capture
from .save_results import check_targets, include_receipt_values, protected_rows, recheck_preserved, select_rows
from .summary_values import plan_numbers, same_sequence_value
from .summary_workspace import current_summary, edits_summary


def _same_package(before, after):
    # ZIP timestamps and compression are not report content.
    if before == after:
        return True
    with ZipFile(BytesIO(before)) as old, ZipFile(BytesIO(after)) as new:
        return sorted(old.namelist()) == sorted(new.namelist()) and all(
            old.read(name) == new.read(name) for name in old.namelist())


def _project(service, inputs, source, items):
    state, _, matrix, _, _ = inputs.snapshot
    projected, records = source, []
    if items:
        try:
            projected, records = worksheet_publish.compose(service.worksheet(), state, matrix, items, data=source)
        except Conflict:
            raise
        except ValueError:
            # Only downgrade a failure reproduced on a specific physical row.
            # Unknown errors and readback mismatches must fail the entire projection.
            affected = protected_rows(source, matrix, items)
            if not affected:
                raise
            return None, [], [], [], [], affected, None
    targets = worksheet_publish._target_manifest(items)
    edits = [edit for _, edit in inputs.chapters]
    content, applied, excluded, notes, unbound, publication = compose_edits(
        service, state, projected, edits, targets, inputs.editor.get('worksheet', []))
    for entry in applied + excluded:
        entry['index'] = inputs.chapters[entry['index']][0]
    invalid = check_targets(service, matrix, content, targets, records)
    already_held = {step_key(e) for e in invalid}
    for row in unbound:
        if step_key(row) not in already_held:
            invalid.append(dict({k: row[k] for k in STEP_KEYS}, kind='worksheet', status='figure_pending',
                                reason='Check the referenced photograph in Word before adopting this result.'))
    if not invalid:
        if _same_package(source, content):
            content, applied, publication = source, [], Publication()
        publication.finish(service, inputs, content, records, targets)
    return content, targets, applied, excluded, notes, invalid, publication


def _combine(service, inputs, source, info, current_rows):
    items, comparison = select_rows(service, inputs, source, info, current_rows=current_rows)
    base = None
    if current_rows is None and inputs.chapters:
        state = inputs.snapshot[0]
        if any(edit['kind'] in ('chapter', 'tables') and edits_summary(state, edit['request'])
               for _, edit in inputs.chapters):
            base = current_summary(service, state, service.project_context(state.project_id), source=source)
    # Rebuild from the untouched base if a method or photo edit changed applicability.
    # Each retry removes credit or an unsafe target. Never undo in-place XML changes.
    while True:
        data, targets, applied, excluded, warnings, invalid, publication = _project(
            service, inputs, base.data if base else source, items)
        if not invalid:
            break
        by_key = {step_key(item): item for item in items}
        for reason in invalid:
            key = step_key(reason)
            item = by_key[key]
            if (reason.pop('can_keep_text', False) and item.get('body_fields') and not item.get('body_only')
                    and not item.get('quick_fill') and not item.get('tested_confirmation') and not item.get('fill_scope')):
                by_key[key] = dict(item, body_only=True)
                info['body_review'].append(reason)
            else:
                info['excluded'].append(reason)
                del by_key[key]
        items = list(by_key.values())
    info.update(targets=targets, applied=applied, warnings=warnings)
    if base:
        if data == base.data:
            data = source
        else:
            publication.state = base.for_save(publication.state)
    # Each operation describes its own XML coordinates. Subsequent edits may
    # shift the same slots again. Do not expose intermediate IDs as final ones.
    for i, update in enumerate(applied):
        group = update.get('result_group')
        if group and group.get('slot_ids'):
            slots = group['slot_ids']
            for later in applied[i + 1:]:
                moves = later.get('photo_slot_remap', {})
                slots = [moves.get(slot, slot) for slot in slots]
            update['final_slot_ids'] = slots
    for item in excluded:
        info['retained' if item.get('status') == 'unchanged' else 'excluded'].append(item)
    recheck_preserved(service, inputs.snapshot[2], data, info)
    return data, publication, comparison


def _status(info):
    changed = info['word_changed']
    verify = any(t['mode'] == 'verify' for t in info['targets'])
    if info['excluded']:
        return 'partial' if changed or verify else 'pending_only'
    return 'ready' if changed else 'verify_only' if verify else 'unchanged'


def _check_summary_tables(chapters, project, *, strict=False, sequence_only=False):
    """Check comparable values. An untracked current-plan table also needs an unambiguous layout."""
    from .table_comparison import compare_tables
    chapters = [deepcopy(c) for c in chapters if c['number'] in (4, 5)]
    compare_tables(chapters, project.report.groups, project.table_signature, ())
    for number in ((4,) if sequence_only else (4, 5)):
        section = [c for c in chapters if c['number'] == number]
        if strict and (len(section) != 1 or section[0].get('table_notice')):
            raise Conflict(f'Check the existing Chapter {number} table against the current Matrix.')
        if len(section) != 1:
            continue
        for block in section[0]['blocks']:
            for difference in block.get('differences', ()):
                row, col = block['rows'][difference['row']], difference['column']
                current, proposed = row[col], difference['proposed']
                column = block['rows'][0][col]
                if number == 4:
                    if same_sequence_value(row[0], current, proposed):
                        continue
                    if column.strip().casefold() == 'test sequence':
                        column = 'Group ' + block['rows'][1][col]
                elif not (strict and col == 2 and difference.get('impact')
                          or col in (2, 3) and plan_numbers(current) != plan_numbers(proposed)):
                    continue
                raise Conflict(f'Chapter {number} · {row[0]} · {column} differs from the current Matrix. Check this cell.')


def _construct(preparation, inputs, *, current_rows=None):
    service = preparation.authoring
    state, live, matrix, _, _ = inputs.snapshot
    data, info = _base(preparation, inputs.snapshot, require_matrix=False)
    if info['mode'] == 'source_only':
        raise Unavailable('protected', info['reason'])
    if not data.startswith(b'PK'):
        raise Unavailable('protected', 'Use the protected Word workflow to review this original.')
    with ZipFile(BytesIO(data)) as archive:
        try:
            _check_package(archive)
        except (ValueError, SyntaxError) as exc:
            raise Unavailable('protected', str(exc)) from exc
    create = live['status'] != 'current'
    name = inputs.file_name
    if live.get('creation_review'):
        info.update(creation_review=live['creation_review'], creation_notice=live['message'])
    info.update(input_id=inputs.input_id, action='create' if create else 'update',
                file_name=name, source_mode=info.pop('mode'), applied=[], measurements=[], retained=[],
                warnings=[], issues=[], body_review=[], excluded=list(inputs.excluded), mode='working')
    source = data
    project, current_plan = None, False
    if current_rows is not None and matrix and ordinary_template_workspace(state):
        project = service.read_information(state.project_id, service.project_context(state.project_id))
        current_plan = service.worksheet().matrices.is_current_copy(matrix['matrix_id'])
    if current_plan:
        generated = generated_tables(state)
        if not generated:
            _check_summary_tables(state.live['content']['chapters'], project, strict=True)
        elif (project.table_signature != generated['signature'] or 4 not in generated['chapters']
              or 5 not in generated['chapters']):
            if 4 not in generated['chapters'] and not generated.get('sequence_cells'):
                _check_summary_tables(state.live['content']['chapters'], project, strict=True, sequence_only=True)
            source = project_matrix_tables(data, service.assets.approved_template(), project.report, generated)
    candidate, publication, comparison = _combine(service, inputs, source, info, current_rows)
    # Unsaved table edits are applied after Matrix projection. Inspect only the
    # candidate in memory. Legacy plans keep their own saved layout untouched.
    if project and (not current_plan or any(item['kind'] == 'tables' or item.get('chapter') in (4, 5)
                                           for item in info['applied'])):
        from backend.infrastructure.office.report_authoring.chapters import WordChapters
        chapters, _ = WordChapters().report_outline(None, candidate)
        _check_summary_tables(chapters, project)
    pending = {step_key(r) for r in inputs.editor.get('worksheet', ())}
    # Retain manual Conclusions, but never credit an in-memory projection as new evidence.
    context, coverage, facts, problem = inputs.conclusions
    changed = {step_key(i) for i in info['excluded'] + info['body_review'] if i['kind'] == 'worksheet'
               and i['status'] in ('basis_changed', 'measurement_review', 'figure_pending')}
    wording = {step_key(t) for t in info['targets'] if t.get('body_only')}
    changed.update(wording)
    if coverage and changed:
        for row in coverage['rows']:
            if step_key(row) in changed:
                row.update(applied_result_ids=[], status='needs_review',
                           reasons=['Report text only. Check the supporting evidence.' if step_key(row) in wording
                                    else 'Review the measurement or changed test conditions.'])
    _conclusions(service, state, candidate, info, pending, (context, coverage, facts, problem))
    info.pop('mode')
    info['word_changed'] = create or candidate != data
    info['status'] = _status(info)
    # Scope identity excludes ZIP timestamps. The artifact hash binds these exact bytes.
    info['plan_id'] = digest([inputs.input_id, name, info['action'], info['status'],
                              info['targets'], info['applied'], info['excluded']])
    info['document_sha256'] = sha256(candidate).hexdigest()
    save_replan.bind(inputs, info)
    return candidate, info, publication, comparison


def _blocked(status, reason):
    return None, dict(status=status, action='none', reason=reason, input_id=None, plan_id=None,
                      targets=[], applied=[], retained=[], excluded=[], warnings=[], issues=[],
                      measurements=[], word_changed=False)


def plan_report(preparation, project_id, editor, *, expected_plan_id=None, publication=None, replan=None):
    """Compute from validated chapter requests and editor buffers, never from client-supplied eligibility."""
    if publication is not None:
        publication.reset()
    frozen = deepcopy(editor)
    try:
        inputs = capture(preparation, project_id, frozen)
        content, info, proposed, comparison = _construct(preparation, inputs)
        result = content, info
        if capture(preparation, project_id, frozen).input_id != inputs.input_id:
            raise Unavailable('blocked', 'Inputs changed during projection. Review the current scope.')
    except Unavailable as exc:
        result = _blocked(exc.status, str(exc))
    except ReportTemplateContentConflict as exc:
        result = _blocked('template_incompatible', str(exc))
    except (ValueError, LookupError, OSError, BadZipFile) as exc:
        result = _blocked('blocked', str(exc))
    if expected_plan_id is not None and result[1]['plan_id'] != expected_plan_id:
        raise Conflict('The proposed save changed. Recheck the current input and report before proceeding.')
    if result[0] is not None and replan:
        save_replan.validate_replan(preparation.authoring, inputs, result[1], replan)
    if result[0] is not None:
        # Compare the same write targets that were bound in the preview. Historical
        # confirmation labels belong only to the receipt, never to write authority.
        include_receipt_values(inputs, comparison, result[1])
    if publication is not None and result[0] is not None:
        result[1].pop('save_guard', None)
        publication.take(proposed)
    return result


class ReportSavePlanner:
    """Use separate short reads across concurrent editors, just like isolated Word preview."""

    def __init__(self, open_preparation):
        self.open_preparation = open_preparation

    def compose(self, project_id, editor, *, expected_plan_id=None):
        frozen = deepcopy(editor)
        with self.open_preparation() as preparation:
            content, plan = plan_report(preparation, project_id, frozen, expected_plan_id=expected_plan_id)
        if content is not None:
            self.validate(project_id, editor, plan)
        return content, plan

    def validate(self, project_id, editor, plan):
        if not plan.get('plan_id'):
            raise Conflict('A blocked plan cannot be reused.')
        with self.open_preparation() as preparation:
            current = capture(preparation, project_id, editor)
            if current.input_id != plan['input_id']:
                raise Conflict('Editor or report changed. Discard the previous projection.')
            state, live, _, _, _ = current.snapshot
            if live['status'] != 'new':
                from .live import latest
                preparation.authoring.assets.read(project_id, latest(state))
