"""The ordered Chapter 7 choices survive preview, joint saving and a new read."""
from io import BytesIO
from types import SimpleNamespace

from docx import Document
import pytest

from backend.api import dependencies
from tests.integration.test_incremental_report_save import (
    BASE, PREVIEW, SAVE, _catalog, _text, action, begin, chapter, empty, lab, ok, render, snapshot, submit,
)
from tests.integration.test_report_r3c_equipment import equipment, section_lab

CHECK = BASE + '/working-copy/equipment/review'
SCOPE = 'DG-L-0002'
CHAMBER = 'DG-Q-0190'


def review(client, state, *ids):
    return ok(client.post(CHECK, json=dict(expected_revision=state['revision'], report_ids=list(ids))))


def equipment_edit(state, *rows, catalog=None):
    request = dict(expected_revision=state['revision'], expected_sha256=state['outputs'][-1]['artifact']['sha256'],
                   report_ids=[r['id'] for r in rows], equipment_rows=list(rows))
    if catalog:
        request.update(catalog_sha256=catalog['catalog_sha256'], catalog_period=catalog['period'])
    return action('equipment', request)


def entry(source, fields):
    return dict(id=fields[2], source=source, fields=fields)


def equipment_table(doc):
    table, = [t for t in doc.tables if len(t.columns) == 5 and t.cell(0, 2).text == 'ID Number']
    return [[cell.text for cell in row.cells] for row in table.rows[1:]]


def test_live_review_uses_explicit_ids_including_empty_without_word_or_seed_fallback(section_lab, equipment):
    client = section_lab['client']
    state = ok(client.get(BASE))
    _, _, _, rows, _ = equipment
    rows.append(SimpleNamespace(**(vars(rows[1]) | {'equipment_id': 'DG-Q-0639'})))
    response = review(client, state, 'q-0639', CHAMBER, 'Q-9999', CHAMBER, 'unknown')
    assert response['ids'] == ['DG-Q-0639', CHAMBER, 'DG-Q-9999', CHAMBER, 'unknown']
    assert [item['id'] for item in response['selected']] == ['DG-Q-0639', CHAMBER, 'DG-Q-9999']
    first, _, missing = response['selected']
    assert first['can_replace'] and first['fields'][3:] == ['29-Dec-2025', '28-Dec-2026']
    assert missing['status'] == 'unmatched' and not missing['can_replace']
    assert not review(client, state)['selected']
    assert ok(client.get(BASE)) == state
    assert client.post(CHECK, json=dict(expected_revision=0, report_ids=[])).status_code == 409


def test_newer_certificate_is_only_a_warning_for_earlier_testing(section_lab, equipment):
    client = section_lab['client']
    _, _, _, rows, _ = equipment
    rows[1].last_calibration_date, rows[1].calibration_due_date = '2027-01-01', '2027-12-31'
    changed, = review(client, ok(client.get(BASE)), CHAMBER)['selected']
    assert not changed['can_replace'] and 'earlier certificate' in changed['notice']


def test_per_row_selection_and_reorder_survive_creation_then_edit_without_catalog(lab, monkeypatch, render):
    folder, _ = empty(lab)
    _catalog(lab, monkeypatch)
    client = lab['client']
    state = begin(client)
    reviewed = review(client, state, SCOPE, CHAMBER)
    adopted = entry('catalog', reviewed['selected'][0]['fields'])
    manual = entry('manual', ['Lab chamber', 'Hand entry', CHAMBER, '25/Nov/2025', '24/Nov/2026'])
    body = snapshot(lab, equipment_edit(state, adopted, manual, catalog=reviewed))
    view = ok(client.post(PREVIEW, json=body))
    expected = [adopted['fields'], manual['fields']]
    assert equipment_table(Document(BytesIO(render.docs[-1]))) == expected
    state = ok(client.post(SAVE, json=submit(body, plan_id=view['plan_id'])))['state']
    path = folder / state['live']['file_name']
    assert equipment_table(Document(path)) == expected
    # Reordering retained and manually edited fields requires no catalog read.
    monkeypatch.setattr(dependencies, 'ExternalExcelReadService', lambda _: SimpleNamespace(
        read_equipment_calibrations=lambda: pytest.fail('Unexpected catalog access')))
    kept = entry('word', manual['fields'])
    added = entry('manual', ['Camera', '', 'DG-Q-9999', '', ''])
    changed = entry('manual', ['Lab scope', *adopted['fields'][1:]])
    edit = equipment_edit(state, kept, added, changed)
    saved = ok(client.post(SAVE, json=submit(snapshot(lab, edit))))
    assert not saved['plan']['excluded']
    assert equipment_table(Document(path)) == [kept['fields'], added['fields'], changed['fields']]


