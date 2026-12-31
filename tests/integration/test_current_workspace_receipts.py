"""Installation proof can outlive a working edit, never authorize another publication."""
from uuid import uuid4

import pytest
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from tests.integration.test_current_matrix_workspace import (
    _current, _stored, action, chapter_edit, editor, enter, ok, workspace,
)


@pytest.mark.parametrize("change", ["chapter", "replaced", "none"])
def test_reconcile_only_the_original_installation_after_interrupted_commit(workspace, monkeypatch, change):
    client = workspace["client"]
    state = enter(client)
    assert state["live"]["current_workspace"]
    view = _current(workspace)
    target = ok(action(client, "inspect-output", state, **view))
    path = workspace["folder"] / target["file_name"]
    command = dict(**view, request_id=str(uuid4()), target_review=target["target_review"])
    commit = Session.commit

    def interrupt(session):
        if path.exists():
            raise SQLAlchemyError("Commit failed after installation")
        return commit(session)

    with monkeypatch.context() as guard:
        guard.setattr(Session, "commit", interrupt)
        assert action(client, "generate", state, **command).status_code == 503
    if change != "none":
        ok(chapter_edit(client, enter(client), "Written in a second window"))
        assert _stored(workspace).outputs[-1]["output_id"] != state["outputs"][-1]["output_id"]
    if change == "replaced":
        retained = path.rename(workspace["root"] / "operator-copy.docx")
        path.write_bytes(retained.read_bytes())
    witness = path.read_bytes(), path.stat().st_mtime_ns
    for attempt in range(2):
        response = action(client, "generate", state, **command, receipt_only=True)
        if change == "replaced":
            assert response.status_code == 409
            assert response.json()["detail"]["code"] == "report_generation_review"
            assert ok(action(client, "inspect-output", enter(client), **_current(workspace)))["exists"]
        else:
            saved = ok(response)
            assert saved["live"]["checked_generation_id"] == command["request_id"]
            assert saved["live"]["generated_current"] is (change == "none")
            if attempt:
                assert saved["revision"] == first
            first = saved["revision"]
        assert (path.read_bytes(), path.stat().st_mtime_ns) == witness
        assert len(_stored(workspace).outputs) == 1
