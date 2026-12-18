"""Exercise the complete delivery service and journal with isolated reviewed files."""
from dataclasses import asdict, replace
from hashlib import sha256
from io import BytesIO
from docx import Document
from types import SimpleNamespace
from pathlib import Path
from zipfile import ZipFile

import pytest

from backend.application.official_project_workspace_service import OfficialWorkspaceRecord
from backend.application.report_authoring.delivery import ReportDelivery
from backend.application.report_authoring.delivery_scope import resolve_delivery_scope, STEP_KEYS
from backend.domain.report_authoring import ReportAuthoringConflict, ReportAuthoringState, ReportSource
from backend.infrastructure.files.report_delivery_receipt import ReportDeliveryReceipts
from backend.infrastructure.files.report_delivery_workspace import ReportDeliveryWorkspace
from backend.infrastructure.files.report_publication_gateway import ReportPublicationGateway
from backend.infrastructure.office.report_authoring.document_review import ReportDocumentInspector
from backend.infrastructure.official_workspace_manifest import OfficialWorkspaceManifest, OfficialWorkspaceManifestGateway


class ReviewedAuthoring:
    """Substitute the upstream Word, customer and Matrix reviews, keeping file publication real."""
    read_information = None
    def __init__(self, root):
        self.root = root
        self.current = ReportAuthoringState('P1')
        self.projections = {}
        self.repository = self
        self.assets = self
        self.rows = [{'group_label': label, 'group_id': 'g' + label, 'row_id': 'row' + label,
            'step_token': '2', 'test_item': 'CR', 'status': 'ready', 'applied_result_ids': ['cr' + label]}
            for label in ('6a', '2')]
        self.current_coverage = {'matrix_id': 'M1', 'rows': self.rows, 'pending_mappings': []}
        self.document_review = SimpleNamespace(inspect=lambda *_, **kwargs: {'regions': [], 'numbering': {'ready': True},
            'findings': [], 'base_role': 'layout_reference', 'complete': True, 'review_sha256': '1' * 64},
            inspector=ReportDocumentInspector(), _ancestors=lambda state, report: [report])
        self.new_pair('group 6a')

    def new_pair(self, wording, revision_row=('A', 'All', 'Initial draft - not released', '')):
        self.reviewed_scope = None
        outputs = {}
        for role in ['internal', 'customer', 'pdf']:
            doc = Document()
            doc.add_paragraph(f'{role} {wording}')
            doc.add_paragraph('2. CONCLUSIONS')
            doc.add_paragraph('Group 6a completed.' if '6a' in wording else 'Groups 6a and 2 completed.')
            doc.add_paragraph('6. TEST RESULTS')
            for group in (('6a',) if '6a' in wording else ('6a', '2')):
                doc.add_paragraph(f'Group {group} Test Results')
                table = doc.add_table(rows=2, cols=4)
                for row, values in zip(table.rows, [('Step', 'Test', 'Result', 'Comment'), ('2', 'CR', '5 ohm', 'Pass')]):
                    for cell, value in zip(row.cells, values):
                        cell.text = value
            doc.add_paragraph('8. REVISION RECORD')
            history = doc.add_table(rows=2, cols=4)
            for row, values in zip(history.rows, [('Revision Level', 'Affected Pages', 'Description', 'Revision Date'),
                                                  revision_row]):
                for cell, value in zip(row.cells, values):
                    cell.text = value
            stream = BytesIO()
            doc.save(stream)
            content = stream.getvalue()
            digest = sha256(content).hexdigest()
            prefix = 'DL-2026-05-001-CR' if role == 'customer' else 'DL-2026-05-001'
            name = prefix + ' Connectors Test Report_Rev_A.docx'
            source = ReportSource(digest[:32], role, name, digest, len(content), '')
            self.path('P1', source).write_bytes(content)
            outputs[role] = {'output_id': source.source_id, 'artifact': asdict(source), 'operation': 'test'}
        for role in ['internal', 'customer']:
            outputs[role]['visual_preview'] = {'output_sha256': outputs[role]['artifact']['sha256'],
                'status': 'visually_reviewed', 'reviewed_pages': [1], 'page_count': 1, 'artifact': outputs['pdf']['artifact']}
        customer = outputs['customer']
        customer.update(parent_output_id=outputs['internal']['output_id'],
            audit={'passed': True, 'output_sha256': customer['artifact']['sha256'], 'review_context_sha256': 'valid'})
        self.current = replace(self.current, revision=self.current.revision + 1, outputs=(*self.current.outputs, outputs['internal']),
            customer_outputs=(*self.current.customer_outputs, customer))

    def project_context(self, project_id):
        assert project_id == 'P1'
        return {'matrix_id': 'M1'}

    def state(self, project_id):
        return self.current, self.project_context(project_id)

    def _editable(self, project_id, rev):
        if self.current.revision != rev:
            raise ReportAuthoringConflict('Revision changed')
        return self.state(project_id)

    def completed_deliveries(self, project_id):
        return list(self.projections.values())

    def save_durable(self, state, revision):
        assert self.current.revision == revision
        self.current = replace(state, revision=revision + 1)
        if state.delivery and state.delivery['status'] == 'completed':
            self.projections[state.delivery['operation_id']] = state.delivery
        return self.current

    def path(self, project_id, source):
        return self.root / (source.sha256 + Path(source.file_name).suffix.lower())

    def retain(self, project_id, source, data):
        try:
            with self.path(project_id, source).open('xb') as stream:
                stream.write(data)
        except FileExistsError:
            assert self.read(project_id, source) == data
        return self.path(project_id, source)

    def read(self, project_id, source):
        data = self.path(project_id, source).read_bytes()
        assert sha256(data).hexdigest() == source.sha256
        return data

    def coverage(self, project_id):
        return self.current_coverage

    def _current_output(self, state, output_id):
        assert state.outputs[-1]['output_id'] == output_id
        return state.outputs[-1]

    def active_result_ids(self, state):
        return []

    def _review_context_sha256(self, *args):
        return 'valid'

    def _llcr_review_context(self, *args):
        return None

    def _now(self):
        return f'{self.current.revision:09d}'


