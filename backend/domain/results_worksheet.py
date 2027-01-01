"""Shared observation checks for original report text and signed Chapter 6 observations."""
from dataclasses import dataclass
from decimal import Decimal, localcontext
import re
from unicodedata import normalize

from backend.domain.electrical_workbook_blocks import step_families
from backend.domain.force_semantics import is_mis_mating
from backend.domain.inspection_presets import (
    check_combined_observation, conflicting_context, observation_candidate, observation_pair, remaining_context,
    unperformed_observation,
)
from backend.domain.worksheet_exposure import (
    check_exposure, check_sample_exposure, conflicting_sample_exposure, partial_cycles,
)
from backend.domain.worksheet_sample_notes import sample_execution_text


MAX_WORKSHEET_CELL_LENGTH = 16_384


# Avoid normalizing superscripts into ordinary digits (10⁶ and 106 differ).
_TYPOGRAPHY = str.maketrans({'–': '-', '‑': '-', '−': '-', '℃': '°C', '℉': '°F',
                             **{chr(i): chr(i - 0xFEE0) for i in range(0xFF01, 0xFF5F)}})


def measurement_text(text):
    """Normalize typography only. Preserve signs, decimal points, units and comparators."""
    value = normalize('NFC', text or '').translate(_TYPOGRAPHY)
    value = ' '.join(value.split()).rstrip('.。;；')
    value = re.sub(r'(?<=\d)\s*[xX×](?=\s|$)', '×', value)
    value = re.sub(r'(?<=\d)\s+(?=[a-zA-Z°Ω%])', '', value)
    return re.sub(r'\s*([<>≤≥=])\s*', r'\1', value)


def authored_fields(row):
    if 'body_fields' in row:
        return row['body_fields']
    # Before B3-B.1 plain autosaves carried no origin flag. Never adopt a
    # legacy suggestion, inferred deletion, or unedited professional projection.
    if row.get('suggestion_id') or row.get('removed_from') or row.get('undo_of'):
        return {}
    return {name: 'set' for name in ('result', 'comment')
            if row[name] and row[name] != row['base_' + name] and not row['base_' + name]}


DWV_OBSERVATION = (r'No (?:evidence of )?arc[- ]?over(?:\s*,\s*(?:(?:and|or)\s+)?|\s+(?:and|or)\s+)'
                   r'(?:no\s+)?(?:insulation )?breakdown|No breakdown')
# These execution markers also appear among the broader report placeholders.
# A note such as "TBD" about a secondary detail alone does not prove a skipped test.
_TO_BE = r'to[\s_‐–—-]+be[\s_‐–—-]+'
_NOT_PERFORMED = r'not (?:yet )?(?:performed|conducted|measured)'
_NO_TEST = r'no (?:tests?|inspection) (?:was |were )?(?:performed|conducted|executed|carried out|run)'
_NOT_FINISHED = r'incomplete|on[ -]?going|in progress|not (?:yet )?(?:completed?|tested|started)'
PLACEHOLDER = re.compile(
    rf'\b(?:t[\s._‐–—-]*b[\s._‐–—-]*[cd]|{_TO_BE}'
    r'(?:confirmed|determined|defined|decided|verified|tested|assigned)|'
    rf'awaiting (?:confirmation|results?)|{_NOT_PERFORMED}|not (?:yet )?(?:confirmed|available|recorded)|'
    r'no (?:results?|data|observations? recorded)|unconfirmed|unknown)\b'
    r'|待确认|待定|待测|未完成|未测试|未确认|[≤≥=<>]\s*_|_{2,}')
_DEFECT = (r'(?:failures?|damage[ds]?|detriment|cracks?|cracked|(?:insulation )?breakdowns?|'
           r'flash[- ]?overs?|arc[- ]?overs?|arcing|defects?|deformation|corrosion|'
           r'scratches|scratched|fractures?|abnormalities|broken)')
# A comma can introduce a separate adverse observation. Only consume it as a
# list separator in the established DWV wording, followed by a clause boundary.
ABSENT_DEFECT = re.compile(
    rf'\b(?:{DWV_OBSERVATION})(?=\s*[,;.]|$)'
    r'|\b(?:no|without)\s+(?:any )?(?:(?:signs?|evidence) of )?(?:(?:visible|obvious|mechanical|physical)\s+)*'
    + _DEFECT + r'(?:\s*(?:/|\band\b|\bor\b)\s*' + _DEFECT + r')*\b'
    r'|\b' + _DEFECT + r' (?:was |were |is |are |did )?not (?:observed|detected|found|present|seen|occur)\b'
    r'|(?:未见|未发现|未发生|没有|未|无)(?:击穿|闪络|损伤|裂纹|异常)', re.I)
ADVERSE_RESULT = re.compile(
    r'\b(?:' + _DEFECT + r'|n\.?g|(?:did|does|do) not (?:meet|satisfy|comply)|not (?:ok|met|acceptable|compliant)|'
    r'out of (?:spec(?:ification)?|tolerance|range)|below minimum|above maximum|exceeds? (?:the )?limit)\b'
    r'|不合格|不符合|未通过|超标|击穿|闪络|损伤|裂纹|异常')


# A familiar title alone cannot turn a combined criterion into a visual observation.
_VISUAL = re.compile(r'visual(?: inspection| examination)?|examination|外观检查|目视检查')
_MEASURED = re.compile(
    r'\d\s*(?:[µμnumkmg]?(?:v(?:ac|dc)|[avwΩ]|ohms?|n|hz|pa|f)|kgf|lbf|mm|°c|℃|cycles?)\b', re.I)
