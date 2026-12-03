"""Matrix updates retire adoption only for rows whose Word results were cleared."""
from types import SimpleNamespace

from backend.application.report_authoring import force_adoption, word_verdicts
from backend.application.report_authoring.service import ReportAuthoringService


def test_matrix_edit_retires_all_components_and_manual_decisions_for_the_physical_row():
    def result(key, group):
        return {"result_id": key, "data": {"force_component": key},
                "target": {"group_id": "old-" + group, "row_id": "old-row",
                           "group_label": "Group " + group, "step_token": "1"}}

    records = [result("a", "A"), result("b", "A"), result("c", "B")]
    differences = [{**r, "matches": False, "resolution": "keep_word"} for r in records]
    verdicts = [{"result_id": "v-" + r["result_id"], "measurement_ids": [r["result_id"]]} for r in records]
    state = SimpleNamespace(results=records, outputs=[
        {"operation": "prepare_base", "evidence": {"force_reconciliation": differences, "word_verdicts": verdicts}},
        {"operation": "project_information", "evidence": {
            "matrix_invalidated_steps": [{"group_label": "a", "step_token": "1"}]}},
    ])
    assert ReportAuthoringService.active_result_ids(state) == ["c"]
    assert set(force_adoption.current_differences(state)) == {"c"}
    assert set(word_verdicts.current(state)) == {"v-c"}
    state.outputs.append({"operation": "force_update", "evidence": {"result_ids": ["a"]}})
    assert set(ReportAuthoringService.active_result_ids(state)) == {"a", "c"}
