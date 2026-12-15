"""Exercise the unsaved Matrix preview through the actual session API."""
import json
from pathlib import Path

import pytest

from tests.integration.test_matrix_editor_session_api import app, _client, _seed_project


SESSION = "/api/projects/P1/matrix-editor/session"
CASES = json.loads((Path(__file__).parents[1] / "fixtures" / "matrix_step_semantics.json").read_text(encoding="utf-8"))


@pytest.fixture
def client(tmp_path):
    http, engine, _ = _client(tmp_path)
    try:
        _seed_project("P1", tmp_path)
        yield http
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def payload(*items, samples="3"):
    return {
        "groups": [dict(draft_group_id="draft-1", group_key="g1", group_label="Group Ab",
                        group_order=1, is_selected=True, sample_quantity_expression=samples)],
        "rows": [dict(draft_row_id=f"r{i}", row_order=i, test_item=test, requirement=limit)
                 for i, (test, limit, _) in enumerate(items, 1)],
        "cells": [dict(draft_group_id="draft-1", draft_row_id=f"r{i}", cell_value=tokens)
                  for i, (_, _, tokens) in enumerate(items, 1)],
        "point_profile": {"categories": [{"prefix": "SIG", "point_expression": "1-3"}],
                          "electrical_point_pairs": "A-B, B-C"},
        "step_text_overrides": [],
    }


def preview(client, body):
    response = client.post(SESSION + "/preview", json=body)
    assert response.status_code == 200, response.text
    return response.json()["steps"]


def test_preview_before_save_keeps_explicit_blanks_and_does_not_edit_the_project(client, tmp_path):
    before = client.get(SESSION).json()
    files = set(tmp_path.rglob("*.docx")) | set(tmp_path.rglob("*.xlsx"))
    body = payload(("LLCR", "Initial ≤0.2 mΩ; After ≤0.35 mΩ", "1,3(a)"),
                   ("Mis-mating", "No damage", "2"))
    body["step_text_overrides"] = [
        dict(draft_group_id="draft-1", draft_row_id="r1", step_sequence=3,
             step_suffix_note="(a)", requirement="", description="Reviewed step"),
        dict(draft_group_id="draft-1", draft_row_id="r2", step_sequence=2,
             step_suffix_note="", requirement="Inspect by hand", description=""),
    ]
    first, inspection, last = preview(client, body)
    assert first["requirement"] == "Initial ≤0.2 mΩ"
    assert last["step_suffix_note"] == "(a)" and last["draft_row_id"] == "r1"
    assert last["requirement"] == "" and last["description"] == "Reviewed step"
    assert last["default_description"] == "Final LLCR" and last["default_requirement"] == "After ≤0.35 mΩ"
    assert last["warnings"] and "After ≤0.35 mΩ" not in str(last["outputs"])
    assert "Reviewed step" in last["outputs"]["workbook"]
    assert "1,3(a)" in first["outputs"]["report_4"]
    assert inspection["description"] == "" and "Inspect by hand" in inspection["outputs"]["test_record"]
    assert inspection["directions"] == [] and not inspection["outputs"]["workbook"]
    assert client.get(SESSION).json() == before
    assert set(tmp_path.rglob("*.docx")) | set(tmp_path.rglob("*.xlsx")) == files


def test_types_are_derived_from_the_original_item_and_stage_is_independent_of_quantity(client):
    body = payload(("LLCR", "Initial ≤0.2mΩ; After ≤0.35mΩ", "1,4"),
                   ("Mating/Withdraw force", "Mating force ≤120 N; Withdraw force ≥200 N", "2"),
                   ("Mis-mating", "No damage", "3"),
                   ("Insulation resistance", "≥100 MΩ", "5"), ("DWV", "No breakdown", "6"),
                   ("IR / DWV", "Both", "7"))
    body["step_text_overrides"] = [dict(draft_group_id="draft-1", draft_row_id="r3",
                                         step_sequence=3, description="Mating/Withdraw force")]
    initial, paired, visual, after, ir, dwv, combined = preview(client, body)
    assert (initial["stage"], after["stage"]) == ("Initial", "After")
    assert after["quantity"] == "Absolute R" and after["baseline"] == ""
    assert "0.35mΩ" in after["outputs"]["workbook"] and "ΔR" not in after["outputs"]["report_6"]
    assert "Appendix A" in after["outputs"]["appendix"]
    assert paired["directions"] == ["Mating", "Withdraw"]
    assert visual["directions"] == [] and "Qualitative" in visual["test_type"]
    assert all("IR/DWV" in step["outputs"]["workbook"] for step in [ir, dwv])
    assert "Composite" in combined["test_type"] and combined["warnings"]
    body["rows"][0]["requirement"] = "Initial ≤0.2mΩ; Final ΔR ≤0.15mΩ"
    delta = preview(client, body)[3]
    assert delta["quantity"] == "ΔR" and delta["stage"] == "Final"
    assert "Step 1" in delta["baseline"]
    lone, = preview(client, payload(("LLCR", "ΔR ≤0.2mΩ", "1")))
    assert lone["warnings"] and "Step 1" not in lone["baseline"]


