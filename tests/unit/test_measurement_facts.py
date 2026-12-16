"""Extract electrical observations with the same scope as the original form."""
from dataclasses import replace

import pytest

from backend.domain.measurement_import import evaluate, extract
from tests.unit.test_measurement_import import sample, target


def _decisions(text):
    return [evaluate(block, target(block["metric"]), dict(
        verify_scope=True, observation="no_breakdown" if block["metric"] == "dwv" else "",
    )) for block in extract([sample(note=text)])["blocks"]]


@pytest.mark.parametrize(("note", "affected"), [
    ("IR test failed", {"ir"}),
    ("IR测试不合格", {"ir"}),
    ("Test result: FAIL", {"ir", "dwv"}),
    ("Sample #1 failed IR test", {"ir"}),
    ("DWV test failed", {"dwv"}),
    ("结果：耐压试验未通过", {"dwv"}),
    ("IR passed; DWV failed", {"dwv"}),
    ("IR passed. DWV failed", {"dwv"}),
    ("IR test passed but DWV test failed", {"dwv"}),
    ("DWV test result: PASS / FAIL", {"dwv"}),
    ("No failure observed. Sample #1 failed IR test", {"ir"}),
    ("测试异常", {"ir", "dwv"}),
    ("Sample #1 anomaly observed", {"ir", "dwv"}),
    ("IR不符合要求", {"ir"}),
    ("IR test failed, retest passed", {"ir"}),
    ("Retest passed after failure", {"ir", "dwv"}),
    ("样品1绝缘电阻测试失败，复测合格", {"ir"}),
])
def test_failure_cannot_be_cleared_by_acceptable_readings_or_a_normal_declaration(note, affected):
    for metric, review in zip(("ir", "dwv"), _decisions(note), strict=True):
        if metric in affected:
            assert review["suggested"] == "pending"
            assert any("A2" in issue for issue in review["issues"])
            assert not review["can_declare"] and not review["can_verify"]
        else:
            assert review["suggested"] == "pass"


@pytest.mark.parametrize("note", [
    "No failure observed", "No evidence of failure", "No failures detected",
    "IR test did not fail", "Failure not observed", "No abnormality",
    "IR test has not failed", "No failure or abnormality observed",
    "耐压测试未见异常", "未发现不合格", "No retest required", "无需复测",
    "No anomaly observed", "未发现不符合要求", "Retest: No", "Retest not required",
])
def test_explicit_absence_of_failure_is_not_a_failed_test_or_a_retest(note):
    assert all(item["suggested"] == "pass" for item in _decisions(note))
    assert not any(block.get("retest") for block in extract([sample(note=note)])["blocks"])


def _form(start="Start Date: 2026/7/28", finish="2026-07-28T00:00:00",
          instrument="DG-Q-0624", note="", operator="Operator 1"):
    # Legacy form dates can be in the label cell or in the next populated cell.
    header = (("Instrument", "Gage ID", "Last Cal."), ("Analyzer", instrument, "2026-02-12"),
              (start,), ("Finish Date:", finish))
    body = list(sample(note=note).rows)
    body.insert(2, ("Tested By: " + operator,))
    return header + tuple(body)


def _side_by_side(**updates):
    rows = tuple(left + (None,) * (5 - len(left)) + right
                 for left, right in zip(_form(**updates), _form(), strict=True))
    return extract([replace(sample(), rows=rows)])["blocks"]


@pytest.mark.parametrize(("change", "field", "value"), [
    ({"start": "Start Date: 2026/7/27"}, "A3", "2026/7/27"),
    ({"finish": "2026-07-29T00:00:00"}, "B4", "2026-07-29"),
    ({"instrument": "DG-Q-0625"}, "B2", "DG-Q-0625"),
    ({"note": "After conditioning"}, "A6", "After conditioning"),
    ({"operator": "Operator 2"}, "A7", "Operator 2"),
])
def test_shared_test_identity_applies_to_both_metrics_but_not_a_neighboring_form(change, field, value):
    old = _side_by_side()
    changed = _side_by_side(**change)
    assert len(changed) == 4 and changed[2:] == old[2:]
    for before, after in zip(old[:2], changed[:2], strict=True):
        assert before["records"] == after["records"]
        assert before != after and value in after["facts"][field]


@pytest.mark.parametrize("note", ["Retest", "复测", "Replacement test", "重测记录", "Retest: No failure observed"])
def test_explicit_retest_keeps_evidence_despite_identical_readings(note):
    old = _side_by_side()
    new = _side_by_side(note=note)
    assert all(block["retest"] for block in new[:2])
    assert new[2:] == old[2:] and new[0]["records"] == old[0]["records"]


