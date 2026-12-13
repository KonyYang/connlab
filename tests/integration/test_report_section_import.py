"""Selective imports edit the current Word only at explicitly reviewed destinations."""
from dataclasses import replace
from io import BytesIO

import pytest
from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement

from tests.integration.test_internal_report_generation_api import lab
from tests.integration.test_live_report import create, empty, ok, sync
from tests.integration.test_report_authoring_api import upload
from tests.integration.test_report_first_entry import action, begin
from tests.integration.test_report_project_information import INFO
from backend.infrastructure.office.report_authoring.project_word import prepare_word
from tests.unit.test_test_report_document_gateway import _build_template, _report


def _initialize(source, template, output, report):
    mode = 'standard' if source == template else 'similar'
    preview = prepare_word(source, template, None, report, mode, None, {})
    selected = {c['id'] for item in preview['changes'] for c in (item.get('fields') or [item])
                if c.get('automatic', c['default'])}
    prepare_word(source, template, output, report, mode, selected, {})
    return Document(output), preview, selected


def test_quick_standard_leaves_tester_pending_when_only_project_leader_is_known(tmp_path):
    template = _build_template(tmp_path / 'approved.docx')
    original = Document(template)
    rows = original.sections[0].first_page_header.tables[0].rows
    for cell, label in zip(rows[0].cells, ('Report No.', 'Date of report', 'Dates tested', 'Tested by'), strict=True):
        cell.paragraphs[0].insert_paragraph_before(label)
    roles = rows[1].cells
    for cell, label in zip(roles[2:], ('Prepared By/Title', 'Approved By/Title'), strict=True):
        cell.paragraphs[0].insert_paragraph_before(label)
        cell.add_paragraph('Template example role')
    original.save(template)
    report = replace(_report(), tested_by='', project_leader='Only the project leader')
    doc, _, _ = _initialize(template, template, tmp_path / 'current.docx', report)
    header = doc.sections[0].first_page_header.tables[0]
    assert header.cell(0, 3).paragraphs[-1].text == '[To be confirmed]'
    assert report.project_leader not in header._element.xml
    prepared, approved = header.rows[1].cells[2:]
    # The local profile supplies only the job title. It cannot sign for either person.
    assert [p.text for p in prepared.paragraphs[1:]] == ['[To be confirmed]', 'Lab Test Engineer']
    assert [p.text for p in approved.paragraphs[1:]] == ['[To be confirmed]', '[To be confirmed]']


def test_quick_history_prefers_project_facts_and_reuses_only_matching_gaps(tmp_path):
    template = _build_template(tmp_path / 'approved.docx')
    source = tmp_path / 'old.docx'
    report = _report()
    old, _, _ = _initialize(template, template, source, report)
    old.paragraphs[1].text = 'Evaluate Pin by qualification testing against GS-12-2005.'
    old.tables[0].cell(1, 3).text = 'Copper alloy'
    old.tables[0].cell(1, 4).text = 'Old plating'
    old.tables[0].cell(1, 5).text = 'No visible damage after inspection'
    old.tables[0].cell(2, 3).text = 'Wrong part material'
    old.sections[0].first_page_header.tables[0].cell(1, 2).text = 'Old Author'
    methods = next(t for t in old.tables if t.cell(0, 1).text.lower().strip() == 'test method')
    methods.cell(1, 1).text = 'Historical procedure'
    old.save(source)
    a, b = report.sample_rows
    report = replace(report, product_name='New Connector', test_description='validation testing',
                     sample_rows=(replace(a, material='', lubricant=''), replace(b, part_number='Different', material='')))
    doc, preview, selected = _initialize(source, template, tmp_path / 'new.docx', report)
    assert 'reuse.purpose' in selected and 'reuse.summary' not in selected
    assert 'Evaluate New Connector by validation testing' in doc._element.xml
    assert doc.tables[0].cell(1, 3).text == 'Copper alloy'
    assert doc.tables[0].cell(1, 4).text == a.plating
    assert not doc.tables[0].cell(1, 5).text
    assert 'Wrong part material' not in doc._element.xml
    assert 'Historical procedure' not in doc._element.xml
    assert 'Old Author' not in doc.sections[0].first_page_header._element.xml
    assert doc.sections[0].first_page_header.tables[0].cell(0, 3).text == '[To be confirmed]'
    assert next(c for c in preview['changes'] if c['id'].endswith('.tested_by'))['default']
    assert not next(c for c in preview['changes'] if c['id'] == 'reuse.purpose')['default']
    manual, _, _ = _initialize(source, template, tmp_path / 'manual.docx',
                               replace(report, purpose_text='Keep this project purpose.'))
    assert 'Keep this project purpose.' in manual._element.xml
    assert 'Evaluate New Connector' not in manual._element.xml


