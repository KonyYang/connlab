"""Ordinary execution in the current workspace is independent of engineering signatures."""
import pytest

from tests.integration.test_current_matrix_steps import (
    DRAFTS, TESTED, command, edit, editor, ok, publish, reorder, snapshot, target,
)


def mark(client, revision, step, action="test"):
    request = command(revision, action, **step, current_execution=True)
    return ok(client.post(TESTED, json=request))


def read(client, plan):
    params = {"matrix_id": plan.version.confirmed_matrix_id}
    return ok(client.get(TESTED, params=params)), ok(client.get(DRAFTS, params=params))["rows"]


def test_click_adopts_visual_once_without_signer_and_never_copies_it_to_a_measurement(editor):
    client, factory = editor
    publish(client, lambda data: data["groups"][0].update(sample_quantity_expression="50"))
    plan = snapshot(factory)
    first, second, temp = [target(plan, n) for n in (1, 2, 3)]
    request = command(0, **first, current_execution=True)
    receipt = ok(client.post(TESTED, json=request))
    row, = receipt["adopted"]
    assert row["result"] == row["observation"] == "No detriment"
    assert row["comment"] == "Pass" and row["auto_comment"] and row["decision"] is None
    assert ok(client.post(TESTED, json=request))["adopted"] == [row]
    # A different step may advance in the meantime.
    mark(client, 0, second)
    assert not mark(client, 0, temp)["adopted"]
    assert client.post(TESTED, json=command(0, "clear", **first, current_execution=True)).status_code == 409
    status, drafts = read(client, plan)
    assert status["current_execution"] and len(drafts) == 2
    assert all(r["effective_tested"] for r in status["rows"])
    group, = ok(client.get("/api/projects/P1/group-completion"))["groups"]
    assert group["summary"]["tested"] == 3
    assert group["summary"]["verified_pass"] == 2 and group["summary"]["pending_review"] == 1
    assert not any(s["decision"] for s in group["steps"])


def test_intermittent_failure_and_lost_response_do_not_block_independent_steps(editor, monkeypatch):
    from backend.infrastructure.storage.repositories.results_worksheet import WorksheetRepository

    client, factory = editor
    plan = snapshot(factory)
    first, second = target(plan, 1), target(plan, 2)
    request = command(0, **first, current_execution=True)

    def fail(*args):
        raise OSError("simulated storage failure")

    with monkeypatch.context() as patch:
        patch.setattr(WorksheetRepository, "append_progress", fail)
        assert client.post(TESTED, json=request).status_code == 503
    progress, drafts = read(client, plan)
    assert not drafts and progress["revision"] == 0
    saved = ok(client.post(TESTED, json=request))
    mark(client, 0, second)
    retry = ok(client.post(TESTED, json=request))
    assert retry["revision"] == 2 and retry["adopted"] == saved["adopted"]
    mark(client, 2, first, "clear")
    assert client.post(TESTED, json=request).status_code == 409
    assert read(client, plan)[0]["revision"] == 3


def test_group_excludes_old_manual_cells_and_uses_only_untouched_visual_suggestions(editor):
    client, factory = editor
    plan = snapshot(factory)
    first = target(plan, 1)
    initial, _ = read(client, plan)
    group = first["group_id"]
    request = command(0, group_id=group, matrix_id=first["matrix_id"], scope=initial["scopes"][group],
                      current_execution=True, preserve_values=[dict(row_id=first["row_id"], step_token="1")])
    receipt = ok(client.post(TESTED, json=request))
    assert receipt["changed"] == 3 and [d["step_token"] for d in receipt["adopted"]] == ["2"]


