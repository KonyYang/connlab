"""Resolve source identities against the confirmed Group and complete Step token."""
import re
from decimal import Decimal

from backend.domain.electrical_workbook_blocks import clean, electrical_step_key, explicit_step
from backend.domain.force_review_contacts import contact_criteria, contact_family
from backend.domain.force_semantics import force_directions, is_mis_mating


_NUMBER = r"(?:\d+(?:\.\d+)?|\.\d+)"
_SPEED = re.compile(rf"({_NUMBER})\s*mm\s*/\s*min\b", re.I)
_PHASE = re.compile(r"\b(initial|final|after|before)\b", re.I)
_BUTTON = re.compile(
    r"(?P<released>\b(?:(?:with )?(?:the )?button\s+(?:is\s+)?(?:released|not pressed|unpressed)|"
    r"without pressing (?:the )?button|unpressed button)\b|未按(?:下)?按钮|不按(?:下)?按钮|松开按钮)"
    r"|(?P<pressed>\b(?:(?:with )?(?:the )?button\s+(?:is\s+)?(?:pressed|depressed)|"
    r"(?:press|pressing|pressed) (?:the )?button)\b|按(?:下)?按钮)"
    r"|(?P<unspecified>\b(?:(?:with|without|the) )?(?:button|latch)\b|按钮)", re.I,
)


def force_kind(target):
    """Recognize a mechanical item by name. An incidental force in a plan is insufficient."""
    label = clean(target.get("test_item") if isinstance(target, dict) else getattr(target, "test_item", target))
    label = " ".join(label.casefold().split())
    if is_mis_mating(label) or re.search(r"\b(?:durability|cycles?|life|visual|inspection)\b", label):
        return ""
    if re.fullmatch(r"polari[sz]ation(?: (?:&|and) coding)?|极性和编码", label):
        return "polarisation"
    if re.fullmatch(r"cable(?: clamp)?(?: resistance to)? pull(?: force| test)?|线缆拉力", label):
        return "pull"
    if re.fullmatch(r"cable(?: clamp)?(?: resistance to)? torsion(?: test)?|线缆扭转", label):
        return "torsion"
    if re.search(r"\b(?:hold(?:ing)?|sustained|maintained)\b|持续保持", label) and "peak" not in label:
        if re.search(r"\b(?:force|retention|load)\b|保持力", label):
            return "hold"
    if re.search(r"\bretention(?: force)?\b|保持力", label):
        return "retention"
    if force_directions(label) and re.search(r"\b(?:force|mf|umf)\b|插入力|拔出力", label):
        return "mating"
    if len(force_directions(label)) == 2:
        return "mating"
    return ""


def required_directions(target):
    kind = force_kind(target)
    if kind == "mating":
        return force_directions(target["test_item"])
    if kind == "retention":
        text = " ".join(clean(target.get(k)) for k in ("test_item", "requirement", "condition", "description"))
        if re.search(r"\b(?:hold(?:ing)?|maintain(?:ed)?|keep|sustained)\b|持续保持", text, re.I):
            return {"retention", "hold"} if re.search(r"\bpeak\b|峰值", text, re.I) else {"hold"}
    return {kind} if kind else set()


def directions(block):
    return set(block.get("directions") or [r["direction"] for r in block.get("records", [])])


def components(block):
    return block.get("components") or [block]


def _applicable(block, target):
    kind, source = force_kind(target), block["kind"]
    if not kind:
        return False
    if kind == "retention" and source in {"retention", "hold"}:
        return directions(block) <= {"retention", "hold"}
    return source == kind and directions(block) <= required_directions(target)


def _group(label):
    return re.sub(r"^(?:group\s*)?#?\s*", "", clean(label).casefold())


