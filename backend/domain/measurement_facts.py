"""Electrical measurement facts and shared observation scope, independent of Excel formatting."""
import re

from backend.domain.electrical_workbook_blocks import addr, at, clean
from backend.domain.measurement_import_rules import _DIELECTRIC, _NONE
from backend.domain.results_worksheet import _execution_issue


PROJECT_CODE = re.compile(r'DL-\d{4}-\d{2}-\d{3}(?:[a-z][a-z0-9]*)?(?![a-z0-9])', re.I)
_EQUIPMENT = re.compile(r"instrument(?: id| no\.?)?|gau?ge id|last cal\.?|cal due\.?|仪器(?:名称|编号)", re.I)
_LABEL = re.compile(
    r"((?:start|finish|end|test) date|amb(?:ient)? temp|rel\.? hum\.?|instrument(?: id| no\.?)?|"
    r"gau?ge id|(?:开始|结束|测试)日期|仪器编号)(?:\s*[:：]\s*(.*))?", re.I,
)
_NOTE = re.compile(r"^(?:remarks?|observations?|observed|result|notes?|备注|观察|结果|说明)\s*[:：]\s*", re.I)
_EXPLANATION = re.compile(r"^(?:notes?|说明)\s*[:：]\s*", re.I)
_METRIC = re.compile(
    r"(?<![a-z])(?:(ir|insulation resistance|绝缘电阻)|(dwv|dielectric withstand(?:ing)?(?: voltage)?|耐压))(?![a-z])", re.I,
)
_RESISTANCE = re.compile(
    r"(?<![a-z])(?:(llcr|low[ -]level contact resistance|contact resistance,\s*low level)"
    r"|(cr|contact resistance))(?![a-z])", re.I,
)
_DELTA = re.compile(r"(?<![a-z])(?:[Δ∆]\s*r|delta\s*r)(?![a-z])", re.I)
_RESISTANCE_SUBJECT = re.compile(
    rf"(?:{_RESISTANCE.pattern}|{_DELTA.pattern})", re.I,
)
_SEPARATOR = re.compile(
    r"[,，/；;。\n]\s*(?:(?:and|but|however|whereas)\b[,\s]*|但(?:是)?\s*)?|(?<=\.)\s+|"
    r"\b(?:and|but|however|whereas)\b[,\s]*|但(?:是)?\s*", re.I,
)
_PHASE = re.compile(r"(?<![a-z])(?:initial|final|after)(?![a-z])|初测|终测|最终", re.I)
_REFERENCE = re.compile(r"\b(?:group\s+[\w.-]+|steps?(?=\d|\b))", re.I)
_PASS = re.compile(r"(?<![a-z])(?:pass(?:ed)?|ok|normal|no defects?)(?![a-z])|通过|合格|正常", re.I)
# Remove an explicit denial only where it occurs. A later failure in the same
# cell still matters, even after a passing retest or a manual declaration.
_FINDING = r"(?:failures?|failed|ng|abnormal(?:ity|ities)?|anomal(?:y|ies))"
_ABSENT = re.compile(
    r"\b(?:no|without)\s+(?:evidence of\s+)?(?:(?:ir|dwv|llcr|cr|test)\s+)?"
    rf"{_FINDING}(?:\s+(?:or|and)\s+{_FINDING})?\b|"
    r"\b0 failures?\b|\b(?:failure|abnormality)\s+(?:was\s+)?not\s+(?:observed|found|detected)\b|"
    r"\b(?:did not|didn't)\s+fail\b|\bnot (?:failed|aborted|interrupted|skipped|terminated|cancell?ed)\b|\b(?:failure|pass\s*/\s*fail) criteri(?:on|a)\b|"
    r"(?:未|无|没有)(?:见|发现|出现|发生|观察到)?\s*(?:失败|不合格|不符合要求|异常|超标|超限|中止|终止|取消)", re.I,
)
_ADVERSE = re.compile(
    r"(?<![a-z0-9])(?:fail(?:s|ed|ures?)?|abnormal(?:ity|ities)?|anomal(?:y|ies)|not (?:pass(?:ed)?|ok)|"
    r"out of spec(?:ification)?|aborted|interrupted|skipped|terminated|cancell?ed|ng)(?![a-z0-9])|"
    r"中止|(?:测试|试验)(?:取消|终止)|(?:取消|终止)(?:测试|试验)|不合格|不符合要求|未通过|不通过|失败|异常|超标|超限", re.I,
)
_REPEAT = re.compile(r"\b(?:re[ -]?test(?:ed|ing)?|replacement|supersed(?:es|ed))\b|复测|重测|复试|替代|替换", re.I)
_NO_REPEAT = re.compile(
    r"\b(?:no|not a)\s+re[ -]?test\b|\bre[ -]?test\s+not\s+(?:required|needed|necessary)\b|"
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


def _verdict(text):
    return (any(p.search(text) for p in (_PASS, _ADVERSE, _REPEAT, _EVENT))
            or _execution_issue(condition="", description=text, method="", sample_note=""))


def _statements(text):
    """Split after a verdict, never inside a list of shared subjects."""
    start = 0
    for marker in _SEPARATOR.finditer(text):
        before = text[start:marker.start()]
        if not before.strip():
            continue
        if re.search(r"\bstep\s+no\.$", before, re.I):
            continue
        # A label can introduce a new subject ("Result: DWV failed") or
        # continue the previous verdict ("Result: NG").
        following = _NOTE.sub("", text[marker.end():])
        subject = any(p.match(following) for p in (_METRIC, _RESISTANCE_SUBJECT, _PHASE, _REFERENCE))
        guidance = _GUIDANCE.search(_NOTE.sub("", before.strip()))
        if marker[0][0] not in ";；。\n" and text[marker.start()-1] != ".":
            contrast = re.search(r"but|however|whereas|但", marker[0], re.I)
            if not subject or (not contrast and (guidance or not _verdict(before))):
                continue
        elif not subject and not guidance and (_RESISTANCE_SUBJECT.search(before) or _METRIC.search(before)):
            # "Final LLCR failed; retest passed" is one adverse record.
            # Carry neither the result nor its Step into a new named test.
            if _REPEAT.match(text, marker.end()) or _NOTE.match(text[marker.end():]):
                continue
        yield before.strip()
        start = marker.end()
    if text[start:].strip():
        yield text[start:].strip()


def measurement_clauses(text):
    """Carry common context within a Group set, never across explicit Group or discipline changes."""
    group = metric = delta = ""
    group_tokens = ()
    for part in _statements(_NOTE.sub("", text.strip())):
        names = [*_METRIC.finditer(part), *_RESISTANCE.finditer(part)]
        groups = list(re.finditer(r"\bgroup\s+[a-z0-9]+(?:[-.][a-z0-9]+)*", part, re.I))
        if groups:
            current_tokens = tuple(sorted(match[0].casefold() for match in groups))
            if current_tokens != group_tokens:
                metric = delta = ""
            group_tokens = current_tokens
            group = groups[0][0] if len(groups) == 1 else ""
        deltas = list(_DELTA.finditer(part))
        phased = _PHASE.search(part) or _REFERENCE.search(part)
        if names:
            metric = names[0][0] if len(names) == 1 else ""
        if deltas:
            delta = deltas[0][0] if len(deltas) == 1 else ""
            if metric and not _RESISTANCE.fullmatch(metric):
                metric = ""
        if not names:
            if metric and phased and (not deltas or _RESISTANCE.fullmatch(metric)):
                part = metric + " " + part
            elif delta and not deltas and phased:
                part = delta + " " + part
        if group and not groups and (names or deltas or phased):
            part = group + " " + part
        yield part


def is_verdict_note(text):
    """Unlike a bare phase caption, a textual verdict is not a new measurement row."""
    return bool(_verdict(text) or _GUIDANCE.search(text))


def _applicable(text, metric):
    # A generic verdict belongs to both tests. Named verdicts, including
    # "Sample #1 failed IR test", affect only the indicated measurement.
    for part in measurement_clauses(text):
        part = part.strip()
        if not part or _GUIDANCE.search(part):
            continue
        metrics = {"ir" if m[1] else "dwv" for m in _METRIC.finditer(part)}
        if not metrics and _RESISTANCE_SUBJECT.search(part):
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
    r"^(?:(?:group\s+[\w.-]+|initial|final|llcr|cr|ir|dwv|test|sample)\s+)*"
    r"(?:(?:requirements?|instructions?|examples?|templates?|(?:failure |pass\s*/\s*fail )?criteria)\s*[:：]|"
    r"(?:shall|must|if)\b|如发生|若发生|(?:要求|示例|模板|判定标准)\s*[:：])", re.I,
)
_TEST_CONTEXT = re.compile(
    r"\b(?:test(?:ing)?|sample|specimen|group|step|result|observed|occurred|recorded|detected)\b|"
    r"\bre[ -]?test(?:ed|ing)?\b|测试|试验|样品|测量|复测|重测|复试|替代记录|替换记录|击穿|闪络|拉弧", re.I,
)