_SPECIALIST = re.compile(
    r'[<≥≤>±Ω%]|\b(?:force|resistance|dielectric|temperature|current|voltage|torque|leakage|'
    r'breakdown|flashover|durability|retention|vibration|humidity|thermal|measurement|measured)\b'
    r'|电阻|电压|电流|耐压|温升|绝缘|插拔力|保持力|拉力|测量|振动|湿热', re.I)
_INDETERMINATE = re.compile(
    rf'\b(?:pending|{_NOT_FINISHED}|not (?:yet )?determined|'
    r'n[./ ]?a|not applicable)\b|待核对|未测|待复核|不适用|条件未满足|条件不满足|未按要求|未覆盖全部')
_NOT_OBSERVED = re.compile(
    rf'\b(?:{_NOT_PERFORMED}|{_NOT_FINISHED}|no observations?|'
    r'not (?:yet )?(?:checked|inspected|examined|executed|carried out|run)|'
    r'(?:tests?|testing|inspection) (?:was )?not (?:yet )?done|did not (?:perform|conduct|execute) (?:the )?test|'
    rf'{_NO_TEST})\b'
    rf'|^(?:未执行|待测|{_TO_BE}tested)[。.!]?$'
    r'|未测|未完成|未覆盖全部|条件不满足|未按要求'
    r'|(?:未|没有)(?:进行|开展|实施|执行|做|完成)?\s*(?:本项|该项)?(?:检查|检验|观察|测试|试验)'
    r'|(?:试验|测试|检查|检验)\s*(?:尚未|未|没有)(?:执行|开展|进行|实施)'
    r'|(?:无|没有|缺少)(?:测试|试验|观察|检验)?(?:数据|结果)')
# A leading verdict may have a note. Avoid matching quoted/historical verdicts
# within prose, "Pass criteria", or "Pass/fail" as the current decision.
_CURRENT_VERDICT = re.compile(
    r'^(?:(?:decision|verdict|result|判定|结论|结果)\s*:\s*)?'
    r'(?:pass(?:ed)?|fail(?:ed)?|合格|不合格|通过|未通过|不通过)'
    r'(?=\s*(?:$|[,;.:!。、(–—]|\n|-\s))')
_VERDICT_ONLY = re.compile(r'pass(?:ed)?|fail(?:ed)?|ok|n\.?g|通过|合格|不合格|未通过|无|none|null|[-._\s/]+')
_VISUAL_DEFECT_ZH = r'(?:损伤|损坏|破损|裂纹|异常|缺陷|变形|裂痕|开裂|断裂)'
_PASS_CONFLICT = re.compile(
    r'\b(?:fail(?:ed)?|reject(?:ed)?|unacceptable|deformed|defective|missing|not pass(?:ed)?)\b'
    r'|\b(?:mis[- ]?mating|wrong mating) (?:is |was )?(?:possible|successful|allowed)\b'
    r'|\b(?:could|can) mate in (?:the )?wrong (?:orientation|direction)\b'
    r'|\bdifferent codes (?:could be|can be|were|are) (?:engaged|mated)\b'
    r'|' + _VISUAL_DEFECT_ZH + r'|失败|不通过|不良|不满足|误插成功|(?<!不)可误插|发生误插')
_ABSENT_VISUAL_DEFECT = re.compile(
    r'(?:(?:未|没有)(?:见|发现|观察到|发生|出现)?|无)(?:任何)?(?:明显|可见)?的?'
    rf'(?:{_VISUAL_DEFECT_ZH}(?:(?:或|和|及){_VISUAL_DEFECT_ZH})*|误插)'
    r'|\b(?:no|without) visual (?:damage|defects?|cracks?)\b'
    r'|\bno (?:mis[- ]?mating|wrong mating)(?: (?:is|was))? (?:possible|allowed)\b')


def _normalized(value):
    return ' '.join(normalize('NFKC', value or '').casefold().split())


@dataclass(frozen=True)
class InspectionIntent:
    category: str
    criterion: str = ''  # Empty when the plan needs specialist or manual review.
    condition: str = ''


ENGAGEMENT_WORDINGS = {
    'codes': ('No engagement with different codes', 'Different codes could be engaged'),
    'reverse': ('No engagement in the wrong orientation with the same code',
                'Same code could be engaged in the wrong orientation'),
}
_CODING = re.compile(r'polari[sz]ation (?:and|&) coding|极性和编码')
_MIS = re.compile(r'mis[-‐‑– ]?mating|误插|防错插')
_WRONG = r'(?:in (?:the )?(?:wrong|reverse) (?:way|orientation|direction)|in reverse)'
_SAME = r'with (?:the )?same codes?'
_NO_ENGAGEMENT = (r'(?:(?:shall |must |can |could |did )?not (?:be )?(?:engaged?|mated?)'
                  r'|no (?:engagement|mating)|cannot be (?:engaged|mated))')
