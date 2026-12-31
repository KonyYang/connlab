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


@pytest.mark.parametrize("missing", [(1,), (1, 2, 3)])
@pytest.mark.parametrize("operation", ["keep", "swap", "delete", "recreate"])
def test_legacy_notes_track_only_proven_surviving_cells(editor, missing, operation):
    from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixStepQuantityModel as Q
    from tests.integration.test_current_matrix_steps import EDITOR

    client, factory = editor
    set_notes(client, "Step 1: inspect housing; Step 2: SN3; Photos optional")
    matrix = snapshot(factory).version.confirmed_matrix_id
    # Simulate incomplete pre-migration storage only in this blank fixture.
    with factory() as db:
        db.query(Q).filter(Q.confirmed_matrix_id == matrix, Q.step_sequence.in_(missing)).delete()
        db.commit()

    def change(data):
        if operation == "keep":
            data["rows"][0]["requirement"] += "."
        elif operation == "swap":
            reorder(data)
        elif operation == "delete":
            first = data["rows"].pop(0)
            for i, row in enumerate(data["rows"], 1):
                row["row_order"] = i
            data["cells"] = [c for c in data["cells"] if c["draft_row_id"] != first["draft_row_id"]]
            for cell in data["cells"]:
                cell["cell_value"] = str(int(cell["cell_value"]) - 1)
        else:
            first = data["rows"][0]
            for cell in data["cells"]:
                if cell["draft_row_id"] == first["draft_row_id"]:
                    cell["draft_row_id"] = "replacement"
            first["draft_row_id"] = "replacement"

    publish(client, change)
    expected = {"keep": "Step 1: inspect housing; Step 2: SN3; Photos optional",
                "swap": "Step 2: inspect housing; Step 1: SN3; Photos optional",
                "delete": "Step 1: SN3; Photos optional", "recreate": "Step 2: SN3; Photos optional"}
    assert snapshot(factory).groups[0].sample_note == expected[operation]
    assert ok(client.get(EDITOR))["editor_draft"]["groups"][0]["sample_note"] == expected[operation]
    assert reopened(client, factory) == (set(), {})


@pytest.mark.parametrize("single", [False, True])
@pytest.mark.parametrize("new_text", [
    "Step 1: SN 2; Step 2: SN3",
    "Step 1: SN2.; Step 2: SN3",
    "STEP 1: SN2; Step 2: SN3",
    "Step 1: SN2; Step 2: SN3; Step 1: Photos optional",
    "Step 1: SN2 (photos optional); Step 2: SN3",
    "Step 1: SN2, Photos optional; Step 2: SN3",
])
def test_formatting_on_reorder_does_not_reassign_samples(editor, new_text, single):
    from backend.domain.worksheet_sample_notes import explicit_samples
    from backend.application.matrix_step_identity import current_step_keys
    from tests.integration.test_current_step_portability import _map_source, png
    from backend.infrastructure.storage.repositories.current_matrix import enable_current_copy

    client, factory = editor
    if single:
        with factory.begin() as db:
            enable_current_copy(db, 'P1')
    set_notes(client, "Step 1: SN2; Step 2: SN3")
    old = snapshot(factory)
    record(client, old, 1, 2)
    first = target(old, 1)
    _map_source(client, 0, "photo", "housing.png", png("blue"), first, "Housing")

    def update(data):
        reorder(data)
        data["groups"][0]["sample_note"] = new_text

    publish(client, update)
    current = snapshot(factory)
    note = current.groups[0].sample_note
    assert explicit_samples(note) == {2: {"2"}, 1: {"3"}}
    assert ("Photos optional" in note) == ("Photos optional" in new_text)
    assert reopened(client, factory) == ({"1", "2"}, {"2": ("Checked 1", "Pass", "Observation 1"),
                                                      "1": ("Checked 2", "Pass", "Observation 2")})
    second = target(current, 2)
    from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
    with factory() as db:
        photo, = ReportAuthoringRepository(db).get("P1").mappings
        assert (photo.kind, photo.sample_ids) == ("photo", ("SN2",))
    reference = photo.group_id, photo.row_id, photo.step_token
    actual = reference if single else current_step_keys(old, current)[reference]
    assert actual == (second["group_id"], second["row_id"], "2")


def test_only_numbers_in_the_explicit_sample_list_are_assigned():
    from backend.domain.worksheet_sample_notes import explicit_samples
    assert explicit_samples("Step 1: SN2, SN5 (take 3 photos); Step 2: SN9，拍照2次") == {
        1: {"2", "5"}, 2: {"9"}}
    assert not explicit_samples("Step 1: SN2-5; Step 2: SN3 (or SN7); Step 3: SN10, 11")


def test_reorder_with_edited_allocation_keeps_submitted_numbers_and_isolates_changed_steps(editor):
    from tests.integration.test_current_matrix_steps import EDITOR
    client, factory = editor
    set_notes(client, "Step 1: SN2; Step 2: SN3; Photos optional")
    old = snapshot(factory)
    record(client, old, 1, 2, 3)
    submitted = "Step 1: SN4; Step 2: SN3; Keep photos"

    def change(data):
        reorder(data)
        data["groups"][0]["sample_note"] = submitted

    publish(client, change)
    assert snapshot(factory).groups[0].sample_note == submitted
    assert ok(client.get(EDITOR))["editor_draft"]["groups"][0]["sample_note"] == submitted
    assert reopened(client, factory) == ({"3"}, {"3": ("Checked 3", "Pass", "Observation 3")})
    for n in (1, 2):
        assert client.post(DRAFTS, json=edit(1, **target(old, n))).status_code == 409


def test_manually_renumbered_allocations_keep_the_same_samples_after_reorder(editor):
    client, factory = editor
    set_notes(client, "Step 1: SN2; Step 2: SN3; Photos optional")
    record(client, snapshot(factory), 1, 2)

    def change(data):
        reorder(data)
        data["groups"][0]["sample_note"] = "Step 1: SN3; Step 2: SN2; Keep photos"

    publish(client, change)
    assert snapshot(factory).groups[0].sample_note == "Step 1: SN3; Step 2: SN2; Keep photos"
    assert reopened(client, factory) == (
        {"1", "2"}, {"1": ("Checked 2", "Pass", "Observation 2"), "2": ("Checked 1", "Pass", "Observation 1")})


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