def registered_workspace(root, files):
    local = root / 'Project'
    official = local / 'Report'
    official.mkdir(parents=True)
    manifest = local / '.connlab' / 'manifest.json'
    record = OfficialWorkspaceRecord('w', 'P1', 'DL-2026-05-001', local, local / 'Source Book',
        official, manifest, root, '2026-06-01')
    OfficialWorkspaceManifestGateway().write(manifest, OfficialWorkspaceManifest(1, 'P1', record.dl_number,
        str(local), str(record.source_book_path), str(official), str(root), record.created_at))
    return ReportDeliveryWorkspace(lambda _: {'workspace': record, 'configured_root': root}, files), local


def selection(authoring, count=1):
    return {'matrix_id': 'M1', 'steps': [{key: row[key] for key in STEP_KEYS} for row in authoring.rows[:count]],
        'conclusions_checked': True}


@pytest.fixture(autouse=True)
def reviewed_conclusions(monkeypatch):
    # These journal tests supply reviewed pairs. Chapter review itself is exercised
    # through the API, including stale scope and missing confirmation.
    def reviewed(service, state, context, output, chapter, *, coverage, info):
        return {'status': 'current', 'scope': service.reviewed_scope or service.rows}
    monkeypatch.setattr('backend.application.report_authoring.delivery.conclusion_status', reviewed)


def request(authoring, scope):
    if authoring.reviewed_scope is None:
        authoring.reviewed_scope = scope['steps'] if scope else authoring.rows
    state = authoring.current
    return {'expected_revision': state.revision, 'output_id': state.outputs[-1]['output_id'],
        'output_sha256': state.outputs[-1]['artifact']['sha256'], 'customer_output_id': state.customer_outputs[-1]['output_id'],
        'delivery_scope': scope, 'confirmed_by': 'QA'}


