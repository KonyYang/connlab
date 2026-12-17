"""Separate applied conditions and observations from peaks and planned settings."""
from collections import defaultdict
from decimal import Decimal
import re

from backend.domain.electrical_workbook_blocks import clean
from backend.domain.force_review_mapping import components, directions, force_kind
from backend.domain.resistance_import_layout import numeric
from backend.domain.results_worksheet import _check_engagement, engagement_criterion


_PARAMETER = re.compile(
    r"(?<![\w.+-])(\d+(?:\.\d+)?|\.\d+)\s*"
    r"(N\s*[·⋅.]?\s*m|N|s(?:ec(?:onds?)?)?|min(?:utes?)?|V\s*(?:DC|AC)|秒)\b", re.I)
_SAFE = re.compile(
    r"(?:(?:held |maintained )?(?:no|without) (?:visible |mechanical |physical )?"
    r"(?:damage|abnormalit(?:y|ies)|slip(?:page)?|floating|separation|movement|disengagement|breakage)"
    r"(?: observed)?|无(?:损伤|异常|脱落|松动))", re.I)
_FAILED = re.compile(
    r"(?:damage|slippage|separation|movement|disengagement|breakage|abnormality)(?: observed)?"
    r"|(?:发生|出现)?(?:损伤|异常|脱落|松动)", re.I)
_DWV = re.compile(r"\s*[,;]?\s*(?:no (?:evidence of )?breakdown(?: or (?:no )?flash[- ]?over)?)\s*\.?$", re.I)


def _quantities(text):
    values = defaultdict(set)
    for match in _PARAMETER.finditer(text):
        value, symbol = Decimal(match[1]), re.sub(r"\s+", "", match[2].lower())
        if symbol.startswith("min"):
            value *= 60
        key = ("voltage" if symbol.startswith("v") else "force" if symbol == "n" else
               "torque" if symbol.startswith("n") else "duration")
        values[key].add((value, symbol) if key == "voltage" else value)
    return values


def _bare(text):
    return re.sub(r"\s+", " ", _PARAMETER.sub(" ", text)).strip(" ,;:.。")


def _result(direction, text):
    value = _bare(text)
    value = re.sub(r"^(?:applied|held(?: for)?|maintained(?: for)?|for)\s*[,;: ]*", "", value, flags=re.I)
    if direction == "polarisation":
        for result in ("pass", "fail"):
            try:
                _check_engagement("codes", result, value, value, "")
            except ValueError:
                continue
            return result
    elif _SAFE.fullmatch(value):
        return "pass"
    elif _FAILED.fullmatch(value):
        return "fail"
    return ""


def _criteria(target, direction, issues):
    condition = clean(target.get("condition"))
    requirement = clean(target.get("requirement"))
    planned = _quantities(condition)
    if direction != "polarisation":
        return planned, False
    raw = _bare(requirement)
    dwv = bool(_DWV.search(raw))
    if engagement_criterion(_DWV.sub("", raw).strip(" ,;")) != "codes":
        issues.append("Review the different-code engagement criterion and any additional requirements.")
    for key, values in _quantities(requirement).items():
        planned[key].update(values)
    if dwv != bool(planned["voltage"]):
        issues.append("Check the Matrix test voltage, waveform and dielectric criterion.")
    return planned, dwv


def _validate_conditions(direction, planned, source, manual, issues):
    for key in planned.keys() | source.keys() | manual.keys():
        values = source.get(key, set()) | planned.get(key, set()) | manual.get(key, set())
        if len(values) > 1:
            issues.append(f"Check the stated {key} against the Matrix and original record.")
        if any((v[0] if isinstance(v, tuple) else v) <= 0 for v in values):
            issues.append("Applied loads, voltages and hold times must be positive.")
    if direction in {"pull", "torsion"}:
        key = "force" if direction == "pull" else "torque"
        if not planned[key] or not manual.get(key) or set(manual) - {key, "duration"}:
            issues.append(f"Record the actual applied {key} and verify it against the Matrix.")
        if set(source) - {key, "duration"}:
            issues.append("Check the source load and its unit against the planned test.")
    elif "torque" in manual or "torque" in source:
        issues.append("A torque reading cannot establish a sustained load.")


def _duration(row, manual, expected, issues):
    actual = set(manual.get("duration", set()))
    if clean(row.get("duration_s")):
        try:
            actual.add(numeric(row["duration_s"]))
        except ValueError:
            issues.append("Check the recorded hold duration.")
    if not expected or len(actual) != 1 or actual != expected:
        issues.append("Verify the actual hold duration for every specimen.")


