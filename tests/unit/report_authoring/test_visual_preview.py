from io import BytesIO
from pathlib import Path
import time
from threading import Event, enumerate as threads
from types import SimpleNamespace
import sys

import pytest

from backend.infrastructure.office.report_authoring.visual_preview import WordReportPreview


def test_word_preview_is_immutable_version_bound_and_reports_all_pages(tmp_path):
    from reportlab.pdfgen import canvas
    payload = BytesIO()
    document = canvas.Canvas(payload)
    document.drawString(30, 700, 'Figure 1 New caption')
    document.showPage()
    document.drawString(30, 700, 'End of Report')
    document.save()
    def export(source, target, **kwargs):
        assert source.read_bytes() == b'isolated input'
        assert source.parent == target.parent
        target.write_bytes(payload.getvalue())
    preview = WordReportPreview(exporter=export).render(b'isolated input', review={'regions': [], 'numbering': {}})
    assert preview['page_count'] == 2
    assert len(preview['pages']) == 2
    assert preview['content'] == payload.getvalue()
    assert preview['affected_pages'] == [1, 2]


def test_hung_word_reports_timeout_without_waiting_indefinitely():
    release, completed = Event(), Event()
    def hung(*args, **kwargs):
        try:
            release.wait(2)
        finally:
            completed.set()
    started = time.monotonic()
    try:
        with pytest.raises(ValueError, match='timed out'):
            WordReportPreview(exporter=hung, timeout_seconds=.01).render(b'copy', review={})
        assert time.monotonic() - started < .15
    finally:
        release.set()
        assert completed.wait(2)
        for worker in threads():
            if worker.name == 'connlab-word-preview':
                worker.join(2)
                assert not worker.is_alive()


def test_timeout_terminates_only_captured_owned_process_handle(monkeypatch):
    release, acquired = Event(), Event()
    actions = []
    handle = SimpleNamespace(Close=lambda: actions.append('close-owned'))
    def open_process(access, inherit, pid):
        assert pid == 999
        return handle
    monkeypatch.setitem(sys.modules, 'win32api', SimpleNamespace(OpenProcess=open_process,
        TerminateProcess=lambda candidate, code: actions.append(('terminate', candidate is handle))))
    monkeypatch.setitem(sys.modules, 'win32event', SimpleNamespace(WaitForSingleObject=lambda *_: 258))
    def export(*args, on_owned_word):
        on_owned_word(999); acquired.set(); release.wait(2)
    try:
        with pytest.raises(ValueError, match='timed out'):
            WordReportPreview(exporter=export, timeout_seconds=.1).render(b'isolated', review={})
        assert acquired.is_set()
        assert actions == [('terminate', True), 'close-owned']
    finally:
        release.set()
        for worker in threads():
            if worker.name == 'connlab-word-preview':
                worker.join(2)
                assert not worker.is_alive()


def test_already_cancelled_preview_does_not_open_word():
    cancel = Event()
    cancel.set()
    opened = []
    with pytest.raises(ValueError, match='cancelled'):
        WordReportPreview(lambda *args, **kwargs: opened.append(args)).render(
            b'copy', review={}, cancel=cancel)
    assert not opened


@pytest.mark.parametrize('revoked', [False, True])
def test_cancel_during_export_never_terminates_a_revoked_handle(monkeypatch, revoked):
    cancel, release = Event(), Event()
    actions, paths = [], []
    handle = SimpleNamespace(Close=lambda: actions.append('close'))

    def terminate(candidate, code):
        assert candidate is handle
        actions.append('terminate')
        release.set()

    monkeypatch.setitem(sys.modules, 'win32api', SimpleNamespace(
        OpenProcess=lambda *_: handle, TerminateProcess=terminate))
    monkeypatch.setitem(sys.modules, 'win32event', SimpleNamespace(WaitForSingleObject=lambda *_: 258))

    def export(source, target, on_owned_word):
        paths.append(source.parent)
        on_owned_word(999)
        if revoked:
            on_owned_word(None)
        cancel.set()
        release.wait(3)

    try:
        with pytest.raises(ValueError, match='cancelled'):
            WordReportPreview(export, timeout_seconds=1).render(b'private', review={}, cancel=cancel)
        assert actions == (['close'] if revoked else ['terminate', 'close'])
        if revoked:
            with pytest.raises(ValueError, match='busy'):
                WordReportPreview(export).render(b'other', review={})
    finally:
        release.set()
        for worker in threads():
            if worker.name == 'connlab-word-preview':
                worker.join(2)
                assert not worker.is_alive()
    assert paths and all(not p.exists() for p in paths)
    assert actions.count('close') == 1