def test_shared_step_examples_and_split_samples_do_not_turn_into_totals(client):
    for case in CASES:
        body = payload((case["test_item"], case["requirement"], case["tokens"]))
        assert [s["requirement"] for s in preview(client, body)] == case["expected"]
    for samples in ("3+3", "6+6", "15+15"):
        steps = preview(client, payload(("LLCR", "Initial ≤0.2 mΩ; After ≤0.4 mΩ; ΔR ≤0.1 mΩ", "1,3"),
                                        samples=samples))
        assert all(samples in s["outputs"]["report_4"] and samples in s["outputs"]["test_record"] for s in steps)
        assert all(s["warnings"] and not s["quantity"] for s in steps)


def test_selected_groups_and_ambiguous_edits(client):
    body = payload(("Visual", "No cracks", "1"))
    body["groups"].append(dict(body["groups"][0], draft_group_id="draft-2", group_key="g2",
                               group_label="Group B", is_selected=False))
    body["cells"].append(dict(body["cells"][0], draft_group_id="draft-2"))
    single, = preview(client, body)
    assert single["draft_group_id"] == "draft-1"
    body["cells"].append(dict(body["cells"][0]))
    assert client.post(SESSION + "/preview", json=body).status_code == 422


def test_preview_tracks_written_word_cells_and_group_aggregation(client, tmp_path):
    from dataclasses import replace
    from docx import Document
    from backend.api.matrix_editor_preview_request import draft_command
    from backend.api.matrix_editor_session_dtos import MatrixEditorSessionDraftSaveRequest
    from backend.application.confirmed_matrix_test_record_preview_service import project_confirmed_matrix
    from backend.application.matrix_step_output import draft_snapshot
    from tests.unit.test_test_record_document_gateway import (
        TestRecordDocumentGateway, TestRecordHeaderMetadata, _build_confirmed_matrix_template,
    )
    from tests.unit.test_test_report_document_gateway import (
        TestReportDocumentGateway, _build_template, _report, _result_tables,
    )

    body = payload(("LLCR", "Initial ≤0.2mΩ; After ≤0.35mΩ", "1,3(a)"),
                   ("Visual", "No cracks", "2"), samples="3+3")
    body["rows"][0].update(method="Test method", condition="20 mV")
    body["groups"].append(dict(body["groups"][0], draft_group_id="draft-2", group_key="g2",
                               group_label="Group B", group_order=2))
    body["cells"].append(dict(body["cells"][0], draft_group_id="draft-2", cell_value="1"))
    body["step_text_overrides"] = [
        dict(draft_group_id="draft-2", draft_row_id="r1", step_sequence=1,
             description="Approved description", requirement="Reviewed requirement"),
    ]
    steps = preview(client, body)
    snapshot = draft_snapshot(draft_command("P1", MatrixEditorSessionDraftSaveRequest(**body)))
    groups = project_confirmed_matrix(snapshot).groups
    record = TestRecordDocumentGateway().generate_from_confirmed_matrix(
        template_path=_build_confirmed_matrix_template(tmp_path / "record_template.docx"),
        output_path=tmp_path / "record.docx", project_id="P1", project_no="DL-001",
        product_description="Connector", applicable_specification="Test specification",
        confirmed_matrix_id="comparison", groups=groups, header_metadata=TestRecordHeaderMetadata(),
    )
    report = TestReportDocumentGateway().generate(
        template_path=_build_template(tmp_path / "report_template.docx"), output_path=tmp_path / "report.docx",
        report=replace(_report(), groups=groups),
    )
    record_tables = Document(record).tables
    document = Document(report)
    chapter4, chapter5 = document.tables[1:3]
    assert chapter4.cell(2, 1).text == "1,3(a)"
    assert chapter5.cell(1, 3).text == "Initial ≤0.2mΩ; After ≤0.35mΩ; Reviewed requirement"
    assert "No cracks" not in steps[1]["outputs"]["test_record"]
    assert "Reviewed requirement" in steps[3]["outputs"]["test_record"]
    for index, result_table in enumerate(_result_tables(document)):
        current = [step for step in steps if step["draft_group_id"] == f"draft-{index + 1}"]
        assert len(result_table.rows) == len(current) + 1
        for row, step in enumerate(current, 1):
            summary_row = 3 if step["draft_row_id"] == "r2" else 2
            out = step["outputs"]
            assert chapter4.cell(summary_row, index + 1).text in out["report_4"]
            assert chapter4.rows[-1].cells[index + 1].text in out["report_4"]
            assert all(cell.text in out["report_5"] for cell in chapter5.rows[summary_row - 1].cells)
            assert all(cell.text in out["test_record"] for cell in record_tables[index * 2].rows[row].cells)
            assert all(cell.text in out["report_6"] for cell in result_table.rows[row].cells)
            assert all(not cell.text for cell in result_table.rows[row].cells[-2:])


