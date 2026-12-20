"""Complete an interrupted worksheet publication without reconstructing or republishing Word."""
from dataclasses import replace
from hashlib import sha256

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict, ReportSource
from . import first_report
from .worksheet_drafts import _digest


def stage_receipt(state, record, binding):
    # The immutable candidate already holds the complete Result / Comment pair.
    evidence = record['evidence']
    rows = [{k: v for k, v in row.items() if k not in ('result', 'comment')}
            for row in evidence['worksheet_rows']]
    return dict(project=state.project_id, revision=state.revision, parent=record['parent_output_id'],
                first=first_report.preparing(state), binding=binding, artifact=record['artifact'],
                evidence=dict(evidence, worksheet_rows=rows))


def _reconstruct(service, state, receipt, data, binding):
    from .worksheet_adoption import _index
    actual = _index(*service.read_worksheet(data))
    evidence = receipt['evidence']
    rows = []
    for entry in evidence['worksheet_rows']:
        word = actual.get((entry['label'], entry['step_token']))
        if not word or _digest(word[:2]) != entry['context']:
            raise Conflict('The published worksheet context changed. Keep the report and review its history.')
        rows.append(dict(entry, result=word[2][0], comment=word[2][1]))
    artifact = receipt['artifact']
    record = dict(output_id=artifact['source_id'], artifact=artifact, base_source_id=state.base_source_id,
                  operation='worksheet_update', live_reason='Confirmed test observations', status='needs_review',
                  parent_output_id=receipt['parent'], issues=state.outputs[-1].get('issues', []),
                  evidence=dict(evidence, worksheet_rows=rows))
    return replace(state, live=binding, outputs=(*state.outputs, record))


def recover(live, state):
    from .live import _binding, latest
    journal = live.service.assets.worksheet_publication(state.project_id, state.revision)
    receipt = journal.read()
    if receipt is None:
        return state
    if receipt.get('incremental'):
        from .incremental_recovery import recover_incremental
        return recover_incremental(live, state, journal, receipt)
    if not state.outputs:
        return state
    previous = latest(state)
    first = first_report.preparing(state)
    if (receipt['revision'] != state.revision or receipt['project'] != state.project_id
            or receipt['parent'] != previous.source_id or receipt['first'] != first
            or receipt['evidence']['expected_sha256'] != previous.sha256):
        return state
    location = live._location(state)
    path = location.bound(receipt['binding'])
    binding = _binding(state, location, path)
    if binding != receipt['binding'] or (not first and location.bound(state.live) != path):
        return state
    artifact = ReportSource(**receipt['artifact'])
    if artifact.file_name != path.name or not journal.installed(path, receipt):
        return state
    data = live.files.read(path)
    if sha256(data).hexdigest() != artifact.sha256:
        return state
    live.require_write(state)
    live.service.assets.read(state.project_id, previous)
    if live.service.assets.read(state.project_id, artifact) != data:
        raise Conflict('The retained worksheet does not match the published report.')
    updated = _reconstruct(live.service, state, receipt, data, binding)

    def verify():
        live.require_write(state)
        if (live._location(state) != location or live.files.read(path) != data
                or not journal.installed(path, receipt) or journal.read() != receipt):
            raise Conflict('The worksheet changed during recovery. Check the current Word report.')

    # Reserve the same next revision as the interrupted write, without issuing
    # any new engineer decision. Comparison still checks each current signature.
    saved = live.repo.save_with_file(updated, state.revision, verify)
    journal.clear()
    from .wording_workflow import published_wording
    published_wording(live.service, saved, first=first)
    return saved
