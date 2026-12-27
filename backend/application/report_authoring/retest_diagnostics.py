"""Record a rejected adoption, never a routine read of pending evidence."""
from typing import Literal

from backend.shared.operation_diagnostics import operation, record_failure, stage


class UnverifiedRetestReadings(ValueError):
    """Stable failure category for the privacy-filtered diagnostic export."""


def rejected_llcr(action: Literal['llcr_dataset_adoption', 'llcr_result_confirmation',
                                  'llcr_measurement_confirmation']) -> None:
    with operation(action), stage('check_retest_evidence'):
        record_failure(UnverifiedRetestReadings('Cannot establish new LLCR readings after retest.'))
