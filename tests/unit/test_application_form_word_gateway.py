from __future__ import annotations

from hashlib import sha256
from backend.shared.office_trace import trace_scope
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from backend.infrastructure.office import application_form_word_gateway as gateway
from backend.infrastructure.office.office_facade import OfficeFacade
from backend.infrastructure.office.word_document_gateway import WordDocumentGateway
from backend.infrastructure.office.application_form_header_ltr_xml import (
    normalize_header_ltr_layout,
)
from backend.infrastructure.office.application_form_word_session import (
    ApplicationFormWordSession,
)
from backend.infrastructure.office.application_form_word_targets import (
    ApplicationFormWordTarget,
    ApplicationFormWordTargetIndex,
)
from backend.infrastructure.office.models import OfficeTimingSnapshot
from backend.infrastructure.office.models import (
    WordApplicationFormIssue,
    WordApplicationFormReplayRequired,
    WordSection2WriteResult,
)


def test_word_document_gateway_passes_optional_application_form_session(
    monkeypatch,
    tmp_path,
) -> None:
    captured: dict[str, object | None] = {}
    source = tmp_path / "request.docx"
    source.write_bytes(b"fake-docx")
    session = object()

    def fake_requires_com(path):
        return True

    def fake_write(path, fields, *, word_session=None):
        captured["word_session"] = word_session
        return WordSection2WriteResult(changed_fields=(), unchanged_fields=())

    monkeypatch.setattr(
        "backend.infrastructure.office.word_document_gateway.application_form_requires_com",
        fake_requires_com,
    )
    monkeypatch.setattr(
        "backend.infrastructure.office.word_document_gateway.write_application_form_fields_with_com",
        fake_write,
    )

    WordDocumentGateway().write_application_form_fields(
        source,
        {"ltr_number": "DL-2026-05-011"},
        application_form_word_session=session,
    )

    assert captured["word_session"] is session


def test_office_facade_owns_application_form_word_session(monkeypatch, tmp_path) -> None:
    source = tmp_path / "request.docx"
    source.write_bytes(b"fake-docx")
    events: list[str] = []

    class _Session:
        def __enter__(self):
            events.append("enter")
            return self

        def __exit__(self, exc_type, exc, traceback):
            events.append("exit")

    class _Gateway:
        def write_application_form_fields(
            self,
            path,
            fields,
            *,
            application_form_word_session=None,
        ):
            assert path == source
            assert fields == {"ltr_number": "DL-2026-05-011"}
            assert isinstance(application_form_word_session, _Session)
            events.append("write")
            return WordSection2WriteResult(changed_fields=(), unchanged_fields=())

    monkeypatch.setattr(
        "backend.infrastructure.office.office_facade.ApplicationFormWordSession",
        _Session,
    )
    monkeypatch.setattr(
        "backend.infrastructure.office.office_facade.application_form_requires_com",
        lambda path: True,
    )

    OfficeFacade(word_gateway=_Gateway()).write_word_application_form_fields_with_owned_session(
        source,
        {"ltr_number": "DL-2026-05-011"},
    )

    assert events == ["enter", "write", "exit"]


def test_office_facade_owned_session_falls_back_without_starting_word(
    monkeypatch,
    tmp_path,
) -> None:
    source = tmp_path / "request.docx"
    source.write_bytes(b"fake-docx")
    events: list[str] = []

    class _Session:
        def __enter__(self):
            raise AssertionError("Word session should not start for non-COM documents")

        def __exit__(self, exc_type, exc, traceback):
            events.append("exit")

    class _Gateway:
        def write_application_form_fields(self, path, fields, **kwargs):
            assert path == source
            assert fields == {"ltr_number": "DL-2026-05-011"}
            assert kwargs == {}
            events.append("write_default")
            return WordSection2WriteResult(changed_fields=(), unchanged_fields=())

    monkeypatch.setattr(
        "backend.infrastructure.office.office_facade.ApplicationFormWordSession",
        _Session,
    )
    monkeypatch.setattr(
        "backend.infrastructure.office.office_facade.application_form_requires_com",
        lambda path: False,
    )

    result = OfficeFacade(
        word_gateway=_Gateway()
    ).write_word_application_form_fields_with_owned_session(
        source,
        {"ltr_number": "DL-2026-05-011"},
    )

    assert result.changed_fields == ()
    assert events == ["write_default"]


