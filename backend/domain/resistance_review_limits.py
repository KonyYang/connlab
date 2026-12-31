"""Use Matrix semantics for each explicitly identified resistance channel and stage."""
import re
from decimal import Decimal

from backend.domain.electrical_workbook_blocks import clean
from backend.domain.report_result_semantics import number
from backend.domain.resistance_import_layout import category_name
from backend.domain.results_worksheet import measurement_text
from backend.domain.step_semantics import llcr_limit, llcr_quantity


def category_key(label):
    return category_name(label).casefold()


_FOLLOW = re.compile(r"^(?:after|final)\b", re.I)
_STAGE = re.compile(r"^(?:initial|after(?:\s+test)?|final)\b[ :：-]*", re.I)
_SECTION = re.compile(r"\s*[,，;；\n]+\s*(?=(?:after|final)\b)", re.I)
_CHANNEL = re.compile(r"([a-z][a-z0-9_-]*)(?:\s+(?:pins?|contacts?))?\s*:?\s*(.+)", re.I)
_CONDITION = re.compile(
    r"(\d+(?:\.\d+)?)\s*mV\s*((?i:max(?:imum)?))?\s*[,，;；/]\s*"
    r"(\d+(?:\.\d+)?)\s*mA\s*((?i:max(?:imum)?))?(?:\s*[,，;；]\s*(.+))?", re.S
)


def _single(text, index):
    reading = llcr_limit(text, index)
    if not reading:
        return None
    op, threshold, clause = reading
    if not index and _FOLLOW.match(clause):
        return None
    return llcr_quantity(text, index), op, threshold


def _limits(text, index, channels, final):
    # Reuse 3A's comparison and SI scale for both single and qualified
    # requirements. A single unnamed limit cannot stand in for missing channels.
    text = clean(text)
    if index and not final and re.search(r"\bfinal\b", text, re.I):
        return None
    if len(channels) == 1 and (constraint := _single(text, index)):
        return {next(iter(channels)): constraint}
    sections = _SECTION.split(text)
    if len(sections) > 2:
        return None
    section = sections[-1 if index else 0]
    if index and re.match(r"initial\b", section, re.I) or not index and _FOLLOW.match(section):
        return None
    limits = {}
    for part in re.split(r"[,，;；\n]+", _STAGE.sub("", section)):
        channel = _CHANNEL.fullmatch(part.strip())
        if not channel:
            return None
        key = category_key(channel[1])
        limit = _single(channel[2], index)
        if key not in channels or key in limits or not limit:
            return None
        limits[key] = limit
    return limits if limits.keys() == channels else None


def _condition(text):
    match = _CONDITION.fullmatch(clean(text))
    if not match or Decimal(match[1]) <= 0 or Decimal(match[3]) <= 0:
        return None, ""
    return (Decimal(match[1]), bool(match[2]), Decimal(match[3]), bool(match[4])), match[5] or ""


def _llcr_specs(block, target, issues, notes):
    specifications = dict(block.get("specifications", {}))
    planned, extra = _condition(target["condition"])
    if not planned or extra:
        issues.append("Check the Matrix LLCR voltage and current conditions.")
    if not block.get("conditions"):
        notes.append("Check the applied LLCR voltage and current against the Matrix.")
    for cell, recorded in block.get("conditions", {}).items():
        actual, inline = _condition(recorded)
        if not actual or actual != planned:
            issues.append(f"Check the voltage and current conditions at {cell} against the Matrix.")
        if inline:
            specifications[cell] = inline
    return specifications


_AMP = r"(\d+(?:\.\d+)?)\s*A"
_CHANNEL_AMP = re.compile(rf"(?:(.+?)\s*:?\s+)?{_AMP}(?:\s*(?:/|(?i:per)\s+)(.+))?")


def _currents(text, channels):
    currents = {}
    for part in re.split(r"[,，;；\n]+", clean(text)):
        match = _CHANNEL_AMP.fullmatch(part.strip())
        if not match or match[1] and match[3]:
            return {}
        key = category_key(match[1] or match[3])
        if not key and len(channels) == 1:
            key = next(iter(channels))
        if key not in channels or key in currents:
            return {}
        currents[key] = number(match[2])
    return currents if currents.keys() == channels else {}