@pytest.mark.parametrize('bad', ['fields', 'word', 'period', 'checksum', 'unavailable', 'duplicate', 'order'])
def test_unsafe_equipment_does_not_drop_other_chapter(lab, monkeypatch, bad):
    folder, _ = empty(lab)
    _catalog(lab, monkeypatch)
    client = lab['client']
    state = begin(client)
    approved = review(client, state, SCOPE)
    adopted = entry('catalog', approved['selected'][0]['fields'])
    edit = equipment_edit(state, adopted, catalog=approved)
    request = edit['request']
    if bad == 'fields':
        adopted['fields'][4] = '26/Nov/2026'
    elif bad == 'word':
        adopted['source'] = 'word'
    elif bad == 'period':
        request['catalog_period'] = '01/Jan/2020'
    elif bad == 'checksum':
        (lab['root'] / 'calibration.xlsx').write_bytes(b'changed')
    elif bad == 'unavailable':
        (lab['root'] / 'calibration.xlsx').unlink()
    elif bad == 'duplicate':
        request['report_ids'].append(SCOPE)
        request['equipment_rows'].append(adopted)
    else:
        request['report_ids'][0] = CHAMBER
    body = snapshot(lab, _text(client, state, 1, 'Keep this purpose.'), edit)
    saved = ok(client.post(SAVE, json=submit(body)))
    assert saved['plan']['status'] == 'partial'
    assert any(row.get('index') == 1 for row in saved['plan']['excluded'])
    doc = Document(folder / saved['state']['live']['file_name'])
    assert 'Keep this purpose.' in [p.text for p in doc.paragraphs]
    assert all(SCOPE not in row for row in equipment_table(doc))


def _existing(lab, monkeypatch, rows=(), *, merged=False):
    from tests.integration.test_live_report import official_report, sync
    from tests.unit.report_authoring.test_word_headers import form

    path, _ = official_report(lab)
    _catalog(lab, monkeypatch)
    doc = Document()
    section = doc.sections[0]
    section.different_first_page_header_footer = True
    section.footer.paragraphs[0].text = 'E-3707'
    form(section.first_page_header, 'DL-2026-05-001 Rev.B').cell(1, 2).text = '01/Oct/2026'
    doc.add_paragraph('7. EQUIPMENTS')
    table = doc.add_table(rows=2, cols=5)
    for cell, value in zip(table.rows[0].cells, ('Item', 'Manufacturer', 'ID Number', 'Last Cal.', 'Cal. Due')):
        cell.text = value
    for index, fields in enumerate(rows, 1):
        row = table.rows[index] if index < len(table.rows) else table.add_row()
        for cell, value in zip(row.cells, fields, strict=True):
            cell.text = value
    if merged:
        table.cell(1, 0).merge(table.cell(1, 1)).text = 'Manual annotation'
    doc.save(path)
    return path, sync(lab['client'])


def test_rechecking_corrected_list_does_not_inherit_duplicate_word_ids(lab, monkeypatch):
    row = ['Manual name', 'Manual model', CHAMBER, '25/Nov/2025', '24/Nov/2026']
    path, state = _existing(lab, monkeypatch, [row, row])
    client = lab['client']
    before = path.read_bytes()
    response = review(client, state, SCOPE)
    assert [item['id'] for item in response['selected']] == [SCOPE]
    assert not review(client, state)['selected']
    assert path.read_bytes() == before
    edited = equipment_edit(state, entry('word', row), entry('catalog', response['selected'][0]['fields']),
                            catalog=response)
    saved = ok(client.post(SAVE, json=submit(snapshot(lab, edited))))
    assert not saved['plan']['excluded']
    assert equipment_table(Document(path)) == [row, response['selected'][0]['fields']]


def test_joint_change_to_dates_tested_does_not_silently_reuse_an_old_review(lab, monkeypatch):
    path, state = _existing(lab, monkeypatch)
    client = lab['client']
    reviewed = review(client, state, SCOPE)
    edit = equipment_edit(state, entry('catalog', reviewed['selected'][0]['fields']), catalog=reviewed)
    header = chapter(client, state, 0)
    dates = next(row for row in header['blocks'] if row.get('field_key') == 'dates_tested')
    new_dates = '20/Oct/2026 to 21/Oct/2026'
    change = action('chapter', dict(
        expected_revision=state['revision'], chapter_id=header['id'],
        header_source_sha256=header['header']['source_sha256'], edits=[dict(id=dates['id'], text=new_dates)],
    ))
    saved = ok(client.post(SAVE, json=submit(snapshot(lab, edit, change))))
    assert any(item.get('index') == 0 and 'Dates Tested' in item['reason']
               for item in saved['plan']['excluded']), saved['plan']['excluded']
    assert all(SCOPE not in row for row in equipment_table(Document(path)))
    assert review(client, saved['state'], SCOPE)['period'] == new_dates