def test_workbook_labels_and_delta_baseline_match_the_specialized_workbook(client, tmp_path):
    from openpyxl import load_workbook
    from backend.api.matrix_editor_preview_request import draft_command
    from backend.api.matrix_editor_session_dtos import MatrixEditorSessionDraftSaveRequest
    from backend.application.confirmed_matrix_llcr_cr_record_projection import (
        build_point_profile_llcr_cr_record_projection,
    )
    from backend.application.matrix_step_output import draft_snapshot
    from backend.application.matrix_test_points_authority import effective_matrix_point_profile
    from backend.infrastructure.office.llcr_cr_specialized_record_workbook_gateway import (
        LlcrCrSpecializedRecordWorkbookGateway,
    )

    body = payload(("LLCR", "Initial ≤0.2mΩ; Final ΔR ≤0.15mΩ", "1,2"))
    output = preview(client, body)
    snapshot = draft_snapshot(draft_command("P1", MatrixEditorSessionDraftSaveRequest(**body)))
    projection = build_point_profile_llcr_cr_record_projection(
        snapshot, effective_matrix_point_profile(snapshot), "llcr",
    )
    path = LlcrCrSpecializedRecordWorkbookGateway().write(
        output_path=tmp_path / "record.xlsx", projection=projection,
    )
    workbook = load_workbook(path)
    try:
        assert workbook["SIG"]["B10"].value in output[0]["outputs"]["workbook"]
        assert workbook["SIG"]["B13"].value in output[1]["outputs"]["workbook"]
        assert workbook["Summary"]["B4"].value in output[1]["outputs"]["workbook"]
    finally:
        workbook.close()
    body["step_text_overrides"] = [dict(draft_group_id="draft-1", draft_row_id="r1",
                                        step_sequence=1, description="After correction")]
    result = preview(client, body)
    assert not result[1]["baseline"] and result[1]["warnings"]
    body["step_text_overrides"] = []
    body["point_overrides"] = [dict(draft_group_id="draft-1", draft_row_id="r1", step_sequence=1,
                                    categories=[{"prefix": "SIG", "point_expression": "1-2"}])]
    delta = preview(client, body)[1]
    assert not delta["baseline"] and any("points" in message for message in delta["warnings"])


def test_ir_dwv_remarks_use_same_round_requirements_and_preserve_blank_override(client):
    body = payload(("Insulation resistance", "≥100 MΩ", "1"), ("DWV", "No breakdown", "2"),
                   samples="6+6")
    ir, dwv = preview(client, body)
    for step in (ir, dwv):
        text = step["outputs"]["workbook"]
        assert "IR Requirement: ≥100 MΩ" in text and "DWV Requirement: No breakdown" in text
        assert "6 samples" in text and step["warnings"]
    body["step_text_overrides"] = [
        dict(draft_group_id="draft-1", draft_row_id="r2", step_sequence=2, requirement=""),
    ]
    ir, dwv = preview(client, body)
    assert "DWV Requirement" not in ir["outputs"]["workbook"]
    assert "DWV Requirement" not in dwv["outputs"]["workbook"]
    body["point_profile"] = None
    assert all("Blocked" in step["outputs"]["workbook"] for step in preview(client, body))


def test_low_level_suffix_is_one_llcr_metric_not_a_compound_cr_and_llcr_test(client):
    initial, after = preview(client, payload(
        ("Contact Resistance, Low Level", "Initial ≤0.2mΩ; After ≤0.35mΩ", "1,2"),
    ))
    assert [step["test_type"] for step in (initial, after)] == ["Quantitative", "Quantitative"]
    assert after["quantity"] == "Absolute R" and after["stage"] == "After"


