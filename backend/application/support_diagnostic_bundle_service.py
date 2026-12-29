"""Build a privacy-bounded support bundle from packaged runtime diagnostics."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import io
import json
from pathlib import Path
import platform
import re
import sys
import zipfile

from backend.application.office_diagnostic_summary import OFFICE_TRACE_CHANNELS, write_office_views
from backend.shared.office_trace import environment, open_shared, public_fields

_RELEASE_FIELDS = ("release_name", "version", "git_commit", "built_at_utc", "server_sha256")
_LOG_NAME = re.compile(r"connlab\.log(?:\.[1-5])?")
_MAX_LOG_BYTES = 6 * 1024 * 1024


@dataclass(frozen=True)
class DiagnosticBundle:
    filename: str
    content: bytes
    incomplete: bool = False


class SupportDiagnosticBundleService:
    """One export for everyday support, including explicit Office comparisons."""

    def __init__(self, *, logs_dir: Path, release_manifest_path: Path | None = None,
                 logging_warning: str | None = None) -> None:
        self._logging_warning = logging_warning
        self._logs_dir = logs_dir
        self._release_manifest_path = release_manifest_path

    def build_bundle(self) -> DiagnosticBundle:
        created_at = datetime.now(UTC)
        payload = io.BytesIO()
        records, warnings = [], []
        if self._logging_warning:
            warnings.append(self._logging_warning)
        current = False
        included = []
        release = self._read_safe_release_metadata()
        runtime = environment()
        cutoff = created_at - timedelta(days=14)
        if self._release_manifest_path and not release:
            warnings.append("Release manifest unavailable.")
        if runtime.get("frozen") and (runtime.get("manifest_match") is not True
                                      or runtime.get("exe_sha256") != release.get("server_sha256", "").lower()
                                      or runtime.get("git_commit") != release.get("git_commit")):
            warnings.append("Running executable could not be matched with this release.")
        with zipfile.ZipFile(payload, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in self._allowed_log_paths():
                try:
                    if not path.is_file() or path.is_symlink() or path.stat().st_nlink > 1:
                        raise OSError()
                    if path.stat().st_mtime < cutoff.timestamp():
                        continue
                    with open_shared(path) as stream:
                        if path.stat().st_size > _MAX_LOG_BYTES:
                            warnings.append(f"Log truncated to most recent entries ({path.name}).")
                            stream.seek(-_MAX_LOG_BYTES, 2)
                            stream.readline()
                        data = stream.read(_MAX_LOG_BYTES)
                    text = data.decode("utf-8-sig", "replace")
                    if "\ufffd" in text:
                        warnings.append(f"Unreadable characters in {path.name}.")
                    if not text.strip():
                        raise OSError()
                except OSError as exc:
                    warnings.append(f"Log missing, empty or unreadable ({path.name}, {type(exc).__name__}).")
                    continue
                if path.name == "connlab.log":
                    current = True
                archive.writestr(f"logs/{path.name}", _redact_log_text(text, records, warnings))
                included.append(path.name)
            if not included:
                raise ValueError("No readable runtime logs. Check the log folder and retry after running an operation.")
            if not current:
                warnings.append("Only rotated logs were readable.")
            if getattr(sys, "frozen", False) and not any(r.get("backend_id") == runtime.get("backend_id") for r in records):
                warnings.append("No Office evidence from this backend.")
            started = {r.get("diagnostic_run_id") for r in records if r["phase"] == "diagnostics_start"}
            completed = {r.get("diagnostic_run_id") for r in records if r["phase"] == "diagnostics_complete"}
            from backend.application.office_diagnostics import CASES
            results = {}
            for row in records:
                if run := row.get("diagnostic_run_id"):
                    cases = results.setdefault(run, [])
                    if row["phase"] == "case_result":
                        cases.append(row["case_id"])
            if (started != completed or started != results.keys()
                    or any(sorted(cases) != sorted(CASES) for cases in results.values())):
                warnings.append("Incomplete Office runs in retained logs. Check the latest run ID.")
            if records or warnings:
                write_office_views(archive, records, warnings)
            archive.writestr("manifest.json", json.dumps({
                "created_at_utc": created_at.isoformat(),
                "runtime": {"platform": platform.platform(), "python": platform.python_version(),
                            **environment()},
                "release": release, "warnings": warnings, "included_logs": included,
                "log_window_days": 14, "log_directory": public_fields(self._logs_dir),
            }, ensure_ascii=False, indent=2))
        timestamp = created_at.strftime("%Y%m%d_%H%M%S")
        return DiagnosticBundle(filename=f"ConnLab_Diagnostics_{timestamp}.zip",
                                content=payload.getvalue(), incomplete=bool(warnings))

    def _allowed_log_paths(self) -> list[Path]:
        try:
            return sorted((p for p in self._logs_dir.iterdir() if _LOG_NAME.fullmatch(p.name)),
                          key=lambda p: p.name, reverse=True)
        except OSError:
            return []

    def _read_safe_release_metadata(self) -> dict[str, str]:
        path = self._release_manifest_path
        if path is None:
            return {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError, TypeError):
            return {}
        if not isinstance(raw, dict):
            return {}
        return {key: str(raw[key]) for key in _RELEASE_FIELDS if key in raw
                and re.fullmatch(r"[a-zA-Z0-9_:+.-]{1,128}", str(raw[key]))}


# Historical records can contain customer text, full COM messages, pasted requests
# and arbitrary filenames. Parse field boundaries independently of the allowed types.
_PREFIX = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d[,.]\d+ [A-Z]+ \[[\w.]+\] ")
_ASSIGNMENT = re.compile(r"(?<!\S)([A-Za-z_]\w{0,63})=")
_ID = re.compile(r"[a-zA-Z0-9_.-]{1,100}")
_NUMBER = re.compile(r"(?i)[+-]?(?:\d+(?:\.\d+)?|0x[a-f0-9]+)")
_IDENTIFIERS = frozenset("""
    operation_id preview_id attempt_id word_session_id diagnostic_run_id backend_id phase stage event
    operation method error_type error type function field field_key skipped_field version
