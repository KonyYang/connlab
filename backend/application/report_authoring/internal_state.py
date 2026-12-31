"""Current workspace and compatibility with retained records. No external file lookup."""
from dataclasses import asdict, replace
import logging
from pathlib import Path
from uuid import uuid4

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict, ReportSource, report_file_revision
from .live import latest


def is_internal(state):
    return bool((state.live or {}).get('internal'))


def uses_report_content(state):
    return bool((state.live or {}).get('document_content'))


def ordinary_template_workspace(state):
    """Template-backed content stays editable after chapter edits and one-way generation."""
    if not state.outputs or not is_internal(state) or state.live.get('imported_issued'):
        return False
    if not uses_report_content(state):
        return bool(state.outputs[-1].get('evidence', {}).get('initial_template') and untouched_template(state))
    content = state.live.get('document_content') or {}
    return bool(state.base_source_id and content.get('template_origin_source_id') == state.base_source_id
                and content.get('source_id') == state.outputs[-1].get('output_id'))


def _matrix_grids(content, number):
    """Ignore narrative and photo edits when identifying changes to the generated grids."""
    return [block['rows'] for chapter in content['chapters'] if chapter['number'] == number
            for block in chapter['blocks'] if block['kind'] == 'table']


def _authored_cells(generated, number, field, before, after, groups=()):
    """Track the Matrix value behind an edit. A correction sets the new baseline for that cell only."""
    from .project_information import digest
    from .table_comparison import _method_cells, _sequence_cells
    from .summary_values import same_sequence_value
    if len(before) != 1 or len(after) != 1 or len(before[0]) != len(after[0]):
        return None
    if number not in generated['chapters'] and not generated.get(field):
        return None
    cells = {(i, j): stamp for i, j, stamp in generated.get(field, ())}
    locate = _sequence_cells if number == 4 else _method_cells
    plan = {entry[:2]: str(entry[2] or '').strip() for entry in locate(after[0], groups)
            if entry} if groups and len(after[0]) > 1 else {}
    for i, (old, new) in enumerate(zip(before[0], after[0])):
        if not old or len(old) != len(new) or old[0] != new[0] or (not i and old != new):
            return None
        if number == 5 and len(old) != 4:
            return None
        for j, value in enumerate(new):
            if old[j] == value:
                continue
            expected = plan.get((i, j))
            original = cells.setdefault((i, j), digest(old[j].strip()))
            # An exact undo releases only this cell, even if the Matrix row has gone.
            # Correcting to a different plan value must still guard the next plan change.
            if digest(value.strip()) == original and expected in (None, value.strip()):
                del cells[i, j]
            elif expected is not None and (value.strip() == expected or
                    number == 4 and same_sequence_value(new[0], value, expected)):
                cells[i, j] = digest(expected)
    return [[i, j, stamp] for (i, j), stamp in cells.items()]


def generated_tables(state):
    if not ordinary_template_workspace(state) or not uses_report_content(state):
        return None
    if generated := state.live.get('generated_tables'):
        return generated
    # A pre-upgrade template is safe only while the initial content is still current.
    if len(state.outputs) == 1 and state.live.get('initial_template_id') == latest(state).source_id:
        return dict(signature=None, chapters=[4, 5, 6])
    return None


def migrated_layout_origin(state):
    """An adopted layout is provenance. Its source identity still records the old Word exactly."""
    if not uses_report_content(state):
        return None
    layout = (state.live.get('migration') or {}).get('layout_origin') or {}
    source = next((item for item in state.sources if item.source_id == state.base_source_id), None)
    if (source and source.role in {'original', 'layout_reference'}
            and source.source_id == layout.get('source_id') and source.sha256 == layout.get('sha256')):
        return source.source_id
    return None


def _name(state):
    return latest(state).file_name


def _folder_free_binding(state):
    return dict(project_id=state.project_id, revision=state.revision, internal=True,
                output_id=latest(state).source_id)


def destination(service, state, name):
    if is_internal(state):
        return _folder_free_binding(state)
    location = service.live._location(state)
    return location.binding(location.path(name))