def test_failed_export_removes_partial_files_and_permits_retry():
    from reportlab.pdfgen import canvas
    paths = []

    def export(source, target, **kwargs):
        paths.append(source.parent)
        if len(paths) == 1:
            target.write_bytes(b'partial output')
            raise OSError('PDF export failed')
        document = canvas.Canvas(str(target))
        document.drawString(30, 700, 'Recovered')
        document.save()

    renderer = WordReportPreview(exporter=export)
    with pytest.raises(ValueError, match='PDF export failed'):
        renderer.render(b'private', review={})
    assert not paths[0].exists()
    assert renderer.render(b'private', review={})['page_count'] == 1
    assert len(set(paths)) == 2 and not paths[1].exists()


def test_mismatched_word_window_is_not_closed(monkeypatch, tmp_path):
    from backend.infrastructure.office.word_document_gateway import WordDocumentGateway
    from backend.infrastructure.office.office_lifecycle import OfficeAutomationUnavailable

    calls = []
    def document(hwnd):
        return SimpleNamespace(Windows=SimpleNamespace(Item=lambda _: SimpleNamespace(Hwnd=hwnd)),
                               ReadOnly=True, Close=lambda **kwargs: calls.append(('close', hwnd)))
    documents = SimpleNamespace(Count=0, Add=lambda **kw: document(999), Open=lambda *args: document(100))
    word = SimpleNamespace(Documents=documents, Quit=lambda: calls.append(('quit',)),
                           Options=SimpleNamespace(UpdateLinksAtOpen=True, UpdateLinksAtPrint=True, UpdateFieldsAtPrint=True))
    server = SimpleNamespace(ProcessId=999, ExecutablePath='WINWORD.EXE', CommandLine='/Automation -Embedding')
    client = SimpleNamespace(DispatchEx=lambda _: word, GetObject=lambda _: SimpleNamespace(ExecQuery=lambda _: [server]))
    monkeypatch.setitem(sys.modules, 'pythoncom', SimpleNamespace(CoInitialize=lambda: None, CoUninitialize=lambda: None))
    monkeypatch.setitem(sys.modules, 'win32com', SimpleNamespace(client=client))
    monkeypatch.setitem(sys.modules, 'win32com.client', client)
    monkeypatch.setitem(sys.modules, 'win32process', SimpleNamespace(
        EnumProcesses=lambda: [100], GetWindowThreadProcessId=lambda hwnd: (1, hwnd)))
    source = tmp_path / 'private.docx'
    source.write_bytes(b'private')
    with pytest.raises(OfficeAutomationUnavailable, match='read-only report window'):
        WordDocumentGateway().export_preview_pdf(source, tmp_path / 'preview.pdf', on_owned_word=calls.append)
    assert calls == [999, ('close', 999), None]


def test_cancel_before_ownership_prevents_late_document_open(monkeypatch):
    cancel = Event()
    actions = []
    handle = SimpleNamespace(Close=lambda: actions.append('close'))
    monkeypatch.setitem(sys.modules, 'win32api', SimpleNamespace(OpenProcess=lambda *_: handle))

    def export(source, target, on_owned_word):
        cancel.set()
        on_owned_word(999)
        actions.append('open')

    with pytest.raises(ValueError, match='cancelled'):
        WordReportPreview(export).render(b'private', review={}, cancel=cancel)
    for worker in threads():
        if worker.name == 'connlab-word-preview':
            worker.join(2)
            assert not worker.is_alive()
    assert actions == ['close']