""".split())
_MEASUREMENTS = frozenset("""
    pid elapsed_ms duration_ms elapsed_seconds hresult errno winerror scode status_code line size_bytes
    file_size bytes mtime_ns pending_saves page_count row length attributes drive_type metadata_errno
    metadata_winerror exit_code background_saves
""".split())
_FLAGS = frozenset("""
    changed verified body_changed matched saved file_exists exists readable is_directory timed_out
    read_only pdf_header
""".split())
_STATES = frozenset("""
    readable unavailable missing matched mismatch verified unchanged changed completed blocked failed
    skipped inconclusive passed cancelled error success pending started running timeout ok
    local network submitted_material working working_copy staged published restored
""".split()) | {"not confirmed", "empty or incomplete", "not readable", "unexpected file format"}
_NESTED = frozenset("frames exceptions diagnostic com paths child_events child_diagnostic".split())
_HASHES = frozenset("sha256 body_sha256 input_sha256 expected_sha256 verified_sha256".split())


def _allowed_scalar(key, value):
    if value is None:
        return key in _MEASUREMENTS | _HASHES | _FLAGS | _IDENTIFIERS
    text = str(value)
    if key in _IDENTIFIERS:
        if re.search(r"(?i)\.(?:doc[xm]?|pdf|xls[xmb]?|zip|txt|csv|sqlite3?|toml)\b", text):
            return False
        if key in ("field", "field_key", "skipped_field"):
            return re.fullmatch(r"[a-z][a-z0-9_]{0,63}", text)
        if key in ("error", "error_type"):
            return re.fullmatch(r"(?:\w+\.)*\w*(?:Error|Exception|Unavailable|_error)", text)
        return _ID.fullmatch(text)
    if key in _MEASUREMENTS:
        return len(text) <= 32 and _NUMBER.fullmatch(text)
    if key in _FLAGS:
        return text.lower() in {"true", "false", "0", "1"}
    if key in _HASHES:
        return re.fullmatch(r"(?i)[a-f0-9]{64}", text)
    if key in {"status", "result", "output", "output_state", "location", "outcome"}:
        return text.lower() in _STATES
    if key == "file_id":
        return re.fullmatch(r"\d+(?::\d+)?", text)
    if key == "file":
        return re.fullmatch(r"[\w.-]+\.py", text)
    if key == "timestamp_utc":
        return re.fullmatch(r"[\dT:+.Z-]{10,40}", text)
    if key == "operating_system":
        return re.fullmatch(r"Windows [\d .()-]+", text, re.I)
    return False


def _generic(record, *, paths=False):
    if isinstance(record, list):
        # Preserve the failure tail as well as the first cause in older long records.
        items = record if len(record) <= 64 else record[:32] + record[-32:]
        return [_generic(item) for item in items if isinstance(item, dict)]
    safe = {}
    for key, value in record.items():
        name = key.lower()
        if isinstance(value, (dict, list)):
            if name in _NESTED or (paths and name in {"target", "staging", "template", "output", "history", "backup"}):
                safe[key] = _generic(value, paths=name == "paths")
        elif _allowed_scalar(name, value):
            safe[key] = value
    return safe


def _text_evidence(line):
    # Ignore free-form descriptions, including interpolated field values and exception messages.
    frame = re.fullmatch(r'\s*File "(?:.*[\\/])?([\w.-]+\.py)", line (\d+), in ([\w<>]+)', line)
    if frame:
        return f"file={frame[1]} line={frame[2]} function={frame[3]}"
    com = re.match(r"\s*(?:pywintypes\.)?com_error:\s*\((-?\d+),", line)
    if com:
        return f"error_type=com_error hresult={com[1]}"
    # A quoted value may itself contain a string that resembles an assignment.
    local_path = re.search(r"(?i)[a-z]:[\\/]|\\\\", line)
    line = re.sub(r'''(?<!\w)(?:"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')''', "<REDACTED>", line)
    markers = [f"{key.lower()}={code}" for key, code in re.findall(r"(?i)\[(WinError|Errno) (\d+)\]", line)]
    previous = None
    for current in _ASSIGNMENT.finditer(line):
        if previous:
            _append_field(markers, previous[1], line[previous.end():current.start()])
        previous = current
    if previous:
        _append_field(markers, previous[1], line[previous.end():])
    if local_path:
        markers.append("<LOCAL_PATH>")
    return " ".join(markers) or "<REDACTED>"


_LAB_RESULTS = {
    "The saved Word value does not match the confirmed value.": "mismatch",
    "Word did not display the confirmed value on reopening.": "mismatch",
    "Could not identify a unique field in the saved Word file.": "missing",
}


def _append_field(markers, key, raw):
    value = raw.strip(" \t,;")
    if key.lower() == "result":
        value = _LAB_RESULTS.get(value, value)
    if key.lower() == "password":
        markers.append("password=<REDACTED>")
    elif _allowed_scalar(key.lower(), value):
        markers.append(f"{key}={value}")


def _valid_office_event(record):
    """Only admit typed records usable by both the summary and the run index."""
    if not isinstance(record, dict) or record.get("schema") != "connlab.office.1":
        return False
    channel, phase = record.get("channel"), record.get("phase")
    if channel not in (*OFFICE_TRACE_CHANNELS, "runtime"):
        return False
    if not isinstance(phase, str) or not _ID.fullmatch(phase):
        return False
    for key in ("operation_id", "preview_id", "attempt_id", "word_session_id", "backend_id",
                "diagnostic_run_id", "case_id"):
        value = record.get(key)
        if value is not None and not (isinstance(value, str) and _ID.fullmatch(value)):
            return False
    if any(key in record and not isinstance(record[key], str) for key in ("status", "word_version", "timestamp_utc")):
        return False
    if phase in ("diagnostics_start", "diagnostics_complete", "case_start", "case_result"):
        if not record.get("diagnostic_run_id"):
            return False
        if phase.startswith("diagnostics_") and channel != "runtime":
            return False
    if phase in ("case_start", "case_result"):
        from backend.application.office_diagnostics import CASES

        case = record.get("case_id")
        if case not in CASES or channel != ("application_form" if case.startswith("A") else "report_preview"):
            return False
        if phase == "case_result" and record.get("status") not in (
                "passed", "failed", "skipped", "inconclusive", "cancelled", "unavailable"):
            return False
    for artifact in record.values():
        if not isinstance(artifact, dict):
            continue
        digest = artifact.get("body_sha256")
        if digest is not None and (not isinstance(digest, str) or not _allowed_scalar("body_sha256", digest)):
            return False
        lab = artifact.get("lab_fields", {})
        if not isinstance(lab, dict) or not all(isinstance(state, str) for state in lab.values()):
            return False
    return True


def _redact_log_text(text, records, warnings):
    lines = []
    for line in text.split("\n"):
        line = line.rstrip("\r")
        if not line:
            continue
        prefix = _PREFIX.match(line)
        safe = prefix.group() if prefix else ""
        payload = line[len(safe):]
        # Browser text (including stack and page) is user-controlled even if it looks like JSON.
        if "[connlab.frontend]" in line or re.search(r"\bfrontend_error\b", line):
            kind = re.match(r"(?:\[connlab\.frontend\] )?frontend_error kind=(window_error|unhandled_rejection)(?:\s|$)", payload)
            lines.append(safe + (f"frontend_error kind={kind[1]}" if kind else "<REDACTED>"))
            continue
        captured = re.match(r"INFO\s+connlab\.office:office_trace\.py:\d+\s+", line)
        if safe.endswith("[connlab.office] ") or captured:
            try:
                record = json.loads(line[captured.end():] if captured else payload)
                if _valid_office_event(record):
                    item = public_fields(record)
                    lines.append(safe + json.dumps(item, ensure_ascii=False))
                    records.append(item)
                    continue
            except (ValueError, RecursionError):
                pass
            if "Malformed Office evidence." not in warnings:
                warnings.append("Malformed Office evidence.")
            lines.append(safe + "<REDACTED>")
            continue
        _, start, tail = payload.partition("{")
        if start:
            try:
                record = json.loads(start + tail)
                if isinstance(record, dict):
                    lines.append(safe + json.dumps(_generic(record), ensure_ascii=False))
                    continue
            except (ValueError, RecursionError):
                pass
        lines.append(safe + _text_evidence(payload))
    return "\n".join(lines) + "\n"
