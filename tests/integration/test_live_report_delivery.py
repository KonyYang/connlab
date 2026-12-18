"""Live customer creation, exact delivery evidence and public submission on isolated files."""
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.api import dependencies as deps
from backend.application.public_folder_year_resolver import PublicFolderYearResolution
from backend.application.report_authoring.submission import reviewed_pair
from backend.domain.report_authoring import ReportAuthoringConflict
from tests.integration import test_report_delivery_api as delivery
from tests.integration.test_live_report import BASE, lab, sync, ok, official_report, docx_bytes
from tests.unit.test_public_folder_workflow_service import _FolderCheck


def test_unbound_reports_need_review_but_projects_without_reports_can_submit(lab):
    path, _ = official_report(lab)
    public = lab['root'] / 'PublicProject'
    public.mkdir()
    with lab['factory']() as session:
        service = deps._build_public_folder_workflow_service(session, lab['settings'],
            deps.ProjectOfficialWorkspaceRepository(session))
        with pytest.raises(ReportAuthoringConflict):
            service._report_submission('P1', public)
        path.unlink()
        assert service._report_submission('P1', public) is None
        assert not sync(lab['client'])['outputs']
        assert service._report_submission('P1', public) is None
        (public / 'Signed document.docx').write_bytes(docx_bytes())
        with pytest.raises(ReportAuthoringConflict):
            service._report_submission('P1', public)


def test_legacy_reports_cannot_skip_review_by_removing_the_project_file(lab, monkeypatch):
    _, path, _ = delivery.ready_pair(lab, monkeypatch)
    path.unlink()
    with lab['factory']() as session:
        service = deps._build_public_folder_workflow_service(session, lab['settings'],
            deps.ProjectOfficialWorkspaceRepository(session))
        with pytest.raises(ReportAuthoringConflict):
            service._report_submission('P1', path.parent)


def live_pair(lab, monkeypatch):
    # Reuse the legacy content, Matrix, disclosure and page-review fixtures. The external
    # converter and PDF renderer are isolated doubles. Real filesystem and DB writes follow.
    check = delivery.checked_pair
    def attach(lab, state):
        report, = lab['settings'].projects_dir.rglob('*Report_Rev_A.docx')
        report.write_bytes(lab['client'].get(state['outputs'][-1]['download_url']).content)
        current = sync(lab['client'])
        assert current['live']['status'] == 'current', current['live']
        return check(lab, current)
    monkeypatch.setattr(delivery, 'checked_pair', attach)
    return delivery.ready_pair(lab, monkeypatch)


def customer_request(state):
    return dict(expected_revision=state['revision'], output_id=state['outputs'][-1]['output_id'],
                output_sha256=state['outputs'][-1]['artifact']['sha256'])


def test_live_customer_needs_explicit_current_replacement_and_protects_manual_edits(lab, monkeypatch):
    state, internal, local = live_pair(lab, monkeypatch)
    client = lab['client']
    target = state['live']['customer_target']
    customer = internal.parent / target['file_name']
    assert customer.read_bytes() == client.get(state['customer_outputs'][-1]['download_url']).content
    request = customer_request(state)
    assert client.post(BASE + '/customer/generate', json=request).status_code == 409
    customer.write_bytes(b'operator changes')
    request['replace_customer_sha256'] = target['sha256']
    assert client.post(BASE + '/customer/generate', json=request).status_code == 409
    assert not ok(client.get(BASE + '/delivery'))['can_save']
    assert customer.read_bytes() == b'operator changes'
    request['replace_customer_sha256'] = sha256(customer.read_bytes()).hexdigest()
    ok(client.post(BASE + '/customer/generate', json=request))
    assert any(p.read_bytes() == b'operator changes' for p in (local/'History'/'Report').rglob('*.docx'))


