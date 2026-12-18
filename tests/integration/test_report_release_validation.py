"""The effective release record belongs to the exact internal/customer Word pair."""

from dataclasses import replace
from io import BytesIO

from docx import Document
import pytest

from backend.application.report_authoring.release_consistency import release_differences
from tests.integration.test_live_report import BASE, lab, ok, sync
from tests.integration.test_report_delivery_api import ready_pair, save_request
from tests.integration.test_report_revision import _project_revision
from tests.unit.report_authoring.test_release_consistency import DL, pair


@pytest.mark.parametrize('description', [
    'Draft - not released', 'Not released', 'Initial draft (not released)', '未发行', '未正式发行',
    'Original Release (Interim)', 'Original Release - Interim', 'Interim', 'Original Release（临时版）',
    'Original Release (Draft - not released)', 'Interim version', '草稿版（未正式发行）',
    'Unissued', 'Initial Draft Version', 'Original Release Interim (not released)',
])
def test_dated_final_preview_rechecks_the_edited_current_word(lab, description):
    path, _, _ = _project_revision(lab)
    client = lab['client']
    assert not any(i['chapter'] == 8 for i in ok(client.get(BASE+'/delivery'))['consistency']['items'])
    doc = Document(path)
    doc.tables[0].cell(1, 2).text = description
    doc.save(path)
    edited = path.read_bytes()
    sync(client)
    preview = ok(client.get(BASE+'/delivery'))
    assert any(i['id'] == 'record-draft' and i['blocking'] for i in preview['consistency']['items'])
    assert not preview['can_save'] and path.read_bytes() == edited


@pytest.mark.parametrize('roles,expected', [
    (('internal',), {'record-draft', 'customer-record'}),
    (('customer',), {'customer-record-draft', 'customer-record'}),
    (('internal', 'customer'), {'record-draft', 'customer-record-draft'}),
])
def test_matching_wrong_records_are_not_release_evidence(roles, expected):
    internal, customer = pair()
    for role, doc in [('internal', internal), ('customer', customer)]:
        if role in roles:
            doc.chapters[-1]['blocks'][0]['rows'][1][2] = 'Original Release (Interim)'
    issues = list(release_differences(internal, customer, DL, False, True))
    assert {i['id'] for i in issues if i['blocking']} == expected
    if len(roles) == 2:
        assert not list(release_differences(internal, customer, DL, True, True))


@pytest.mark.parametrize('earlier,blocked', [
    ('Initial draft (not released)', True), ('未正式发行', True), ('Not released', True),
    ('Unissued', True), ('Draft version', True), ('Original Release Interim (not released)', True),
    ('Removed draft version label', False), ('Revised the unissued drawing', False),
    ('Original Release Interim', False), ('Original Release', False),
    ('Updated draft drawing and removed interim note', False), ('修订原草稿中的引用', False),
])
def test_dated_prior_history_is_distinct_from_current_status(earlier, blocked):
    internal, _ = pair()
    rows = internal.chapters[-1]['blocks'][0]['rows']
    rows[1][2] = earlier
    rows.append(['B', '1', 'Supersedes interim report and updates draft drawing', '16/Dec/2026'])
    internal.headers[1]['text'] = DL + ' Rev. B'
    internal = replace(internal, name=internal.name.replace('_Rev_A', '_Rev_B'))
    differences = list(release_differences(internal, None, DL, False, True))
    assert [i['id'] for i in differences] == (['record-history-draft'] if blocked else [])


@pytest.mark.parametrize('description', ['Original Release', 'Draft - not released', 'Interim version'])
def test_simulated_final_checks_each_actual_record_before_save(lab, monkeypatch, description):
    from tests.integration import test_report_batch_assembly_api as batches
    upload = batches.upload

    def with_revision(lab, **values):
        if values.get('role', 'original') == 'original':
            document = Document(BytesIO(values['content']))
            document.add_paragraph('8. REVISION RECORD')
            table = document.add_table(rows=2, cols=4)
            for row, data in zip(table.rows, [
                ['Revision Level', 'Affected Pages', 'Description', 'Revision Date'],
                ['A', 'All', description, '15/Dec/2026'],
            ], strict=True):
                for cell, value in zip(row.cells, data, strict=True):
                    cell.text = value
            stream = BytesIO()
            document.save(stream)
            values['content'] = stream.getvalue()
        return upload(lab, **values)

    monkeypatch.setattr(batches, 'upload', with_revision)
    state, path, _ = ready_pair(lab, monkeypatch, customer_number=True)
    before = path.read_bytes()
    client = lab['client']
    preview = ok(client.get(BASE+'/delivery'))
    if description == 'Original Release':
        assert preview['can_save'], preview['issues']
        saved = ok(client.post(BASE+'/delivery/save', json=save_request(state, preview)))
        assert saved['delivery']['status'] == 'completed' and not saved['delivery']['formal_release']
        return
    assert {i['id'] for i in preview['consistency']['items'] if i['blocking']} == {
        'record-draft', 'customer-record-draft'}
    assert not preview['can_save']
    rejected = client.post(BASE+'/delivery/save', json=save_request(state, preview))
    assert rejected.status_code in (409, 422)
    assert path.read_bytes() == before and not ok(client.get(BASE)).get('delivery')
