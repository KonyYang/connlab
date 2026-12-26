"""ConnLab-owned Word COM session lifecycle for Application Form write-back."""

from __future__ import annotations

import os
from pathlib import Path
import sys
from uuid import uuid4
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile
from types import TracebackType
from typing import Callable

from backend.infrastructure.office.models import WordApplicationFormReplayRequired
from backend.infrastructure.office.office_lifecycle import OfficeAutomationUnavailable
from backend.shared.office_trace import event, phase, policy, snapshot, trace_scope, word_info
from backend.shared.office_document_password import OFFICE_DOCUMENT_PASSWORD


def _open_mode(path: Path) -> str:
    # An encrypted package does not expose its settings. Preserve the existing
    # credentials for protected, unrecognised and non-standard packages.
    try:
        with ZipFile(path) as package:
            if "word/document.xml" not in package.namelist():
                return "protected_or_unknown"
            settings = ElementTree.fromstring(package.read("word/settings.xml"))
    except (OSError, BadZipFile, KeyError, ElementTree.ParseError, RuntimeError):
        return "protected_or_unknown"
    namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    if settings.tag != namespace + "settings":
        return "protected_or_unknown"
    for node in settings.iter():
        name = node.tag.rsplit("}", 1)[-1]
        if name == "writeProtection":
            return "protected_or_unknown"
        # E-3718 contains a forms setting with explicit enforcement="0".
        if name == "documentProtection" and node.get(namespace + "enforcement") not in {"0", "off", "false"}:
            return "protected_or_unknown"
    return "simple"


def _confirm_identity(document, requested, expected_stat):
    try:
        full_name = document.FullName
        opened = Path(full_name)
        same_path = opened.is_absolute() and opened.resolve() == requested
        opened_stat = opened.stat() if same_path else None
        if not expected_stat.st_ino or (opened_stat is not None and not opened_stat.st_ino):
            raise ValueError("The filesystem did not report a stable file identity.")
        same_file = opened_stat is not None and os.path.samestat(expected_stat, opened_stat)
    except Exception as exc:
        raise ValueError("Could not confirm the Word document path or file identity.") from exc
    if not same_file:
        event("opened_document", opened=opened, same_path=same_path, same_file=False)
        raise ValueError("Word opened a different document. No changes were made.")


def _confirm_access(document, requested, read_only):
    try:
        actual_mode = document.ReadOnly
    except Exception as exc:
        raise ValueError("Could not confirm the Word document access mode.") from exc
    event("opened_document", opened=snapshot(requested), same_path=True, same_file=True, read_only=actual_mode)
    if not isinstance(actual_mode, bool):
        raise ValueError("Could not confirm the Word document access mode.")
    if actual_mode != read_only:
        raise ValueError("Word did not open the document in the requested read-only or edit mode.")
    for setting in ("SaveFormat", "Saved", "ProtectionType"):
        try:
            value = getattr(document, setting)
        except Exception as exc:
            event("document_property", property=setting, error=type(exc).__name__)
        else:
            event("document_property", property=setting, state=value)