def test_open_and_check_the_exact_customer_file_in_the_project_folder(lab, monkeypatch):
    from backend.infrastructure.office.report_authoring.live_files import LiveReportFiles

    state, internal, _ = live_pair(lab, monkeypatch)
    customer = state['customer_outputs'][-1]
    path = internal.parent / customer['file_name']
    opened = []
    monkeypatch.setattr(LiveReportFiles, 'open_editable', lambda self, target: opened.append(target))
    client = lab['client']
    route = BASE + f"/outputs/{customer['output_id']}/open"
    assert client.post(route).status_code == 200
    assert opened == [path]
    path.write_bytes(b'Edited externally')
    assert client.post(route).status_code == 409
    assert opened == [path]
    response = client.post(BASE + '/customer/check', json={
        'expected_revision': state['revision'], 'output_id': customer['output_id'],
        'output_sha256': customer['artifact']['sha256'],
    })
    assert response.status_code == 409
    assert path.read_bytes() == b'Edited externally'


def test_signing_change_between_delivery_preview_and_commit_rejects_review(lab, monkeypatch):
    from backend.application.report_authoring import delivery as review
    from backend.infrastructure.files.report_delivery_receipt import ReportDeliveryReceipts

    state, internal, _ = live_pair(lab, monkeypatch)
    client = lab['client']
    preview = ok(client.get(BASE + '/delivery'))
    assert preview['can_save']
    before = internal.read_bytes()
    prepare = ReportDeliveryReceipts.prepare

    def prepare_then_withdraw(*args):
        prepared = prepare(*args)
        # Simulate the worksheet changing after the last plan check without changing the Word revision.
        monkeypatch.setattr(review, 'worksheet_stamp', lambda *_: 'withdrawn')
        return prepared

    monkeypatch.setattr(ReportDeliveryReceipts, 'prepare', prepare_then_withdraw)
    response = client.post(BASE + '/delivery/save', json=delivery.save_request(state, preview))
    assert response.status_code == 409 and internal.read_bytes() == before
    assert ok(client.get(BASE))['revision'] == state['revision']
    assert not ok(client.get(BASE + '/delivery/history'))


def test_final_delivery_does_not_replace_either_project_file_and_tracks_issued_bytes(lab, monkeypatch):
    state, internal, _ = live_pair(lab, monkeypatch)
    client = lab['client']
    customer = internal.parent / state['live']['customer_target']['file_name']
    prior = [(p.stat().st_ino, p.stat().st_mtime_ns, p.read_bytes()) for p in (internal, customer)]
    with lab['factory']() as session:
        with pytest.raises(ReportAuthoringConflict):
            reviewed_pair(deps.get_report_authoring_service(session, lab['settings']), 'P1')
    preview = ok(client.get(BASE + '/delivery'))
    assert preview['can_save'], preview['issues']
    assert not any(item['replaces_existing'] for item in preview['workspace']['files'])
    # A failed evidence write must not strand an otherwise editable report in "saving".
    from backend.infrastructure.files.report_delivery_receipt import ReportDeliveryReceipts
    with monkeypatch.context() as patch:
        def unavailable(*args):
            raise OSError('isolated receipt outage')
        patch.setattr(ReportDeliveryReceipts, '_write', unavailable)
        assert client.post(BASE + '/delivery/save', json=delivery.save_request(state, preview)).status_code == 503
    assert ok(client.get(BASE + '/delivery'))['can_save']
    final = ok(client.post(BASE + '/delivery/save', json=delivery.save_request(state, preview)))
    assert final['delivery']['status'] == 'completed'
    assert [(p.stat().st_ino, p.stat().st_mtime_ns, p.read_bytes()) for p in (internal, customer)] == prior
    with lab['factory']() as session:
        proof = reviewed_pair(deps.get_report_authoring_service(session, lab['settings']), 'P1')
        assert {f['relative_path'] for f in proof['files']} == {internal.name, customer.name}
    customer.write_bytes(b'external changes')
    with lab['factory']() as session:
        with pytest.raises(ReportAuthoringConflict):
            reviewed_pair(deps.get_report_authoring_service(session, lab['settings']), 'P1')
    history = ok(client.get(BASE + '/delivery/history'))
    entry = history[0]
    assert [client.get(item['download_url']).content for item in entry['items']] == [x[2] for x in prior]
    # Even if someone restores the previously reviewed bytes after generation, the new
    # customer output still needs its own review. DOCX ZIP timestamps can vary per run.
    request = customer_request(sync(client))
    request['replace_customer_sha256'] = sha256(customer.read_bytes()).hexdigest()
    ok(client.post(BASE + '/customer/generate', json=request))
    customer.write_bytes(prior[1][2])
    with lab['factory']() as session:
        service = deps.get_report_authoring_service(session, lab['settings'])
        current, _ = service.state('P1')
        checks = service.delivery.preview('P1', {
            **customer_request({'revision': current.revision, 'outputs': current.outputs}),
            'customer_output_id': state['customer_outputs'][-1]['output_id']})
        assert 'customer_superseded' in {item['code'] for item in checks['issues']}
        with pytest.raises(ReportAuthoringConflict):
            reviewed_pair(service, 'P1')