def _version_item(state, label, *, issued=False):
    artifact = latest(state)
    return dict(revision=state.revision, output_id=artifact.source_id, label=label,
                file_name=artifact.file_name, sha256=artifact.sha256, created_at=artifact.created_at,
                issued=bool(issued), source=state.base_source_id or '',
                draft_id=(state.live or {}).get('draft_id'),
                revision_branch=(state.live or {}).get('revision_branch'))


def legacy_adoptable(state):
    return (is_internal(state) and not state.live.get('current_workspace')
            and 'migration' not in state.live and not state.live.get('generation')
            and not state.live.get('imported_issued') and not state.live.get('revision_branch')
            and state.outputs[0].get('live_reason') == 'Created from the approved template')


def untouched_template(state):
    return (is_internal(state) and len(state.outputs) == 1 and not state.live.get('generation')
            and state.live.get('initial_template_id') == latest(state).source_id)


def imported_revision(state):
    if not is_internal(state):
        return False
    name = latest(state).file_name
    return any(source['source_id'] == state.base_source_id
               and source.get('logical_name', source['file_name']) == name
               for source in state.live.get('imported_issued', []))


def legacy_template_allowed(state, release):
    """A standard template starts Rev A, so it cannot replace a revision lineage."""
    if uses_report_content(state) or release['protected']:
        return False
    if not state.outputs:
        return True
    imported = (state.live or {}).get('imported_issued', ())
    if any(item['source_id'] == state.base_source_id for item in imported):
        return False
    return (report_file_revision(_name(state)) in (None, 'A')
            and not any(output['operation'] == 'new_report_revision' for output in state.outputs))


def filename_review(state):
    if not is_internal(state):
        return None
    placeholder = f"{state.live['dl_number']} Report_Rev_A.docx"
    if _name(state) != placeholder:
        return None
    for item in state.outputs:
        if item['base_source_id'] == state.base_source_id and item.get('evidence', {}).get('filename_review'):
            return item['evidence']['filename_review']
    # A legacy prepared draft could also carry the reserved placeholder.
    if (state.live.get('migration') or {}).get('prepared_placeholder'):
        return dict(proposed=placeholder, message='Edit the proposed filename before generating Word.')
    return None


def name_draft(service, state, title):
    from backend.domain.report_naming import file_words, named_report
    if not filename_review(state):
        raise Conflict('This report already has a filename.')
    service.live.require_write(state)
    title = ' '.join(title.split())
    if not title or title != file_words(title):
        raise ValueError('Enter a plain filename description without a path or special characters.')
    name = named_report(state.live['dl_number'], title)
    current = state.outputs[-1]
    record = dict(current, artifact=dict(current['artifact'], file_name=name))
    marker = dict(state.live, relative_path=name)
    if 'history' in marker:
        marker['history'] = [dict(v, file_name=name) if v['output_id'] == current['output_id'] else v
                             for v in marker['history']]
    service.live.repo.save_durable(replace(state, live=marker, outputs=(*state.outputs[:-1], record)), state.revision)


def generated_current(live, state):
    record = state.live.get('generation') or {}
    source = latest(state)
    if (record.get('output_id') != source.source_id or
            record.get('source_sha256', record.get('sha256')) != source.sha256):
        return False
    if 'result_stamp' in record:
        from .current_projection import result_identity
        try:
            return record['result_stamp'] == result_identity(live.service, state)
        except (LookupError, ValueError, OSError) as exc:
            # An unavailable result can never establish output currency or prevent editing.
            logging.getLogger(__name__).warning('Cannot verify current report results (%s)', type(exc).__name__)
            return False
    return True


def _retained_versions(live, state, release, current, needs_migration):
    from .version_comparison import comparable_outputs

    marker = state.live
    history = []
    structured = uses_report_content(state)
    migration = marker.get('migration') or {}
    earlier_template_draft = migration.get('previous_id') if migration.get('choice') == 'template' else None
    retained = {v['output_id'] for v in state.outputs
                if not structured or v.get('content_storage') or v['output_id'] == current.source_id}
    withdrawn = {v['output_id'] for archive in marker.get('archived_revisions', ())
                 for v in archive['outputs'] if v.get('content_storage')}
    comparable = comparable_outputs(live, state, release)
    for version in reversed(marker.get('history', [])):
        if (structured and version['output_id'] not in retained | withdrawn
                and version['output_id'] != earlier_template_draft and not version['issued']):
            continue
        # Re-importing can change the name. Restores remain within the same draft branch.
        same = version.get('revision_branch') == marker.get('revision_branch')
        history.append(dict(version, can_compare=bool(version['output_id'] in comparable and not version['issued']),
            can_restore=bool(same and version['output_id'] in retained and not release['protected']
            and not needs_migration and not version['issued'] and version['output_id'] != current.source_id)))
    return history


