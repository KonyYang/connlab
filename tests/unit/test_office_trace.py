import io
import json
import logging
from zipfile import ZipFile

import pytest

from backend.application.support_diagnostic_bundle_service import SupportDiagnosticBundleService


def test_web_logging_follows_selected_library(monkeypatch, tmp_path):
    from backend.desktop import packaged_server as server
    from backend.desktop.runtime_paths import build_packaged_runtime_paths
    paths = build_packaged_runtime_paths(app_root=tmp_path, user_root=tmp_path / "default")
    destination = tmp_path / "library/Logs"
    monkeypatch.setenv("CONNLAB_LOGS_DIR", str(destination))
    monkeypatch.setattr(server, "prepare_packaged_runtime_environment", lambda *a, **kw: None)
    def capture(*, log_path):
        assert log_path == destination / "connlab.log"
        raise StopIteration()
    monkeypatch.setattr(server, "configure_packaged_logging", capture)
    with pytest.raises(StopIteration):
        server._initialize_browser_app(paths, tmp_path)


def test_empty_export_fails_visibly(tmp_path):
    (tmp_path / "connlab.log").touch()
    (tmp_path / "123").write_text("private")
    with pytest.raises(ValueError, match="logs"):
        SupportDiagnosticBundleService(logs_dir=tmp_path).build_bundle()


def test_rotated_trace_coexists_with_redacted_history(tmp_path, caplog):
    from backend.shared.office_trace import event, phase, trace_scope, snapshot
    from backend.shared.operation_diagnostics import operation
    caplog.set_level(logging.INFO)
    source = tmp_path / "private-customer.docx"
    with ZipFile(source, "w") as archive:
        archive.writestr("word/document.xml", "restricted-body")
    with operation("write", operation_id="op-12"), trace_scope(attempt_id="try-3"):
        event("after_close", artifact=snapshot(source))
    with trace_scope(channel="report_preview", preview_id="pv-13"):
        with pytest.raises(OSError), phase("document_open"):
            failure = OSError(5, "private-customer")
            failure.hresult = -22
            failure.winerror = 32
            raise failure
    (tmp_path / "connlab.log.1").write_text(caplog.text, encoding="utf-8")
    (tmp_path / "connlab.log").write_text(
        "Application Form saved field=received_date expected='private-customer' actual='restricted-body'\n"
        "pywintypes.com_error: (-22, 'private-customer', None)\n"
        "Authorization: Bearer private-customer\n", encoding="utf-8")
    bundle = SupportDiagnosticBundleService(logs_dir=tmp_path).build_bundle()
    with ZipFile(io.BytesIO(bundle.content)) as archive:
        payload = b"".join(archive.read(name) for name in archive.namelist())
        for value in [b"private-customer", b"restricted-body"]:
            assert value not in payload
        assert b"try-3" in payload and b"op-12" in payload and b"body_sha256" in payload
        trace = archive.read("report-preview-trace.jsonl").decode().splitlines()
        failure = json.loads(trace[-1])
        assert failure["phase"] == "document_open" and failure["preview_id"] == "pv-13"
        assert failure["winerror"] == 32 and failure["hresult"] == -22
        assert failure["elapsed_ms"] >= 0
        assert "document_open" in archive.read("summary.txt").decode()



