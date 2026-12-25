"""Observe an Office output before releasing the COM document that produces it."""

import logging
from pathlib import Path
from time import monotonic, sleep
from typing import Callable

logger = logging.getLogger(__name__)

WORD_DOCX_SIGNATURE = b"PK\x03\x04"
WORD_PDF_SIGNATURE = b"%PDF-"
_OUTPUT_WAIT_SECONDS = 5.0


def _output_state(path: Path, signature: bytes) -> str:
    try:
        with path.open("rb") as stream:
            header = stream.read(len(signature))
    except FileNotFoundError:
        return "missing"
    except PermissionError:
        return "not readable"
    if len(header) < len(signature):
        return "empty or incomplete"
    return "readable" if header == signature else "unexpected file format"


def wait_for_word_output(
    path: Path, signature: bytes, *, method: str, pending_saves: Callable[[], int] | None = None,
    pump_events: Callable[[], None] | None = None,
) -> None:
    """Require the exact output while Word is open, giving pending I/O a bounded window."""
    started = monotonic()
    first = True
    while True:
        queued = pending_saves() if pending_saves else 0
        state = _output_state(path, signature)
        if first or (state == "readable" and not queued):
            logger.info("Word output before close method=%s path=%s output=%s pending_saves=%s elapsed_ms=%.0f",
                        method, path, state, queued, (monotonic() - started) * 1000)
        if state == "readable" and not queued:
            return
        remaining = _OUTPUT_WAIT_SECONDS - (monotonic() - started)
        if remaining <= 0:
            logger.warning("Word output did not complete method=%s path=%s output=%s pending_saves=%s",
                           method, path, state, queued)
            raise ValueError(f"Word {method} returned, but {path.name} did not complete while Word was open "
                             f"(output: {state}, background saves: {queued}). See connlab.log.")
        if pump_events:
            pump_events()
        sleep(min(remaining, 0.1))
        first = False


def require_word_output_after_close(path: Path, signature: bytes, *, method: str) -> None:
    state = _output_state(path, signature)
    logger.info("Word output after close method=%s path=%s output=%s", method, path, state)
    if state != "readable":
        raise ValueError(f"Word {method} produced {path.name}, but it was {state} after Word closed. See connlab.log.")
