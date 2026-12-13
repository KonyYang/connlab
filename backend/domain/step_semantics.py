"""Matrix resistance intent. A measurement's position never selects its physical quantity."""

import re
from typing import Literal

_DELTA = re.compile(r"(?:[Δ∆]\s*R\b|\bdelta\s*r\b)", re.I)
_LIMIT = re.compile(r"(?:<=|≤|<)\s*[+-]?(?:\d+(?:\.\d*)?|\.\d+)")
_PHASE = re.compile(r"^(initial|after|final)\b", re.I)
_SEPARATOR = re.compile(r"[;；\n]+|,(?=\s*(?:after\b|final\b|(?:[Δ∆]|delta)?\s*r\b|[≤<]))"
                        r"|\s+(?=(?:after|final)\b)", re.I)


def llcr_requirement(requirement: str, stage_index: int) -> str | None:
    """Select a single threshold without losing its stage label or rewriting R as ΔR.

    An explicit initial/follow-up pair can be projected. Multi-limit or multichannel
    instructions need manual selection, and remain verbatim in plan previews.
    """
    clauses = [" ".join(part.split()) for part in _SEPARATOR.split(requirement.strip()) if part.strip()]
    if len(clauses) == 2 and re.match(r"^initial\b", clauses[0], re.I):
        if not re.match(r"^(?:after\b|final\b|(?:[Δ∆]|delta)?\s*r\b|[≤<])", clauses[1], re.I):
            return None
        clause = clauses[int(stage_index > 0)]
    elif len(clauses) == 1:
        clause = clauses[0]
    else:
        return None
    limits = list(_LIMIT.finditer(clause))
    if len(limits) != 1 or re.search(r"\b(?:change|increase|decrease|difference|variation)\b", clause, re.I):
        return None
    prefix = clause[:limits[0].start()].strip(" :,–-")
    if stage_index and re.match(r"^initial\b", prefix, re.I):
        return None
    if not stage_index and _DELTA.search(clause):
        return None
    metric = _PHASE.sub("", prefix).strip(" :,–-")
    if metric and not (_DELTA.fullmatch(metric) or re.fullmatch(r"R|LLCR", metric, re.I)
                       or re.match(r"^after\b", prefix, re.I)):
        return None
    return clause


def llcr_quantity(requirement: str, stage_index: int) -> Literal["absolute", "delta"] | None:
    clause = llcr_requirement(requirement, stage_index)
    if clause is None:
        return None
    return "delta" if _DELTA.search(clause) else "absolute"
