"""A portable current plan is self-contained on every machine, including after editing."""
import json
from pathlib import Path
import shutil

from backend.api.dependencies import get_session, get_settings
from backend.api.main import app
from backend.domain import step_execution
from backend.infrastructure.project_library.files import PORTABLE_FILE
from backend.infrastructure.storage.database import create_session_factory
from backend.infrastructure.storage.repositories.current_matrix import enable_current_copy
from tests.integration.test_current_matrix_steps import editor, ok, publish, reorder, snapshot, target
from tests.integration.test_current_step_portability import _export_project
from tests.integration.test_project_library_portability import app_at
from tests.integration.test_project_library_step_execution import LIBRARY, _prepare, _restore_and_prepare, _write_packet
from tests.integration.test_worksheet_drafts import DRAFTS
from tests.integration.test_worksheet_tested import TESTED, command


def _packet(folder):
    return json.loads((folder / PORTABLE_FILE).read_text(encoding="utf-8"))["body"]


def _use_restored_project(monkeypatch, settings, engine):
    factory = create_session_factory(engine)

    # Use the application's transaction lifetime, including its post-commit portable snapshot.
    monkeypatch.setattr("backend.api.dependencies.get_session_factory", lambda: factory)
    monkeypatch.delitem(app.dependency_overrides, get_session)
    monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: settings)
    return factory


def _check_visual(client, step, *, tested):
    params = {"matrix_id": step["matrix_id"]}
    row, = ok(client.get(DRAFTS, params=params))["rows"]
    assert all(row[k] == step[k] for k in ("group_id", "row_id", "step_token"))
    assert (row["result"], row["comment"]) == ("No detriment", "Pass")
    progress = ok(client.get(TESTED, params=params))
    assert [r["step_token"] for r in progress["rows"] if r["effective_tested"]] == (
        [step["step_token"]] if tested else [])
    return progress["revision"]


def test_current_plan_restores_edits_and_exports_again_without_previous_matrix(editor, tmp_path, monkeypatch):
    client, factory = editor
    with factory.begin() as db:
        enable_current_copy(db, "P1")

    def no_chain(*args, **kwargs):
        raise AssertionError("A current plan cannot need another Matrix to restore execution.")

    monkeypatch.setattr(step_execution, "replay_bound_steps", no_chain)
    first = target(snapshot(factory), 1)
    ok(client.post(TESTED, json=command(0, **first, current_execution=True)))
    publish(client, reorder)
    moved = target(snapshot(factory), 2)
    saved_revision = _check_visual(client, moved, tested=True)
    assert saved_revision > 0
    source = _export_project(client, factory, tmp_path, expected_records=0)
    for index, name in enumerate(("second", "third")):
        root, = _packet(source)["rows"]["confirmed_matrix_versions"]
        assert root["confirmed_matrix_id"] == first["matrix_id"]
        assert len(json.loads(root["current_execution_json"])) == 1
        library, settings, engine = app_at(tmp_path / name)
        try:
            member = _restore_and_prepare(library, source, expected_records=index)
            source = Path(member["folder_path"])
            with monkeypatch.context() as restored:
                factory = _use_restored_project(restored, settings, engine)
                assert _check_visual(client, moved, tested=index == 0) == saved_revision
                if index == 0:
                    publish(client, reorder)
                    moved = target(snapshot(factory), 1)
                    revision = _check_visual(client, moved, tested=True)
                    ok(client.post(TESTED, json=command(revision, "clear", **moved, current_execution=True)))
                    saved_revision = _check_visual(client, moved, tested=False)
                    assert saved_revision > revision
                    event, = _packet(source)["rows"]["step_execution_revisions"]
                    assert json.loads(event["payload_json"])["command"]["action"] == "clear"
                    _prepare(library, member["member_id"], expected_records=1)
        finally:
            library.close()
            engine.dispose()


def test_legacy_export_omits_current_format_and_restores_without_it(editor, tmp_path):
    source = _export_project(*editor, tmp_path, expected_records=0)
    root, = _packet(source)["rows"]["confirmed_matrix_versions"]
    assert "current_execution_json" not in root
    library, _, engine = app_at(tmp_path / "other")
    try:
        restored = _restore_and_prepare(library, source, expected_records=0)
        assert _packet(Path(restored["folder_path"]))["rows"]["confirmed_matrix_versions"] == [root]
    finally:
        library.close()
        engine.dispose()


def test_restore_rejects_malformed_current_bindings_before_copy(editor, tmp_path):
    client, factory = editor
    with factory.begin() as db:
        enable_current_copy(db, "P1")
    first_step = target(snapshot(factory), 1)
    ok(client.post(TESTED, json=command(0, **first_step, current_execution=True)))
    publish(client, reorder)
    source = _export_project(client, factory, tmp_path, expected_records=0)
    incoming = shutil.copytree(source, tmp_path / "incoming")
    library, settings, engine = app_at(tmp_path / "other")
    try:
        for damage in ("invalid execution", "orphan execution", "duplicate scope", "duplicate identity",
                       "wrong step", "inactive root", "extra Matrix"):
            packet = _packet(source)
            root, = packet["rows"]["confirmed_matrix_versions"]
            first, second, _ = packet["rows"]["confirmed_matrix_step_quantities"]
            if damage == "invalid execution":
                root["current_execution_json"] = "{}"
            elif damage == "orphan execution":
                entry, = json.loads(root["current_execution_json"])
                root["current_execution_json"] = json.dumps([dict(entry, step_token="99")])
            elif damage == "duplicate scope":
                second["execution_scope_id"] = first["execution_scope_id"]
            elif damage == "duplicate identity":
                second["step_id"] = first["step_id"]
            elif damage == "wrong step":
                first["step_sequence"] = 88
            elif damage == "inactive root":
                root["is_active_authority"] = False
            else:
                packet["rows"]["confirmed_matrix_versions"].append(
                    dict(root, confirmed_matrix_id="extra", is_active_authority=False, confirmed_revision=2))
            _write_packet(incoming, packet)
            review = ok(library.post(LIBRARY + "/restore-plan", json={"folder": str(incoming)}))
            assert review["status"] == "unavailable", (damage, review)
            assert "step" in " ".join(review["blockers"]).lower()
            assert not list(settings.projects_dir.iterdir())
    finally:
        library.close()
        engine.dispose()
