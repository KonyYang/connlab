"""Locate a displayed force measurement without changing adjacent Word runs or notes."""
from dataclasses import dataclass
from difflib import SequenceMatcher
import re

from backend.infrastructure.office.report_authoring.word_copy import NS, text

DIRECTION = r'(?:un[\s-]*mating|withdraw(?:al)?|mating|insertion)'
NAME = re.compile(r'\b'+DIRECTION+r'\b', re.I)
FIELD = re.compile(
    r'\s*(?P<field>(?:(?:maximum|minimum|max\.?|min\.?)\s+)?(?P<name>'+DIRECTION+r')\s+force'
    r'\s*(?:[:：]\s*)?(?:[<>]=?|[≤≥=])?\s*[+-]?(?:\d+(?:\.\d+)?|\.\d+)\s*(?:kgf|N))'
    r'\s*[,，.]?\s*', re.I)
READING = re.compile(r'[<>≤≥=]?\s*\d+(?:\.\d+)?\s*(?:kgf|N)\b', re.I)
UNSAFE = 'hyperlink fldChar instrText ins del drawing object sdt'.split()
SPACE = '{http://www.w3.org/XML/1998/namespace}space'


@dataclass
class WordForceField:
    paragraph: object
    start: int
    end: int

    @property
    def value(self):
        return text(self.paragraph)[self.start:self.end]

    def replace(self, replacement):
        # Use original character coordinates, processing edits from the end. This
        # retains all original runs, separators, breaks and drawing-free run styles.
        original = self.value
        nodes = []
        position = 0
        for node in self.paragraph.xpath('.//w:t', namespaces=NS):
            end = position + len(node.text or '')
            if position < self.end and end > self.start:
                nodes.append((node, position, end))
            position = end
        for tag, a, b, c, d in reversed(SequenceMatcher(None, original, replacement, autojunk=False).get_opcodes()):
            if tag == 'equal':
                continue
            left, right = self.start+a, self.start+b
            if left == right:
                affected = [next((entry for entry in nodes if entry[1] <= left < entry[2]), nodes[-1])]
            else:
                affected = [entry for entry in nodes if entry[1] < right and entry[2] > left]
            for index, (node, begin, end) in enumerate(affected):
                current = node.text or ''
                start_index = max(0, left-begin)
                end_index = max(start_index, min(right,end)-begin)
                added = replacement[c:d] if index == 0 else ''
                node.text = current[:start_index] + added + current[end_index:]
                if node.text and (node.text[0].isspace() or node.text[-1].isspace()):
                    node.set(SPACE, 'preserve')


def locate(cell, result):
    found = []
    direction = result['data']['force_component']
    for paragraph in cell.findall('w:p', NS):
        content = text(paragraph)
        for part in re.finditer(r'[^;；]+', content):
            clause = part.group()
            match = FIELD.fullmatch(clause)
            if not match:
                if NAME.search(clause) and READING.search(clause):
                    raise ValueError('The Word force reading includes another measurement or a handwritten qualification. Separate the readings and notes before updating.')
                if READING.search(clause) and not NAME.search(clause):
                    raise ValueError('A Word force reading has no direction. Label the reading before updating.')
                continue
            name = match['name'].casefold()
            key = 'unmating' if name.startswith(('un','withdraw')) else 'mating'
            if key == direction:
                if any(paragraph.find('.//w:'+element, NS) is not None for element in UNSAFE):
                    raise ValueError('The Word force paragraph contains fields or tracked content; review it before updating.')
                start, end = match.span('field')
                found.append(WordForceField(paragraph, part.start()+start, part.start()+end))
    if len(found) > 1:
        raise ValueError('Several Word readings claim this force direction. Select one reading before updating.')
    return found[0] if found else None
