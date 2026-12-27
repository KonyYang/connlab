"""The legacy LLCR workbook remains inspectable after a retest, but cannot renew its own evidence."""
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from zipfile import ZIP_STORED, ZipFile

from openpyxl import load_workbook
import pytest

from backend.api import dependencies
from backend.application.report_authoring import retest_evidence
from backend.application.report_authoring.delivery_scope import STEP_KEYS, step_key
from backend.infrastructure.office.llcr_cr_specialized_record_workbook_gateway import LlcrCrSpecializedRecordWorkbookGateway
from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixGroupModel, ConfirmedMatrixRowModel, ConfirmedMatrixStepQuantityModel,
)
from backend.infrastructure.storage.repositories.result_dataset import ResultDatasetRepository
from backend.infrastructure.storage.repositories.results_worksheet import WorksheetRepository
from tests.integration.test_measurement_resistance import _bytes
from tests.integration.test_retest_evidence import (
    BASE, IMPORT, TESTED, _plan, electrical, evidence, finish, group_command, key, lab, manage, ok, prepare, upload,
)

WORKSPACE = '/api/projects/P1/report-workspace/'


def _book(lab, monkeypatch, *, delta=True, second_group=False):
    monkeypatch.setattr(dependencies, 'get_settings', lambda: lab['settings'])
    monkeypatch.setenv('CONNLAB_LIBRARY_ROOT', str(lab['root']))
    _plan(lab, delta=delta)
    with lab['factory']() as db:
        group = db.get(ConfirmedMatrixGroupModel, key()[0])
        row = db.get(ConfirmedMatrixRowModel, key()[1])
        stages = [(group, row, '2'), (group, row, '6')]
        if second_group:
            other = db.get(ConfirmedMatrixGroupModel, key('2', 2)[0])
            step = db.get(ConfirmedMatrixRowModel, key('2', 2)[1])
            step.test_item, step.condition, step.requirement = row.test_item, row.condition, row.requirement
            stages.append((other, step, '2'))
        for group, row, token in stages:
            db.add(ConfirmedMatrixStepQuantityModel(
                confirmed_step_quantity_id=group.confirmed_group_id + '-points-' + token, confirmed_matrix_id='cmv-1',
                confirmed_group_id=group.confirmed_group_id, confirmed_row_id=row.confirmed_row_id,
                draft_group_id=group.draft_group_id, draft_row_id=row.draft_row_id,
                step_sequence=int(token), raw_token=token, test_points_per_sample='1',
                readings_per_point='1', source='confirmed', review_required=False,
                confirmed_at='2026-09-29T09:09:00Z'))
        db.commit()
        projection = dependencies.get_llcr_cr_record_workbook_preview_service(db).preview('P1', 'llcr')
    path = lab['root'] / 'record.xlsx'
    LlcrCrSpecializedRecordWorkbookGateway().write(output_path=path, projection=projection)
    book = load_workbook(path)
    for i in range(3):
        book['P'].cell(i + 2, 2).value = .01
        book['P'].cell(10, i + 4).value = .085
        book['P'].cell(11, i + 4).value = .115
    if second_group:
        book['P']['D12'] = .085
    return _bytes(book)


def _edit(content, **cells):
    book = load_workbook(BytesIO(content))
    for cell, value in cells.items():
        book['P'][cell] = value
    return _bytes(book)


def _pack(content, *, title=False):
    result = BytesIO()
    with ZipFile(BytesIO(content)) as source, ZipFile(result, 'w', ZIP_STORED) as target:
        for name in source.namelist():
            data = source.read(name)
            if title and name == 'docProps/core.xml':
                data = data.replace(b'</cp:coreProperties>', b'<dc:title xmlns:dc="http://purl.org/dc/elements/1.1/">'
                                    b'QA</dc:title></cp:coreProperties>')
            target.writestr(name, data)
    with ZipFile(BytesIO(content)) as source, ZipFile(result) as changed:
        assert source.namelist() == changed.namelist()
        assert [n for n in source.namelist() if changed.read(n) != source.read(n)] == (
            ['docProps/core.xml'] if title else [])
    assert sha256(result.getvalue()).digest() != sha256(content).digest()
    return result.getvalue()