def test_office_timing_snapshot_returns_named_stage_seconds() -> None:
    snapshot = OfficeTimingSnapshot.from_seconds(
        {
            "word_dispatch": 1.25,
            "document_open": 2.5,
        }
    )

    assert snapshot.stage_seconds("word_dispatch") == 1.25
    assert snapshot.stage_seconds("document_open") == 2.5
    assert snapshot.stage_seconds("missing") == 0.0
    assert snapshot.total_seconds == 3.75


def test_application_form_word_gateway_records_split_close_and_quit_timings(monkeypatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "request.docx").touch()
    word = _FakeWordApplication()
    session = ApplicationFormWordSession(dispatch_factory=lambda: word)

    with session:
        result = gateway.write_application_form_fields_with_com(
            _FakePath(),
            {},
            word_session=session,
        )
        assert not word.quit_called

    stages = {stage.name for stage in result.timings.stages}
    assert "document_close" in stages
    assert "document_close_quit" in stages
    assert "word_quit" not in stages
    assert word.Documents.opened[0].closed
    assert word.quit_called


def test_application_form_word_gateway_default_path_quits_owned_session(monkeypatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "request.docx").touch()
    word = _FakeWordApplication()

    monkeypatch.setattr(
        gateway,
        "ApplicationFormWordSession",
        lambda: ApplicationFormWordSession(dispatch_factory=lambda: word),
    )

    result = gateway.write_application_form_fields_with_com(_FakePath(), {})

    assert result.timings.stage_seconds("word_dispatch") >= 0
    assert result.timings.stage_seconds("document_close") >= 0
    assert result.timings.stage_seconds("word_quit") >= 0
    assert result.timings.stage_seconds("document_close_quit") >= 0
    assert word.Documents.opened[0].closed
    assert word.quit_called


@pytest.fixture
def application_form_com(monkeypatch):
    document = _FakeWordDocument("request.docx")
    session = SimpleNamespace(
        open_document=lambda _: document,
        close_document=lambda doc, *, save: doc.Close(SaveChanges=save),
    )
    targets = {}
    monkeypatch.setattr(
        ApplicationFormWordTargetIndex, "build", lambda *args, **kwargs: ApplicationFormWordTargetIndex(targets)
    )

    def target(field_key, cell):
        targets[field_key] = ApplicationFormWordTarget(field_key, cell, field_key, "table cell")

    return document, session, target


@pytest.mark.parametrize("readable_after_save", [True, False])
def test_generated_form_logs_body_before_save_on_return_and_after_close(
    application_form_com, tmp_path, readable_after_save,
):
    document, session, target = application_form_com
    target("lab", _FakeCell("Previous lab"))
    working = tmp_path / "form.docx"
    original_body = b"<document>original</document>"
    saved_body = b"<document>saved</document>"

    def write_body(body):
        with ZipFile(working, "w") as package:
            package.writestr("word/document.xml", body)

    def save():
        assert not document.closed
        if readable_after_save:
            write_body(saved_body)
        else:
            working.unlink()

    def close_document(opened, *, save):
        assert not save
        opened.Close(SaveChanges=save)
        write_body(original_body)

    write_body(original_body)
    document.Save = save
    session.close_document = close_document
    records = []
    with trace_scope(observer=records.append):
        result = gateway.write_application_form_fields_with_com(
            working, {"lab": "Dongguan"}, word_session=session, sample_rows=(),
        )
    assert [change.field_key for change in result.changed_fields] == ["lab"]
    assert document.closed
    trace = [row for row in records if row["phase"] in {"before_save", "after_save", "after_close"}]
    assert [row["phase"] for row in trace] == ["before_save", "after_save", "after_close"]
    assert len({row["artifact"]["path_id"] for row in trace}) == 1
    original_sha = sha256(original_body).hexdigest()
    assert trace[0]["artifact"]["body_sha256"] == trace[2]["artifact"]["body_sha256"] == original_sha
    if readable_after_save:
        assert trace[1]["artifact"]["body_sha256"] == sha256(saved_body).hexdigest()
    else:
        assert trace[1]["artifact"]["error"] == "FileNotFoundError"
    assert "Previous lab" not in str(records) and "Dongguan" not in str(records)