def describe(live, state):
    release = live.release(state)
    marker = state.live
    current = latest(state)
    generation = marker.get('generation', {})
    needs_migration = live.content_migration_required(state)
    workspace = marker.get('current_workspace', False)
    history = [] if workspace else _retained_versions(live, state, release, current, needs_migration)
    migration = marker.get('migration') or {}
    naming = filename_review(state) or {}
    compatibility_reason = migration.get('compatibility_reason', '')
    compatibility = ('Migrate the saved report before editing or generating Word. '
                     'Compatibility mode uses the existing retained Word copy. ' + compatibility_reason
                     if needs_migration else '')
    return dict(revision=state.revision, status='current',
                message=release['protection_reason'] or naming.get('message') or compatibility,
                internal=True, current_workspace=workspace, structured_content=uses_report_content(state),
                filename_review=bool(naming),
                file_name=naming.get('proposed', current.file_name), busy=False, can_restore_missing=False,
                legacy_adoptable=legacy_adoptable(state),
                legacy_template_allowed=legacy_template_allowed(state, release),
                content_migration_available=live.service.assets.supports_content and not uses_report_content(state),
                imported_revision=imported_revision(state),
                generated_current=generated_current(live, state),
                generated_working_copy=bool(generation.get('working_copy')),
                generated_name=generation.get('file_name', ''), generation_id=generation.get('id', ''),
                history=history, can_rollback=any(v['can_restore'] for v in history),
                versions=[dict(v, reason=v['label'], can_restore=False) for v in history],
                candidates=[], legacy_purpose='', legacy_source=None, customer_target=None, selected_legacy=False,
                **release)


def require_revision(live, project, expected):
    state = live.repo.get(project)
    if state.revision != expected:
        raise Conflict('This report changed in another window. Keep your input and review the current version.')
    return state


