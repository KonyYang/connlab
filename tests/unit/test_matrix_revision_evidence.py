"""Read-only revision evidence from in-memory report history."""

from types import SimpleNamespace

import pytest

from backend.application.matrix_revision_impact_evidence import revision_evidence
from backend.domain.report_authoring import ReportAuthoringState, ReportMapping


STEP = ("group-ab", "force-row", "4")


def _result(key, data):
    return {"matrix_id": "matrix-1", "result_id": key, "kind": "mechanical", "outcome": "pass",
            "target": {"group_id": STEP[0], "row_id": STEP[1], "step_token": STEP[2],
                       "test_item": "Mating/Withdraw force", "group_label": "Ab"},
            "data": data}


def _review(*outputs, results=()):
    version = SimpleNamespace(project_id="P1", confirmed_matrix_id="matrix-1", confirmed_revision=3)
    mapping = ReportMapping("map", "source", "acceptance", "force", "sheet",
                            matrix_id="matrix-1", group_id=STEP[0], row_id=STEP[1], step_token=STEP[2])
    state = ReportAuthoringState("P1", mappings=(mapping,), outputs=outputs, results=results)
    draft = SimpleNamespace(confirmed_matrix_id="matrix-1", revision=5, result_dataset_id=None)
    return revision_evidence(
        SimpleNamespace(version=version), SimpleNamespace(list_by_project=lambda _: []),
        SimpleNamespace(get=lambda _: state),
        SimpleNamespace(latest_report_revision=lambda _: draft, latest_dataset=lambda _: None),
    )


@pytest.mark.parametrize("broken", [None, {"operation": "prepare_base", "evidence": None},
                                     {"operation": "prepare_base", "evidence": []}])
def test_unreadable_receipt_keeps_verified_facts_and_flags_each_unknown_category(broken):
    review = _review({"operation": "result_update", "evidence": {"result_id": "a"}}, broken,
                     results=(_result("a", {"force_component": "mating"}),))
    inventory = {item["label"]: item["detail"] for item in review.inventory}
    assert "1 mappings" in inventory["Evidence"] and "0 step photo receipts" not in inventory["Evidence"]
    assert "1 stored results" in inventory["Judgements"] and "0 linked to Word" not in inventory["Judgements"]
    assert "draft r5 for this Matrix" in inventory["Word"]
    assert "Appendix A" in inventory and "Test Record" in inventory
    assert "acceptance · pending" in review.links[STEP]
    assert "mechanical · Mating · pass" in review.links[STEP]
    assert not any("receipt" in link for link in review.links[STEP])
    for category in ("photo", "result", "LLCR"):
        assert any(category in warning and "could not be verified" in warning for warning in review.warnings)


@pytest.mark.parametrize(("operation", "receipt", "written"), [
    ("force_update", {"result_ids": ["a"]}, "Mating"),
    ("result_update", {"result_id": "b"}, "Withdraw"),
    ("prepare_base", {"force_reconciliation": [{"result_id": "b", "matches": True}]}, "Withdraw"),
])
def test_equal_outcomes_keep_both_directions_but_only_the_applied_receipt(operation, receipt, written):
    results = (_result("a", {"force_component": "mating", "test_type": "mating"}),
               _result("b", {"test_type": "unmating", "workbook_component": "unmating"}))
    review = _review({"operation": "prepare_base"}, {"operation": operation, "evidence": receipt},
                     results=results)
    assert not review.warnings
    assert set(review.links[STEP]) == {
        "acceptance · pending", "mechanical · Mating · pass", "mechanical · Withdraw · pass",
        f"Word · {written} · result receipt",
    }
    assert any("2 stored results for this Matrix · 1 linked to Word" in i["detail"] for i in review.inventory)


@pytest.mark.parametrize("data", [{}, {"force_component": "mating", "test_type": "unmating"}])
def test_unscoped_or_conflicting_measurement_cannot_claim_either_direction(data):
    review = _review({"operation": "result_update", "evidence": {"result_id": "a"}},
                     results=(_result("a", data),))
    assert "mechanical · direction unknown · pass" in review.links[STEP]
    assert "Word · direction unknown · result receipt" in review.links[STEP]


def test_unreadable_photo_only_does_not_suppress_a_valid_result_receipt():
    review = _review({"operation": "batch_assembly", "evidence": {
        "photo_plan": {"matrix_id": "matrix-1"}, "assignments": [None], "result_ids": ["b"],
    }}, results=(_result("b", {"force_component": "unmating"}),))
    assert "Word · Withdraw · result receipt" in review.links[STEP]
    assert len(review.warnings) == 1 and "photo" in review.warnings[0]


def test_omitted_base_evidence_retires_earlier_links_and_preserves_non_directional_results():
    result = _result("r", {"test_type": "retention"})
    result["target"]["test_item"] = "Contact retention"
    review = _review({"operation": "result_update", "evidence": {"result_id": "r"}},
                     {"operation": "prepare_base"}, results=(result,))
    assert not review.warnings
    assert set(review.links[STEP]) == {"acceptance · pending", "mechanical · pass"}


def test_incompatible_llcr_receipt_does_not_hide_other_step_history():
    review = _review({"operation": "prepare_base", "evidence": {"llcr_dataset_reconciliation": []}},
                     {"operation": "batch_assembly", "evidence": {
                         "photo_plan": {"matrix_id": "matrix-1"},
                         "assignments": [{"scope": "project_context"},
                                         {"group_id": STEP[0], "row_id": STEP[1], "step_token": STEP[2]}],
                         "result_ids": ["a", "b"],
                     }}, results=(_result("a", {"force_component": "mating"}),
                                  _result("b", {"force_component": "unmating"})))
    assert len(review.warnings) == 1 and "LLCR" in review.warnings[0]
    assert {"Photo · Word history", "Word · Mating · result receipt",
            "Word · Withdraw · result receipt"} <= set(review.links[STEP])
