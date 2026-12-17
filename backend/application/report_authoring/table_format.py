"""Explicit format-only repair of the retained, current project Word."""
from backend.domain.report_authoring import ReportAuthoringConflict
from .live import bound, latest
from .project_information import digest


class TableFormatRepair:
    def __init__(self, service, repair):
        self.service = service
        self.repair = repair

    def _review(self, project_id, request):
        service = self.service
        state, context = service._editable(project_id, request.expected_revision)
        if not service.live or not bound(state):
            raise ReportAuthoringConflict('Connect the existing project Word before repairing table formatting.')
        service.live.require_write(state)
        output = service._current_output(state, request.output_id)
        source = latest(state)
        if source.sha256 != request.output_sha256:
            raise ReportAuthoringConflict('The project Word changed. Review the current version again.')
        service.assets.read(project_id, source)
        cells = self.repair(service.assets.path(project_id, source))
        signature = digest(['table_format', project_id, state.revision, context, output['output_id'],
                            source.sha256, cells])
        return state, context, output, dict(cells=cells, preview_sha256=signature)

    def preview(self, project_id, request):
        return self._review(project_id, request)[-1]

    def apply(self, project_id, request):
        state, context, output, plan = self._review(project_id, request)
        if not plan['cells'] or request.preview_sha256 != plan['preview_sha256']:
            raise ReportAuthoringConflict('Table formatting changed or is already complete. Preview again.')

        def generate(source, target):
            if self.repair(source, target) != plan['cells']:
                raise ReportAuthoringConflict('The repair no longer matches the preview. Review the current Word.')

        # The retained Word is the sole format source. The standard copy path rechecks
        # its checksum, revision and project authority and preserves the parent version.
        return self.service._updated_copy(state, context, output, 'table_format', state.revision,
            generate, lambda: self.service.live.require_write(state), {'table_format': plan})
