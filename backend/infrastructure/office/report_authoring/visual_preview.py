"""Bounded Word rendering of one private copy; no shared PDF cache or user Word."""
from concurrent.futures import CancelledError
from contextvars import copy_context
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from queue import Queue, Empty
from tempfile import TemporaryDirectory
from threading import Thread, Lock, BoundedSemaphore, Event
from time import monotonic
from uuid import uuid4
import re

import pdfplumber

from backend.infrastructure.office.office_output_artifact import wait_after_word_quit
from backend.infrastructure.office.word_document_gateway import WordDocumentGateway
from backend.shared.office_trace import environment, event, open_shared, phase, policy, snapshot, trace_scope

_workers = BoundedSemaphore(1)


def _wait(result, timeout, cancel):
    if cancel is None:
        return result.get(timeout=timeout)
    deadline = monotonic() + timeout
    while not cancel.is_set():
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise Empty
        try:
            response = result.get(timeout=min(remaining, .05))
        except Empty:
            continue
        if not cancel.is_set():
            return response
    raise CancelledError


def _read_pdf(target, check_cancelled, review):
    with phase('read_pdf'):
        with open_shared(target) as stream:
            payload = stream.read()
        if not payload.startswith(b'%PDF-'):
            raise ValueError('Word did not return a readable PDF preview.')
    with phase('parse_pdf'):
        pages = []
        with pdfplumber.open(BytesIO(payload)) as pdf:
            for index, page in enumerate(pdf.pages, 1):
                check_cancelled()
                pages.append({'page': index, 'width': float(page.width), 'height': float(page.height),
                              'text': (page.extract_text() or '')[:20000]})
        if not pages:
            raise ValueError('Word returned a PDF with no pages.')
        event('pdf_readback', page_count=len(pages), pdf_sha256=sha256(payload).hexdigest())
    # Pagination can move following content after a local edit. A conservative
    # whole-document extent is honest when no changed anchor can be located.
    normalize = lambda text: re.sub(r'\s+', ' ', text).strip().casefold()
    anchors = [normalize(text) for text in review.get('changed_text_anchors', []) if len(normalize(text)) >= 4]
    locations = [{'text': anchor, 'pages': [page['page'] for page in pages if anchor in normalize(page['text'])]}
                 for anchor in dict.fromkeys(anchors)]
    affected = sorted({number for location in locations for number in location['pages']})
    return {'content': payload, 'page_count': len(pages), 'pages': pages,
            'affected_pages': affected or list(range(1, len(pages) + 1)), 'changed_locations': locations,
            'affected_pages_reason': 'Changed text located in actual Word PDF; inspect these pages first and all pages for reflow.' if affected else 'Changed text could not be located reliably; review the full document.',
            'renderer': 'Microsoft Word', 'render_policy': 'isolated-read-only-macros-disabled-no-link-update'}


def _render_copy(content, review, exporter, capture_owned, check_cancelled):
    primary = None
    with phase('working_directory'):
        directory = TemporaryDirectory(prefix='connlab-word-preview-', dir=policy('work_root'))
    source, target = Path(directory.name) / 'working-copy.docx', Path(directory.name) / 'preview.pdf'
    try:
        with phase('write_docx'):
            source.write_bytes(content)
            with open_shared(source) as stream:
                actual = sha256(stream.read()).hexdigest()
            event('rendered_input', rendered_input_sha256=actual, file=snapshot(source))
            if actual != sha256(content).hexdigest():
                raise ValueError('The isolated report copy does not match the candidate.')
        check_cancelled()
        exporter(source, target, on_owned_word=capture_owned)
        check_cancelled()
        return _read_pdf(target, check_cancelled, review)
    except BaseException as exc:
        primary = exc
        raise
    finally:
        event('before_cleanup', file=snapshot(target, kind='pdf'))
        try:
            with phase('cleanup', resource='temporary_directory'):
                directory.cleanup()
        except Exception:
            if primary is None:
                raise