def _import(client, content, name='readings.xlsx'):
    view = ok(client.post(WORKSPACE + 'llcr/inspect', files={'file': (name, content)}))
    assert view['can_confirm'], view['diagnostics']
    decisions = [dict(result_id=row['result_id'], outcome='pass') for row in view['entries']]
    result = ok(client.post(WORKSPACE + 'llcr/confirm', json=dict(
        preview_id=view['preview_id'], confirmed_by='Engineer', decisions=decisions)))
    assert result['source_sha256'] == sha256(content).hexdigest()
    assert result['readings'] == view['readings']
    return result


def _check(lab, initial, final):
    status = evidence(lab)
    rows = {step_key(row): row for row in ok(lab['client'].get(BASE + '/coverage'))['rows']}
    for token, valid in (('2', initial), ('6', final)):
        step, row = status[key(token)], rows[key(token)]
        assert step['verified_pass'] is valid, step
        assert bool(step.get('retest_review')) is not valid
        assert row['status'] == ('ready' if valid else 'needs_review'), row
        assert len(row['usable_result_ids']) == int(valid)
        if not valid:
            assert not row['applied_result_ids'] and 'retest' in ' '.join(row['reasons']).lower()


def _deny_adoption(client, dataset):
    for route in ('current-report/llcr/preview', 'llcr-drafts'):
        response = client.post(WORKSPACE + route, json={'dataset_id': dataset['dataset_id']})
        assert response.status_code == 409 and 'retest' in response.text.lower(), response.text


def _retest(client, book, token='2'):
    first = _import(client, book)
    ok(client.post(TESTED, json=group_command(client, 0)))
    finish(client, token)
    return first


@pytest.mark.parametrize('variant', ['rename', 'repack', 'title', 'notes', 'bulk', 'final'])
def test_reimport_does_not_verify_old_initial_or_its_delta(electrical, lab, monkeypatch, variant):
    book = _book(lab, monkeypatch)
    first = _retest(electrical, book)
    modified = {
        'rename': lambda: book,
        'repack': lambda: _pack(book),
        'title': lambda: _pack(book, title=True),
        'notes': lambda: _edit(book, A60='Reviewed by QA'),
        'bulk': lambda: _edit(book, B2=.013),
        'final': lambda: _edit(book, D11=.116, E11=.117, F11=.118),
    }[variant]()
    again = _import(electrical, modified, 'renamed.xlsx')
    assert again['revision'] > first['revision']
    if variant not in ('bulk', 'final'):
        assert first['entries'] == again['entries'] and first['readings'] == again['readings']
    _check(lab, False, False)
    _deny_adoption(electrical, again)


def test_initial_retest_keeps_independent_absolute_final(electrical, lab, monkeypatch):
    book = _book(lab, monkeypatch, delta=False)
    _retest(electrical, book)
    _check(lab, False, True)
    _import(electrical, _edit(book, D11=.12))
    _check(lab, False, True)


def test_direct_delta_and_initial_retests_have_independent_history(electrical, lab, monkeypatch):
    book = _book(lab, monkeypatch)
    first = _retest(electrical, book, '6')
    fresh = _edit(book, D10=.086, E10=.087, F10=.088)
    _import(electrical, fresh)
    _check(lab, True, False)
    finish(electrical, '2')
    _import(electrical, _edit(book, D10=.09, E10=.09, F10=.09))
    _check(lab, True, False)
    # Both inputs changed. The same calculated ΔR is still legitimate.
    changed = _edit(book, D10=.09, E10=.09, F10=.09, D11=.12, E11=.12, F11=.12)
    new = _import(electrical, changed)
    assert Decimal(new['entries'][1]['summary_max']) == Decimal(first['entries'][1]['summary_max'])
    _check(lab, True, True)
    finish(electrical, '2')
    manage(electrical, 'request', ['2'], reason='Check again')
    manage(electrical, 'cancel', ['2'], reason='Not required')
    again = _import(electrical, _pack(book))
    _check(lab, False, False)
    _deny_adoption(electrical, first)
    _deny_adoption(electrical, again)