def _polarisation_force(row, value, planned, stated, maximum):
    if row["unit"].upper() != "N" or len(planned.get("force", set())) != 1:
        return False
    load, = planned["force"]
    if row.get("quantity") == "peak":
        # A peak over the nominal target does not show what was applied
        # throughout the hold. An explicit maximum still cannot be exceeded.
        return stated.get("force") == {load} and value >= load and (not maximum or value <= load)
    return value == load


def _review_components(direction, measurements, manual, planned, source, maximum, issues):
    results = set()
    for row, value in measurements:
        original = clean(row.get("observation"))
        if original.casefold() == "pass" and manual:
            original = ""  # The engineer can supply an observation missing from the historical table.
        stated = _quantities(" ".join((manual, original)))
        _validate_conditions(direction, planned, source, stated, issues)
        if direction in {"hold", "polarisation"} or planned.get("duration"):
            _duration(row, stated, planned.get("duration") or source.get("duration"), issues)
        if direction == "polarisation" and not _polarisation_force(row, value, planned, stated, maximum):
            issues.append("Verify the actual applied force for the different-code check.")
        if direction == "hold" and row.get("quantity") == "peak":
            issues.append("A peak cannot establish the sustained load.")
        if planned.get("voltage") and stated.get("voltage") != planned["voltage"]:
            issues.append("Record the actual dielectric test voltage and waveform.")
        if not manual and not original:
            issues.append("Record the actual mechanical observation for the tested scope.")
        for note in filter(None, [original, manual]):
            result = _result(direction, note)
            if result:
                results.add(result)
            else:
                issues.append("Describe the actual mechanical observation. A verdict or test instruction is insufficient.")
    if len(results) > 1 and manual:
        issues.append("The stated observation conflicts with the recorded mechanical evidence.")
    return "fail" if "fail" in results else "pass"


def _source_conditions(block, direction):
    source = defaultdict(set)
    for piece in components(block):
        texts = []
        if direction in directions(piece):
            texts.append(clean(piece.get("condition")))
        if direction == "hold" and (piece.get("requires_hold") or "hold" in directions(piece)):
            texts.extend(v for v in piece.get("facts", {}).values()
                         if re.search(r"\b(?:hold|keep|maintained)\b", v, re.I))
        for text in texts:
            for key, values in _quantities(text).items():
                source[key].update(values)
    return source


def observations(block, target, review, groups, limits, issues, body):
    electrical = clean(review.get("observation"))
    note = clean(review.get("force_observation"))
    response = dict(needs_dwv=False, needs_force=False, dwv="", outcome="pass")
    direction = "hold" if "hold" in groups else force_kind(target)
    if direction not in {"hold", "pull", "torsion", "polarisation"}:
        if note or electrical:
            issues.append("Remove the observation belonging to a different measurement.")
        return response
    start = len(issues)
    planned, dwv = _criteria(target, direction, issues)
    source = _source_conditions(block, direction)
    limit = limits.get("hold")
    if direction == "hold" and limit and source.get("force"):
        if limit.unit != "N" or any(not limit.satisfies(load) for load in source["force"]):
            issues.append("The stated hold load does not meet the applicable Matrix requirement.")
    maximum = re.search(r"\bmax(?:imum)?\b|[≤<]", clean(target.get("condition")), re.I)
    readings = groups.get(direction, [])
    response["outcome"] = _review_components(direction, readings, note, planned, source, maximum, issues)
    response["needs_force"] = len(issues) > start or bool(note)
    if note:
        body.append(note)
    elif readings:
        if durations := {clean(row.get("duration_s")) for row, _ in readings} - {""}:
            body.append("Held for " + ", ".join(sorted(durations)) + " s")
        body.extend(dict.fromkeys(row["observation"] for row, _ in readings if row.get("observation")))
    if dwv:
        if electrical not in {"no_breakdown", "breakdown"}:
            issues.append("Record the actual breakdown and flashover observation.")
            response["needs_dwv"] = True
        else:
            response["dwv"] = electrical
            if electrical == "breakdown":
                response["outcome"] = "fail"
                body.append("Breakdown or flashover observed")
            else:
                body.append("No breakdown or flashover")
    elif electrical:
        issues.append("This step does not include an applicable dielectric observation.")
    return response
