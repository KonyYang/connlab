"""Extract an unambiguous non-authoritative timing hint from a request."""
import re
from unicodedata import normalize


_W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
_TRANSFER = re.compile(
    r'(?:转移时间|transfer time)\s*:?\s*'
    r'(≤|<|<=|不超过|at most)\s*(\d{1,4}(?:\.\d+)?)\s*(?:s(?:ec(?:onds?)?)?|秒)[.。;]?', re.I)


def _limit(match):
    return ('<' if match[1] == '<' else '≤') + match[2] + ' s'


def transfer_limits(text):
    """Structured application text may join table paragraphs. These are review hints only."""
    return tuple(dict.fromkeys(_limit(m) for m in _TRANSFER.finditer(normalize('NFKC', text))))


def transfer_time_hint(root):
    """Return the single isolated declaration visible in the document body."""
    if root.getroottree().docinfo.doctype:
        return ''
    times = set()
    for paragraph in root.iter(_W + 'p'):
        if any(node.tag in {_W + 'del', _W + 'ins', _W + 'sym'}
               for node in (*paragraph.iter(), *paragraph.iterancestors())):
            continue
        text = ''.join(node.text or '' for node in paragraph.iter(_W + 't'))
        match = _TRANSFER.fullmatch(' '.join(normalize('NFKC', text).split()))
        if match:
            times.add(_limit(match))
    return next(iter(times)) if len(times) == 1 else ''
