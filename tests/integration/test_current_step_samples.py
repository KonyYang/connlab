"""Only an explicit sample assignment belongs to the execution scope."""
import pytest

from tests.integration.test_current_matrix_steps import (
    DRAFTS, TESTED, command, edit, editor, ok, publish, reorder, snapshot, target,
)


def test_numbered_legacy_restriction_is_limited_to_the_matching_number():
    from backend.domain.worksheet_sample_notes import step_sample_notes

    note = "Step 10: Only some samples tested; Step 10(b): Inspect pin; Step 9: not tested"
    assert step_sample_notes(note, ["1", "10(a)", "10(b)"]) == [
        "", "Step 10: Only some samples tested", "Step 10: Only some samples tested; Step 10(b): Inspect pin"]


def set_notes(client, text):
    publish(client, lambda data: data["groups"][0].update(sample_note=text))


def record(client, plan, *numbers):
    for revision, number in enumerate(numbers):
        step = target(plan, number)
        ok(client.post(DRAFTS, json=edit(**step, result=f"Checked {number}", comment="Pass",
                                         observation=f"Observation {number}")))
        ok(client.post(TESTED, json=command(revision, **step)))


def reopened(client, factory):
    plan = snapshot(factory)
    params = {"matrix_id": plan.version.confirmed_matrix_id}
    progress = ok(client.get(TESTED, params=params))
    results = ok(client.get(DRAFTS, params=params))
    group, = ok(client.get("/api/projects/P1/group-completion"))["groups"]
    assert group["summary"]["tested"] == sum(step["effective_tested"] for step in progress["rows"])
    return ({row["step_token"] for row in progress["rows"] if row["effective_tested"]},
            {row["step_token"]: (row["result"], row["comment"], row["observation"]) for row in results["rows"]})


def test_explicit_reassignment_only_invalidates_that_execution_and_blocks_old_window(editor):
    client, factory = editor
    set_notes(client, "Step 1: SN2; Step 2: SN3")
    original = snapshot(factory)
    record(client, original, 1, 2)
    first = target(original, 1)
    set_notes(client, "Step 1: SN4; Step 2: SN3")
    for expected in ("SN4", "SN2"):
        if expected == "SN2":
            set_notes(client, "Step 1: SN2; Step 2: SN3")
        assert reopened(client, factory) == ({"2"}, {"2": ("Checked 2", "Pass", "Observation 2")})
        assert client.post(DRAFTS, json=edit(1, **first)).status_code == 409
        assert client.post(TESTED, json=command(2, "clear", **first)).status_code == 409
    from backend.infrastructure.storage.repositories.results_worksheet import WorksheetRepository
    with factory() as db:
        original_rows = WorksheetRepository(db).rows("P1", first["matrix_id"])
        assert {r["result"] for r in original_rows} == {"Checked 1", "Checked 2"}


def test_an_edited_label_and_a_group_note_are_preserved_without_spreading_a_missing_label(editor):
    client, factory = editor
    set_notes(client, "Step 1: not tested; Step 2: SN3; Take photos")
    record(client, snapshot(factory), 2)

    def change(data):
        data["groups"][0]["sample_note"] = "Step 1: not tested; Step 2: SN3; Step 9: not tested; Keep photos"
        first = data["rows"][0]
        for cell in data["cells"]:
            if cell["draft_row_id"] == first["draft_row_id"]:
                cell["draft_row_id"] = "replacement"
        first["draft_row_id"] = "replacement"

    publish(client, change)
    plan = snapshot(factory)
    assert plan.groups[0].sample_note == "Step 2: SN3; Step 9: not tested; Keep photos"
    assert reopened(client, factory)[0] == {"2"}
    progress = ok(client.get(TESTED, params={"matrix_id": plan.version.confirmed_matrix_id}))
    assert all(not step["blocked"] for step in progress["rows"])


def test_sample_format_and_ordinary_notes_do_not_change_an_execution(editor):
    client, factory = editor
    set_notes(client, "Step 1: SN2, SN4; Step 2: SN3; Photos optional")
    record(client, snapshot(factory), 1, 2)
    set_notes(client, "STEP 1： SN4, SN 2； Step 2: SN3; Different wording.")
    assert reopened(client, factory)[0] == {"1", "2"}
    publish(client, reorder)
    assert reopened(client, factory)[1]["2"] == ("Checked 1", "Pass", "Observation 1")
    set_notes(client, "Step 2: SN4, SN5; Step 1: SN3; Different wording.")
    assert reopened(client, factory)[0] == {"1"}


@pytest.mark.parametrize("operation", ["delete_first", "delete_last", "recreate", "reorder"])
def test_removed_label_never_attaches_to_a_survivor_or_a_reused_number(editor, operation):
    client, factory = editor
    removed = 3 if operation == "delete_last" else 1
    note = f"Step {removed}: not tested; Step 2: SN3"
    set_notes(client, note)
    original = snapshot(factory)
    record(client, original, 2)

    def change(data):
        if operation == "reorder":
            reorder(data)
            return
        row = data["rows"][removed - 1]
        if operation == "recreate":
            for cell in data["cells"]:
                if cell["draft_row_id"] == row["draft_row_id"]:
                    cell["draft_row_id"] = "new-row"
            row["draft_row_id"] = "new-row"
            return
        data["rows"].remove(row)
        data["cells"] = [c for c in data["cells"] if c["draft_row_id"] != row["draft_row_id"]]
        for index, row in enumerate(data["rows"], 1):
            row["row_order"] = index
            next(c for c in data["cells"] if c["draft_row_id"] == row["draft_row_id"])["cell_value"] = str(index)

    publish(client, change)
    kept = "1" if operation in ("delete_first", "reorder") else "2"
    assert reopened(client, factory) == ({kept}, {kept: ("Checked 2", "Pass", "Observation 2")})
    expected = "Step 2: not tested; Step 1: SN3" if operation == "reorder" else f"Step {kept}: SN3"
    assert snapshot(factory).groups[0].sample_note == expected
    from backend.infrastructure.storage.repositories import ConfirmedMatrixAuthorityRepository
    with factory() as db:
        assert ConfirmedMatrixAuthorityRepository(db).get(original.version.confirmed_matrix_id).groups[0].sample_note == note