def test_interim_rechecks_template_fields_even_with_upstream_reviews(tmp_path):
    authoring = ReviewedAuthoring(tmp_path)
    authoring.new_pair('group 6a {{specification}}')
    files = ReportPublicationGateway()
    workspace, local = registered_workspace(tmp_path / 'projects', files)
    service = ReportDelivery(authoring, workspace, ReportDeliveryReceipts(tmp_path / 'receipts'), files)
    req = request(authoring, selection(authoring))
    preview = service.preview('P1', req)
    assert not preview['can_save']
    assert any('Customer Word' in item['message'] and '{{specification}}' in item['message']
               for item in preview['issues'])
    assert not (local / 'Interim Reports').exists()


def test_two_interims_final_and_resume_keep_verified_pairs(tmp_path, monkeypatch):
    authoring = ReviewedAuthoring(tmp_path)
    files = ReportPublicationGateway()
    workspace, local = registered_workspace(tmp_path / 'projects', files)
    receipts = ReportDeliveryReceipts(tmp_path / 'receipts')
    service = ReportDelivery(authoring, workspace, receipts, files)
    official = local / 'Report'
    old = official / 'DL-2026-05-001 Internal Report.docx'
    old.write_bytes(b'existing Final')
    authoring.rows[1]['status'] = 'missing'
    assert any('Group 2 / Step 2' in issue['message'] for issue in service.status('P1')['issues'])
    req = request(authoring, selection(authoring))
    preview = service.preview('P1', req)
    assert preview['can_save'] and len(preview['outside_pending']) == 1
    assert [item['file_name'] for item in preview['workspace']['files']] == [
        'DL-2026-05-001 Connectors Test Report_Interim_1.docx',
        'DL-2026-05-001-CR Connectors Test Report_Interim_1.docx',
    ]
    marked_preview = {}
    for item in preview['workspace']['files']:
        role = item['role']
        assert item['preview_download_url'].startswith('/api/projects/P1/report-workspace/authoring/live/interim-preview/')
        name, data = service.interim_preview_file('P1', req['expected_revision'], role, preview['preview_sha256'])
        assert name == item['file_name']
        marked_preview[role] = data
        assert Document(BytesIO(data)).tables[-1].rows[1].cells[2].text == 'Original Release Interim'
        with ZipFile(BytesIO(data)) as package:
            assert any(b'Interim' in package.read(part) for part in package.namelist() if part.startswith('word/header'))
    assert not (local / 'Interim Reports').exists()
    unchecked = service.preview('P1', {**req, 'delivery_scope': {**req['delivery_scope'], 'conclusions_checked': False}})
    assert not unchecked['can_save'] and unchecked['preview_sha256'] != preview['preview_sha256']
    for role, data in marked_preview.items():
        assert service.interim_preview_file('P1', req['expected_revision'], role, unchecked['preview_sha256'])[1] == data
    with pytest.raises(ReportAuthoringConflict):
        service.save('P1', {**req, 'preview_sha256': unchecked['preview_sha256']})
    req['preview_sha256'] = preview['preview_sha256']
    original_request = dict(req)
    publish = files.publish_regenerated_current
    def interrupt(**kwargs):
        if kwargs['receipt'].role == 'customer':
            raise PermissionError('customer file busy')
        return publish(**kwargs)
    monkeypatch.setattr(files, 'publish_regenerated_current', interrupt)
    with pytest.raises(ReportAuthoringConflict):
        service.save('P1', req)
    assert not service.history('P1')
    assert old.read_bytes() == b'existing Final'
    operation_id = authoring.current.delivery['operation_id']
    with pytest.raises(ReportAuthoringConflict):
        service.save('P1', request(authoring, selection(authoring, 2)) | {'preview_sha256': req['preview_sha256']})
    monkeypatch.setattr(files, 'publish_regenerated_current', publish)
    # Resume with a fresh service to prove the reviewed derived bytes live on disk.
    service = ReportDelivery(authoring, workspace, ReportDeliveryReceipts(tmp_path / 'receipts'), files)
    service.save('P1', {'operation_id': operation_id})
    assert service.save('P1', req).delivery['operation_id'] == operation_id
    for role, data in marked_preview.items():
        assert service.history_file('P1', operation_id, role)[1] == data
    for source in (authoring.current.outputs[-1], authoring.current.customer_outputs[-1]):
        original = authoring.read('P1', ReportSource(**source['artifact']))
        assert Document(BytesIO(original)).tables[-1].rows[1].cells[2].text == 'Initial draft - not released'
    for wording, scope in [('new group 6a', selection(authoring)), ('all groups final', None)]:
        if scope:
            authoring.new_pair(wording)
        else:
            authoring.new_pair(wording, revision_row=('A', 'All', 'Original Release', '18/Dec/2025'))
            authoring.rows[1]['status'] = 'ready'
        req = request(authoring, scope)
        preview = service.preview('P1', req)
        assert preview['can_save'], preview['issues']
        if scope:
            assert preview['revision_id'] == 'R0002'
        service.save('P1', {**req, 'preview_sha256': preview['preview_sha256']})
        if scope:
            assert old.read_bytes() == b'existing Final'
    assert Document(old).paragraphs[0].text == 'internal all groups final'
    reopened = ReportDelivery(authoring, workspace, ReportDeliveryReceipts(tmp_path / 'receipts'), files)
    history = reopened.history('P1')
    reopened.save('P1', original_request)
    reopened.save('P1', {'operation_id': operation_id})
    assert reopened.history('P1') == history
    assert [(row['scope']['kind'], row['revision_id']) for row in history] == [
        ('final', 'R0001'), ('interim', 'R0002'), ('interim', 'R0001')]
    assert len(list((local / 'Interim Reports').rglob('*.docx'))) == 4
    for row in history:
        for item in row['items']:
            name, data = reopened.history_file('P1', row['operation_id'], item['role'])
            assert name.endswith('.docx') and item['sha256'] == sha256(data).hexdigest()
    # A later Final must leave both original Final bytes reachable through their receipt.
    authoring.new_pair('replacement final', revision_row=('A', 'All', 'Updated', '19/Dec/2025'))
    req = request(authoring, None)
    reopened.save('P1', {**req, 'preview_sha256': reopened.preview('P1', req)['preview_sha256']})
    assert Document(BytesIO(reopened.history_file('P1', history[0]['operation_id'], 'customer')[1])).paragraphs[0].text == 'customer all groups final'
    assert Document(BytesIO(reopened.history_file('P1', history[0]['operation_id'], 'internal')[1])).paragraphs[0].text == 'internal all groups final'
    first = reopened.receipts.read('P1', operation_id)
    Path(first['items'][1]['target']).write_bytes(b'external change')
    assert next(row for row in reopened.history('P1') if row['operation_id'] == operation_id)['status'] == 'needs_review'
    with pytest.raises(ReportAuthoringConflict):
        reopened.history_file('P1', operation_id, 'customer')


