"""Ordinary execution and explicit applicability use the same facts on all four surfaces."""
import pytest

from tests.fixtures.worksheet_history import seed_signed
from tests.integration.test_current_execution import mark, read
from tests.integration.test_current_matrix_steps import (
    DRAFTS, TESTED, command, edit, editor, ok, publish, reorder, snapshot, target,
)
from tests.integration.test_current_step_samples import set_notes


def counts(client, plan, expected):
    status, _ = read(client, plan)
    group, = ok(client.get("/api/projects/P1/group-completion"))["groups"]
    project = next(p for p in ok(client.get("/api/projects/registry")) if p["project_id"] == "P1")
    for item in (next(iter(status["group_counts"].values())), group["summary"], project["test_progress"]):
        assert (item["applicable"], item["tested"], item["not_applicable"]) == expected
    return group["steps"]


@pytest.mark.parametrize("note", ["Previous testing was interrupted.", "Step 1: Previous testing was interrupted.",
                                  "Missing photos; analysis pending."])
def test_ordinary_note_does_not_block_execution_or_create_measurements(editor, note):
    client, factory = editor
    set_notes(client, note)
    plan = snapshot(factory)
    counts(client, plan, (3, 0, 0))
    visual = mark(client, 0, target(plan, 1))
    if "interrupted" in note:
        assert not visual["adopted"]
    assert not mark(client, 1, target(plan, 3))["adopted"]
    counts(client, plan, (3, 2, 0))


def test_prose_in_description_and_method_is_not_an_execution_record(editor):
    client, factory = editor

    def change(data):
        data["rows"][0].update(description="Testing was interrupted last year.")
        data["rows"][2].update(method="Standard with cancelled supplement")

    publish(client, change)
    plan = snapshot(factory)
    mark(client, 0, target(plan, 1))
    mark(client, 1, target(plan, 3))
    counts(client, plan, (3, 2, 0))


def test_explicit_partial_step_still_blocks_only_the_affected_execution(editor):
    client, factory = editor
    set_notes(client, "Previous testing was interrupted.; Step 1: tested 2/5 samples")
    plan = snapshot(factory)
    denied = command(0, **target(plan, 1), current_execution=True)
    assert client.post(TESTED, json=denied).status_code == 409
    mark(client, 0, target(plan, 3))
    counts(client, plan, (3, 1, 0))


def applicability(step, version=0, action="exclude", **overrides):
    body = edit(version, **step, current_execution=True, applicability=action, result="", comment="", observation="")
    if action == "exclude":
        body["exclusion_reason"] = "Customer scope, internal only"
    return body | overrides


def test_explicit_exclusion_suspends_partial_coverage_only_until_restored(editor):
    client, factory = editor
    set_notes(client, "Step 1: tested 2/5 samples")
    plan = snapshot(factory)
    step = target(plan, 1)
    assert counts(client, plan, (3, 0, 0))[0]["restriction"] == "incomplete"
    ok(client.post(DRAFTS, json=applicability(step)))
    assert counts(client, plan, (2, 0, 1))[0]["restriction"] == "not_applicable"
    ok(client.post(DRAFTS, json=applicability(step, 1, "restore")))
    assert counts(client, plan, (3, 0, 0))[0]["restriction"] == "incomplete"