_ZH_WRONG = r'(?:(?:相?同|相同的)编码(?:连接器)?(?:在|以)?(?:反向|反插|错误方向|错误方式))'
_ZH_NO = r'(?:未能|无法|不能|不可|不得|未发生|未|没有)(?:插合|接合|啮合|配合|误插)'
_NEGATIVE = {
    'codes': re.compile(
        rf'{_NO_ENGAGEMENT} (?:with|between) different codes?'
        r'|different codes? (?:could not|can not|cannot|shall not|must not|were not|did not)'
        r' (?:be )?(?:engaged?|mated?)'
        rf'|不同编码(?:的)?(?:连接器)?{_ZH_NO}'),
    'reverse': re.compile(
        rf'{_NO_ENGAGEMENT} (?:{_WRONG}(?: {_SAME})?|{_SAME} {_WRONG})'
        rf'|(?:the )?same code (?:could not|cannot|shall not) be (?:engaged|mated) {_WRONG}'
        rf'|{_ZH_WRONG}{_ZH_NO}|no reverse engagement'),
}
_ZH_YES = r'(?:能|能够|可以|可|发生|已|成功)(?:插合|接合|啮合|配合|误插)'
_POSITIVE = {
    'codes': re.compile(
        r'(?:engagement|mating|engaged|mated) (?:with|between) different codes?'
        r'|different codes? (?:could be|can be|were|are) (?:engaged|mated)'
        rf'|不同编码(?:的)?(?:连接器)?{_ZH_YES}'),
    'reverse': re.compile(
        rf'(?:engagement|mating|engaged|mated) {_WRONG}(?: {_SAME})?'
        rf'|(?:the )?same code (?:could be|can be|was) (?:engaged|mated) {_WRONG}'
        r'|(?:can|could) be inserted in reverse|reverse insertion (?:is |was )?possible'
        rf'|{_ZH_WRONG}{_ZH_YES}|reverse engagement'),
}
# Short observations take their scope from the confirmed requirement only.
_SHORT_NO = re.compile(
    r'no (?:engagement|mis[- ]?mating|wrong mating)(?: (?:was )?(?:possible|observed))?'
    r'|mis[- ]?mating (?:was |is )?not possible|未发生误插|无法误插|不能误插|未插合|未接合')
_SHORT_YES = re.compile(
    r'(?:engagement|mis[- ]?mating|wrong mating) (?:(?:was|is) )?(?:possible|observed|successful|occurred)'
    r'|误插成功|可以?误插|发生误插|已插合|已接合')

# Only a complete applied-load/hold expression is exempt. A second criterion,
# even after a valid condition or a familiar title, must not disappear.
_LOAD = re.compile(
    r'(?:(?:apply(?: a force of)?|applied force:?|under|at|施加|最大|≤|<=)\s*)?(\d+(?:\.\d+)?)\s*(?:n|牛顿?)'
    r'(?:\s*max(?:imum)?\.?)?'
    r'(?:\s*[,;]?\s*(?:keep|hold|for|保持)?\s*(\d+(?:\.\d+)?)\s*(?:s(?:ec(?:onds?)?)?|秒))?')


def _phrase(text):
    return _normalized(text).strip(' .。;!！')


def engagement_criterion(requirement):
    text = _phrase(requirement)
    return next((kind for kind, rule in _NEGATIVE.items() if rule.fullmatch(text)), '')


def _specialist(text):
    return bool(step_families({'test_item': text}) or _MEASURED.search(text) or _SPECIALIST.search(text))


_ENVIRONMENT = re.compile(
    r'(?:thermal|temperature) (?:shock|cycling)|damp heat|冷热冲击|温度冲击|温度循环|湿热')
_EXPOSURE = re.compile(
    r'(?:[<>]=?|[≤≥±])?\s*[+\-−]?\s*\d+(?:\.\d+)?\s*'
    r'(?:°\s*c|%\s*rh|cycles?|minutes?|min|hours?|hrs?|h|seconds?|sec|s|秒|分钟|小时|次|循环)(?![a-z])')


def is_visual_requirement(text):
    """Match the complete visual criterion, never a clause inside a measurement requirement."""
    return _phrase(text) in _VISUAL_NORMAL


def _environmental_inspection(step):
    # Only named exposures with a complete visual criterion qualify. Removing a
    # temperature range from the execution conditions must not mask a second metric.
    if not is_visual_requirement(step.requirement):
        return InspectionIntent('Composite' if _specialist(_phrase(step.requirement)) else 'Review')
    details = (_ENVIRONMENT.sub(' ', _phrase(s)) for s in (step.condition, step.method, step.description))
    for text in details:
        rest = _EXPOSURE.sub(' ', text)
        if (_specialist(rest) or PLACEHOLDER.search(text) or _INDETERMINATE.search(text)
                or _interrupted_or_repeated(text)):
            return InspectionIntent('Review')
    return InspectionIntent('Qualitative', 'environment', step.condition)


def inspection_intent(step):
    """Project a Matrix inspection once for plan previews and confirmation eligibility."""
    name = _normalized(step.test_item)
    if _ENVIRONMENT.fullmatch(name):
        return _environmental_inspection(step)
    expected = ('codes' if _CODING.fullmatch(name) else
                'reverse' if is_mis_mating(name) and _MIS.fullmatch(name) else '')
    if not (expected or _VISUAL.fullmatch(name)):
        # Preserve the broader Matrix preview labels, without granting confirmation.
        if is_mis_mating(name) or re.search(r'\b(?:visual|appearance)\b|外观', name):
            return InspectionIntent('Composite' if _specialist(name) else 'Qualitative')
        return None
    requirement = _phrase(step.requirement)
    if _specialist(requirement):
        return InspectionIntent('Composite')
    actual = engagement_criterion(requirement)
    if expected and actual != expected:
        # A damage-only clause is qualitative but does not define the engagement check.
        visual_only = ABSENT_DEFECT.fullmatch(requirement) or _ABSENT_VISUAL_DEFECT.fullmatch(requirement)
        return InspectionIntent('Qualitative' if visual_only else 'Review')
    if not expected and (actual or re.search(r'engag|mis[- ]?mating|误插|插合', requirement)):
        return InspectionIntent('Review')
    if (not requirement or PLACEHOLDER.search(requirement) or _INDETERMINATE.search(requirement)
            or _VERDICT_ONLY.fullmatch(requirement)):
        return InspectionIntent('Review')
    if any(_specialist(_normalized(text)) for text in (step.description, step.method)):
        return InspectionIntent('Review')
    condition = _phrase(step.condition)
    if expected and (PLACEHOLDER.search(condition) or _INDETERMINATE.search(condition)):
        return InspectionIntent('Review')
    applied = _LOAD.fullmatch(condition)
    if _specialist(condition) and not (applied and (expected or applied[2])):
        return InspectionIntent('Review')
    return InspectionIntent('Qualitative', expected or 'visual', step.condition if expected or applied else '')


