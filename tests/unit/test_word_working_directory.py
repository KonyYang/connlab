"""Word jobs use user Temp without moving application-wide scratch or durable output."""
import ctypes
import os
from pathlib import Path
import stat
import tempfile
from types import SimpleNamespace

import pytest

from backend.infrastructure.files.recoverable_output_publisher import require_safe_output_path
from backend.infrastructure.office.compatibility_probes import comparison_root
from backend.infrastructure.office.report_authoring.visual_preview import WordReportPreview
from backend.shared.office_trace import trace_scope
from tests.unit.test_project_file_generation_staging import application_service

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows user Temp selection")


@pytest.fixture
def roots(tmp_path, monkeypatch):
    local = tmp_path / "private-user"
    user = local / "Temp"
    user.mkdir(parents=True)
    process = tmp_path / "process"
    process.mkdir()
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    for key in ("TMP", "TEMP"):
        monkeypatch.setenv(key, str(process))
    monkeypatch.setattr(tempfile, "tempdir", str(process))
    yield process, user
    assert tempfile.tempdir == os.environ["TMP"] == os.environ["TEMP"] == str(process)
    assert not list(process.iterdir())


def test_staged_word_uses_user_temp_without_moving_stage_or_publishing(tmp_path, roots):
    process, user = roots
    service, target, calls = application_service(tmp_path)
    context = service.prepare_staging("P1", path_guard=require_safe_output_path)
    stage = tmp_path / "stage"
    stage.mkdir()
    records = []
    with trace_scope(observer=records.append):
        result = service.generate_staged(context, stage_dir=stage, target_name=target.name,
                                         path_guard=require_safe_output_path)
    assert result.path == stage / target.name and result.path.read_bytes() == b"staged Word"
    assert calls and target.read_bytes() == b"original Word"
    assert not list(user.iterdir())
    assert next(r for r in records if r["phase"] == "working_copy")["working_dir_policy"] == "user_temp"
    assert next(r for r in records if r["phase"] == "working_root")["working"]["path_id"]
    assert "private-user" not in str(records)


def test_preview_keeps_identical_candidate_and_two_distinct_diagnostic_roots(roots):
    process, user = roots
    seen, records = [], []

    def export(source, target, **kwargs):
        assert source.parent == target.parent and source.read_bytes() == b"same candidate"
        seen.append(source.parent)
        raise ValueError("controlled failure")

    def preview(**scope):
        with trace_scope(observer=records.append, **scope), pytest.raises(ValueError):
            WordReportPreview(exporter=export).render(b"same candidate", review={})

    preview()
    preview(diagnostic_run_id="probe", case_id="P4", work_root=None, working_dir_policy="default")
    preview(diagnostic_run_id="probe", case_id="P5", work_root=comparison_root(), working_dir_policy="user_temp")
    assert [path.parent for path in seen] == [user, process, user]
    assert len(set(seen)) == 3 and not any(path.exists() for path in seen)
    rows = [r for r in records if r["phase"] == "rendered_input"]
    assert [r["working_dir_policy"] for r in rows] == ["user_temp", "default", "user_temp"]
    assert len({r["rendered_input_sha256"] for r in rows}) == 1
    assert "private-user" not in str(records)


@pytest.mark.parametrize("unsafe", ["missing", "relative", "parent", "mapped", "redirect", "denied"])
def test_unsafe_or_unavailable_user_temp_stops_before_word(tmp_path, roots, monkeypatch, unsafe):
    process, user = roots
    service, target, calls = application_service(tmp_path)
    context = service.prepare_staging("P1", path_guard=require_safe_output_path)
    stage = tmp_path / "stage"
    stage.mkdir()
    if unsafe == "missing":
        user.rmdir()
    elif unsafe == "relative":
        monkeypatch.setenv("LOCALAPPDATA", "relative")
    elif unsafe == "parent":
        monkeypatch.setenv("LOCALAPPDATA", str(user / ".."))
    elif unsafe == "mapped":
        monkeypatch.setattr(ctypes.windll.kernel32, "GetDriveTypeW", lambda drive: 4)
    elif unsafe == "redirect":
        original = Path.lstat
        monkeypatch.setattr(Path, "lstat", lambda p: SimpleNamespace(
            st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT) if p == user.parent else original(p))
    else:
        original = tempfile.mkdtemp

        def denied(*args, **kwargs):
            if Path(kwargs.get("dir") or args[2]) == user:
                raise PermissionError(13, "denied", str(user))
            return original(*args, **kwargs)

        monkeypatch.setattr(tempfile, "mkdtemp", denied)

    records = []
    with trace_scope(observer=records.append):
        with pytest.raises(ValueError, match="Word working directory") as error:
            service.generate_staged(context, stage_dir=stage, target_name=target.name,
                                    path_guard=require_safe_output_path)
        with pytest.raises(ValueError, match="working_directory"):
            WordReportPreview(exporter=lambda *a, **kw: calls.append("export")).render(b"copy", review={})
    assert not calls and not list(stage.iterdir()) and target.read_bytes() == b"original Word"
    assert "private-user" not in str(error.value) + str(records)
    failures = [r for r in records if r["phase"] == "working_directory" and r["status"] == "failed"]
    assert len(failures) == 2
    if unsafe == "denied":
        assert all(row["errno"] == 13 for row in failures)
    else:
        assert comparison_root() is None
    if unsafe == "missing":
        assert not user.exists()


def test_comparison_revalidates_selected_root_and_skips_equivalent_locations(roots, monkeypatch):
    process, user = roots
    selected = comparison_root()
    assert selected == user
    with monkeypatch.context() as override:
        override.setattr(tempfile, "tempdir", str(user))
        assert comparison_root() is None

    user.rmdir()
    with trace_scope(diagnostic_run_id="probe", case_id="P5", work_root=selected,
                     working_dir_policy="user_temp"):
        with pytest.raises(ValueError, match="working_directory"):
            WordReportPreview(exporter=lambda *a, **kw: pytest.fail("Unexpected export")).render(b"doc", review={})
    assert not user.exists()
