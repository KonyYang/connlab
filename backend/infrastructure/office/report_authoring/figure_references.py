"""Classify individual figure mentions, never whole paragraphs, before moving a photo."""

import re

REFERENCE = re.compile(
    r'(?P<label>(?<![a-z0-9_])fig(?:ure)?s?\.?\s*|图\s*)(?P<first>\d+)'
    r'(?:(?P<separator>\s*(?:[~～–—&至-]|and|to)\s*)(?P<last>\d+))?', re.I)

# Restrict the gap between a source and its figure to citation syntax. In
# particular, do not match past an independent sentence or another figure.
_STANDARD = (r'(?<![a-z0-9_])(?:EIA|IEC|ISO|ASTM|DIN|SAE(?:/USCAR)?|JIS|MIL|IEEE|UL|GB/T|EN|ANSI|'
             r'USCAR|GS|DL|DWG)[\s/‑–-]*\d[a-z0-9/‑–-]*(?:\.[a-z0-9/‑–-]+)*(?::\d{4})?')
_DOCUMENT = (r'(?<![a-z0-9_])(?:spec(?:ification)?s?|standards?|drawings?|dwg)\b'
             r'|(?:客户|产品|测试|试验|技术|设计|工程|供应商|企业)*(?:规范|规格书|标准|图纸|图样|图档)')
_IDENT = r'(?:No\.?\s*|#\s*)?(?=[a-z0-9/‑–.-]*\d)[a-z0-9/‑–-]+(?:\.[a-z0-9/‑–-]+)*'
_PART = r'(?:Rev(?:ision)?\.?|Version|Section|Sec\.?|Clause|Part|Sheet|§|第)\s*[a-z0-9–-]+(?:\.[a-z0-9–-]+)*[条章节版页]?'
_DATE = (r'(?:[a-z]{3,9}\.?\s+(?:\d{1,2},?\s+)?\d{4}|\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?'
         r'|\d{1,2}[-/ ](?:[a-z]{3,9}|\d{1,2})[-/ ]\d{4})')
_REVISION = rf'[（(]\s*(?:{_PART}(?:\s*[,，]?\s*{_DATE})?|{_DATE})\s*[）)]'
_PREFIX = re.compile(
    rf'(?:{_STANDARD}|(?:{_DOCUMENT})(?:\s*{_IDENT})?)'
    rf'(?:[ \t]*(?:[,，][ \t]*)?(?:{_REVISION}|{_PART}|{_DATE}))*'
    r'(?:\s*[,，:：、]\s*|\s+|\s*(?:中|中所示|所示|中所列|之|的)的?\s*)\Z', re.I)
_CLAUSE = r'(?:(?:Section|Sec\.?|Clause|§)\s*\d+(?:\.\d+)*\s+(?:of|in)\s+)?'
_LOCAL = re.compile(rf'\s*(?:(?:of|in)\s+{_CLAUSE}(?:this|the present)\s+report\b|[（(]本报告[）)])', re.I)
_MODIFIER = r"(?!(?:or|and|fig(?:ure)?s?|per|for|as|in|of|from|see|to|report)\b)[a-z0-9-]{1,24}(?:['’]s)?\s+"
_SUFFIX = re.compile(
    r'(?:\s*[（(]\s*(?:(?:see|per|from|in)\s+|参?见|参考|依据)?|\s+(?:of|from|in|per|as per|according to)\s+)'
    rf'\s*{_CLAUSE}(?:the\s+)?(?:{_STANDARD}|(?:{_MODIFIER}){{0,3}}?(?:{_DOCUMENT}))', re.I)
_UNCLEAR = re.compile(
    r'\s*(?:(?:of|in|from|per)\s+(?:the\s+)?(?:annex|appendix|section|clause|document|manual|spec\.|'
    r'(?!this report\b)[a-z]+[-_]\d)|[（(]\s*(?:见|参见|标准|规范|图纸|附录|annex|appendix|spec\.|[a-z]+[-_]\d))', re.I)
# An unparsed qualifier is not permission to rewrite a technical source.
# Keep the fallback local to an adjacent document identifier with metadata.
_UNRESOLVED = re.compile(
    rf'(?:{_STANDARD}|(?:{_DOCUMENT})\s*{_IDENT})\s*'
    r'(?:[（(][^()（）;；。\n]{1,100}[）)]|[,，]\s*(?:Annex|Appendix)\s+[a-z0-9.]+)'
    rf'(?:\s*[,，]?\s*{_PART})*\s*[,，:：]?\s*\Z', re.I)
_JOIN = re.compile(r'\s*(?:and|or|&|[,，、]|和|及|与)\s*', re.I)
_TRAILER = re.compile(r'^(?:\s*\([a-z0-9]\)|[a-z](?![a-z])|\.\d+)', re.I)


def _after(match):
    tail = match.string[match.end():]
    # In "Fig. 3(a) of the specification" the suffix belongs to the
    # external number. A standalone 3(a) remains a protected subfigure.
    subfigure = _TRAILER.match(tail)
    return tail[subfigure.end():] if subfigure else tail


def external_reference(match):
    if _LOCAL.match(_after(match)):
        return False
    before = match.string[:match.start()]
    if match['label'].startswith('图'):
        before += ' '
    return bool(_SUFFIX.match(_after(match)) or _PREFIX.search(before))


def ambiguous_reference(match):
    """Flag unresolved source names or a source shared across a list."""
    tail = _after(match)
    if _LOCAL.match(tail):
        return False
    if _UNCLEAR.match(tail) or _UNRESOLVED.search(match.string[:match.start()]):
        return True
    # An explicit second label starts its own citation. Do not attach
    # "of IEC ..." backwards to an earlier local "Fig. 3 and Figure 2".
    # "IEC ..., Figure 2 and Figure 3" has no unique source for the
    # second number. An intervening sentence or explicit local scope resets it.
    prefix = match.string[:match.start()]
    prior = next((m for m in REFERENCE.finditer(prefix) if _JOIN.fullmatch(prefix[m.end():])), None)
    return bool(prior and _PREFIX.search(prefix[:prior.start()]))
