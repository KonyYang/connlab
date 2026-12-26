from datetime import datetime, timezone
from uuid import uuid4
from sqlalchemy import select
from backend.infrastructure.storage.models_group_completion import GroupCompletionEventModel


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

    def progress_inputs(self, active, matrices, *, detailed):
        from .progress_reads import progress_inputs
        return progress_inputs(self.session, active, matrices, detailed=detailed)

    def save(self, project_id, group_lineage, group_key, matrix_revision, signature, completed, completed_at, description=None):
        self.session.add(GroupCompletionEventModel(event_id=uuid4().hex, project_id=project_id,
                         group_lineage=group_lineage, group_key=group_key, matrix_revision=matrix_revision, signature=signature, completed=completed,
                         completed_at=completed_at, description=description, recorded_at=datetime.now(timezone.utc).isoformat()))
        self.session.flush()
