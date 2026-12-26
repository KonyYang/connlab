from io import BytesIO
import json
from zipfile import ZipFile

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.routes_diagnostics import preview_service, router
from backend.application.office_diagnostics import OfficeDiagnostics
from backend.infrastructure.office.compatibility_probes import WordProbes
from backend.shared.office_trace import event, phase, policy


class Preview:
    def diagnostic_source(self, project_id):
        return b"existing"

    def diagnostic_candidate(self, project_id):
        return b"composed", {"input_id": "id"}, {"mode": "save"}

    def validate(self, project_id, input_id, *, composition):
        assert input_id == "id" and composition["mode"] == "save"


def released():
    event("word_dispatch", status="passed")
    event("word_owned", owned_pid=123)
    event("quit", status="passed")


class Probes:
    def confirm_exit(self, pids):
        return pids == [123]

    def __init__(self):
        self.inputs = []
        self.scope = {}

    def sample(self):
        return b"standard"

    def blank(self, data):
        with phase("save"):
            raise ValueError("private text")

    def form(self, data, *, date_only, header):
        released()
        self.scope[policy("case_id")] = (data, date_only, header, policy("work_root"),
                                         policy("open_password_mode"), policy("word_lifecycle_policy"))

    def pdf(self, data):
        released()
        self.inputs.append(data)
        if policy("case_id") == "P3":
            with phase("export"):
                raise OSError("private text")
        return 1


def test_independent_comparisons_include_replay_after_render_failure(tmp_path):
    probes = Probes()
    run = OfficeDiagnostics(probes, Preview(), form=b"isolated", project_id="example", alternate=tmp_path)
    rows = list(run.run())
    results = {r["case_id"]: r for r in rows if "case_id" in r}
    assert len(results) == 14
    assert results["A1"]["first_failure"] == "save"
    assert results["P3"]["first_failure"] == "export"
    assert results["P4"]["status"] == results["A8"]["status"] == "passed"
    assert probes.inputs == [b"standard", b"existing", b"composed", b"composed", b"composed", b"composed"]
    assert probes.inputs[2] is probes.inputs[3]
    assert "private text" not in str(rows)
    for a, b, variable in [("A2", "A6", 4), ("A4", "A5", 4), ("A5", "A7", 3), ("A5", "A8", 5)]:
        assert [i for i, pair in enumerate(zip(probes.scope[a], probes.scope[b])) if pair[0] != pair[1]] == [variable]
    assert run.candidate is run.form is None and policy("case_id") is None


def test_office_route_requires_explicit_request_and_explains_skips(monkeypatch):
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[preview_service] = Preview
    monkeypatch.setattr(WordProbes, "blank", staticmethod(lambda data: released()))
    monkeypatch.setattr(WordProbes, "pdf", staticmethod(lambda data: released() or 1))
    monkeypatch.setattr(WordProbes, "confirm_exit", staticmethod(lambda pids: True))
    with TestClient(app) as client:
        url = "/api/support/diagnostics/office"
        assert client.post(url).status_code == 422
        response = client.post(url, headers={"X-ConnLab-Office": "run"})
        rows = [json.loads(line) for line in response.iter_lines()]
        assert rows[0]["environment"]["pid"] and rows[-1]["status"] == "complete"
        assert [r["case_id"] for r in rows if r["status"] == "passed"] == ["A1", "P1", "P6"]
        assert sum(r["status"] == "skipped" and bool(r["reason"]) for r in rows) == 11


def test_oversight_does_not_hold_a_file_or_hide_the_original_failure(tmp_path, monkeypatch):
    from backend.shared import office_trace as trace
    import pytest
    source = tmp_path / "copy.docx"
    source.write_bytes(WordProbes.sample())

    def inspect(data):
        source.rename(tmp_path / "replaced.docx")
        return {"valid": bool(ZipFile(BytesIO(data)).read("word/document.xml"))}

    assert trace.snapshot(source, inspect_bytes=inspect)["valid"]
    assert trace.snapshot(source)["exists"] is False
    monkeypatch.setattr(trace._logger, "info", lambda *args: 1 / 0)
    with pytest.raises(LookupError, match="primary"), phase("document_open"):
        raise LookupError("primary")


