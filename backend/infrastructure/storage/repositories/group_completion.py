from datetime import datetime, timezone
from uuid import uuid4
import json
from sqlalchemy import select
from backend.infrastructure.storage.models_group_completion import GroupCompletionEventModel, ManagementEvent


class GroupCompletionRepository:
    def __init__(self, session):
        self.session = session

    def list_by_project(self, project_id):
        return self.list_many([project_id]).get(project_id, [])

    def list_many(self, projects):
        result = {}
        for event in self.session.scalars(select(GroupCompletionEventModel).where(
                GroupCompletionEventModel.project_id.in_(projects)
        ).order_by(GroupCompletionEventModel.recorded_at.desc(), GroupCompletionEventModel.event_id.desc())):
            result.setdefault(event.project_id, []).append(event)
        return result

    def management(self, projects):
        return management_history(self.session, projects)

    def append_management(self, project_id, event):
        from .results_worksheet import WorksheetRepository
        record = ManagementEvent(project_id=project_id, sequence=event['sequence'],
                                 request_id=event['request_id'], payload_json=json.dumps(event, ensure_ascii=False))
        WorksheetRepository(self.session).reserve(project_id, event['matrix_id'], [record])

    def progress_inputs(self, active, matrices, *, detailed):
        from .progress_reads import progress_inputs
        return progress_inputs(self.session, active, matrices, detailed=detailed)

    def save(self, project_id, group_lineage, group_key, matrix_revision, signature, completed, completed_at, description=None):
        self.session.add(GroupCompletionEventModel(event_id=uuid4().hex, project_id=project_id,
                         group_lineage=group_lineage, group_key=group_key, matrix_revision=matrix_revision, signature=signature, completed=completed,
                         completed_at=completed_at, description=description, recorded_at=datetime.now(timezone.utc).isoformat()))
        self.session.flush()


def management_history(session, projects):
    from backend.domain.group_management import decode_events
    rows = session.scalars(select(ManagementEvent).where(
        ManagementEvent.project_id.in_(projects)).order_by(ManagementEvent.sequence))
    grouped = {}
    for row in rows:
        grouped.setdefault(row.project_id, []).append(vars(row))
    return {key: decode_events(key, records) for key, records in grouped.items()}