@pytest.mark.parametrize(
    ("requested", "reason"),
    [
        ("QA-PROJ-123", "allows at most 10 characters"),
        ("QA123", "requires a number"),
        ("1234567890", ""),
    ],
)
def test_full_form_reports_optional_refusals_and_updates_lab(application_form_com, requested, reason):
    document, session, target = application_form_com
    number = SimpleNamespace(Type=70, Result="1234567", TextInput=SimpleNamespace(Type=1, MaxLength=10))
    project_cell = _FakeCell("1234567")
    project_cell.Range.FormFields = SimpleNamespace(Count=1, Item=lambda _: number)
    recipients = _FakeCell("Original recipients")
    recipients.Range.FormFields = _FakeCount(3)
    lab = _FakeCell("Previous lab")
    target("project_number", project_cell)
    target("send_report_copies_to", recipients)
    target("lab", lab)

    result = gateway.write_application_form_fields_with_com(
        _FakePath(),
        {"project_number": requested, "send_report_copies_to": "Private request", "lab": "Current lab"},
        word_session=session,
        sample_rows=(),
    )

    assert recipients.Range.Text == "Original recipients\r\x07"
    assert result.issues[-1] == WordApplicationFormIssue(
        "send_report_copies_to", "Multiple legacy fields share the target cell."
    )
    assert "Private request" not in str(result.issues)
    if reason:
        assert number.Result == "1234567"
        assert result.issues[0].field_key == "project_number" and reason in result.issues[0].reason
        assert requested not in str(result.issues)
        assert [field.field_key for field in result.changed_fields] == ["lab"]
    else:
        assert number.Result == requested
        assert len(result.issues) == 1
        assert [field.field_key for field in result.changed_fields] == ["project_number", "lab"]
    assert lab.Range.Text == "Current lab"
    assert document.saved and document.closed


def test_full_form_preserves_refused_section_two_field_and_continues(application_form_com):
    document, session, target = application_form_com
    lab = _FakeCell("Original lab")
    lab.Range.FormFields = _FakeCount(3)
    personnel = _FakeCell("Original personnel")
    target("lab", lab)
    target("project_leader", personnel)

    result = gateway.write_application_form_fields_with_com(
        _FakePath(), {"lab": "New lab", "project_leader": "New personnel"}, word_session=session, sample_rows=(),
    )

    assert result.issues == (WordApplicationFormIssue("lab", "Multiple legacy fields share the target cell."),)
    assert lab.Range.Text == "Original lab\r\x07"
    assert personnel.Range.Text == "New personnel"
    assert document.saved and document.closed


@pytest.mark.parametrize("write_warning", ["Multiple legacy fields share the target cell.", None])
def test_full_form_never_saves_unknown_or_unverified_com_mutation(
    monkeypatch, application_form_com, write_warning,
):
    document, session, target = application_form_com
    target("lab", _FakeCell("Original value"))

    def writer(cell, value):
        cell.Range.Text = "Unexpected change"
        return write_warning

    monkeypatch.setattr(gateway, "_write_com_cell_value", writer)
    with pytest.raises(WordApplicationFormReplayRequired) as replay:
        gateway.write_application_form_fields_with_com(
            _FakePath(), {"lab": "New value"}, word_session=session, sample_rows=(),
        )

    assert replay.value.issue.field_key == "lab"
    assert not document.saved and document.closed


def test_full_form_replays_entire_row_when_second_com_cell_refuses_after_first_changed(
    monkeypatch, application_form_com,
):
    document, session, _ = application_form_com
    first = [_FakeCell("Test before"), _FakeCell("Spec before")]
    first[1].Range.FormFields = _FakeCount(3)
    later = [_FakeCell("Later test"), _FakeCell("Later spec")]
    rows = [[_FakeCell("Tests to be Performed"), _FakeCell("Applicable Specifications")], first, later]
    monkeypatch.setattr(gateway, "com_iter", lambda _: [object()])
    monkeypatch.setattr(gateway, "com_application_form_rows", lambda _: rows)
    fields = {"test_item": "First new test\nSecond new test", "applicable_specifications": "First new spec"}

    with pytest.raises(WordApplicationFormReplayRequired) as replay:
        gateway.write_application_form_fields_with_com(
            _FakePath(), fields, word_session=session, sample_rows=(),
        )

    assert replay.value.issue == WordApplicationFormIssue(
        "tests_and_specifications", "Multiple legacy fields share the target cell.", 1
    )
    assert first[0].Range.Text == "First new test"
    assert not document.saved and document.closed
    first[0].Range.Text = "Test before\r\x07"  # A pristine copy is supplied by the caller.
    result = gateway.write_application_form_fields_with_com(
        _FakePath(), fields, word_session=session, sample_rows=(), skip_issues=(replay.value.issue,),
    )
    assert [cell.Range.Text for cell in first] == ["Test before\r\x07", "Spec before\r\x07"]
    assert [cell.Range.Text for cell in later] == ["Second new test", "Later spec\r\x07"]
    assert result.updated_rows == 1
    assert result.issues == (replay.value.issue,)



