"""Identity and observations from a single IR/DWV form, independent of Excel formatting."""
import re

from backend.domain.electrical_workbook_blocks import addr, at, clean
from backend.domain.measurement_import_rules import _DIELECTRIC, _NONE
from backend.domain.results_worksheet import _execution_issue


_EQUIPMENT = re.compile(r"instrument(?: id| no\.?)?|gau?ge id|last cal\.?|cal due\.?|仪器(?:名称|编号)", re.I)
_LABEL = re.compile(
    r"((?:start|finish|end|test) date|amb(?:ient)? temp|rel\.? hum\.?|instrument(?: id| no\.?)?|"
    r"gau?ge id|(?:开始|结束|测试)日期|仪器编号)(?:\s*[:：]\s*(.*))?", re.I,
)
_NOTE = re.compile(r"^(?:remarks?|observations?|observed|result|备注|观察|结果)\s*[:：]\s*", re.I)
_METRIC = re.compile(
    r"(?<![a-z])(?:(ir|insulation resistance|绝缘电阻)|(dwv|dielectric withstand(?:ing)?(?: voltage)?|耐压))(?![a-z])", re.I,
)
_RESISTANCE = re.compile(
    r"(?<![a-z])(?:(llcr|low[ -]level contact resistance|contact resistance,\s*low level)"
    r"|(cr|contact resistance))(?![a-z])", re.I,
)
_SEPARATOR = re.compile(r"[,，]\s*(?:(?:and|but)\s+)?|\b(?:and|but)\b\s*|但(?:是)?\s*", re.I)
_PASS = re.compile(r"(?<![a-z])pass(?:ed)?(?![a-z])|通过|合格", re.I)
# Remove an explicit denial only where it occurs. A later failure in the same
# cell still matters, even after a passing retest or a manual declaration.
_FINDING = r"(?:failures?|failed|abnormal(?:ity|ities)?|anomal(?:y|ies))"
_ABSENT = re.compile(
    r"\b(?:no|without)\s+(?:evidence of\s+)?(?:(?:ir|dwv|test)\s+)?"
    rf"{_FINDING}(?:\s+(?:or|and)\s+{_FINDING})?\b|"
    r"\b0 failures?\b|\b(?:failure|abnormality)\s+(?:was\s+)?not\s+(?:observed|found|detected)\b|"
    r"\b(?:did not|didn't)\s+fail\b|\bnot failed\b|\b(?:failure|pass\s*/\s*fail) criteri(?:on|a)\b|"
    r"(?:未|无|没有)(?:见|发现|出现|发生|观察到)?\s*(?:失败|不合格|不符合要求|异常|超标|超限)", re.I,
)
_ADVERSE = re.compile(
    r"(?<![a-z0-9])(?:fail(?:s|ed|ures?)?|abnormal(?:ity|ities)?|anomal(?:y|ies)|not (?:pass(?:ed)?|ok)|"
    r"out of spec(?:ification)?)(?![a-z0-9])|不合格|不符合要求|未通过|不通过|失败|异常|超标|超限", re.I,
)
_REPEAT = re.compile(r"\b(?:re[ -]?test(?:ed|ing)?|replacement|supersed(?:es|ed))\b|复测|重测|复试|替代|替换", re.I)
_NO_REPEAT = re.compile(
    r"\b(?:no|not a)\s+re[ -]?test\b|\bre[ -]?test\s+not\s+required\b|"
    r"\bre[ -]?test\s*[:：]\s*no(?=\s*(?:[.,;。；，]|$))|(?:无需|未|不需要|非)复测|复测\s*[:：]\s*否", re.I,
)


def record_header(block, sheet, area):
    """Look above Item/Process, but never cross into the preceding or neighboring form."""
    first, left, _, right = area
    top = first
    while top > 1:
        label = clean(at(sheet, top - 1, left)).casefold()
        if label in {"units", "min", "max", "average", "stdev"} or "item/process" in label:
            break
        top -= 1
    facts, equipment = block["facts"], {}
    for row in range(top, first):
        pending = ""
        for col in range(left, right):
            raw = clean(at(sheet, row, col))
            if not raw:
                continue
            pos = addr(row, col)
            if _EQUIPMENT.fullmatch(raw):
                equipment[col] = raw
            elif match := _LABEL.fullmatch(raw):
                pending = match[1]
                if match[2]:
                    facts[pos] = f"{pending}: {match[2]}"
                    pending = ""
            elif pending:
                facts[pos] = f"{pending}: {raw}"
                pending = ""
            elif _NOTE.match(raw) or _REPEAT.search(raw) or _ADVERSE.search(raw):
                # A finding between two forms is assigned once by the sheet scan.
                if not any(outside_findings(raw)):
                    record_note(block, pos, raw)
            elif col in equipment:
                facts[pos] = f"{equipment[col]}: {raw}"


