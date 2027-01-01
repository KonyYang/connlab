"""Observation pairs found in Chapter 6. Never infer results from a test title alone."""
import re
from decimal import Decimal


_VISUAL = re.compile(r'examination(?: of (?:product|connectors?|connector\(s\)))?|visual exam(?:ination)?|visual inspection')
_DURABILITY = re.compile(
    r'(?:pre[- ]?)?durability(?:\s*\((?:pre\.?|preconditioning(?: \d+ ?cycles?)?|\d+ ?cycles?)\))?')
_CLIMATE = re.compile(
    r'(?:thermal|temperature) (?:shock|cycling|disturbance)|thermal distrubance|low temperature test|dry bake|'
    r'(?:cycling|cyclic) temperature\s*(?:&|and)\s*humidity|humidity[- ]temperature cycling|'
    r'damp heat|humidity test')
_LIFE = re.compile(
    r'(?:pre[- ]?)?(?:high )?temp(?:erature|\.)? life'
    r'(?:\s*\(\s*(?:pre\.?|preconditioning|\d+\s*°c(?:,| for) ?\d+ hours?)\s*\))?')
_GAS = re.compile(r'mfg|mixed flowing gas(?: corrosion)?(?: \(mfg\))?')
_OTHER = re.compile(r're[- ]?seating|salt[- ]spray|dust(?: exposure)?')
_SHOCK = re.compile(r'(?:random )?vibration(?: random)?|(?:mechanical|physical) shock')
_CRIMP = 'crimping tensile strength'
_CRIMP_HOLD = re.compile(r'no damage when exerting a 400\s*n axial force with 6\s*-?\s*seconds? duration')
_CONTINUITY = re.compile(r'no damage\s*[,;]\s*no discontinuity\s*>\s*1\s*[uμ]s')
CONTINUITY_RESULT = 'No damage, No discontinuity >1us'
INGRESS_RESULT = 'No water ingress inside the connector'
_TABLE_NOTE = re.compile(r'[\s;,.]+details see (?:table|fig(?:ure)?\.?)\s*[\d.-]+$')
_NO_MONITOR = re.compile(
    r'\b(?:unmonitored|not (?:recorded|monitored|checked|measured)|no (?:monitoring|record))\b|未监测|未记录|未检查')
_NOT_RUN = re.compile(
    r'\b(?:did not test|no samples? (?:were |was )?tested|no testing (?:was )?performed|'
    r'no (?:tests?|testing) (?:is |are |was |were )?required|'
    r'tests? (?:was |were )?(?:omitted|waived|not required)|untested|unable to test|not required to test)\b'
    r'|不测试|免测|(?:无需|不需|无法|未安排|未进行|未做)(?:测试|试验)')
_CONTRARY = re.compile(
    r'\b(?:discontinuit(?:y|ies)|ingress|leak(?:age)?|t[- ]?rise|interruption|wear|discolou?ration)\b'
    r'|瞬断|进水|漏水|磨痕|变色')
_INTERRUPTION = re.compile(r'(?:discontinuity(?: of| lasting)?|瞬断)\s*(\d+(?:\.\d+)?)\s*[μu]s\b')


def change_test(title):
    return bool(_GAS.fullmatch(title) or _LIFE.fullmatch(title))


def observation_pair(title, requirement):
    """Inputs are case-folded, NFKC and whitespace normalized."""
    if _VISUAL.fullmatch(title):
        if requirement in ('no detrimental condition', 'no detriment'):
            return 'No detriment'
        if requirement == 'no damage':
            return 'No damage'
    if _SHOCK.fullmatch(title) and _CONTINUITY.fullmatch(requirement):
        return CONTINUITY_RESULT
    if title == 'ipx5 testing' and requirement == 'no water ingress inside the connector':
        return INGRESS_RESULT
    if title == _CRIMP and _CRIMP_HOLD.fullmatch(requirement):
        return 'No damage'
    if requirement == 'no damage' and (
            _DURABILITY.fullmatch(title) or _OTHER.fullmatch(title) or _CLIMATE.fullmatch(title)
            or change_test(title)):
        return 'No damage'
    return None


def observation_candidate(title):
    """A history-backed choice for a step with no recorded criterion."""
    return (observation_pair(title, 'no detrimental condition') or
            observation_pair(title, 'no damage') or
            observation_pair(title, 'no water ingress inside the connector'))


# Strip only recognized test settings, leaving any second measurement visible.
_STANDARD = re.compile(r'\beia[- ]364[- ]\d+[a-z]?\b')
_AMBIENT = re.compile(
    r'\b(?:relative humidity and temperature|(?:test )?temperature range|test temperature)\b|'
    r'\btemperature(?= ?[+-]?\d)|\b(?:relative humidity|rh)\b|'
    r'[+\-−]?\d+(?:\.\d+)?(?:\s*±\s*\d+(?:\.\d+)?)?\s*(?:°\s*c\b|%)')
_SPEED = re.compile(r'(?:\d+(?:\.\d+)?\s*)?mm\s*/\s*min\b')
_CYCLES = re.compile(r'\d+\s*cycles?\b')


def unperformed_observation(texts):
    return any(_NOT_RUN.search(value) or _NO_MONITOR.search(value) for value in texts)


def conflicting_context(title, texts):
    if title == _CRIMP and any(re.search(r'\b(?:contact retention|un[- ]?mating)\b', value) for value in texts):
        return True
    if any(_CONTRARY.search(value) for value in texts):
        return True
    counts = {value.split('cycle')[0].strip().lstrip('0')
              for text in (title, *texts) for value in _CYCLES.findall(text)}
    return '' in counts or bool(_DURABILITY.fullmatch(title) and len(counts) > 1)


def check_combined_observation(wording, text, verdict):
    """Keep a reported interruption distinct from the absence of physical damage."""
    if wording not in (CONTINUITY_RESULT, INGRESS_RESULT):
        return text
    if _NO_MONITOR.search(text):
        raise ValueError('Verify the actual observation or choose Pending.')
    observation = _TABLE_NOTE.sub('', text)
    if wording == INGRESS_RESULT:
        if (verdict == 'pass') != (observation == wording.casefold()):
            raise ValueError('Check the water ingress observation against the selected verdict.')
        return text
    if _CONTINUITY.fullmatch(observation):
        return text
    if verdict == 'pass':
        raise ValueError('Check both damage and discontinuity against the 1 µs requirement before confirming Pass.')
    interrupt = _INTERRUPTION.search(text)
    if (interrupt and Decimal(interrupt[1]) > 1 and not text[:interrupt.start()].endswith('no ')
            or re.search(r'(?<!no )\bdiscontinuity (?:was )?detected\b', text)):
        return re.sub(r'^no damage\s*[,;]\s*', '', text)
    return text


def remaining_context(title, field, text):
    if field == 'method':
        return _STANDARD.sub(' ', text)
    if field == 'description' and (text == title or _DURABILITY.fullmatch(title)
                                    and _DURABILITY.fullmatch(text)):
        return ''
    if field == 'condition':
        if _CLIMATE.fullmatch(title) or _LIFE.fullmatch(title):
            text = _AMBIENT.sub(' ', text)
        if _DURABILITY.fullmatch(title) or title == _CRIMP:
            text = _SPEED.sub(' ', text)
        if not _VISUAL.fullmatch(title):
            text = _CYCLES.sub(' ', text)
    return text
