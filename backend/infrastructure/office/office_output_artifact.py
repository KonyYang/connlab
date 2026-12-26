"""Observe an Office output before releasing the COM document that produces it."""

from pathlib import Path
from time import monotonic, sleep
from typing import Callable

from backend.shared.office_trace import event, open_shared, phase, policy, snapshot

WORD_PDF_SIGNATURE = b"%PDF-"
_OUTPUT_WAIT_SECONDS = 5.0


def _output_state(path: Path, signature: bytes) -> str:
    try:
        with open_shared(path) as stream:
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
    pump_events: Callable[[], None] | None = None, defer_to_verification: bool = False,
) -> str:
    """Observe bounded I/O. Only PDF callers with a mandatory final verification may defer."""
    started = monotonic()
    first = True
    while True:
        queued = pending_saves() if pending_saves else 0
        state = _output_state(path, signature)
        if first or (state == "readable" and not queued):
            event("output_observation", method=method, output_state=state, pending_saves=queued,
                  elapsed_ms=round((monotonic() - started) * 1000, 2))
        if state == "readable" and not queued:
            return state
        remaining = _OUTPUT_WAIT_SECONDS - (monotonic() - started)
        if remaining <= 0:
            if defer_to_verification and signature == WORD_PDF_SIGNATURE:
                event("output_pending_verification", output_state=state)
                return state
            raise ValueError(f"Word {method} returned, but {path.name} did not complete while Word was open "
                             f"(output: {state}, background saves: {queued}). See connlab.log.")
        if pump_events:
            pump_events()
        sleep(min(remaining, 0.1))
        first = False


def wait_after_word_quit() -> bool:
    """Only an explicit compatibility probe may opt into historical close-first ordering."""
    return bool(policy("diagnostic_run_id") and policy("preview_output_policy") == "close_then_verify")


def observe_pdf_output(path: Path, *, pump_events: Callable[[], None] | None = None) -> None:
    state = None
    try:
        with phase("wait_output", timing="after_quit" if pump_events is None else "before_close"):
            state = wait_for_word_output(path, WORD_PDF_SIGNATURE, method="ExportAsFixedFormat",
                                         pump_events=pump_events, defer_to_verification=True)
    finally:
        event("after_wait", output_state=state, file=snapshot(path, kind="pdf"),
              status="passed" if state == "readable" else "pending" if state else "unavailable")


def require_word_output_after_close(path: Path, signature: bytes, *, method: str) -> None:
    state = _output_state(path, signature)
    event("output_final", method=method, output_state=state)
    if state != "readable":
        raise ValueError(f"Word {method} returned but {path.name} was {state} after Word closed. Export diagnostics.")
