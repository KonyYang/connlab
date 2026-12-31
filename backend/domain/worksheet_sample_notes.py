"""Project only unambiguous, explicitly labelled parts of a group note onto individual steps."""
from collections import Counter, defaultdict
import re
from unicodedata import normalize


_LABEL = re.compile(r'^\s*(?:step\s*#?|步骤)\s*(\d+(?:\([a-z0-9]+\)|[*#])?)\s*[:：]\s*', re.I)
# A second scope inside the same clause makes a leading label unreliable.
_ANOTHER_SCOPE = re.compile(r'(?:steps?|步骤)\s*#?\s*\d|(?<![a-z])groups?(?![a-z])|整组|全组|本组|该组|组别', re.I)
_SEPARATOR = re.compile(r'[;；\r\n]+')
_SERIALS = re.compile(r'SN\s*\d+(?:\s*[,，、/]\s*SN\s*\d+)*[.。]?', re.I)


def _key(token):
    return normalize('NFKC', token).casefold()


def _assigned_serials(text):
    """Only the leading list is an assignment. Numbers in a caption are not samples."""
    match = _SERIALS.match(text)
    if not match:
        return ()
    tail = text[match.end():].strip()
    if tail and (not re.fullmatch(r'(?:\([^()]*\)|（[^（）]*）|[,，]\s*[^\d\s].*)[.。]?', tail)
                 or _ANOTHER_SCOPE.search(tail) or re.search(r'SN\s*\d', tail, re.I)):
        return ()
    return re.findall(r'\d+', match[0])


def explicit_samples(note):
    """Recognize the labelled list even if a separate caption follows it."""
    selections = {}
    for part in _SEPARATOR.split(note or ''):
        label = _LABEL.match(part)
        if label and (serials := _assigned_serials(part[label.end():])):
            number = int(re.match(r'\d+', label[1])[0])
            selections.setdefault(number, set()).update(serials)
    return selections


def renumber_sample_note(note, targets, *, original):
    """Only surviving steps inherit labels. Keep user edits and the original stored note intact."""
    inherited = {part.strip() for part in _SEPARATOR.split(original)}
    # Only a changed, explicit allocation pins the submitted coordinates.
    # A formatting edit or an extra instruction must not pin a whole swap.
    before, submitted = explicit_samples(original), explicit_samples(note)
    pinned = {number for number, samples in submitted.items() if before.get(number) != samples}
    moved = {old: int(re.match(r'\d+', token)[0]) for old, token in targets.items()}
    while extra := {old for old, new in moved.items() if new in pinned} - pinned:
        pinned.update(extra)
    parts = []
    clauses = re.split(r'([;；\r\n]+)', note)
    for index in range(0, len(clauses), 2):
        part = clauses[index]
        label = _LABEL.match(part)
        if label and not _ANOTHER_SCOPE.search(part[label.end():]):
            number = int(re.match(r'\d+', label[1])[0])
            formatted = (_assigned_serials(part[label.end():])
                         and before.get(number) == submitted.get(number))
            if part.strip() in inherited or formatted:
                target = targets.get(number)
                if target is None:
                    continue
                if number not in pinned:
                    part = part[:label.start(1)] + target + part[label.end(1):]
        if parts:
            parts.append(clauses[index - 1])
        elif index:
            part = part.lstrip()
        parts.append(part)
    return ''.join(parts) or None


def step_sample_notes(note, tokens):
    """Never infer a target from order, a partial token or the name of a test."""
    if not note:
        return [''] * len(tokens)
    keys = [_key(token) for token in tokens]
    counts = Counter(keys)
    by_number = defaultdict(list)
    for token in keys:
        by_number[re.match(r'\d+', token)[0]].append(token)
    parts = []
    clauses = _SEPARATOR.split(note)
    for text in clauses:
        label = _LABEL.match(text)
        target = None
        if label and not _ANOTHER_SCOPE.search(text[label.end():]):
            key = _key(label[1])
            number = re.match(r'\d+', key)[0]
            matches = by_number[number]
            if len(matches) == 1 or key.isdecimal():
                # A bare Step 10 allocation covers all legacy records under
                # number 10. It cannot affect Step 1 or any other number.
                target = matches
            elif counts[key] == 1 and not key.isdecimal():
                # An older project may already contain conflicting numbered rows.
                # Preserve exact legacy labels only when there is no unique number.
                target = [key]
            else:
                # A labelled clause with no unique live target is not a group note.
                continue
        parts.append((target, text))

    def applicable(key):
        selected = [text for target, text in parts if target is None or key in target]
        if len(selected) == len(clauses):
            return note
        return '; '.join(text.strip() for text in selected if text.strip())

    return [applicable(key) for key in keys]


def sample_execution_text(note):
    """Leave the displayed/signed wording intact. Check the facts after each label."""
    return '; '.join(_LABEL.sub('', part) for part in _SEPARATOR.split(note or ''))
