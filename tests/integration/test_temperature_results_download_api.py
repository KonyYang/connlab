from datetime import datetime
import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import load_workbook
import pytest

from backend.api import routes_tools_temperature as routes
from backend.infrastructure.files import temperature_results_download as downloads
from tests.unit.test_report_tools_package import temperature_input


ORIGIN = 'http://localhost:5173'
HEADERS = {'Origin': ORIGIN, 'X-ConnLab-Local-Temperature-Save': '1'}
ENDPOINT = '/api/tools/temperature-rise/save-results'


class FixedTime(datetime):
    @classmethod
    def now(cls):
        return datetime(2026, 12, 22, 14, 30, 0)


@pytest.fixture
def local_downloads(tmp_path, monkeypatch):
    folder = tmp_path / 'Downloads'
    folder.mkdir()
    monkeypatch.setattr(downloads, 'user_downloads_directory', lambda: folder)
    monkeypatch.setattr(routes, 'datetime', FixedTime)
    app = FastAPI()
    app.include_router(routes.router)
    with TestClient(app, base_url=ORIGIN, client=('127.0.0.1', 53000)) as client:
        yield client, folder


def save(client, ltr, headers=HEADERS):
    original, settings = temperature_input()
    settings['source_sheet'] = settings.pop('table')['sheet_name']
    settings['report_metadata']['ltr_number'] = ltr
    return client.post(ENDPOINT, headers=headers, files={'file': ('scanner.csv', original)},
                       data={'request': json.dumps(settings)})


def test_download_results_writes_three_files_and_preserves_previous_folder(local_downloads):
    client, downloads_folder = local_downloads
    saved = save(client, 'DL-2026-05-001')
    assert saved.status_code == 201, saved.text
    name = 'DL-2026-05-001 T-rise 2026-12-22_14-30-00'
    folder = downloads_folder / name
    assert saved.json() == {'folder_name': name, 'folder_path': str(folder)}

    workbook_name = 'DL-2026-05-001 T-rise.xlsx'
    assert {item.name for item in folder.iterdir()} == {'scanner.csv', workbook_name, 'manifest.json'}
    assert (folder / 'scanner.csv').read_bytes() == temperature_input()[0]
    manifest = json.loads((folder / 'manifest.json').read_bytes())
    assert manifest['project_hint'] == 'DL-2026-05-001'
    assert manifest['sources'][0]['entry'] == 'scanner.csv'
    assert manifest['summary']['entry'] == workbook_name
    assert manifest['review']['selection']['temperature_columns'] == [3, 4]
    assert manifest['review']['maximum_coefficients']['a'] == 0.0005
    workbook = load_workbook(folder / workbook_name, read_only=True)
    try:
        assert {'Initial Data', 'T-riseChart'} <= set(workbook.sheetnames)
    finally:
        workbook.close()

    (folder / 'notes.txt').write_text('user notes', encoding='utf-8')
    repeated = save(client, 'DL-2026-05-001')
    assert repeated.status_code == 201, repeated.text
    assert repeated.json()['folder_name'] == name + ' (2)'
    assert (folder / 'notes.txt').read_text(encoding='utf-8') == 'user notes'
    assert {item.name for item in downloads_folder.iterdir()} == {name, name + ' (2)'}


@pytest.mark.parametrize(('ltr', 'folder_prefix'), [('', 'T-rise'), ('DL/42:Bench', 'DL_42_Bench T-rise')])
def test_download_results_normalizes_optional_ltr_for_windows(local_downloads, ltr, folder_prefix):
    client, downloads_folder = local_downloads
    response = save(client, ltr)
    assert response.status_code == 201, response.text
    saved = Path(response.json()['folder_path'])
    assert saved.parent == downloads_folder
    assert saved.name == f'{folder_prefix} 2026-12-22_14-30-00'
    assert (saved / f'{folder_prefix}.xlsx').is_file()


@pytest.mark.parametrize('headers', [{'Origin': ORIGIN}, {**HEADERS, 'Origin': 'http://elsewhere.test'}])
def test_untrusted_requests_do_not_publish_a_folder(local_downloads, headers):
    client, downloads_folder = local_downloads
    response = save(client, '', headers=headers)
    assert response.status_code == 403
    assert list(downloads_folder.iterdir()) == []


def test_write_failure_leaves_no_partial_folder(local_downloads, monkeypatch):
    client, downloads_folder = local_downloads
    open_path = Path.open

    def fail_settings_write(path, mode='r', *args, **kwargs):
        if path.name == 'manifest.json' and mode == 'xb':
            raise PermissionError('test failure writing manifest')
        return open_path(path, mode, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, 'open', fail_settings_write)
        response = save(client, '')
    assert response.status_code == 422
    assert 'Downloads' in response.json()['detail']
    assert list(downloads_folder.iterdir()) == []
    assert save(client, '').status_code == 201
