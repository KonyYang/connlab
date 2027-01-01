"""Managed pytest storage, with compact scratch for Windows path-budget tests."""
from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile

import pytest

from scripts.pytest_artifacts import (
    DEFAULT_ROOT, QA_MIN_FREE_BYTES, QA_RESERVE_ENV, cleanup,
    configured_root, require_free_space, start_run, validate_qa_destination,
)


_EXPLICIT_BASETEMP = pytest.StashKey[bool]()
_DISK_RESERVE = pytest.StashKey[int]()


def _portable_root() -> Path:
    default = DEFAULT_ROOT.parent / "p" if os.name == "nt" else Path(tempfile.gettempdir()) / "connlab-pytest"
    return Path(os.environ.get("CONNLAB_PYTEST_PORTABLE_ROOT", str(default)))


def _check_capacity(minimum: int) -> None:
    require_free_space(configured_root(), _portable_root(), Path.cwd(), minimum=minimum)


def _start(root: Path):
    for message in cleanup(root, dry_run=False).warnings:
        print(f"[ConnLab pytest artifacts] {message}", file=sys.stderr)
    try:
        return start_run(root)
    except (OSError, ValueError) as error:
        raise pytest.UsageError(f"Cannot initialize pytest artifact storage at {root}: {error}") from error


def _finish(run) -> None:
    try:
        run.finish()
    except (OSError, ValueError) as error:
        print(f"[ConnLab pytest artifacts] Completion not recorded; run retained: {error}", file=sys.stderr)


def _configure_direct_temp(config: pytest.Config) -> None:
    """Route ordinary direct Windows pytest into its own managed process temp."""
    run = _start(DEFAULT_ROOT.parent / "t")
    try:
        run.scratch.mkdir()
    except OSError as error:
        run.abandon()
        raise pytest.UsageError(f"Cannot initialize QA process temp: {error}") from error
    prior = {name: os.environ.get(name) for name in ("TEMP", "TMP", "TMPDIR")}
    previous_tempdir = tempfile.tempdir

    def restore() -> None:
        for name, value in prior.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        tempfile.tempdir = previous_tempdir
        _finish(run)

    config.add_cleanup(restore)
    for name in prior:
        os.environ[name] = str(run.scratch)
    tempfile.tempdir = str(run.scratch)


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config: pytest.Config) -> None:
    explicit = config.option.basetemp is not None
    config.stash[_EXPLICIT_BASETEMP] = explicit
    if explicit and QA_RESERVE_ENV in os.environ:
        raise pytest.UsageError("ConnLab QA owns basetemp; remove --basetemp from command/configuration.")
    try:
        if explicit:
            validate_qa_destination(Path(config.option.basetemp), config.rootpath, explicit_basetemp=True)
        else:
            validate_qa_destination(configured_root(), config.rootpath)
            validate_qa_destination(_portable_root(), config.rootpath)
    except (OSError, ValueError) as error:
        raise pytest.UsageError(str(error)) from error
    if explicit:
        return
    if QA_RESERVE_ENV in os.environ or (os.name == "nt" and configured_root() == DEFAULT_ROOT):
        try:
            minimum = int(os.environ.get(QA_RESERVE_ENV, str(QA_MIN_FREE_BYTES)))
            if minimum < QA_MIN_FREE_BYTES:
                raise ValueError("QA disk reserve cannot be reduced below the default.")
            _check_capacity(minimum)
        except (OSError, ValueError) as error:
            raise pytest.UsageError(str(error)) from error
        config.stash[_DISK_RESERVE] = minimum
    if os.name == "nt" and configured_root() == DEFAULT_ROOT and QA_RESERVE_ENV not in os.environ:
        _configure_direct_temp(config)
    run = _start(configured_root())
    config.option.basetemp = str(run.scratch)
    # This lease outlives session fixtures and every other configure hook.
    config.add_cleanup(lambda: _finish(run))


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item: pytest.Item) -> None:
    minimum = item.config.stash.get(_DISK_RESERVE, None)
    if minimum is not None:
        try:
            _check_capacity(minimum)
        except (OSError, ValueError) as error:
            pytest.exit(str(error), returncode=2)


@pytest.fixture(scope="session")
def _portable_scratch(pytestconfig):
    if pytestconfig.stash[_EXPLICIT_BASETEMP]:
        yield None
        return
    run = _start(_portable_root())
    try:
        run.scratch.mkdir()
        yield run.scratch
    finally:
        _finish(run)


@pytest.fixture
def portable_tmp_path(_portable_scratch, tmp_path_factory) -> Path:
    """Keep controlled Windows boundary cases independent of evidence-root length."""
    if _portable_scratch is None:
        return tmp_path_factory.mktemp("portable")
    return Path(tempfile.mkdtemp(prefix="w", dir=_portable_scratch))