def persist(live, previous, updated, label, *, check=None, new_revision=False, new_draft=False, adoption=False,
            content_storage=False, saved_projection=None, accepted_content_source_id=None, table_signature=None):
    """Save the editable projection under one optimistic reservation."""
    from .internal_content import project_content
    if updated.project_id != previous.project_id or not updated.outputs:
        raise Conflict('Choose a complete report in the current project.')
    issued = live.release(previous)['issued']
    if not (adoption and issued and previous.outputs == updated.outputs):
        live.require_write(previous, new_revision=new_revision, migrating_content=content_storage)
    elif live._project_protection(previous.project_id):
        raise Conflict('This project is protected.')
    service = live.service
    item = latest(updated)
    context = service.project_context(previous.project_id)
    number = context['dl_number']
    if not number or item.report_dl and item.report_dl.upper() != number.upper():
        raise Conflict('The report and registered project must match.')
    old = previous.live or {}
    stored = old.get('document_content')
    # Only a standard initialization uses an alias for its own working content.
    # An imported original or issued package keeps its independent evidence role.
    template_origin = (stored or {}).get('template_origin_source_id')
    if template_origin != updated.base_source_id:
        template_origin = None
    if (not previous.outputs or content_storage) and updated.outputs[-1].get('evidence', {}).get('initial_template'):
        template_origin = updated.base_source_id
    if accepted_content_source_id is None and stored and stored.get('accepted_content_source_id') == updated.base_source_id:
        accepted_content_source_id = updated.base_source_id
    if saved_projection is not None:
        content, stored = saved_projection
        template_origin = stored.get('template_origin_source_id', template_origin)
        accepted_content_source_id = stored.get('accepted_content_source_id')
    elif stored and stored['source_sha256'] == item.sha256:
        content = dict(old['content'], source_id=item.source_id)
        stored = dict(stored, source_id=item.source_id)
    else:
        data = service.assets.read(previous.project_id, item)
        content = project_content(service, updated, item, data)
        if stored or content_storage:
            stored = dict(source_id=item.source_id, source_sha256=item.sha256,
                          regions=service.assets.capture_report(data))
    if stored:
        stored = dict(stored, template_origin_source_id=template_origin,
                      accepted_content_source_id=accepted_content_source_id)
    marker = {key: old[key] for key in ('history', 'generation', 'generations', 'checked_installation', 'imported_issued',
              'archived_revisions', 'backups', 'origin', 'migration', 'draft_id', 'revision_branch') if key in old}
    for key in ('imported_issued', 'origin', 'migration', 'draft_id', 'archived_revisions'):
        if key in (updated.live or {}):
            marker[key] = updated.live[key]
    if (stored and template_origin and not (new_revision or new_draft or adoption or issued)
            and (old.get('current_workspace') or not previous.outputs and context.get('matrix_id')
                 and service.worksheet().matrices.is_current_copy(context['matrix_id']))):
        marker['current_workspace'] = True
    withdrawing = len(updated.outputs) < len(previous.outputs)
    if withdrawing or new_revision or new_draft:
        marker['revision_branch'] = uuid4().hex
    if not withdrawing and previous.outputs != updated.outputs:
        record = dict(updated.outputs[-1], live_reason=label)
        updated = replace(updated, outputs=(*updated.outputs[:-1], record))
    if not previous.outputs and updated.outputs[-1].get('evidence', {}).get('initial_template') and not adoption:
        marker['initial_template_id'] = item.source_id
        if stored and table_signature:
            marker['generated_tables'] = dict(signature=table_signature, chapters=[4, 5, 6])
    elif old.get('initial_template_id') == item.source_id and not marker.get('generation'):
        marker['initial_template_id'] = item.source_id
    if template_origin and (generated := generated_tables(previous)):
        generated, baseline = (updated.live or {}).get('_summary_base', (generated, old['content']))
        unchanged = [n for n in generated['chapters'] if _matrix_grids(baseline, n) == _matrix_grids(content, n)]
        if 6 in unchanged:
            groups = None
            for chapter, field in ((4, 'sequence_cells'), (5, 'method_cells')):
                before = _matrix_grids(baseline, chapter)
                after = _matrix_grids(content, chapter)
                if before == after:
                    continue
                if groups is None:
                    groups = ()
                    if (service.read_information and context.get('matrix_id')
                            and service.worksheet().matrices.is_current_copy(context['matrix_id'])):
                        groups = service.read_information(previous.project_id, context).report.groups
                cells = _authored_cells(generated, chapter, field, before, after, groups)
                if cells == []:
                    unchanged.append(chapter)
                generated = {**generated, field: cells}
            marker['generated_tables'] = dict(generated, chapters=unchanged)
    if withdrawing or new_revision or previous.base_source_id != updated.base_source_id:
        marker.pop('generation', None)
        if withdrawing and updated.live.get('generation'):
            marker['generation'] = updated.live['generation']
    marker.setdefault('draft_id', uuid4().hex)
    if marker.get('current_workspace'):
        if previous.outputs and len(updated.outputs) > 1:
            from .internal_content import current_record
            updated = replace(updated, outputs=(current_record(updated),))
    else:
        history = list(marker.get('history', ()))
        if previous.outputs and not history and latest(previous).source_id != item.source_id:
            history.append(_version_item(previous, 'Before migration', issued=issued))
        if issued and history:
            history[-1] = dict(history[-1], issued=True)
        effective = replace(updated, revision=previous.revision + 1, live=marker)
        history.append(_version_item(effective, label, issued=live.release(effective)['issued']))
        marker['history'] = history
    marker.update(internal=True, format_version=1, dl_number=number, relative_path=item.file_name, content=content)
    if stored:
        marker['document_content'] = stored
        output = dict(updated.outputs[-1], content_storage=True)
        updated = replace(updated, outputs=(*updated.outputs[:-1], output))
    # The external folder identity exists only in an explicit generation receipt.
    final = replace(updated, live=marker)
    if check:
        return live.repo.save_with_file(final, previous.revision, check)
    return live.repo.save_durable(final, previous.revision)