def test_quick_history_skips_unresolved_old_identity_and_ambiguous_samples(tmp_path):
    template = _build_template(tmp_path / 'approved.docx')
    source = tmp_path / 'old.docx'
    report = _report()
    old, _, _ = _initialize(template, template, source, report)
    old.paragraphs[1].text = 'Evaluate Legacy99 for John Smith on 12 March 2020.'
    old.tables[0].cell(2, 1).text = report.sample_rows[0].part_number
    old.save(source)
    report = replace(report, sample_rows=(replace(report.sample_rows[0], material=''),))
    doc, preview, selected = _initialize(source, template, tmp_path / 'new.docx', report)
    assert 'reuse.purpose' not in selected
    assert 'Legacy99' not in doc._element.xml and not doc.tables[0].cell(1, 3).text
    assert any('part number' in w.lower() for w in preview['warnings'])


def test_quick_history_keeps_findings_out_of_purpose(tmp_path):
    template = _build_template(tmp_path / 'approved.docx')
    source = tmp_path / 'old.docx'
    report = _report()
    old, _, _ = _initialize(template, template, source, report)
    old.paragraphs[1].text = 'Evaluate the connector. Samples showed visible cracks after testing.'
    old.save(source)
    doc, preview, selected = _initialize(source, template, tmp_path / 'new.docx', report)
    assert 'reuse.purpose' not in selected
    assert 'visible cracks' not in doc._element.xml
    assert any('Purpose' in warning for warning in preview['warnings'])


def test_quick_history_fills_only_empty_compatible_matrix_methods(tmp_path):
    template = _build_template(tmp_path / 'approved.docx')
    source = tmp_path / 'old.docx'
    report = _report()
    old, _, _ = _initialize(template, template, source, report)
    methods = next(t for t in old.tables if t.cell(0, 1).text.lower().strip() == 'test method')
    methods.cell(1, 1).text = 'Historical inspection procedure'
    methods.cell(2, 1).text = 'Incompatible method'
    methods.cell(2, 2).text = 'Different condition'
    _heading(old, 4).insert_paragraph_before('Samples use a keyed housing.')
    _heading(old, 4).insert_paragraph_before('Samples were supplied by John Smith.')
    _heading(old, 4).insert_paragraph_before('Samples have visible cracks after testing.')
    _heading(old, 4).insert_paragraph_before('The samples have no visible damage after inspection.')
    old.save(source)
    groups = tuple(replace(g, steps=tuple(replace(s, method='') for s in g.steps)) for g in report.groups)
    doc, plan, _ = _initialize(source, template, tmp_path / 'new.docx', replace(report, groups=groups))
    assert 'Historical inspection procedure' in doc._element.xml
    assert 'Incompatible method' not in doc._element.xml
    assert 'Samples use a keyed housing.' in doc._element.xml
    assert 'John Smith' not in doc._element.xml
    assert 'visible cracks' not in doc._element.xml and 'visible damage' not in doc._element.xml
    assert any('Verify the historical method' in w for w in plan['warnings'])


