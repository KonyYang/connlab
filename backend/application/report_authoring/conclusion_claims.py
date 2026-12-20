"""Bind affirmative verdicts to the Matrix subjects actually cited in Chapter 2."""
import re

from .conclusion_basis import _test_name
from .delivery_scope import step_key
from .wording import POSITIVE_CLAIM


_PASS = re.compile(POSITIVE_CLAIM.pattern + r'|\b(?:meet|satisfy|not fail(?:ed|ing)?)\b|'
                   r'(?<![不未])(?:符合要求|满足要求|合格|(?:测试|试验|全部|均)(?:已)?通过)', re.I)
_AUX = r'(?:is|are|was|were|has|have|had|been|be|did|does|also|all|fully|successfully|completed|found to be)'
_NEGATED = re.compile(
    r"(?:\bnot(?! only\b)|n['’]t|\bnever|\bnon[- ]?|\bfail(?:ed|s)? to|\bno(?: evidence of)?)"
    r"(?: (?:been|be|fully|entirely|successfully|completely|yet|performed|completed|a))* ?$|"
    r"\b(?:no|none of the|not all(?: of)?(?: the)?) (?:test |applicable )?"
    r"(?:items?|tests?|steps?|samples?|requirements?|criteria|results?)(?: " + _AUX + r")* $")
_BOUNDARY = re.compile(r'[.!?;。；]\s+|\b(?:but|whereas|however|while)\b')
_AUX_END = re.compile(r'(?:\b' + _AUX + r' )+$')
_GROUP = re.compile(r'\bgroup #?([\w.-]+)\b')
_STEPS = re.compile(r'\bsteps? #?([\w.-]+(?:\(\w+\))?\*?(?:(?:, | and )(?:step )?[\w().*-]+)*)\)?$')
_TEST_SUFFIX = re.compile(r'\s+test(?:ing|s| items?)?$')
_GENERIC = {'all', 'the', 'each', 'every', 'selected', 'applicable', 'all the', 'all applicable',
            'specified', 'following', 'these', 'tested', 'all the applicable'}


def affirmations(text, matrix):
    text = ' '.join(text.split()).casefold()
    text = re.sub(r'\bno deviations? from (?:the )?(?:test )?(?:method|procedure)s?\b', '', text)
    for claim in _PASS.finditer(text):
        prefix = text[:claim.start()]
        if _NEGATED.search(prefix):
            continue
        # Restrict "no X test" denials to known names. A preceding result cell
        # such as "No damage" must not suppress an independent "all tests passed".
        subject = _AUX_END.sub('', prefix).rstrip()
        if 'no ' in subject and any(subject.endswith('no ' + _test_name(r.get('test_item', '')).casefold() + ' test')
                                   for r in matrix):
            continue
        yield claim


def _object(claim, tail):
    # "passed the X test", "met the X requirements", "met the requirements for X".
    tail = _BOUNDARY.split(tail, 1)[0].strip(' .')
    if tail.startswith(('and ', 'or ', 'but ', ',')):
        return ''
    if claim == 'successfully':
        tail = tail.removeprefix('completed ')
    tail = re.sub(r'^(?:(?:the )?(?:specified )?requirements? )?(?:specified for|for|in|by|with|of) ', '', tail)
    direct = re.match(r'(?:the )?([^,;.!?]+?) (tests?|testing|requirements?)\b', tail)
    if direct and not direct[1].endswith('tested'):
        return direct[1] + ' ' + direct[2]
    return tail.removeprefix('the ')


def _names(phrase, names):
    # Match a complete Matrix name before splitting a list ("Polarisation and Coding").
    value = re.sub(r' (?:test )?(?:requirements?|results?)$', '', phrase.strip(' :：,()/').removeprefix('the '))
    name = _TEST_SUFFIX.sub('', value)
    for known in names:
        if name == known or name.endswith(' ' + known):
            yield known
            name = name[:-len(known)].rstrip()
            if name.endswith((' and', ',', ' &')):
                yield from _names(name.rsplit(' ', 1)[0] if not name.endswith(',') else name[:-1], names)
            return
    if name != value and name not in _GENERIC:
        # Explicit unknown names cannot fall back to unrelated passing items.
        yield name


