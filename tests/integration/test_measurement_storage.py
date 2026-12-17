"""Isolated Chapter 6 evidence history, schema upgrade and project-library transfer."""
from hashlib import sha256
import json
from pathlib import Path
import shutil
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from backend.domain.report_authoring import ReportAuthoringConflict, ReportSource
from backend.infrastructure.files.report_authoring_assets import ReportAuthoringAssets
from backend.infrastructure.project_library.ownership import capture, validate_relations
from backend.infrastructure.storage.database import init_db
from tests.fixtures.project_library.full_graph import GROUP_ID, ROW_ID, seed_full_graph
from tests.integration.test_internal_report_generation_api import lab
from tests.integration.test_measurement_api import BASE, ok
from tests.integration.test_measurement_resistance import (
    _plan, prepare, readings, recovered, review as import_review,
)
from tests.integration.test_project_library_portability import (
    app_at, confirm, test_legacy_portable_snapshot_without_optional_families_restores as legacy_restore,
)


TABLES = ("measurement_review_revisions", "measurement_source_revisions")
SOURCE = "a" * 32
CONTENT = b"Isolated measurement evidence only"
DIGEST = sha256(CONTENT).hexdigest()
MATRIX = "cmv-1"
AT = "2026-12-16T03:04:05Z"


def source(**extra):
    return dict(id=SOURCE, name="DWV.xlsx", sha256=DIGEST, size_bytes=len(CONTENT),
                aliases=["Test results/DWV.xlsx"], version=1, profile="ir-dwv.v1",
                warnings=[], blocks=[{"block_id": "Electrical!B10", "records": [{"value": "5"}]}],
                created_at=AT, origin="folder") | extra


def review(version=1, **changes):
    row = dict(id=SOURCE + ":Electrical!B10", source_id=SOURCE, target_id="resolved",
               group_id=GROUP_ID, row_id=ROW_ID, step_token="2", version=version, status="confirmed")
    return dict(request_id=str(uuid4()), digest=DIGEST, action="confirm",
                saved_at=AT, rows=[row | changes], skipped=[])


def test_existing_database_upgrades_without_replacing_project(tmp_path):
    with seed_full_graph(tmp_path / "old") as graph, graph["lab"]["factory"]() as session:
        engine = session.get_bind()
        for name in TABLES:
            session.execute(text(f'DROP TABLE IF EXISTS "{name}"'))
        session.commit()
        before = capture(session, "P1")
        init_db(engine)
        init_db(engine)
        assert set(TABLES) <= set(inspect(engine).get_table_names())
        assert capture(session, "P1") == before


def test_storage_is_transactional_guarded_and_project_scoped(lab):
    from backend.infrastructure.storage.repositories.measurement_import import MeasurementStore

    command = review()
    with lab["factory"]() as session:
        store = MeasurementStore(session)
        store.append_sources("P1", [source()])
        store.append_review("P1", MATRIX, command)
        session.rollback()
        assert not store.sources("P1")
        assert not store.reviews("P1", MATRIX)
        alias = source(id="b" * 32, name="Copy.xlsx", ref_id=SOURCE, version=2, blocks=[])
        store.append_sources("P1", [source(), alias])
        store.append_review("P1", MATRIX, command)
        session.commit()

    with lab["factory"]() as session:
        store = MeasurementStore(session)
        assert store.sources("P1") == [source(), alias]
        assert store.sources("P1", details=False) == [{k: v for k, v in s.items() if k != "blocks"}
                                                       for s in (source(), alias)]
        assert not store.sources("other")
        assert not store.receipt("other", command["request_id"])
        assert store.receipt("P1", command["request_id"]) == command | dict(matrix_id=MATRIX)
        for bad in (command, review(), review(2, source_id="other"), review(2, id=SOURCE + ":wrong"),
                    review(2, step_token="2(a)"), review(2, row_id="foreign")):
            with pytest.raises(ReportAuthoringConflict):
                store.append_review("P1", MATRIX, bad)
            session.rollback()
        with pytest.raises(ReportAuthoringConflict):
            store.append_sources("P1", [source(id="c"*32, version=3, ref_id="foreign", blocks=[])])
        session.rollback()
        with pytest.raises(ReportAuthoringConflict):
            store.append_review("P1", "inactive", review())
        session.rollback()
        with pytest.raises(ReportAuthoringConflict):
            store.append_review("P1", MATRIX, review(2), expected_revision=0)
        session.rollback()
        revision = review(2)
        store.append_review("P1", MATRIX, revision)
        session.commit()
        assert [r["request_id"] for r in store.reviews("P1", MATRIX)] == [
            command["request_id"], revision["request_id"]]


