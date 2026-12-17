"""Exact mechanical comparisons and outward-rounded Chapter 6 bounds."""
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, localcontext
from operator import ge, gt, le, lt
import re

from backend.domain.electrical_workbook_blocks import clean
from backend.domain.force_review_contacts import contact_criteria, contact_name, split_contacts
from backend.domain.force_review_mapping import components, force_kind, required_directions, strip_button
from backend.domain.force_semantics import force_directions
from backend.domain.report_result_semantics import display
from backend.domain.resistance_import_layout import numeric
from backend.domain.resistance_import_statistics import statistics_for


_OP = {"≤": "<=", "≥": ">=", "max": "<=", "min": ">=", "maximum": "<=", "minimum": ">="}
_COMPARE = {"<": lt, "<=": le, ">": gt, ">=": ge}
_UNIT = {"n": "N", "kgf": "kgf", "mm": "mm", "⁰": "°", "º": "°", "°": "°"}
_LABEL = {"mating": "Mating force", "unmating": "Withdraw force", "retention": "Retention force",
          "hold": "Held force", "pull": "Cable offset", "torsion": "Rotation", "polarisation": "Applied force"}
_LIMIT = re.compile(
    r"(?:(?P<label>un[\s-]*mating|withdraw(?:al)?|insertion|mating|mf|umf|"
    r"(?:(?:contact|connector|peak) )?retention|peak|hold|offset|displacement|angle|rotation)"
    r"(?:\s+force)?\s*:?\s*)?"
    r"(?P<op><=|>=|<|>|≥|≤|max(?:imum)?|min(?:imum)?)?\s*"
    r"(?P<absolute>±)?\s*(?P<limit>\d+(?:\.\d+)?|\.\d+)\s*(?P<unit>kgf|N|mm|[°⁰º])"
    r"(?:\s*/\s*(?P<point>pin|contact))?\s*(?P<suffix>max(?:imum)?|min(?:imum)?)?\.?", re.I)
_QUANTITY = {"torsion": "°", "pull": "mm"}


@dataclass(frozen=True)
class Limit:
    comparison: str
    value: Decimal
    unit: str
    per_point: bool = False

    def satisfies(self, actual):
        return _COMPARE[self.comparison](actual, self.value)

    @property
    def upper(self):
        return self.comparison.startswith("<")


def _label(text):
    if not text:
        return ""
    name = text.casefold()
    if name in {"offset", "displacement"}:
        return "pull"
    if name in {"angle", "rotation"}:
        return "torsion"
    if "retention" in name or name == "peak":
        return "retention"
    if name == "hold":
        return "hold"
    return next(iter(force_directions(name)), "")


def _limits(text, required):
    result = {}
    for part in re.split(r"[,，;；\n]|\s+(?:and|&)\s+|(?<=[Nnf])\s*/\s*(?=(?i:umf|un|withdraw|mf|mating))", clean(text)):
        if not part.strip():
            continue
        match = _LIMIT.fullmatch(strip_button(part))
        if not match or bool(match["op"]) == bool(match["suffix"]):
            return {}
        direction = _label(match["label"]) or (next(iter(required)) if len(required) == 1 else "")
        if direction not in required or direction in result:
            return {}
        operator = (match["op"] or match["suffix"]).lower()
        unit = _UNIT[match["unit"].lower()]
        if direction in _QUANTITY:
            if unit != _QUANTITY[direction] or _OP.get(operator, operator) not in {"<", "<="}:
                return {}
        elif unit not in {"N", "kgf"}:
            return {}
        if (match["absolute"] and direction != "torsion") or (match["point"] and direction != "retention"):
            return {}
        result[direction] = Limit(_OP.get(operator, operator), Decimal(match["limit"]), unit, bool(match["point"]))
    return result if result.keys() == required else {}


def force_limits(block, target, groups, units, issues):
    if force_kind(target) == "polarisation":
        return {}, groups, units
    required = required_directions(target)
    text = clean(target.get("requirement"))
    if required == {"retention"} and (criteria := contact_criteria(text)):
        if groups.keys() != {"retention"}:
            issues.append("Check the contact retention readings separately from other mechanical quantities.")
        for piece in components(block):
            for cell, stated in piece.get("specifications", {}).items():
                if contact_criteria(stated) != criteria:
                    issues.append(f"Check the contact retention limits at {cell} against the Matrix.")
        channels = split_contacts(block, groups.get("retention", []), criteria, issues)
        limits = {contact_name(*key): Limit(*definition) for key, definition in criteria.items()}
        return limits, channels, dict.fromkeys(channels, units.get("retention"))
    limits = _limits(text, required)
    if not limits:
        issues.append("Check the complete Matrix limit, comparison and unit for each mechanical direction.")
        return {}, groups, units
    if "retention" in limits and "hold" in {r["direction"] for r in block["records"]}:
        # A sustained load must also satisfy the applicable retention requirement.
        limits.setdefault("hold", limits["retention"])
    if groups.keys() - limits.keys():
        issues.append("An additional measured component has no matching Matrix criterion.")
    for piece in components(block):
        for cell, requirement in piece.get("specifications", {}).items():
            stated = _limits(requirement, required)
            if not stated or any(limits.get(k) != value for k, value in stated.items()):
                issues.append(f"Check the recorded limit at {cell} against the Matrix.")
    return limits, groups, units


