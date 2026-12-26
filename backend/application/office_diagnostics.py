"""Serial, explicitly requested Office comparisons. No publishing or retained documents."""
from contextvars import copy_context
from hashlib import sha256
from queue import Empty, Queue
from threading import Event, Lock, Thread
from time import perf_counter
from uuid import uuid4

from backend.application.report_authoring.isolated_preview import DiagnosticReportUnavailable
from backend.shared.office_trace import environment, error_info, event, phase, policy, trace_scope

_form_worker = Lock()
CASES = ("A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8", "P1", "P2", "P3", "P4", "P5", "P6")


def _bounded_form(check):
    # A stalled automation call must not hold the progress stream indefinitely.
    # Its owning thread alone closes Word and removes its private directory.
    if not _form_worker.acquire(blocking=False):
        return "word_still_busy"
    result = Queue(maxsize=1)

    def work():
        try:
            value = check()
        except Exception as exc:
            value = exc
        finally:
            _form_worker.release()
        result.put(value)

    try:
        Thread(target=copy_context().run, args=(work,), daemon=True).start()
    except BaseException:
        _form_worker.release()
        raise
    try:
        value = result.get(timeout=120)
    except Empty:
        policy("cancel").set()
        event("worker_timeout", status="failed", cleanup="unconfirmed")
        raise TimeoutError("Word save timeout") from None
    if isinstance(value, Exception):
        raise value
    return value


