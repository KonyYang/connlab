"""Record failure locations only. Edited report fields and exception messages stay private."""
from contextlib import contextmanager
from pathlib import Path
from traceback import extract_tb

from fastapi import HTTPException

from backend.application.matrix_editor_session_contracts import MatrixConditionChange
from backend.shared.operation_diagnostics import attach_failure, context_payload, operation, record_failure, stage


@contextmanager
def report_edit_stage(action, name):
    try:
        yield
    except MatrixConditionChange:
        # Asking the operator to choose correction or retest is normal control flow.
        raise
    except Exception as error:
        cause = error.__cause__ if isinstance(error, HTTPException) and error.__cause__ else error
        with operation(action), stage(name):
            frames = [{'file': Path(f.filename).name, 'function': f.name, 'line': f.lineno}
                      for f in extract_tb(cause.__traceback__, limit=-5)]
            attach_failure(error, {**context_payload(), 'exceptions': [
                {'type': type(cause).__name__, 'frames': frames}]})
            record_failure(error)
        raise
