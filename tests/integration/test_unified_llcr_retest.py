"""Exercise the same LLCR retest boundary through the worksheet import and its read models."""
from io import BytesIO

import pytest
from openpyxl import load_workbook

from backend.infrastructure.storage.repositories.measurement_import import MeasurementStore
from tests.integration.test_llcr_retest import (
    IMPORT, TESTED, _book, _edit, _electrical, _import, _legacy_capture, _pack,
    electrical, evidence, finish, group_command, key, lab, manage, ok, prepare,
)
from tests.integration.test_measurement_resistance import (
    MATRIX, ConfirmedMatrixVersionModel, MatrixPointCategory, MatrixPointProfile, _bytes, _plan,
    point_profile_to_json, recovered,
)
from tests.integration.test_retest_evidence import choice, command, readings, readings_upload, review


def _signed(client, book):
    _, sign = prepare(client, book)
    assert ok(client.post(IMPORT + '/confirm', json=sign))['saved'] == 2
    ok(client.post(TESTED, json=group_command(client, 0)))


def _confirm(client, token):
    view = review(client)
    row = next(r for r in view['rows'] if r['step_token'] == token)
    edit = choice(row, verify_scope=True, reason='Checked retest samples in the report')
    preview = ok(client.post(IMPORT + '/preview', json=command(view, [edit])))
    result = ok(client.post(IMPORT + '/confirm', json=command(preview, [edit], [row['id']])))
    return result['saved']


def _pending(client, lab, content):
    readings_upload(client, ('readings.xlsx', content))
    assert [_confirm(client, token) for token in ('2', '6')] == [0, 0]
    assert [m['status'] for m in recovered(client)['measurements']] == ['review', 'review']
    states = evidence(lab)
    for token in ('2', '6'):
        row = states[key(token)]
        assert row['retest_review'] and row['review_required'] and row['effective_tested']
        assert not row['verified_fail'] and not row['verified_pass']


@pytest.mark.parametrize('cells', [
    dict(D10='0.0850'), dict(B2=.011), dict(D10=.09), dict(D11=.122, E11=.124, F11=.125),
    dict(A1='unit:Ω', A9='unit:Ω', D10=.000085, E10=.000085, F10=.000085,
         D11=.000115, E11=.000115, F11=.000115, B2=.00001, B3=.00001, B4=.00001),
], ids=['trailing-zero', 'bulk', 'one-sample', 'final-only', 'units'])
def test_unified_rejects_old_samples_and_their_dependent_delta(lab, electrical, monkeypatch, cells):
    book = _book(lab, monkeypatch)
    _signed(electrical, book)
    finish(electrical, '2')
    _pending(electrical, lab, _edit(book, **cells))
    with lab['factory']() as db:
        history = MeasurementStore(db).reviews('P1', 'cmv-1')
        assert sum(r['status'] == 'confirmed' for c in history for r in c['rows']) == 2


@pytest.mark.parametrize('channel', ['unified', 'dataset', 'electrical'])
def test_old_completion_still_guards_unified_import(lab, electrical, monkeypatch, channel):
    book = _book(lab, monkeypatch)
    if channel == 'unified':
        _signed(electrical, book)
    else:
        if channel == 'dataset':
            _import(electrical, book)
        else:
            ok(_electrical(lab, book))
        ok(electrical.post(TESTED, json=group_command(electrical, 0)))
    with monkeypatch.context() as old:
        _legacy_capture(old)
        finish(electrical, '2')
    readings_upload(electrical, ('readings.xlsx', _edit(book, D10='0.0850')))
    row = next(r for r in review(electrical)['rows'] if r['step_token'] == '2')
    assert any('retest' in issue.lower() for issue in row['issues'])
    assert _confirm(electrical, '2') == 0


@pytest.mark.parametrize('legacy', [False, True])
def test_relabelling_distinct_samples_does_not_establish_a_retest(lab, electrical, monkeypatch, legacy):
    _plan(lab, delta=True)
    book = readings(delta=True)
    _signed(electrical, book)
    with monkeypatch.context() as old:
        if legacy:
            _legacy_capture(old)
        finish(electrical, '2')
    _pending(electrical, lab, _edit(book, D9='2#', E9='3#', F9='1#'))
    _pending(electrical, lab, _edit(book, D9='2#', E9='3#', F9='1#', F10=.089))
    _pending(electrical, lab, readings(delta=True, initial=.081))
    # A new sample can legitimately equal a different sample's previous R.
    fresh = _edit(book, D10=.0794, E10=.0746, F10=.089)
    readings_upload(electrical, ('readings.xlsx', fresh))
    assert [_confirm(electrical, t) for t in ('2', '6')] == [1, 1]


