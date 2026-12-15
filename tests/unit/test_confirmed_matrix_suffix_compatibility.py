"""A confirmed cell keeps the exact identity its version recorded before suffix normalization."""

from dataclasses import replace
from decimal import Decimal

import pytest

from backend.application.confirmed_matrix_fee_draft_service import (
    BuildConfirmedMatrixFeeDraftCommand,
    ConfirmedMatrixFeeDraftService,
)
from backend.application.confirmed_matrix_test_record_preview_service import project_confirmed_matrix
from backend.domain.matrix_contact_measurement_models import (
    MatrixPointCategory, MatrixPointProfile, MatrixStepPointCategory, MatrixStepPointOverride,
)
from tests.unit.test_confirmed_matrix_fee_draft_service import (
    _ConfirmedStore, _fixture_row, _snapshot, _step_quantity,
)
from tests.unit.test_confirmed_matrix_fee_duration_authority import _authority


def _fee(snapshot):
    service = ConfirmedMatrixFeeDraftService(confirmed_store=_ConfirmedStore(active=snapshot))
    return service.build_draft(BuildConfirmedMatrixFeeDraftCommand(project_id="P1")).groups[0].line_items[0]


CASES = [("1 (a)", ""), ("1（a）", "（a）"), ("1 (a)", "(a)"), ("1（a）", "(a)")]


@pytest.fixture
def fee_inputs(monkeypatch):
    # Old spaced suffixes also raise a parsing warning. Check the inputs before the unchanged
    # review gate intentionally withholds the fee, and exercise the real calculation below.
    from backend.application import confirmed_matrix_fee_draft_line_builder as builder

    calculate = builder._calculate_line
    inputs = {}

    def capture(**kwargs):
        inputs.update(kwargs)
        return calculate(**kwargs)

    monkeypatch.setattr(builder, "_calculate_line", capture)
    return inputs


def _check_line(line, raw, suffix, expected):
    if raw == "1 (a)" and not suffix:
        assert line.review_required and line.units is None and line.testing_fee is None
        assert line.warnings[0].code == "step_token_parse_warning"
    else:
        assert line.units == expected


@pytest.mark.parametrize("raw,suffix", CASES)
def test_confirmed_fee_keeps_four_readings_per_sample_and_exact_step(raw, suffix, fee_inputs):
    row = _fixture_row("Contact Resistance (Low Level)")
    quantity = replace(_step_quantity(row=row, test_points_per_sample="2", readings_per_point="2"),
                       step_suffix_note=suffix or None)
    snapshot = _snapshot(row=row, cell_value=raw, step_quantities=(quantity,))
    line = _fee(snapshot)
    _check_line(line, raw, suffix, Decimal("20"))
    assert [q.total_readings for q in fee_inputs["step_quantities"]] == ["4"]
    if line.units is not None:
        assert line.testing_fee == Decimal("30")
    step = project_confirmed_matrix(snapshot).groups[0].steps[0]
    assert step.quantity.total_readings == "4" and (step.suffix_note or "") == suffix
    assert snapshot.cells[0].cell_value == raw


@pytest.mark.parametrize("raw,suffix", CASES)
def test_confirmed_fee_respects_registered_duration_without_quantity(raw, suffix, fee_inputs):
    row = _fixture_row("Long-term high temperature zone load")
    duration = _authority(confirmed_matrix_id="cmv-1", confirmed_group_id="cmg-1",
                          confirmed_row_id=row.confirmed_row_id, step_suffix_note=suffix)
    snapshot = replace(_snapshot(row=row, cell_value=raw), duration_authorities=(duration,))
    _check_line(_fee(snapshot), raw, suffix, Decimal("48"))
    assert fee_inputs["duration_authority"].normalized_hours == Decimal("48")


@pytest.mark.parametrize("raw,suffix", CASES)
@pytest.mark.parametrize("item", ["Contact Resistance (Low Level)", "CONTACT RESISTANCE, SPECIFIED CURRENT"])
def test_confirmed_fee_respects_the_registered_point_exception_without_quantity(raw, suffix, item, fee_inputs):
    row = _fixture_row(item)
    snapshot = _snapshot(row=row, cell_value=raw)
    snapshot = replace(snapshot, version=replace(
        snapshot.version,
        point_profile=MatrixPointProfile((MatrixPointCategory("HP", "1-4", True),)),
        point_overrides=(MatrixStepPointOverride(
            "pmdg-1", row.draft_row_id, 1, suffix, (MatrixStepPointCategory("HP", "2-3"),),
        ),),
    ))
    _check_line(_fee(snapshot), raw, suffix, Decimal("10"))
    assert [q.total_readings for q in fee_inputs["step_quantities"]] == ["2"]