def measurement_clauses(text):
    """Split adjacent verdicts. A shared subject such as 'LLCR and IR failed' stays together."""
    for part in re.split(r"[;\n；。]|(?<=\.)\s+", text):
        start = 0
        if _RESISTANCE.search(part) and not _GUIDANCE.search(_NOTE.sub("", part.strip())):
            for marker in _SEPARATOR.finditer(part):
                if not (_METRIC.match(part, marker.end()) or _RESISTANCE.match(part, marker.end())):
                    continue
                previous = part[start:marker.start()]
                if (any(pattern.search(previous) for pattern in (_PASS, _ADVERSE, _REPEAT, _EVENT))
                        or _execution_issue(condition="", description=previous, method="", sample_note="")):
                    yield previous
                    start = marker.end()
        yield part[start:]


def _applicable(text, metric):
    # A generic verdict belongs to both tests. Named verdicts, including
    # "Sample #1 failed IR test", affect only the indicated measurement.
    text = re.sub(r"((?:pass|fail)(?:ed)?|通过|合格)\s*(?:[,，]|but|and)\s*(?=ir|dwv|耐压|绝缘电阻)",
                  r"\1;", text, flags=re.I)
    for part in measurement_clauses(text):
        part = part.strip()
        if not part:
            continue
        metrics = {"ir" if m[1] else "dwv" for m in _METRIC.finditer(part)}
        if not metrics and _RESISTANCE.search(part):
            if not _EVENT.search(_NEGATED_EVENT.sub(" ", part)):
                continue
            metrics = {"dwv"}  # An explicit dielectric event still needs review on a mixed form.
        if not metrics and (_NONE.fullmatch(part.rstrip(".")) or
                            re.fullmatch(rf"{_DIELECTRIC}|未?击穿|闪络", part.rstrip("."), re.I)):
            metrics = {"dwv"}
        if not metrics or metric in metrics:
            yield part


def _risks(note):
    return bool(_REPEAT.search(_NO_REPEAT.sub(" ", note))), bool(_ADVERSE.search(_ABSENT.sub(" ", note)))


# Outside the labelled observation fields, only affirmative test evidence can
# block a result. Absence and instructions are never a positive observation.
_EVENT = re.compile(rf"\b{_DIELECTRIC}\b|击穿|闪络|拉弧", re.I)
_NEGATED_EVENT = re.compile(
    rf"\b(?:{_NONE.pattern}|(?:no dwv|without) {_DIELECTRIC}|breakdown voltage)\b|"
    rf"\b{_DIELECTRIC}\s+(?:was\s+)?not\s+(?:observed|seen|detected|found)\b|"
    r"(?:未|无|没有)(?:见|发现|出现|发生|观察到)?\s*(?:击穿|闪络|拉弧)(?:[、或和及/](?:击穿|闪络|拉弧))*", re.I,
)
_GUIDANCE = re.compile(
    r"^(?:(?:ir|dwv)\s+)?(?:requirements?|instructions?|example|template|criteria)\s*[:：]|"
    r"^(?:if\b|如发生|若发生|要求[:：])|^(?:(?:ir|dwv|test|sample)\s+)?(?:shall|must)\b", re.I,
)
_TEST_CONTEXT = re.compile(
    r"\b(?:test(?:ing)?|sample|specimen|group|step|result|observed|occurred|recorded|detected)\b|"
    r"\bre[ -]?test(?:ed|ing)?\b|测试|试验|样品|测量|复测|重测|复试|替代记录|替换记录|击穿|闪络|拉弧", re.I,
)


def outside_findings(text):
    """Yield (metric, retest, adverse) for records outside the normal header."""
    if not (_ADVERSE.search(text) or _REPEAT.search(text) or _EVENT.search(text)):
        return
    for part in measurement_clauses(text):
        note = re.sub(r"^(?:notes?|说明)\s*[:：]\s*", "", _NOTE.sub("", part.strip()), flags=re.I).strip(" .")
        if not note or _GUIDANCE.search(note):
            continue
        repeat, adverse = _risks(note)
        event = _EVENT.search(_NEGATED_EVENT.sub(" ", note))
        named = _METRIC.search(note)
        if not (named or _TEST_CONTEXT.search(note) or _ADVERSE.fullmatch(note)
                or _REPEAT.fullmatch(note) or _EVENT.fullmatch(note)):
            continue
        if event:
            yield "dwv", repeat, True
        if not named and _RESISTANCE.search(note):
            continue
        if (repeat or adverse) and not named and not event:
            yield "", repeat, adverse  # Unqualified verdict on the current form only.
        elif (repeat or adverse) and named:
            for metric in ("ir", "dwv"):
                if event and metric == "dwv":
                    continue
                for clause in _applicable(note, metric):
                    if any(signals := _risks(clause)):
                        yield metric, *signals


def record_note(block, pos, raw):
    """Retain the relevant clauses for both the evidence display and the block fingerprint."""
    note = _NOTE.sub("", raw)
    if not note:
        return ""
    note = "; ".join(_applicable(note, block["metric"]))
    if not note:
        return ""
    repeat, adverse = _risks(note)
    if repeat:
        block["retest"] = True
    if adverse:
        block["issues"].append(f"Review the recorded failure or anomaly at {pos}.")
    if not note.isdigit() and note.casefold() != "test/test condition":
        block["facts"][pos] = note
    return note