def ordinary_qualitative(step):
    intent = inspection_intent(step)
    return bool(intent and intent.criterion)


_PLAN_ONLY = re.compile(r'^not be (?:engaged?|mated?)\b|\b(?:must|shall|should)\b|不得|禁止|严禁|不应')
_INCOMPLETE_TEST = re.compile(
    r'\b(?:not all|only (?:some|part|a subset)|partial(?:ly)? (?:tests?|coverage|samples?)|no test data|'
    r'not (?:applied|held|maintained|met|reached|achieved)|(?:load|force|duration|time) exceeded|'
    r'conditions? (?:unmet|insufficient)|insufficient (?:load|force|time|duration)|not enough)\b'
    r'|部分(?:样品|样本)|(?:仅|只)(?:测|检查|覆盖)|未(?:全部|保持|施加|达到|达标|满足|按规定)|'
    r'(?:条件|时间|时长|载荷|施力)(?:不符|不足|不够|未达)')
_POSITIVE_VERDICT = re.compile(r'(?<!not )\b(?:pass(?:ed)?|ok)\b|(?<![不未])(?:通过|合格|符合(?:所有)?要求)')
_TIME_UNIT = r's(?:ec(?:onds?)?)?\b|秒|分|min(?:utes?)?\b'
_LOAD_NOTE = re.compile(rf'\d\s*(?:n\b|牛|{_TIME_UNIT})')
_DURATION_ONLY = re.compile(
    rf'(?:(?:keep|hold|保持|for|inspected for)\s*)?(\d+(?:\.\d+)?)\s*({_TIME_UNIT})')


def _duration_only_seconds(text):
    # Require the whole phrase. A matching suffix cannot account for a load or a second duration.
    match = _DURATION_ONLY.fullmatch(_normalized(text).rstrip(' .。;!！'))
    if not match:
        return None
    value, unit = match.groups()
    if unit.startswith(('min', '分')):
        with localcontext() as context:
            context.prec = len(value) + 2
            return Decimal(value) * 60
    return Decimal(value)


def _matches_load(condition, note):
    planned, stated = _LOAD.fullmatch(_phrase(condition)), _LOAD.fullmatch(_phrase(note))
    return bool(planned and stated and planned.groups() == stated.groups())


def _engagement_matches(text, kind, outcome, condition):
    phrase = _phrase(text)
    # Permit a restatement of the plan, never an inferred force verdict.
    parts = re.split(r' (?:under|at) ', phrase, maxsplit=1)
    if len(parts) == 2:
        if not _matches_load(condition, parts[1]):
            return False
        phrase = parts[0].rstrip(',')
    rule, short = (_NEGATIVE[kind], _SHORT_NO) if outcome == 'pass' else (_POSITIVE[kind], _SHORT_YES)
    return bool(rule.fullmatch(phrase) or short.fullmatch(phrase))


_ENGAGEMENT_NOTE = re.compile(
    r'engag|\b(?:mis[- ]?)?mat(?:ed?|ing)\b|\b(?:insert(?:ion|ed)?|reverse|wrong (?:way|orientation|direction))\b'
    r'|插合|接合|配合|误插|编码|插入|反插|反向|错插')
# Require a sample unit or testing cue. Dates and unrelated references such
# as "Figure 6/7" do not describe coverage.
_SAMPLE_UNIT = r'(?:(?:samples?|specimens?|pcs?|pieces?|units?)(?![a-z])|(?:[件个的]\s*)?样[品本]|[件个])'
_COUNT = rf'(\d{{1,6}})\s*(?:{_SAMPLE_UNIT}\s*)?(?:/|(?:out )?of)\s*(\d{{1,6}})(?![\d/])'
_SAMPLE_COUNT = re.compile(
    rf'(?<![\d/]){_COUNT}\s*(?:{_SAMPLE_UNIT}|(?:tested|inspected)\b)'
    rf'|(?:已?(?:完成|测试?|实测|检验)了?|tested|inspected)\s*{_COUNT}')
# Only a complete coverage declaration can restrict Tested. A fraction in a
# narrative can still suppress an automatic suggestion, without denying execution.
_COVERAGE_STATEMENT = re.compile(
    rf'(?:only |仅|只)?(?:{_SAMPLE_COUNT.pattern})(?:\s*(?:{_SAMPLE_UNIT}|(?:were )?(?:tested|inspected)|已测试))?'
    r'(?: only)?')
_CURRENT_RUN = re.compile(r'^(?:(?:current|this) run\b|本次)\s*[:,]?\s*')
_PAST_RUN_COMMA = re.compile(r'(\b(?:previous|prior|last) run|上次(?:测试)?)\s*,\s*')
_PARTIAL_SAMPLES = re.compile(
    rf'only some {_SAMPLE_UNIT} (?:were )?(?:tested|inspected)|partial(?:ly)? (?:testing|tested|samples? tested)'
    r'|未覆盖全部|(?:仅|只)(?:测试?|检查|覆盖)(?:了)?部分(?:样品|样本)|部分(?:样品|样本)(?:尚未|未)(?:完成|测试|试验)')


def _partial_fraction(match):
    checked, total = (int(n) for n in match.groups() if n is not None)
    return checked != total or not total