@pytest.mark.parametrize("number, new_number", [(1, 2), (3, 3)])
def test_direct_exclusion_reopens_moves_and_restores_empty_without_test_or_signature(editor, number, new_number):
    client, factory = editor
    plan = snapshot(factory)
    step = target(plan, number)
    assert client.post(DRAFTS, json=applicability(step, exclusion_reason="  ")).status_code == 422
    request = applicability(step)
    saved = ok(client.post(DRAFTS, json=request))
    assert ok(client.post(DRAFTS, json=request)) == saved
    assert saved["excluded_from_execution"] and not saved["decision"]
    assert not (saved["result"] or saved["comment"] or saved["observation"])
    for new in (False, True):
        if new:
            publish(client, reorder)
            plan = snapshot(factory)
            step = target(plan, new_number)
        status, drafts = read(client, plan)
        row, = drafts
        assert row["exclusion_reason"] == request["exclusion_reason"] and row["excluded_from_execution"]
        assert row["step_token"] == step["step_token"] and not row["decision"]
        not_applicable = [r for r in status["rows"] if r["restriction"] == "not_applicable"]
        assert [r["step_token"] for r in not_applicable] == [step["step_token"]]
        only, = [r for r in counts(client, plan, (2, 0, 1)) if r["not_applicable"]]
        assert not only["review_required"] and not only["effective_tested"]
        assert client.post(TESTED, json=command(0, **step, current_execution=True)).status_code == 409
    restored = ok(client.post(DRAFTS, json=applicability(step, 1, "restore")))
    assert not restored.get("excluded_from_execution") and not restored.get("exclusion_reason")
    assert not restored["result"] and not restored["comment"]
    counts(client, plan, (3, 0, 0))


@pytest.mark.parametrize("number, value", [(1, "Housing cracked"), (3, "35")])
def test_exclusion_does_not_erase_the_performed_test_or_manual_result(editor, number, value):
    client, factory = editor
    plan = snapshot(factory)
    step = target(plan, number)
    fields = dict(result=value, comment="Fail", observation="Original internal finding", observation_mode="separate")
    ok(client.post(DRAFTS, json=edit(**step, current_execution=True, **fields)))
    mark(client, 0, step)
    request = applicability(step, 1, **fields)
    saved = ok(client.post(DRAFTS, json=request))
    assert all(saved[k] == v for k, v in fields.items())
    excluded, = [r for r in counts(client, plan, (2, 0, 1)) if r["not_applicable"]]
    assert excluded["state"] == "tested" and not excluded["verified_fail"]
    stale = command(1, "clear", **step, current_execution=True)
    assert client.post(TESTED, json=stale).status_code == 409
    assert client.post(DRAFTS, json=applicability(step, 1, "restore", **fields)).status_code == 409
    restored = ok(client.post(DRAFTS, json=applicability(step, 2, "restore", **fields)))
    assert all(restored[k] == v for k, v in fields.items())
    row, = [r for r in counts(client, plan, (3, 1, 0)) if r["effective_tested"]]
    assert row["verified_fail"] and not row["review_required"]


@pytest.mark.parametrize("typed", [False, True])
def test_restored_untouched_visual_can_adopt_once_and_temperature_can_calculate(editor, typed):
    client, factory = editor
    plan = snapshot(factory)
    first, temp = target(plan, 1), target(plan, 3)
    version = int(typed)
    for step in (first, temp):
        if typed:
            ok(client.post(DRAFTS, json=edit(**step, result="", comment="N/A", observation="",
                                             comment_edited=True, current_execution=True)))
        counts(client, plan, (3, 0, 0))
        ok(client.post(DRAFTS, json=applicability(step, version)))
        restored = ok(client.post(DRAFTS, json=applicability(step, version + 1, "restore")))
        assert not any(restored.get(key) for key in ("result", "comment", "body_fields", "decision"))
    counts(client, plan, (3, 0, 0))
    request = command(0, **first, current_execution=True)
    visual, = ok(client.post(TESTED, json=request))["adopted"]
    assert (visual["version"], visual["result"], visual["comment"]) == (version + 3, "No detriment", "Pass")
    assert ok(client.post(TESTED, json=request))["adopted"] == [visual]
    mark(client, 1, temp)
    saved = ok(client.post(DRAFTS, json=edit(version + 2, **temp, current_execution=True,
                                            result="20", comment="", observation="")))
    assert saved["comment"] == "Pass" and saved["auto_comment"]
    assert sum(s["verified_pass"] for s in counts(client, plan, (3, 2, 0))) == 2