def test_partial_export_marks_unreadable_and_skips_expired_rotation(tmp_path):
    import os
    (tmp_path / "connlab.log").mkdir()
    (tmp_path / "connlab.log.1").write_text("method=Save status=passed", encoding="utf-8")
    old = tmp_path / "connlab.log.2"
    old.write_text("method=Save status=failed", encoding="utf-8")
    os.utime(old, (1, 1))
    bundle = SupportDiagnosticBundleService(logs_dir=tmp_path).build_bundle()
    assert bundle.incomplete and old.exists()
    with ZipFile(io.BytesIO(bundle.content)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["included_logs"] == ["connlab.log.1"]
        assert manifest["warnings"] and "logs/connlab.log.2" not in archive.namelist()


def test_technical_fields_survive_but_unapproved_office_payload_does_not(tmp_path):
    row = {"channel": "application_form", "schema": "connlab.office.1", "phase": "after_save", "status": "failed",
           "artifact": {"body_sha256": "a" * 64, "customer": "restricted", "workspace_token": "restricted"},
           "customer": "restricted", "secret": "restricted", "confirmed": "restricted",
           "filename": "restricted", "hresult": -1, "winerror": 5, "source": "restricted.docx",
           "lab": "restricted", "received_date": "restricted", "field": "restricted.docx",
           "controls": {"lab": {"binding": False}}, "lab_fields": {"received_date": "matched"}}
    line = "2026-12-26 01:02:03,456 INFO [connlab.office] " + json.dumps(row)
    (tmp_path / "connlab.log").write_text(line, encoding="utf-8")
    bundle = SupportDiagnosticBundleService(logs_dir=tmp_path).build_bundle()
    with ZipFile(io.BytesIO(bundle.content)) as archive:
        assert all(b"restricted" not in archive.read(name) for name in archive.namelist())
        item = json.loads(archive.read("application-form-trace.jsonl"))
        assert item["artifact"]["body_sha256"] == "a" * 64 and item["winerror"] == 5
        assert item["lab_fields"]["received_date"] == "matched" and not item["controls"]["lab"]["binding"]


def test_pdf_states_keep_fixed_phrases_but_reject_free_text(tmp_path, caplog):
    from backend.shared.office_trace import event
    caplog.set_level(logging.INFO)
    states = ["missing", "not readable", "empty or incomplete", "unexpected file format", "readable"]
    for state in [*states, "secret name"]:
        event("after_wait", channel="report_preview", output_state=state)
    (tmp_path / "connlab.log").write_text(caplog.text, encoding="utf-8")
    bundle = SupportDiagnosticBundleService(logs_dir=tmp_path).build_bundle()
    with ZipFile(io.BytesIO(bundle.content)) as archive:
        rows = archive.read("report-preview-trace.jsonl").splitlines()
        assert [json.loads(row)["output_state"] for row in rows] == [*states, "<REDACTED>"]


def test_non_string_hash_does_not_break_support_export(tmp_path):
    row = dict(channel="application_form", schema="connlab.office.1", phase="after_save",
               artifact=dict(readable=True, body_sha256=int("1" * 64)))
    line = "2026-12-26 01:02:03,456 INFO [connlab.office] " + json.dumps(row)
    (tmp_path / "connlab.log").write_text(line, encoding="utf-8")
    bundle = SupportDiagnosticBundleService(logs_dir=tmp_path).build_bundle()
    assert bundle.incomplete


def test_partial_run_is_flagged_even_with_complete_marker(tmp_path):
    (tmp_path / "connlab.log").write_text("\n".join(
        "2026-12-26 01:02:03,456 INFO [connlab.office] " + json.dumps({
            "channel": "runtime", "schema": "connlab.office.1", "phase": phase, "diagnostic_run_id": "run"})
        for phase in ("diagnostics_start", "diagnostics_complete")), encoding="utf-8")
    assert SupportDiagnosticBundleService(logs_dir=tmp_path).build_bundle().incomplete


def test_export_separates_retries_from_final_publication_and_bounds_summary(tmp_path, caplog):
    from backend.shared.office_trace import event, trace_scope

    caplog.set_level(logging.INFO)
    with trace_scope(channel="application_form", operation_id="op-retry"):
        event("generation", status="started")
        with trace_scope(attempt_id="try-first", word_session_id="write-first"):
            event("field_write", status="failed", field="lab")
            event("replay", field="lab", reason="unverified_edit")
        with trace_scope(attempt_id="try-second"):
            event("working_copy", recopy=True, skipped=["lab"])
            with trace_scope(word_session_id="write-second"):
                for _ in range(120):
                    event("memory_result", status="passed")
                event("after_save", artifact={"readable": True, "lab_fields": {"received_date": "matched"}})
            with trace_scope(word_session_id="reopen-second"):
                event("readback", status="passed")
        with trace_scope(word_session_id="published-reader"):
            event("published_verify", status="passed")
        event("generation", status="completed", outcome="replaced")
    with trace_scope(channel="application_form", operation_id="op-cut"):
        event("save", status="passed", attempt_id="only-try")
    (tmp_path / "connlab.log").write_text(caplog.text, encoding="utf-8")
    bundle = SupportDiagnosticBundleService(logs_dir=tmp_path).build_bundle()
    with ZipFile(io.BytesIO(bundle.content)) as archive:
        summary = archive.read("summary.txt").decode("utf-8-sig")
        assert len(summary.splitlines()) < 36
        assert "office-details.txt" in summary and "memory_result" not in summary
        assert any("op-retry" in row and "COMPLETED" in row for row in summary.splitlines())
        assert any("op-cut" in row and "UNAVAILABLE" in row for row in summary.splitlines())
        assert "attempt_id=try-first" in summary and "attempt_id=try-second" in summary
        assert "word_session_id=write-second" in summary
        detail = archive.read("office-details.txt").decode("utf-8-sig")
        first = detail.index("attempt_id=try-first")
        second = detail.index("attempt_id=try-second")
        installed = detail.index("word_session_id=published-reader")
        assert first < detail.index("field_write") < second < detail.index("memory_result")
        assert second < detail.index("word_session_id=reopen-second") < installed
        assert "attempt_id=try-second" not in detail.split("word_session_id=published-reader")[0].splitlines()[-1]
        assert "skipped=['lab']" in detail and "unverified_edit" in detail
        assert detail.count("memory_result") == 120


def test_export_separates_backends_and_distinguishes_cancelled_from_missing_results(tmp_path):
    prefix = "2026-12-26 01:02:03,456 INFO [connlab.office] "
    common = dict(schema="connlab.office.1", channel="report_preview", preview_id="pv-same")
    rows = [dict(common, backend_id="earlier", phase="api_response", status="passed"),
            dict(common, backend_id="later", phase="cancelled", status="failed"),
            dict(common, backend_id="later", phase="api_response", status="failed"),
            dict(common, backend_id="later", preview_id="pv-tail", phase="close", status="passed")]
    (tmp_path / "connlab.log").write_text("\n".join(prefix + json.dumps(row) for row in rows), encoding="utf-8")
    bundle = SupportDiagnosticBundleService(logs_dir=tmp_path).build_bundle()
    with ZipFile(io.BytesIO(bundle.content)) as archive:
        summary = archive.read("summary.txt").decode("utf-8-sig").splitlines()
        assert len([line for line in summary if "pv-same" in line]) == 2
        assert any("pv-same" in row and "cancelled" in row for row in summary)
        assert any("pv-tail" in row and "UNAVAILABLE" in row for row in summary)


def test_export_shows_latest_probe_sessions_and_keeps_older_operations_in_the_appendix(tmp_path, caplog):
    from backend.shared.office_trace import event, trace_scope

    caplog.set_level(logging.INFO)
    for i in range(15):
        event("generation", operation_id=f"job-{i:02}", status="completed")
    with trace_scope(channel="application_form", diagnostic_run_id="current-run", case_id="A6",
                     attempt_id="test-try"):
        event("open_options", requested_read_only=False, word_session_id="write-id",
              open_password_mode="protected_or_unknown")
        event("open_options", requested_read_only=True, word_session_id="check-id", open_password_mode="simple")
        event("case_result", status="inconclusive", reason="simple_open_not_verified",
              open_password_mode="protected_or_unknown")
    (tmp_path / "connlab.log").write_text(caplog.text, encoding="utf-8")
    bundle = SupportDiagnosticBundleService(logs_dir=tmp_path).build_bundle()
    with ZipFile(io.BytesIO(bundle.content)) as archive:
        summary = archive.read("summary.txt").decode("utf-8-sig")
        detail = archive.read("office-details.txt").decode("utf-8-sig")
        assert "job-00" not in summary and "job-00" in detail and "job-14" in summary
        assert "INCONCLUSIVE" in summary and "protected_or_unknown" in summary
        assert "attempt_id=test-try" in summary and "word_session_id=write-id,check-id" in summary
        assert "requested_read_only=False" in detail and "requested_read_only=True" in detail


def test_same_operation_started_again_does_not_borrow_an_earlier_success(tmp_path, caplog):
    from backend.shared.office_trace import event, trace_scope

    caplog.set_level(logging.INFO)
    with trace_scope(channel="application_form", operation_id="resume"):
        with trace_scope(attempt_id="first"):
            event("write_back", status="started")
            event("published_verify", status="passed")
            event("write_back", status="passed")
        for i in range(15):
            event("generation", operation_id=f"other-{i}", status="skipped")
        with trace_scope(attempt_id="later"):
            event("write_back", status="started")
            event("field_write", status="failed")
    with trace_scope(channel="application_form", operation_id="single"):
        event("write_back")
        event("write_back", status="started")
        event("write_back", status="passed")
    (tmp_path / "connlab.log").write_text(caplog.text, encoding="utf-8")
    bundle = SupportDiagnosticBundleService(logs_dir=tmp_path).build_bundle()
    with ZipFile(io.BytesIO(bundle.content)) as archive:
        summary = archive.read("summary.txt").decode("utf-8-sig")
        detail = archive.read("office-details.txt").decode("utf-8-sig")
        assert "operation_id=resume" in summary and "UNAVAILABLE" in summary and "field_write" in summary
        resumed = next(line for line in summary.splitlines() if "operation_id=resume" in line)
        single = next(line for line in summary.splitlines() if "operation_id=single" in line)
        assert "PASSED" not in resumed and "正式件回读通过" not in resumed and "续做" in resumed
        assert "PASSED" in single and "续做" not in single
        assert detail.index("attempt_id=first") < detail.index("published_verify") < detail.index("attempt_id=later")
