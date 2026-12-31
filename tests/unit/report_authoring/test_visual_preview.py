from io import BytesIO
from pathlib import Path
import time
from threading import Event, enumerate as threads
from types import SimpleNamespace
import sys
from weakref import finalize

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


@pytest.mark.parametrize('probe_mismatch', [True, False])
def test_mismatched_word_window_is_not_closed(monkeypatch, tmp_path, probe_mismatch):
    from backend.infrastructure.office.word_document_gateway import WordDocumentGateway
    from backend.infrastructure.office.office_lifecycle import OfficeAutomationUnavailable

    class WindowDocument(SimpleNamespace):
        pass

    calls = []
    def document(hwnd):
        proxy = WindowDocument(Windows=SimpleNamespace(Item=lambda _: SimpleNamespace(Hwnd=hwnd)),
                               ReadOnly=True, Close=lambda **kwargs: calls.append(('close', hwnd)))
        finalize(proxy, calls.append, ('released', hwnd))
        return proxy
    documents = SimpleNamespace(Count=0, Add=lambda **kw: document(100 if probe_mismatch else 999),
                                Open=lambda *args: document(100))
    word = SimpleNamespace(Documents=documents, Quit=lambda: calls.append(('quit',)),
                           Options=SimpleNamespace(UpdateLinksAtOpen=True, UpdateLinksAtPrint=True, UpdateFieldsAtPrint=True))
    server = SimpleNamespace(ProcessId=999, ExecutablePath='WINWORD.EXE', CommandLine='/Automation -Embedding')
    client = SimpleNamespace(DispatchEx=lambda _: word, GetObject=lambda _: SimpleNamespace(ExecQuery=lambda _: [server]))
    monkeypatch.setitem(sys.modules, 'pythoncom', SimpleNamespace(
        CoInitialize=lambda: None, CoUninitialize=lambda: calls.append('uninit')))
    monkeypatch.setitem(sys.modules, 'win32com', SimpleNamespace(client=client))
    monkeypatch.setitem(sys.modules, 'win32com.client', client)
    monkeypatch.setitem(sys.modules, 'win32process', SimpleNamespace(
        EnumProcesses=lambda: [100], GetWindowThreadProcessId=lambda hwnd: (1, hwnd)))
    source = tmp_path / 'private.docx'
    source.write_bytes(b'private')
    message = 'private Word window' if probe_mismatch else 'read-only report window'
    with pytest.raises(OfficeAutomationUnavailable, match=message):
        WordDocumentGateway().export_preview_pdf(source, tmp_path / 'preview.pdf', on_owned_word=calls.append)
    expected = [] if probe_mismatch else [999, ('close', 999), ('released', 999), None]
    assert calls == [*expected, ('released', 100), 'uninit']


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