def _legacy_capture(monkeypatch):
    capture = retest_evidence.capture

    def previous_capture(*args):
        basis = capture(*args)
        for row in basis['rows']:
            row['fingerprints'] = [f for f in row['fingerprints'] if not f.startswith('llcr:')]
        return basis

    monkeypatch.setattr(retest_evidence, 'capture', previous_capture)


def test_old_event_rechecks_newer_imports_without_rewriting_history(electrical, lab, monkeypatch):
    book = _book(lab, monkeypatch)
    with monkeypatch.context() as patch:
        _legacy_capture(patch)
        _retest(electrical, book)
    with lab['factory']() as db:
        recorded = WorksheetRepository(db).management_events('P1')
    old = _import(electrical, _pack(book))
    _check(lab, False, False)
    _deny_adoption(electrical, old)
    _import(electrical, _edit(book, D10=.09, E10=.09, F10=.09))
    _check(lab, True, True)
    with lab['factory']() as db:
        assert WorksheetRepository(db).management_events('P1') == recorded
        assert [d.revision for d in ResultDatasetRepository(db).list_datasets('P1')] == [1, 2, 3]


def _electrical(lab, book, *, revision=0, selected=('2', '6')):
    client = lab['client']
    state = ok(upload(lab, role='evidence', name='record.xlsx', content=book, revision=revision))
    params = dict(expected_revision=state['revision'], source_id=state['sources'][-1]['source_id'])
    route = BASE + '/electrical-workbook'
    preview = ok(client.post(route + '/preview', json=params))
    blocks = [dict(block_id=b['block_id'], **dict(zip(STEP_KEYS, key(b['target']['step_token']))),
                   outcome='pass', acceptance_reason='Reviewed against requirement')
              for b in preview['blocks'] if b['target']['step_token'] in selected]
    return client.post(route + '/confirm', json=dict(**params, blocks=blocks, confirmed_by='Engineer',
                                                    preview_sha256=preview['preview_sha256']))


def test_retest_cannot_be_bypassed_by_block_or_cell_selection(electrical, lab, monkeypatch):
    book = _book(lab, monkeypatch)
    _retest(electrical, book)
    for revision, token in enumerate(('2', '6')):
        data = _pack(book) if token == '2' else _edit(book, D11=.118, E11=.118, F11=.118)
        denied = _electrical(lab, data, revision=revision, selected=(token,))
        assert denied.status_code == 409 and 'retest' in denied.text.lower(), denied.text
    state = ok(electrical.get(BASE))
    assert not state['results']
    src = ok(upload(lab, role='cr', name='manual.xlsx', content=_pack(book), revision=state['revision']))
    records = [dict(stage='Initial', quantity='absolute', unit='mΩ',
                    cells={'value': c + '10', 'sample': c + '9', 'pair': 'C10'}) for c in 'DEF']
    request = dict(expected_revision=src['revision'], source_id=src['sources'][-1]['source_id'],
                   kind='resistance_stages', sheet_name='P', **dict(zip(STEP_KEYS, key('2'))),
                   outcome='pass', acceptance_reason='Checked', semantic_selection=dict(
                       type='resistance_stages', selection_confirmed=True, records=records))
    for unit in ('mΩ', 'Ω'):
        for record in records:
            record['unit'] = unit
        denied = electrical.post(BASE + '/results/preview', json=request)
        assert denied.status_code == 409 and 'retest' in denied.text.lower(), denied.text
    _check(lab, False, False)
    fresh = _edit(book, D10=.09, E10=.09, F10=.09)
    assert len(ok(_electrical(lab, fresh, revision=src['revision']))['results']) == 2


