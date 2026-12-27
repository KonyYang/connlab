"""Record a rejected adoption, never a routine read of pending evidence."""
from typing import Literal

from backend.shared.operation_diagnostics import operation, record_failure, stage


class UnverifiedRetestReadings(ValueError):
    """Stable failure category for the privacy-filtered diagnostic export."""


class PreRequestLLCRAssignment(ValueError):
    """The same inputs were explicitly allocated before this request."""


def rejected_llcr(action: Literal['llcr_dataset_adoption', 'llcr_result_confirmation',
                                  'llcr_measurement_confirmation'], *, assigned=False) -> None:
    with operation(action), stage('check_retest_evidence'):
        error = UnverifiedRetestReadings('Cannot establish new LLCR readings after retest.')
        if assigned:
            # Exports retain exception types and omit all free-form messages.
            error.__cause__ = PreRequestLLCRAssignment()
        record_failure(error)