def _phase_issue(block, target):
    source = clean(block.get("stage"))
    labels = [source, clean(target.get("description")), clean(target["test_item"])]
    for key, value in block.get("facts", {}).items():
        if re.match(r"item/process", key, re.I) or re.match(r"item/process", value, re.I):
            labels.append(value)
            if is_mis_mating(value) and block["kind"] != "polarisation":
                return True
    token = electrical_step_key(target["step_token"])
    if any(explicit_step(label) not in ("", token) for label in labels):
        return True
    phases = {word.casefold() for label in labels for word in _PHASE.findall(label)}
    index, count = target.get("stage_index", 0), target.get("stage_count", 1)
    if "initial" in phases and (index or phases - {"initial", "before"}):
        return True
    if "final" in phases and (index != count - 1 or "before" in phases):
        return True
    if "after" in phases and (not index and count > 1 or "before" in phases):
        return True
    treatments = set()
    for label in labels + [clean(target.get("condition")), clean(block.get("condition"))]:
        if match := re.search(r"\b(after|before)\s+(.+)", label.casefold()):
            treatment = re.split(r"\bstep\b", match[2])[0].strip(" ,-:()")
            if treatment not in {"", "test", "testing"}:
                treatments.add((match[1], treatment))
    return len(treatments) > 1


def button_states(text):
    return {m.lastgroup for m in _BUTTON.finditer(text)}


def strip_button(text):
    return _BUTTON.sub("", text).strip(" :,()")


def conditions(block, target):
    plan = " ".join(clean(target.get(k)) for k in ("test_item", "condition", "requirement", "description"))
    stated = " ".join(clean(block.get(k)) for k in ("stage", "condition"))
    stated += " " + " ".join(value for key, value in block.get("facts", {}).items()
                             if key not in block.get("specifications", {})
                             and not re.match(r"(?:specification|requirement|limit|要求)", value, re.I))
    planned = {Decimal(value) for value in _SPEED.findall(plan)}
    actual = {Decimal(value) for value in _SPEED.findall(stated)}
    return planned, actual, button_states(plan), button_states(stated)


def standard_condition(target):
    """Peak measurements cannot attest to an additional, unreviewed test condition."""
    if force_kind(target) not in {"mating", "retention"} or "hold" in required_directions(target):
        return True
    condition = _SPEED.sub("", clean(target.get("condition")))
    condition = re.sub(r"\b(?:(?:test )?speed|rate|floating grips|no floating)\b", "", condition, flags=re.I)
    return not strip_button(condition).strip(" ,;:.")


def force_stage_issue(block, target):
    """Apply the same exclusion to an index, a manual choice and recovered evidence."""
    if not _applicable(block, target):
        return True
    speeds, phases = set(), set()
    for piece in components(block):
        if not _applicable(piece, target) or _phase_issue(piece, target):
            return True
        if any(_group(piece.get(k)) not in {"", _group(target["group_label"])} for k in ("group", "sheet_group")):
            return True
        planned, actual, expected, recorded = conditions(piece, target)
        speeds.update(planned | actual)
        phases.update(_PHASE.findall(clean(piece.get("stage")).casefold()))
        if (len(speeds) > 1 or 0 in speeds or {"initial", "final"} <= phases
                or re.search(r"\d\s*mm\s*/\s*(?!min\b)\w+", clean(piece.get("condition")), re.I)
                or len((expected | recorded) - {"unspecified"}) > 1):
            return True
    return False


def force_options(block, targets):
    choices = [target for target in targets if _applicable(block, target)]
    if not choices:
        return [], None, "No matching mechanical direction in this Matrix."
    if not _group(block.get("group") or block.get("sheet_group")):
        return choices, None, "Identify the source Group and record the mapping basis."
    matches = [target for target in choices if not force_stage_issue(block, target)]
    if len(matches) == 1:
        return choices, matches[0], ""
    if not matches:
        return choices, None, "Review the Group, complete Step, stage and test conditions against the Matrix."
    return choices, None, "Several Matrix steps could apply. Identify the source stage and Step."


def complementary_contacts(first, second, target):
    """Only explicitly complementary contact families may share a retention step."""
    if force_kind(target) != "retention" or not contact_criteria(target.get("requirement")):
        return False
    pieces = (first, second)
    return ({contact_family(piece) for piece in pieces} == {"Power", "Signal"}
            and all(directions(piece) == {"retention"} and not force_stage_issue(piece, target)
                    for piece in pieces))
