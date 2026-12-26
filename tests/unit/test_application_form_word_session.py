from __future__ import annotations

from pathlib import Path
import pytest

from backend.infrastructure.office.application_form_word_session import (
    ApplicationFormWordSession,
)


@pytest.fixture(autouse=True)
def working_documents(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for name in ("first.docx", "second.docx", "request.docx"):
        (tmp_path / name).touch()


def test_session_closes_open_documents_and_quits_owned_word_on_exit() -> None:
    word = _FakeWordApplication()
    calls: list[str] = []

    with ApplicationFormWordSession(
        dispatch_factory=lambda: word,
        co_initialize=lambda: calls.append("coinitialize"),
        co_uninitialize=lambda: calls.append("couninitialize"),
    ) as session:
        first = session.open_document(Path("first.docx"))
        second = session.open_document(Path("second.docx"))

    from backend.shared.office_document_password import OFFICE_DOCUMENT_PASSWORD
    assert len(word.Documents.open_calls) == 2
    for options in word.Documents.open_calls:
        assert options["PasswordDocument"] == options["WritePasswordDocument"] == OFFICE_DOCUMENT_PASSWORD
        assert not options["ReadOnly"] and not options["AddToRecentFiles"]
        assert options["ConfirmConversions"] is False and options["Revert"] is False
    assert first.closed
    assert second.closed
    assert word.quit_called
    assert calls == ["coinitialize", "couninitialize"]


def test_session_closes_documents_and_quits_owned_word_on_exception() -> None:
    word = _FakeWordApplication()

    try:
        with ApplicationFormWordSession(dispatch_factory=lambda: word) as session:
            document = session.open_document(Path("request.docx"))
            raise RuntimeError("boom")
    except RuntimeError:
        pass
    else:
        raise AssertionError("Expected caller exception.")

    assert document.closed
    assert word.quit_called


def test_session_rejects_null_word_open_and_still_quits():
    word = _FakeWordApplication()
    word.Documents.Open = lambda *args, **kwargs: None
    with pytest.raises(ValueError, match='Word could not open Application Form'):
        with ApplicationFormWordSession(dispatch_factory=lambda: word) as session:
            session.open_document(Path('request.docx'))
    assert word.quit_called


def test_session_close_document_is_idempotent() -> None:
    word = _FakeWordApplication()

    with ApplicationFormWordSession(dispatch_factory=lambda: word) as session:
        document = session.open_document(Path("request.docx"))
        session.close_document(document, save=False)
        session.close_document(document, save=False)

    assert document.close_count == 1
    assert word.quit_called


def test_session_quits_owned_word_when_document_close_fails_on_exit() -> None:
    word = _FakeWordApplication(fail_close=True)

    try:
        with ApplicationFormWordSession(dispatch_factory=lambda: word) as session:
            session.open_document(Path("request.docx"))
    except RuntimeError as exc:
        assert "close failed" in str(exc)
    else:
        raise AssertionError("Expected close failure.")

    assert word.quit_called


def test_session_keeps_document_tracked_when_close_fails() -> None:
    word = _FakeWordApplication(fail_close=True)

    with ApplicationFormWordSession(dispatch_factory=lambda: word) as session:
        document = session.open_document(Path("request.docx"))
        try:
            session.close_document(document, save=False)
        except RuntimeError as exc:
            assert "close failed" in str(exc)
        else:
            raise AssertionError("Expected close failure.")

        document.fail_close = False
        session.close_document(document, save=False)

    assert document.close_count == 1
    assert word.quit_called


class _FakeDocuments:
    def __init__(self, *, fail_close: bool = False) -> None:
        self.Count = 0
        self.opened: list[_FakeDocument] = []
        self.open_calls: list[dict[str, object]] = []
        self.fail_close = fail_close

    def Open(self, path: str, *args, **kwargs):
        positions = ("ConfirmConversions", "ReadOnly", "AddToRecentFiles", "PasswordDocument",
                     "PasswordTemplate", "Revert", "WritePasswordDocument")
        self.open_calls.append({**dict(zip(positions, args)), **kwargs})
        document = _FakeDocument(path, fail_close=self.fail_close)
        self.opened.append(document)
        return document


class _FakeDocument:
    def __init__(self, path: str, *, fail_close: bool = False) -> None:
        self.path = path
        self.FullName = path
        self.ReadOnly = False
        self.closed = False
        self.close_count = 0
        self.fail_close = fail_close

    def Close(self, *, SaveChanges: bool) -> None:
        if self.fail_close:
            raise RuntimeError("close failed")
        self.closed = True
        self.close_count += 1


class _FakeWordApplication:
    def __init__(self, *, fail_close: bool = False) -> None:
        self.Documents = _FakeDocuments(fail_close=fail_close)
        self.Visible = True
        self.DisplayAlerts = 1
        self.quit_called = False

    def Quit(self) -> None:
        self.quit_called = True


@pytest.mark.parametrize(("protection", "enforcement", "needs_password"), [
    (None, None, False), ("writeProtection", None, True), ("documentProtection", None, True),
    ("documentProtection", "1", True), ("documentProtection", "unknown", True),
    ("documentProtection", "0", False), ("documentProtection", "off", False),
    ("documentProtection", "false", False),
])
def test_open_uses_passwords_only_when_the_package_may_need_them(tmp_path, protection, enforcement, needs_password):
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    path = tmp_path / "request.docx"
    doc = Document()
    if protection:
        setting = OxmlElement(f"w:{protection}")
        if enforcement is not None:
            setting.set(qn("w:edit"), "forms")
            setting.set(qn("w:enforcement"), enforcement)
        doc.settings.element.append(setting)
    doc.save(path)
    word = _FakeWordApplication()
    with ApplicationFormWordSession(dispatch_factory=lambda: word) as session:
        session.open_document(path)
    options, = word.Documents.open_calls
    assert ("PasswordDocument" in options) == needs_password
    assert ("WritePasswordDocument" in options) == needs_password
    assert options["ReadOnly"] is False and options["AddToRecentFiles"] is False


@pytest.mark.parametrize("condition", ["readonly", "wrong_file", "unknown", "unknown_mode"])
def test_open_cannot_return_an_unverified_working_document(tmp_path, condition):
    path = tmp_path / "request.docx"
    path.touch()
    word = _FakeWordApplication()
    doc = _FakeDocument(str(path))
    if condition == "readonly":
        doc.ReadOnly = True
    elif condition == "wrong_file":
        doc.FullName = str(tmp_path / "other.docx")
    elif condition == "unknown":
        del doc.FullName
    else:
        doc.ReadOnly = None
    unidentified = condition in {"wrong_file", "unknown"}

    def open_document(*args):
        if unidentified:
            word.Documents.Count = 1
        return doc

    word.Documents.Open = open_document
    with pytest.raises(ValueError, match="read-only|different|confirm"):
        with ApplicationFormWordSession(dispatch_factory=lambda: word) as session:
            session.open_document(path)
    assert doc.closed == (not unidentified)
    assert word.quit_called == (not unidentified)


def test_session_preserves_open_exception_on_com_cleanup_failure():
    word = _FakeWordApplication()

    def failing_cleanup():
        raise LookupError("uninitialize failed")

    with pytest.raises(RuntimeError, match="first failure"):
        with ApplicationFormWordSession(dispatch_factory=lambda: word, co_initialize=lambda: None,
                                        co_uninitialize=failing_cleanup):
            raise RuntimeError("first failure")
    assert word.quit_called


def test_owned_quit_samples_the_actual_file_when_close_or_quit_fails(tmp_path):
    from hashlib import sha256
    from backend.shared.office_trace import trace_scope
    path = tmp_path / "request.docx"
    events = []
    word = _FakeWordApplication(fail_close=True)

    def quit_with_late_write():
        path.write_bytes(b"changed on quit")
        raise RuntimeError("quit failed")

    word.Quit = quit_with_late_write
    with trace_scope(observer=events.append, operation_id="op-1", attempt_id="try-1"):
        with pytest.raises(RuntimeError, match="close failed"):
            with ApplicationFormWordSession(dispatch_factory=lambda: word) as session:
                session.open_document(path)
    assert [row["phase"] for row in events if row.get("status") == "failed"] == ["close", "quit"]
    after, = [row for row in events if row["phase"] == "after_quit"]
    assert after["artifact"]["sha256"] == sha256(b"changed on quit").hexdigest()
    assert after["attempt_id"] == "try-1" and after["operation_id"] == "op-1"
    assert len({row["word_session_id"] for row in events}) == 1


def test_legacy_diagnostic_does_not_change_the_next_normal_write(tmp_path):
    from docx import Document
    from backend.shared.office_trace import trace_scope
    path = tmp_path / "request.docx"
    Document().save(path)
    word = _FakeWordApplication()
    with trace_scope(diagnostic_run_id="run-1", open_password_mode="legacy"):
        with ApplicationFormWordSession(dispatch_factory=lambda: word) as session:
            session.open_document(path)
    assert word.AutomationSecurity == 3
    with ApplicationFormWordSession(dispatch_factory=lambda: word) as session:
        session.open_document(path)
    legacy, normal = word.Documents.open_calls
    assert "PasswordDocument" in legacy and "WritePasswordDocument" in legacy
    assert "ConfirmConversions" not in legacy and normal["ConfirmConversions"] is False
    assert "PasswordDocument" not in normal and "WritePasswordDocument" not in normal


@pytest.mark.parametrize("legacy", [False, True])
def test_reopen_explicitly_passes_the_preceding_optional_word_argument(tmp_path, legacy):
    from docx import Document
    from backend.shared.office_trace import trace_scope
    path = tmp_path / "request.docx"
    Document().save(path)
    word = _FakeWordApplication()
    original = word.Documents.Open

    def open_like_word(path, *args, **options):
        doc = original(path, *args, **options)
        # Local Word accepted the call but ignored ReadOnly after a missing optional argument.
        received = word.Documents.open_calls[-1]
        doc.ReadOnly = received["ReadOnly"] and received.get("ConfirmConversions") is False
        return doc

    word.Documents.Open = open_like_word
    with trace_scope(diagnostic_run_id="run-1", open_password_mode="legacy" if legacy else "auto"):
        with ApplicationFormWordSession(dispatch_factory=lambda: word) as session:
            doc = session.open_document(path, read_only=True)
            assert doc.ReadOnly and not doc.closed
    assert doc.closed


def test_occupied_word_is_not_hidden_or_quit():
    word = _FakeWordApplication()
    word.Documents.Count = 1
    with pytest.raises(ValueError, match="existing"):
        with ApplicationFormWordSession(dispatch_factory=lambda: word):
            pytest.fail("An occupied instance was accepted")
    assert word.Visible and not word.quit_called


def test_unexpected_document_stops_quit_without_touching_it():
    word = _FakeWordApplication()
    word.Documents.Count = 0
    with pytest.raises(ValueError, match="untracked"):
        with ApplicationFormWordSession(dispatch_factory=lambda: word):
            word.Documents.Count = 1
    assert not word.quit_called


def test_cleanup_error_preserves_and_disqualifies_a_field_replay():
    from backend.infrastructure.office.models import WordApplicationFormIssue, WordApplicationFormReplayRequired
    word = _FakeWordApplication(fail_close=True)
    first = WordApplicationFormReplayRequired(WordApplicationFormIssue("lab", "not verified"))
    with pytest.raises(WordApplicationFormReplayRequired) as failure:
        with ApplicationFormWordSession(dispatch_factory=lambda: word) as session:
            session.open_document(Path("request.docx"))
            raise first
    assert failure.value is first and failure.value.cleanup_failed


@pytest.mark.parametrize("when", ["before", "after"])
def test_session_rejects_missing_file_identity_before_tracking_document(tmp_path, monkeypatch, when):
    import os
    path = tmp_path / "request.docx"
    real_stat = Path.stat

    def unidentified(candidate, *args, **kwargs):
        info = real_stat(candidate, *args, **kwargs)
        if candidate == path and (when == "before" or word.Documents.Count):
            return os.stat_result((info.st_mode, 0, *info[2:]))
        return info

    word = _FakeWordApplication()
    doc = _FakeDocument(str(path))

    def open_document(*args):
        word.Documents.Count = 1
        return doc

    monkeypatch.setattr(Path, "stat", unidentified)
    word.Documents.Open = open_document
    with pytest.raises(ValueError, match="identity"):
        with ApplicationFormWordSession(dispatch_factory=lambda: word) as session:
            session.open_document(path)
    assert not doc.closed
    assert word.quit_called == (when == "before")