def test_direct_delta_retest_needs_new_final_inputs_only(lab, electrical, monkeypatch):
    book = _book(lab, monkeypatch)
    _signed(electrical, book)
    finish(electrical, '6')
    readings_upload(electrical, ('readings.xlsx', _edit(book, D11='0.1150')))
    assert _confirm(electrical, '6') == 0
    assert evidence(lab)[key('2')]['verified_pass']
    readings_upload(electrical, ('readings.xlsx', _edit(book, D11=.121, E11=.122, F11=.123)))
    assert _confirm(electrical, '6') == 1
    assert all(evidence(lab)[key(token)]['verified_pass'] for token in ('2', '6'))


def _two_point_book(lab):
    _plan(lab, delta=True)
    with lab['factory']() as db:
        db.get(ConfirmedMatrixVersionModel, MATRIX).point_profile_json = point_profile_to_json(
            MatrixPointProfile(categories=(MatrixPointCategory('P', '1-2'),), delta_r_enabled=True))
        db.commit()
    book = load_workbook(BytesIO(readings(delta=True)))
    sheet = book['P']
    sheet.insert_rows(11)
    for col in range(4, 7):
        sheet.cell(11, col).value = .08
        sheet.cell(13, col).value = .11
    sheet['C11'] = sheet['C13'] = 2
    return _bytes(book)


def test_changing_only_point_numbers_cannot_renew_measurements(lab, electrical):
    before = _two_point_book(lab)
    _signed(electrical, before)
    finish(electrical, '2')
    _pending(electrical, lab, _edit(before, C10=2, C11=1))


def test_each_sample_can_retain_one_point_and_the_same_calculated_delta(lab, electrical):
    before = _two_point_book(lab)
    _signed(electrical, before)
    finish(electrical, '2')
    after = _edit(before, D11=.09, E11=.09, F11=.09, D13=.12, E13=.12, F13=.12)
    readings_upload(electrical, ('readings.xlsx', after))
    assert [_confirm(electrical, t) for t in ('2', '6')] == [1, 1]
    assert [m['status'] for m in recovered(electrical)['measurements']] == ['confirmed', 'confirmed']


def test_unified_history_persists_across_cancellation_and_delayed_preview(lab, electrical, monkeypatch):
    book = _book(lab, monkeypatch)
    _signed(electrical, book)
    manage(electrical, 'request', ['2'], reason='Check again')
    manage(electrical, 'cancel', ['2'], reason='Original retained')
    assert evidence(lab)[key('2')]['verified_pass']
    for value in (.092, .096):
        finish(electrical, '2')
        fresh = _edit(book, D10=value, E10=value, F10=value)
        readings_upload(electrical, ('readings.xlsx', fresh))
        assert [_confirm(electrical, t) for t in ('2', '6')] == [1, 1]
    manage(electrical, 'request', ['2'], reason='Another round')
    preview, sign = prepare(electrical, _edit(book, D10=.099, E10=.099, F10=.099))
    assert preview['rows'][0]['retest']
    manage(electrical, 'complete', ['2'])
    assert electrical.post(IMPORT + '/confirm', json=sign).status_code == 409
    manage(electrical, 'request', ['2'], reason='Check again')
    manage(electrical, 'cancel', ['2'], reason='No more samples')
    _pending(electrical, lab, _edit(book, E10=.092, F10=.096))
    _pending(electrical, lab, _pack(book, title=True))


def test_reopen_confirmation_issued_before_sample_checks(lab, electrical, monkeypatch):
    from backend.application.report_authoring import retest_evidence

    book = _book(lab, monkeypatch)
    _signed(electrical, book)
    finish(electrical, '2')
    # Only the writer emulates the old release. Reopen through current public APIs.
    with monkeypatch.context() as previous:
        previous.setattr(retest_evidence, 'measurement_history', lambda *args: {})
        readings_upload(electrical, ('readings.xlsx', _edit(book, D10='0.0850')))
        assert [_confirm(electrical, t) for t in ('2', '6')] == [1, 1]
        assert evidence(lab)[key('6')]['verified_pass']
    with lab['factory']() as db:
        original = MeasurementStore(db).reviews('P1', MATRIX)
    assert all(row['status'] == 'review' for row in review(electrical)['rows'])
    assert [m['status'] for m in recovered(electrical)['measurements']] == ['review', 'review']
    current = evidence(lab)
    assert all(current[key(t)]['retest_review'] and not current[key(t)]['verified_pass'] for t in ('2', '6'))
    with lab['factory']() as db:
        assert MeasurementStore(db).reviews('P1', MATRIX) == original