class OfficeDiagnostics:
    def __init__(self, probes, preview, *, form=None, project_id=None, alternate=None):
        self.run_id = uuid4().hex
        self.cancel = Event()
        self.probes = probes
        self.preview = preview
        self.form = form
        self.project_id = project_id
        self.alternate = alternate
        self.blank = None
        self.candidate = None

    def run(self):
        identity = environment()
        event("diagnostics_start", channel="runtime", diagnostic_run_id=self.run_id, **identity)
        yield {"status": "starting", "diagnostic_run_id": self.run_id, "environment": identity}
        try:
            for case in CASES:
                if not self.cancel.is_set():
                    yield {"case_id": case, "status": "running"}
                yield self._case(case)
        finally:
            self.candidate = self.form = None
        event("diagnostics_complete", channel="runtime", diagnostic_run_id=self.run_id)
        yield {"status": "complete", "cancelled": self.cancel.is_set()}

    def _case(self, case):
        form = case.startswith("A")
        other = case in ("A7", "P5")
        strategy = dict(working_dir_policy="user_temp" if other else "default",
                        word_lifecycle_policy="quit_before_header" if case == "A8" else "owned",
                        open_password_mode={"A2": "explicit_password", "A4": "legacy"}.get(case, "auto"),
                        save_method="Save" if form else "ExportAsFixedFormat",
                        preview_composition_mode={"P1": "blank", "P2": "existing", "P3": "save",
                            "P4": "replay", "P5": "replay" if self.candidate else "blank",
                            "P6": "replay" if self.candidate else "blank"}.get(case, "none"),
                        preview_output_policy="close_then_verify" if case == "P6" else "private" if not form else "none")
        observed = []
        start = perf_counter()
        result = {"case_id": case}
        with trace_scope(channel="application_form" if form else "report_preview",
                         diagnostic_run_id=self.run_id, case_id=case, attempt_id=uuid4().hex,
                         preview_id=None if form else uuid4().hex, observer=observed.append, cancel=self.cancel,
                         work_root=self.alternate if other else None, **strategy):
            event("case_start", status="started")
            try:
                reason = None if self.cancel.is_set() else self._execute(case)
                if self.cancel.is_set():
                    result.update(status="cancelled")
                elif reason:
                    result.update(status="inconclusive" if reason == "already_equal" else "skipped", reason=reason)
                else:
                    result.update(status="passed")
            except DiagnosticReportUnavailable:
                result.update(status="skipped", reason="current_report_required")
            except Exception as exc:
                first = next((r["phase"] for r in observed if r.get("status") == "failed"), "case")
                if self.cancel.is_set() and first not in ("worker_timeout", "cleanup", "close", "quit", "com_cleanup"):
                    result.update(status="cancelled", first_failure=first)
                else:
                    result.update(status="failed", first_failure=first, reason=type(exc).__name__)
                event("case_error", **error_info(exc))
            self._record_open_mode(observed, result)
            self._check_release(observed, result)
            event("case_result", elapsed_ms=round(1000 * (perf_counter() - start), 2), **result)
        return result

    @staticmethod
    def _record_open_mode(observed, result):
        # The independent read-only reopen may use different options from the write.
        options = [r for r in observed if r["phase"] == "open_options"]
        if result["case_id"] == "A6":
            modes = [r.get("open_password_mode") for r in options if r.get("requested_read_only") is False]
            if modes:
                result["open_password_mode"] = modes[0]
            if result["status"] == "passed" and (not modes or any(mode != "simple" for mode in modes)):
                result.update(status="inconclusive", reason="simple_open_not_verified")
        elif options:
            result["open_password_mode"] = options[0].get("open_password_mode")

    def _check_release(self, observed, result):
        dispatches = sum(r["phase"] == "word_dispatch" and r.get("status") == "passed" for r in observed)
        draining = any(r["phase"] == "renderer_drain" and r.get("status") == "unavailable" for r in observed)
        if not dispatches and not draining and result["status"] != "passed" and result.get("first_failure") != "worker_timeout":
            return
        pids = [r.get("owned_pid") for r in observed if r["phase"] == "word_owned"]
        quits = sum(r["phase"] == "quit" and r.get("status") == "passed" for r in observed)
        confirmed = bool(not draining and dispatches and len(pids) == dispatches == quits and all(pids)
                         and self.probes.confirm_exit(pids))
        event("process_check", status="passed" if confirmed else "unavailable", count=len(pids))
        result["process_cleanup"] = "passed" if confirmed else "unconfirmed"
        if not confirmed and result["status"] == "passed":
            result.update(status="inconclusive", verification="passed", reason="exit_unconfirmed")

    def _execute(self, case):
        if _form_worker.locked():
            return "word_still_busy"
        if case in ("A7", "P5") and not self.alternate:
            return "alternate_not_selected_or_unavailable"
        if case.startswith("A") and case != "A1" and not self.form:
            return "select_form_copy"
        if case in ("P2", "P3") and not self.project_id:
            return "select_report_project"
        if case == "P4" and not self.candidate:
            return "candidate_unavailable"
        if self.blank is None and case in ("A1", "P1", "P5", "P6"):
            with phase("standard_sample"):
                self.blank = self.probes.sample()
        if case == "A1":
            return _bounded_form(lambda: self.probes.blank(self.blank))
        if case.startswith("A"):
            return _bounded_form(lambda: self.probes.form(self.form, date_only=case in ("A2", "A6"),
                                header=case in ("A4", "A5", "A7", "A8")))
        if case == "P3":
            self.candidate = self.preview.diagnostic_candidate(self.project_id)
        if case == "P2":
            data = self.preview.diagnostic_source(self.project_id)
        elif case != "P1" and self.candidate:
            data, info, _ = self.candidate
            event("candidate_docx", candidate_document_sha256=sha256(data).hexdigest(),
                  source_document_sha256=info.get("source_document_sha256"), input_id=info["input_id"],
                  candidate_source="P3" if case != "P3" else info.get("source_mode"),
                  builder="plan_report" if case == "P3" else "replay")
        else:
            data = self.blank
            event("candidate_docx", candidate_document_sha256=sha256(data).hexdigest(), candidate_source="blank")
        pages = self.probes.pdf(data)
        event("pdf_result", page_count=pages)
        if case in ("P3", "P4", "P5", "P6") and self.candidate:
            _, info, composition = self.candidate
            with phase("post_render_validate"):
                self.preview.validate(self.project_id, info["input_id"], composition=composition)
