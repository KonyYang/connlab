"""Compare saved Word meaning by chapter and Step, ignoring Word's run and revision IDs."""
from collections import defaultdict
from hashlib import sha256

from docx import Document
from docx.oxml.ns import qn

from backend.application.report_authoring.matrix_evidence import word_step
from backend.infrastructure.office.office_protected_document_gateway import ProtectedWordPackageGateway
from .matrix_sync import TABLE, _chapters, _group_heading, _key, _method_table, _rows, _headers

_REL = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'


def _meaning(node, document):
    text = tuple(''.join(p.xpath('.//w:t/text()')) for p in node.xpath('self::w:p|.//w:p'))
    objects = []
    for child in node.iter():
        for key, value in child.attrib.items():
            if key.startswith(_REL) and value in document.part.rels:
                rel = document.part.rels[value]
                objects.append(rel.target_ref if rel.is_external else sha256(rel.target_part.blob).hexdigest())
    return text, tuple(objects), tuple(node.xpath('.//w:instrText/text()'))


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
        return conclusion, methods, results


def changed_evidence(previous, current, steps):
    before, old_methods, old_rows = _snapshot(previous)
    after, new_methods, new_rows = _snapshot(current)
    invalid = []
    for step in steps:
        key = word_step(step['group_label'], step['step_token'])
        item = _key(step['test_item'])
        if old_rows[key] != new_rows[key] or old_methods[item] != new_methods[item]:
            invalid.append(dict(group_label=step['group_label'], step_token=step['step_token']))
    return dict(conclusion_edited=before != after, matrix_invalidated_steps=invalid)
