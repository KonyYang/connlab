"""Export can identify a rejected LLCR reuse without including workbook data."""
from io import BytesIO
import logging
from zipfile import ZipFile
import pytest

from tests.integration.test_llcr_retest import _book, _deny_adoption, _import, _pack, _retest, electrical, lab


@pytest.mark.parametrize('operation', ['llcr_dataset_adoption', 'llcr_measurement_confirmation'])
def test_rejected_llcr_adoption_in_export(lab, electrical, monkeypatch, tmp_path, caplog, operation):
    folder = tmp_path / 'logs'
    folder.mkdir()
    monkeypatch.setattr('backend.api.routes_diagnostics.log_destination', lambda: (folder, None))
    workbook = _book(lab, monkeypatch)
    _retest(electrical, workbook)
    dataset = _import(electrical, _pack(workbook), 'private-retest-llcr.xlsx')
    caplog.set_level(logging.INFO, logger='connlab.operations')
    if operation == 'llcr_dataset_adoption':
        _deny_adoption(electrical, dataset)
    else:
        from tests.integration.test_unified_llcr_retest import _confirm, readings_upload
        from tests.integration.test_llcr_retest import _edit
        readings_upload(electrical, ('private-retest-llcr.xlsx', _edit(workbook, D10='0.0850')))
        assert not any('UnverifiedRetestReadings' in r.getMessage() for r in caplog.records)
        assert _confirm(electrical, '2') == 0
    messages = [r.getMessage() for r in caplog.records if r.name == 'connlab.operations']
    (folder / 'connlab.log').write_text('\n'.join(messages), encoding='utf-8')
    assert any('UnverifiedRetestReadings' in m for m in messages)
    response = electrical.get('/api/support/diagnostics')
    assert response.is_success, response.text
    with ZipFile(BytesIO(response.content)) as bundle:
        exported = bundle.read('logs/connlab.log').decode('utf-8')
    for key in (operation, 'check_retest_evidence', 'UnverifiedRetestReadings'):
        assert key in exported
    for private in ('private-retest-llcr', dataset['source_sha256'], 'raw_value', 'source_sheet'):
        assert private not in exported