def test_legacy_com_plan_still_counts_unchanged_cells_with_word_cell_markers(monkeypatch, application_form_com):
    document, session, _ = application_form_com
    cells = [_FakeCell("Existing test"), _FakeCell("Existing spec")]
    rows = [[_FakeCell("Tests to be Performed"), _FakeCell("Applicable Specifications")], cells]
    monkeypatch.setattr(gateway, "com_iter", lambda _: [object()])
    monkeypatch.setattr(gateway, "com_application_form_rows", lambda _: rows)

    result = gateway.write_application_form_fields_with_com(
        _FakePath(), {"test_item": "Existing test", "applicable_specifications": "Existing spec"},
        word_session=session, sample_rows=(),
    )

    assert (result.updated_rows, result.unchanged_rows) == (0, 1)
    assert result.issues == ()
    assert document.closed and not document.saved


@pytest.mark.parametrize("word_flattens_break", [False, True])
def test_confirmed_com_pair_replaces_flattened_text_and_verifies_line_boundaries(
    monkeypatch, application_form_com, word_flattens_break,
):
    from backend.domain.test_requirement import TestRequirementRow

    document, session, _ = application_form_com
    cells = [_FakeCell("First detail Second detail"), _FakeCell("Spec; Annex A")]
    rows = [[_FakeCell("Tests to be Performed"), _FakeCell("Applicable Specifications")],
            cells, [_FakeCell(""), _FakeCell("")]]
    monkeypatch.setattr(gateway, "com_iter", lambda _: [object()])
    monkeypatch.setattr(gateway, "com_application_form_rows", lambda _: rows)

    def write(cell, value):
        cell.Range.Text = value.replace("\n", " " if word_flattens_break else "\v") + "\r\x07"
        return None

    monkeypatch.setattr(gateway, "_write_com_cell_value", write)
    options = {
        "word_session": session,
        "sample_rows": (),
        "test_requirement_rows": (TestRequirementRow("First detail\nSecond detail", "Spec; Annex A"),),
    }
    if word_flattens_break:
        with pytest.raises(WordApplicationFormReplayRequired) as replay:
            gateway.write_application_form_fields_with_com(_FakePath(), {}, **options)
        assert replay.value.issue.row_number == 1
        assert document.closed and not document.saved
    else:
        result = gateway.write_application_form_fields_with_com(_FakePath(), {}, **options)
        assert cells[0].Range.Text == "First detail\vSecond detail\r\x07"
        assert result.updated_rows == 1
        assert result.issues == ()
        assert document.closed and document.saved