def _partial_count(value):
    return any(_partial_fraction(match) for match in _SAMPLE_COUNT.finditer(value))


# A clearly attributed quotation describes a different report, not this run.
# Never discard the rest of the field or exempt an unattributed quotation.
_HISTORY_QUOTE = re.compile(
    r'(?:^|[;。,.]\s*)(?:(?:previous|prior|historical) report|历史报告|上次报告)\s*:\s*'
    r'(?:“[^“”]*”|"[^"]*")')


_STOP = r'(?:aborted|cancell?ed|interrupted|terminated)'
_HALT = r'(?:skipped|stopped|paused|suspended|(?:put )?on hold)'
_ACTION = rf'(?:{_STOP}|{_HALT})'
_RUN = r'(?:tests?|testing|inspections?|steps?|cycles?|samples?)(?:\s*#?\d+(?:\([a-z0-9]+\))?)?'
_REVIEW_RUN = re.compile(
    rf'\b(?:{_STOP}|re[ -]?test(?:ed|ing)?|replaced)\b|中止|终止|取消|复测|重测'
    rf'|(?:^|[,;:.。]\s*|\b{_RUN}\s+(?:(?:is|was|were|has been)\s+)?){_HALT}\b'
    rf'|\b{_HALT}\s+(?:the )?{_RUN}\b'
    r'|暂停|跳过|中断|(?:测试|试验|步骤)(?:已)?停止')
_DENIED_RUN_CHANGE = re.compile(
    rf'\bnot {_ACTION}(?: (?:or|and) {_ACTION})*\b|\bno {_RUN} (?:was |were )?{_ACTION}\b'
    rf'|\bno {_HALT} {_RUN}\b'
    r'|\b(?:no|not a) re[ -]?test\b|\bre[ -]?test (?:was )?not (?:required|needed|necessary)\b'
    r'|(?:未|没有|无)(?:曾|被|发生)?(?:中止|终止|取消|跳过|暂停|中断|停止)|(?:无需|不需要|非)(?:复测|重测)')
_INCOMPLETE_RUN = re.compile(
    r'\b(?:not (?:yet )?(?:finished|fully completed)|did not (?:finish|complete)|'
    r'(?:only|partially) (?:completed|performed|executed)\s*\d+\s*cycles?)\b'
    r'|(?:未|没有)(?:执行|进行|做)\s*(?:(?:该|此|本)(?:项|个)?)?(?:步骤|项目|项|测试|试验|检查|(?=$|[\s,.。;!:()]))'
    # A named inspection must end within this clause, e.g. 未执行热冲击测试.
    r'|(?<!并非)(?<!不是)(?:未|没有)(?:执行|进行|做)\s*[\u4e00-\u9fffa-z0-9 ()-]{1,24}?(?:测试|试验|检查)'
    r'|(?:仅|只)(?:完成|进行|执行)(?:了)?\s*\d+\s*(?:次|个)循环')
_ACCEPT = re.compile(r'(?<![a-z])accept(?=\s*(?:$|[.,;:!。(、\]—]))')


def _current_text(text):
    return _HISTORY_QUOTE.sub(' ', _normalized(text)).strip()


def _interrupted_or_repeated(text):
    # Remove just the denied event. A later adverse clause must still count.
    current = _DENIED_RUN_CHANGE.sub(' ', _current_text(text))
    return _REVIEW_RUN.search(current) or _INCOMPLETE_RUN.search(current) or partial_cycles(current)


def _incomplete(text):
    return (_partial_count(text) or _INCOMPLETE_TEST.search(text)
            or _NOT_OBSERVED.search(_ABSENT_VISUAL_DEFECT.sub(' ', text)))


_RUN_INCOMPLETE = re.compile(
    rf'\b(?:{_NO_TEST}|'
    rf'{_NOT_PERFORMED}|not (?:yet )?(?:tested|completed?|started|executed|run|inspected|carried out)|'
    rf'{_RUN} (?:was |is )?(?:{_NOT_FINISHED}|not done))\b'
    r'|未测|(?:测试|试验|检查|检验)(?:尚未|未|没有)(?:执行|开展|进行|实施|完成)'
    rf'|^(?:未完成|待测|{_TO_BE}tested)[。.!]?$')
_RUN_PREFIX = re.compile(rf'^(?:{_RUN}|re[ -]?test)\s+(?:(?:is|was|were|has been)\s+)?')
_STOPPED_RUN = re.compile(_ACTION)


def _explicit_incomplete(clause):
    # Only a standalone execution declaration can restrict a new Tested action.
    # Prose mentioning an interruption can still suppress a suggested result.
    clause = clause.strip(' .。!,')
    state = _RUN_PREFIX.sub('', clause)
    return (_RUN_INCOMPLETE.fullmatch(clause) or _RUN_INCOMPLETE.fullmatch(state)
            or _INCOMPLETE_RUN.fullmatch(clause) or _INCOMPLETE_RUN.fullmatch(state)
            or _STOPPED_RUN.fullmatch(state))