@pytest.mark.parametrize('channel', ['electrical', 'unified'])
@pytest.mark.parametrize('legacy', [True, False])
def test_legacy_confirmation_cannot_reuse_other_channel_readings(electrical, lab, monkeypatch, channel, legacy):
    book = _book(lab, monkeypatch)
    if channel == 'electrical':
        assert len(ok(_electrical(lab, book))['results']) == 2
    else:
        view, sign = prepare(electrical, book)
        result = ok(electrical.post(IMPORT + '/confirm', json=sign))
        assert result['saved'] == 2, view['rows']
    ok(electrical.post(TESTED, json=group_command(electrical, 0)))
    with monkeypatch.context() as patch:
        if legacy:
            _legacy_capture(patch)
        finish(electrical, '2')
    again = _import(electrical, _pack(book))
    _check(lab, False, False)
    _deny_adoption(electrical, again)
    fresh = _edit(book, D10=.09, E10=.09, F10=.09)
    _import(electrical, fresh)
    # The unified worksheet may itself still need reconciliation. The new
    # dataset can be selected independently of its older signed inputs.
    rows = ok(electrical.get(BASE + '/coverage'))['rows'][:2]
    assert all(len(row['usable_result_ids']) == 1 for row in rows)


def test_partial_sample_and_equivalent_text_are_not_new_evidence(electrical, lab, monkeypatch):
    book = _book(lab, monkeypatch)
    _retest(electrical, book)
    _import(electrical, _edit(book, D10='0.085000', E10=.091, F10=.092))
    _check(lab, False, False)


def test_old_readings_cannot_be_applied_to_word_or_delivery(electrical, lab, monkeypatch):
    book = _book(lab, monkeypatch)
    _retest(electrical, book)
    again = _import(electrical, _pack(book))
    source = ok(upload(lab))
    state = ok(electrical.post(BASE + '/base', json=dict(expected_revision=source['revision'],
                                                        source_id=source['sources'][0]['source_id'])))
    output = state['outputs'][-1]
    request = dict(expected_revision=state['revision'], expected_sha256=output['artifact']['sha256'],
                   dataset_revision_id=again['dataset_id'])
    denied = electrical.post(BASE + '/working-copy/llcr', json=request)
    assert denied.status_code == 409 and 'retest' in denied.text.lower(), denied.text
    assert ok(electrical.get(BASE))['outputs'] == state['outputs']
    delivery = ok(electrical.get(BASE + '/delivery'))
    assert not delivery['can_save']
    reasons = [i['message'] for i in delivery['issues'] if i['code'] == 'coverage_incomplete']
    for token in ('2', '6'):
        assert any('Group G1 / Step ' + token in r and 'retest' in r.lower() for r in reasons), reasons


def test_preexisting_repacked_block_does_not_keep_coverage(electrical, lab, monkeypatch):
    book = _book(lab, monkeypatch)
    _retest(electrical, book)
    # Simulate a result accepted by the older client. Preserve it and
    # check current applicability on a subsequent independent request.
    with monkeypatch.context() as previous:
        previous.setattr(retest_evidence, 'check_source', lambda *args, **kwargs: None)
        state = ok(_electrical(lab, _pack(book)))
    assert len(state['results']) == 2
    _check(lab, False, False)
    assert ok(electrical.get(BASE))['results'] == state['results']


def test_joint_retest_keeps_another_group_with_the_same_step_token(electrical, lab, monkeypatch):
    book = _book(lab, monkeypatch, second_group=True)
    _import(electrical, book)
    ok(electrical.post(TESTED, json=group_command(electrical, 0)))
    manage(electrical, 'request', ['2', '6'], reason='Check both stages')
    manage(electrical, 'complete', ['2', '6'])
    changed = _edit(book, D12=.092)
    _import(electrical, changed)
    _check(lab, False, False)
    assert evidence(lab)[key('2', 2)]['verified_pass']
    changed = _edit(changed, D10=.09, E10=.09, F10=.09)
    _import(electrical, changed)
    _check(lab, True, False)
    changed = _edit(changed, D11=.12, E11=.12, F11=.12)
    _import(electrical, changed)
    _check(lab, True, True)