def test_legacy_interim_recovers_original_receipt_and_project_numbers_span_scopes(tmp_path):
    authoring = ReviewedAuthoring(tmp_path)
    files = ReportPublicationGateway()
    workspace, local = registered_workspace(tmp_path / 'project', files)
    receipts = ReportDeliveryReceipts(tmp_path / 'receipts')
    service = ReportDelivery(authoring, workspace, receipts, files)
    req = request(authoring, selection(authoring))
    check = service.preview('P1', req, prepare_interim=False)
    scope, revision_id = check['scope'], check['revision_id']
    old_snapshot = workspace.interim_snapshot('P1', scope['scope_id'], revision_id)
    state = authoring.current
    items = []
    original_bytes = {}
    for target, row in zip(old_snapshot['items'], (state.outputs[-1], state.customer_outputs[-1])):
        source = ReportSource(**row['artifact'])
        original_bytes[target['role']] = authoring.read('P1', source)
        items.append({**target, 'source': str(authoring.path('P1', source)), 'sha256': source.sha256})
    old_intent = {'request': {**req, '_revision_id': revision_id}, 'context_sha256': check['context_sha256'],
                  'workspace': old_snapshot, 'confirmed_by': 'QA', 'preview_sha256': check['preview_sha256'],
                  'scope': scope, 'revision_id': revision_id, 'confirmed_at': '2026-05-20'}
    op = 'f' * 32
    record = receipts.prepare('P1', op, old_intent, items)
    pending = {**service._public_receipt(record), 'intent_sha256': record['intent_sha256'], 'approved_intent': record}
    authoring.save_durable(replace(state, delivery=pending), state.revision)
    receipts.begin('P1', op, old_intent, items)
    reopened = ReportDelivery(authoring, workspace, ReportDeliveryReceipts(tmp_path / 'receipts'), files)
    reopened.save('P1', {'operation_id': op})
    for item in items:
        role = item['role']
        assert reopened.history_file('P1', op, role) == (Path(item['target']).name, original_bytes[role])

    official = local / 'Report'
    (official / 'DL-2026-05-001 Connector Report_Interim.docx').write_bytes(b'old unnumbered internal')
    legacy = official / 'DL-2026-05-001-CR Connector Report_Interim.docx'
    legacy.write_bytes(b'old unnumbered customer')
    (official / 'DL-2026-05-001-CR Connector Report_Draft.docx').write_bytes(b'old draft')
    current = workspace.live_snapshot('P1', authoring.current.outputs[-1]['artifact']['file_name'])
    assert Path(current['items'][1]['target']).name == authoring.current.customer_outputs[-1]['artifact']['file_name']

    authoring.new_pair('all groups final')
    next_request = request(authoring, selection(authoring, 2))
    before = reopened.preview('P1', next_request)
    assert before['scope']['scope_id'] != scope['scope_id'] and before['revision_id'] == 'R0001'
    assert all(item['file_name'].endswith('_Interim_3.docx') for item in before['workspace']['files'])
    numbered = official / 'DL-2026-05-001-CR Connector Report_Interim_7.docx'
    numbered.write_bytes(b'old numbered customer')
    with pytest.raises(ReportAuthoringConflict):
        reopened.save('P1', {**next_request, 'preview_sha256': before['preview_sha256']})
    after = reopened.preview('P1', next_request)
    assert all(item['file_name'].endswith('_Interim_8.docx') for item in after['workspace']['files'])
    assert numbered.read_bytes() == b'old numbered customer'
    assert legacy.read_bytes() == b'old unnumbered customer'


