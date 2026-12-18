"""The pre-creation preview borrows the real initial document build, not its retention."""
from io import BytesIO
from zipfile import ZipFile

import pytest

from backend.api.dependencies import get_report_authoring_service
from backend.api.routes_report_authoring import get_working_report_preparation
from backend.domain.report_authoring import ReportAuthoringConflict
from tests.integration.test_report_first_entry import begin, empty, lab


def _word_parts(content):
    with ZipFile(BytesIO(content)) as doc:
        return {path: doc.read(path) for path in doc.namelist() if path.startswith('word/')}


def test_unstarted_preview_matches_first_entry_without_retaining_anything(lab):
    folder, _ = empty(lab)
    client = lab['client']
    with lab['factory']() as db:
        service = get_report_authoring_service(db, lab['settings'])
        preparation = get_working_report_preparation(service)
        before = service.repository.get('P1')
        files = set(lab['root'].rglob('*.docx'))
        content, identity = preparation.preview_initial('P1', 0)
        assert preparation.initial_identity('P1', 0) == identity
        assert service.repository.get('P1') == before
        assert set(lab['root'].rglob('*.docx')) == files and not list(folder.iterdir())
        assert not list((lab['settings'].data_dir / 'report_authoring_assets').rglob('*.*'))
        with pytest.raises(ReportAuthoringConflict):
            preparation.preview_initial('P1', 1)
    prepared = begin(client)
    actual = client.get(prepared['outputs'][-1]['download_url']).content
    assert _word_parts(content) == _word_parts(actual)
    with lab['factory']() as db:
        preparation = get_working_report_preparation(get_report_authoring_service(db, lab['settings']))
        with pytest.raises(ReportAuthoringConflict):
            preparation.preview_initial('P1', prepared['revision'])


def test_unstarted_preview_identity_tracks_template_and_project_info(lab):
    from docx import Document

    empty(lab)
    with lab['factory']() as db:
        preparation = get_working_report_preparation(get_report_authoring_service(db, lab['settings']))
        _, original = preparation.preview_initial('P1', 0)
        document = Document(lab['template'])
        document.add_paragraph('Updated template')
        document.save(lab['template'])
        updated = preparation.initial_identity('P1', 0)
        assert updated != original
        response = lab['client'].put('/api/projects/P1/report-workspace/purpose',
                                     json={'expected_revision': 0, 'text': 'New purpose'})
        assert response.is_success, response.text
        assert preparation.initial_identity('P1', 0) != updated
