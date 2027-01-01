from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import pytest

from scripts.pytest_artifacts import start_run


REPOSITORY = Path(__file__).resolve().parents[2]


def fixture_checkout(checkout: Path, source: str | None = None) -> Path:
    checkout.mkdir()
    shutil.copyfile(REPOSITORY / "conftest.py", checkout / "conftest.py")
    (checkout / "scripts").mkdir()
    shutil.copyfile(REPOSITORY / "scripts/pytest_artifacts.py", checkout / "scripts/pytest_artifacts.py")
    (checkout / "backend/shared").mkdir(parents=True)
    (checkout / "backend/__init__.py").write_text("",encoding="utf-8")
    (checkout / "backend/shared/__init__.py").write_text("",encoding="utf-8")
    shutil.copyfile(REPOSITORY / "backend/shared/runtime_environment.py", checkout / "backend/shared/runtime_environment.py")
    (checkout / "test_fixture.py").write_text(
        source or "from pathlib import Path\n"
        "def test_location(tmp_path):\n"
        "    Path('location.txt').write_text(str(tmp_path), encoding='utf-8')\n",
        encoding="utf-8",
    )
    return checkout


def run_pytest_fixture(tmp_path: Path, *, explicit: bool = False) -> tuple[subprocess.CompletedProcess, Path, Path]:
    checkout = fixture_checkout(tmp_path / "checkout")
    root = tmp_path / "managed"
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    if explicit:
        command.extend(["--basetemp", str(tmp_path / "explicit")])
    environment = {**os.environ, "CONNLAB_PYTEST_ARTIFACT_ROOT": str(root), "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
    # This compatibility probe deliberately invokes pytest outside the official QA launcher.
    environment.pop("CONNLAB_QA_MIN_FREE_BYTES", None)
    result = subprocess.run(command, cwd=checkout, env=environment, capture_output=True, text=True, timeout=30)
    return result, checkout, root


def test_direct_pytest_manages_a_unique_finished_run(tmp_path: Path) -> None:
    result, checkout, root = run_pytest_fixture(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    actual = Path((checkout / "location.txt").read_text(encoding="utf-8"))
    assert actual.is_relative_to(root)
    runs = list(root.glob("run-*"))
    assert len(runs) == 1
    assert json.loads((runs[0] / ".finished.json").read_text(encoding="utf-8"))["ended_at"] > 0


def test_explicit_basetemp_does_not_initialize_or_sweep_managed_storage(tmp_path: Path) -> None:
    result, checkout, root = run_pytest_fixture(tmp_path, explicit=True)
    assert result.returncode == 0, result.stdout + result.stderr
    actual = Path((checkout / "location.txt").read_text(encoding="utf-8"))
    assert actual.is_relative_to(tmp_path / "explicit")
    assert not root.exists()


def age_finished_run(root: Path) -> Path:
    run = start_run(root)
    run.scratch.mkdir()
    (run.scratch / "payload.txt").write_text("disposable", encoding="utf-8")
    run.finish()
    finished = run.scratch.parent / ".finished.json"
    value = json.loads(finished.read_text(encoding="utf-8"))
    old = time.time() - 9 * 86400
    value["ended_at"] = old
    finished.write_text(json.dumps(value), encoding="utf-8")
    for path in sorted(run.scratch.parent.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        assert not path.is_symlink()
        os.utime(path, (old, old))
    os.utime(run.scratch.parent, (old, old))
    return run.scratch.parent


def test_automatic_retention_removes_only_owned_old_payloads(tmp_path: Path) -> None:
    root = tmp_path / "managed"
    old = age_finished_run(root)
    evidence = root / "retained-acceptance.txt"
    evidence.write_text("keep", encoding="utf-8")
    checkout = fixture_checkout(tmp_path / "checkout")
    environment = {**os.environ, "CONNLAB_PYTEST_ARTIFACT_ROOT": str(root), "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
    result = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
                            cwd=checkout, env=environment, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    assert not old.exists()
    assert evidence.read_text(encoding="utf-8") == "keep"


def test_cleanup_diagnostics_do_not_fail_the_test_session(tmp_path: Path) -> None:
    root = tmp_path / "managed"
    old = age_finished_run(root)
    (old / ".finished.json").write_text("not JSON", encoding="utf-8")
    checkout = fixture_checkout(tmp_path / "checkout")
    environment = {**os.environ, "CONNLAB_PYTEST_ARTIFACT_ROOT": str(root), "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
    result = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
                            cwd=checkout, env=environment, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Preserved" in result.stderr
    assert old.exists()


def test_two_real_pytest_processes_do_not_clear_each_others_scratch(tmp_path: Path) -> None:
    root = tmp_path / "managed"
    first = fixture_checkout(tmp_path / "first", """
from pathlib import Path
import time
def test_hold(tmp_path):
    payload = tmp_path / 'keep.txt'
    payload.write_text('keep', encoding='utf-8')
    Path('location.txt').write_text(str(tmp_path), encoding='utf-8')
    deadline = time.monotonic() + 15
    while not Path('release').exists():
        assert time.monotonic() < deadline
        time.sleep(.02)
    assert payload.read_text(encoding='utf-8') == 'keep'
""")
    second = fixture_checkout(tmp_path / "second")
    environment = {**os.environ, "CONNLAB_PYTEST_ARTIFACT_ROOT": str(root), "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    process = subprocess.Popen(command, cwd=first, env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 10
        while not (first / "location.txt").exists():
            assert process.poll() is None
            assert time.monotonic() < deadline
            time.sleep(.02)
        one = Path((first / "location.txt").read_text(encoding="utf-8"))
        result = subprocess.run(command, cwd=second, env=environment, capture_output=True, text=True, timeout=15)
        assert result.returncode == 0, result.stdout + result.stderr
        two = Path((second / "location.txt").read_text(encoding="utf-8"))
        assert one != two
        assert one.is_relative_to(root) and two.is_relative_to(root)
        assert (one / "keep.txt").read_text(encoding="utf-8") == "keep"
    finally:
        (first / "release").touch()
        stdout, stderr = process.communicate(timeout=20)
    assert process.returncode == 0, stdout + stderr
    assert len(list(root.glob("run-*/.finished.json"))) == 2


def test_cleaner_cli_defaults_to_preview_and_applies_only_with_delete(tmp_path: Path) -> None:
    root = tmp_path / "managed"
    old = age_finished_run(root)
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    keep = legacy / "evidence.txt"
    keep.write_text("keep", encoding="utf-8")
    command = [sys.executable, str(REPOSITORY / "scripts/clean_tmp.py"), "--root", str(root)]
    preview = subprocess.run(command, capture_output=True, text=True, timeout=15)
    assert preview.returncode == 0
    assert "1 eligible, 0 deleted" in preview.stdout
    assert old.exists()
    applied = subprocess.run([*command, "--delete"], capture_output=True, text=True, timeout=15)
    assert applied.returncode == 0
    assert "1 eligible, 1 deleted" in applied.stdout
    assert not old.exists()
    refused = subprocess.run([*command[:-1], str(legacy), "--delete"], capture_output=True, text=True, timeout=15)
    assert refused.returncode == 0
    assert "WARNING" in refused.stderr
    assert keep.read_text(encoding="utf-8") == "keep"


def test_portable_fixture_keeps_path_budget_when_artifact_root_is_long(tmp_path: Path) -> None:
    checkout = fixture_checkout(tmp_path / "checkout", """
from pathlib import Path

def test_portable_location(portable_tmp_path):
    payload = portable_tmp_path / ("资料-" + "x" * 150 + ".txt")
    assert len(str(payload)) < 260
    payload.write_text("isolated", encoding="utf-8")
    Path("location.txt").write_text(str(portable_tmp_path), encoding="utf-8")

def test_next_case_has_fresh_scratch(portable_tmp_path):
    assert list(portable_tmp_path.iterdir()) == []
    Path("next-location.txt").write_text(str(portable_tmp_path), encoding="utf-8")
""")
    root = tmp_path / ("long-artifact-evidence-" + "e" * 40)
    environment = {**os.environ, "CONNLAB_PYTEST_ARTIFACT_ROOT": str(root),
                   "PYTHONPATH": str(REPOSITORY), "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
    result = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
                            cwd=checkout, env=environment, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    actual = Path((checkout / "location.txt").read_text(encoding="utf-8"))
    assert not actual.is_relative_to(root)
    assert actual != Path((checkout / "next-location.txt").read_text(encoding="utf-8"))
    assert (actual / ("资料-" + "x" * 150 + ".txt")).read_text(encoding="utf-8") == "isolated"
    assert (actual.parent.parent / ".finished.json").is_file()
    assert len(list(root.glob("run-*/.finished.json"))) == 1


def test_portable_fixture_honors_explicit_caller_owned_basetemp(tmp_path: Path) -> None:
    checkout = fixture_checkout(tmp_path / "checkout", """
from pathlib import Path

def test_portable_location(portable_tmp_path):
    Path("location.txt").write_text(str(portable_tmp_path), encoding="utf-8")
""")
    explicit = tmp_path / "explicit"
    unused = tmp_path / "unused-portable-root"
    root = tmp_path / "unused-artifacts"
    environment = {**os.environ, "CONNLAB_PYTEST_ARTIFACT_ROOT": str(root),
                   "CONNLAB_PYTEST_PORTABLE_ROOT": str(unused), "PYTHONPATH": str(REPOSITORY),
                   "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
    environment.pop("CONNLAB_QA_MIN_FREE_BYTES", None)
    result = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                             "--basetemp", str(explicit)], cwd=checkout, env=environment,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    actual = Path((checkout / "location.txt").read_text(encoding="utf-8"))
    assert actual.is_relative_to(explicit)
    assert not root.exists() and not unused.exists()


def test_qa_launcher_routes_all_batch_scratch_into_one_store(tmp_path: Path) -> None:
    checkout = fixture_checkout(tmp_path / "checkout", """
from pathlib import Path
import json
import tempfile
def test_output(tmp_path, portable_tmp_path):
    Path("locations.json").write_text(json.dumps({
        "ordinary": str(tmp_path),
        "portable": str(portable_tmp_path),
        "system": tempfile.gettempdir(),
    }), encoding="utf-8")
""")
    root = tmp_path / "qa"
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    evidence = legacy / "keep.txt"
    evidence.write_text("keep", encoding="utf-8")
    env = {**os.environ, "TEMP": str(legacy), "TMP": str(legacy),
           "CONNLAB_PYTEST_ARTIFACT_ROOT": str(legacy / "a"),
           "CONNLAB_PYTEST_PORTABLE_ROOT": str(legacy / "p"),
           "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
    command = [sys.executable, str(REPOSITORY / "scripts/run_qa.py"),
               "--scratch-root", str(root), "--", "-q", "-p", "no:cacheprovider"]
    locations = []
    for _ in range(2):
        result = subprocess.run(command, cwd=checkout, env=env, capture_output=True, text=True, timeout=30)
        assert result.returncode == 0, result.stdout + result.stderr
        location = json.loads((checkout / "locations.json").read_text(encoding="utf-8"))
        locations.append(location)
        for name, subroot in (("ordinary", "a"), ("portable", "p"), ("system", "t")):
            assert Path(location[name]).is_relative_to(root / subroot)
    assert all(locations[0][name] != locations[1][name] for name in locations[0])
    assert {p.name for p in root.iterdir()} == {"a", "p", "t"}
    assert list(legacy.iterdir()) == [evidence]
    assert evidence.read_text(encoding="utf-8") == "keep"

def test_qa_launcher_overlap_refuses_without_clearing_first_batch(tmp_path: Path) -> None:
    first = fixture_checkout(tmp_path / "first", """
from pathlib import Path
import tempfile
import time
def test_hold(tmp_path):
    for target in (tmp_path, Path(tempfile.gettempdir())):
        (target / "keep.txt").write_text("keep", encoding="utf-8")
    Path("location.txt").write_text(str(tmp_path), encoding="utf-8")
    deadline = time.monotonic() + 15
    while not Path("release").exists():
        assert time.monotonic() < deadline
        time.sleep(.02)
    for target in (tmp_path, Path(tempfile.gettempdir())):
        assert (target / "keep.txt").read_text(encoding="utf-8") == "keep"
""")
    second = fixture_checkout(tmp_path / "second")
    evidence = tmp_path / "acceptance.txt"
    evidence.write_text("approved evidence", encoding="utf-8")
    root = tmp_path / "qa"
    cmd = [sys.executable, str(REPOSITORY / "scripts/run_qa.py"),
           "--scratch-root", str(root), "--", "-q", "-p", "no:cacheprovider"]
    env = {**os.environ, "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
    process = subprocess.Popen(cmd, cwd=first, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 10
        while not (first / "location.txt").exists():
            assert process.poll() is None
            assert time.monotonic() < deadline
            time.sleep(.02)
        active = Path((first / "location.txt").read_text(encoding="utf-8"))
        result = subprocess.run(cmd, cwd=second, env=env, capture_output=True, text=True, timeout=10)
        assert result.returncode != 0
        assert "QA batch lease" in result.stderr
        assert not (second / "location.txt").exists()
        assert (active / "keep.txt").read_text(encoding="utf-8") == "keep"
        assert evidence.read_text(encoding="utf-8") == "approved evidence"
    finally:
        (first / "release").touch()
        stdout, stderr = process.communicate(timeout=20)
    assert process.returncode == 0, stdout + stderr


def test_qa_launcher_low_space_stops_before_initializing_store(tmp_path: Path) -> None:
    checkout = fixture_checkout(tmp_path / "checkout")
    root = tmp_path / "qa"
    result = subprocess.run([sys.executable, str(REPOSITORY / "scripts/run_qa.py"),
                             "--scratch-root", str(root), "--min-free-gib", "1000000",
                             "--", "-q"], cwd=checkout, capture_output=True, text=True, timeout=20)
    assert result.returncode != 0
    assert "disk reserve" in result.stderr
    assert not root.exists()
    assert not (checkout / "location.txt").exists()


def test_qa_launcher_rejects_configured_basetemp_before_pytest_clears_it(tmp_path: Path) -> None:
    checkout = fixture_checkout(tmp_path / "checkout")
    evidence = tmp_path / "protected"
    evidence.mkdir()
    sentinel = evidence / "keep.txt"
    sentinel.write_text("approved evidence", encoding="utf-8")
    root = tmp_path / "qa"
    env = {**os.environ, "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
           "PYTEST_ADDOPTS": f'--basetemp="{evidence}"'}
    cmd = [sys.executable, str(REPOSITORY / "scripts/run_qa.py"),
           "--scratch-root", str(root), "--", "-q", "-p", "no:cacheprovider"]
    result = subprocess.run(cmd, cwd=checkout, env=env, capture_output=True, text=True, timeout=20)
    assert result.returncode != 0
    assert "basetemp" in result.stderr
    assert sentinel.read_text(encoding="utf-8") == "approved evidence"
    assert not (checkout / "location.txt").exists()


def test_qa_capacity_guard_stops_between_tests(tmp_path: Path) -> None:
    checkout = fixture_checkout(tmp_path / "checkout", """
from pathlib import Path
from scripts import pytest_artifacts
def test_simulate_disk_becoming_full():
    class Disk:
        free = 0
    pytest_artifacts.shutil.disk_usage = lambda path: Disk()
def test_must_not_start():
    Path("started.txt").touch()
""")
    root = tmp_path / "qa"
    env = {**os.environ, "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
    cmd = [sys.executable, str(REPOSITORY / "scripts/run_qa.py"),
           "--scratch-root", str(root), "--", "-q", "-p", "no:cacheprovider"]
    result = subprocess.run(cmd, cwd=checkout, env=env, capture_output=True, text=True, timeout=20)
    assert result.returncode != 0
    assert "disk reserve" in result.stdout + result.stderr
    assert not (checkout / "started.txt").exists()

def test_legacy_batch_paths_are_rejected_even_without_launcher(tmp_path: Path) -> None:
    checkout = fixture_checkout(tmp_path / "checkout")
    legacy = checkout / "tmp" / "batch"
    legacy.mkdir(parents=True)
    sentinel = legacy / "protected.txt"
    sentinel.write_text("keep", encoding="utf-8")
    wanted_root = legacy / "managed"
    env = {**os.environ, "CONNLAB_PYTEST_ARTIFACT_ROOT": str(wanted_root),
           "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
    env.pop("CONNLAB_QA_MIN_FREE_BYTES", None)
    cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    for args in (cmd + ["--basetemp", str(legacy)], cmd):
        result = subprocess.run(args, cwd=checkout, env=env, capture_output=True, text=True, timeout=20)
        assert result.returncode != 0
        assert "QA scratch" in result.stderr
        assert sentinel.read_text(encoding="utf-8") == "keep"
        assert not wanted_root.exists()


def test_windows_legacy_system_temp_managed_root_is_refused(tmp_path: Path) -> None:
    if os.name != "nt":
        pytest.skip("Windows user Temp policy")
    checkout = fixture_checkout(tmp_path / "checkout")
    local_appdata = tmp_path / "appdata"
    legacy = local_appdata / "Temp" / "batch"
    env = {**os.environ, "LOCALAPPDATA": str(local_appdata),
           "CONNLAB_PYTEST_ARTIFACT_ROOT": str(legacy),
           "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
    env.pop("CONNLAB_QA_MIN_FREE_BYTES", None)
    result = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
                            cwd=checkout, env=env, capture_output=True, text=True, timeout=20)
    assert result.returncode != 0
    assert "QA scratch" in result.stderr
    assert not legacy.exists()

def test_existing_release_basetemp_remains_caller_owned(tmp_path: Path) -> None:
    checkout = fixture_checkout(tmp_path / "checkout")
    explicit = checkout / "tmp" / "pytest-browser-release"
    explicit.parent.mkdir()  # pytest creates the base, not its caller-owned parent.
    root = tmp_path / "unused"
    env = {**os.environ, "CONNLAB_PYTEST_ARTIFACT_ROOT": str(root),
           "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
    env.pop("CONNLAB_QA_MIN_FREE_BYTES", None)
    result = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                             "--basetemp", str(explicit)], cwd=checkout, env=env,
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr
    assert Path((checkout / "location.txt").read_text(encoding="utf-8")).is_relative_to(explicit)
    assert not root.exists()


def test_direct_explicit_basetemp_cannot_clear_managed_store(tmp_path: Path) -> None:
    checkout = fixture_checkout(tmp_path / "checkout")
    root = tmp_path / "managed"
    run = start_run(root)
    try:
        run.scratch.mkdir()
        sentinel = run.scratch / "keep.txt"
        sentinel.write_text("keep", encoding="utf-8")
        env = {**os.environ, "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
        env.pop("CONNLAB_QA_MIN_FREE_BYTES", None)
        result = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                                 "--basetemp", str(root)], cwd=checkout, env=env,
                                capture_output=True, text=True, timeout=20)
        assert result.returncode != 0
        assert "shared basetemp" in result.stderr
        assert sentinel.read_text(encoding="utf-8") == "keep"
    finally:
        run.finish()

def test_windows_direct_default_routes_process_temp_to_managed_store(tmp_path: Path) -> None:
    if os.name != "nt":
        pytest.skip("Windows default QA scratch")
    checkout = fixture_checkout(tmp_path / "checkout", """
from pathlib import Path
import tempfile
def test_location(tmp_path):
    Path("location.txt").write_text(tempfile.gettempdir(), encoding="utf-8")
""")
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    env = {**os.environ, "TEMP": str(legacy), "TMP": str(legacy), "TMPDIR": str(legacy),
           "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
    for key in ("CONNLAB_QA_MIN_FREE_BYTES", "CONNLAB_PYTEST_ARTIFACT_ROOT",
                "CONNLAB_PYTEST_PORTABLE_ROOT"):
        env.pop(key, None)
    result = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
                            cwd=checkout, env=env, capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr
    location = Path((checkout / "location.txt").read_text(encoding="utf-8"))
    assert location.is_relative_to(Path("C:/ConnLabQAScratch/t"))
    assert (location.parent / ".finished.json").is_file()
    assert not list(legacy.iterdir())