def test_quick_history_never_combines_duplicate_source_chapters(tmp_path):
    template = _build_template(tmp_path / 'approved.docx')
    source = tmp_path / 'old.docx'
    report = _report()
    old, _, _ = _initialize(template, template, source, report)
    old.paragraphs[1].text = 'Evaluate fit.'
    old.paragraphs[1].insert_paragraph_before(_heading(old, 1).text)
    _heading(old, 4).insert_paragraph_before(_heading(old, 3).text)
    old.save(source)
    report = replace(report, sample_rows=(replace(report.sample_rows[0], material=''),))
    doc, plan, selected = _initialize(source, template, tmp_path / 'new.docx', report)
    assert 'reuse.purpose' not in selected
    assert not doc.tables[0].cell(1, 3).text
    assert any('duplicate' in w.lower() for w in plan['warnings'])


def _request(state, mode='import', **extra):
    return dict(mode=mode, expected_revision=state['revision'],
                output_id=state['outputs'][-1]['output_id'], **extra)


def _apply(client, request, preview, selected, **extra):
    return client.post(INFO + '/apply', json=dict(**request, preview_sha256=preview['preview_sha256'],
                                                selected=selected, **extra))


def _history(client, state, document):
    stream = BytesIO()
    document.save(stream)
    state = ok(upload({'client': client}, role='layout_reference', revision=state['revision'],
                      content=stream.getvalue()))
    return _request(state, source_id=state['sources'][-1]['source_id'])


def _heading(document, number):
    return next(p for p in document.paragraphs if p.text.startswith(f'{number}.'))


@pytest.mark.parametrize('layout', ['missing', 'custom', 'reordered'])
def test_extra_wording_stays_inside_the_actual_target_section(lab, layout):
    client = lab['client']
    folder, _ = empty(lab)
    path = folder / create(client)['live']['file_name']
    reference = Document(path)
    sentence = 'Samples use a keyed housing.'
    _heading(reference, 4).insert_paragraph_before(sentence)
    current = Document(path)
    samples, sequence = _heading(current, 3), _heading(current, 4)
    if layout == 'missing':
        samples.text = 'SPECIAL INSTRUCTIONS'
        samples.style = 'Heading 1'
    elif layout == 'custom':
        sequence.insert_paragraph_before('Special instructions', style='Heading 1')
    else:
        samples._p.addprevious(sequence._p)
    current.save(path)
    request = _history(client, sync(client), reference)
    plan = ok(client.post(INFO + '/preview', json=request))
    choices = [item['id'] for item in plan['changes'] if item['proposed'] == sentence]
    if layout == 'missing':
        assert not choices
        assert any('Chapter 3' in message for message in plan['warnings'])
        return
    assert len(choices) == 1
    ok(_apply(client, request, plan, choices))
    actual = Document(path)
    paragraphs = [p.text for p in actual.paragraphs]
    following = 'Special instructions' if layout == 'custom' else _heading(actual, 5).text
    assert paragraphs.index(_heading(actual, 3).text) < paragraphs.index(sentence) < paragraphs.index(following)


def test_historical_paragraphs_exclude_hidden_structured_and_signed_text(lab):
    client = lab['client']
    folder, _ = empty(lab)
    state = create(client)
    source = Document(folder / state['live']['file_name'])
    source.paragraphs[1].text = 'Evaluate fit.'
    hidden = source.styles.add_style('Historical hidden', WD_STYLE_TYPE.CHARACTER)
    hidden.font.hidden = True
    for following in (2, 4, 5, 6):
        anchor = _heading(source, following)
        anchor.insert_paragraph_before('Signed by John')
        anchor.insert_paragraph_before('Hidden source').runs[0].font.hidden = True
        anchor.insert_paragraph_before('Inherited secret').runs[0].style = hidden
        structured = anchor.insert_paragraph_before('Field result')
        structured.runs[0]._r.append(OxmlElement('w:fldChar'))
    _heading(source, 4).insert_paragraph_before('The mating housing is keyed.')
    request = _history(client, state, source)
    plan = ok(client.post(INFO + '/preview', json=request))
    proposed = [item['proposed'] for item in plan['changes']]
    assert 'Evaluate fit.' in proposed and 'The mating housing is keyed.' in proposed
    assert not any(s in str(proposed) for s in ('Signed by John', 'Hidden source', 'Inherited secret', 'Field result'))
    chosen = [item['id'] for item in plan['changes'] if item['proposed'] in ('Evaluate fit.', 'The mating housing is keyed.')]
    ok(_apply(client, request, plan, chosen))
    actual = Document(folder / state['live']['file_name'])._element.xml
    assert 'Evaluate fit.' in actual and 'The mating housing is keyed.' in actual
    assert not any(s in actual for s in ('Signed by John', 'Hidden source', 'Inherited secret', 'Field result'))


