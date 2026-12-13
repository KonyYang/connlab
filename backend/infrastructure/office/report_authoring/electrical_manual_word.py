"""Resolve a replaceable measurement paragraph without erasing an engineer's notes."""
import re

from backend.domain.electrical_workbook_blocks import component_key
from backend.infrastructure.office.report_authoring.word_copy import NS, text

NUMBER = r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?'
BOUND = r'(?:<=|>=|[<>=≤≥])?\s*' + NUMBER + r'\s*'
IR_UNIT = r'(?-i:[MGT]?(?:[ΩΩ]|[oO]hms?))'
CURRENT_UNIT = r'(?-i:nA|[uµμ]A|mA)'
R_UNIT = r'(?-i:m?(?:[ΩΩ]|[oO]hms?))'
STAGE = r'(?:(?:Initial|Final|After test)\s*[:,-]?\s*)?'
PIN = r'(?:(?:Power|Signal)(?:\s+pins?)?\s*[:,-]?\s*)?'
GRADE = r'(?:(?:Min(?:imum)?|Max(?:imum)?|Mean|Average)\.?\s*)?'
DWV_OBSERVATION = (r'No (?:evidence of )?arc[- ]?over(?:\s*,\s*(?:(?:and|or)\s+)?|\s+(?:and|or)\s+)'
                   r'(?:no\s+)?(?:insulation )?breakdown|No breakdown')
DWV_NOTE = re.compile(r'^' + STAGE + r'(?:' + DWV_OBSERVATION + r')[\s,;.:]+', re.I)
LEGACY_RESULT = {
    'ir': STAGE + r'(?:(?:IR|insulation resistance)\s*[:=]?\s*)?' + BOUND + IR_UNIT,
    'dwv': STAGE
           + r'(?:(?:DWV[: ]*)?(?:(?:Max(?:imum)?\.?\s*)?leakage(?: current)?)?\s*[:=]?\s*)'
           + BOUND + CURRENT_UNIT,
    'resistance': PIN + STAGE + GRADE + r'(?:(?:absolute\s+)?(?:LLCR|CR|contact resistance|[Δ∆]R|R)\s*[:=]?\s*)?'
                  + BOUND + R_UNIT,
}
SENSITIVE = ('drawing', 'pict', 'object', 'hyperlink', 'sdt', 'footnoteReference', 'endnoteReference',
             'commentRangeStart', 'commentReference', 'fldChar', 'ins', 'del')


def split_dwv_note(value):
    match = DWV_NOTE.match(value)
    if match:
        return match.group(), value[match.end():]
    return '', value


def _protected(paragraph):
    return any(paragraph.find('.//w:' + tag, NS) is not None for tag in SENSITIVE)


def existing_paragraph(result, cell, markers):
    key = component_key(result)
    paragraphs = cell.findall('w:p', NS)
    anchors = [p for p in paragraphs if markers(p, key)]
    if len(anchors) > 1:
        raise ValueError('Several Word paragraphs claim this measurement. Review the destination.')
    if anchors:
        if _protected(anchors[0]):
            raise ValueError('A measurement paragraph contains an annotation, attachment or tracked edit. Review it in Word.')
        return anchors[0]
    plain = [p for p in paragraphs if not markers(p) and not _protected(p)
             and p.find('.//w:bookmarkStart',NS) is None]
    if key in {'mating', 'unmating'}:
        # A legacy reading or mixed paragraph cannot be claimed by an appendix import.
        from backend.infrastructure.office.report_authoring.force_word_fields import READING
        if any(READING.search(text(p)) for p in paragraphs if not markers(p)):
            raise ValueError('Review the existing Word force reading before importing a new result appendix.')
        return next((p for p in plain if text(p).strip() in {'', '—', '–', '/', 'TBD'}), None)
    metric = result['data'].get('workbook_metric', 'dwv')
    group = key.partition(':')[2]
    # An unlabelled number is assignable only if this row does not combine
    # power/signal evidence that needs to be resolved separately.
    expression = LEGACY_RESULT.get(metric, LEGACY_RESULT['resistance'])
    candidates = []
    possible_mixed = []
    for p in plain:
        sentence = ' '.join(text(p).split())
        if not sentence:
            continue
        if group and not re.search(r'\b' + re.escape(group) + r'\b', sentence, re.I):
            continue
        measurement = split_dwv_note(sentence)[1] if metric == 'dwv' else sentence
        if re.fullmatch(expression + r'\.?', measurement, flags=re.I):
            candidates.append(p)
        else:
            # A mixed observation and a reading in the very same paragraph
            # cannot be safely split, even if only one numerical value appears.
            unit = IR_UNIT if metric=='ir' else CURRENT_UNIT if metric=='dwv' else R_UNIT
            if re.search(NUMBER + r'\s*' + unit + r'(?![A-Za-z])', sentence):
                possible_mixed.append(p)
    if possible_mixed or len(candidates)>1:
        raise ValueError('The Word result combines a measurement with other notes or has several candidate readings. Separate the target reading in Word.')
    if candidates:
        return candidates[0]
    return next((p for p in plain if text(p).strip() in {'','—','–','/','TBD'}), None)
