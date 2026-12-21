from email import policy
from email.parser import BytesParser
from io import BytesIO
import json

from openpyxl import load_workbook

from tests.integration.test_report_authoring_api import BASE, lab
from tests.unit.test_report_tools_package import temperature_input


def test_temperature_results_folder_export_and_report_import(lab):
    client = lab['client']
    raw, request = temperature_input()
    request['report_metadata']['ltr_number'] = 'DL-2026-05-001'
    request['source_sheet'] = request.pop('table')['sheet_name']
    exported = client.post('/api/tools/temperature-rise/export-folder',
        files={'file': ('scanner.csv', raw)}, data={'request': json.dumps(request)})
    assert exported.status_code == 200, exported.text
    content_type = exported.headers['content-type']
    assert content_type.startswith('multipart/form-data; boundary=')
    mime = BytesParser(policy=policy.default).parsebytes(
        f'Content-Type: {content_type}\r\n\r\n'.encode('ascii') + exported.content)
    fields = {part.get_param('name', header='content-disposition'): part.get_payload(decode=True)
              for part in mime.iter_parts()}
    assert set(fields) == {'folder_name', 'manifest', 'source', 'summary'}
    assert fields['folder_name'] == b'scanner_ReportResults'
    assert fields['source'] == raw
    manifest = json.loads(fields['manifest'])
    assert manifest['review']['selection']['temperature_columns'] == [3, 4]
    assert manifest['review']['maximum_coefficients']['a'] == 0.0005
    workbook = load_workbook(BytesIO(fields['summary']), data_only=True)
    try:
        assert {'Initial Data', 'T-riseChart'} <= set(workbook.sheetnames)
    finally:
        workbook.close()

    folder_parts = {'manifest': ('manifest.json', fields['manifest']),
                    'source': (manifest['sources'][0]['entry'], fields['source']),
                    'summary': (manifest['summary']['entry'], fields['summary'])}
    endpoint = BASE + '/sources/temperature-results-folder'
    mismatch = client.post(endpoint, data={'expected_revision': 0}, files={
        **folder_parts, 'source': ('scanner.csv', raw.replace(b'44', b'45'))})
    assert mismatch.status_code == 422, mismatch.text
    assert client.get(BASE).json()['revision'] == 0
    assert client.get(BASE).json()['sources'] == []

    imported = client.post(endpoint, data={'expected_revision': 0}, files=folder_parts)
    assert imported.status_code == 200, imported.text
    state = imported.json()
    assert state['revision'] == 1
    assert len(state['sources']) == 1
    source = state['sources'][0]
    overview = client.get(f"{BASE}/sources/{source['source_id']}/package")
    assert overview.status_code == 200, overview.text
    assert overview.json()['entries'][0]['entry_id'] == 'temperature'
    assert overview.json()['sources'][0]['name'] == 'scanner.csv'

    step = state['context']['steps'][0]
    selection = {'expected_revision': 1, 'source_id': source['source_id'], 'kind': 'temperature',
        'package_entry_id': 'temperature', **{key: step[key] for key in ('group_id', 'row_id', 'step_token')}}
    preview = client.post(BASE + '/results/preview', json=selection)
    assert preview.status_code == 200, preview.text
    assert preview.json()['data']['analysis']['points'][-1]['maximum'] == 24
    confirmed = client.post(BASE + '/results/confirm',
        json={**selection, 'preview_sha256': preview.json()['preview_sha256']})
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()['results'][-1]['source_sha256'] == source['sha256']
    assert confirmed.json()['outputs'] == []
