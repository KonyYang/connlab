import json
from types import SimpleNamespace
from zipfile import ZipFile

from docx import Document
from fastapi import FastAPI
from fastapi.testclient import TestClient
from lxml import etree

from backend.api.dependencies import get_settings
from backend.api.routes_tools import router
from tests.unit.report_authoring.test_word_headers import part_bytes, sample


def test_standalone_header_copy_updates_word_number_and_preserves_source(tmp_path):
    app = FastAPI()
    app.include_router(router)
    cache = tmp_path / 'uploads'
    cache.mkdir()
    app.dependency_overrides[get_settings] = lambda: SimpleNamespace(data_dir=cache)
    client = TestClient(app)
    path = tmp_path / 'Earlier report.docx'
    sample(path)
    original = path.read_bytes()
    files = {'file': (path.name, original)}
    base = '/api/tools/report-header'
    result = client.post(f'{base}/inspect', files=files)
    assert result.status_code == 200, result.text
    view = result.json()
    fields = view['chapter']['blocks']
    number = next(field for field in fields if field['field_key'] == 'report_number')
    assert number['editable'] and number['text'] == 'DL-2026-07-115'
    assert not list(cache.iterdir())

    def save(changes, digest=view['source_sha256']):
        return client.post(f'{base}/copy', files=files, data={
            'source_sha256': digest, 'edits': json.dumps(changes),
        })

    edits = [{'id': number['id'], 'text': 'DL-2026-12-113A'}]
    assert save(edits, digest='0' * 64).status_code == 409
    continuation = next(field for field in fields if field.get('linked_field_id'))
    assert save([{'id': continuation['id'], 'text': 'Unsupported edit'}]).status_code == 422
    copy = save(edits)
    assert copy.status_code == 200, copy.text
    assert '_HeaderUpdated.docx' in copy.headers['content-disposition']
    assert path.read_bytes() == original and not list(cache.iterdir())
    updated = tmp_path / 'copy.docx'
    updated.write_bytes(copy.content)
    before, after = part_bytes(path), part_bytes(updated)
    assert before.keys() == after.keys()
    assert all(before[part] == after[part] for part in before if not part.startswith('word/header'))
    with ZipFile(updated) as package:
        continued = next(package.read(name) for name in package.namelist()
                         if name.startswith('word/header') and b' PAGE ' in package.read(name))
        text = etree.fromstring(continued).xpath('//*[local-name()="t"]/text()')
        assert 'Report No. DL-2026-12-113A' in ''.join(text)
        assert Document(updated).sections[0].first_page_header.tables[0].cell(1, 0).text == 'DL-2026-12-113A'
    assert Document(updated).paragraphs[-1].text == 'Keep DL-2026-07-115 in the history.'
    ambiguous = Document(path)
    ambiguous.sections[0].header.paragraphs[0].text = 'Report No. DL-2026-07-999'
    uncertain = tmp_path / 'Unmatched continuation.docx'
    ambiguous.save(uncertain)
    review = client.post(f'{base}/inspect', files={'file': (uncertain.name, uncertain.read_bytes())})
    assert review.status_code == 200
    assert not next(field for field in review.json()['chapter']['blocks'] if field['field_key'] == 'report_number')['editable']
    malformed = client.post(f'{base}/inspect', files={'file': ('broken.docx', b'not Word')})
    assert malformed.status_code == 422 and not list(cache.iterdir())