def locator(row):
    source = clean(row.get("source_cells", {}).get("value"))
    return source if "!" in source else f"{row.get('sheet_name', '')}!{source}"


def readings(block, review, issues):
    groups = defaultdict(list)
    negative = False
    units = {}
    for row in block["records"]:
        direction = row["direction"]
        if direction not in _LABEL:
            issues.append("Unrecognised mechanical direction.")
            continue
        unit = _UNIT.get(clean(row.get("unit")).lower())
        if (not unit or unit != units.setdefault(direction, unit)
                or unit not in ([_QUANTITY[direction]] if direction in _QUANTITY else ["N", "kgf"])):
            issues.append(f"Check the recorded unit at {locator(row)}.")
            continue
        try:
            value = numeric(row["value"])
            raw = numeric(clean(row.get("raw_value")).replace("−", "-"))
        except ValueError:
            issues.append(f"Missing or invalid reading at {locator(row)}.")
            continue
        if row.get("missing") or not row.get("source_cells", {}).get("value") or value != raw:
            issues.append(f"Check the original signed reading and source at {locator(row)}.")
            continue
        if direction == "torsion":
            value = value.copy_abs()
        elif value < 0:
            if direction != "unmating":
                issues.append(f"Review the negative reading at {locator(row)}.")
                continue
            negative = True
            if review.get("magnitude") is True:
                value = value.copy_abs()
        groups[direction].append((row, value))
    if negative and review.get("magnitude") is not True:
        issues.append("Review the original negative withdrawal readings before using magnitudes.")
    if not groups:
        issues.append("No valid mechanical readings.")
    return groups, units, negative


def _bound(direction, value, limit):
    # Compare unrounded values. A strict passing result close to a limit may
    # require more than one decimal place to avoid an ambiguous printed bound.
    with localcontext() as context:
        context.prec = max(32, value.adjusted() + 4, len(value.as_tuple().digits))
        rounded = value.quantize(Decimal("0.1"), rounding=ROUND_CEILING if limit.upper else ROUND_FLOOR)
        if limit.satisfies(value) != limit.satisfies(rounded):
            rounded = value
        return f"{_LABEL.get(direction, direction)} {'≤' if limit.upper else '≥'}{display(rounded)} {limit.unit}"


def summarize(groups, units, limits, issues, *, magnitude):
    table, body, warnings, violations = [], [], [], []
    for key in dict.fromkeys([*_LABEL, *groups]):
        if key not in groups:
            continue
        pairs, unit = groups[key], units[key]
        limit = limits.get(key)
        if limit and limit.unit != unit:
            issues.append(f"Check {_LABEL.get(key, key)} units. The Matrix specifies {limit.unit}, the source uses {unit}.")
            limit = None
        if key == "unmating" and not magnitude and any(value < 0 for _, value in pairs):
            limit = None
        worst, value = (max if not limit or limit.upper else min)(pairs, key=lambda p: p[1])
        state = "pending"
        if limit:
            state = "pass"
            for row, actual in pairs:
                if not limit.satisfies(actual):
                    state = "fail"
                    violations.append(locator(row))
            if state == "fail":
                warnings.append(f"Outside limit at {locator(worst)} · {display(value)} {unit} · "
                                f"required {limit.comparison} {display(limit.value)} {unit}")
            body.append(_bound(key, value, limit))
        else:
            label = "Peak force" if key == "polarisation" and worst.get("quantity") == "peak" else _LABEL.get(key, key)
            body.append(f"{label} · {display(value)} {unit}")
        table.append(dict(direction=key, unit=unit, count=len(pairs), locator=locator(worst),
                          **statistics_for(v for _, v in pairs), outcome=state,
                          comparison=limit.comparison if limit else "", limit=display(limit.value) if limit else ""))
    return table, body, warnings, violations
