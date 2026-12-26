import io
import json
import zipfile
from pathlib import Path

from backend.application.support_diagnostic_bundle_service import (
    SupportDiagnosticBundleService,
)


def test_bundle_contains_only_redacted_logs_and_safe_release_metadata(tmp_path: Path) -> None:
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir()
    (logs_dir / "connlab.log").write_text(
        "failure at C:\\Users\\White\\Project Folder\\without-extension\n"
        "password=hunter2\n"
        '\"token\": \"json-secret\"\n',
        encoding="utf-8",
    )
    (logs_dir / "connlab.log.1").write_text("previous run\n", encoding="utf-8")
    (logs_dir / "database.sqlite3").write_text("not allowed", encoding="utf-8")
    (logs_dir / "connlab.log.private").write_text("not allowed", encoding="utf-8")
    release_manifest = tmp_path / "release_manifest.json"
    release_manifest.write_text(
        json.dumps(
            {
                "release_name": "ConnLab_Web_20260825_v0.1.0",
                "version": "0.1.0",
                "git_commit": "abc123",
                "built_at_utc": "2026-08-25T12:00:00Z",
                "unexpected_secret": "must not leak",
            }
        ),
        encoding="utf-8",
    )

    bundle = SupportDiagnosticBundleService(
        logs_dir=logs_dir,
        release_manifest_path=release_manifest,
    ).build_bundle()

    with zipfile.ZipFile(io.BytesIO(bundle.content)) as archive:
        assert sorted(archive.namelist()) == [
            "logs/connlab.log",
            "logs/connlab.log.1",
            "manifest.json",
        ]
        exported_log = archive.read("logs/connlab.log").decode("utf-8")
        exported_manifest = json.loads(archive.read("manifest.json"))

    assert "C:\\Users\\White" not in exported_log
    assert "Project Folder" not in exported_log
    assert "hunter2" not in exported_log
    assert "json-secret" not in exported_log
    assert "<LOCAL_PATH>" in exported_log
    assert "password=<REDACTED>" in exported_log
    assert exported_manifest["release"]["git_commit"] == "abc123"
    assert "unexpected_secret" not in exported_manifest["release"]
    assert bundle.filename.startswith("ConnLab_Diagnostics_")


def test_bundle_preserves_fields_after_redacted_path(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "connlab.log").write_text(
        'failure {"path": "C:\\\\Users\\\\Private\\\\Fee Secret.xls", "winerror": 5, "operation_id": "op-123"}\n'
        'target=C:\\Users\\Private\\Fee Secret.xls winerror=32 stage=archive_old_file\n', encoding="utf-8")
    bundle = SupportDiagnosticBundleService(logs_dir=logs).build_bundle()
    with zipfile.ZipFile(io.BytesIO(bundle.content)) as archive:
        text = archive.read("logs/connlab.log").decode()
    assert "Fee Secret" not in text and "Private" not in text
    assert '"winerror": 5' in text and '"operation_id": "op-123"' in text
    assert "winerror=32 stage=archive_old_file" in text


def test_office_text_and_json_evidence_survives_export_without_private_values(tmp_path):
    markers = dict(operation_id="op-1", preview_id="pv-2", attempt_id="at-3", word_session_id="wd-4",
                   diagnostic_run_id="run-5", phase="after_close", stage="publish", method="ExportAsFixedFormat",
                   status="readable", result="mismatch", output="readable", error_type="PermissionError",
                   errno=13, winerror=5, HRESULT="0x80070005", elapsed_ms=123.5, duration_ms=7,
                   pending_saves=0, file_exists=True, file_size=2048, mtime_ns=987654321,
                   file_id="12:321", sha256="a" * 64, body_sha256="b" * 64, page_count=3, field="received_date")
    text = (r'Word output after close method=ExportAsFixedFormat path=C:\客户\Private dir\preview.pdf output=readable' "\n"
            r'Word output before close path=\\corp\Private share\preview.pdf output=empty or incomplete pending_saves=1' "\n"
            r"Application Form Section 2 location=submitted_material path=C:\业务\Private form.docx "
            r"field=received_date confirmed='x operation_id=Private status=matched' read_back='Private' result=mismatch" "\n"
            r'Application Form publishing operation=op-1 stage=C:\Private data target="D:\Private\result.docx" '
            r'backup=\\corp\Private share\form.docx sha256=' + "a" * 64 + "\n"
            "pywintypes.com_error: (-2147024891, 'Private text', None, None)\n"
            '  File "C:\\Users\\Private\\backend\\module.py", line 103, in save\n'
            "OSError: [WinError 32] Private document\n"
            "password=Private token=Private Authorization: Bearer Private\n"
            + "Private" * 1500 + " " + " ".join(f"{k}={v}" for k, v in markers.items()) + "\n")
    (tmp_path / "connlab.log.1").write_text(text, encoding="utf-8")
    (tmp_path / "connlab.log").write_text(json.dumps({
        **markers, "token": "Private", "password": "Private", "customer": "Private",
        "diagnostic": {"exceptions": [{"message": "Private"}] * 70 + [{"winerror": 32}]},
    }), encoding="utf-8")
    bundle = SupportDiagnosticBundleService(logs_dir=tmp_path).build_bundle()
    with zipfile.ZipFile(io.BytesIO(bundle.content)) as archive:
        rows = archive.read("logs/connlab.log.1").decode().splitlines()
        structured = json.loads(archive.read("logs/connlab.log"))
        all_data = b"".join(archive.read(name) for name in archive.namelist()).decode("utf-8")
    assert not any(s in all_data for s in ("Private", "客户", "业务", "corp", "preview.pdf", "result.docx"))
    assert "method=ExportAsFixedFormat" in rows[0] and "output=readable" in rows[0]
    assert "output=empty or incomplete pending_saves=1" in rows[1]
    assert "field=received_date" in rows[2] and "result=mismatch" in rows[2]
    assert "sha256=" + "a" * 64 in rows[3]
    assert "-2147024891" in rows[4] and "module.py" in rows[5] and "103" in rows[5]
    assert "winerror=32" in rows[6]
    for key, value in markers.items():
        assert f"{key}={value}" in rows[-1]
        assert structured[key] == value
    assert structured["diagnostic"]["exceptions"][-1]["winerror"] == 32