@pytest.mark.parametrize("heading_position", ["paragraph", "merged first row"])
def test_full_com_form_excludes_titled_sample_table_and_cannot_read_its_rows_as_sections(heading_position):
    def table(rows, preceding=""):
        cells = [[_FakeCell(text) for text in row] for row in rows]
        return SimpleNamespace(
            Rows=_FakeCount(len(rows)),
            Columns=_FakeCount(max(map(len, rows))),
            Cell=lambda row, column: cells[row - 1][column - 1],
            Range=SimpleNamespace(Previous=lambda *_: SimpleNamespace(Text=preceding)),
        )

    heading = [["Test Sample Information"]] if heading_position == "merged first row" else []
    preceding = "Test Sample Information:" if heading_position == "paragraph" else ""
    samples = table(heading + [
        ["Product Name", "Internal Trace Ref"], ["Hand-entered sample", "AB-12"], ["Section 2"],
    ], preceding=preceding)
    reference = table([["Lab Performing the Tests", "Earlier reference"]])
    actual_lab = table([["Lab Performing the Tests", "Old lab"]])
    request = table([["Product Description", "Old description"]])
    tables = [table([["Section 1"]]), samples, reference, request, table([["Section 2"]]), actual_lab]
    document = _FakeWordDocument("request.docx")
    document.Tables = SimpleNamespace(Count=len(tables), Item=lambda index: tables[index - 1])
    session = SimpleNamespace(
        open_document=lambda _: document,
        close_document=lambda doc, *, save: doc.Close(SaveChanges=save),
    )

    result = gateway.write_application_form_fields_with_com(
        _FakePath(), {"product_description": "New description", "lab": "Updated lab"},
        word_session=session, sample_rows=(),
    )

    assert samples.Cell(1 + len(heading), 2).Range.Text == "Internal Trace Ref\r\x07"
    assert samples.Cell(2 + len(heading), 1).Range.Text == "Hand-entered sample\r\x07"
    assert reference.Cell(1, 2).Range.Text == "Earlier reference\r\x07"
    assert actual_lab.Cell(1, 2).Range.Text == "Updated lab"
    assert request.Cell(1, 2).Range.Text == "New description"
    assert result.issues == ()
    assert document.saved


def test_body_value_readback_requires_exact_visible_value() -> None:
    assert gateway._body_value_matches("DL-2026-05-011", "DL-2026-05-011")
    assert not gateway._body_value_matches(
        "Lab Test Request Number: DL-2026-05-011",
        "DL-2026-05-011",
    )


def test_date_field_readback_accepts_word_date_control_display_format() -> None:
    assert gateway._field_value_matches("received_date", "6/20/2026", "20 Jun 2026")
    assert gateway._field_value_matches(
        "estimated_completion_date",
        "6/20/2026",
        "2026-06-20",
    )
    assert not gateway._field_value_matches("sample_condition", "6/20/2026", "20 Jun 2026")


def test_header_value_readback_requires_extracted_exact_value() -> None:
    assert gateway._header_value_matches("DL-2026-05-011", "DL-2026-05-011")
    assert not gateway._header_value_matches(
        "Lab Test Request Number: DL-2026-05-011 Page",
        "DL-2026-05-011",
    )


def test_header_ltr_replaces_existing_ltr_paragraph() -> None:
    cell = _FakeHeaderCell(
        ["Lab Test Request Number:", "DL-OLD", "Page 1 / 2"],
    )

    gateway._replace_header_ltr_value(cell, "DL-2026-05-011")

    assert cell.paragraph_texts() == [
        "Lab Test Request Number:",
        "",
        "DL-2026-05-011",
        "Page 1 / 2",
    ]
    assert gateway._header_ltr_visible_value(cell) == "DL-2026-05-011"


def test_header_ltr_fills_blank_value_paragraph() -> None:
    cell = _FakeHeaderCell(["Lab Test Request Number:", "", "Page 1 / 2"])

    gateway._replace_header_ltr_value(cell, "DL-2026-05-011")

    assert cell.paragraph_texts() == [
        "Lab Test Request Number:",
        "",
        "DL-2026-05-011",
        "Page 1 / 2",
    ]


def test_header_ltr_collapses_blank_then_existing_ltr_to_value_paragraph() -> None:
    cell = _FakeHeaderCell(["Lab Test Request Number:", "", "DL-OLD", "Page 1 / 2"])

    gateway._replace_header_ltr_value(cell, "DL-2026-05-011")

    assert cell.paragraph_texts() == [
        "Lab Test Request Number:",
        "",
        "DL-2026-05-011",
        "Page 1 / 2",
    ]
    assert gateway._header_ltr_visible_value(cell) == "DL-2026-05-011"


def test_header_ltr_removes_blank_paragraphs_after_page() -> None:
    cell = _FakeHeaderCell(
        ["Lab Test Request Number:", "DL-OLD", "Page 1 / 2", "", ""],
    )

    gateway._replace_header_ltr_value(cell, "DL-2026-05-011")

    assert cell.paragraph_texts() == [
        "Lab Test Request Number:",
        "",
        "DL-2026-05-011",
        "Page 1 / 2",
    ]


