"""Classify explicitly labelled Power/Signal contact retention sheets and their limits."""
import re
from decimal import Decimal

from backend.domain.electrical_workbook_blocks import clean


_CONTACT = re.compile(
    r"(?:(Power|Signal)(?:\s+(?:contacts?|pins?))?)?\s*(?:on\s+)?"
    r"(PCB|board|cable|header|receptacle|socket|pin)?\s*:?\s*"
    r"(>=|≥|>)\s*(\d+(?:\.\d+)?|\.\d+)\s*(N|kgf)(?:\s*/\s*(?:pin|contact))?\.?", re.I)
_FAMILY = re.compile(r"\b(Power|Signal)\s+(?:contacts?|pins?)\b", re.I)


def contact_family(piece):
    labels = [piece.get("sheet_name", ""), *piece.get("facts", {}).values()]
    matches = {name.title() for label in labels for name in _FAMILY.findall(label)}
    return next(iter(matches)) if len(matches) == 1 else ""


def _part(text):
    value = re.sub(r"^on\s+", "", clean(text).lower())
    return {"pcb": "PCB", "board": "PCB", "recept": "receptacle", "rec": "receptacle"}.get(value, value)


def contact_criteria(text):
    """A trailing 'on PCB' continues only the immediately preceding named family."""
    family, result = "", {}
    for clause in re.split(r"[;,，；\n]+", clean(text)):
        if not clause.strip():
            continue
        field = _CONTACT.fullmatch(clause.strip())
        if not field or not (field[1] or field[2] and family):
            return {}
        family = field[1].title() if field[1] else family
        key = family, _part(field[2])
        if key in result or any(f == family and bool(side) != bool(key[1]) for f, side in result):
            return {}
        op = ">=" if field[3] == "≥" else field[3]
        result[key] = (op, Decimal(field[4]), "N" if field[5].lower() == "n" else "kgf")
    return result if {key[0] for key in result} == {"Power", "Signal"} else {}


def contact_name(family, side):
    return f"{family} contact" + (f" on {side}" if side else "")


def split_contacts(block, rows, criteria, issues):
    families = {piece["sheet_name"]: contact_family(piece)
                for piece in (block.get("components") or [block])}
    groups = {}
    for row, value in rows:
        family = families.get(row["sheet_name"])
        side, point = _part(row.get("part")), clean(row.get("position"))
        if not family or not side or not re.fullmatch(r"P(?:E|\d+)" if family == "Power" else r"S\d+", point, re.I):
            issues.append("Identify the contact family, component and original measurement position.")
            continue
        key = (family, "") if (family, "") in criteria else (family, side)
        if key not in criteria:
            issues.append("The recorded contact location has no matching Matrix limit.")
            continue
        groups.setdefault(key, []).append((row, value))
    if groups.keys() != criteria.keys():
        issues.append("Check the missing contact family or component before confirming retention.")
    return {contact_name(*key): group for key, group in groups.items()}
