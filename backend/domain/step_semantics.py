"""Matrix resistance intent. A measurement's position never selects its physical quantity."""

import re
from decimal import Decimal
from typing import Literal

_DELTA = re.compile(r"(?:[Δ∆]\s*R\b|\bdelta\s*r\b)", re.I)
# Case matters for SI prefixes. Only a complete, single comparison can be
# automatically evaluated. Keep comments, mixed units and ranges for review.
_LIMIT = re.compile(
    r"(?i:(?:(?:initial|final|after(?:\s+(?:test|testing|treatment|ageing|aging))?)\b[ :,–-]*)?"
    r"(?:[Δ∆]\s*r|delta\s*r|r|llcr)?[ :,–-]*)"
    r"(?P<comparator><=|≤|<)\s*(?P<limit>[+-]?(?:\d+(?:\.\d+)?|\.\d+))\s*"
    r"(?P<prefix>[muµμ]?)(?:Ω|Ω|(?i:ohms?))"
)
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
    if stage_index and re.match(r"^initial\b", clause, re.I):
        return None
    return clause if _LIMIT.fullmatch(clause) else None


def llcr_limit(requirement: str, stage_index: int) -> tuple[str, Decimal, str] | None:
    clause = llcr_requirement(requirement, stage_index)
    if clause is None or not (match := _LIMIT.fullmatch(clause)):
        return None
    comparator = "<" if match["comparator"] == "<" else "<="
    prefix = match["prefix"]
    factor = Decimal("0.001") if prefix in {"u", "µ", "μ"} else Decimal(1 if prefix else 1000)
    return comparator, Decimal(match["limit"]) * factor, clause


def llcr_quantity(requirement: str, stage_index: int) -> Literal["absolute", "delta"] | None:
    clause = llcr_requirement(requirement, stage_index)
    if clause is None:
        return None
    return "delta" if _DELTA.search(clause) else "absolute"
