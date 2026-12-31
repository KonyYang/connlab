"""Build a reviewed working copy while preserving the source and unrelated package parts."""
from collections import Counter
from contextlib import nullcontext
from io import BytesIO
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from lxml import etree

from backend.application.report_authoring.conclusion_draft import DRAFT
from backend.application.report_authoring.methods import method_item_key
from backend.application.report_authoring.summary_values import method_value_conflict, same_sequence_value
from backend.application.report_authoring.project_information import digest
from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from backend.infrastructure.office.office_protected_document_gateway import (
    OfficeProtectedDocumentError, ProtectedWordPackageGateway,
)
from backend.infrastructure.office.test_report_document_gateway import _resize_rows, _set_cell_text
from .historical_layout import reuse_history, sections, startup_purpose
from .selective_import import startup_samples
from .matrix_sync import TABLE, _chapters, _description_cells, _method_table, guard_method_edit, sync_matrix
from .table_cells import cell_text, visible_rows, write_cell
from .pagination import keep_closing_note
from .project_word_fields import FieldPlan, replace_text, update_headers, update_narrative, update_purpose, update_samples


def _keep_template_headings(document):
    # Link the heading and any spacer paragraphs before a table. Matrix tables
    # can arrive in a later revision, after the example rows have been removed.
    for heading in document.paragraphs:
        if not re.match(r'^\s*(?:4[.)]\s*Test Description|5[.)]\s*Test Methods|7[.)]\s*Equipments?)\b',
                        heading.text, re.I):
            continue
        heading.paragraph_format.keep_with_next = True
        node = heading._p.getnext()
        while node is not None and node.tag == qn('w:p'):
            spacer = Paragraph(node, document._body)
            if spacer.text.strip():
                break
            spacer.paragraph_format.keep_with_next = True
            node = node.getnext()
        if node is not None and node.tag == qn('w:tbl') and len(node.tr_lst) > 1:
            for paragraph in node.tr_lst[0].xpath('.//w:p'):
                Paragraph(paragraph, document._body).paragraph_format.keep_with_next = True


def _initialize_approval_sections(document):
    for (number, _), blocks in sections(document).items():
        if number == 2:
            paragraphs = [p for p in blocks if isinstance(p, Paragraph) and p.text.strip()]
            for index, paragraph in enumerate(paragraphs):
                replace_text(paragraph, DRAFT if not index else '')
        if number not in (2, 7, 8):
            continue
        for table in (block for block in blocks if isinstance(block, Table) and block.rows):
            if number == 8:
                if ' '.join(table.cell(0, 0).text.casefold().split()) != 'revision level':
                    continue
                _resize_rows(table, 2)
                # A planned completion date cannot establish the release date.
                for cell, value in zip(table.rows[1].cells, ('A', 'All', 'Initial draft - not released', '')):
                    _set_cell_text(cell, value)
            else:
                for row in table.rows[1:]:
                    for cell in row.cells:
                        for paragraph in cell.paragraphs:
                            replace_text(paragraph, '')


def _save_package(source, target, replacements):
    # python-docx reserializes the whole package and may discard unrecognized Word
    # parts. Only transplant the actual edited XML into the original package.
    with ZipFile(source) as archive, ZipFile(target, 'w') as output:
        output.comment = archive.comment
        for info in archive.infolist():
            root = replacements.get(info.filename)
            data = (archive.read(info) if root is None
                    else etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True))
            output.writestr(info, data)


def _method_cells(table):
    """Only a unique item can own a method edit. Unrelated rows may move, appear or disappear."""
    rows = visible_rows(table)
    if not rows or any(len(row) != 4 for row in rows) or table.xpath('.//w:vMerge|.//w:gridSpan'):
        return {}
    names = [method_item_key(cell_text(row[0])) for row in rows[1:]]
    counts = Counter(names)
    return {(name, j): (i, j, cell_text(rows[i][0]), cell_text(rows[0][j]), rows[i][j])
            for i, name in enumerate(names, 1) if name and counts[name] == 1 for j in range(1, 4)}


def _summary_index(document, number):
    chapters = _chapters(document.element.body)
    if number == 4:
        tables = [node for node in chapters.get(4, ()) if node.tag == TABLE]
        return _description_cells(tables[0]) if len(tables) == 1 else {}
    table = _method_table(chapters)
    return _method_cells(table) if table is not None else {}


