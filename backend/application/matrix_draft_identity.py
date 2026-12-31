"""Derive draft-local IDs for items cloned from the active Matrix."""

from typing import NamedTuple
from uuid import NAMESPACE_URL, uuid5


class StepOrigin(NamedTuple):
    """An explicit occurrence in the previous plan, independent of display numbering."""

    draft_row_id: str
    sequence: int
    step_id: str


# (original draft group, new sequence) -> original occurrence, or a new step.
PlanOrigins = dict[tuple[str, int], StepOrigin | None]


def cloned_group_id(draft_id: str, original_draft_group_id: str) -> str:
    key = f"connlab:matrix:{draft_id}:group:{original_draft_group_id}"
    return f"pmdg-{uuid5(NAMESPACE_URL, key).hex}"


def cloned_row_id(draft_id: str, original_draft_row_id: str) -> str:
    key = f"connlab:matrix:{draft_id}:row:{original_draft_row_id}"
    return f"pmdr-{uuid5(NAMESPACE_URL, key).hex}"