def outside_findings(text):
    """Yield (metric, retest, adverse) for records outside the normal header."""
    if not (_ADVERSE.search(text) or _REPEAT.search(text) or _EVENT.search(text)
            or (_METRIC.search(text) and _execution_issue(condition="", description=text, method="", sample_note=""))):
        return
    for part in measurement_clauses(text):
        note = _NOTE.sub("", part.strip()).strip(" .")
        if not note or _GUIDANCE.search(note):
            continue
        repeat, adverse = _risks(note)
        event = _EVENT.search(_NEGATED_EVENT.sub(" ", note))
        named = _METRIC.search(note)
        if named and _execution_issue(condition="", description=note, method="", sample_note=""):
            adverse = True
        if not (named or _TEST_CONTEXT.search(note) or _ADVERSE.fullmatch(note)
                or _REPEAT.fullmatch(note) or _EVENT.fullmatch(note)):
            continue
        if event:
            yield "dwv", repeat, True
        if not named and _RESISTANCE_SUBJECT.search(note):
            continue
        if (repeat or adverse) and not named and not event:
            yield "", repeat, adverse  # Unqualified verdict on the current form only.
        elif (repeat or adverse) and named:
            for metric in ("ir", "dwv"):
                if event and metric == "dwv":
                    continue
                for clause in _applicable(note, metric):
                    yield metric, repeat, adverse


def record_note(block, pos, raw):
    """Retain the relevant clauses for both the evidence display and the block fingerprint."""
    note = _NOTE.sub("", raw)
    if not note:
        return ""
    explanation = _EXPLANATION.match(raw) or _EXPLANATION.match(note)
    body = _EXPLANATION.sub("", note)
    note = "; ".join(_applicable(body, block["metric"]))
    if not note:
        return ""
    repeat, adverse = _risks(note)
    if repeat:
        block["retest"] = True
    if adverse:
        block["issues"].append(f"Review the recorded failure or anomaly at {pos}.")
    if not note.isdigit() and note.casefold() != "test/test condition":
        # v3 retained an explanatory prefix on the first applicable
        # clause. Keep its evidence text without making it a verdict.
        first = note.split("; ", 1)[0]
        prefix = explanation[0] if explanation and body.startswith(first) else ""
        block["facts"][pos] = prefix + note
    return note
