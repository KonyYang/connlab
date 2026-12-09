from hashlib import sha256
from io import BytesIO
import subprocess
import sys
from types import SimpleNamespace

import pytest

from backend.application.customer_download_inputs import CustomerDownloadInputs
from backend.infrastructure.files.customer_report_choices import CustomerReportChoices


def test_input_is_bound_to_exact_bytes_and_retries_reuse_one_job(tmp_path):
    def inspect(path, *, preserve_temperature_results):
        assert preserve_temperature_results
        path.seek(0)
        return {"source_sha256": sha256(path.read()).hexdigest(), "fields": [{"id": "row-a"}]}

    def prepare(source, output, decisions, *, expected_source_sha256, preserve_temperature_results):
        assert preserve_temperature_results
        source.seek(0)
        assert sha256(source.read()).hexdigest() == expected_source_sha256
        if decisions.get("row-a") not in {"keep", "omit"}:
            raise ValueError("Confirm the sample")
        output.write_bytes(decisions["row-a"].encode("ascii"))

    def launch(**kw):
        assert kw["source_path"].read_bytes() == b"keep"
        return {"operation_id": "123", "status": "queued"}

    inputs = CustomerDownloadInputs(inspect, prepare)
    choices = CustomerReportChoices(tmp_path / "choices")
    source = BytesIO(b"internal")
    p = inputs.inspect(source, "DL-123-CR.docx", choices, "tools", tmp_path)
    ticket = p["input_id"]
    with pytest.raises(ValueError, match="Confirm the sample"):
        inputs.generate(ticket, {}, tmp_path / "template", SimpleNamespace(start=launch))
    job = inputs.generate(ticket, {"row-a": "keep"}, tmp_path / "template", SimpleNamespace(start=launch))
    assert job["operation_id"] == "123"
    assert source.closed
    # The second confirmation cannot launch Word again.
    assert inputs.generate(ticket, {"row-a": "keep"}, tmp_path / "template", SimpleNamespace(read=lambda _: job)) == job
    assert choices.read("tools", p["source_sha256"]) == {"row-a": "keep"}
    assert choices.read("project:other", p["source_sha256"]) == {}
    assert choices.read("tools", sha256(b"changed").hexdigest()) == {}


def test_discard_and_expiry_release_unconfirmed_inputs_without_starting_jobs(tmp_path):
    now = [0.]
    inputs = CustomerDownloadInputs(lambda source, **options: {"source_sha256": "a" * 64}, None, clock=lambda: now[0])
    choices = SimpleNamespace(read=lambda *args: {})
    sources = [BytesIO(b"source") for _ in range(3)]
    def select(source):
        return inputs.inspect(source, "report.docx", choices, "tools", tmp_path)["input_id"]
    first, second = (select(source) for source in sources[:2])
    inputs.discard(first)
    assert sources[0].closed and not sources[1].closed
    now[0] = 3601.
    inputs.discard(select(sources[2]))
    assert all(source.closed for source in sources)
    with pytest.raises(LookupError):
        inputs.generate(second, {}, None, None)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("end", ["complete", "expire", "cancel", "failed", "changed"])
def test_readable_snapshot_releases_on_end_and_preserves_original_lineage(tmp_path, monkeypatch, end):
    from backend.application import customer_download_inputs as module

    timers = []

    class ManualTimer:
        def __init__(self, interval, function, args=()):
            self.interval = interval
            self.function = function
            self.args = args
            self.cancelled = False
            timers.append(self)

        def start(self):
            pass

        def cancel(self):
            self.cancelled = True

        def expire(self):
            self.function(*self.args)

    monkeypatch.setattr(module, "Timer", ManualTimer, raising=False)
    monkeypatch.setattr(module, "_MAX_REVIEW_SNAPSHOTS", 1, raising=False)
    original, plain = b"protected internal report", b"readable internal report"
    digest = sha256(original).hexdigest()
    sources = []

    def inspect(source, **options):
        return {"source_sha256": sha256(source.getvalue()).hexdigest(), "fields": []}

    def inspect_snapshot(source, *, max_snapshot_bytes, **options):
        assert max_snapshot_bytes >= len(plain)
        return inspect(source, **options), plain

    def prepare(source, output, decisions, *, expected_source_sha256, **options):
        source.seek(0)
        data = source.read()
        assert expected_source_sha256 == sha256(data).hexdigest()
        sources.append(data)
        output.write_bytes(data)

    def start(**kw):
        assert kw["lineage_sha256"] == digest
        return {"operation_id": "job-1"}

    inputs = CustomerDownloadInputs(inspect, prepare, inspect_snapshot=inspect_snapshot)
    choices = CustomerReportChoices(tmp_path / "choices")
    source = BytesIO(original)
    view = inputs.inspect(source, "Report.docx", choices, "tools", tmp_path)
    assert view["source_sha256"] == digest
    ticket = view["input_id"]
    assert len(timers) == 1 and timers[0].interval > 0
    # A second selection remains usable even when the snapshot quota is full.
    concurrent = inputs.inspect(BytesIO(original), "Another report.docx", choices, "tools", tmp_path)
    assert len(timers) == 1
    inputs.discard(concurrent["input_id"])

    def launch(launcher=start):
        return inputs.generate(ticket, {}, None, SimpleNamespace(start=launcher))

    if end == "complete":
        assert launch()["operation_id"] == "job-1"
        assert source.closed and sources == [plain]
    elif end == "expire":
        timers[0].expire()
        assert launch()["operation_id"] == "job-1"
        assert sources == [original]
    elif end == "cancel":
        inputs.discard(ticket)
        with pytest.raises(LookupError):
            launch()
        assert source.closed and not sources
    elif end == "failed":
        def fail(**kwargs):
            raise RuntimeError("Unable to start Word")
        with pytest.raises(RuntimeError, match="Unable to start Word"):
            launch(fail)
        assert not source.closed
        assert launch()["operation_id"] == "job-1"
        assert sources == [plain, original]
    else:
        source.seek(0)
        source.write(b"changed")
        with pytest.raises(ValueError, match="internal report changed"):
            launch()
        assert not sources

    assert timers[0].cancelled
    replacement = inputs.inspect(BytesIO(original), "Report.docx", choices, "tools", tmp_path)
    assert len(timers) == 2
    inputs.discard(replacement["input_id"])


def test_pending_original_is_reclaimed_after_abrupt_backend_exit(tmp_path):
    # Bypass Python finalizers: a killed backend must not leave a private Word original on disk.
    script = """
import os, sys
from contextlib import nullcontext
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from backend.api.routes_customer_download import _inspect
from backend.application.customer_download_inputs import CustomerDownloadInputs
store = CustomerDownloadInputs(lambda f, **options: {"source_sha256": f.read().hex()}, None)
reply = _inspect(SimpleNamespace(data_dir=Path(sys.argv[1])), store, SimpleNamespace(read=lambda *args: {}),
                 "tools", "private.docx", lambda: nullcontext(BytesIO(b"internal")))
assert reply["source_sha256"] == b"internal".hex() and reply["input_id"]
os._exit(0)
"""
    subprocess.run([sys.executable, "-c", script, str(tmp_path)], check=True, timeout=45)
    assert list(tmp_path.iterdir()) == []
