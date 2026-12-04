"""Selective imports edit the current Word only at explicitly reviewed destinations."""
from io import BytesIO

from docx import Document

from tests.integration.test_internal_report_generation_api import lab
from tests.integration.test_live_report import create, empty, ok, sync
from tests.integration.test_report_authoring_api import upload
from tests.integration.test_report_first_entry import action, begin
from tests.integration.test_report_project_information import INFO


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


def test_whole_rebuild_requires_current_version_and_explicit_confirmation(lab):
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
    result = ok(_apply(client, request, plan, choices, confirm_replace=True))
    assert 'Keep in history' not in Document(path)._element.xml
    assert client.get(result['outputs'][-2]['download_url']).content == before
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