def test_header_table_ltr_normalizes_when_value_is_already_current() -> None:
    cell = _FakeHeaderCell(
        ["Lab Test Request Number:", "DL-2026-05-011", "", "Page 1 / 2", ""],
    )
    table = _FakeHeaderTable(cell)

    result = gateway._write_header_table_ltr(
        table,
        "DL-2026-05-011",
        "header[1:1].table[1]",
    )

    assert result is not None
    assert result.old_value == "DL-2026-05-011"
    assert result.new_value == "DL-2026-05-011"
    assert cell.paragraph_texts() == [
        "Lab Test Request Number:",
        "",
        "DL-2026-05-011",
        "Page 1 / 2",
    ]


def test_header_ltr_inserts_missing_value_before_page() -> None:
    cell = _FakeHeaderCell(["Lab Test Request Number:", "Page 1 / 2"])

    gateway._replace_header_ltr_value(cell, "DL-2026-05-011")

    assert cell.paragraph_texts() == [
        "Lab Test Request Number:",
        "",
        "DL-2026-05-011",
        "Page 1 / 2",
    ]


def test_header_ltr_blocks_without_page_paragraph() -> None:
    cell = _FakeHeaderCell(["Lab Test Request Number:", "DL-OLD"])

    try:
        gateway._replace_header_ltr_value(cell, "DL-2026-05-011")
    except ValueError as exc:
        assert "safe replacement point" in str(exc)
    else:
        raise AssertionError("Expected unsafe header blocker.")


def test_header_ltr_blocks_ambiguous_intermediate_paragraphs() -> None:
    cell = _FakeHeaderCell(
        ["Lab Test Request Number:", "DL-OLD", "extra text", "Page 1 / 2"],
    )

    try:
        gateway._replace_header_ltr_value(cell, "DL-2026-05-011")
    except ValueError as exc:
        assert "ambiguous" in str(exc)
    else:
        raise AssertionError("Expected ambiguous header blocker.")


def test_header_ltr_xml_normalization_forces_fixed_layout(tmp_path) -> None:
    path = tmp_path / "request.docx"
    header_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:tbl><w:tr><w:tc>"
        "<w:p><w:r><w:t>Lab Test Request Number:</w:t></w:r></w:p>"
        "<w:p/>"
        "<w:p><w:r><w:t>DL-OLD</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>Page 1 / 2</w:t></w:r></w:p>"
        "<w:p/>"
        "</w:tc></w:tr></w:tbl>"
        "</w:hdr>"
    )
    with ZipFile(path, "w") as package:
        package.writestr("word/header1.xml", header_xml)
        package.writestr("word/document.xml", "<w:document xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\"/>")

    assert normalize_header_ltr_layout(path, "DL-2026-05-011")

    with ZipFile(path) as package:
        content = package.read("word/header1.xml").decode("utf-8")

    import xml.etree.ElementTree as ET
    ET.fromstring(content)
    assert content.count("<w:p") == 4
    assert "Lab Test Request Number:" in content
    assert "DL-2026-05-011" in content
    assert "DL-OLD" not in content


def test_header_ltr_xml_normalization_preserves_word_namespace_prefixes(tmp_path) -> None:
    path = tmp_path / "request.docx"
    header_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:hdr xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
        'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
        'xmlns:wp14="http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing" '
        'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'mc:Ignorable="w14 w15 w16se w16cid w16 w16cex w16sdtdh w16sdtfl w16du wp14">'
        '<w:tbl><w:tr><w:tc>'
        "<w:p><w:r><w:t>Lab Test Request Number:</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>DL-OLD</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>Page 1 / 2</w:t></w:r></w:p>"
        "</w:tc></w:tr></w:tbl>"
        "</w:hdr>"
    )
    with ZipFile(path, "w") as package:
        package.writestr("word/header1.xml", header_xml)
        package.writestr("word/document.xml", "<w:document xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\"/>")

    assert normalize_header_ltr_layout(path, "DL-2026-05-011")

    with ZipFile(path) as package:
        content = package.read("word/header1.xml").decode("utf-8")

    import xml.etree.ElementTree as ET
    ET.fromstring(content)
    assert 'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"' in content
    assert 'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml"' in content
    assert 'xmlns:wp14="http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing"' in content
    assert 'mc:Ignorable="w14 w15 w16se w16cid w16 w16cex w16sdtdh w16sdtfl w16du wp14"' in content
    for prefix in ("w15", "w16se", "w16cid", "w16", "w16cex", "w16sdtdh", "w16sdtfl", "w16du"):
        assert f"xmlns:{prefix}=" in content
    assert "xmlns:ns" not in content


