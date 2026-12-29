"""Immutable projection of reviewed contact resistance for ordinary record generation."""

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from typing import Literal


LlcrRecordStatus = Literal["not_measured", "missing_data", "review_required", "pass", "fail"]


@dataclass(frozen=True, slots=True)
class LlcrRecordReading:
    sample_id: str
    category: str
    point_id: str
    value: str
    unit: str
    raw_value: str
    source_unit: str
    corrected_value: str | None
    baseline_value: str | None
    sheet_name: str
    source_cells: tuple[tuple[str, str], ...]
    criterion: str
    outcome: str


@dataclass(frozen=True, slots=True)
class CrRecordReading(LlcrRecordReading):
    specified_current_a: str | None = None
    actual_current_a: str | None = None
    bulk_voltage: str | None = None
    calculation: str | None = None
    source_specified_current_a: str | None = None


@dataclass(frozen=True, slots=True)
class LlcrRecordRun:
    review_id: str
    request_id: str
    version: int
    completion_id: str
    source_id: str
    source_file: str
    source_sha256: str
    stage: str
    quantity: str
    verdict: str
    confirmed_by: str
    confirmed_at: str
    reason: str
    readings: tuple[LlcrRecordReading, ...]
    baseline_review_id: str = ""


@dataclass(frozen=True, slots=True)
class LlcrRecordStep:
    group_id: str
    row_id: str
    step_token: str
    group_label: str
    status: LlcrRecordStatus
    message: str = ""
    current: LlcrRecordRun | None = None
    history: tuple[LlcrRecordRun, ...] = ()

    @property
    def key(self) -> tuple[str, str, str]:
        return self.group_id, self.row_id, self.step_token


@dataclass(frozen=True, slots=True)
class LlcrRecordResults:
    project_id: str
    matrix_id: str
    matrix_revision: int
    ltr_number: str
    steps: tuple[LlcrRecordStep, ...]
    warnings: tuple[str, ...] = ()

    @property
    def has_content(self) -> bool:
        return bool(self.warnings or any(
            step.current or step.history or step.status != "not_measured" for step in self.steps
        ))

    @property
    def fingerprint(self) -> str:
        return sha256(json.dumps(asdict(self), sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class CrRecordResults(LlcrRecordResults):
    """CR uses the same verified runs, with voltage and current on each reading."""