def test_public_submit_route_enforces_delivery_and_locks_the_reviewed_project(lab, monkeypatch):
    state, internal, _ = live_pair(lab, monkeypatch)
    client = lab['client']
    public = lab['root'] / 'PublicProject'
    for name in ('Open', 'Closed'):
        (public / name / '2026').mkdir(parents=True)
    (public / 'Open' / '2026' / 'DL-2026-05-001 Qualification Testing').mkdir()

    def workflow():
        # This fixture supplies its own registered folder and year instead of a real external LTR workbook.
        with lab['factory']() as session:
            service = deps._build_public_folder_workflow_service(session, lab['settings'],
                deps.ProjectOfficialWorkspaceRepository(session))
            service._public_root = service.bindings.root = public
            service._year_resolver = service.bindings.years = SimpleNamespace(
                resolve=lambda _: PublicFolderYearResolution(2026, 'isolated', 'test'))
            service._folder_check = _FolderCheck(internal.parent)
            service._validate_workspace = lambda _: None
            yield service
            session.commit()

    client.app.dependency_overrides[deps.get_public_folder_workflow_service] = workflow
    prefix = '/api/projects/P1/public-folder-workflow'
    binding = ok(client.get(prefix + '/binding/preview'))
    ok(client.post(prefix + '/binding/confirm', json=dict(candidate_id=binding['candidates'][0]['candidate_id'],
        expected_context=binding['expected_context'])))
    sync_plan = ok(client.post(prefix + '/sync/preview'))
    result = ok(client.post(prefix + '/sync/execute', json=dict(preview_hash=sync_plan['preview_hash'],
                confirmed=True, confirm_directory_creation=True, confirm_existing_public_folder=True)))
    assert result['status'] == 'completed', result
    blocked = ok(client.post(prefix + '/submit/preview'))
    assert any('delivery' in issue.lower() for issue in blocked['blockers']), blocked
    assert client.post(prefix + '/submit/execute', json=dict(preview_hash=blocked['preview_hash'],
                       confirmed=True)).status_code == 409
    preview = ok(client.get(BASE + '/delivery'))
    ok(client.post(BASE + '/delivery/save', json=delivery.save_request(state, preview)))
    submit = ok(client.post(prefix + '/submit/preview'))
    assert submit['status'] == 'ready', submit
    result = ok(client.post(prefix + '/submit/execute', json=dict(preview_hash=submit['preview_hash'], confirmed=True)))
    assert result['status'] == 'completed', result
    assert (Path(submit['public_closed_path']) / internal.name).read_bytes() == internal.read_bytes()
    protected = sync(client)
    assert protected['live']['protected']
    request = customer_request(protected)
    request['replace_customer_sha256'] = state['live']['customer_target']['sha256']
    assert client.post(BASE + '/customer/generate', json=request).status_code == 409
    assert client.post(BASE + '/live/restore', json={'expected_revision': protected['revision'],
        'output_id': protected['outputs'][0]['output_id']}).status_code == 409