def test_header_ltr_xml_normalization_repairs_auto_namespace_prefixes(tmp_path) -> None:
    path = tmp_path / "request.docx"
    header_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:hdr xmlns:ns1="http://schemas.openxmlformats.org/markup-compatibility/2006" '
        'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'ns1:Ignorable="w14 wp14">'
        '<w:tbl><w:tr><w:tc>'
        "<w:p><w:r><w:t>Lab Test Request Number:</w:t></w:r></w:p>"
        "<w:p/>"
        "<w:p><w:r><w:t>DL-2026-05-011</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>Page 1 / 2</w:t></w:r></w:p>"
        "</w:tc></w:tr></w:tbl>"
        "</w:hdr>"
    )
    with ZipFile(path, "w") as package:
        package.writestr("word/header1.xml", header_xml)
        package.writestr("word/document.xml", "<w:document xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\"/>")

    assert normalize_header_ltr_layout(path, "DL-2026-05-011")

    with ZipFile(path) as package:
        content = package.read("word/header1.xml").decode("utf-8")

    import xml.etree.ElementTree as ET
    ET.fromstring(content)
    assert 'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"' in content
    assert 'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml"' in content
    assert 'xmlns:wp14="http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing"' in content
    assert 'mc:Ignorable="w14 wp14"' in content
    assert "xmlns:ns" not in content


def test_label_matching_is_exact_after_normalization() -> None:
    aliases = ("requested testing", "tests to be performed")

    assert gateway.label_matches_aliases("Tests to be Performed:", aliases)
    assert not gateway.label_matches_aliases(
        "Requested Testing Completion Date",
        aliases,
    )


def test_business_unit_location_fallback_is_limited_to_known_six_column_shape() -> None:
    table = _FakeTable(
        [
            ["Business Unit:", "Mobility", "", "Project #:", "DL-1", "Dongguan"],
        ],
    )

    result = gateway._find_location_in_business_unit_table(table, table_index=2)

    assert result is not None
    cell, label, address = result
    assert label == "Business Unit row site"
    assert address == "table[2].cell[1,6]"
    assert gateway._com_clean(cell.Range.Text) == "Dongguan"


def test_business_unit_location_fallback_rejects_unknown_table_shape() -> None:
    table = _FakeTable([["Business Unit:", "Mobility", "Dongguan"]])

    assert gateway._find_location_in_business_unit_table(table, table_index=1) is None


class _FakeCount:
    def __init__(self, count: int) -> None:
        self.Count = count


class _FakeRange:
    def __init__(self, text: str, owner=None) -> None:
        self.Text = f"{text}\r\x07"
        self._owner = owner

    def Delete(self) -> None:
        if self._owner is not None:
            self._owner.delete()

    def InsertBefore(self, text: str) -> None:
        if self._owner is None:
            return
        parts = text.rstrip("\r").split("\r")
        for part in parts:
            self._owner.collection.insert_before(self._owner, part)


class _FakeCell:
    def __init__(self, text: str) -> None:
        self.Range = _FakeRange(text)


class _FakeTable:
    def __init__(self, rows: list[list[str]]) -> None:
        self._rows = rows
        self.Rows = _FakeCount(len(rows))
        self.Columns = _FakeCount(max((len(row) for row in rows), default=0))

    def Cell(self, row: int, column: int) -> _FakeCell:
        return _FakeCell(self._rows[row - 1][column - 1])


class _FakeParagraph:
    def __init__(self, collection: "_FakeParagraphCollection", text: str) -> None:
        self.collection = collection
        self.Range = _FakeRange(text, self)

    def delete(self) -> None:
        self.collection.delete(self)


class _FakeParagraphCollection:
    def __init__(self, texts: list[str]) -> None:
        self._items = [_FakeParagraph(self, text) for text in texts]

    @property
    def Count(self) -> int:
        return len(self._items)

    def Item(self, index: int) -> _FakeParagraph:
        return self._items[index - 1]

    def delete(self, paragraph: _FakeParagraph) -> None:
        self._items.remove(paragraph)

    def insert_before(self, paragraph: _FakeParagraph, text: str) -> None:
        index = self._items.index(paragraph)
        self._items.insert(index, _FakeParagraph(self, text))

    def texts(self) -> list[str]:
        return [gateway._com_clean(item.Range.Text) for item in self._items]