def test_editing_suggested_result_drops_automatic_pass_without_losing_execution(editor):
    client, factory = editor
    plan = snapshot(factory)
    step = target(plan, 1)
    mark(client, 0, step)
    publish(client, reorder)
    plan = snapshot(factory)
    step = target(plan, 2)
    saved = ok(client.post(DRAFTS, json=edit(1, **step, current_execution=True, result="Housing is cracked",
                                          comment="Pass", observation="Pin 2")))
    assert saved["comment"] == "Pending" and saved["auto_comment"]
    manual = ok(client.post(DRAFTS, json=edit(2, **step, current_execution=True, comment_edited=True,
                                           result="Housing is cracked", comment="Fail", observation="Pin 2")))
    assert not manual.get("auto_comment")
    status, drafts = read(client, plan)
    assert drafts[0]["comment"] == "Fail"
    assert next(r for r in status["rows"] if r["step_token"] == "2")["effective_tested"]
    summary = ok(client.get("/api/projects/P1/group-completion"))["summary"]
    assert summary["verified_fail"] == summary["tested"] == 1 and not summary["pending_review"]
    mark(client, 0, step, "clear")
    assert read(client, plan)[1][0]["comment"] == "Fail"
    summary = ok(client.get("/api/projects/P1/group-completion"))["summary"]
    assert not summary["verified_fail"] and not summary["tested"]
    assert not mark(client, 1, step)["adopted"]
    assert read(client, plan)[1][0]["comment"] == "Fail"


def test_group_check_preserves_explicit_blank_and_pending(editor):
    client, factory = editor
    plan = snapshot(factory)
    first, second = [target(plan, n) for n in (1, 2)]
    ok(client.post(DRAFTS, json=edit(**first, comment="Pass")))
    ok(client.post(DRAFTS, json=edit(1, **first, result="", comment="", observation="")))
    ok(client.post(DRAFTS, json=edit(**second, comment="Pending")))
    initial, _ = read(client, plan)
    group = first["group_id"]
    receipt = mark(client, 0, dict(group_id=group, matrix_id=first["matrix_id"], scope=initial["scopes"][group]))
    assert not receipt["adopted"] and receipt["changed"] == 3
    _, drafts = read(client, plan)
    assert {row["step_token"]: row["comment"] for row in drafts} == {"1": "", "2": "Pending"}


def test_current_edits_protect_explicit_blank_and_already_saved_verdict_after_reorder(editor):
    client, factory = editor
    plan = snapshot(factory)
    step = target(plan, 3)

    def save(version, result, comment, **extra):
        return ok(client.post(DRAFTS, json=edit(version, **step, current_execution=True, result=result,
                                               comment=comment, **extra)))

    saved = save(0, "20", "", comment_edited=True)
    assert saved["body_fields"]["comment"] == "clear"
    assert save(1, "20.0", "")["comment"] == ""
    save(2, "20", "Pass", comment_edited=True)
    saved = save(3, "21", "Pass", basis="a" * 64, base_result="20", base_comment="Pass")
    assert saved["body_fields"] == {"result": "set", "comment": "set"}
    mark(client, 0, step)
    publish(client, reorder)
    row, = read(client, snapshot(factory))[1]
    assert (row["result"], row["comment"]) == ("21", "Pass")
    assert ok(client.get("/api/projects/P1/group-completion"))["summary"]["verified_pass"] == 1


def test_current_client_can_identify_both_saved_responses_after_reorder(editor):
    client, factory = editor
    old = snapshot(factory)
    params = {"matrix_id": old.version.confirmed_matrix_id}
    assert ok(client.get(DRAFTS, params=params))["current_execution"]
    assert ok(client.get(DRAFTS.replace("/drafts", "/check"), params=params))["drafts"]["current_execution"]
    publish(client, reorder)
    new = snapshot(factory)
    draft = edit(**target(old, 1), current_execution=True, comment="Fail")
    toggle = command(0, **target(old, 1), current_execution=True)
    for url, request in [(DRAFTS, draft), (TESTED, toggle)]:
        saved = ok(client.post(url, json=request))
        assert saved["retargeted_request_id"] == request["request_id"]
        assert saved["matrix_id"] == new.version.confirmed_matrix_id
    progress, drafts = read(client, new)
    assert "retargeted_request_id" not in drafts[0]
    assert drafts[0]["step_token"] == "2" and drafts[0]["comment"] == "Fail"
    assert [r["step_token"] for r in progress["rows"] if r["effective_tested"]] == ["2"]