def test_overridden_llcr_phase_and_individual_field_resets_match_preview(client):
    body = payload(("LLCR", "Initial ≤0.2mΩ; After ≤0.35mΩ", "1,2"))
    edited = dict(draft_group_id="draft-1", draft_row_id="r1", step_sequence=2,
                  requirement="Initial ≤0.3 mΩ; Final ΔR ≤0.5 mΩ", description="Manual label")
    body["step_text_overrides"] = [edited]
    after = preview(client, body)[1]
    assert after["stage"] == "Final" and after["quantity"] == "ΔR" and after["baseline"].endswith("Step 1")
    assert after["requirement"] == edited["requirement"] and edited["requirement"] in after["outputs"]["report_6"]
    assert after["description"] == "Manual label"


def test_default_description_follows_the_requirement_that_will_stay_on_reset(client):
    body = payload(("LLCR", "Initial ≤0.2mΩ; After ≤0.35mΩ", "1,2"))
    edited = dict(draft_group_id="draft-1", draft_row_id="r1", step_sequence=2,
                  requirement="Final ΔR ≤0.5 mΩ", description="Manual label")
    body["step_text_overrides"] = [edited]
    after = preview(client, body)[1]
    body["step_text_overrides"] = [dict(edited, description=None)]
    restored = preview(client, body)[1]
    assert after["default_description"] == restored["description"] == "Final ΔR"
    assert restored["requirement"] == edited["requirement"]
    body["step_text_overrides"] = [dict(edited, requirement=None)]
    restored = preview(client, body)[1]
    assert after["default_requirement"] == restored["requirement"] == "After ≤0.35mΩ"
    assert restored["description"] == "Manual label"


@pytest.mark.parametrize("raw", ["2 (a)", "2（a）"])
def test_step_suffix_uses_editor_identity_without_rewriting_cell(client, raw):
    from backend.api.matrix_editor_preview_request import draft_command
    from backend.api.matrix_editor_session_dtos import MatrixEditorSessionDraftSaveRequest
    from backend.application.matrix_step_output import draft_snapshot

    body = payload(("Visual", "No cracks", raw))
    body["step_text_overrides"] = [dict(draft_group_id="draft-1", draft_row_id="r1",
                                        step_sequence=2, step_suffix_note="(a)", description="Custom")]
    step, = preview(client, body)
    assert step["step_suffix_note"] == "(a)" and step["description"] == "Custom"
    snapshot = draft_snapshot(draft_command("P1", MatrixEditorSessionDraftSaveRequest(**body)))
    assert snapshot.cells[0].cell_value == raw
    body["step_text_overrides"] = []
    default, = preview(client, body)
    assert default["step_suffix_note"] == "(a)" and default["description"] == "Visual"


def test_inspection_intent_respects_acceptance_criterion_and_retains_load(client):
    coding = 'Not be engaged with different codes'
    body = payload(('Polarisation and coding', coding, '2'),
                   ('Mis-mating', 'Not be engaged in the wrong way with same code', '3'),
                   ('Mating/Withdraw force', 'Mating force ≤120 N; Withdraw force ≥200 N', '4'),
                   ('Polarization and coding', coding + ',1500 VDC no breakdown or flashover', '5'))
    for row, value in zip(body['rows'], ['80N max,Keep 6 second'] * 2 + ['50mm/min', '100N, Keep 6 second']):
        row['condition'] = value
    steps = preview(client, body)
    assert [s['test_type'] for s in steps] == ['Qualitative', 'Qualitative', 'Quantitative', 'Composite']
    for step in steps[:2]:
        assert not step['directions'] and not step['quantity']
        assert all('80N max,Keep 6 second' in step['outputs'][key] for key in ['test_record', 'report_5'])
    assert steps[2]['directions'] == ['Mating', 'Withdraw']
    assert steps[3]['warnings']
    body['step_text_overrides'] = [dict(draft_group_id='draft-1', draft_row_id='r1', step_sequence=2,
                                         requirement=coding + ' and IR ≥100 MΩ')]
    assert preview(client, body)[0]['test_type'] == 'Composite'


def test_retention_needs_a_force_limit_in_the_requirement_not_only_a_numeric_load(client):
    body = payload(('Connector Retention Force', '≥ 330N', '5'),
                   ('Connector Retention Force', 'Check after loading', '6'))
    body['rows'][0]['condition'] = '25mm/min'
    body['rows'][1]['condition'] = '330N'
    measured, review = preview(client, body)
    assert measured['test_type'] == 'Quantitative' and measured['quantity'] == 'Force'
    assert not measured['directions']
    assert review['test_type'] == 'Review' and not review['quantity']