def test_plain_insertions_are_reviewed_as_complete_visible_text(lab):
    client = lab['client']
    folder, _ = empty(lab)
    state = create(client)
    source = Document(folder / state['live']['file_name'])

    def inserted(paragraph, value):
        marker = OxmlElement('w:ins')
        run = paragraph.add_run(value)
        marker.append(run._r)
        paragraph._p.append(marker)
        return run

    source.paragraphs[1].text = 'Check fit'
    inserted(source.paragraphs[1], ' before assembly.')
    anchor = _heading(source, 4)
    inserted(anchor.insert_paragraph_before('This was '), 'signed by John')
    inserted(anchor.insert_paragraph_before('A private '), 'note').font.hidden = True
    request = _history(client, state, source)
    plan = ok(client.post(INFO + '/preview', json=request))
    values = {item['proposed']: item['id'] for item in plan['changes']}
    assert 'Check fit before assembly.' in values
    assert 'This was' not in str(values) and 'A private' not in str(values)
    ok(_apply(client, request, plan, [values['Check fit before assembly.']]))
    result = Document(folder / state['live']['file_name']).paragraphs[1]
    assert result.text == 'Check fit before assembly.' and not result._p.xpath('.//w:ins')


def test_import_only_reviewed_purpose_and_material_without_old_findings(lab):
    client = lab['client']
    folder, _ = empty(lab)
    state = create(client)
    path = folder / state['live']['file_name']
    target = Document(path)
    target.add_paragraph('Keep my appendix').runs[0].bold = True
    target.save(path)
    state = sync(client)
    original = path.read_bytes()
    old = Document(path)
    old.paragraphs[1].text = 'Evaluate connector durability.'
    old.paragraphs[3].text = 'Old report passed.'
    old.tables[0].cell(1, 2).text = 'OLD-LOT'
    old.tables[0].cell(1, 3).text = 'Copper alloy'
    old.tables[0].cell(1, 4).text = 'Old optional plating'
    old.add_paragraph('Old appendix evidence')
    request = _history(client, state, old)
    plan = ok(client.post(INFO+'/preview', json=request))
    choices = {item['proposed']: item for item in plan['changes']}
    selected = [choices[value]['id'] for value in ('Evaluate connector durability.', 'Copper alloy')]
    assert 'Old optional plating' in choices
    assert 'OLD-LOT' not in str(plan) and 'Old report passed.' not in str(plan)
    assert not any(item['default'] for item in plan['changes'])
    assert _apply(client, request, plan, ['reuse.summary']).status_code == 422
    assert _apply(client, request, plan, []).status_code == 422
    assert path.read_bytes() == original
    result = ok(_apply(client, request, plan, selected))
    document = Document(path)
    assert document.paragraphs[1].text == 'Evaluate connector durability.'
    assert document.tables[0].cell(1, 3).text == 'Copper alloy'
    assert document.paragraphs[-1].runs[0].bold
    assert document.paragraphs[-1].text == 'Keep my appendix'
    assert 'Old optional plating' not in document._element.xml and 'Old report passed.' not in document._element.xml
    assert result['outputs'][-1]['evidence']['section_import']['source_id'] == request['source_id']
    assert _apply(client, request, plan, selected).status_code == 409
    assert client.get(result['outputs'][-2]['download_url']).content == original