@pytest.mark.parametrize("reading, expected", [("20", "Pass"), ("30", "Fail"), ("35 °C", "Fail")])
def test_direct_temperature_comparison_preserves_human_choice(editor, reading, expected):
    client, factory = editor
    plan = snapshot(factory)
    step = target(plan, 3)

    def save(version, result, comment, **extra):
        payload = edit(version, **step, current_execution=True, result=result, comment=comment,
                       observation="", **extra)
        return ok(client.post(DRAFTS, json=payload))

    saved = save(0, reading, "")
    assert saved["comment"] == expected and saved["auto_comment"]
    save(1, "20", "Pending", comment_edited=True)
    assert save(2, "20.0", "Pending")["comment"] == "Pending"
    conflict = save(3, "35", "Pass", comment_edited=True)
    assert conflict["comment"] == "Pass" and conflict["temperature_conflict"]
    mark(client, 0, step)
    waived = save(4, "35", "Pass", customer_exemption="Customer waiver W-5")
    assert not waived.get("temperature_conflict") and waived["customer_exemption"] == "Customer waiver W-5"
    changed = save(5, "36", "Pass")
    assert changed["temperature_conflict"] and not changed.get("customer_exemption")


def test_conflicting_result_enters_review_only_while_done(editor):
    client, factory = editor
    plan = snapshot(factory)
    step = target(plan, 3)
    saved = ok(client.post(DRAFTS, json=edit(**step, current_execution=True, result="35",
                                            comment="Pass", comment_edited=True)))
    assert saved["temperature_conflict"]

    def check_review(confirmed):
        status = ok(client.get("/api/projects/P1/group-completion"))
        group, = status["groups"]
        row = next(item for item in group["steps"] if item["step_token"] == "3")
        assert row["effective_tested"] is confirmed
        assert row["outcome"] == ("review" if confirmed else "not_started")
        assert row["review_required"] and row["result_conflict"]
        for summary in (group["summary"], status["summary"]):
            assert summary["review_required"] == summary["pending_review"] == int(confirmed)
        _, drafts = read(client, plan)
        draft, = [item for item in drafts if item["step_token"] == "3"]
        assert (draft["result"], draft["comment"], draft["version"]) == ("35", "Pass", saved["version"])

    check_review(False)
    revision = mark(client, 0, step)["revision"]
    check_review(True)
    revision = mark(client, revision, step, "clear")["revision"]
    check_review(False)
    mark(client, revision, step)
    check_review(True)


def test_display_only_threshold_edits_cannot_hide_temperature_conflict(editor):
    client, factory = editor
    step = target(snapshot(factory), 3)
    mark(client, 0, step)
    ok(client.post(DRAFTS, json=edit(**step, current_execution=True, result="35", comment="Pass",
                                     comment_edited=True)))
    for limit in ("< 30°C.", "＜ 30℃"):
        publish(client, lambda data: data["rows"][2].update(requirement=limit))
        group, = ok(client.get("/api/projects/P1/group-completion"))["groups"]
        item = next(row for row in group["steps"] if row["step_token"] == "3")
        assert item["effective_tested"] and item["review_required"] and not item["verified_pass"]


@pytest.mark.parametrize(("comment", "outcome", "review"), [
    ("On-going", "ongoing", False),
    ("Ongoing", "ongoing", False),
    ("Pending", "pending", False),
    ("Pass", "pending", True),
])
def test_missing_llcr_reading_respects_explicit_progress_comment(editor, comment, outcome, review):
    client, factory = editor
    publish(client, lambda data: data["rows"][2].update(
        test_item="Contact Resistance, Low Level (LLCR)", method="EIA-364-23",
        condition="20 mV, 100 mA", requirement="Initial ≤ 0.3 mΩ",
    ))
    step = target(snapshot(factory), 3)
    mark(client, 0, step)
    ok(client.post(DRAFTS, json=edit(**step, current_execution=True, result="Initial ≤ mΩ",
                                     comment=comment, comment_edited=True)))

    status = ok(client.get("/api/projects/P1/group-completion"))
    group, = status["groups"]
    item = next(row for row in group["steps"] if row["step_token"] == "3")
    assert item["saved_comment"] == comment
    assert item["effective_tested"] and not item["finished"]
    assert item["outcome"] == outcome and item["pending"] == (outcome == "pending")
    assert item["review_required"] is review
    assert not item["verified_pass"] and not item["verified_fail"]
    assert group["status"] == "in_progress" and status["summary"]["finished"] == 0