def test_interim_preview_preserves_explicit_or_historically_issued_initial_wording(tmp_path):
    authoring = ReviewedAuthoring(tmp_path)
    files = ReportPublicationGateway()
    workspace, _ = registered_workspace(tmp_path / 'project', files)
    service = ReportDelivery(authoring, workspace, ReportDeliveryReceipts(tmp_path / 'receipts'), files)
    manual = ('A', 'All', 'Initial draft - not released', '02/Dec/2026')
    for row, evidence in ((manual, {'initial_revision_row': list(manual)}),
                          (('A', 'All', 'Original Release', '18/Dec/2025'), {}),
                          (('A', 'All', 'Approved starting configuration', ''), {})):
        authoring.new_pair('group 6a', revision_row=row)
        state = authoring.current
        if evidence:
            observed = {**state.outputs[-1], 'operation': 'initial_report_revision', 'evidence': evidence}
            authoring.current = replace(state, outputs=(*state.outputs[:-1], observed))
        req = request(authoring, selection(authoring))
        preview = service.preview('P1', req)
        assert preview['can_save'], preview['issues']
        for role in ('internal', 'customer'):
            _, content = service.interim_preview_file('P1', req['expected_revision'], role, preview['preview_sha256'])
            assert tuple(cell.text for cell in Document(BytesIO(content)).tables[-1].rows[1].cells) == row


