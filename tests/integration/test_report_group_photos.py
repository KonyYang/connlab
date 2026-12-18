"""Group pictures use the same retained report, never an unversioned file edit."""
from io import BytesIO
import json

from docx import Document
import pytest

from tests.integration.test_report_sample_chapter import BASE, docx_bytes, lab, ok, png, upload, url


def prepare_groups(lab, *, duplicate=False):
    client = lab["client"]
    context = ok(client.get(BASE))["context"]
    step = context["steps"][0]
    doc = Document(BytesIO(docx_bytes()))
    doc.add_paragraph("3. SAMPLE DESCRIPTION")
    doc.add_paragraph("Samples as received.")
    doc.add_paragraph("6. TEST RESULTS")
    for _ in range(2 if duplicate else 1):
        doc.add_paragraph(f"Group {step['group_label']} Test Results")
        table = doc.add_table(rows=2, cols=6)
        for row, values in zip(table.rows, [
            ["Step", "Test", "Requirement", "Step Description", "Result", "Comment"],
            [step["step_token"], step["test_item"], "No damage", "Inspection", "Manual result", "Accept."],
        ], strict=True):
            for cell, text in zip(row.cells, values, strict=True):
                cell.text = text
    doc.add_paragraph("7. EQUIPMENTS")
    doc.add_paragraph("Retain instrument record")
    data = BytesIO()
    doc.save(data)
    state = ok(upload(lab, content=data.getvalue()))
    return ok(client.post(BASE + "/base", json={
        "source_id": state["sources"][0]["source_id"], "expected_revision": state["revision"]}))


def chapter(client, state, number=6):
    response = ok(client.get(url(state) + "/chapters", params={"expected_revision": state["revision"]}))
    return next(c for c in response["chapters"] if c["number"] == number)


def write(client, state, groups, files=(), **override):
    ctx = state["context"]
    request = dict(expected_revision=state["revision"], chapter_id=chapter(client, state)["id"],
                   edits=[], matrix_id=ctx["matrix_id"], group_id=ctx["steps"][0]["group_id"],
                   photo_plan=dict(groups=groups))
    request.update(override)
    return client.post(url(state) + "/chapters/group-photos", data={"request": json.dumps(request)},
                       files=[("files", (name, content, "image/png")) for name, content in files])


def upload_plan():
    return [dict(caption="Setup of Thermal Shock Testing", layout="triples",
                 photos=[dict(file_index=i) for i in range(3)])]


FILES = [(color + ".png", png(color)) for color in ("blue", "red", "green")]


def test_group_pictures_write_reopen_reorder_rotate_remove_and_reuse(lab):
    client = lab["client"]
    state = prepare_groups(lab)
    section = chapter(client, state)
    item, = section["result_photos"]
    assert item["group_id"] == state["context"]["steps"][0]["group_id"]
    assert item["photo_plan"]["groups"] == []
    saved = ok(write(client, state, upload_plan(), FILES))
    assert saved["revision"] == state["revision"] + 1
    assert len(saved["sources"]) == 4
    endpoint = url(saved) + "/photos/photo-1"
    assert client.get(endpoint).content == FILES[0][1]
    preview = client.get(endpoint, params={"thumbnail": True})
    assert preview.status_code == 200 and preview.headers["content-type"] == "image/png"
    groups = chapter(client, saved)["result_photos"][0]["photo_plan"]["groups"]
    assert len(groups) == 1 and len(groups[0]["photos"]) == 3
    assert groups[0]["caption"] == upload_plan()[0]["caption"]
    assert ok(write(client, saved, groups))["revision"] == saved["revision"]
    photos = groups[0]["photos"]
    photos[1], photos[2] = photos[2], photos[1]
    photos[0]["rotation_degrees"] = 90
    updated = ok(write(client, saved, groups))
    assert updated["revision"] == saved["revision"] + 1
    assert len(updated["sources"]) == 4
    doc = Document(BytesIO(client.get(updated["outputs"][-1]["download_url"]).content))
    assert len(doc.inline_shapes) == 3
    assert [c.text for c in doc.tables[0].rows[1].cells[4:]] == ["Manual result", "Accept."]
    assert doc.paragraphs[-1].text == "Retain instrument record"
    retained = updated["sources"][-1]
    cleared = ok(write(client, updated, []))
    assert not chapter(client, cleared)["result_photos"][0]["photo_plan"]["groups"]
    restore = [dict(caption="After testing", photos=[dict(source_id=retained["source_id"])])]
    again = ok(write(client, cleared, restore))
    assert len(again["sources"]) == 4
    assert len(chapter(client, again)["result_photos"][0]["photo_plan"]["groups"]) == 1


@pytest.mark.parametrize("change", [dict(matrix_id="past"), dict(group_id="other"),
                                     dict(edits=[dict(id="wrong", text="test")])])
def test_group_binding_cannot_redirect_or_change_text(lab, change):
    client = lab["client"]
    state = prepare_groups(lab)
    response = write(client, state, upload_plan(), FILES, **change)
    assert response.status_code in (409, 422)
    assert ok(client.get(BASE)) == state


def test_unrecognized_or_duplicate_group_is_not_an_insert_target(lab):
    client = lab["client"]
    state = prepare_groups(lab, duplicate=True)
    assert write(client, state, upload_plan(), FILES).status_code in (409, 422)
    assert ok(client.get(BASE)) == state


def test_group_deduplicates_renamed_files_without_replacing_a_named_source(lab):
    client = lab["client"]
    initial = ok(write(client, prepare_groups(lab), upload_plan(), FILES))
    groups = chapter(client, initial)["result_photos"][0]["photo_plan"]["groups"]
    assert groups[0]["photos"][0]["linked_source_id"] == initial["sources"][1]["source_id"]
    again = [dict(caption="Duplicate", photos=[dict(file_index=0)])]
    copy = [("other.png", FILES[0][1])]
    assert write(client, initial, groups + again, copy).status_code == 422
    assert ok(client.get(BASE)) == initial
    restored = ok(write(client, initial, again, copy))
    assert len(restored["sources"]) == len(initial["sources"])


def test_missing_or_invalid_photo_does_not_commit_other_images(lab):
    client = lab["client"]
    state = prepare_groups(lab)
    assert write(client, state, upload_plan(), FILES[:-1]).status_code == 422
    assert write(client, state, upload_plan(), [*FILES[:-1], ("empty.png", b"invalid")]).status_code == 422
    assert ok(client.get(BASE)) == state