def test_catalog_unavailable_keeps_current_selection(section_lab, equipment):
    client = section_lab['client']
    _, _, _, _, book = equipment
    book.unlink()
    answer = review(client, ok(client.get(BASE)), CHAMBER, 'unknown')
    assert answer['catalog_error']
    assert answer['ids'] == [CHAMBER, 'unknown']
    assert 'selected' not in answer


@pytest.mark.parametrize('change', ['adopt', 'edit', 'catalog-changed'])
def test_equipment_after_preview_keeps_source_guards_without_second_render(lab, monkeypatch, render, change):
    from tests.integration.test_report_incremental_save import after_preview

    folder, _ = empty(lab)
    _catalog(lab, monkeypatch)
    client = lab['client']
    state = begin(client)
    approved = review(client, state, SCOPE)
    adopted = entry('catalog', approved['selected'][0]['fields'])
    choice = equipment_edit(state, adopted, catalog=approved)
    earlier = [] if change == 'adopt' else [choice]
    view = ok(client.post(PREVIEW, json=snapshot(lab, *earlier)))
    if change == 'edit':
        manual = entry('manual', ['My scope', *adopted['fields'][1:]])
        choice = equipment_edit(state, manual)
    if change == 'catalog-changed':
        (lab['root'] / 'calibration.xlsx').write_bytes(b'changed after review')
    body = snapshot(lab, choice, _text(client, state, 1, 'Edited after preview.'))
    saved = ok(client.post(SAVE, json=submit(body, replan=after_preview(view))))
    doc = Document(folder / saved['state']['live']['file_name'])
    assert len(render.docs) == 1
    assert 'Edited after preview.' in [p.text for p in doc.paragraphs]
    if change == 'catalog-changed':
        assert any(item.get('index') == 0 and 'workbook changed' in item['reason']
                   for item in saved['plan']['excluded'])
        assert all(SCOPE not in row for row in equipment_table(doc))
    else:
        assert not saved['plan']['excluded']
        assert equipment_table(doc) == [(manual if change == 'edit' else adopted)['fields']]


def test_retain_actual_earlier_cycle_and_do_not_mark_it_overdue_for_historic_use(lab, monkeypatch):
    path, state = _existing(lab, monkeypatch)
    client = lab['client']
    scope = SimpleNamespace(equipment_id=CHAMBER, equipment_name='Chamber', manufacturer='Test',
        last_calibration_date='2026-11-26', calibration_due_date='2027-11-25', source_sheet='Equipment')
    old = SimpleNamespace(**(vars(scope) | dict(last_calibration_date='2025-11-25', calibration_due_date='2026-11-24')))
    book = lab['root'] / 'calibration.xlsx'
    reader = SimpleNamespace(read_equipment_calibrations=lambda: SimpleNamespace(resource_path=book, rows=[scope, old]))
    monkeypatch.setattr(dependencies, 'ExternalExcelReadService', lambda _: reader)
    from backend.application.tools_equipment_report_service import ToolsEquipmentReportService
    from datetime import date

    init = ToolsEquipmentReportService.__init__

    def historical(self, **kwargs):
        init(self, **dict(kwargs, today=lambda: date(2027, 3, 1)))

    monkeypatch.setattr(ToolsEquipmentReportService, '__init__', historical)
    response = review(client, state, CHAMBER)
    candidate, = response['selected']
    assert candidate['expired_today'] and candidate['can_replace']
    assert candidate['fields'][3:] == ['25-Nov-2025', '24-Nov-2026']
    edit = equipment_edit(state, entry('catalog', candidate['fields']), catalog=response)
    saved = ok(client.post(SAVE, json=submit(snapshot(lab, edit))))
    assert not saved['plan']['excluded']
    doc = Document(path)
    assert equipment_table(doc) == [candidate['fields']]
    assert str(doc.tables[-1].cell(1, 4).paragraphs[0].runs[0].font.color.rgb) == '000000'


def test_query_still_works_but_cannot_overwrite_a_merged_manual_table(lab, monkeypatch, render):
    path, state = _existing(lab, monkeypatch, merged=True)
    client = lab['client']
    before = path.read_bytes()
    response = review(client, state, SCOPE)
    edit = equipment_edit(state, entry('catalog', response['selected'][0]['fields']), catalog=response)
    view = ok(client.post(PREVIEW, json=snapshot(lab, edit)))
    assert path.read_bytes() == before
    assert any('merged' in item['reason'] for item in view['excluded'])
    assert equipment_table(Document(BytesIO(render.docs[-1])))[0][0] == 'Manual annotation'