def test_rejects_stale_ambiguous_and_unknown_scope(tmp_path):
    authoring = ReviewedAuthoring(tmp_path)
    scope = selection(authoring)
    for changed in [{**scope, 'matrix_id': 'old'}, {**scope, 'steps': scope['steps'] * 2},
                    {**scope, 'steps': [{**scope['steps'][0], 'row_id': 'missing'}]}]:
        with pytest.raises(ValueError):
            resolve_delivery_scope(authoring.current_coverage, changed)


def test_choosing_part_of_final_cannot_disclose_other_group_results_or_conclusion(tmp_path):
    authoring = ReviewedAuthoring(tmp_path)
    authoring.new_pair('full report')
    files = ReportPublicationGateway()
    workspace, local = registered_workspace(tmp_path / 'projects', files)
    service = ReportDelivery(authoring, workspace, ReportDeliveryReceipts(tmp_path / 'receipts'), files)
    req = request(authoring, selection(authoring))
    preview = service.preview('P1', req)
    assert not preview['can_save']
    for role in ('Internal', 'Customer'):
        messages = [issue['message'] for issue in preview['issues'] if issue['message'].startswith(role)]
        assert any('Chapter 2 mentions Group 2' in message for message in messages)
        assert any('Group 2 / Step 2' in message for message in messages)
    with pytest.raises(ReportAuthoringConflict):
        service.save('P1', {**req, 'preview_sha256': preview['preview_sha256']})
    assert not (local / 'Interim Reports').exists()


def test_delivery_scope_uses_engineering_outcome_and_all_applied_components():
    from backend.application.report_authoring.coverage import report_coverage
    target = dict(group_label='3', group_id='g3', row_id='r1', step_token='5', test_item='Mating and Un-mating Force')
    context = {'matrix_id': 'M1', 'steps': [target]}
    def blockers(results, active):
        state = ReportAuthoringState('P1', results=tuple(results))
        coverage = report_coverage(state, context, applied_result_ids=active, result_errors={})
        return resolve_delivery_scope(coverage, None)[1]

    authorization = {'result_id': 'waiver', 'target': target, 'outcome': 'not_applicable',
        'kind': 'external_reference', 'data': {}, 'acceptance_reason': 'Not applicable under the referenced scope.'}
    assert not blockers([authorization], ['waiver'])
    assert blockers([authorization], [])
    force = [{'result_id': direction, 'target': target, 'outcome': 'pass', 'kind': 'mechanical',
        'data': {'force_component': direction}} for direction in ('mating', 'unmating')]
    assert blockers(force, ['mating'])
    assert not blockers(force, ['mating', 'unmating'])


