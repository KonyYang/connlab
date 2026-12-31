"""Project only unambiguous, explicitly labelled parts of a group note onto individual steps."""
from collections import Counter
import re
from unicodedata import normalize


_LABEL = re.compile(r'^\s*(?:step\s*#?|步骤)\s*(\d+(?:\([a-z0-9]+\)|[*#])?)\s*[:：]\s*', re.I)
# A second scope inside the same clause makes a leading label unreliable.
_ANOTHER_SCOPE = re.compile(r'(?:steps?|步骤)\s*#?\s*\d|(?<![a-z])groups?(?![a-z])|整组|全组|本组|该组|组别', re.I)
_SEPARATOR = re.compile(r'[;；\r\n]+')


def _key(token):
    return normalize('NFKC', token).casefold()


def renumber_sample_note(note, moves):
    """Move only explicit, unedited Step labels. Preserve text and separators verbatim."""
    numbers = [re.match(r'\d+', token)[0] for token in moves]
    counts = Counter(numbers)
    targets = {n: target for n, target in zip(numbers, moves.values()) if counts[n] == 1}

    def update(match):
        part = match[0]
        label = _LABEL.match(part)
        if not label or _ANOTHER_SCOPE.search(part[label.end():]):
            return part
        target = targets.get(re.match(r'\d+', label[1])[0])
        if not target or target == label[1]:
            return part
        return part[:label.start(1)] + target + part[label.end(1):]

    return re.sub(r'[^;；\r\n]+', update, note)


def step_sample_notes(note, tokens):
    """Never infer a target from order, a partial token or the name of a test."""
    if not note:
        return [''] * len(tokens)
    keys = [_key(token) for token in tokens]
    counts = Counter(keys)
    numbers = Counter(re.match(r'\d+', token)[0] for token in keys)
    parts = []
    for text in _SEPARATOR.split(note):
        label = _LABEL.match(text)
        target = None
        if label and not _ANOTHER_SCOPE.search(text[label.end():]):
            key = _key(label[1])
            number = re.match(r'\d+', key)[0]
            if numbers[number] == 1:
                target = next(k for k in keys if re.match(r'\d+', k)[0] == number)
            elif counts[key] == 1 and not key.isdecimal():
                # An older project may already contain conflicting numbered rows.
                # Preserve exact legacy labels only when there is no unique number.
                target = key
        parts.append((target, text))

    def applicable(key):
        selected = [text for target, text in parts if target is None or target == key]
        if len(selected) == len(parts):
            return note
        return '; '.join(text.strip() for text in selected if text.strip())

    return [applicable(key) for key in keys]


def sample_execution_text(note):
    """Leave the displayed/signed wording intact. Check the facts after each label."""
    return '; '.join(_LABEL.sub('', part) for part in _SEPARATOR.split(note or ''))