@pytest.mark.parametrize("comment", ["Fail", "Pending", "Refer", ""])
def test_typed_na_preserves_previous_manual_choice_and_clear_intent(editor, comment):
    client, factory = editor
    step = target(snapshot(factory), 1)
    for version, text in enumerate((comment, "N/A")):
        ok(client.post(DRAFTS, json=edit(version, **step, result="", comment=text, observation="",
                                         comment_edited=True, current_execution=True)))
    ok(client.post(DRAFTS, json=applicability(step, 2)))
    restored = ok(client.post(DRAFTS, json=applicability(step, 3, "restore")))
    assert restored["comment"] == comment and restored["body_fields"]["comment"] == ("set" if comment else "clear")
    assert not mark(client, 0, step)["adopted"]


@pytest.mark.parametrize("previous", ["Fail", None])
def test_slow_keyboard_na_does_not_restore_autosaved_fragments(editor, previous):
    client, factory = editor
    plan = snapshot(factory)
    step = target(plan, 1)
    texts = ([previous] if previous else []) + ["N", "N/", "N/A"]
    for version, text in enumerate(texts):
        saved = ok(client.post(DRAFTS, json=edit(version, **step, result="", comment=text, observation="",
                                                comment_edited=True, current_execution=True)))
        assert saved["comment"] == text and not saved.get("excluded_from_execution")
    ok(client.post(DRAFTS, json=applicability(step, len(texts))))
    restored = ok(client.post(DRAFTS, json=applicability(step, len(texts) + 1, "restore")))
    assert restored["comment"] == (previous or "")
    assert bool(mark(client, 0, step)["adopted"]) == (previous is None)


@pytest.mark.parametrize('origin,parts', [
    (None, [('N', None), ('No', None), ('Not', None), ('Not applicable', None)]),
    (None, [('No', False), ('Not applicable', True)]),
    ('No', [('N', False), ('No', True), ('Not applicable', False)]),
    ('Fail', [('Fail', False), ('No', False), ('Not applicable', True)]),
    ('Pending', [('Pending', False), ('N', False), ('No', True), ('Not applicable', True)]),
    ('', [('', False), ('N', False), ('No', True), ('Not applicable', True)]),
])
def test_continuous_na_input_keeps_only_the_independent_comment(editor, origin, parts):
    client, factory = editor
    plan = snapshot(factory)
    step = target(plan, 1)
    observation = 'Private note' if origin == 'Fail' else ''
    for version, (text, continues) in enumerate(parts):
        body = edit(version, **step, result='', comment=text, observation=observation,
                    current_execution=True, comment_edited=True)
        if continues is not None:
            body['comment_continues'] = continues
        saved = ok(client.post(DRAFTS, json=body))
        assert saved['comment'] == text and not saved.get('excluded_from_execution')
    ok(client.post(DRAFTS, json=applicability(step, len(parts))))
    counts(client, plan, (2, 0, 1))
    ok(client.post(DRAFTS, json=applicability(step, len(parts) + 1, 'restore')))
    _, (restored,) = read(client, plan)
    assert restored['comment'] == (origin or '') and restored['observation'] == observation
    assert restored['body_fields'].get('comment') == (None if origin is None else 'set' if origin else 'clear')
    counts(client, plan, (3, 0, 0))
    adopted = mark(client, 0, step)['adopted']
    assert [(r['result'], r['comment']) for r in adopted] == ([('No detriment', 'Pass')] if origin is None else [])


def test_independent_observation_and_explicit_result_clear_prevent_automatic_adoption(editor):
    client, factory = editor
    for number in (1, 2):
        step = target(snapshot(factory), number)
        version = 0
        if number == 1:
            ok(client.post(DRAFTS, json=edit(**step, current_execution=True)))
            version += 1
        note = "Keep connector dry" if number == 2 else ""
        ok(client.post(DRAFTS, json=edit(version, **step, current_execution=True, result="", comment="",
                                         observation=note, observation_mode="separate")))
        ok(client.post(DRAFTS, json=applicability(step, version + 1)))
        restored = ok(client.post(DRAFTS, json=applicability(step, version + 2, "restore")))
        assert restored["observation"] == note
        assert not mark(client, number - 1, step)["adopted"]