def execution_restriction(step, sample_note):
    """Only Matrix statements of non-execution, never a verdict or missing evidence."""
    note = _current_text(sample_execution_text(sample_note))
    condition = _current_text(step.get('condition'))
    if note and conflicting_sample_exposure(condition, note):
        return 'conflict', 'Actual cycles or dwell time differ from the Matrix. Check the sample note.'
    for label, text in (('Sample note', note), ('Condition', condition),
                        ('Method', _current_text(step.get('method'))),
                        ('Step description', _current_text(step.get('description')))):
        # Keep the scope with the count. A comma after "Previous run" must
        # not turn the rest of the sentence into a new execution declaration.
        scoped = _PAST_RUN_COMMA.sub(r'\1 ', text)
        # A second fraction can follow a sample unit without a space. Keep
        # commas inside numeric values, including thousands separators.
        for clause in re.split(r'[;。!?]|\.(?!\d)|,(?!\d)|(?<=\D),(?=\d{1,6}\s*/)', scoped):
            clause = _CURRENT_RUN.sub('', clause.strip())
            coverage = _COVERAGE_STATEMENT.fullmatch(clause)
            if _PARTIAL_SAMPLES.fullmatch(clause) or (coverage and _partial_fraction(coverage)):
                return 'incomplete', f'{label} indicates partial sample coverage. Check the Matrix.'
    if note and (partial_cycles(note) or any(_explicit_incomplete(part) for part in note.split(';'))):
        return 'incomplete', 'Sample note indicates incomplete execution. Check the Matrix.'
    return None, None


def incomplete_execution(step, sample_note):
    return execution_restriction(step, sample_note)[1]


def _execution_issue(*, condition, description, method, sample_note, qualitative=False):
    """Keep evidence of non-execution separate from eligibility for suggested wording."""
    if qualitative and sample_note:
        sample_note = sample_execution_text(sample_note)
        try:
            check_sample_exposure(_current_text(condition), _current_text(sample_note))
        except ValueError as issue:
            return str(issue)
    for label, raw in (('Sample note', sample_note), ('Condition', condition),
                       ('Step Description', description), ('Method', method)):
        text = _current_text(raw).strip(' .。;!,')
        # Professional measurements have their own reviewed retest provenance.
        if qualitative and _interrupted_or_repeated(text):
            return f'{label} indicates incomplete testing, interruption or retest. Check the actual run.'
        if _incomplete(text):
            return f'{label} indicates incomplete testing or sample coverage. Check the Matrix before recording Pass or Fail.'
    return ''


def _checked_text(field, text, condition, environment):
    if _ACCEPT.search(text):
        raise ValueError('Review Accept. separately. It cannot be used as an ordinary Pass or Fail.')
    if _interrupted_or_repeated(text):
        raise ValueError('Review the interrupted or repeated test before confirming. Keep the observation pending.')
    if _incomplete(text):
        raise ValueError('An unperformed inspection cannot support Pass or Fail. Check the observation or keep it pending.')
    if environment:
        return check_exposure(_current_text(condition), text, field)
    return text


def original_observation_requires_review(test, result, *, description, plan=None):
    """An original Word can supply human text, never override contrary execution facts."""
    plan = plan or {}
    name = _normalized(test)
    environment = bool(_ENVIRONMENT.fullmatch(name))
    if not (environment or _VISUAL.fullmatch(name) or _MIS.fullmatch(name) or _CODING.fullmatch(name)):
        return False  # Professional Word results retain their own evidence and retest rules.
    if description is None or _interrupted_or_repeated(description) or _incomplete(_current_text(description)):
        return True
    if plan.get('execution_issue') or _execution_issue(
            condition=plan.get('condition'), description=plan.get('description'),
            method=plan.get('method'), sample_note=plan.get('sample_note'), qualitative=True):
        return True
    try:
        remaining = _checked_text('Result', _current_text(result), plan.get('condition'), environment)
    except ValueError:
        return True
    return not any(c.isalnum() for c in remaining)


def _check_comment(kind, outcome, comment, condition):
    # A dot immediately before a digit may be decimal punctuation ("Pass .6 s").
    note = re.sub(r'^(?:pass|fail|通过|未通过|不?合格)\s*(?:[,;: ]|\.(?!\d))\s*', '', comment)
    if kind and _ENGAGEMENT_NOTE.search(note):
        if not _engagement_matches(note, kind, outcome, condition):
            raise ValueError('Review the engagement description in Comment before confirming.')
    elif kind or condition:
        # Descriptive context such as "After test" specifies no hold time.
        check_time = kind or _LOAD_NOTE.search(_phrase(condition))
        measurement = _MEASURED.search(note) or (check_time and _LOAD_NOTE.search(note))
        if measurement and not _matches_load(condition, note):
            duration = None if kind else _duration_only_seconds(condition)
            if duration is None or duration != _duration_only_seconds(note):
                raise ValueError('Check the load and hold time in Comment against the Matrix condition.')


def _check_engagement(kind, outcome, observation, result, condition):
    if _PLAN_ONLY.search(_phrase(observation)):
        raise ValueError('Describe the actual observation. A test instruction alone cannot confirm a result.')
    for text in (observation, result):
        if not _engagement_matches(text, kind, outcome, condition):
            raise ValueError('Check both Actual observation and Result. Describe whether engagement occurred '
                             'for the specified codes and orientation, or select Pending.')


def _check_verdict(outcome, texts, *, engagement):
    for value in texts:
        if PLACEHOLDER.search(value) or _INDETERMINATE.search(value) or _INCOMPLETE_TEST.search(value) or _partial_count(value):
            raise ValueError('Resolve the incomplete observation or report text before confirming.')
        remaining = ABSENT_DEFECT.sub(' ', _ABSENT_VISUAL_DEFECT.sub(' ', value))
        adverse = ADVERSE_RESULT.search(remaining) or _PASS_CONFLICT.search(remaining)
        if outcome == 'pass' and adverse:
            raise ValueError('The observation or report text conflicts with Pass. Review this step.')
        if outcome == 'fail':
            if _POSITIVE_VERDICT.search(value):
                raise ValueError('The observation or report text conflicts with Fail. Review this step.')
            if not engagement and not adverse and (remaining != value or value.startswith('no detrimental')):
                raise ValueError('A negative finding alone cannot support Fail. Describe the defect.')


