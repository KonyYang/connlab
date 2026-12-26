"""Operation-local, non-blocking evidence for Office calls. No document contents."""
from __future__ import annotations

import io
import json
import logging
import os
import platform
import re
import struct
import sys
import tempfile
import traceback
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from functools import lru_cache
from hashlib import file_digest, sha256
from pathlib import Path
from time import perf_counter
from uuid import uuid4
from zipfile import ZipFile

from backend.shared.operation_diagnostics import context_payload

_context = ContextVar("office_trace", default={})
_logger = logging.getLogger("connlab.office")
_BACKEND_ID = uuid4().hex
# The schema is also applied when reading older log files for export. No free text or secrets.
_PUBLIC = frozenset("""
    HRESULT action add_to_recent_files artifact assigned_personnel attempt_id available backend_id
    background_saves backup before binding body_changed body_sha256 builder call call_style
    cancel_requested candidate_document_sha256 candidate_source case_id changed changed_rows
    changes_requested channel checks cleanup closed compose control control_id control_type controls
    count cwd date_format date_storage diagnostic_run_id document_pid duration_ms elapsed_ms
    environment environment_error errno error error_code error_type estimated_completion_date exe_error
    exe_sha256 executable exists exited expected_sha256 failure failure_type field field_key file
    file_exists file_id file_size fingerprint first_failure form_status frames frozen
    full_date_matches_display full_date_present git_commit hresult input_id input_sha256 lab lab_fields
    lab_read_error length location locked locked_control manifest_match matched matches metadata_errno
    metadata_error metadata_winerror method mode mtime_ns named_stage network new_processes
    open_password_mode opened operation operation_id option original_preserved outcome output
    output_state owned_pid package_match page_count path_id pdf_header pdf_sha256 pending_saves phase
    pid placeholder plan_status preview_composition_mode preview_id preview_output_policy probe
    proc_pid project_leader property protected publication python range_start read_only readable reason
    receipt_only received_date recopy recovery remaining render rendered_input_sha256 replan replayed
    requested requested_fields requested_read_only resource restore_previous restored result row
    same_file same_path sample_condition save_changes save_method saved schema scode sha256 size_bytes
    skip_rows skipped source source_document_sha256 source_mode stage stage_sha256 state state_error
    status status_code target temp timestamp_utc timing timing_count timing_ms tracked unchanged
    validate verified_paths verified_sha256 wait_policy windows winerror word_bits word_build
    word_changed word_environment word_lifecycle_policy word_match word_pid word_session_id
    process_cleanup verification log_directory word_version word_window_pid working working_dir_policy
""".split())


def policy(key, default=None):
    return _context.get().get(key, default)


@contextmanager
def trace_scope(**fields):
    token = _context.set({**_context.get(), **fields})
    try:
        yield
    finally:
        _context.reset(token)


def _path_info(path):
    normalized = os.path.normcase(os.path.abspath(path))
    return {"path_id": sha256(normalized.encode("utf-8", "replace")).hexdigest()[:20],
            "length": len(normalized), "network": normalized.startswith("\\\\")}


def open_shared(path):
    if os.name != "nt":
        return path.open("rb")
    import ctypes
    import msvcrt
    import pywintypes
    import win32con
    import win32file

    share = win32con.FILE_SHARE_READ | win32con.FILE_SHARE_WRITE | win32con.FILE_SHARE_DELETE
    try:
        handle = win32file.CreateFile(str(path), win32con.GENERIC_READ, share, None,
                                      win32con.OPEN_EXISTING, win32con.FILE_ATTRIBUTE_NORMAL, None)
    except pywintypes.error as exc:
        raise ctypes.WinError(exc.winerror) from exc
    try:
        descriptor = msvcrt.open_osfhandle(int(handle), os.O_RDONLY | os.O_BINARY)
    except BaseException:
        handle.Close()
        raise
    handle.Detach()
    return os.fdopen(descriptor, "rb")


def snapshot(path, *, kind="docx", inspect_bytes=None):
    """One shared handle, closed before decompression or inspection. Never an authorization."""
    result = {"exists": None, "readable": False}
    try:
        path = Path(path)
        result.update(_path_info(path))
        with open_shared(path) as stream:
            info = os.fstat(stream.fileno())
            result.update(exists=True, size_bytes=info.st_size, mtime_ns=info.st_mtime_ns,
                          file_id=f"{info.st_dev}:{info.st_ino}")
            data = stream.read()
        result.update(readable=True, sha256=sha256(data).hexdigest())
        if kind == "pdf":
            result["pdf_header"] = data.startswith(b"%PDF-")
        elif kind == "docx":
            with ZipFile(io.BytesIO(data)) as package:
                result["body_sha256"] = sha256(package.read("word/document.xml")).hexdigest()
        if inspect_bytes:
            result.update(inspect_bytes(data))
    except Exception as exc:
        if isinstance(exc, FileNotFoundError):
            result["exists"] = False
        elif result["exists"] is None:
            try:
                path.stat()
                result["exists"] = True
            except Exception:
                pass
        result.update(error=type(exc).__name__, errno=getattr(exc, "errno", None),
                      winerror=getattr(exc, "winerror", None))
    return result