class ApplicationFormWordSession:
    """Bounded owner for one hidden Word COM application instance."""

    def __init__(
        self,
        *,
        dispatch_factory: Callable[[], object] | None = None,
        co_initialize: Callable[[], None] | None = None,
        co_uninitialize: Callable[[], None] | None = None,
    ) -> None:
        """Create a Word session with optional factories for tests."""
        self._dispatch_factory = dispatch_factory
        self._co_initialize = co_initialize
        self._co_uninitialize = co_uninitialize
        self._word: object | None = None
        self._opened_documents: list[object] = []
        self._entered = False
        self._coinitialized = False
        self._observations = {}
        self._trace = None
        self._prior_pids = None
        self._observed_process = None

    def watch_file(self, path, inspect_bytes=None):
        """Sample this operation's file after the actual owning Quit call."""
        self._observations[Path(path).resolve()] = inspect_bytes

    def __enter__(self) -> "ApplicationFormWordSession":
        """Start a ConnLab-owned hidden Word application."""
        if self._entered:
            return self
        self._trace = trace_scope(word_session_id=uuid4().hex)
        self._trace.__enter__()
        try:
            with phase("word_dispatch", call="DispatchEx"):
                self._dispatch()
            self._entered = True
            return self
        except BaseException:
            self.__exit__(*sys.exc_info())
            raise

    def _dispatch(self):
        dispatch_factory = self._dispatch_factory
        if dispatch_factory is None:
            try:
                import pythoncom  # type: ignore[import-not-found]
                import win32com.client  # type: ignore[import-not-found]
            except ImportError as exc:  # pragma: no cover - Windows host dependent
                raise OfficeAutomationUnavailable(
                    "Word COM automation requires pywin32."
                ) from exc
            self._co_initialize = pythoncom.CoInitialize
            self._co_uninitialize = pythoncom.CoUninitialize
            dispatch_factory = lambda: win32com.client.DispatchEx("Word.Application")
        if self._co_initialize is not None:
            self._co_initialize()
            self._coinitialized = True
        try:
            import win32process
            self._prior_pids = set(win32process.EnumProcesses())
        except Exception as exc:
            event("process_identification", status="unavailable", failure=exc)
        word = dispatch_factory()
        if word.Documents.Count:
            raise ValueError("Word returned an instance with existing documents. The instance was left untouched.")
        self._word = word
        setattr(self._word, "Visible", False)
        setattr(self._word, "DisplayAlerts", 0)
        if policy("diagnostic_run_id"):
            # Selected diagnostic copies must never launch macros in this private instance.
            setattr(self._word, "AutomationSecurity", 3)
        event("word_environment", **word_info(self._word))

    def _observe_process(self, document):
        # A window in the newly dispatched empty instance can identify the PID
        # without a WMI dependency. This handle can observe exit, never terminate.
        try:
            import win32api
            import win32con
            import win32process

            _, pid = win32process.GetWindowThreadProcessId(int(document.Windows.Item(1).Hwnd))
            event("document_window", word_window_pid=pid)
            if pid and self._prior_pids is not None and pid not in self._prior_pids and not self._observed_process:
                handle = win32api.OpenProcess(win32con.SYNCHRONIZE, False, pid)
                self._observed_process = (pid, handle)
                event("word_owned", owned_pid=pid)
        except Exception as exc:
            event("process_identification", status="unavailable", failure=exc)

    def _observe_exit(self):
        if not self._observed_process:
            return
        pid, handle = self._observed_process
        self._observed_process = None
        try:
            import win32event

            # Poll once. A process may still be draining COM references.
            exited = win32event.WaitForSingleObject(handle, 0) == win32event.WAIT_OBJECT_0
            event("process_exit", owned_pid=pid, status="passed" if exited else "pending")
        except Exception as exc:
            event("process_exit", owned_pid=pid, status="unavailable", failure=exc)
        finally:
            with phase("cleanup", resource="observation_handle"):
                handle.Close()

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close tracked documents and quit the owned Word application."""
        cleanup_error: BaseException | None = None
        try:
            try:
                self.close_all_documents(save=False)
            except BaseException as close_error:
                cleanup_error = close_error
            if self._word is not None:
                attempted = False
                try:
                    with phase("before_quit", call="Documents.Count"):
                        count = int(self._word.Documents.Count)
                        event("owned_documents", remaining=count, tracked=len(self._opened_documents))
                        if count > len(self._opened_documents):
                            raise ValueError("Word has untracked documents. The instance was left open.")
                    with phase("quit", call="Word.Quit"):
                        attempted = True
                        self._word.Quit()
                except BaseException as quit_error:
                    cleanup_error = cleanup_error or quit_error
                finally:
                    if attempted:
                        for path, inspect in self._observations.items():
                            event("after_quit", artifact=snapshot(path, inspect_bytes=inspect))
                    else:
                        event("quit", status="skipped", reason="ownership_unverified")
        finally:
            self._word = None
            self._opened_documents.clear()
            self._observations.clear()
            if self._coinitialized and self._co_uninitialize is not None:
                try:
                    with phase("com_cleanup", call="CoUninitialize"):
                        self._co_uninitialize()
                except BaseException as uninitialize_error:
                    cleanup_error = cleanup_error or uninitialize_error
                self._coinitialized = False
            try:
                self._observe_exit()
            except Exception as release_error:
                cleanup_error = cleanup_error or release_error
            self._prior_pids = None
            self._entered = False
            if self._trace is not None:
                self._trace.__exit__(None, None, None)
                self._trace = None
        if cleanup_error is not None:
            if exc_type is None:
                raise cleanup_error
            if isinstance(exc, WordApplicationFormReplayRequired):
                # Never recopy over a document whose owner may still be writing it.
                exc.cleanup_failed = True

    def open_document(self, path: Path, *, read_only: bool = False):
        """Open one document and track it for cleanup."""
        if self._word is None:
            raise RuntimeError("Word session is not started.")
        requested = Path(path).resolve()
        self.watch_file(requested)
        with phase("document_open", call="Documents.Open", requested_read_only=read_only):
            before = requested.stat()
            if not before.st_ino:
                raise ValueError("Could not confirm the Word document file identity before opening.")
            mode = policy("open_password_mode") if policy("diagnostic_run_id") and not read_only else None
            if mode not in ("legacy", "explicit_password"):
                mode = _open_mode(requested)
            event("open_options", open_password_mode=mode, requested_read_only=read_only,
                  requested=snapshot(requested),
                  call_style="historical_keywords" if mode == "legacy" else "explicit_positional")
            if mode == "legacy":
                document = self._word.Documents.Open(
                    str(requested), PasswordDocument=OFFICE_DOCUMENT_PASSWORD,
                    WritePasswordDocument=OFFICE_DOCUMENT_PASSWORD, ReadOnly=False, AddToRecentFiles=False,
                )
            else:
                # Word can accept an omitted ConfirmConversions and ignore the following ReadOnly.
                # Fill every argument through AddToRecentFiles or WritePasswordDocument.
                args = [str(requested), False, read_only, False]
                if mode != "simple":
                    args.extend([OFFICE_DOCUMENT_PASSWORD, "", False, OFFICE_DOCUMENT_PASSWORD])
                document = self._word.Documents.Open(*args)
            if document is None:
                raise ValueError(
                    f"Word could not open Application Form (path length: {len(str(requested))}). "
                    "Check the document and use a shorter working path before retrying."
                )
            # An unrelated document must remain untracked so neither Close nor
            # the Documents.Count guard can treat it as ours during unwinding.
            _confirm_identity(document, requested, before)
            self._opened_documents.append(document)
            self._observe_process(document)
            _confirm_access(document, requested, read_only)
        return document

    def close_document(self, document: object, *, save: bool = False) -> None:
        """Close one tracked document, tolerating repeated close attempts."""
        if document not in self._opened_documents:
            return
        with phase("close", call="Document.Close", save_changes=bool(save)):
            document.Close(SaveChanges=bool(save))
        self._opened_documents.remove(document)

    def close_all_documents(self, *, save: bool = False) -> None:
        """Close all documents still tracked by this session."""
        cleanup_error: BaseException | None = None
        for document in tuple(self._opened_documents):
            try:
                self.close_document(document, save=save)
            except BaseException as exc:
                if cleanup_error is None:
                    cleanup_error = exc
        if cleanup_error is not None:
            raise cleanup_error
