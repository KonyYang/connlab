"""Exercise the current Matrix and its fee and measurement consumers through separate sessions."""
from sqlalchemy.orm import Session

from backend.api.dependencies import get_report_authoring_service, get_settings
from backend.api.main import app
from backend.infrastructure.storage.repositories.confirmed_fee_authority import ConfirmedFeeAuthorityRepository
from backend.infrastructure.storage.repositories.current_matrix import enable_current_copy
from backend.infrastructure.storage.repositories.fee_evaluation_pricing_draft_edit import (
    FeeEvaluationPricingDraftEditRepository,
)
from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
from tests.integration.test_current_matrix_steps import confirm_response, editor, ok, publish, reorder, snapshot, target
from tests.integration.test_current_step_portability import _confirm_operator_fee, _export_project, _map_source, png
from tests.integration.test_project_library_portability import app_at
from tests.integration.test_project_library_step_execution import _restore_and_prepare


def _check_current_charge(client, step):
    pricing = ok(client.get("/api/projects/P1/confirmed-matrix/fee-evaluation/pricing-draft"))
    assert pricing["status"] == "current_v2"
    charge, = [r for r in pricing["payload"]["rows"] if r["notes"] == "Manual allowance"]
    assert (charge["confirmed_group_id"], charge["confirmed_row_id"], charge["step_token"],
            charge["testing_fee"]) == (step["group_id"], step["row_id"], step["step_token"], "25")


def _check_temperature(db, settings, step, data):
    key = {k: v for k, v in step.items() if k != "matrix_id"}
    service = get_report_authoring_service(db, settings)
    recovered = service.worksheet().recover("P1", step["matrix_id"])
    assert recovered["blocked"] == [key]
    links = service.worksheet().store.associated_steps("P1", step["matrix_id"])
    assert links == {(step["group_id"], step["row_id"], step["step_token"])}
    record = ReportAuthoringRepository(db).get("P1")
    measurement, = record.mappings
    assert (measurement.kind, measurement.value, measurement.sample_ids) == ("temperature", "20", ("SN2",))
    source, = [s for s in record.sources if s.source_id == measurement.source_id]
    assert service.assets.read("P1", source) == data


def test_current_fee_and_temperature_after_reorder_and_second_publication(editor, tmp_path):
    client, factory = editor
    initial = snapshot(factory)
    data = b"Sample,Rise\nSN2,20\n"
    _map_source(client, 0, "temperature", "rise.csv", data, target(initial, 3), "20")
    _confirm_operator_fee(client, factory, target(initial, 1))
    with factory() as db:
        receipts = ConfirmedFeeAuthorityRepository(db).list_by_project("P1")
        enable_current_copy(db, "P1")
        db.commit()

    def edit_note(plan):
        plan["groups"][0]["sample_note"] = "Photos optional."

    for change in (reorder, edit_note):
        publish(client, change)
        current = snapshot(factory)
        assert target(current, 3) == target(initial, 3)
        assert target(current, 2) == dict(target(initial, 1), step_token="2")
        _check_current_charge(client, target(current, 2))
        with factory() as db:
            _check_temperature(db, app.dependency_overrides[get_settings](), target(current, 3), data)
            assert ConfirmedFeeAuthorityRepository(db).list_by_project("P1") == receipts

    source = _export_project(client, factory, tmp_path, expected_records=0)
    restored, settings, engine = app_at(tmp_path / "restored")
    try:
        _restore_and_prepare(restored, source, expected_records=0)
        with Session(engine) as db:
            _check_temperature(db, settings, target(initial, 3), data)
            assert ConfirmedFeeAuthorityRepository(db).list_by_project("P1") == receipts
            pricing = FeeEvaluationPricingDraftEditRepository(db).get_latest_by_project("P1")
            assert pricing.confirmed_revision == current.version.confirmed_revision
            charge, = [r for r in pricing.edited_values.rows if r.notes == "Manual allowance"]
            assert (charge.confirmed_row_id, charge.step_token, charge.testing_fee) == (
                target(initial, 1)["row_id"], "2", "25")
    finally:
        restored.close()
        engine.dispose()


def test_current_photo_and_temperature_move_without_relabelling_a_different_experiment(editor):
    client, factory = editor
    with factory.begin() as db:
        enable_current_copy(db, 'P1')
    before = snapshot(factory)
    revision = _map_source(client, 0, 'photo', 'housing.png', png('blue'), target(before, 1), 'Housing')
    data = b'Sample,Rise\nSN2,20\n'
    _map_source(client, revision, 'temperature', 'rise.csv', data, target(before, 3), '20')
    with factory() as db:
        originals = ReportAuthoringRepository(db).get('P1')

    def swap(plan):
        for cell in plan['cells']:
            cell['cell_value'] = {'1': '3', '2': '2', '3': '1'}[cell['cell_value']]

    publish(client, swap)
    plan = snapshot(factory)
    refused = confirm_response(client, lambda d: d['rows'][2].update(condition='500 A'))
    assert refused.status_code == 409
    assert snapshot(factory) == plan
    with factory() as db:
        report = ReportAuthoringRepository(db).get('P1')
        assert report.sources == originals.sources
        assert {m.kind: m.step_token for m in report.mappings} == {'photo': '3', 'temperature': '1'}
        assert [(m.source_id, m.value, m.confirmed_at) for m in report.mappings] == [
            (m.source_id, m.value, m.confirmed_at) for m in originals.mappings]
        service = get_report_authoring_service(db, app.dependency_overrides[get_settings]())
        step = target(plan, 1)
        assert service.worksheet().store.associated_steps('P1', step['matrix_id']) == {
            (step['group_id'], step['row_id'], '1')}