def test_unlinked_professional_reading_does_not_become_a_verified_pass(editor):
    client, factory = editor
    publish(client, lambda data: data["rows"][2].update(test_item="LLCR", method="EIA-364-23"))
    step = target(snapshot(factory), 3)
    mark(client, 0, step)
    ok(client.post(DRAFTS, json=edit(**step, current_execution=True, result="20", comment="Pass")))
    summary = ok(client.get("/api/projects/P1/group-completion"))["summary"]
    assert summary["tested"] == 1 and summary["verified_pass"] == 0


def test_completed_ordinary_fail_does_not_stay_in_reported_failure_queue(editor):
    client, factory = editor
    step = target(snapshot(factory), 1)
    ok(client.post(DRAFTS, json=edit(
        **step, current_execution=True, result="Damage", comment="Fail", comment_edited=True,
    )))
    mark(client, 0, step)
    group, = ok(client.get("/api/projects/P1/group-completion"))["groups"]
    row = group["steps"][0]
    assert row["outcome"] == "fail" and row["verified_fail"]
    assert not row["reported_fail"] and not row["review_required"]
    assert not group["summary"]["reported_fail"] and not group["summary"]["review_required"]


def test_dwv_review_explains_what_to_record_after_done(editor):
    client, factory = editor
    publish(client, lambda data: data["rows"][2].update(
        test_item="Dielectric Withstanding Voltage (Humidity conditioning 6800V AC)",
        method="GS-12-5612 6.8",
        condition="6800VAC, 60 seconds",
        requirement="No evidence of arc-over, insulation breakdown, or leakage current >10mA",
    ))
    step = target(snapshot(factory), 3)

    def status():
        group, = ok(client.get("/api/projects/P1/group-completion"))["groups"]
        return next(row for row in group["steps"] if row["step_token"] == "3")

    draft = ok(client.post(DRAFTS, json=edit(
        **step, current_execution=True, result="1", comment="Pass", comment_edited=True,
    )))
    untested = status()
    assert untested["outcome"] == "not_started" and not untested["reasons"]
    mark(client, 0, step)
    unresolved = status()
    assert unresolved["outcome"] == "review" and not unresolved["verified_pass"]
    assert unresolved["saved_result"] == "1" and unresolved["saved_comment"] == "Pass"
    assert not unresolved.get("result_conflict") and not unresolved.get("missing_records")
    reason, = unresolved["reasons"]
    assert "leakage current with its unit" in reason
    assert "arc-over or insulation breakdown" in reason
    assert "Import measurement data" in reason

    ok(client.post(DRAFTS, json=edit(
        draft["version"], **step, current_execution=True, comment="Pass",
        result="No arc-over or insulation breakdown, leakage current = 250 nA",
    )))
    complete = status()
    assert complete["outcome"] == "pass" and not complete["verified_pass"]
    assert complete["missing_records"] == [{"label": "Dielectric withstand voltage"}]
    assert not complete["reasons"]

    result = "No arc-over or insulation breakdown, leakage current = 250 nA"
    ok(client.post(DRAFTS, json=edit(
        draft["version"] + 1, **step, current_execution=True, comment="Refer",
        result=result, comment_edited=True,
    )))
    referenced = status()
    assert referenced["outcome"] == "refer" and referenced["finished"]
    assert not referenced["verified_pass"] and not referenced["verified_fail"]
