"""Derive draft-local IDs for items cloned from the active Matrix."""

from uuid import NAMESPACE_URL, uuid5


def cloned_group_id(draft_id: str, original_draft_group_id: str) -> str:
    key = f"connlab:matrix:{draft_id}:group:{original_draft_group_id}"
    return f"pmdg-{uuid5(NAMESPACE_URL, key).hex}"


def cloned_row_id(draft_id: str, original_draft_row_id: str) -> str:
    key = f"connlab:matrix:{draft_id}:row:{original_draft_row_id}"
    return f"pmdr-{uuid5(NAMESPACE_URL, key).hex}"
