"""End-to-end LLCR retest checks across point layouts and saved mappings."""
import pytest

from tests.integration.test_unified_llcr_retest import (
    IMPORT, MATRIX, MeasurementStore, _book, _confirm, _edit, _pending, _signed, _two_point_book,
    choice, command, electrical, evidence, finish, key, lab, manage, ok, readings_upload, recovered, review,
)


def _points(lab):
    return _edit(_two_point_book(lab), D10=.083, E10=.084, F10=.085, D11=.079, E11=.080, F11=.081,
                 D12=.114, E12=.115, F12=.116)


_FIRST = dict(D10=.084, E10=.085, F10=.083)
_SECOND = dict(D11=.081, E11=.079, F11=.080)


@pytest.mark.parametrize('changes', [
    _FIRST, _SECOND, {**_FIRST, **_SECOND}, dict(**_FIRST, D9='2#', E9='3#', F9='1#'),
    dict(**_FIRST, C10=2, C11=1), dict(**_FIRST, B2=.011, D12=.117, A50='Checked'),
    dict(D10=.084, E10=.079, F10=.080, D11=.081, E11=.085, F11=.083),
], ids=['first', 'second', 'opposite', 'labels', 'renumber', 'correction-and-final', 'mixed-points'])
def test_permuting_old_points_cannot_renew_the_initial_or_delta(lab, electrical, changes):
    book = _points(lab)
    _signed(electrical, book)
    finish(electrical, '2')
    _pending(electrical, lab, _edit(book, **changes))


def test_repeated_readings_keep_their_multiplicity(lab, electrical):
    book = _edit(_points(lab), D11=.083, E11=.084, F11=.085)
    _signed(electrical, book)
    finish(electrical, '2')
    _pending(electrical, lab, _edit(book, **_FIRST))
    # The second point now belongs to a new measurement for each specimen.
    readings_upload(electrical, ('readings.xlsx', _edit(book, D11=.084, E11=.086, F11=.084)))
    assert _confirm(electrical, '6') == 0
    assert [_confirm(electrical, t) for t in ('2', '6')] == [1, 1]


def _upload(client, book):
    return readings_upload(client, ('readings.xlsx', book))


def _save(client, *, token='2', verify=False, preview_only=False):
    view = review(client)
    row = next(r for r in view['rows'] if r['step_token'] == token)
    edit = choice(row, verify_scope=verify, reason='Reviewed mapping before confirmation')
    preview = ok(client.post(IMPORT + '/preview', json=command(view, [edit])))
    if not preview_only:
        assert ok(client.post(IMPORT + '/review', json=command(preview, [edit])))['saved'] == 1


def _assigned(lab, client, monkeypatch, **options):
    book = _book(lab, monkeypatch)
    _signed(client, book)
    other = _edit(book, D10=.089, E10=.090, F10=.091)
    _upload(client, other)
    _save(client, **options)
    return other


@pytest.mark.parametrize('signed,fresh', [(True, False), (False, False), (True, True)])
def test_splicing_values_from_different_histories(lab, electrical, signed, fresh):
    book = _points(lab)
    _signed(electrical, book)
    if signed:
        finish(electrical, '2')
    _upload(electrical, _edit(book, D10=.088, E10=.089, F10=.090, D11=.093, E11=.094, F11=.095))
    if signed:
        assert [_confirm(electrical, t) for t in ('2', '6')] == [1, 1]
    else:
        _save(electrical)
    finish(electrical, '2')
    manage(electrical, 'request', ['2'], reason='Additional test')
    manage(electrical, 'cancel', ['2'], reason='No additional test required')
    _upload(electrical, _edit(book, D10=.084, E10=.085, F10=.088, D11=.094, E11=.095,
                              F11=.098 if fresh else .079))
    assert [_confirm(electrical, t) for t in ('2', '6')] == ([1, 1] if fresh else [0, 0])


@pytest.mark.parametrize('variant', ['same-source', 'new-file', 'old-event'])
def test_assigned_before_request_is_retired_without_a_signature(lab, electrical, monkeypatch, variant):
    other = _assigned(lab, electrical, monkeypatch, verify=variant == 'new-file')
    with monkeypatch.context() as previous:
        if variant == 'old-event':
            _previous_capture(previous)
        finish(electrical, '2')
    if variant == 'new-file':
        _upload(electrical, _edit(other, D10='0.0890'))
    assert [_confirm(electrical, t) for t in ('2', '6')] == [0, 0]
    assert [m['status'] for m in recovered(electrical)['measurements']] == ['review', 'review']
    current = evidence(lab)
    for token in ('2', '6'):
        row = current[key(token)]
        assert row['review_required'] and row['effective_tested']
        assert not row['verified_pass'] and not row['verified_fail']
    with lab['factory']() as db:
        history = MeasurementStore(db).reviews('P1', MATRIX)
    assert sum(r['status'] == 'confirmed' for c in history for r in c['rows']) == 2
    assert history[1]['rows'][0]['status'] == 'review'
    _upload(electrical, _edit(other, D10=.094, E10=.095, F10=.096))
    assert [_confirm(electrical, t) for t in ('2', '6')] == [1, 1]


def _previous_capture(patch):
    from backend.application.report_authoring import retest_evidence
    original = retest_evidence.capture

    def before(*args):
        basis = original(*args[:4])
        for row in basis['rows']:
            row['fingerprints'] = [f for f in row['fingerprints'] if not f.startswith('llcr:point')]
        return basis

    patch.setattr(retest_evidence, 'capture', before)


@pytest.mark.parametrize('when', ['upload', 'preview', 'after-request', 'after-complete', 'cancelled'])
def test_only_a_saved_pre_request_assignment_counts(lab, electrical, monkeypatch, when):
    book = _book(lab, monkeypatch)
    _signed(electrical, book)
    if when in ('after-request', 'after-complete'):
        manage(electrical, 'request', ['2'], reason='Repeat on the new specimens')
    if when == 'after-complete':
        manage(electrical, 'complete', ['2'])
    _upload(electrical, _edit(book, D10=.084, E10=.083, F10=.090))
    if when != 'upload':
        _save(electrical, preview_only=when == 'preview')
    if when in ('upload', 'preview', 'cancelled'):
        manage(electrical, 'request', ['2'], reason='Repeat on the new specimens')
    if when != 'after-complete':
        if when == 'cancelled':
            manage(electrical, 'cancel', ['2'], reason='No retest required')
        else:
            manage(electrical, 'complete', ['2'])
    assert [_confirm(electrical, t) for t in ('2', '6')] == [1, 1]
