"""Single supported launcher for ConnLab Python QA batches."""
from __future__ import annotations

import argparse
import math
import os
from pathlib import Path
import subprocess
import sys

from pytest_artifacts import (
    QA_MIN_FREE_BYTES,
    QA_RESERVE_ENV,
    QA_ROOT,
    acquire_qa_batch,
    cleanup,
    require_free_space,
    start_run,
    validate_qa_destination,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scratch-root", type=Path, default=QA_ROOT,
                        help="Use the fixed QA store; override only for an intentionally isolated test store.")
    parser.add_argument("--min-free-gib", type=float, default=QA_MIN_FREE_BYTES / 1024**3,
                        help="Increase the minimum free-space reserve.")
    parser.add_argument("pytest_args", nargs=argparse.REMAINDER)
    options = parser.parse_args(argv)
    args = options.pytest_args
    if args and args[0] == "--":
        args = args[1:]
    if not math.isfinite(options.min_free_gib) or options.min_free_gib < QA_MIN_FREE_BYTES / 1024**3:
        parser.error("The free-space reserve may not be reduced below the default.")
    try:
        minimum = int(options.min_free_gib * 1024**3)
    except OverflowError:
        parser.error("The requested free-space reserve is too large.")
    root = options.scratch_root
    if any(arg == "--basetemp" or arg.startswith("--basetemp=") for arg in args):
        parser.error("QA allocates a unique basetemp; do not supply --basetemp.")
    try:
        if not root.is_absolute() or root == root.parent:
            raise ValueError(f"Specify an absolute local QA scratch parent: {root}")
        validate_qa_destination(root, Path.cwd())
        # Check before creating anything. No silent fallback to another disk.
        require_free_space(root, Path.cwd(), minimum=minimum)
        with acquire_qa_batch(root / "t"):
            # Existing policy only: old, verified, inactive managed runs.
            # The conftest handles ordinary/portable retention once per session.
            for warning in cleanup(root / "t", dry_run=False).warnings:
                print(f"[ConnLab QA] {warning}", file=sys.stderr)
            require_free_space(root, Path.cwd(), minimum=minimum)
            run = start_run(root / "t")
            try:
                run.scratch.mkdir()
                env = {**os.environ,
                       "CONNLAB_PYTEST_ARTIFACT_ROOT": str(root / "a"),
                       "CONNLAB_PYTEST_PORTABLE_ROOT": str(root / "p"),
                       QA_RESERVE_ENV: str(minimum),
                       "TEMP": str(run.scratch), "TMP": str(run.scratch), "TMPDIR": str(run.scratch)}
                print(f"[ConnLab QA] pid={os.getpid()} checkout={Path.cwd()} scratch={root} temp={run.scratch}", flush=True)
                result = subprocess.run([sys.executable, "-m", "pytest", *args], env=env)
                if result.returncode == 0:
                    run.finish()
                return result.returncode
            finally:
                run.abandon()
    except (OSError, ValueError) as error:
        print(f"[ConnLab QA] {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())