def test_restored_project_without_local_receipts_lists_metadata_and_only_verified_files(tmp_path):
    import shutil
    from backend.infrastructure.project_library.files import atomic_json, fingerprint, PORTABLE_FILE, inventory
    authoring = ReviewedAuthoring(tmp_path)
    files = ReportPublicationGateway()
    source, local = registered_workspace(tmp_path / 'first', files)
    service = ReportDelivery(authoring, source, ReportDeliveryReceipts(tmp_path / 'first-receipts'), files)
    req = request(authoring, selection(authoring))
    service.save('P1', {**req, 'preview_sha256': service.preview('P1', req)['preview_sha256']})
    saved = authoring.current.delivery
    destination, restored = registered_workspace(tmp_path / 'second', files)
    shutil.copytree(local / 'Interim Reports', restored / 'Interim Reports')
    body = {'project_id': 'P1', 'ltr_number': 'DL-2026-05-001', 'title': 'A4', 'rows': {}, 'assets': [],
        'operation_history': [], 'files': inventory(local / 'Interim Reports')}
    body['files'] = [{**entry, 'relative_path': 'Interim Reports/' + entry['relative_path']} for entry in body['files']]
    body.update(format_version=1, source_signature=fingerprint(body))
    atomic_json(restored / PORTABLE_FILE, {'body': body, 'checksum': fingerprint(body)})
    remote = ReportDelivery(authoring, destination, ReportDeliveryReceipts(tmp_path / 'second-receipts'), files)
    record, = remote.history('P1')
    assert record['operation_id'] == saved['operation_id'] and record['revision_id'] == 'R0001'
    assert record['status'] == 'completed'
    for item in record['items']:
        assert sha256(remote.history_file('P1', record['operation_id'], item['role'])[1]).hexdigest() == item['sha256']
    next_preview = remote.preview('P1', request(authoring, selection(authoring)))
    assert next_preview['revision_id'] == 'R0002'
    assert all(item['file_name'].endswith('_Interim_2.docx') for item in next_preview['workspace']['files'])
    missing = next((restored / 'Interim Reports').rglob('*-CR *_Interim_1.docx'))
    missing.unlink()
    partial, = remote.history('P1')
    assert partial['status'] == 'needs_review'
    assert {item['role'] for item in partial['items'] if item.get('download_url')} == {'internal'}
    with pytest.raises(ReportAuthoringConflict):
        remote.history_file('P1', partial['operation_id'], 'customer')
    (restored / PORTABLE_FILE).unlink()
    metadata, = remote.history('P1')
    assert metadata['operation_id'] == record['operation_id'] and not any(i.get('download_url') for i in metadata['items'])


def test_manually_archived_final_needs_one_original_file_identity_and_hash(tmp_path, monkeypatch):
    import os, shutil
    authoring = ReviewedAuthoring(tmp_path)
    authoring.new_pair('all groups final', revision_row=('A', 'All', 'Original Release', '18/Dec/2025'))
    files = ReportPublicationGateway()
    workspace, local = registered_workspace(tmp_path / 'project', files)
    service = ReportDelivery(authoring, workspace, ReportDeliveryReceipts(tmp_path / 'receipts'), files)
    req = request(authoring, None)
    service.save('P1', {**req, 'preview_sha256': service.preview('P1', req)['preview_sha256']})
    operation = authoring.current.delivery['operation_id']
    original = next(p for p in (local / 'Report').glob('*.docx') if '-CR' not in p.name)
    archive = local / 'History' / 'Report' / 'archived.docx'
    archive.parent.mkdir(parents=True)
    shutil.copyfile(original, archive)
    stash = tmp_path / 'outside.docx'
    original.rename(stash)
    with pytest.raises(ReportAuthoringConflict):
        service.history_file('P1', operation, 'internal')
    stash.replace(archive)
    assert service.history_file('P1', operation, 'internal')[1] == archive.read_bytes()
    original_check = Path.is_symlink
    with monkeypatch.context() as redirects:
        redirects.setattr(Path, 'is_symlink', lambda path: path == archive or original_check(path))
        with pytest.raises(ReportAuthoringConflict):
            service.history_file('P1', operation, 'internal')
    duplicate = archive.with_name('duplicate.docx')
    os.link(archive, duplicate)
    with pytest.raises(ReportAuthoringConflict):
        service.history_file('P1', operation, 'internal')