def test_import_rejects_changed_current_word_and_preview_substitution(lab):
    client = lab['client']
    folder, _ = empty(lab)
    state = create(client)
    path = folder / state['live']['file_name']
    old = Document(path)
    old.paragraphs[1].text = 'Evaluate fit.'
    request = _history(client, state, old)
    plan = ok(client.post(INFO+'/preview', json=request))
    chosen = [next(item['id'] for item in plan['changes'] if item['proposed'] == 'Evaluate fit.')]
    standard = {**request, 'source_id': None}
    assert _apply(client, standard, plan, chosen).status_code == 409
    edited = Document(path)
    edited.add_paragraph('Concurrent append')
    edited.save(path)
    before = path.read_bytes()
    assert _apply(client, request, plan, chosen).status_code == 409
    assert path.read_bytes() == before


def test_multi_sample_import_uses_one_reviewed_source_row_per_target(lab):
    client = lab['client']
    folder, _ = empty(lab)
    state = create(client)
    path = folder / state['live']['file_name']
    old = Document(path)
    old.paragraphs[1].text = 'Evaluate durability against GS-12-2005.'
    samples = old.tables[0]
    samples.cell(1, 1).text = 'Part A'
    samples.cell(1, 3).text = 'Material A'
    second = samples.add_row()
    second.cells[1].text = 'Part B'
    second.cells[3].text = 'Material B'
    second.cells[3].add_paragraph('Finish B')
    second.cells[4].text = 'Plating B'
    request = _history(client, state, old)
    plan = ok(client.post(INFO+'/preview', json=request))
    choices = {item['proposed']: item for item in plan['changes']}
    assert any(text.startswith('Evaluate durability against') for text in choices)
    target = choices['Material B\nFinish B']
    assert target['sample_target'] == 1 and target['sample_source'] == 2
    assert 'Part B' in target['sample_label']
    before = path.read_bytes()
    mixed = [choices['Material A']['id'], choices['Plating B']['id']]
    assert _apply(client, request, plan, mixed).status_code == 422
    assert path.read_bytes() == before
    ok(_apply(client, request, plan, [target['id'], choices['Plating B']['id']]))
    result = Document(path).tables[0]
    assert result.cell(1, 3).text == 'Material B\nFinish B' and result.cell(1, 4).text == 'Plating B'
    assert result.cell(1, 1).text != 'Part B'


def test_reviewed_whole_rebuild_waits_for_explicit_save_to_word(lab):
    client = lab['client']
    folder, _ = empty(lab)
    state = create(client)
    path = folder / state['live']['file_name']
    manual = Document(path)
    manual.add_paragraph('Keep in history')
    manual.save(path)
    before = path.read_bytes()
    state = sync(client)
    request = _request(state, mode='standard')
    plan = ok(client.post(INFO+'/preview', json=request))
    choices = [item['id'] for item in plan['changes'] if item['default']]
    assert _apply(client, request, plan, choices).status_code == 409
    assert path.read_bytes() == before
    draft = ok(_apply(client, request, plan, choices, confirm_replace=True))
    assert path.read_bytes() == before
    assert draft['live']['replacement_pending']
    assert client.get(draft['outputs'][-2]['download_url']).content == before
    result = ok(action(client, draft, 'create', replace_sha256=draft['live']['creation_replace_sha256']))
    assert result['live']['status'] == 'current'
    assert 'Keep in history' not in Document(path)._element.xml
    assert list(folder.iterdir()) == [path]


def test_import_before_creation_resumes_and_standard_wording_can_be_restored(lab):
    client = lab['client']
    folder, _ = empty(lab)
    state = begin(client)
    source = Document(BytesIO(client.get(state['outputs'][-1]['download_url']).content))
    standard = source.paragraphs[1].text
    source.paragraphs[1].text = 'Evaluate durability.'
    request = _history(client, state, source)
    plan = ok(client.post(INFO+'/preview', json=request))
    key = next(item['id'] for item in plan['changes'] if item['proposed'] == 'Evaluate durability.')
    ok(_apply(client, request, plan, [key]))
    state = sync(client)
    assert state['live']['status'] == 'preparing' and not list(folder.iterdir())
    request = _request(state)
    plan = ok(client.post(INFO+'/preview', json=request))
    revert = next(item for item in plan['changes'] if item['current'] == 'Evaluate durability.')
    assert revert['proposed'] == standard
    state = ok(_apply(client, request, plan, [revert['id']]))
    assert not list(folder.iterdir())
    current = ok(action(client, state, 'create'))
    assert Document(folder / current['live']['file_name']).paragraphs[1].text == standard


