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
            if counts[key] == 1 and (not key.isdecimal() or numbers[key] == 1):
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
