"""Business-level checks for the exact internal/customer copies at release review."""
from docx import Document
import pytest

from tests.integration.test_live_report import BASE, LIVE, lab, ok
from tests.integration.test_report_revision import _project_revision, _selection


def review(lab):
    return ok(lab['client'].get(BASE + '/delivery'))['consistency']['items']


def test_unissued_row_blocks_final_without_preventing_explicit_preparation(lab):
    path, _, state = _project_revision(lab, description='Initial draft - not released', revision_date='')
    before = path.read_bytes()
    assert any(i['chapter'] == 8 and i['blocking'] for i in review(lab))
    assert path.read_bytes() == before
    prepared = ok(lab['client'].post(LIVE + '/revision/initial', json={
        **_selection(state), 'description': 'Original Release', 'revision_date': '2025-08-31'}))
    assert not prepared.get('delivery')
    assert not any(i['chapter'] == 8 and i['blocking'] for i in review(lab))
    assert Document(path).tables[0].cell(1, 2).text == 'Original Release'


@pytest.mark.parametrize('description,revision_date', [
    ('Original Release', '30/Aug/2025'), ('Original Release', '31/Feb/2025'),
    ('Original Release Interim', '31/Aug/2025'), ('Initial draft — not released', '31/Aug/2025'),
])
def test_review_keeps_conflicting_or_interim_records_out_of_final(lab, description, revision_date):
    path, _, _ = _project_revision(lab, description=description, revision_date=revision_date)
    before = path.read_bytes()
    assert any(i['chapter'] == 8 and i['blocking'] for i in review(lab))
    assert path.read_bytes() == before


def test_report_number_revision_in_continuation_must_match(lab):
    path, _, _ = _project_revision(lab)
    document = Document(path)
    document.sections[0].header.paragraphs[0].text = 'Report No. DL-2026-05-001 Rev. B'
    document.save(path)
    from tests.integration.test_live_report import sync
    sync(lab['client'])
    assert any(i['chapter'] == 0 and i['blocking'] for i in review(lab))