@pytest.mark.parametrize("missing", [TABLES, (*TABLES, "results_worksheet_revisions")])
def test_pre_import_snapshot_keeps_its_verified_identity(tmp_path, missing):
    legacy_restore(tmp_path, missing)


def test_portable_transfer_includes_measurements_original_and_receipt(tmp_path):
    from backend.infrastructure.storage.repositories.measurement_import import MeasurementStore

    command = review()
    asset = ReportSource(SOURCE, "evidence", "DWV.xlsx", DIGEST, len(CONTENT), AT)
    with seed_full_graph(tmp_path / "A") as graph:
        lab_a = graph["lab"]
        ReportAuthoringAssets(lab_a["settings"].data_dir / "report_authoring_assets").retain("P1", asset, CONTENT)
        with lab_a["factory"]() as session:
            store = MeasurementStore(session)
            store.append_sources("P1", [source()])
            store.append_review("P1", MATRIX, command)
            session.commit()
            rows = capture(session, "P1")
            assert validate_relations(rows | {"measurement_source_revisions": []})
            unbound = rows["measurement_source_revisions"][0] | {"metadata_json": "{}"}
            assert validate_relations(rows | {"measurement_source_revisions": [unbound]})
            invalid = rows["measurement_review_revisions"][0] | {
                "payload_json": json.dumps(review(1, step_token="2(a)"))}
            assert validate_relations(rows | {"measurement_review_revisions": [invalid]})
            assert validate_relations(rows | {"measurement_review_revisions": [
                rows["measurement_review_revisions"][0] | {"revision": 3}]})
        client = lab_a["client"]
        root = str(graph["project_root"])
        plan = client.post("/api/project-library/intake-plan", json={"sources": [root]}).json()
        batch = client.post("/api/project-library/batches", json={
            **{k: plan[k] for k in ("plan_id", "fingerprint")}, "selected": [root]}).json()
        member = batch["items"][0]["member_id"]
        info = client.get(f"/api/project-library/members/{member}/portable").json()
        ready = client.post(f"/api/project-library/members/{member}/prepare",
                            json={"fingerprint": info["fingerprint"]})
        assert ready.status_code == 200, ready.text
        assert ready.json()["status"] == "current"
    client_b, settings_b, engine_b = app_at(tmp_path / "B")
    try:
        plan = client_b.post("/api/project-library/restore-plan", json={"folder": root}).json()
        assert plan["status"] == "ready", plan
        received = confirm(client_b, "/api/project-library/restore", plan)
        assert received["member"]["snapshot_status"] == "current"
        with Session(engine_b) as session:
            copied = MeasurementStore(session)
            assert copied.sources("P1") == [source()]
            assert copied.receipt("P1", command["request_id"]) == command | {"matrix_id": MATRIX}
            assert not session.execute(text("PRAGMA foreign_key_check")).all()
        assets = ReportAuthoringAssets(settings_b.data_dir / "report_authoring_assets")
        assert assets.read("P1", asset) == CONTENT
        assets.path("P1", asset).write_bytes(b"damaged isolated copy")
        restored_member = received["member"]["member_id"]
        damaged = client_b.get(f"/api/project-library/members/{restored_member}/portable").json()
        assert damaged["status"] == "unavailable", damaged
        assert "original measurement file" in " ".join(damaged["blockers"])
    finally:
        engine_b.dispose()