def test_frontend_error_text_cannot_supply_evidence_even_as_json(tmp_path):
    prefix = "2026-12-26 01:02:03,456 ERROR [connlab.frontend] "
    (tmp_path / "connlab.log").write_text(
        prefix + "frontend_error kind=window_error page=/test message=Unable to load project "
        "field=AcmeConfidential error=SecretA stack=\n"
        'frontend_error kind=unhandled_rejection message=foo stack={"error":"CustomerA"}\n'
        + prefix + '{"error":"CustomerA","schema":"connlab.office.1","phase":"save"}\n',
        encoding="utf-8",
    )
    bundle = SupportDiagnosticBundleService(logs_dir=tmp_path).build_bundle()
    with zipfile.ZipFile(io.BytesIO(bundle.content)) as archive:
        payload = b"".join(archive.read(name) for name in archive.namelist())
        assert all(value not in payload for value in (b"AcmeConfidential", b"SecretA", b"CustomerA"))
        assert b"kind=window_error" in payload and b"kind=unhandled_rejection" in payload


def test_legacy_saved_lab_reasons_are_mapped_without_arbitrary_text(tmp_path):
    reasons = ["The saved Word value does not match the confirmed value.",
               "Word did not display the confirmed value on reopening.",
               "Could not identify a unique field in the saved Word file.",
               "Untrusted text about the confirmed value."]
    (tmp_path / "connlab.log").write_text("".join(
        f"Application Form Section 2 field=received_date read_back='Private' result={reason}\n"
        for reason in reasons), encoding="utf-8")
    bundle = SupportDiagnosticBundleService(logs_dir=tmp_path).build_bundle()
    with zipfile.ZipFile(io.BytesIO(bundle.content)) as archive:
        log = archive.read("logs/connlab.log").decode()
        assert log.count("result=mismatch") == 2 and log.count("result=missing") == 1
        assert "Private" not in log and "Untrusted" not in log


def test_assignments_in_unquoted_legacy_paths_never_export_filenames(tmp_path):
    (tmp_path / "connlab.log").write_text(
        r"Application Form Section 2 location=working path=C:\Customers\Site field=PrivateClient.docx field=received_date" "\n"
        r"Word output after close method=ExportAsFixedFormat path=\\pub\Cases\Project Name error=PrivateProject.pdf output=readable",
        encoding="utf-8")
    bundle = SupportDiagnosticBundleService(logs_dir=tmp_path).build_bundle()
    with zipfile.ZipFile(io.BytesIO(bundle.content)) as archive:
        data = archive.read("logs/connlab.log")
    assert b"Private" not in data and b"field=received_date" in data and b"output=readable" in data


def test_malformed_office_events_are_partial_without_losing_valid_evidence(tmp_path):
    prefix = "2026-12-26 01:02:03,456 INFO [connlab.office] "
    good = dict(channel="application_form", schema="connlab.office.1", phase="after_save", status="failed")
    malformed = [dict(good, phase="case_result"), dict(good, channel=["application_form"]),
                 dict(good, phase=[]), dict(good, status={}), dict(good, diagnostic_run_id={}),
                 dict(good, operation_id=[]), dict(good, word_version=[]),
                 dict(good, artifact={"readable": True, "lab_fields": {"lab": []}}),
                 dict(good, phase="case_result", case_id="P99", diagnostic_run_id="fake"),
                 dict(good, schema=[]), {"phase": "save", "schema": "connlab.office.1"}, []]
    (tmp_path / "connlab.log").write_text("".join(prefix + json.dumps(row) + "\n"
        for row in [*malformed, good]), encoding="utf-8")
    bundle = SupportDiagnosticBundleService(logs_dir=tmp_path).build_bundle()
    with zipfile.ZipFile(io.BytesIO(bundle.content)) as archive:
        assert bundle.incomplete and json.loads(archive.read("manifest.json"))["warnings"]
        assert json.loads(archive.read("application-form-trace.jsonl")) == good
        assert json.loads(archive.read("compatibility-results.json")) == []
