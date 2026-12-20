"""Reconcile the exact Word installation after a failed database commit, without a second write."""
from dataclasses import asdict, replace
from hashlib import sha256

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict, ReportMapping, ReportSource
from . import first_report
from .live import _binding, bound, latest


def intent(previous, updated):
    return dict(incremental=True, project=previous.project_id, revision=previous.revision,
                parent=asdict(latest(previous)) if previous.outputs else None, binding=updated.live,
                base=updated.base_source_id, record=updated.outputs[-1],
                sources=[asdict(s) for s in updated.sources if s not in previous.sources],
                mappings=None if previous.mappings == updated.mappings else [asdict(m) for m in updated.mappings])


def recover_incremental(live, state, journal, receipt):
    parent = latest(state) if state.outputs else None
    record = receipt['record']
    source = ReportSource(**record['artifact'])
    if (state.project_id != receipt['project'] or receipt['revision'] != state.revision
            or receipt['parent'] != (asdict(parent) if parent else None)
            or record['output_id'] != source.source_id or record.get('parent_output_id') != (parent and parent.source_id)):
        raise Conflict('Cannot match the interrupted save to this revision. Preserve the original for review.')
    location = live._location(state)
    path = location.bound(receipt['binding'])
    if (source.file_name != path.name or _binding(state, location, path) != receipt['binding']
            or (bound(state) and location.bound(state.live) != path)):
        raise Conflict('The project or file location changed. Check the interrupted save.')
    if not journal.installed(path, receipt):
        # A crash between staging and replacement may leave only the original.
        if ((bound(state) and sha256(live.files.read(path)).hexdigest() == parent.sha256)
                or (not bound(state) and not path.exists())):
            journal.clear()
            return state
        raise Conflict('Another file is present after an interrupted save. Compare both versions before recovery.')
    live.require_write(state)
    data = live.service.assets.read(state.project_id, source)
    if sha256(data).hexdigest() != source.sha256 or data != live.files.read(path):
        raise Conflict('Word changed after installation. Keep both versions for review.')
    sources = tuple(ReportSource(**s) for s in receipt['sources'])
    for retained in sources:
        live.service.assets.read(state.project_id, retained)
    mappings = state.mappings
    if receipt['mappings'] is not None:
        mappings = tuple(ReportMapping(**dict(m, sample_ids=tuple(m['sample_ids']))) for m in receipt['mappings'])
    restored = replace(state, live=receipt['binding'], base_source_id=receipt['base'],
                       sources=(*state.sources, *sources), mappings=mappings, outputs=(*state.outputs, record))

    def verify():
        live.require_write(state)
        if (live._location(state) != location or not journal.installed(path, receipt)
                or live.files.read(path) != data or journal.read() != receipt):
            raise Conflict('The report changed during recovery. Check the project folder.')

    saved = live.repo.save_with_file(restored, state.revision, verify)
    journal.clear()
    from .wording_workflow import published_wording
    published_wording(live.service, saved, first=first_report.preparing(state))
    return saved
