"""Compare saved Word meaning by chapter and Step, ignoring Word's run and revision IDs."""
from collections import defaultdict
from hashlib import sha256

from docx import Document
from docx.oxml.ns import qn
from lxml import etree

from backend.application.report_authoring.matrix_evidence import word_step
from backend.infrastructure.office.office_protected_document_gateway import ProtectedWordPackageGateway
from .matrix_sync import TABLE, _chapters, _group_heading, _key, _method_table, _rows, _headers

_REL = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
_WORD = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
_PARAGRAPHS = etree.XPath('self::w:p|.//w:p', namespaces=_WORD)
_TAGS = etree.XPath('./w:sdtPr/w:tag/@w:val', namespaces=_WORD)


def _meaning(node, document):
    text = tuple(''.join(t.text or '' for t in p.iter(qn('w:t'))) for p in _PARAGRAPHS(node))
    objects = []
    for child in node.iter():
        for key, value in child.attrib.items():
            if key.startswith(_REL) and value in document.part.rels:
                rel = document.part.rels[value]
                objects.append(rel.target_ref if rel.is_external else sha256(rel.target_part.blob).hexdigest())
    return text, tuple(objects), tuple(t.text for t in node.iter(qn('w:instrText')))


def _snapshot(path):
    with ProtectedWordPackageGateway().readable_copy(path) as readable:
        with readable.open('rb') as stream:
            document = Document(stream)
        chapters = _chapters(document.element.body, (2, 5, 6))
        conclusion = [_meaning(node, document) for node in chapters.get(2, [])]
        methods = defaultdict(list)
        table = _method_table(chapters)
        if table is not None:
            for row in _rows(table)[1:]:
                if row:
                    methods[_key(row[0])].append(row[1:])
        results = defaultdict(list)
        group = ''
        # Older four-column reports can omit the numbered chapter heading.
        for node in document.element.body:
            heading = _group_heading(node)
            if heading:
                group = heading[1]
            elif group and node.tag == TABLE and _headers(node)[:1] in {('step',), ('no.',)}:
                for row in node.tr_lst[1:]:
                    if row.tc_lst:
                        token = ''.join(row.tc_lst[0].xpath('.//w:t/text()'))
                        results[word_step(group, token)].append(_meaning(row, document))
        measurements = defaultdict(list)
        prefix = 'connlab-report-result:'
        for region in document.element.body.xpath('.//w:sdt'):
            for tag in _TAGS(region):
                if tag.startswith(prefix):
                    measurements[tag[len(prefix):]].append(_meaning(region, document))
        return conclusion, methods, results, measurements


def changed_evidence(previous, current, steps):
    before, old_methods, old_rows, old_regions = _snapshot(previous)
    after, new_methods, new_rows, new_regions = _snapshot(current)
    invalid = []
    for step in steps:
        key = word_step(step['group_label'], step['step_token'])
        item = _key(step['test_item'])
        if old_rows[key] != new_rows[key] or old_methods[item] != new_methods[item]:
            invalid.append(dict(group_label=step['group_label'], step_token=step['step_token']))
    changed = sorted(key for key in old_regions.keys() | new_regions.keys()
                     if old_regions[key] != new_regions[key])
    return dict(conclusion_edited=before != after, matrix_invalidated_steps=invalid,
                changed_measurements=changed)
