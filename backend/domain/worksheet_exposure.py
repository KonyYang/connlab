"""Verify stated exposure facts without interpreting them as a measured result."""
from decimal import Decimal, localcontext
import re


# Input has already been normalized (NFKC, casefolded). A number in a range
# or alongside another unit is never extracted as a standalone equality.
_PART = re.compile(r'(?<!\d),|,(?!\d)|[;。!?]|\.(?!\d)|\band\b')
_NUMBER = r'\d+(?:\.\d+)?'
_TIME = r'(?:h(?:ours?|rs?)?|min(?:ute)?s?|s(?:ec(?:ond)?s?)?)(?![a-z])|小时|分钟?|秒钟?'
_DWELL = r'(?:dwell(?: time)?|驻留(?:时间)?|停留(?:时间)?|保温(?:时间)?)'
_DWELL_VALUE = re.compile(rf'({_NUMBER})\s*[-‐‑]?\s*({_TIME})')
_DWELL_PREFIX = re.compile(rf'^{_DWELL}\s*(?:[:=]|of|is|was|为)?\s*')
_DWELL_SUFFIX = re.compile(rf'\s*[-/]?\s*{_DWELL}$')
_COVERAGE = re.compile(r'(?<![\d/])(\d+)\s*(?:/|(?:out )?of)\s*(\d+)\s*(?=cycles?(?![a-z])|次循环|个循环)')
_CYCLES = re.compile(
    r'(?:(?:(?:test(?:ing)? (?:was )?)?(?:completed|finished) |(?:测试|试验)?(?:已)?完成\s*))?'
    rf'(?:after |all )?({_NUMBER})\s*'
    r'(?:cycles?\b|次循环|个循环|循环)(?:\s*(?:completed|finished|已完成))?'
    rf'|(?:cycle count|cycles|循环(?:次数)?)\s*[:=为]?\s*({_NUMBER})\s*次?')
# Detect an explicit dwell claim even if its stated unit is unsupported.
# Conversion remains limited to the units in _TIME.
_MENTION = re.compile(
    rf'\d\s*[-‐‑]?\s*[^\W\d_]{{1,20}}\s*[-/]?\s*{_DWELL}|'
    rf'\d\s*[-‐‑]?\s*(?:cycles?(?![a-z])|次(?:循环)?|个循环|循环|{_TIME})|'
    rf'(?:{_DWELL}|cycle count|cycles(?: completed)?|循环次数)\s*(?:[:=]|为)?\s*[<>≤≥]?\s*\d')


def partial_cycles(text):
    return any(Decimal(checked) != Decimal(total) or Decimal(total) == 0 for checked, total in _COVERAGE.findall(text))


def _fact(part):
    if not partial_cycles(part):
        part = _COVERAGE.sub(r'\2 ', part)
    if cycles := _CYCLES.fullmatch(part):
        return 'cycles', Decimal(cycles[1] or cycles[2])
    stripped = _DWELL_PREFIX.sub('', part)
    if stripped == part:
        stripped = _DWELL_SUFFIX.sub('', part)
    if stripped != part and (duration := _DWELL_VALUE.fullmatch(stripped)):
        number, unit = duration.groups()
        factor = 3600 if unit.startswith(('h', '小时')) else 60 if unit.startswith(('min', '分')) else 1
        with localcontext() as ctx:
            ctx.prec = len(number) + 4
            return 'dwell', Decimal(number) * factor
    return None


def _planned(condition, kind):
    # A second mention of the same quantity makes the baseline ambiguous.
    mentions = []
    for part in _PART.split(condition):
        if not _MENTION.search(part):
            continue
        if kind == 'cycles' and not re.search(r'cycles?|次|循环', part):
            continue
        if kind == 'dwell' and not re.search(_DWELL, part):
            continue
        mentions.append(_fact(part.strip()))
    return mentions[0] if len(mentions) == 1 else None


def check_exposure(condition, text, field):
    """Remove only checked, equal clauses. Keep all other observations for verdict checks."""
    if not _MENTION.search(text):
        return text
    remaining = []
    for clause in _PART.split(text):
        clause = clause.strip()
        if not _MENTION.search(clause):
            remaining.append(clause)
            continue
        # Keep a leading verdict for the later Pass/Fail consistency check.
        if verdict := re.match(r'^(pass|fail|通过|未通过|不?合格)\s*[: ]\s*', clause):
            remaining.append(verdict[1])
            clause = clause[verdict.end():]
        clause = re.sub(r'^(?:actual\b|实际)\s*[:=]?\s*', '', clause)
        clause = re.sub(r'^cycles completed(?=\s*[:=])', 'cycles', clause)
        fact = _fact(clause)
        if not fact or fact != _planned(condition, fact[0]):
            raise ValueError(f'Check the cycles and dwell time in {field} against the Matrix condition.')
    return '; '.join(filter(None, remaining))


# Sample allocation and plan references are not assertions about the run.
# Restrict this check to explicit dwell values and actual/completed cycle counts.
_PLANNED = re.compile(r'\b(?:required|planned|target|specified)\b|要求|目标|计划')
_ACTUAL = re.compile(r'\b(?:actual|completed|finished|only)\b|实际|完成')


def conflicting_sample_exposure(condition, text):
    """Tested needs a comparable contradiction, not the stricter evidence needed for a verdict."""
    for part in _PART.split(text):
        if not _ACTUAL.search(part) and (_PLANNED.search(part) or not re.search(_DWELL, part)):
            continue
        clause = re.sub(r'^(?:actual\b|实际)\s*[:=]?\s*', '', part.strip())
        clause = re.sub(r'^cycles completed(?=\s*[:=])', 'cycles', clause)
        if (fact := _fact(clause)) and (plan := _planned(condition, fact[0])) and fact != plan:
            return True
    return False


def check_sample_exposure(condition, text):
    for part in _PART.split(text):
        actual = _ACTUAL.search(part)
        if _PLANNED.search(part) and not actual:
            continue
        if (re.search(_DWELL, part) or _COVERAGE.search(part)
                or (actual and re.search(r'cycles?|循环', part))):
            check_exposure(condition, part, 'Sample note')