def test_metric_specific_notes_and_stacked_forms_do_not_invalidate_independent_readings():
    before = extract([replace(sample(), rows=_form() + _form())])["blocks"]
    after = extract([replace(sample(), rows=_form(note="IR retest") + _form())])["blocks"]
    assert len(after) == 4 and after[0] != before[0] and after[0]["retest"]
    assert after[1:] == before[1:]


def test_dwv_observation_does_not_invalidate_the_ir_records_in_the_same_form():
    before = _side_by_side()
    after = _side_by_side(note="No breakdown")
    assert after[0] == before[0] and after[1] != before[1]


def test_retest_note_above_process_and_one_after_generated_specs_are_preserved():
    form = _form(note="IR Requirement: ≥500 MΩ\nDWV Requirement: No breakdown\nRetest")
    ir, dwv = extract([replace(sample(), rows=form)])["blocks"]
    assert ir["retest"] and dwv["retest"] and not dwv["breakdown_sources"]
    form = (("Retest",),) + _form()
    assert all(block["retest"] for block in extract([replace(sample(), rows=form)])["blocks"])


@pytest.mark.parametrize(("note", "blocked"), [
    ("Group 2 Step 10(a): IR test failed", {"ir"}),
    ("Group 2 Step 10(a): DWV retest failed", {"dwv"}),
    ("Test result: FAIL", {"ir", "dwv"}),
    ("说明：IR测试不合格", {"ir"}), ("Notes: FAIL", {"ir", "dwv"}),
    ("Retest", {"ir", "dwv"}),
    ("No failure observed", set()),
])
def test_free_text_sheet_never_hides_an_unresolved_adverse_record(note, blocked):
    readings = sample()
    page = replace(readings, sheet_name="Notes", rows=((note,),))
    old = extract([readings])["blocks"]
    imported = extract([readings, page])
    for previous, block in zip(old, imported["blocks"], strict=True):
        if block["metric"] in blocked:
            assert any("Notes!A1" in reason for reason in block["issues"])
            decision = evaluate(block, target(block["metric"]), dict(
                verify_scope=True, observation="no_breakdown" if block["metric"] == "dwv" else "",
            ))
            assert decision["suggested"] == "pending"
        else:
            assert previous == block


def test_unidentified_form_cannot_bypass_the_affected_group_by_manual_mapping():
    original = sample()
    table = replace(original, sheet_name="Records",
                    rows=(("Item/Process: IR & DWV",), *original.rows[1:]))
    note = replace(original, sheet_name="Notes", rows=(("Group 2: DWV test failed",),))
    ir, dwv = extract([table, note])["blocks"]
    assert not ir["issues"]
    assert any("Notes!A1" in issue for issue in dwv["issues"])


@pytest.mark.parametrize(("text", "affected"), [
    ("Group 2: IR passed; Group 3: DWV test failed", {"3"}),
    ("Group 3: DWV test failed；Group 2: IR passed", {"3"}),
    ("Group 2 and Group 3: DWV test failed", {"2", "3"}),
])
def test_detached_note_does_not_bind_a_second_groups_failure_to_the_first(text, affected):
    first = sample()
    second = replace(first, sheet_name="Group 3",
                     rows=(("Item/Process: Group 3 IR&DWV-Step 10(a)",), *first.rows[1:]))
    note = replace(first, sheet_name="Notes", rows=((text,),))
    blocks = extract([first, second, note])["blocks"]
    assert len(blocks) == 4
    for block in blocks:
        assert bool(block["issues"]) == (block["group"] in affected and block["metric"] == "dwv")


@pytest.mark.parametrize(("note", "metric", "repeat"), [
    ("Remarks: IR test failed", "ir", False),
    ("Remarks: Group 2 Step 10(a) IR test failed", "ir", False),
    ("Remarks: IR retest", "ir", True),
    ("Remarks: DWV test failed", "dwv", False),
    ("DWV: 击穿", "dwv", False),
    ("发生闪络", "dwv", False),
    ("DWV replacement test", "dwv", True),
])
def test_footer_applies_to_one_form_and_metric(note, metric, repeat):
    rows = tuple(row + (None,) * (5 - len(row)) + row for row in sample().rows)
    sheet = replace(sample(), rows=rows + (("Max", None, None, None, None, "Max"),))
    before = extract([sheet])
    after = extract([replace(sheet, rows=sheet.rows + ((note,),))])
    assert not after["warnings"]
    for old, block in zip(before["blocks"], after["blocks"], strict=True):
        if block["anchor"] != "A1" or block["metric"] != metric:
            assert old == block
            continue
        assert block["records"] == old["records"] and block["retest"] is repeat
        assert any(key.endswith("A9") for key in block["facts"])
        decision = evaluate(block, target(metric), dict(
            verify_scope=True, observation="no_breakdown" if metric == "dwv" else ""))
        assert decision["suggested"] == "pending"


