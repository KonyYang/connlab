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