def word_info(word):
    result = {}
    for name in ("Version", "Build"):
        try:
            result["word_" + name.lower()] = str(getattr(word, name))
        except Exception:
            pass
    try:
        with (Path(str(word.Path)) / "WINWORD.EXE").open("rb") as stream:
            stream.seek(60)
            stream.seek(struct.unpack("<I", stream.read(4))[0] + 4)
            result["word_bits"] = {0x14c: 32, 0x8664: 64, 0xaa64: 64}.get(
                struct.unpack("<H", stream.read(2))[0])
    except Exception:
        result["word_bits"] = None
    return result


@lru_cache(maxsize=1)
def _identity():
    exe = Path(sys.executable)
    identity = dict(pid=os.getpid(), backend_id=_BACKEND_ID, executable=_path_info(exe), windows=platform.version(),
                    python=platform.python_version(), frozen=bool(getattr(sys, "frozen", False)))
    try:
        with open_shared(exe) as stream:
            identity["exe_sha256"] = file_digest(stream, "sha256").hexdigest()
    except OSError as exc:
        identity["exe_error"] = type(exc).__name__
    try:
        path = Path(getattr(sys, "_MEIPASS", exe.parent / "_internal")) / "release_manifest.json" if identity["frozen"] else Path(
            os.environ["CONNLAB_RELEASE_MANIFEST_PATH"])
        manifest = json.loads(path.read_text(encoding="utf-8-sig"))
        commit = manifest.get("git_commit")
        if re.fullmatch("[a-fA-F0-9]{7,64}", str(commit)):
            identity["git_commit"] = commit
        identity["manifest_match"] = manifest["server_sha256"].lower() == identity.get("exe_sha256")
    except (KeyError, OSError, TypeError, ValueError, AttributeError):
        identity["manifest_match"] = None
    return identity


def environment():
    try:
        return {**_identity(), "cwd": _path_info(Path.cwd()), "temp": _path_info(tempfile.gettempdir())}
    except Exception as exc:
        return {"pid": os.getpid(), "environment_error": type(exc).__name__}


def error_info(exc):
    result = {"error": type(exc).__name__}
    for key in ("errno", "winerror", "hresult"):
        value = getattr(exc, key, None)
        if isinstance(value, int):
            result[key] = value
    info = getattr(exc, "excepinfo", None)
    if isinstance(info, tuple) and len(info) >= 6 and isinstance(info[5], int):
        result["scode"] = info[5]
    result["frames"] = [f"{Path(frame.filename).name}:{frame.lineno}:{frame.name}"
                        for frame in traceback.extract_tb(exc.__traceback__)[-12:]]
    return result


_BUSINESS_FIELDS = {"lab", "received_date", "estimated_completion_date", "project_leader",
                    "assigned_personnel", "sample_condition"}


def public_fields(value, key=""):
    if isinstance(value, dict):
        return {k: public_fields(v, k) for k, v in value.items() if k in _PUBLIC
                and (k not in _BUSINESS_FIELDS or
                     (key == "controls" and isinstance(v, dict)) or
                     (key == "lab_fields" and v in ("matched", "mismatch", "missing")))}
    if isinstance(value, (tuple, list)):
        items = value if len(value) <= 64 else [*value[:32], *value[-32:]]
        return [public_fields(v, key) for v in items]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, Path):
        return _path_info(value)
    if isinstance(value, BaseException):
        return error_info(value)
    # Only machine identifiers and enumerated state belong here. Never stringify COM objects.
    if isinstance(value, str):
        if key == "output_state":
            return value if value in ("missing", "readable", "not readable", "empty or incomplete",
                                     "unexpected file format") else "<REDACTED>"
        if key in ("source", "target", "working", "temp", "cwd", "executable", "file") and value not in (
                "current", "verified_artifact"):
            return "<REDACTED>"
        if key in ("field", "field_key", "changed", "unchanged", "requested_fields", "skipped"):
            return value if re.fullmatch(r"[a-z][a-z0-9_]{0,63}", value) else "<REDACTED>"
        if (re.fullmatch(r"[A-Za-z0-9_.:+<>-]{1,160}", value)
                and not re.search(r"(?i)\.(?:docx?|pdf|xls[xmb]?|zip|txt|csv)\b", value)):
            return value
    return "<REDACTED>"


def event(name, **fields):
    try:
        scope = _context.get()
        record = public_fields({
            "channel": "application_form", "operation_id": context_payload().get("operation_id"),
            **scope, "phase": name, **fields, "backend_id": _BACKEND_ID, "schema": "connlab.office.1",
            "timestamp_utc": datetime.now(UTC).isoformat(), "pid": os.getpid(),
        })
        _logger.info(json.dumps(record, ensure_ascii=True, separators=(",", ":")))
        if scope.get("observer"):
            scope["observer"](record)
    except Exception:
        # Evidence is secondary to the first Office or publication error.
        return


@contextmanager
def phase(name, **fields):
    start = perf_counter()
    event(name, **{**fields, "status": "started"})
    try:
        yield
    except BaseException as exc:
        try:
            if hasattr(exc, "__dict__"):
                exc.__dict__.setdefault("_office_phase", name)
            event(name, **{**fields, **error_info(exc), "status": "failed",
                           "elapsed_ms": round((perf_counter() - start) * 1000, 2)})
        except Exception:
            pass
        raise
    else:
        event(name, **{**fields, "status": "passed", "elapsed_ms": round((perf_counter() - start) * 1000, 2)})