def test_cancel_stops_remaining_cases_without_reinterpreting_them_as_completed():
    probes = Probes()
    run = OfficeDiagnostics(probes, Preview(), form=b"isolated", project_id="example")
    iterator = run.run()
    assert next(iterator)["diagnostic_run_id"] == run.run_id
    assert next(iterator)["case_id"] == "A1"
    run.cancel.set()
    rows = list(iterator)
    assert rows[-1]["cancelled"]
    assert all(r["status"] == "cancelled" for r in rows[:-1])
    assert not probes.inputs and not probes.scope


def test_exit_not_confirmed_is_not_a_pass():
    probes = Probes()
    probes.confirm_exit = lambda pids: False
    rows = list(OfficeDiagnostics(probes, Preview()).run())
    result = next(r for r in rows if r.get("case_id") == "P1" and r["status"] != "running")
    assert result["status"] == "inconclusive" and result["verification"] == "passed"
    assert result["process_cleanup"] == "unconfirmed"


def test_timeout_blocks_later_probes_until_owner_releases(monkeypatch):
    from backend.application import office_diagnostics as module
    from threading import Event
    gate = Event()
    probes = Probes()
    probes.blank = lambda data: gate.wait(3)
    monkeypatch.setattr(module.Queue, "get", lambda *a, **kw: (_ for _ in ()).throw(module.Empty()))
    try:
        rows = list(OfficeDiagnostics(probes, Preview()).run())
        assert rows[2]["status"] == "failed" and rows[2]["first_failure"] == "worker_timeout"
        assert rows[-1]["cancelled"] and not probes.inputs
        blocked = list(OfficeDiagnostics(probes, Preview()).run())
        assert blocked[2]["reason"] == "word_still_busy" and not probes.inputs
    finally:
        gate.set()
        with module._form_worker:
            pass


def test_simplified_open_requires_evidence_from_the_writable_session():
    def run(mode, *, fail=False):
        class Modes(Probes):
            def form(self, *args, **kwargs):
                if mode:
                    event("open_options", requested_read_only=False, open_password_mode=mode)
                if fail:
                    with phase("document_open"):
                        raise ValueError("private")
                released()
                event("open_options", requested_read_only=True, open_password_mode="simple")

        rows = OfficeDiagnostics(Modes(), Preview(), form=b"sample").run()
        return next(r for r in rows if r.get("case_id") == "A6" and r["status"] != "running")

    assert run("simple")["status"] == "passed"
    protected = run("protected_or_unknown")
    assert protected["status"] == "inconclusive" and protected["reason"] == "simple_open_not_verified"
    assert protected["open_password_mode"] == "protected_or_unknown"
    assert run(None)["status"] == "inconclusive"
    assert run("protected_or_unknown", fail=True)["status"] == "failed"


def test_export_preserves_replay_source_before_failed_render_without_inventing_blank_source(tmp_path, caplog):
    import logging
    from hashlib import sha256
    from backend.application.support_diagnostic_bundle_service import SupportDiagnosticBundleService

    caplog.set_level(logging.INFO)
    provenance = {"input_id": "c" * 64, "source_document_sha256": "b" * 64}

    class Source(Preview):
        def diagnostic_candidate(self, project_id):
            return b"composed", provenance, {"mode": "save"}

        def validate(self, project_id, input_id, *, composition):
            assert input_id == provenance["input_id"]

    replay = OfficeDiagnostics(Probes(), Source(), project_id="test", alternate=tmp_path)
    blank = OfficeDiagnostics(Probes(), Source(), alternate=tmp_path)
    list(replay.run())
    list(blank.run())
    (tmp_path / "connlab.log").write_text(caplog.text, encoding="utf-8")
    bundle = SupportDiagnosticBundleService(logs_dir=tmp_path).build_bundle()
    with ZipFile(BytesIO(bundle.content)) as archive:
        rows = [json.loads(r) for r in archive.read("report-preview-trace.jsonl").splitlines()]
    for case in ("P3", "P4", "P5", "P6"):
        group = [r for r in rows if r.get("diagnostic_run_id") == replay.run_id and r.get("case_id") == case]
        record = next(r for r in group if r["phase"] == "candidate_docx")
        assert provenance.items() <= record.items()
        assert record["candidate_document_sha256"] == sha256(b"composed").hexdigest()
        assert group.index(record) < next(i for i, r in enumerate(group) if r["phase"] == "word_dispatch")
    fallback = [r for r in rows if r.get("diagnostic_run_id") == blank.run_id and r["phase"] == "candidate_docx"]
    assert {r["case_id"] for r in fallback} == {"P1", "P5", "P6"}
    assert all("input_id" not in r and "source_document_sha256" not in r for r in fallback)