def initial(preparation, state, *, check=None, inputs=None, review=''):
    from backend.domain.report_naming import FileNameReview
    from .first_report import proposed_name
    from .incremental_save import _initial_origin
    service = preparation.authoring
    live = service.live
    content_storage = service.assets.supports_content
    live.require_write(state, migrating_content=content_storage)
    if state.outputs and not content_storage:
        raise Conflict('The independent report content store is unavailable. Check storage access and retry.')
    project = state.project_id
    if inputs is None:
        inputs = preparation._initial_inputs(project, state.revision)
    data = preparation._render_initial(inputs)
    report = inputs.information.report
    evidence = {'initial_template': True}
    try:
        name = proposed_name(live, state, report)
    except FileNameReview as exc:
        name = f'{report.report_number} Report_Rev_A.docx'
        evidence['filename_review'] = dict(proposed=exc.proposed, message=str(exc))
    artifact = live._artifact(state, Path(name), data, content_storage=content_storage)
    updated = _initial_origin(preparation, state, artifact, evidence, content_storage=content_storage, inputs=inputs)
    preserved = state if state.outputs else None
    if inputs.identity != preparation._initial_inputs(project, state.revision, preserve_legacy=preserved).identity:
        raise Conflict('Project facts changed while starting the report. Try again.')
    record = dict(output_id=artifact.source_id, artifact=asdict(artifact), operation='prepare_base',
                  base_source_id=updated.base_source_id, status='needs_review', issues=[], evidence=evidence)
    if state.outputs:
        marker = dict(state.live or {}, draft_id=uuid4().hex, migration=dict(
            revision=state.revision, choice='template', review=review, previous_id=latest(state).source_id))
        updated = replace(updated, live=marker, assembly_plan=None)
    return persist(live, state, replace(updated, outputs=(*state.outputs, record)), 'Created from the approved template',
                   check=check, new_draft=bool(state.outputs), content_storage=content_storage,
                   table_signature=inputs.information.table_signature)


def open_internal(preparation, project):
    """No directory discovery here. Unconverted projects must choose a source explicitly."""
    live = preparation.authoring.live
    state = live.repo.get(project)
    if is_internal(state):
        return
    # Finalise only installations we already own. The legacy sync routine would
    # additionally adopt a changed project file without an import review.
    from .revision_archive import recover
    from .save_inputs import _check_recovery
    recover(live, state)
    state = live.recover_worksheet(state)
    _check_recovery(live.service, state)
    if state.outputs:
        return migration_status(live, state)
    context = live.service.project_context(project)
    info = preparation.read_information(project, context)
    if not info.template or not info.template.is_file():
        return dict(migration_status(live, state), template_unavailable=True,
                    message='The approved template is unavailable. Import an existing report or check Settings.')
    if state.live or state.sources:
        return migration_status(live, state)
    initial(preparation, state)


def migration_status(live, state):
    release = live.release(state)
    return dict(internal=False, migration_required=True, has_retained=bool(state.outputs),
                revision=state.revision, status='legacy', busy=False, can_restore_missing=False,
                file_name=_name(state) if state.outputs else '', candidates=[], versions=[],
                legacy_purpose='', legacy_source=None, customer_target=None, selected_legacy=False,
                legacy_template_allowed=legacy_template_allowed(state, release),
                message='Review retained content and choose a source for this report.', **release)


def restore(live, project, expected, revision):
    state = require_revision(live, project, expected)
    if not is_internal(state):
        raise Conflict('Choose an internal report first.')
    live.require_write(state)
    row = next((v for v in describe(live, state)['history'] if v['revision'] == revision and v['can_restore']), None)
    if not row:
        raise Conflict('This version cannot be restored into the current revision.')
    version = next((v for v in state.outputs if v['output_id'] == row['output_id']), None)
    if not version or version['artifact']['sha256'] != row['sha256']:
        raise Conflict('The selected version could not be verified.')
    artifact = ReportSource(**version['artifact'])
    data = live.service.assets.read(project, artifact)
    source = live.service._source(state, version['base_source_id'])
    if row.get('source') != source.source_id or row['file_name'] != artifact.file_name:
        raise Conflict('The selected draft and its source do not match.')
    updated = live._restore(state, Path(artifact.file_name), version, data)
    marker = dict(updated.live, origin=asdict(source), draft_id=row.get('draft_id') or uuid4().hex)
    updated = replace(updated, live=marker, assembly_plan=None)
    return persist(live, state, updated, 'Restored internal version ' + str(revision))