@pytest.mark.parametrize("note", [
    "DWV: 击穿", "DWV breakdown observed", "Flashover observed", "耐压出现闪络",
    "DWV test failed, must retest", "DWV: 击穿，复测通过", "Breakdown occurred", "Flashover occurred",
    "DWV arc-over", "No breakdown observed; DWV flashover observed", "未击穿，但发生闪络",
])
def test_detached_dielectric_event_holds_only_dwv_even_with_normal_declaration(note):
    sheet = sample()
    page = replace(sheet, sheet_name="Notes", rows=((note,),))
    ir, dwv = extract([sheet, page])["blocks"]
    assert ir == extract([sheet])["blocks"][0]
    assert dwv["facts"]["Notes!A1"] == note
    decision = evaluate(dwv, target("dwv"), dict(observation="no_breakdown", verify_scope=True))
    assert decision["suggested"] == "pending" and not decision["can_declare"]
    assert any("Notes!A1" in reason for reason in decision["issues"])


@pytest.mark.parametrize("text", [
    "DWV: No breakdown or flashover observed", "DWV: 未发生击穿或闪络", "No failure observed",
    "DWV breakdown not observed", "Group 2: IR passed, no retest required",
    "DWV Requirement: No evidence of arc-over, insulation breakdown, or leakage current >1mA",
    "DWV shall withstand voltage without breakdown or flashover",
    "Instructions: If a test fails, record the failure here.", "如发生击穿或闪络，请填写复测记录。",
    "Cost breakdown", "Replacement of printer cartridge", "Breakdown voltage (V)",
    "No DWV breakdown observed", "DWV breakdown voltage: 500V", "DWV: 复测：否",
])
def test_benign_footer_and_notes_do_not_invalidate_measurements(text):
    sheet = sample()
    footer = replace(sheet, rows=sheet.rows + (("Max",), (text,)))
    page = replace(sheet, sheet_name="Notes", rows=((text,),))
    assert extract([footer, page]) == extract([sheet])


def test_outside_columns_and_statistics_are_checked_without_crossing_groups():
    first = sample()
    second = replace(first, sheet_name="Group 3",
                     rows=(("Item/Process: Group 3 IR&DWV-Step 10(a)",), *first.rows[1:]))
    shifted = replace(first, rows=tuple((None, *r) for r in first.rows) + (
        ("Group 3: DWV test failed", "Max", None, "IR test failed"),))
    blocks = extract([shifted, second])["blocks"]
    assert [bool(b["issues"]) for b in blocks] == [True, False, False, True]


@pytest.mark.parametrize("location", ["above", "between", "next", "notes"])
def test_stacked_forms_respect_explicit_step_suffix_and_do_not_share_a_footer(location):
    first = sample()
    second = (("Item/Process: Group 2 IR&DWV-Step 10(b)",), *first.rows[1:])
    note = ("Group 2 Step 10(b): IR test failed",)
    rows = (("IR test failed",),) if location == "above" else ()
    rows += first.rows + (("Max",),)
    if location == "between":
        rows += (("Remarks: IR test failed",),)
    if location == "next":
        rows += (note,)
    inputs = [replace(first, rows=rows + second)]
    if location == "notes":
        inputs.append(replace(first, sheet_name="Notes", rows=(note,)))
    affected = "Step 10(a)" if location in {"above", "between"} else "Step 10(b)"
    blocks = extract(inputs)["blocks"]
    assert len(blocks) == 4
    for block in blocks:
        assert bool(block["issues"]) == (block["metric"] == "ir" and block["stage"] == affected)


@pytest.mark.parametrize("title", ["DWV Notes", "Group 2 Notes", "Group 2 备注"])
def test_named_notes_sheet_is_not_an_incomplete_workbook(title):
    original = sample()
    sheet = replace(original, sheet_name=title, rows=(("DWV: 击穿",),))
    data = extract([original, sheet])
    assert not data["warnings"]
    ir, dwv = data["blocks"]
    assert ir == extract([original])["blocks"][0] and dwv["issues"]


@pytest.mark.parametrize("pos", ["header", "footer"])
def test_explicit_reference_on_unlabelled_form_cannot_clear_another_possible_step(pos):
    form = sample()
    text = "Remarks: Group 2 Step 10(a) IR test failed"
    first = (("Item/Process: IR DWV testing",), (text if pos == "header" else "",), *form.rows[2:])
    rows = tuple(r + (None,) * (5 - len(r)) + s for r, s in zip(first, form.rows, strict=True))
    if pos == "footer":
        rows += ((text,),)
    blocks = extract([replace(form, rows=rows)])["blocks"]
    assert [bool(b["issues"]) for b in blocks] == [True, False, True, False]
