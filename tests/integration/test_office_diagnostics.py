from io import BytesIO
import json
from zipfile import ZipFile

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.routes_diagnostics import preview_service, router
from backend.application.office_diagnostics import OfficeDiagnostics
from backend.infrastructure.office.compatibility_probes import WordProbes
from backend.shared.office_trace import phase, policy


class Preview:
    def diagnostic_source(self, project_id):
        return b"existing"

    def diagnostic_candidate(self, project_id):
        return b"composed", {"input_id": "id"}, {"mode": "save"}

    def validate(self, project_id, input_id, *, composition):
        assert input_id == "id" and composition["mode"] == "save"


class Probes:
    def __init__(self):
        self.inputs = []
        self.scope = {}

    def sample(self):
        return b"standard"

    def blank(self, data):
        with phase("save"):
            raise ValueError("private text")

    def form(self, data, *, date_only, header):
        self.scope[policy("case_id")] = (data, date_only, header, policy("work_root"),
                                         policy("open_password_mode"), policy("word_lifecycle_policy"))

    def pdf(self, data):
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
    monkeypatch.setattr(WordProbes, "blank", staticmethod(lambda data: None))
    monkeypatch.setattr(WordProbes, "pdf", staticmethod(lambda data: 1))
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