def test_typing_na_is_not_an_exclusion_and_changing_the_condition_does_not_transfer_it(editor):
    client, factory = editor
    plan = snapshot(factory)
    step = target(plan, 3)
    ok(client.post(DRAFTS, json=edit(**step, result="", comment="N/A", observation="", current_execution=True)))
    counts(client, plan, (3, 0, 0))
    ok(client.post(DRAFTS, json=applicability(step, 1, comment="N/A")))
    counts(client, plan, (2, 0, 1))
    publish(client, lambda data: data["rows"][2].update(condition="500 A"))
    counts(client, snapshot(factory), (3, 0, 0))
    assert client.post(DRAFTS, json=applicability(step, 2, "restore")).status_code == 409


def test_ordinary_exclusion_cannot_replace_linked_data_or_bypass_a_retest(editor):
    from backend.api.dependencies import get_settings
    from backend.api.main import app
    from backend.api.routes_local_identity import get_profile_service
    from tests.integration.test_current_step_portability import _map_source
    from tests.integration.test_group_management import manage

    client, factory = editor
    plan = snapshot(factory)
    first, second, third = [target(plan, i) for i in (1, 2, 3)]
    _map_source(client, 0, "temperature", "rise.csv", b"Sample,Rise\nSN2,20\n", third, "20")
    assert client.post(DRAFTS, json=applicability(third)).status_code == 409
    get_profile_service(app.dependency_overrides[get_settings]()).save("Engineer")
    mark(client, 0, first)
    manage(client, "request", ["1"], reason="Check new housing", group_id=first["group_id"])
    assert client.post(DRAFTS, json=applicability(first, 1)).status_code == 409
    ok(client.post(DRAFTS, json=applicability(second)))
    counts(client, plan, (2, 1, 1))


def test_later_temperature_link_still_allows_restoring_only_the_ordinary_exclusion(editor):
    from tests.integration.test_current_step_portability import _map_source

    client, factory = editor
    plan = snapshot(factory)
    step = target(plan, 3)
    ok(client.post(DRAFTS, json=applicability(step)))
    _map_source(client, 0, "temperature", "rise.csv", b"Sample,Rise\nSN2,20\n", step, "20")
    restored = ok(client.post(DRAFTS, json=applicability(step, 1, "restore")))
    assert not restored.get("excluded_from_execution") and not restored["result"] and not restored["comment"]
    assert counts(client, plan, (3, 0, 0))[2]["linked"]
    assert client.post(DRAFTS, json=applicability(step, 2)).status_code == 409


@pytest.mark.parametrize("marker", ["result", "comment"])
def test_restore_inherited_exclusion_preserves_private_observation(editor, marker):
    from backend.api.dependencies import get_settings
    from backend.api.main import app
    from backend.api.routes_local_identity import get_profile_service
    from tests.integration.test_worksheet_drafts import confirm

    client, factory = editor
    get_profile_service(app.dependency_overrides[get_settings]()).save("Engineer")
    first = target(snapshot(factory), 1)
    fields = dict(result="", comment="", observation="Original scope note")
    fields[marker] = "N/A"
    seed_signed({'client': editor[0], 'factory': editor[1]}, confirm(**first, outcome="not_applicable", **fields))
    assert client.post(DRAFTS, json=applicability(first, 1)).status_code == 409
    publish(client, reorder)
    plan = snapshot(factory)
    step = target(plan, 2)
    restored = ok(client.post(DRAFTS, json=applicability(step, 1, "restore", **fields)))
    assert restored["observation"] == fields["observation"]
    assert not restored["result"] and not restored["comment"] and not restored["decision"]
    counts(client, plan, (3, 0, 0))