def test_import_method_keeps_unselected_condition_and_requirement(lab):
    client = lab['client']
    folder, _ = empty(lab)
    state = create(client)
    path = folder / state['live']['file_name']
    source = Document(path)
    methods = next(t for t in source.tables if len(t.columns) == 4 and t.cell(0, 1).text.lower() == 'test method')
    old = [c.text for c in methods.rows[1].cells]
    methods.cell(1, 1).text = 'Reviewed historical method'
    methods.cell(1, 2).text = 'Other conditions'
    methods.cell(1, 3).text = 'Other requirements'
    request = _history(client, state, source)
    plan = ok(client.post(INFO+'/preview', json=request))
    choices = {item['proposed']: item['id'] for item in plan['changes']}
    assert {'Other conditions', 'Other requirements'} <= choices.keys()
    ok(_apply(client, request, plan, [choices['Reviewed historical method']]))
    current = next(t for t in Document(path).tables if len(t.columns) == 4 and t.cell(0, 1).text.lower() == 'test method')
    assert [c.text for c in current.rows[1].cells] == [old[0], 'Reviewed historical method', *old[2:]]


def test_import_omits_result_claims_and_refuses_ambiguous_chapter_boundaries(lab):
    client = lab['client']
    folder, _ = empty(lab)
    state = create(client)
    path = folder / state['live']['file_name']
    source = Document(path)
    methods = next(t for t in source.tables if len(t.columns) == 4 and t.cell(0, 1).text.lower() == 'test method')
    methods.cell(1, 1).text = 'Approved by the previous requestor'
    methods.cell(1, 2).text = 'Samples passed on 10/Dec/2020.'
    methods.cell(1, 3).text = 'Force ≤ 25 N'
    request = _history(client, state, source)
    plan = ok(client.post(INFO+'/preview', json=request))
    values = [item['proposed'] for item in plan['changes']]
    assert 'Force ≤ 25 N' in values
    assert 'Samples passed on 10/Dec/2020.' not in values
    assert 'Approved by the previous requestor' not in values
    source.add_paragraph('5. TEST METHODS/REQUIREMENTS')
    request = _history(client, sync(client), source)
    response = client.post(INFO+'/preview', json=request)
    assert response.status_code == 422 and 'Chapter 5' in response.text


def test_rebuild_from_similar_during_preparation_preserves_previous_content(lab):
    client = lab['client']
    folder, _ = empty(lab)
    state = begin(client)
    current = state['outputs'][-1]
    before = client.get(current['download_url']).content
    old = Document(BytesIO(before))
    old.paragraphs[1].text = 'Reusable wording.'
    old.paragraphs[3].text = 'Previous result passed.'
    old.add_paragraph('Do not carry this historical appendix over')
    request = {**_history(client, state, old), 'mode': 'similar'}
    plan = ok(client.post(INFO+'/preview', json=request))
    choices = [item['id'] for item in plan['changes'] if item['default'] or item['id'] == 'reuse.purpose']
    assert _apply(client, request, plan, choices).status_code == 409
    state = ok(_apply(client, request, plan, choices, confirm_replace=True))
    assert state['live']['status'] == 'preparing' and not list(folder.iterdir())
    assert client.get(current['download_url']).content == before
    state = ok(action(client, state, 'create'))
    result = Document(folder / state['live']['file_name'])._element.xml
    assert 'Reusable wording.' in result
    assert 'Previous result passed.' not in result and 'Do not carry this historical appendix' not in result