@pytest.mark.parametrize('comment', ['Pending', '/'])
def test_interim_distinguishes_ongoing_step_from_recorded_observation(tmp_path, comment):
    from backend.infrastructure.office.report_authoring.interim_scope import interim_word_issues
    authoring = ReviewedAuthoring(tmp_path)
    output = authoring.current.outputs[-1]
    path = authoring.path('P1', ReportSource(**output['artifact']))
    doc = Document(path)
    cells = doc.tables[0].rows[1].cells
    cells[2].text, cells[3].text = 'On-going', comment
    copy = tmp_path / 'isolated.docx'
    doc.save(copy)
    included = {'steps': authoring.rows[:1]}
    excluded = {'steps': authoring.rows[1:]}
    assert any('no matching populated result for Group 6a' in x for x in interim_word_issues(copy, authoring.rows, included))
    assert not any('result outside' in x for x in interim_word_issues(copy, authoring.rows, excluded))
    cells[2].text = '5 ohm'
    doc.save(copy)
    assert any('result outside' in x for x in interim_word_issues(copy, authoring.rows, excluded))



def test_historical_word_matches_only_unique_chapter_six_step_outcomes(tmp_path):
    from backend.infrastructure.office.report_authoring.interim_scope import historical_step_outcomes

    doc = Document()
    def results(group, rows):
        doc.add_paragraph(f'Group {group} Test Results')
        table = doc.add_table(rows=0, cols=4)
        for values in [('Step', 'Test', 'Result', 'Comment'), *rows]:
            for cell, value in zip(table.add_row().cells, values):
                cell.text = value
        return table

    doc.add_paragraph('4. TEST DESCRIPTION')
    results('1', [('1', 'Visual', '', 'Fail')])
    doc.add_paragraph('6. TEST RESULTS')
    rows = [
        ('1', 'Visual', 'No detriment', 'Pass'),
        ('2', 'DWV', 'On-going', '/'),
        ('10(a)', 'IR', 'below minimum', 'Fail'),
        ('10(b)', 'IR', 'On-going', 'Pass'),
        ('11', 'DWV', 'No flashover', '/'),
        ('12', 'IR', '2 MΩ', 'Pass'),
        ('12', 'IR', '2 MΩ', 'Pass'),
        ('13', 'Different test', '2 MΩ', 'Pass'),
        ('14', 'IR', '2 MΩ', 'Pass subject to review'),
        ('15', 'IR', '2 MΩ', 'Pass'),
        ('16', 'IR', 'Pending', 'Passed'),
        ('17', 'IR', 'Failure', 'Pass'),
        ('18', 'IR', 'Did not meet requirements', 'Pass'),
        ('19', 'IR', 'Test not completed', 'Pass'),
        ('20', 'IR', 'No failure observed', 'Pass'),
    ]
    table = results('1', rows)
    table.rows[10].cells[-1].add_table(rows=1, cols=1)
    doc.add_paragraph('Group 2 Test Results (continued)')
    other = doc.add_table(rows=0, cols=4)
    for values in [('Step', 'Test', 'Result', 'Comment'), ('90', 'IR', 'complete', 'Pass')]:
        for cell, value in zip(other.add_row().cells, values):
            cell.text = value
    results('10', [('1', 'Visual', 'scratched', 'Failed')])
    results('9', [('1', 'Visual', 'No detriment', 'Pass')])
    doc.add_paragraph('Appendix A: Test details')
    results('1', [('1', 'Visual', '', 'Fail')])
    report = tmp_path / 'Interim.docx'
    doc.save(report)

    matrix = [dict(group_label=group, group_id=f'g{group}', row_id=f'r{token}',
                   step_token=token, test_item=item)
              for group, token, item in [('1', '1', 'Visual'), ('Group 10', '1', 'Visual'), ('9', '1', 'Visual'), ('Group 9', '1', 'Visual'),
                                        ('1', '2', 'DWV'), ('1', '11', 'DWV'),
                                        *(('1', t, 'IR') for t in ('10', '10(a)', '10(b)', '12', '13', '14', '15', '16', '17', '18', '19', '20', '90'))]]
    assert historical_step_outcomes(report, matrix) == {
        ('g1', 'r1', '1'): 'pass', ('gGroup 10', 'r1', '1'): 'fail', ('g1', 'r2', '2'): 'ongoing',
        ('g1', 'r10(a)', '10(a)'): 'fail', ('g1', 'r20', '20'): 'pass',
    }