def _keep_summary_cells(document, number, proposed, edits):
    """Carry edits to the matching test and group/column in this output candidate only."""
    if not edits or proposed is None:
        raise Conflict(f'Check the edited Chapter {number} table against the current Matrix.')
    before = {(i, j): (key, item, column, cell)
              for key, (i, j, item, column, cell) in _summary_index(document, number).items() if j}
    after = _description_cells(proposed) if number == 4 else _method_cells(proposed)
    moved = []
    for i, j, stamp in edits:
        if (i, j) not in before:
            raise Conflict(f'Chapter {number} · Row {i + 1} · Column {j + 1} cannot be matched. Check this cell.')
        key, item, column, original = before[i, j]
        if key not in after:
            raise Conflict(f'Chapter {number} · {item} · {column} has no unique destination. '
                           'Check removed or repeated items or restore the original cell value.')
        _, _, item, column, target = after[key]
        value, authored = cell_text(target).strip(), cell_text(original).strip()
        if number == 4:
            if not column.casefold().startswith('group '):
                column = 'Group ' + column
            conflict = not same_sequence_value(item, authored, value)
        else:
            conflict = ((digest(value) != stamp and value != authored)
                        or method_value_conflict(j, authored, value))
        if conflict:
            hint = ' Correct the wording or use Edit plan.' if number == 5 else ''
            raise Conflict(f'Chapter {number} · {item} · {column} differs from the current Matrix. Check this cell.{hint}')
        write_cell(target, cell_text(original))
        moved.append((key, stamp))
    return moved


def project_matrix_tables(source, template, report, generated, *, remap=None):
    """Rebuild generated tables in an isolated candidate, leaving the saved chapters intact."""
    document, approved = Document(BytesIO(source)), Document(BytesIO(template))
    chapters = generated['chapters']
    issues = []
    tables = {}
    changes, _ = sync_matrix(document, approved, report, blocking_issues=issues, initial_tables=tables)
    for issue in issues:
        if issue['chapter'] in chapters or issue['chapter'] in (4, 5):
            raise ValueError(issue['message'])
    # Summary tables are independently editable. Never replace a manual chapter
    # just because a different, still-generated table needs the new step order.
    selected = {item['id'] for item in changes} - {f'matrix:{n}' for n in (4, 5) if n not in chapters}
    edits = {}
    for number, field in ((4, 'sequence_cells'), (5, 'method_cells')):
        if number not in chapters and (number == 5 or generated.get(field)):
            edits[number, field] = _keep_summary_cells(document, number, tables.get(number), generated.get(field))
            selected.add(f'matrix:{number}')
    if not selected:
        return source
    sync_matrix(document, approved, report, selected, initial_tables=tables)
    if remap is not None:
        # The approved layout can preserve the existing physical row order.
        for (number, field), moved in edits.items():
            final = _summary_index(document, number)
            if any(key not in final for key, _ in moved):
                raise Conflict(f'Check the edited Chapter {number} table against the current Matrix.')
            remap[field] = [[*final[key][:2], stamp] for key, stamp in moved]
    candidate = BytesIO()
    _save_package(BytesIO(source), candidate, {'word/document.xml': document.element})
    return candidate.getvalue()


def _read_document(path):
    # Explicit ownership releases the Windows file handle even if OPC parsing fails.
    try:
        with path.open('rb') as stream:
            return Document(stream)
    except (BadZipFile, KeyError, ValueError, etree.XMLSyntaxError, IndexError) as exc:
        raise ValueError('Choose a valid Word .docx report and approved template. '
                         'If damaged, repair the file in Word and save a new copy.') from exc


def prepare_word(source: Path, template: Path | None, target: Path | None, report, mode: str,
                 selected: set[str] | None, baseline: dict, *, reference: Path | None = None,
                 approver: tuple[str, str] | None = None, prepared_title: str | None = None,
                 initial_tables=None) -> dict:
    """Preview field choices or apply reviewed IDs to a caller-owned staging destination."""
    try:
        return _prepare(source, template, target, report, mode, selected, baseline, reference, approver, prepared_title, initial_tables)
    except OfficeProtectedDocumentError as exc:
        raise ValueError('Check Word protection on the report and template, then retry with a readable copy. '
                         + str(exc)) from exc
    except (BadZipFile, etree.XMLSyntaxError) as exc:
        raise ValueError('Repair the report or template in Word and select a valid Word .docx copy.') from exc