def test_unrelated_suffix_cannot_supply_duration():
    row = _fixture_row("Long-term high temperature zone load")
    duration = _authority(confirmed_matrix_id="cmv-1", confirmed_group_id="cmg-1",
                          confirmed_row_id=row.confirmed_row_id, step_suffix_note="(b)")
    snapshot = replace(_snapshot(row=row, cell_value="1 (a)"), duration_authorities=(duration,))
    assert _fee(snapshot).units is None


@pytest.mark.parametrize("raw,suffix", CASES)
def test_quantity_comparison_and_reconfirmation_keep_the_same_draft_identity(raw, suffix):
    from backend.application.matrix_step_quantity_authority_builder import build_confirmed_step_quantities
    from backend.application.matrix_step_quantity_authority_comparison import step_quantity_authority_matches
    from tests.unit.test_matrix_step_quantity_authority_comparison import _confirmed, _draft

    draft, confirmed = _draft(), _confirmed(family_count="4")
    draft = replace(draft, cells=(replace(draft.cells[0], cell_value=raw),), step_quantities=(
        replace(draft.step_quantities[0], step_suffix_note=suffix or None),
    ))
    confirmed = replace(confirmed, step_quantities=(
        replace(confirmed.step_quantities[0], step_suffix_note=suffix or None),
    ))
    assert step_quantity_authority_matches(draft, confirmed)
    quantity, = build_confirmed_step_quantities(
        draft=draft, confirmed_matrix_id="new-version", confirmed_at="2026-12-15",
        confirmed_group_id_by_draft_group={"draft-group-1": "group"},
        confirmed_row_id_by_draft_row={"draft-row-1": "row"},
    )
    assert (quantity.step_suffix_note or "") == suffix
    assert quantity.test_points_per_sample == "4"


@pytest.mark.parametrize("raw,suffix", CASES)
def test_activated_runtime_token_matches_the_confirmed_record(raw, suffix):
    from backend.application.confirmed_matrix_runtime_projection_service import (
        BuildConfirmedMatrixRuntimeProjectionCommand, ConfirmedMatrixRuntimeProjectionService,
    )
    from backend.application.runtime_projection_read_only_service import RuntimeProjectionReadOnlyService

    row = _fixture_row("Contact Resistance (Low Level)")
    quantity = replace(_step_quantity(row=row, test_points_per_sample="2", readings_per_point="2"),
                       step_suffix_note=suffix or None)
    snapshot = _snapshot(row=row, cell_value=raw, step_quantities=(quantity,))
    service = ConfirmedMatrixRuntimeProjectionService(
        confirmed_store=_ConfirmedStore(active=snapshot),
        runtime_projection_service=RuntimeProjectionReadOnlyService(),
    )
    projected = service.build_snapshot(BuildConfirmedMatrixRuntimeProjectionCommand(project_id="P1"))
    token, = projected.matrix_overview.groups[0].tokens
    assert (token.suffix_note or "") == suffix


@pytest.mark.parametrize("raw,suffix", CASES)
def test_preserved_draft_text_and_point_exceptions_keep_exact_registered_suffix(raw, suffix):
    from backend.application.matrix_step_text_overrides import updated_step_text_overrides
    from backend.application.matrix_test_points_authority import validate_matrix_point_targets
    from backend.domain.project_matrix_draft_models import ProjectMatrixDraftStepTextOverride
    from tests.unit.test_matrix_step_quantity_authority_comparison import _draft

    draft = _draft()
    cell = replace(draft.cells[0], cell_value=raw)
    text = ProjectMatrixDraftStepTextOverride(cell.draft_group_id, cell.draft_row_id, 1, suffix, "Reviewed")
    assert updated_step_text_overrides(
        existing=(text,), incoming=None, groups=draft.groups, rows=draft.rows,
        cells=(cell,), group_id_map={}, row_id_map={},
    ) == (text,)
    exception = MatrixStepPointOverride(
        cell.draft_group_id, cell.draft_row_id, 1, suffix, (MatrixStepPointCategory("HP", "2-3"),),
    )
    validate_matrix_point_targets((exception,), groups=draft.groups, rows=draft.rows, cells=(cell,))
