"""Exercise the registry read boundary with independent project and Matrix IDs."""
import json

from sqlalchemy import event

from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixVersionModel as Matrix, ConfirmedMatrixStepQuantityModel as Quantity,
)
from backend.infrastructure.storage.models_report_authoring import ResultsWorksheetRevisionModel as Draft
from backend.infrastructure.storage.repositories.progress_reads import progress_inputs
from tests.integration.test_current_matrix_steps import editor


def _read(session, active):
    statements = []
    connection = session.connection()

    def record(*args):
        statements.append(args[2])

    event.listen(connection, "before_cursor_execute", record)
    try:
        facts = progress_inputs(session, active, list(active.values()), detailed=False)
    finally:
        event.remove(connection, "before_cursor_execute", record)
    return len(statements), facts


def test_registry_batches_continuing_plans_and_keeps_projects_separate(editor):
    _, factory = editor
    with factory() as session:
        # Populate just the storage projections needed by this read in the temporary database.
        active = {f"test-{i}": f"new-{i}" for i in range(40)}
        for i, project in enumerate(active):
            for revision, prefix in enumerate(("old", "new"), 1):
                mid = f"{prefix}-{i}"
                session.add(Matrix(confirmed_matrix_id=mid, project_id=project, confirmed_revision=revision,
                                   project_matrix_draft_id=mid, source_import_id=project, source_snapshot_id=project,
                                   is_active_authority=revision == 2, status="confirmed", confirmed_by="Lab",
                                   confirmed_at="2026-12-01T00:00:00Z"))
                session.add(Quantity(confirmed_step_quantity_id=mid, confirmed_matrix_id=mid,
                                     confirmed_group_id=mid, confirmed_row_id=mid, step_sequence=revision,
                                     draft_group_id=mid, draft_row_id=mid, source="manual",
                                     execution_scope_id=f"old-{i}" if revision == 2 else None,
                                     confirmed_at="2026-12-01T00:00:00Z"))
        session.flush()
        for populated in (False, True):
            if populated:
                for i, project in enumerate(active):
                    mid = f"old-{i}"
                    payload = dict(group_id=mid, row_id=mid, step_token="1", result=project, basis="none",
                                   comment="Refer", observation="Note", version=1, decision=None)
                    session.add(Draft(project_id=project, matrix_id=mid, group_id=mid, row_id=mid,
                                      step_token="1", version=1, request_id=mid, request_sha256="0" * 64,
                                      saved_at="2026-12-01T00:00:00Z", payload_json=json.dumps(payload)))
                session.flush()
            counts = []
            for size in (1, 10, 40):
                subset = dict(list(active.items())[:size])
                count, facts = _read(session, subset)
                counts.append(count)
                for project, matrix in subset.items():
                    drafts = facts[project]["drafts"]
                    expected = [(matrix, "2", project)] if populated else []
                    assert [(d["row_id"], d["step_token"], d["result"]) for d in drafts] == expected
            print("Registry SQL for 1, 10, 40 projects", populated, counts)
            assert max(counts) == min(counts), counts