def voltage_drop_rule(step):
    """A standalone contact test with one stated current and an explicit mV limit."""
    name = step.get("test_item") or step.get("test") or ""
    if not re.fullmatch(r"Contact Resistance(?:\s*\(Voltage Drop\))?", name.strip(), re.I):
        return None
    text = measurement_text(step.get("requirement")).replace("<=", "≤")
    decimal = r"(\d+(?:\.\d+)?|\.\d+)"
    limit = re.fullmatch(rf"(?:(?i:Voltage Drop):?)?([≤<]){decimal}mV", text)
    current = re.fullmatch(rf"{decimal}A(?:\s*DC)?", measurement_text(step.get("condition")))
    if limit and current and Decimal(current[1]) > 0:
        return ("<=" if limit[1] == "≤" else "<"), Decimal(limit[2]), current[1]
    return None


def measured_millivolts(row):
    """Use source voltage directly. A rounded derived resistance must never decide a drop limit."""
    if row.get("source_unit") not in ("mV", "V") or number(row.get("bulk_value") or 0):
        raise ValueError("Check the measured voltage unit and bulk correction for the voltage drop.")
    return number(row["raw_value"]) * (1000 if row["source_unit"] == "V" else 1)


def cr_specified_currents(target, categories):
    """The specified amperes come from the confirmed Matrix, by measured category."""
    channels = {category_key(category) for category in categories}
    if len(channels) == 1 and (rule := voltage_drop_rule(target)):
        return {next(iter(channels)): Decimal(rule[2])}
    return _currents(target["condition"], channels)


def _actual_cr(row, value, current):
    cells = row["source_cells"]
    if (row.get("current_source") != "measured" or not cells.get("current") or not cells.get("value")
            or cells["current"] == cells["value"] or row.get("source_unit") not in ("mV", "V")):
        return False
    try:
        amperes = number(row.get("current_a"))
        voltage = number(row["raw_value"])
        bulk = number(row["bulk_value"]) if row.get("bulk_value") is not None else Decimal(0)
    except ValueError:
        return False
    if amperes <= 0 or amperes != current or bulk < 0:
        return False
    return value == (voltage - bulk) / amperes * (1000 if row["source_unit"] == "V" else 1)


def _check_cr(block, target, groups, channels, issues):
    planned = cr_specified_currents(target, channels)
    if not planned or block["quantity"] != "absolute":
        issues.append("Check the required CR current and absolute resistance limit for each category.")
        return
    for cell, text in block.get("conditions", {}).items():
        if _currents(text, channels) != planned:
            issues.append(f"Check the CR current at {cell} against the Matrix.")
    for name, rows in groups.items():
        current = planned[category_key(name)]
        for row, value in rows:
            if not _actual_cr(row, value, current):
                issues.append(f"{name}: verify the voltage, bulk correction and actual current against {current} A.")
                break


def resistance_limits(block, target, groups, issues, notes):
    # Final can be the only recorded measurement, so use its semantic phase.
    phase = target["stage_index"] or int(bool(_FOLLOW.match(clean(block["stage"]))))
    channels = {category_key(label) for label in groups}
    if block["metric"] == "cr":
        prior = len(issues)
        _check_cr(block, target, groups, channels, issues)
        if rule := voltage_drop_rule(target):
            if len(issues) > prior:
                return {}
            for cell, text in block.get("specifications", {}).items():
                if voltage_drop_rule(dict(target, requirement=text)) != rule:
                    issues.append(f"Check the voltage limit at {cell} against the Matrix.")
                    return {}
            return {category: ("voltage_drop", *rule[:2]) for category in channels}
    final = target["stage_index"] == target["stage_count"] - 1
    limits = _limits(target["requirement"], phase, channels, final)
    if not limits or any(quantity != block["quantity"] for quantity, _, _ in limits.values()):
        issues.append("Check the Matrix stage, required resistance categories, limits and quantity.")
        return {}
    if block["quantity"] == "delta" and (not phase or target.get("delta_r_enabled") is False):
        issues.append("Check the initial reference and Matrix ΔR setting.")
    specs = (_llcr_specs(block, target, issues, notes)
             if block["metric"] == "llcr" else block.get("specifications", {}))
    for cell, text in specs.items():
        if _limits(text, phase, channels, final) != limits:
            issues.append(f"Check the resistance limits at {cell} against the Matrix.")
    return limits