def _location(subject):
    groups = _GROUP.findall(subject)
    subject = _GROUP.sub('', subject).strip(' /:：,')
    # Reorder "Step 2(a) (Thermal Shock)" without stripping the step's own suffix.
    before = re.fullmatch(r'(steps? .+?) \(([^()]+)\)', subject)
    if before:
        subject = before[2] + ' ' + before[1]
    steps = _STEPS.search(subject.removesuffix(' results').removesuffix(' result'))
    if not steps:
        return groups, [], subject
    tokens = re.split(r'(?:, | and )(?:step )?', steps[1])
    return groups, tokens, subject[:steps.start()]


def _subjects(subject, obj, matrix, names):
    groups, tokens, item = _location(subject)
    if obj.startswith(('step ', 'steps ', 'group ')):
        more_groups, more_tokens, obj = _location(obj)
        groups.extend(more_groups)
        tokens.extend(more_tokens)
    named = set(_names(item, names)) | set(_names(obj, names))
    if not (groups or tokens or named):
        return 'general', matrix
    rows = matrix
    if groups:
        if len(set(groups)) != 1:
            return 'location', ()
        rows = [r for r in rows if (r.get('group_label') or r['group_id']).casefold().removeprefix('group ') == groups[0]]
    if tokens:
        rows = [r for r in rows if r['step_token'].casefold() in tokens]
        if sorted(r['step_token'].casefold() for r in rows) != sorted(tokens):
            return 'location', ()
    if named:
        matching = [r for r in rows if _test_name(r.get('test_item', '')).casefold() in named]
        if (tokens and len(matching) != len(rows)) or {
                _test_name(r.get('test_item', '')).casefold() for r in matching} != named:
            return 'name', ()
        rows = matching
    return ('name' if named else 'location'), rows


def _clauses(text, matrix):
    names = {_test_name(row.get('test_item', '')).casefold() for row in matrix}
    names = sorted(names - {''}, key=len, reverse=True)
    for claim in affirmations(text, matrix):
        prefix, suffix = claim.string[:claim.start()], claim.string[claim.end():]
        # Exact lists in generated partial sentences have their own citation checks.
        if prefix.endswith('the following steps ') and claim.group() == 'met' and suffix.startswith(' the requirements: group '):
            yield claim, 'cited', ()
            continue
        subject = _BOUNDARY.split(prefix)[-1]
        if re.search(r'\btested items \(group .+\) and $', subject):
            yield claim, 'general', matrix
            continue
        subject = _AUX_END.sub('', subject.rstrip(' :：') + ' ').rstrip()
        if claim.group() == 'success' and subject.endswith(' a'):
            subject = _AUX_END.sub('', subject[:-1]).rstrip()
        kind, subjects = _subjects(subject, _object(claim.group(), suffix), matrix, names)
        yield claim, kind, subjects


def claim_subjects(text, matrix):
    """Resolve positive wording without granting a verdict to a cited row."""
    for claim, kind, subjects in _clauses(text, matrix):
        # ConnLab's partial and exception sentences can list several Groups.
        # Restrict both "successfully" and "met" to their explicit list.
        if kind == 'cited':
            tail = claim.string[claim.end():].partition(': ')[2]
            citation = re.split(r'\.(?:\s|$)', tail, maxsplit=1)[0]
        else:
            citation = next((m[1] for m in re.finditer(
                r'\bsuccessfully completed the tested items \((group .+?)\) and met\b', claim.string)
                if m.start() <= claim.start() < m.end()), None)
        if citation is None:
            yield from subjects
            continue
        for location in citation.split(';'):
            target, matching = _subjects(location.strip(), '', matrix, ())
            if target == 'location':
                yield from matching


def claim_scopes(text, rows, outcomes, matrix):
    verdicts = {step_key(r): v for r, v in zip(rows, outcomes)}
    for _, kind, subjects in _clauses(text, matrix):
        if kind in ('general', 'cited'):
            yield kind
        elif subjects and all(verdicts.get(step_key(r)) == 'pass' for r in subjects):
            yield 'cited'
        else:
            yield 'invalid_name' if kind == 'name' else 'invalid'