@pytest.fixture
def word_server(monkeypatch):
    """Script a private COM process, retaining the actual exporter and PDF reader."""
    from backend.infrastructure.office import office_output_artifact
    from reportlab.pdfgen import canvas
    monkeypatch.setattr(office_output_artifact, '_OUTPUT_WAIT_SECONDS', 0)
    calls = []
    state = SimpleNamespace(output=None, failure=None, cleanup_error=False, calls=calls,
                            available_at='export', pid=901, output_kind='valid', foreign=False)

    def call(name):
        calls.append(name)
        if name == state.failure:
            raise RuntimeError(f'first failure at {name}')
        if state.cleanup_error and name in ('close', 'quit', 'handle_close'):
            raise RuntimeError(f'secondary {name} error')
        if name == state.available_at and state.output:
            if state.output_kind == 'valid':
                document = canvas.Canvas(str(state.output))
                document.drawString(30, 700, 'Fresh export')
                document.save()
            else:
                state.output.write_bytes(dict(empty=b'', corrupt=b'bad', invalid=b'%PDF-invalid')[state.output_kind])

    class DocumentProxy(SimpleNamespace):
        def Repaginate(self):
            call('repaginate')

        def ExportAsFixedFormat(self, path, *_):
            state.output = Path(path)
            call('export')
            if state.foreign:
                documents.Count = 1

        def Close(self, **_):
            call('close')

    def opened(source, *_):
        call('open')
        document = DocumentProxy(Windows=windows, FullName=source, ReadOnly=True)
        finalize(document, calls.append, 'release_document')
        return document

    def identify(*_):
        call('wmi')
        return [SimpleNamespace(ProcessId=state.pid, ExecutablePath='WINWORD.EXE',
                                CommandLine='/Automation -Embedding')]

    windows = SimpleNamespace(Item=lambda _: SimpleNamespace(Hwnd=state.pid))
    probe = SimpleNamespace(Windows=windows, Close=lambda **_: call('probe_close'))
    documents = SimpleNamespace(Count=0, Add=lambda **_: probe, Open=opened)
    state.options = SimpleNamespace(UpdateLinksAtOpen=True, UpdateLinksAtPrint=True, UpdateFieldsAtPrint=True)

    class ApplicationProxy(SimpleNamespace):
        @property
        def Documents(self):
            if 'close' in calls:
                call('quit_ownership')
            return documents

        def Quit(self):
            call('quit')

    def dispatch(_):
        app = ApplicationProxy(Options=state.options)
        finalize(app, calls.append, 'release_application')
        return app

    client = SimpleNamespace(DispatchEx=dispatch, GetObject=lambda _: SimpleNamespace(ExecQuery=identify))
    monkeypatch.setitem(sys.modules, 'pythoncom', SimpleNamespace(CoInitialize=lambda: None, CoUninitialize=lambda: call('uninit')))
    monkeypatch.setitem(sys.modules, 'win32com', SimpleNamespace(client=client))
    monkeypatch.setitem(sys.modules, 'win32com.client', client)
    monkeypatch.setitem(sys.modules, 'win32process', SimpleNamespace(
        EnumProcesses=lambda: [100], GetWindowThreadProcessId=lambda hwnd: (1, hwnd)))
    handle = SimpleNamespace(Close=lambda: call('handle_close'))
    monkeypatch.setitem(sys.modules, 'win32api', SimpleNamespace(OpenProcess=lambda *_: handle))
    return state


@pytest.mark.parametrize('when', ['close', 'quit'])
def test_fresh_delayed_pdf_is_read_after_word_releases_it(word_server, when):
    word_server.available_at = when
    rendered = WordReportPreview().render(b'isolated', review={})
    assert rendered['page_count'] == 1 and 'Fresh export' in rendered['pages'][0]['text']
    assert not word_server.output.parent.exists()


@pytest.mark.parametrize('failure,method', [
    (None, None), ('export', 'ExportAsFixedFormat'), ('close', 'Close'), ('quit', 'Quit'),
])
def test_preview_releases_document_before_quitting_word(word_server, failure, method):
    word_server.failure = failure
    if failure:
        with pytest.raises(ValueError) as error:
            WordReportPreview().render(b'isolated', review={})
        from traceback import extract_tb
        cause = error.value.__cause__
        assert isinstance(cause, RuntimeError) and str(cause) == f'first failure at {failure}'
        assert method in [frame.name for frame in extract_tb(cause.__traceback__)]
    else:
        WordReportPreview().render(b'isolated', review={})
    assert word_server.calls[-7:] == [
        'close', 'release_document', 'quit_ownership', 'quit', 'release_application', 'uninit', 'handle_close',
    ]
    assert vars(word_server.options) == dict(UpdateLinksAtOpen=True, UpdateLinksAtPrint=True, UpdateFieldsAtPrint=True)
    assert not word_server.output.parent.exists()


@pytest.mark.parametrize('failure', ['open', 'repaginate', 'export'])
def test_first_word_failure_survives_close_quit_and_handle_errors(word_server, failure):
    word_server.failure = failure
    word_server.cleanup_error = True
    with pytest.raises(ValueError) as caught:
        WordReportPreview().render(b'isolated', review={})
    assert str(caught.value.__cause__) == f'first failure at {failure}'
    assert word_server.calls[-4:] == ['quit', 'release_application', 'uninit', 'handle_close']


@pytest.mark.parametrize('kind', ['missing', 'empty', 'corrupt', 'invalid'])
def test_new_pdf_must_exist_and_parse_before_preview(word_server, kind):
    if kind == 'missing':
        word_server.available_at = None
    else:
        word_server.output_kind = kind
    with pytest.raises(ValueError):
        WordReportPreview().render(b'isolated', review={})
    assert 'close' in word_server.calls and 'quit' in word_server.calls
    assert not word_server.output.parent.exists()