def test_current_signed_measurements_restore_from_a_project_snapshot_without_computer_a(tmp_path, lab):
    content = readings(delta=True)
    client_a = lab["client"]
    from backend.api.routes_local_identity import get_profile_service
    get_profile_service(lab["settings"]).save("QA")
    _plan(lab, delta=True)
    _, request = prepare(client_a, content)
    signed = ok(client_a.post(BASE + "/confirm", json=request))
    assert signed["saved"] == 2
    before = import_review(client_a)
    assert [r["status"] for r in before["rows"]] == ["confirmed", "confirmed"]

    from backend.infrastructure.storage.models_report_authoring import ResultsWorksheetRevisionModel
    from backend.infrastructure.storage.repositories.measurement_import import MeasurementStore
    with lab["factory"]() as session:
        store = MeasurementStore(session)
        current_source = store.sources("P1")[0]
        current_review = store.reviews("P1", MATRIX)[0]
        current_drafts = [{column.name: getattr(row, column.name) for column in row.__table__.columns}
                          for row in session.query(ResultsWorksheetRevisionModel).filter_by(project_id="P1")]
    asset = ReportSource(current_source["id"], "evidence", current_source["name"], current_source["sha256"],
                         current_source["size_bytes"], current_source["created_at"])
    original_assets = ReportAuthoringAssets(lab["settings"].data_dir / "report_authoring_assets")
    assert original_assets.read("P1", asset) == content

    with seed_full_graph(tmp_path / "A") as graph:
        lab_a = graph["lab"]
        _plan(lab_a, delta=True)
        ReportAuthoringAssets(lab_a["settings"].data_dir / "report_authoring_assets").retain("P1", asset, content)
        with lab_a["factory"]() as session:
            store = MeasurementStore(session)
            store.append_sources("P1", [current_source])
            store.append_review("P1", MATRIX, current_review)
            for draft in current_drafts:
                session.merge(ResultsWorksheetRevisionModel(**draft))
            session.commit()
        root = str(graph["project_root"])
        plan = lab_a["client"].post("/api/project-library/intake-plan", json={"sources": [root]}).json()
        batch = lab_a["client"].post("/api/project-library/batches", json={
            **{k: plan[k] for k in ("plan_id", "fingerprint")}, "selected": [root]}).json()
        member = batch["items"][0]["member_id"]
        from dataclasses import replace
        from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
        with lab_a["factory"]() as session:
            reports = ReportAuthoringRepository(session)
            current = reports.get("P1")
            reports.save(replace(current, outputs=(), customer_outputs=(), live=None), current.revision)
            session.commit()
        info = lab_a["client"].get(f"/api/project-library/members/{member}/portable").json()
        ready = lab_a["client"].post(f"/api/project-library/members/{member}/prepare",
                                    json={"fingerprint": info["fingerprint"]})
        assert ready.status_code == 200, ready.text
        travelling = tmp_path / "USB" / Path(root).name
        shutil.copytree(root, travelling)

    for name in ("connlab.sqlite3", "data", "projects", "templates", "public-history"):
        old = tmp_path / "A" / name
        if old.exists():
            old.rename(old.with_name(name + "-unavailable"))

    client_b, settings_b, engine_b = app_at(tmp_path / "B")
    try:
        plan = client_b.post("/api/project-library/restore-plan", json={"folder": str(travelling)}).json()
        assert plan["status"] == "ready", plan
        restored = confirm(client_b, "/api/project-library/restore", plan)
        assert restored["member"]["snapshot_status"] == "current"

        from backend.api import dependencies as deps
        from backend.api.main import app

        def session_b():
            with Session(engine_b) as session:
                yield session
                session.commit()

        app.dependency_overrides[deps.get_settings] = lambda: settings_b
        app.dependency_overrides[deps.get_session] = session_b
        client = TestClient(app, raise_server_exceptions=False)
        try:
            current = import_review(client)
            differences = [{key: (old.get(key), row.get(key)) for key in (
                "project_dl", "source_fingerprint", "word_basis", "target_hash", "draft_version",
                "summary", "suggested", "confirmed_by") if old.get(key) != row.get(key)}
                           for row, old in zip(current["rows"], before["rows"], strict=True)]
            assert [r["status"] for r in current["rows"]] == ["confirmed", "confirmed"], differences
            for row, previous in zip(current["rows"], before["rows"], strict=True):
                assert row["confirmed_by"] == previous["confirmed_by"]
                assert row["confirmed_at"] == previous["confirmed_at"]
                assert row["version"] == previous["version"]
            assert [r["status"] for r in recovered(client)["measurements"]] == ["confirmed", "confirmed"]
            assert len(current["sources"]) == 1 and current["sources"][0]["current"]
            assert current["sources"][0]["sha256"] == sha256(content).hexdigest()
            with Session(engine_b) as session:
                assert MeasurementStore(session).receipt("P1", request["request_id"])
            duplicate = ok(client.post(BASE + "/confirm", json=request))
            assert duplicate["saved"] == 2, duplicate
            with Session(engine_b) as session:
                assert not session.execute(text("PRAGMA foreign_key_check")).all()
                assert session.execute(text(
                    "SELECT COUNT(*) FROM measurement_review_revisions WHERE project_id='P1' AND matrix_id='cmv-1'",
                )).scalar_one() == 1
        finally:
            app.dependency_overrides.clear()
    finally:
        engine_b.dispose()
