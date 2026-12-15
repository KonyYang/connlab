"""Deterministic Matrix step token parsing and sequence continuity validation."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass


_TOKEN_SPLIT_RE = re.compile(r"[,，、\u040e\u045e;\s]+")
_TOKEN_PARSE_RE = re.compile(r"^(?P<number>\d+)(?P<suffix>.*)$")
_EDITOR_SUFFIX = re.compile(
    r"(?<![^,，、\u040e\u045e;\s])(\d+)([^\S\r\n]*)([（(](\d+|[a-zA-Z])[）)]|[*#])(?=$|[,，、\u040e\u045e;\s])"
)


@dataclass(frozen=True, slots=True)
class ParsedStepToken:
    """One parsed Matrix step token."""

    raw_token: str
    sequence: int
    suffix_note: str | None


def step_cell_for_projection(
    value: str, registered: set[tuple[int, str]], *, editing: bool,
) -> str:
    """Translate only editor suffix spellings, preserving the current cell's registered identities."""
    if not _EDITOR_SUFFIX.search(value):
        return value
    legacy = Counter(parse_step_tokens(value)[0]) if registered else {}

    def spelling(match: re.Match) -> str:
        sequence = int(match[1])
        suffix = f"({match[4]})" if match[4] else match[3]
        old_suffix = "" if match[2] else match[3]
        old = ParsedStepToken(str(sequence), sequence, old_suffix or None)
        if (sequence, suffix) in registered:
            return match[1] + suffix
        if (sequence, old_suffix) in registered:
            # Two different suffixes may have collapsed into one legacy token. Never reuse it twice.
            return match[0] if legacy.get(old) == 1 else match[1] + suffix
        return match[1] + suffix if editing else match[0]

    return _EDITOR_SUFFIX.sub(spelling, value)


def parse_step_tokens(
    value: str | None, *, normalize_editor_suffix: bool = False,
) -> tuple[tuple[ParsedStepToken, ...], tuple[str, ...]]:
    """Parse step tokens separated by common comma, semicolon, or whitespace separators."""
    if value is None:
        return (), ("Step token is missing.",)
    normalized = value.strip()
    if not normalized:
        return (), ("Step token is missing.",)
    # Only normalize recognized editor suffixes for matching. Keep source cells and other notes intact.
    if normalize_editor_suffix:
        normalized = step_cell_for_projection(normalized, set(), editing=True)
    parsed: list[ParsedStepToken] = []
    warnings: list[str] = []
    for token in (part.strip() for part in _TOKEN_SPLIT_RE.split(normalized) if part.strip()):
        match = _TOKEN_PARSE_RE.match(token)
        if match is None:
            warnings.append(f"Unrecognized step token: '{token}'.")
            continue
        sequence = int(match.group("number"))
        suffix = match.group("suffix").strip() or None
        parsed.append(
            ParsedStepToken(
                raw_token=str(sequence),
                sequence=sequence,
                suffix_note=suffix,
            )
        )
    if not parsed:
        warnings.append("No valid numeric step token was found.")
    return tuple(parsed), tuple(warnings)


def validate_group_step_sequences(group_label: str, sequences: list[int]) -> tuple[str, ...]:
    """Return continuity blockers for one group sequence list."""
    if not sequences:
        return (f"{group_label}: at least one step is required.",)
    blockers: list[str] = []
    sorted_sequences = sorted(sequences)
    if sorted_sequences[0] != 1:
        blockers.append(f"{group_label}: step sequence must start at 1.")
    seen: set[int] = set()
    duplicates: set[int] = set()
    for sequence in sequences:
        if sequence in seen:
            duplicates.add(sequence)
        seen.add(sequence)
    for duplicate in sorted(duplicates):
        blockers.append(f"{group_label}: duplicate step sequence {duplicate}.")
    for previous, current in zip(sorted_sequences, sorted_sequences[1:]):
        if current - previous > 1:
            blockers.append(
                f"{group_label}: missing step sequence between {previous} and {current}."
            )
    return tuple(blockers)