def validate_observation(request, requirement, *, condition='', sample_note='', description='', method='',
                         environment=False):
    """Guard the engineer's explicit decision. Never infer a verdict from wording."""
    signer, observation, result, comment = (_normalized(request[key]) for key in
                                            ('confirmed_by', 'observation', 'result', 'comment'))
    outcome = request['outcome']
    if not any(c.isalnum() for c in signer) or PLACEHOLDER.search(signer):
        raise ValueError('Enter the name of the engineer confirming this result.')
    observation, result, comment = map(_current_text, (observation, result, comment))
    if (not any(c.isalpha() for c in observation) or PLACEHOLDER.search(observation)
            or _VERDICT_ONLY.fullmatch(observation.strip('[]() .!。:;')) or _INDETERMINATE.fullmatch(observation)):
        raise ValueError('Describe the actual observation or reason for this decision.')
    if outcome in {'not_applicable', 'pending'}:
        if any(_CURRENT_VERDICT.match(normalize('NFKC', request[key] or '').casefold().strip().lstrip(' .。;!'))
               for key in ('result', 'comment')):
            raise ValueError('Review the report verdict before confirming Pending or N/A.')
        return
    issue = _execution_issue(condition=condition, description=description, method=method,
                             sample_note=sample_note, qualitative=True)
    if issue:
        raise ValueError(issue)
    observation = _checked_text('Actual observation', observation, condition, environment)
    result = _checked_text('Result', result, condition, environment)
    comment = _checked_text('Comment', comment, condition, environment)
    if not any(c.isalpha() for c in observation) or _VERDICT_ONLY.fullmatch(observation.strip('[]() .!。:;')):
        raise ValueError('Record the actual observation in addition to the test conditions.')
    kind = engagement_criterion(requirement)
    _check_comment(kind, outcome, comment, condition)
    if kind:
        _check_engagement(kind, outcome, observation, result, condition)
    elif _MEASURED.search(observation) or _MEASURED.search(result):
        raise ValueError('Use the specialist result workflow to confirm measurements and their units.')
    if not any(c.isalpha() for c in result) or _VERDICT_ONLY.fullmatch(result.strip('[]() .!。:;')):
        raise ValueError('Record the observed result before confirming Pass or Fail.')
    if outcome == 'pass':
        criterion = _normalized(requirement)
        if (not any(c.isalpha() for c in criterion) or PLACEHOLDER.search(criterion)
                or _INDETERMINATE.search(criterion) or _VERDICT_ONLY.fullmatch(criterion)):
            raise ValueError('Check the Matrix requirement before confirming Pass.')
    _check_verdict(outcome, (observation, result, comment), engagement=bool(kind))


# Only these reviewed observation forms may be proposed for a whole scope.
# Other qualitative requirements still support an engineer's individual review.
_VISUAL_NORMAL = {
    'no detrimental condition': 'No detriment',
    'no detriment': 'No detriment',
    'no damage': 'No damage',
    'no visible damage': 'No visible damage',
    'no visual damage': 'No visual damage',
    '无损伤': '无损伤',
    '无明显异常': '无明显异常',
}
# Keep every allocation and footnote as written. Never substitute measurement points.
_ALLOCATION = re.compile(r'(?:[1-9][0-9]*(?:\s*\([a-z]+\))*|\([1-9][0-9]*[a-z]+\))')
_PHASE = re.compile(r'\b(initial|final|after|intermediate)\b|初始|最终|中间', re.I)


def _normal_context(condition, description, method, sample_note):
    # An explicit exception in Matrix prose takes precedence over a familiar title.
    texts = tuple(_phrase(s) for s in (condition, description, method, sample_note))
    # Conflicting history still needs individual review, even when it is clearly quoted.
    if any(_NOT_OBSERVED.search(match[0]) for text in texts for match in _HISTORY_QUOTE.finditer(text)):
        return False
    try:
        _check_verdict('pass', texts, engagement=False)
    except ValueError:
        return False
    return True


def normal_inspection(step, intent, position, size, samples, *, sample_note=''):
    """Describe planned coverage, without inferring execution from Matrix position."""
    if not intent or not intent.criterion:
        return {}
    kind = intent.criterion
    category = {'visual': 'Visual', 'codes': 'Coding', 'reverse': 'Mis-mating', 'environment': 'Environment'}[kind]
    phases = {m[0].title() for field in (step.description, step.condition)
              for m in _PHASE.finditer(field or '')}
    translated = {'初始': 'Initial', '最终': 'Final', '中间': 'Intermediate'}
    phases = {translated.get(value, value) for value in phases}
    phase = 'Single'
    if len(phases) == 1:
        phase = next(iter(phases))
    elif phases:
        phase = 'Unspecified'
    elif kind == 'visual' and size > 1:
        phase = 'Initial' if position == 0 else 'Final' if position == size - 1 else 'Intermediate'
    fields = dict(category=category, phase=phase, samples=samples)
    if sample_note:
        fields['sample_note'] = sample_note
    issue = _execution_issue(condition=step.condition, description=step.description,
                             method=step.method, sample_note=sample_note, qualitative=True)
    if issue:
        fields['execution_issue'] = issue
        if step.method:
            fields['method'] = step.method
        return fields
    wording = (_VISUAL_NORMAL.get(_phrase(step.requirement)) if kind in {'visual', 'environment'}
               else ENGAGEMENT_WORDINGS[kind][0])
    if (wording and phase != 'Unspecified'
            and all(_ALLOCATION.fullmatch(part.strip()) for part in _normalized(samples).split('+'))
            and _normal_context(step.condition, step.description, step.method, sample_note)):
        fields['normal_result'] = wording
        fields['normal_alternatives'] = [wording]
        if _phrase(step.requirement) == 'no detrimental condition':
            fields['normal_alternatives'].append('No detrimental condition observed.')
    return fields