def _prepare(source, template, target, report, mode, selected, baseline, reference, approver, prepared_title, initial_tables):
    if mode not in {'standard', 'similar', 'update', 'import', 'samples'} or (target is None) != (selected is None):
        raise ValueError('Choose a report source and review changes before applying them.')
    if mode == 'similar' and template is None:
        raise ValueError('Select the approved E-3707_H template to reuse a historical report safely.')
    if mode == 'standard':
        template = source
    if target is not None and (target.resolve() in {path.resolve() for path in (source, template, reference) if path}
                               or (target.exists() and target.stat().st_size)):
        raise ValueError('Choose a separate empty working copy destination.')
    gateway = ProtectedWordPackageGateway()
    plan = FieldPlan('update' if mode in {'import', 'samples'} else mode, selected, baseline)
    with TemporaryDirectory(prefix='report-setup-') as folder:
        retained = Path(folder) / 'source.docx'
        protection = gateway.stage_editable_copy(source, retained)
        approved = None
        if template is not None:
            if template.resolve() == source.resolve():
                approved = retained
            else:
                approved = Path(folder) / 'template.docx'
                template_protection = gateway.stage_editable_copy(template, approved)
                if mode == 'similar' and template_protection.was_password_protected:
                    protection = template_protection
        base = approved if mode == 'similar' else retained
        document = _read_document(base)
        original = etree.tostring(document._element)
        settings = document.settings.element
        original_settings = etree.tostring(settings)
        pristine = _read_document(approved) if approved else None
        if mode == 'import':
            from .selective_import import import_sections
            with (gateway.readable_copy(reference) if reference else nullcontext(None)) as readable:
                replacements = import_sections(document, base, pristine, approved,
                                               _read_document(readable) if readable else None, report, plan)
            if target is not None:
                if etree.tostring(document._element) != original:
                    replacements['word/document.xml'] = document._element
                if not replacements:
                    raise ValueError('The selected fields no longer change the report. Preview again.')
                stage = Path(folder) / 'import.docx'
                _save_package(base, stage, replacements)
                if any(key.startswith(('reuse.method.', 'matrix:5')) for key in selected):
                    guard_method_edit(base, stage, report)
                gateway.restore_password_protection(stage, protection)
                shutil.copyfile(stage, target)
            return {'changes': plan.changes, 'warnings': list(dict.fromkeys(plan.warnings)),
                    'requires_review': True}
        historical = _read_document(retained) if mode == 'similar' else None
        if plan.initial:
            _initialize_approval_sections(document)
        if mode == 'samples':
            blocks = _chapters(document.element.body, (3,)).get(3)
            replacements = {}
            if blocks:
                paragraph_nodes = set(blocks[1:])
                paragraphs = {index: p for index, p in enumerate(document.paragraphs, 1) if p._p in paragraph_nodes}
                update_narrative(document, report, plan, paragraphs=paragraphs)
                tables = [Table(node, document._body) for node in blocks if node.tag == qn('w:tbl')]
                update_samples(document, report, plan, tables=tables)
            else:
                plan.warnings.append('Locate a unique Chapter 3 before importing sample information.')
        else:
            wording, automatic = startup_purpose(historical, report, plan) if historical is not None else (None, False)
            with ZipFile(base) as archive:
                if approved is not None:
                    with ZipFile(approved) as reference:
                        replacements = update_headers(archive, reference, report, plan,
                                                      approver=approver, prepared_title=prepared_title)
                else:
                    replacements = update_headers(archive, None, report, plan,
                                                  approver=approver, prepared_title=prepared_title)
            update_purpose(document, report, plan, wording, automatic=automatic)
            update_narrative(document, report, plan)
            update_samples(document, report, plan)
        invalidated = []
        field_warnings = list(dict.fromkeys(plan.warnings))
        blocking_issues = []
        proposed_methods = [] if historical is not None else None
        if mode != 'samples' and (plan.initial or report.groups):
            matrix_changes, warnings = sync_matrix(
                document, pristine, report, selected, initial=plan.initial, invalidated_steps=invalidated,
                blocking_issues=blocking_issues, proposed_methods=proposed_methods,
                initial_tables=initial_tables if mode == 'standard' else None,
            )
            plan.changes.extend(matrix_changes)
            plan.warnings.extend(warnings)
        if historical is not None:
            same_parts = startup_samples(historical, document, plan)
            reuse_history(historical, document, report, plan, proposed_methods, same_parts=same_parts)
            chapters = _chapters(historical.element.body, (1, 3, 5))
            # sections() groups equal headings, so it cannot establish uniqueness.
            # Purpose also uses the product from the source sample chapter.
            for number, prefixes in ((1, ('reuse.purpose',)),
                                     (3, ('reuse.purpose', 'reuse.sample.', 'reuse.extra.3.')),
                                     (5, ('reuse.method.',))):
                if chapters.get(number) == []:
                    plan.advise(f'Duplicate chapter {number}. Check the historical source manually.')
                    for change in plan.changes:
                        if change['id'].startswith(prefixes):
                            change['automatic'] = False
        if plan.initial and target is not None:
            _keep_template_headings(document)
            keep_closing_note(document.element.body)
        if target is not None:
            if etree.tostring(document._element) != original:
                replacements['word/document.xml'] = document._element
            if etree.tostring(settings) != original_settings:
                part = document.part.part_related_by(RT.SETTINGS)
                replacements[str(part.partname).lstrip('/')] = settings
            if not replacements and mode != 'similar':
                shutil.copyfile(source, target)
            else:
                stage = Path(folder) / 'working.docx'
                _save_package(base, stage, replacements)
                gateway.restore_password_protection(stage, protection)
                shutil.copyfile(stage, target)
    return {'changes': plan.changes, 'warnings': list(dict.fromkeys(plan.warnings)),
            'requires_review': bool(set(plan.warnings) - set(plan.advisories)),
            'blocking_issues': blocking_issues, 'field_warnings': field_warnings,
            'baseline': plan.baseline, 'matrix_invalidated_steps': invalidated}