@pytest.mark.parametrize('failure,expected_phase', [
    ('wmi', 'process_identification'), ('open', 'document_open'),
    ('repaginate', 'repaginate'), ('export', 'export'), ('invalid', 'parse_pdf'),
])
def test_fault_trace_stays_with_the_preview_through_cleanup(tmp_path, word_server, failure, expected_phase):
    from backend.shared.office_trace import trace_scope
    from hashlib import sha256
    records = []
    if failure == 'invalid':
        word_server.output_kind = 'invalid'
    else:
        word_server.failure = failure
    with trace_scope(observer=records.append, preview_id='independent', work_root=tmp_path):
        with pytest.raises(ValueError):
            WordReportPreview().render(b'synthetic-candidate', review={})
    assert records and all(r.get('preview_id') == 'independent' for r in records)
    assert next(r for r in records if r.get('status') == 'failed')['phase'] == expected_phase
    sample = next(r for r in records if r['phase'] == 'rendered_input')
    assert sample['rendered_input_sha256'] == sha256(b'synthetic-candidate').hexdigest()
    assert 'synthetic-candidate' not in str(records) and 'first failure at' not in str(records)
    assert any(r['phase'] == 'before_cleanup' for r in records)
    if failure in ('wmi', 'open', 'repaginate'):
        assert not any(r['phase'] == 'export' for r in records)
    if failure == 'wmi':
        assert 'quit' not in word_server.calls
    if failure == 'invalid':
        assert word_server.output.parent.parent == tmp_path
        for phase_name in ('after_export', 'after_wait', 'after_close', 'after_quit', 'before_cleanup'):
            assert next(r for r in records if r['phase'] == phase_name)['file']['pdf_header']
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('diagnostic,policy,after_quit', [
    (True, 'close_then_verify', True), (False, 'close_then_verify', False), (True, 'private', False),
])
def test_close_first_wait_is_diagnostic_only_and_still_parses_the_same_candidate(
        word_server, diagnostic, policy, after_quit):
    from backend.shared.office_trace import trace_scope
    records = []
    word_server.available_at = 'quit'
    with trace_scope(observer=records.append, diagnostic_run_id='probe' if diagnostic else None,
                     preview_output_policy=policy):
        output = WordReportPreview().render(b'same-candidate', review={})
    assert output['page_count'] == 1 and word_server.calls.count('export') == 1
    sequence = [r['phase'] for r in records if r.get('status') != 'started']
    assert (sequence.index('after_wait') > sequence.index('after_quit')) == after_quit
    assert sequence.index('verify_output') > sequence.index('after_wait')
    assert sequence.index('parse_pdf') > sequence.index('verify_output')


def test_close_first_diagnostic_still_rejects_missing_output(word_server):
    from backend.shared.office_trace import trace_scope
    records = []
    word_server.available_at = None
    with trace_scope(observer=records.append, diagnostic_run_id='probe', preview_output_policy='close_then_verify'):
        with pytest.raises(ValueError):
            WordReportPreview().render(b'no-pdf', review={})
    assert not word_server.output.parent.exists()
    assert any(r['phase'] == 'verify_output' and r.get('status') == 'failed' for r in records)


@pytest.mark.parametrize('documents_unavailable', [False, True])
def test_preview_revokes_process_when_quit_is_unsafe(word_server, documents_unavailable):
    word_server.foreign = not documents_unavailable
    if documents_unavailable:
        word_server.failure = 'quit_ownership'
    with pytest.raises(ValueError) as caught:
        WordReportPreview().render(b'isolated', review={})
    if documents_unavailable:
        assert isinstance(caught.value.__cause__, RuntimeError)
        assert str(caught.value.__cause__) == 'first failure at quit_ownership'
    assert 'close' in word_server.calls and 'quit' not in word_server.calls
    assert word_server.calls.count('handle_close') == 1
    assert word_server.calls[-4:] == ['quit_ownership', 'handle_close', 'release_application', 'uninit']
    assert not word_server.output.parent.exists()

def test_diagnostic_cancel_waits_for_late_word_cleanup():
    from backend.shared.office_trace import trace_scope
    records, cancel, finished = [], Event(), Event()

    def export(source, target, **kwargs):
        cancel.set()
        finished.wait(.25)
        finished.set()

    try:
        with trace_scope(diagnostic_run_id="probe", observer=records.append):
            with pytest.raises(ValueError, match="cancelled"):
                WordReportPreview(export).render(b"isolated", review={}, cancel=cancel)
        assert finished.is_set()
        assert any(r["phase"] == "cleanup" and r["status"] == "passed" for r in records)
    finally:
        finished.set()
        for worker in threads():
            if worker.name == "connlab-word-preview":
                worker.join(2)