class _FakeHeaderRange:
    def __init__(self, texts: list[str]) -> None:
        self.Paragraphs = _FakeParagraphCollection(texts)

    @property
    def Text(self) -> str:
        return "\r".join(self.Paragraphs.texts())


class _FakeHeaderCell:
    def __init__(self, texts: list[str]) -> None:
        self.Range = _FakeHeaderRange(texts)

    def paragraph_texts(self) -> list[str]:
        return self.Range.Paragraphs.texts()


class _FakeHeaderTable:
    def __init__(self, header_cell: _FakeHeaderCell) -> None:
        self._header_cell = header_cell
        self.Rows = _FakeCount(1)
        self.Columns = _FakeCount(3)

    def Cell(self, row: int, column: int):
        if row == 1 and column == 3:
            return self._header_cell
        return _FakeCell("")


class _FakePath:
    def __fspath__(self) -> str:
        return "request.docx"


class _FakeDocumentCollection:
    def __init__(self) -> None:
        self.Count = 0
        self.opened: list[_FakeWordDocument] = []

    def Open(self, path: str, *args, **kwargs):
        document = _FakeWordDocument(path)
        self.opened.append(document)
        return document


class _FakeWordDocument:
    def __init__(self, path: str) -> None:
        self.path = path
        self.FullName = path
        self.ReadOnly = False
        self.Tables = _FakeCount(0)
        self.closed = False
        self.saved = False

    def Close(self, *, SaveChanges: bool) -> None:
        self.closed = True

    def Save(self) -> None:
        self.saved = True


class _FakeWordApplication:
    def __init__(self) -> None:
        self.Documents = _FakeDocumentCollection()
        self.Visible = True
        self.DisplayAlerts = 1
        self.quit_called = False

    def Quit(self) -> None:
        self.quit_called = True


def test_word_save_failure_survives_later_close_failure(application_form_com, tmp_path):
    document, session, target = application_form_com
    target("lab", _FakeCell("Previous lab"))

    def fail_save():
        raise RuntimeError("failed Save")

    def fail_close(*args, **options):
        raise LookupError("failed Close")

    document.Save = fail_save
    session.close_document = fail_close
    with pytest.raises(RuntimeError, match="failed Save"):
        gateway.write_application_form_fields_with_com(
            tmp_path / "form.docx", {"lab": "Confirmed"}, word_session=session, sample_rows=(),
        )


def test_header_rewrite_must_not_undo_word_body(application_form_com, monkeypatch, tmp_path):
    from backend.infrastructure.office.models import WordSection2FieldChange
    document, session, target = application_form_com
    target("lab", _FakeCell("Previous lab"))
    working = tmp_path / "form.docx"

    def body(text):
        with ZipFile(working, "w") as package:
            package.writestr("word/document.xml", text)

    body(b"original")
    document.Save = lambda: body(b"confirmed")
    monkeypatch.setattr(gateway, "normalize_header_ltr_layout", lambda *args: body(b"original"))
    monkeypatch.setattr(gateway, "_write_header_ltr_with_com", lambda *args:
                        WordSection2FieldChange("ltr_number", "LTR", "", "DL-001", "header"))
    with pytest.raises(ValueError, match="body"):
        gateway.write_application_form_fields_with_com(
            working, {"ltr_number": "DL-001", "lab": "Confirmed"}, word_session=session, sample_rows=(),
        )


def test_cancelled_diagnostic_cannot_save_an_edit(application_form_com, tmp_path):
    from concurrent.futures import CancelledError
    from threading import Event
    document, session, target = application_form_com
    target("lab", _FakeCell("old"))
    cancel = Event()
    cancel.set()
    with trace_scope(diagnostic_run_id="run-cancel", cancel=cancel), pytest.raises(CancelledError):
        gateway.write_application_form_fields_with_com(
            tmp_path / "form.docx", {"lab": "Changed"}, word_session=session, sample_rows=(),
        )
    assert document.closed and not document.saved