def current_inspection(step):
    """Enrich only the current editor's view. Keep signed scopes and Matrix identities unchanged."""
    if step.get('metrics') or step.get('execution_issue'):
        return step
    context = {key: step.get(key, '') for key in ('condition', 'description', 'method', 'sample_note')}
    if unperformed_observation(_phrase(value) for value in context.values()):
        # A previously signed inspection keeps its original basis, but cannot supply a new suggestion.
        return {k: v for k, v in step.items() if k not in ('normal_result', 'normal_alternatives')}
    if step.get('qualitative'):
        return step
    title = _phrase(step.get('test'))
    requirement = _phrase(step.get('requirement'))
    wording = observation_pair(title, requirement) if requirement else observation_candidate(title)
    if not wording:
        return step
    samples = _normalized(step.get('samples'))
    if not all(_ALLOCATION.fullmatch(part.strip()) for part in samples.split('+')):
        return step
    # A repeated test label such as Mixed Flowing Gas corrosion is not a finding.
    if _phrase(context['description']) == title:
        context['description'] = ''
    phases = {m[0].casefold() for field in ('condition', 'description') for m in _PHASE.finditer(context[field])}
    if len(phases) > 1 or conflicting_context(title, tuple(_phrase(s) for s in context.values())):
        return step
    if _execution_issue(**context, qualitative=True) or not _normal_context(**context):
        return step
    for field, raw in context.items():
        text = _phrase(raw)
        if PLACEHOLDER.search(text) or _INDETERMINATE.search(text) or _specialist(remaining_context(title, field, text)):
            return step
    if not requirement:
        return dict(step, current_observation_options=[wording])
    return dict(step, qualitative=True, normal_result=wording)


def selected_comment(step, result):
    """Only an exact, approved menu wording supplies a verdict."""
    if not result or not step.get('qualitative') or step.get('metrics') or step.get('execution_issue'):
        return None
    if result == step.get('normal_result') or result in step.get('normal_alternatives', ()):
        return 'Pass'
    kind = engagement_criterion(step.get('requirement', ''))
    if kind and result in step.get('wordings', ()) and result == ENGAGEMENT_WORDINGS[kind][1]:
        return 'Fail'
    return None


_UNIT = re.compile(
    r'°[cf]|[μumkgt]?ω|[nμumk]?a|[mk]?v(?:ac|dc)?|[mk]?n|lbf|kgf|'
    r'[nμumc]?m|[kmg]?hz|[nμum]?s|min|h|k?w|%')


def _input_fragments_only(text):
    # Tokens are inserted individually. A lone bound or a unit is never a reading.
    parts = re.split(r'[\s≥≤><=±+\-−]+', re.sub(r'°\s+', '°', text))
    return bool(text) and all(_UNIT.fullmatch(part) for part in parts if part)


def inspection_conflict(step, result, verdict):
    """Warn about contradictory text without changing the engineer's observation."""
    if 'dwv' in step.get('metrics', ()):
        # Keep a numeric unit attached before case folding so nA cannot become
        # the standalone exclusion marker NA. Preserve actual N/A text.
        result = re.sub(r'(?<=\d)\s+nA\b', 'nA', result)
    text = _phrase(result)
    if _input_fragments_only(text):
        return 'Result contains only a symbol or unit. Enter the reading or choose Pending.'
    if PLACEHOLDER.search(text) or _INDETERMINATE.search(text) or text in ('enter result', 'on-going', 'ongoing'):
        return 'Result is a placeholder. Enter the observation or choose Pending or On-going.'
    if verdict == 'refer':
        if (result.strip() and (not re.search(r'\w', text) or text in ('ref', 'refer') or
                                _NOT_OBSERVED.search(text) or _explicit_incomplete(text))):
            return 'Enter the referenced result or choose Pending.'
        return None
    if not step.get('qualitative') or step.get('metrics') or not text:
        return None
    expected = selected_comment(step, result)
    if expected:
        if expected.casefold() != verdict:
            return f'The selected observation conflicts with {verdict.title()}. Check Result and Comment.'
        return None
    try:
        text = check_combined_observation(step.get('normal_result'), text, verdict)
        _check_verdict(verdict, (text,), engagement=bool(step.get('wordings')))
    except ValueError as error:
        return str(error)
    return None


def check_normal_observation(row, values):
    """Approve only equivalent suggested wording. Keep the exact signed input intact."""
    allowed = row.get('normal_alternatives') or [row.get('normal_result')]
    def normalize_wording(text):
        return text.strip().rstrip('.。').strip().casefold()

    if (not row.get('normal_result') or row.get('metrics')
            or normalize_wording(values['result']) not in {normalize_wording(text) for text in allowed}
            or normalize_wording(values['comment']) != 'pass'
            or values.get('observation_mode') != 'result' or values['observation'] != values['result']):
        raise ValueError('Review this step separately. Only approved normal wording and Pass can be accepted.')


def checked_leader(profile):
    """The local display profile is an attribution default, never authentication."""
    name = profile.display_name.strip() if profile else ''
    if (not name or len(name) > 80 or not any(c.isalpha() for c in name)
            or _normalized(name) in {'lab user', 'n/a', 'na', 'none', 'null', '未设置', '匿名'}
            or PLACEHOLDER.search(_normalized(name))
            or re.search(r'[\x00-\x1f\x7f\ud800-\udfff]', name)):
        raise ValueError('Set a valid Project Leader before confirming results.')
    return name
