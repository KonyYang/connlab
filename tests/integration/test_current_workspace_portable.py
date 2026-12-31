"""Travel with one editable workspace and keep hand-written chapter content."""
from dataclasses import replace
import json
from pathlib import Path
from shutil import copyfile

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.api.dependencies import get_session, get_settings
from backend.api.main import app
from backend.domain import ExternalResource, ExternalResourceType, ExternalResourceValidationStatus
from backend.infrastructure.project_library.files import PORTABLE_FILE
from backend.infrastructure.storage.models import ProjectModel
from backend.infrastructure.storage.models_report_authoring import ReportAuthoringRevisionModel
from backend.infrastructure.storage.repositories import ExternalResourceRepository
from tests.fixtures.project_library.full_graph import LTR, _seed_workspace
from tests.integration.test_current_matrix_workspace import (
    chapter, chapter_edit, edit_method, editor, enter, ok, workspace,
)
from tests.integration.test_project_library_portability import app_at, confirm
from tests.integration.test_project_library_step_execution import LIBRARY, _prepare


def _check_packet(folder, purpose, method):
    packet = json.loads((folder / PORTABLE_FILE).read_text(encoding='utf-8'))['body']['rows']
    project, = packet['projects']
    assert project['project_no'] == LTR
    record, = packet['report_authoring_revisions']
    saved = json.loads(record['payload_json'])
    assert saved['live']['current_workspace'] and not saved['live'].get('history')
    assert len(saved['outputs']) == 1
    assert purpose in str(saved['live']) and method in str(saved['live'])


def _check_editor(client, purpose, method):
    state = enter(client)
    assert state['live']['current_workspace'] and not state['live'].get('versions')
    assert purpose in str(chapter(client, state, 1)[1]['blocks'])
    table = next(b for b in chapter(client, state, 5)[1]['blocks'] if b['kind'] == 'table')
    assert table['rows'][1][:2] == ['Visual Examination', method]
    return state


def test_current_workspace_prepare_restore_edit_and_prepare_again(workspace, tmp_path):
    client = workspace['client']
    source = workspace['folder'].parent
    settings = replace(workspace['settings'], library_root=tmp_path)
    app.dependency_overrides[get_settings] = lambda: settings
    # Intake recognizes the LTR-prefixed business folder inside the registered project root.
    source_book = source / 'Source Book'
    business = source / f'{LTR} Latest Connector Qualification Testing'
    source_book.mkdir()
    business.mkdir()
    _seed_workspace(workspace, source, business, source_book)
    ok(chapter_edit(client, enter(client), 'Original purpose'))
    edit_method(client, enter(client), value='Hand-written method')
    _check_editor(client, 'Original purpose', 'Hand-written method')
    plan = ok(client.post(LIBRARY + '/intake-plan', json={'sources': [str(source)]}))
    batch = ok(client.post(LIBRARY + '/batches', json={
        'plan_id': plan['plan_id'], 'fingerprint': plan['fingerprint'], 'selected': [str(source)]}))
    assert batch['counts']['added'] == 1, str(batch)
    _prepare(client, batch['items'][0]['member_id'], expected_records=0)
    _check_packet(source, 'Original purpose', 'Hand-written method')

    other, destination, engine = app_at(tmp_path / 'B')
    try:
        review = ok(other.post(LIBRARY + '/restore-plan', json={'folder': str(source)}))
        assert review['status'] == 'ready', review
        member = confirm(other, LIBRARY + '/restore', review)['member']
        assert member['snapshot_status'] == 'current' and member['can_continue']
        folder = Path(member['folder_path'])
        assert folder.is_relative_to(destination.projects_dir) and folder != source
        destination.templates_dir.mkdir(exist_ok=True)
        copyfile(workspace['template'], destination.templates_dir / workspace['template'].name)

        def sessions():
            with Session(engine) as db:
                yield db
                db.commit()

        with Session(engine) as db:
            assert db.get(ProjectModel, 'P1').project_no == LTR
            for name, resource, path in (
                ('templates', ExternalResourceType.PROJECT_FOLDER_TEMPLATE, destination.templates_dir),
                ('project-root', ExternalResourceType.PROJECT_OUTPUT_ROOT, destination.projects_dir),
            ):
                ExternalResourceRepository(db).upsert(ExternalResource(
                    name, resource, path, True, ExternalResourceValidationStatus.VALID))
            db.commit()
        app.dependency_overrides[get_settings] = lambda: destination
        app.dependency_overrides[get_session] = sessions
        state = _check_editor(client, 'Original purpose', 'Hand-written method')
        ok(chapter_edit(client, state, 'Edited after restore'))
        state = _check_editor(client, 'Edited after restore', 'Hand-written method')
        edit_method(client, state, value='Updated method')
        state = _check_editor(client, 'Edited after restore', 'Updated method')
        model = ReportAuthoringRevisionModel
        with Session(engine) as db:
            assert db.scalars(select(model.revision).where(model.project_id == 'P1')).all() == [state['revision']]
        _prepare(other, member['member_id'], expected_records=0)
        _check_packet(folder, 'Edited after restore', 'Updated method')
        _check_packet(source, 'Original purpose', 'Hand-written method')
    finally:
        other.close()
        engine.dispose()