class WordReportPreview:
    @staticmethod
    def available():
        """A late COM return still owns the single rendering slot after a timeout."""
        if not _workers.acquire(blocking=False):
            return False
        _workers.release()
        return True

    def __init__(self, exporter=None, timeout_seconds=120):
        self.exporter = exporter or WordDocumentGateway().export_preview_pdf
        self.timeout_seconds = timeout_seconds

    def render(self, content, *, review, cancel: Event | None = None):
        with trace_scope(channel='report_preview', preview_id=policy('preview_id') or uuid4().hex,
                         word_session_id=uuid4().hex, word_lifecycle_policy='owned',
                         working_dir_policy=policy('working_dir_policy', 'default'),
                         open_password_mode='document', save_method='ExportAsFixedFormat',
                         preview_output_policy=policy('preview_output_policy', 'temporary_directory')):
            event('render_input', candidate_document_sha256=sha256(content).hexdigest(),
                  environment=environment(), wait_policy='close_then_verify' if wait_after_word_quit()
                  else 'bounded_then_verify_after_quit')
            with phase('render'):
                return self._render(content, review, cancel)

    def _render(self, content, review, cancel):
        if cancel is not None and cancel.is_set():
            event('cancelled', status='failed')
            raise ValueError('Word preview cancelled before starting.')
        if not _workers.acquire(blocking=False):
            event('renderer_busy', status='failed')
            raise ValueError('Word preview is busy. Wait for the current render to finish before retrying.')
        result, lock, owned = Queue(maxsize=1), Lock(), {'handle': None, 'expired': False}

        def check_cancelled():
            if owned['expired'] or cancel is not None and cancel.is_set():
                raise CancelledError

        def close_owned(terminate=False):
            with lock:
                handle = owned['handle']
                if handle is None:
                    return
                owned['handle'] = None
                try:
                    if not terminate:
                        # Point-in-time evidence only. A live handle never authorizes
                        # termination after a normal or revoked ownership release.
                        try:
                            import win32event
                            exited = win32event.WaitForSingleObject(handle, 0) == 0
                        except Exception as exc:
                            event('process_exit', status='unavailable', error=type(exc).__name__)
                        else:
                            event('process_exit', status='passed' if exited else 'unavailable', exited=exited)
                    if terminate:
                        with phase('terminate_owned'):
                            import win32api
                            import win32event
                            if win32event.WaitForSingleObject(handle, 0) == 258:
                                win32api.TerminateProcess(handle, 1)
                finally:
                    with phase('cleanup', resource='process_handle'):
                        handle.Close()

        def capture_owned(pid):
            # The gateway supplies only a newly created Word PID. A live process
            # handle binds that instance even if Windows later recycles its PID.
            if pid is None:
                close_owned()
                return
            import win32api
            handle = win32api.OpenProcess(0x00100001, False, pid)
            with lock:
                try:
                    check_cancelled()
                except CancelledError:
                    try:
                        with phase('cleanup', resource='late_handle'):
                            handle.Close()
                    except Exception:
                        pass  # phase recorded the secondary failure.
                    raise
                owned['handle'] = handle

        def work():
            response = None
            try:
                response = _render_copy(content, review, self.exporter, capture_owned, check_cancelled)
            except Exception as exc:
                response = exc
            finally:
                try:
                    close_owned()
                except Exception as exc:
                    if not isinstance(response, Exception):
                        response = exc
                finally:
                    _workers.release()
            result.put(response)

        try:
            worker = Thread(target=copy_context().run, args=(work,), name='connlab-word-preview', daemon=True)
            worker.start()
        except Exception:
            _workers.release()
            raise
        try:
            value = _wait(result, self.timeout_seconds, cancel)
            if isinstance(value, CancelledError):
                raise value
        except (Empty, CancelledError) as exc:
            with lock:
                owned['expired'] = True
            event('cancelled' if isinstance(exc, CancelledError) else 'timeout', status='failed')
            diagnostic = policy('diagnostic_run_id')
            if diagnostic and isinstance(exc, CancelledError):
                # Let a late Dispatch return, verify ownership and complete normal
                # teardown before reporting a cancelled diagnostic to the browser.
                worker.join(timeout=8)
            try:
                close_owned(terminate=True)
            except Exception:
                pass  # The cleanup phases retain their own failures, preserving timeout/cancellation.
            if diagnostic:
                worker.join(timeout=2)
                event('renderer_drain', status='unavailable' if worker.is_alive() else 'passed')
            if isinstance(exc, CancelledError):
                raise ValueError('Word preview cancelled. Wait for cleanup before retrying.') from exc
            raise ValueError('Word preview timed out. Cleanup targets only a proven owned Word instance; existing documents are never terminated. Check Word installation/dialogs and retry.') from exc
        if isinstance(value, Exception):
            failed = getattr(value, '_office_phase', None)
            reason = f'Word preview failed during {failed}.' if failed else 'PDF export failed.'
            raise ValueError(f'{reason} Export diagnostics from Settings. Preview ID {policy("preview_id")}.') from value
        return value
