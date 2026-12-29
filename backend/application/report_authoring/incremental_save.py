"""One explicit, recoverable internal publication for the exact B3 save plan."""
from dataclasses import asdict, replace
from hashlib import sha256
from uuid import uuid4

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict, ReportSource
from . import first_report, worksheet_coverage
from .delivery_scope import step_key
from .live import latest
from .project_information import digest
from .save_evidence import Publication
from .save_inputs import capture, verify_input
from .save_plan import plan_report


class ReceiptMissing(Conflict):
    """No matching publication and the request's original is still current."""


def _authority(service, state):
    context = service.project_context(state.project_id)
    return digest([context.get('matrix_id'), worksheet_coverage.stamp(service, state, context)])


def _replay(service, state, request_id, fingerprint):
    for record in reversed(state.outputs):
        receipt = record.get('evidence', {}).get('incremental_save') or {}
        if receipt.get('id') != request_id:
            continue
        if (receipt['request'] != fingerprint or receipt['revision'] != state.revision
                or record is not state.outputs[-1] or receipt['authority'] != _authority(service, state)):
            raise Conflict('That save has changed or been superseded. Reopen the current report.')
        service.live.require_write(state)
        if not receipt.get('content_only') and not service.live.ensure_current(state):
            raise Conflict('Check the previously saved file before continuing.')
        return receipt['plan']


def _initial_origin(preparation, state, artifact, evidence, *, content_storage=False, inputs=None):
    """The direct, unprepared case has no prepare_base output to carry template provenance."""
    from .wording_workflow import first_origins
    if inputs is None:
        inputs = preparation._initial_inputs(state.project_id, state.revision)
    preview, selected, _ = preparation._initial_plan(inputs)
    info, data = inputs.information, inputs.template_bytes
    service = preparation.authoring
    source = ReportSource(uuid4().hex, 'template', info.template.name, sha256(data).hexdigest(),
                          len(data), service._now())
    if content_storage:
        template = dict(file_name=source.file_name, sha256=source.sha256)
    else:
        service.assets.retain(state.project_id, source, data)
        template = asdict(source)
    evidence['project_information'] = dict(
        signature=info.signature, selected=sorted(selected), mode='standard', template=template,
        matrix_id=inputs.context['matrix_id'], preview_sha256=preview['preview_sha256'],
        template_origin=dict(file_name=info.template.name, directory=str(info.template.parent)),
        standard_initialization=preparation._standard_initialization_key(inputs, preview, selected))
    evidence.setdefault('wording', first_origins(info.report, 'standard', selected))
    original = replace(artifact, source_id=uuid4().hex, role='original')
    return replace(state, sources=(*state.sources, original), base_source_id=original.source_id)


def _verify_only(service, state, publication, guard):
    # Record verified manual values against the same immutable artifact. Retain
    # earlier receipts in this output and do not create another Word version.
    record = state.outputs[-1]
    previous = record.get('evidence', {})
    rows = {step_key(row): row for row in previous.get('worksheet_rows', ())}
    rows.update({step_key(row): row for row in publication.evidence['worksheet_rows']})
    updated = dict(record, evidence=dict(previous, worksheet_rows=list(rows.values()),
                                         incremental_save=publication.evidence['incremental_save']))
    retained = replace(state, outputs=(*state.outputs[:-1], updated))

    def verify():
        guard()
        service.live.require_write(state)
        service.live.ensure_current(state)

    service.repository.save_with_file(retained, state.revision, verify)


def _publish(preparation, state, publication, data, plan, editor, guard):
    live = preparation.authoring.live
    from pathlib import Path
    from .internal_state import is_internal, persist
    if is_internal(state):
        path = Path(latest(state).file_name)
    else:
        location = live._location(state)
        if first_report.preparing(state):
            path, _ = first_report.verify_create(live, state, location, editor['creation_review'])
        elif state.outputs:
            path = live.ensure_current(state)
        else:
            path = live._new_path(state, location)
    if not path or path.name != plan['file_name'] or sha256(data).hexdigest() != plan['document_sha256']:
        raise Conflict('The destination or the reviewed Word candidate changed.')
    publication.retain()
    artifact = live._artifact(state, path, data)
    updated = publication.state
    if not state.outputs:
        updated = _initial_origin(preparation, updated, artifact, publication.evidence)
    record = dict(output_id=artifact.source_id, artifact=asdict(artifact),
                  base_source_id=updated.base_source_id, operation='incremental_save' if state.outputs else 'prepare_base',
                  parent_output_id=latest(state).source_id if state.outputs else None,
                  status='needs_review', issues=state.outputs[-1].get('issues', []) if state.outputs else [],
                  live_reason='Saved internal report', evidence=publication.evidence)
    updated = replace(updated, outputs=(*state.outputs, record))
    if is_internal(state):
        return persist(live, state, updated, 'Saved in ConnLab', check=guard)
    live._publish(state, updated, path, location, review=editor['creation_review'], before_commit=guard)


def _save_independent_content(preparation, open_preparation, project_id, editor, state, request_id, fingerprint):
    from .saved_content_editing import save_without_template

    service = preparation.authoring
    inputs = capture(preparation, project_id, editor)

    def guard():
        with open_preparation() as reader:
            if capture(reader, project_id, editor).input_id != inputs.input_id:
                raise Conflict('Editor or report changed. Refresh before saving.')

    return save_without_template(service, inputs, request_id, fingerprint, _authority(service, state), guard)


def save(preparation, open_preparation, project_id, editor, request_id, plan_id, *, receipt_only=False, replan=None):
    service = preparation.authoring
    state = service.live.recover_worksheet(service.repository.get(project_id))
    fingerprint = digest([editor, plan_id, replan] if replan else [editor, plan_id])
    if previous := _replay(service, state, request_id, fingerprint):
        return previous, True
    if receipt_only:
        # No receipt is expected for a no-op or a request lost before arrival.
        # Recheck the source and journal before offering a separate manual save.
        capture(preparation, project_id, editor)
        raise ReceiptMissing('No matching save receipt. Check the current report before saving again.')

    service.live.require_migrated_content(state)
    from .internal_state import uses_report_content
    if uses_report_content(state):
        information = preparation.read_information(project_id, service.project_context(project_id))
        if not information.template or not information.template.is_file():
            if plan_id or replan:
                raise Conflict('The approved template is unavailable. Discard the earlier preview before saving current edits.')
            return _save_independent_content(preparation, open_preparation, project_id, editor, state,
                                             request_id, fingerprint)

    publication = Publication()
    data, plan = plan_report(preparation, project_id, editor, expected_plan_id=plan_id or None,
                             publication=publication, replan=replan)
    if data is None:
        if uses_report_content(state) and not replan and plan['status'] == 'template_incompatible':
            return _save_independent_content(preparation, open_preparation, project_id, editor, state,
                                             request_id, fingerprint)
        raise Conflict(plan['reason'])

    def guard():
        # save_with_file holds the writer slot and has staged the *next* SQL
        # revision. Check the previous committed inputs in a separate reader.
        with open_preparation() as reader:
            verify_input(reader, project_id, editor, plan['input_id'])

    if not plan['word_changed'] and not plan['targets']:
        guard()
        return plan, False

    service.live.require_write(state)
    publication.verify()
    publication.evidence['incremental_save'] = dict(
        id=request_id, request=fingerprint, revision=state.revision + 1,
        authority=_authority(service, state), plan=plan)
    if plan['word_changed']:
        _publish(preparation, state, publication, data, plan, editor, guard)
    else:
        _verify_only(service, state, publication, guard)
    return plan, False
