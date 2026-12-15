"""Shared observation checks for original report text and signed Chapter 6 observations."""
import re
from unicodedata import normalize

from backend.domain.electrical_workbook_blocks import step_families
from backend.domain.force_semantics import is_mis_mating


DWV_OBSERVATION = (r'No (?:evidence of )?arc[- ]?over(?:\s*,\s*(?:(?:and|or)\s+)?|\s+(?:and|or)\s+)'
                   r'(?:no\s+)?(?:insulation )?breakdown|No breakdown')
PLACEHOLDER = re.compile(
    r'\b(?:t[\s._‐–—-]*b[\s._‐–—-]*[cd]|to[\s_‐–—-]+be[\s_‐–—-]+'
    r'(?:confirmed|determined|defined|decided|verified|tested|assigned)|'
    r'awaiting (?:confirmation|results?)|not (?:yet )?(?:confirmed|available|performed|conducted|measured|recorded)|'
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
_ORDINARY = re.compile(r'visual(?: inspection| examination)?|examination|polari[sz]ation (?:and|&) coding|外观检查|目视检查', re.I)
_MEASURED = re.compile(
    r'\d\s*(?:[µμnumkmg]?(?:[avwΩ]|ohms?|n|hz|pa|f)|kgf|lbf|mm|°c|℃|cycles?)\b', re.I)
_SPECIALIST = re.compile(
    r'[<≥≤>±Ω%]|\b(?:force|resistance|dielectric|temperature|current|voltage|torque|leakage|'
    r'breakdown|flashover|durability|retention|vibration|humidity|thermal|measurement|measured)\b'
    r'|电阻|电压|电流|耐压|温升|绝缘|插拔力|保持力|拉力|测量|振动|湿热', re.I)
_INDETERMINATE = re.compile(
    r'\b(?:pending|on[ -]?going|in progress|incomplete|not (?:yet )?(?:completed?|tested|started|determined)|'
    r'n[./ ]?a|not applicable)\b|待核对|未测|待复核|不适用')
_NOT_OBSERVED = re.compile(
    r'\b(?:no observations?|not (?:yet )?(?:checked|inspected|examined)|no tests? (?:was |were )?(?:performed|conducted)|'
    r'no inspection (?:was )?(?:performed|conducted))\b'
    r'|(?:未|没有)(?:进行|开展|实施|做|完成)?(?:检查|检验|观察|测试|试验)'
    r'|(?:无|没有|缺少)(?:测试|试验|观察|检验)?(?:数据|结果)')
_VERDICT_ONLY = re.compile(r'pass(?:ed)?|fail(?:ed)?|ok|n\.?g|通过|合格|不合格|未通过|无|none|null|[-._\s/]+')
_VISUAL_DEFECT_ZH = r'(?:损伤|损坏|破损|裂纹|异常|缺陷|变形|裂痕|开裂|断裂)'
_PASS_CONFLICT = re.compile(
    r'\b(?:fail(?:ed)?|reject(?:ed)?|unacceptable|deformed|defective|missing|not pass(?:ed)?)\b'
    r'|\b(?:mis[- ]?mating|wrong mating) (?:is |was )?(?:possible|successful|allowed)\b'
    r'|\b(?:could|can) mate in (?:the )?wrong (?:orientation|direction)\b'
    r'|\bdifferent codes (?:could be|can be|were|are) (?:engaged|mated)\b'
    r'|' + _VISUAL_DEFECT_ZH + r'|失败|不通过|不良|不满足|误插成功|可误插|发生误插')
_ABSENT_VISUAL_DEFECT = re.compile(
    r'(?:(?:未|没有)(?:见|发现|观察到|发生|出现)?|无)(?:任何)?(?:明显|可见)?的?'
    rf'(?:{_VISUAL_DEFECT_ZH}(?:(?:或|和|及){_VISUAL_DEFECT_ZH})*|误插)'
    r'|\b(?:no|without) visual (?:damage|defects?|cracks?)\b'
    r'|\bno (?:mis[- ]?mating|wrong mating)(?: (?:is|was))? (?:possible|allowed)\b')


def ordinary_qualitative(step):
    name = ' '.join(normalize('NFKC', step.test_item).split())
    mis_mating = is_mis_mating(name) and re.fullmatch(r'mis[-‐– ]?mating|误插|防错插', name, re.I)
    if not (_ORDINARY.fullmatch(name) or mis_mating):
        return False
    details = ' '.join((step.requirement, step.description or '', step.method, step.condition))
    details = normalize('NFKC', details)
    return not (step_families({'test_item': details}) or _MEASURED.search(details) or _SPECIALIST.search(details))


def _normalized(value):
    return ' '.join(normalize('NFKC', value).casefold().split())


def validate_observation(request, requirement):
    """Guard the engineer's explicit decision. Never infer a verdict from wording."""
    signer, observation, result, comment = (_normalized(request[key]) for key in
                                            ('confirmed_by', 'observation', 'result', 'comment'))
    outcome = request['outcome']
    if not any(c.isalnum() for c in signer) or PLACEHOLDER.search(signer):
        raise ValueError('Enter the name of the engineer confirming this result.')
    if (not any(c.isalpha() for c in observation) or PLACEHOLDER.search(observation)
            or _VERDICT_ONLY.fullmatch(observation.strip('[]() .!。:;')) or _INDETERMINATE.fullmatch(observation)):
        raise ValueError('Describe the actual observation or reason for this decision.')
    if outcome in {'not_applicable', 'pending'}:
        return
    if any(_NOT_OBSERVED.search(_ABSENT_VISUAL_DEFECT.sub(' ', value)) for value in (observation, result, comment)):
        raise ValueError('An unperformed inspection cannot support Pass or Fail. Check the observation or keep it pending.')
    if _MEASURED.search(observation) or _MEASURED.search(result):
        raise ValueError('Use the specialist result workflow to confirm measurements and their units.')
    if (not any(c.isalpha() for c in result) or _VERDICT_ONLY.fullmatch(result.strip('[]() .!。:;'))
            or PLACEHOLDER.search(result) or _INDETERMINATE.search(result)
            or _INDETERMINATE.search(observation)):
        raise ValueError('Record the observed result before confirming Pass or Fail.')
    if outcome == 'pass':
        criterion = _normalized(requirement)
        if (not any(c.isalpha() for c in criterion) or PLACEHOLDER.search(criterion)
                or _INDETERMINATE.search(criterion) or _VERDICT_ONLY.fullmatch(criterion)):
            raise ValueError('Check the Matrix requirement before confirming Pass.')
        for value in (observation, result, comment):
            remaining = ABSENT_DEFECT.sub(' ', _ABSENT_VISUAL_DEFECT.sub(' ', value))
            if (ADVERSE_RESULT.search(remaining) or _PASS_CONFLICT.search(remaining)
                    or PLACEHOLDER.search(value) or _INDETERMINATE.search(value)):
                raise ValueError('The observation or report text conflicts with Pass. Review this step.')
    if outcome == 'fail' and re.search(r'\bpass(?:ed)?\b|^通过$', comment):
        raise ValueError('The report comment conflicts with Fail. Review this step.')
