"""Exercise read-only Test Status against actual Chapter 6, workbook and Word revisions."""
from io import BytesIO

from docx import Document
from openpyxl import load_workbook
import pytest

from backend.api.dependencies import get_report_authoring_service
from backend.application.report_authoring.delivery_scope import step_key
from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixRowModel
from tests.fixtures.worksheet_history import seed_signed
from tests.fixtures.worksheet_execution import seed_checked
from tests.integration.test_measurement_api import (
    BASE as IMPORT, book, choice, command, electrical, upload,
)
from tests.integration.test_measurement_force import force_plan, summary
from tests.integration.test_measurement_resistance import (
    _bytes, _cr_book, _plan, prepare, readings,
)
from tests.integration.test_report_authoring_api import upload as retain
from tests.integration.test_report_batch_llcr_api import seed_llcr
from tests.integration.test_report_preparation_coverage import confirm_cr
from tests.integration.test_worksheet_adoption import (
    BASE, DRAFTS, PLAN, WORD, _stored, adopt, command as adoption, configured_profile,
    confirm, edit, lab, ok, original, sync,
)


def evidence(lab):
    project = ok(lab['client'].get('/api/projects/P1/group-completion'))
    steps = {step_key(item): item for group in project['groups'] for item in group['steps']}
    for field in ('verified_pass', 'verified_fail', 'reported_fail'):
        assert project['summary'][field] == sum(item[field] for item in steps.values())
    # Details retain review reasons when Done is cleared. Only active rows count in the header.
    for group in project['groups']:
        active = [s for s in group['steps'] if s.get('outcome') != 'not_started' and
                  (s.get('outcome') or s['state'] != 'not_tested' or s['restriction'])]
        assert group['summary']['review_required'] == sum(s['review_required'] for s in active)
    assert project['summary']['review_required'] == sum(g['summary']['review_required'] for g in project['groups'])
    return steps


def key(step='1', group=1):
    return f'cmg-cmv-1-{group}', f'cmr-cmv-1-{group}', step


def test_saved_historical_failure_does_not_sign_followup_observations(lab):
    from tests.integration.test_worksheet_batch import scope
    client = lab['client']
    scope(lab)
    seed_checked(lab, confirm(result='Broken lock', observation='Broken lock', outcome='fail', comment='Fail'))
    assert evidence(lab)[key()]['verified_fail']
    for version, result, comment, expected in ((1, 'Reviewing', 'Pending', 'pending'),
                                              (2, 'No damage', 'Pass', 'pass'),
                                              (3, 'Another crack', 'Fail', 'fail')):
        response = ok(client.post(DRAFTS, json=edit(version, result=result, comment=comment, observation=result,
                                                    comment_edited=True, observation_mode='result')))
        assert response['historical_decision']['outcome'] == 'fail' and not response['decision']
        row = evidence(lab)[key()]
        assert row['outcome'] == expected and row['decision'] is None
        assert not evidence(lab)[key('10(a)')]['has_entry']


def test_unsigned_na_remains_in_scope_and_requests_a_review(lab):
    client = lab['client']
    ok(client.post(DRAFTS, json=edit(result='N/A', comment='', observation='')))
    row = evidence(lab)[key()]
    assert row['review_required'] and any('N/A' in reason for reason in row['reasons'])
    assert not row['not_applicable'] and row['restriction'] is None
    seed_signed(lab, confirm(1, outcome='not_applicable', result='N/A', comment='',
                                         observation='Excluded by approved scope'))
    row = evidence(lab)[key()]
    assert row['not_applicable'] and row['restriction'] == 'not_applicable'
    assert not row['review_required']


@pytest.mark.parametrize(('result', 'comment', 'outcome', 'review'), [
    ('No damage', 'On-going', 'ongoing', False),
    ('No damage', 'Pass', 'pass', False),
    ('Damage', 'Pass', 'review', True),
    ('Scope observation', 'N/A', 'review', True),
])
def test_current_step_progress_uses_its_own_cells_after_external_word_edit(lab, result, comment, outcome, review):
    from tests.integration.test_worksheet_batch import scope
    from tests.integration.test_worksheet_tested import TESTED, command as tested_command

    client = lab['client']
    scope(lab)
    path = original(lab)
    basis = ok(client.get(WORD))['basis']
    ok(client.post(DRAFTS, json=edit(result=result, comment=comment, observation='',
                                     basis=basis, current_execution=True, comment_edited=True)))
    ok(client.post(TESTED, json=tested_command(0, token='1', current_execution=True)))
    doc = Document(path)
    next(table for table in doc.tables if len(table.columns) == 6).rows[1].cells[4].text = 'External edit'
    doc.save(path)
    original_bytes = path.read_bytes()

    row = evidence(lab)[key()]
    assert (row['saved_result'], row['saved_comment']) == (result, comment)
    assert row['outcome'] == outcome and row['review_required'] is review
    assert row['word_state'] is None and not row['body_basis_review']
    assert row['effective_tested'] and row['eligible'] and row['finished'] == (outcome == 'pass')
    assert not row['not_applicable'] and row['restriction'] is None
    if comment == 'N/A':
        assert row['reported_not_applicable']
        assert any('N/A' in reason for reason in row['reasons'])
    if comment == 'On-going':
        project = ok(client.get('/api/projects/P1/group-completion'))
        assert project['summary']['review_required'] == project['summary']['pending_review'] == 0
    assert path.read_bytes() == original_bytes


def _legacy_basis_report(lab):
    client = lab['client']
    path = original(lab)
    group = ok(client.get(PLAN))['groups'][0]
    step = group['rows'][0]
    document = Document(path)
    results = next(p for p in document.paragraphs if p.text == '6. TEST RESULTS')
    results.insert_paragraph_before('1. PURPOSE')
    results.insert_paragraph_before('Verify the samples.')
    for heading, rows in (
        ('4. TEST SEQUENCE', (('Test Item', 'Group ' + group['label']), (step['test'], step['token']),
                               ('Sample quantity', str(step['samples'])))),
        ('5. TEST METHODS AND REQUIREMENTS', (('Test Item', 'Test Method', 'Condition', 'Requirement'),
                                              tuple(step[k] for k in ('test', 'method', 'condition', 'requirement')))),
    ):
        results.insert_paragraph_before(heading)
        table = document.add_table(rows=len(rows), cols=len(rows[0]))
        for row, values in zip(table.rows, rows, strict=True):
            for cell, value in zip(row.cells, values, strict=True):
                cell.text = value
        results._p.addprevious(table._tbl)
    document.save(path)
    sync(client)
    lab['template'].write_bytes(path.read_bytes())
    return path


@pytest.mark.parametrize('registered', [False, True])
def test_migrated_worksheet_missing_confirmation_basis_uses_no_retained_word(lab, monkeypatch, registered):
    from backend.infrastructure.files.report_authoring_assets import ReportAuthoringAssets
    from tests.integration.test_internal_authoring import action, adopt as migrate
    from tests.integration.test_worksheet_tested import TESTED, command as done_command

    client = lab['client']
    path = _legacy_basis_report(lab)
    earlier = ok(client.get(WORD))['basis']
    basis = earlier if registered else '9' * 64
    seed_signed(lab, confirm(basis=basis, result='No damage', observation='No damage'))
    document = Document(path)
    document.add_paragraph('Updated before migration')
    document.save(path)
    sync(client)
    lab['template'].write_bytes(path.read_bytes())
    migrated = migrate(lab)
    assert migrated['live']['structured_content']
    assert any(item['artifact']['sha256'] == earlier for item in _stored(lab).outputs)

    read = ReportAuthoringAssets.read

    def read_current(assets, project, source):
        assert source.sha256 != earlier, 'Historical worksheet verification opened the retained Word'
        return read(assets, project, source)

    monkeypatch.setattr(ReportAuthoringAssets, 'read', read_current)
    reason = '旧确认记录的基准版本无法核验'
    step = evidence(lab)[key()]
    assert not step['word_state'] and not step.get('result_conflict')
    assert step['review_required'] and reason in step['reasons']
    assert not step['verified_pass'] and not step['decision']
    checked = ok(client.get(PLAN + '/check', params={'matrix_id': 'cmv-1'}))
    draft = next(row for row in checked['drafts']['rows'] if step_key(row) == key())
    assert draft['word_reason'] == reason
    assert draft['historical_decision']['outcome'] == 'pass'
    report = action(client, 'inspect-output', migrated, current_content=True)
    assert report.status_code == 409 and reason in report.text

    progress = ok(client.get(TESTED, params={'matrix_id': 'cmv-1'}))
    saved = ok(client.post(TESTED, json=done_command(progress['revision'], token='1', current_execution=True)))
    current = saved['adopted'][0]
    assert current['current_execution'] and current['decision'] is None
    assert current['historical_decision']['outcome'] == 'pass'
    step = evidence(lab)[key()]
    assert step['effective_tested'] and step['outcome'] == 'pass' and not step['review_required']
    ok(action(client, 'inspect-output', migrated, current_content=True))


def test_migrated_worksheet_can_verify_an_earlier_internal_snapshot(lab, monkeypatch):
    from backend.infrastructure.files.report_authoring_assets import ReportAuthoringAssets
    from tests.integration.test_internal_authoring import adopt as migrate
    from tests.integration.test_live_report import edit as chapter_edit

    client = lab['client']
    _legacy_basis_report(lab)
    migrated = migrate(lab)
    earlier = _stored(lab).live['document_content']['source_sha256']
    ok(chapter_edit(client, migrated, 'Updated after migration'))
    assert _stored(lab).live['document_content']['source_sha256'] != earlier
    seed_checked(lab, confirm(basis=earlier, result='No damage', observation='No damage'))

    read = ReportAuthoringAssets.read

    def read_current(assets, project, source):
        assert source.sha256 != earlier, 'A saved worksheet snapshot should be sufficient'
        return read(assets, project, source)

    monkeypatch.setattr(ReportAuthoringAssets, 'read', read_current)
    checked = ok(client.get(PLAN + '/check', params={'matrix_id': 'cmv-1'}))
    draft = next(row for row in checked['drafts']['rows'] if step_key(row) == key())
    assert draft['word_state'] == 'ready'
    assert draft['historical_decision']['outcome'] == 'pass'
    assert not evidence(lab)[key()]['review_required']


def test_explicit_draft_fail_is_not_a_signature_or_a_word_receipt(lab):
    client = lab['client']
    ok(client.post(DRAFTS, json=edit(result='Broken lock', comment='Fail.')))
    row = evidence(lab)[key()]
    assert row['draft'] and row['reported_fail'] and row['review_required']
    assert row['has_entry'] and row['saved_result'] == 'Broken lock' and row['decision'] is None
    assert not (row['suggestion'] or row['pending'] or row['word_state'])
    assert not (row['written'] or row['verified_fail'] or row['verified_pass'])
    seed_checked(lab, confirm(1, result='Broken lock', comment='Fail.',
                                         outcome='fail', observation='Broken lock'))
    row = evidence(lab)[key()]
    assert row['verified_fail'] and row['decision'] is None and not (row['reported_fail'] or row['written'])
    path = original(lab)
    assert ok(adopt(client, adoption(client)))['saved'] == 1
    row = evidence(lab)[key()]
    assert row['verified_fail'] and row['written'] and not row['reported_fail']
    assert row['word_state'] == 'written' and not row['body_basis_review']
    doc = Document(path)
    cells = next(table for table in doc.tables if len(table.columns) == 6).rows[1].cells
    cells[4].text, cells[5].text = 'Hand edited by engineer', 'Pass'
    doc.save(path)
    before = _stored(lab), path.read_bytes()
    row = evidence(lab)[key()]
    assert row['previous_fail'] and row['review_required']
    assert row['decision'] is None and row['word_state'] == 'conflict' and not row['saved_result']
    assert not (row['verified_fail'] or row['reported_fail'] or row['verified_pass'])
    assert (_stored(lab), path.read_bytes()) == before
    registry = next(project for project in ok(client.get('/api/projects/registry'))
                    if project['project_id'] == 'P1')['test_progress']
    assert registry['evidence_pending'] and not registry['verified_fail']


@pytest.mark.parametrize('comment', ['', 'Pass'])
def test_ordinary_historical_text_and_blank_drafts_do_not_become_conflicts(lab, comment):
    path = original(lab)
    client = lab['client']
    ok(client.post(DRAFTS, json=edit(result='', comment='', observation='', basis=ok(client.get(WORD))['basis'])))
    doc = Document(path)
    cells = next(t for t in doc.tables if len(t.columns) == 6).rows[1].cells
    cells[3].text, cells[5].text = 'Legacy wording', comment
    doc.save(path)
    row = evidence(lab)[key()]
    assert not (row['review_required'] or row['reported_fail'] or row['verified_pass'] or row['verified_fail'])


def _change_word_criteria(client, path):
    doc = Document(path)
    heading = next(p for p in doc.paragraphs if p.text.startswith('6. TEST'))
    heading.insert_paragraph_before('5. TEST METHODS/REQUIREMENTS')
    table = doc.add_table(rows=2, cols=4)
    step = ok(client.get(PLAN))['groups'][0]['rows'][0]
    facts = [step['test'], step['method'], step['condition'], 'Changed criteria']
    for row, values in zip(table.rows, (['Item', 'Test Method', 'Condition', 'Requirement'], facts), strict=True):
        for cell, value in zip(row.cells, values, strict=True):
            cell.text = value
    heading._p.addprevious(table._tbl)
    doc.save(path)
    sync(client)


@pytest.mark.parametrize('changed_criteria', [False, True])
def test_previous_signed_word_failure_is_not_a_fresh_manual_report(lab, changed_criteria):
    client = lab['client']
    path = original(lab)
    seed_checked(lab, confirm(
        result='Broken lock', observation='Broken lock', outcome='fail',
        comment='Fail', basis=ok(client.get(WORD))['basis']))
    assert ok(adopt(client, adoption(client)))['saved'] == 1
    if changed_criteria:
        _change_word_criteria(client, path)
    ok(client.post(DRAFTS, json=edit(
        1, basis=ok(client.get(WORD))['basis'], base_result='Broken lock', base_comment='Fail',
        result='Rechecking', comment='Pending', observation='')))
    row = evidence(lab)[key()]
    assert row['body_basis_review'] is changed_criteria
    assert row['review_required']
    if not changed_criteria:
        assert row['previous_fail'] and row['written']
    else:
        assert row['body_basis_review'] and row['decision'] is None
    assert not (row['reported_fail'] or row['verified_fail'])


def test_current_word_without_chapter_two_and_past_or_negative_phrases(lab):
    path = original(lab)
    doc = Document(path)
    table = next(t for t in doc.tables if len(t.columns) == 6)
    cells = table.rows[1].cells
    for text, failed in [('Failure.', True), ('Fail, leakage above limit', True), ('No failure', False),
                         ('Previous test failed.', False), ('Pass/fail criteria', False), ('Accept.', False)]:
        cells[4].text, cells[5].text = 'Observation', text
        doc.save(path)
        before = path.read_bytes()
        row = evidence(lab)[key()]
        assert row['written'] and row['reported_fail'] is failed, text
        assert not (row['verified_pass'] or row['verified_fail'])
        assert path.read_bytes() == before
    assert row['review_required']  # Accept. is a separate engineering case.
    cells[5].text = 'Fail'
    for source, destination in zip(cells, table.add_row().cells, strict=True):
        destination.text = source.text
    doc.save(path)
    assert not evidence(lab)[key()]['reported_fail']


def test_accept_and_historical_wording_are_not_confirmations_or_explicit_failures(lab):
    from tests.integration.test_worksheet_batch import prepare as suggest, scope
    client = lab['client']
    scope(lab)
    ok(client.post(DRAFTS, json=edit(step_token='10(a)', result='EK500 observation', comment='Accept.')))
    ok(client.post(DRAFTS, json=edit(step_token='10(b)', result='No failures', comment='Prior report: "Fail"')))
    rows = evidence(lab)
    assert not any(item['reported_fail'] or item['verified_fail'] or item['verified_pass'] for item in rows.values())
    assert rows[key('10(a)')]['review_required']
    assert not rows[key('1')]['has_entry'] and not rows[key('1')]['review_required']


def test_pending_and_never_entered_remain_separate_from_unconfirmed_text(lab):
    client = lab['client']
    seed_signed(lab, confirm(
        result='Under review', comment='', observation='Check the specimen', outcome='pending'))
    rows = evidence(lab)
    assert rows[key()]['decision'] is None and rows[key()]['pending']
    assert rows[key()]['saved_result'] == 'Under review'
    assert rows[key()]['pending_only']
    path = original(lab)
    doc = Document(path)
    next(table for table in doc.tables if len(table.columns) == 6).rows[1].cells[4].text = 'External edit'
    doc.save(path)
    pending = evidence(lab)[key()]
    assert pending['pending'] and pending['word_state'] == 'conflict' and not pending['pending_only']
    untouched = rows[key('2', 2)]
    assert not (untouched['pending'] or untouched['has_entry'] or untouched['saved_result'])
    assert untouched['decision'] is None


def _manual_llcr_drafts(lab):
    from tests.integration.test_incremental_report_save import SAVE, snapshot, submit
    from tests.integration.test_worksheet_adoption import begin, empty

    _plan(lab, delta=True)
    # The generic fixture has a second LLCR alias. Keep Chapter 5 unambiguous.
    with lab['factory']() as db:
        db.get(ConfirmedMatrixRowModel, key('2', 2)[1]).test_item = 'Visual'
        db.commit()
    folder, _ = empty(lab)
    client = lab['client']
    begin(client)
    created = ok(client.post(SAVE, json=submit(snapshot(lab))))
    path = folder / created['state']['live']['file_name']
    basis = ok(client.get(WORD))['basis']
    for token in ('2', '6'):
        ok(client.post(DRAFTS, json=edit(step_token=token, basis=basis, observation='',
                                         result='Review sample', comment='Fail')))
    return path


def test_manual_llcr_fail_survives_combined_limits_before_and_after_save(lab):
    from tests.integration.test_incremental_report_save import SAVE, result_cells, snapshot, submit
    from tests.integration.test_worksheet_adoption import RECOVER
    from tests.integration.test_worksheet_tested import TESTED, group_command

    path = _manual_llcr_drafts(lab)
    client = lab['client']
    ok(client.post(TESTED, json=group_command(client, 0)))
    pending = evidence(lab)
    ok(client.post(SAVE, json=submit(snapshot(lab))))
    saved = evidence(lab)
    recovered = {row['step_token']: row for row in ok(client.get(RECOVER))['rows']}
    for token in ('2', '6'):
        assert result_cells(path, token) == ['Review sample', 'Fail']
        receipt = recovered[token]
        assert receipt['body_written'] and receipt['body_basis_review'] and not receipt['decision']
        for steps, written in ((saved, True), (pending, False)):
            row = steps[key(token)]
            assert (row['reported_fail'], row['written']) == (True, written)
            assert row['draft'] is not written and row['saved_result'] == 'Review sample'
            assert row['review_required'] and row['body_basis_review']
            assert row['effective_tested'] and not row['not_applicable']
            assert not (row['verified_fail'] or row['verified_pass'] or row['decision'])
    group = ok(client.get('/api/projects/P1/group-completion'))['groups'][0]
    assert group['completed'] and not group['passed']
    assert not _stored(lab).outputs[-1]['evidence'].get('worksheet_rows')

    # A further Result-only edit leaves the previously written Comment in Word.
    ok(client.post(DRAFTS, json=edit(1, step_token='2', basis=ok(client.get(WORD))['basis'],
                                     base_result='Review sample', base_comment='Fail',
                                     result='Recheck', comment='Fail', observation='')))
    row = evidence(lab)[key('2')]
    assert row['draft'] and row['written'] and row['reported_fail'] and not row['verified_fail']
    ok(client.post(DRAFTS, json=edit(2, step_token='2', basis=ok(client.get(WORD))['basis'],
                                     base_result='Review sample', base_comment='Fail',
                                     result='Review sample', comment='Fail', observation='Review again')))
    row = evidence(lab)[key('2')]
    assert row['written'] and row['reported_fail'] and not row['verified_fail']


def _word_evidence_without_drafts(lab):
    from backend.application.report_authoring.status_evidence import step_evidence

    plan = ok(lab['client'].get(PLAN))
    with lab['factory']() as db:
        service = get_report_authoring_service(db, lab['settings'])
        rows, unverified = step_evidence(service.worksheet(), service.measurement_store, plan, drafts=[])
        assert not unverified
        return rows


def test_llcr_body_receipt_remains_visible_without_a_draft_projection(lab):
    from tests.integration.test_incremental_report_save import SAVE, result_cells, snapshot, submit

    path = _manual_llcr_drafts(lab)
    before = _word_evidence_without_drafts(lab)
    ok(lab['client'].post(SAVE, json=submit(snapshot(lab))))
    after = _word_evidence_without_drafts(lab)
    for token in ('2', '6'):
        assert result_cells(path, token) == ['Review sample', 'Fail']
        assert not (before[key(token)]['reported_fail'] or before[key(token)]['written'])
        row = after[key(token)]
        assert (row['reported_fail'], row['written']) == (True, True)
        assert row['body_basis_review'] and row['review_required']
        assert not (row['decision'] or row['verified_fail'] or row['verified_pass'] or row['draft'])
        assert not row['has_entry'] and not row['saved_result']


def test_new_matrix_body_can_repeat_old_text_without_reviving_the_old_signature(lab, monkeypatch):
    from backend.application.report_authoring.status_evidence import step_evidence
    from tests.integration.test_incremental_report_save import SAVE, snapshot, submit

    _manual_llcr_drafts(lab)
    client = lab['client']
    ok(client.post(SAVE, json=submit(snapshot(lab))))
    plan = ok(client.get(PLAN))
    with lab['factory']() as db:
        service = get_report_authoring_service(db, lab['settings'])
        state = service.repository.get('P1')
        # Simulate the same group label and tokens across versions in a read-only
        # snapshot. Only Step 2 has independently authored text on the new Matrix.
        previous, current = state.outputs[-2:]
        assert current['parent_output_id'] == previous['output_id']
        texts = current['evidence']['worksheet_body']
        previous.setdefault('evidence', {})['worksheet_rows'] = [
            dict(matrix_id='old', group_id='old-group', row_id='old-row', signature='old',
                 label=r['label'], step_token=r['step_token'], result=r['result'], comment=r['comment'])
            for r in texts]
        current['evidence']['worksheet_body'] = [r for r in texts if r['step_token'] == '2']
        monkeypatch.setattr(service.repository, 'get', lambda project: state)
        rows, _ = step_evidence(service.worksheet(), service.measurement_store, plan, drafts=[])
    assert rows[key('2')]['written'] and rows[key('2')]['reported_fail']
    assert not rows[key('2')]['previous_fail']
    assert not rows[key('6')]['reported_fail']
    assert all(r['review_required'] and not r['verified_fail'] for r in (rows[key('2')], rows[key('6')]))


def test_llcr_body_receipt_only_attributes_the_edited_column_and_original_context(lab):
    from tests.integration.test_incremental_report_save import SAVE, result_cells, snapshot, submit

    path = _manual_llcr_drafts(lab)
    client = lab['client']
    doc = Document(path)
    table = next(t for t in doc.tables if len(t.columns) == 6)
    table.cell(1, 5).text = 'Fail'
    doc.save(path)
    sync(client)
    # The author accepts the existing Comment as the original and writes only Result.
    ok(client.post(DRAFTS, json=edit(1, step_token='2', basis=ok(client.get(WORD))['basis'],
                                     base_comment='Fail', result='Recheck', comment='Fail', observation='')))
    ok(client.post(SAVE, json=submit(snapshot(lab))))
    assert result_cells(path, '2') == ['Recheck', 'Fail']
    rows = _word_evidence_without_drafts(lab)
    assert rows[key('2')]['written'] and not rows[key('2')]['reported_fail']
    assert rows[key('6')]['reported_fail']

    doc = Document(path)
    methods = next(t for t in doc.tables if len(t.columns) == 4 and t.cell(0, 3).text == 'Requirement')
    methods.cell(1, 3).text = 'Changed after publication'
    doc.save(path)
    row = _word_evidence_without_drafts(lab)[key('6')]
    assert row['review_required'] and not row['written'] and not row['reported_fail']


def test_llcr_review_cannot_reuse_a_conflicting_or_ambiguous_word_row(lab):
    from tests.integration.test_incremental_report_save import SAVE, snapshot, submit

    path = _manual_llcr_drafts(lab)
    client = lab['client']
    ok(client.post(SAVE, json=submit(snapshot(lab))))
    doc = Document(path)
    table = next(t for t in doc.tables if len(t.columns) == 6)
    table.cell(1, 4).text = 'Outside edit'
    for old, new in zip(table.rows[2].cells, table.add_row().cells, strict=True):
        new.text = old.text
    doc.save(path)
    before = path.read_bytes()
    rows = evidence(lab)
    without_drafts = _word_evidence_without_drafts(lab)
    for token in ('2', '6'):
        row = rows[key(token)]
        assert row['review_required'] and row['word_state'] == 'conflict'
        assert not (row['written'] or row['reported_fail'] or row['verified_fail'] or row['verified_pass'])
        original = without_drafts[key(token)]
        assert original['review_required'] and not (original['written'] or original['reported_fail'])
    assert path.read_bytes() == before


def test_only_current_authored_draft_fields_are_reported(lab):
    client = lab['client']
    path = original(lab)
    ok(client.post(DRAFTS, json=edit(result='Fail', comment='', basis=ok(client.get(WORD))['basis'])))
    assert evidence(lab)[key()]['reported_fail']
    doc = Document(path)
    cells = next(t for t in doc.tables if len(t.columns) == 6).rows[1].cells
    cells[5].text = 'Pass'
    doc.save(path)
    row = evidence(lab)[key()]
    assert not row['reported_fail'] and row['review_required']


def _sign_failed(client, raw, index, **fields):
    view = upload(client, ('measurements.xlsx', raw))
    row = view['rows'][index]
    edits = [choice(row, verify_scope=True, reason='Verified against the recorded limit', **fields)]
    preview = ok(client.post(IMPORT + '/preview', json=command(view, edits)))
    assert preview['rows'][index]['status'] == 'fail', preview
    sign = command(preview, edits, [row['id']])
    assert ok(client.post(IMPORT + '/confirm', json=sign))['saved'] == 1


def test_dwv_and_force_failure_before_word_and_after_source_change(electrical, lab):
    force_plan(lab)
    _sign_failed(electrical, summary(final=140), 1)
    row = evidence(lab)[key('6')]
    assert row['linked'] and row['verified_fail']
    assert not (row['reported_fail'] or row['written'] or row['verified_pass'])
    _sign_failed(electrical, book(leakage=2000), 1, observation='no_breakdown')
    rows = evidence(lab)
    dwv = rows[key('2', 2)]
    assert dwv['verified_fail'] and dwv['linked'] and not dwv['reported_fail']
    old = rows[key('6')]
    assert old['previous_fail'] and old['review_required']
    assert not (old['verified_fail'] or old['verified_pass'] or old['reported_fail'])
    ok(electrical.post(DRAFTS, json=edit(1, step_token='6', result='New inspection', comment='Fail')))
    manual = evidence(lab)[key('6')]
    assert manual['reported_fail'] and manual['previous_fail'] and not manual['verified_fail']


@pytest.mark.parametrize('delta', [True, False])
def test_changed_initial_invalidates_only_its_dependents(electrical, lab, delta):
    _plan(lab, delta=delta)
    _, sign = prepare(electrical, readings(delta=delta))
    assert ok(electrical.post(IMPORT + '/confirm', json=sign))['saved'] == 2
    before = evidence(lab)
    assert before[key('2')]['verified_pass'] and before[key('6')]['verified_pass']
    upload(electrical, ('readings.xlsx', readings(delta=delta, initial=.081)))
    after = evidence(lab)
    assert not after[key('2')]['verified_pass'] and after[key('2')]['review_required']
    assert after[key('6')]['verified_pass'] is not delta
    assert after[key('6')]['review_required'] is delta


def test_cr_signature_cannot_outlive_its_evidence(electrical, lab):
    _, sign = prepare(electrical, _cr_book(lab))
    assert ok(electrical.post(IMPORT + '/confirm', json=sign))['saved'] == 1
    assert evidence(lab)[key('2')]['verified_pass']
    with lab['factory']() as db:
        from backend.application.report_authoring.measurement_sources import stored_file
        service = get_report_authoring_service(db, lab['settings'])
        source, = service.measurement_store.sources('P1')
        path = service.assets.path('P1', stored_file(source))
    assert path.is_relative_to(lab['root'])
    path.write_bytes(b'changed fixture')
    row = evidence(lab)[key('2')]
    assert row['review_required'] and not row['verified_pass']


def test_older_llcr_dataset_fail_and_unknown_replacement(lab):
    seed_llcr(lab, outcome='fail')
    before = evidence(lab)[key()]
    assert before['linked'] and before['verified_fail'] and not before['written']
    seed_llcr(lab, revision=2, outcome='not_determined')
    after = evidence(lab)[key()]
    assert after['review_required'] and not (after['verified_fail'] or after['verified_pass'])


def test_obsolete_llcr_authority_needs_review_even_before_word(lab):
    from dataclasses import replace
    from decimal import Decimal
    from backend.infrastructure.storage.repositories.result_dataset import ResultDatasetRepository
    from tests.unit.test_result_dataset_repository import _dataset

    first = seed_llcr(lab, outcome='fail')
    summary_row = replace(_dataset('invalid', 2).payload.summary_rows[0],
                          group_label=first.payload.entries[0].group_label, summary_stdev=Decimal('0.099'))
    invalid = replace(first, dataset_id='invalid', revision=2, parser_profile_version='connlab-llcr-macro-v2',
                      payload=replace(first.payload, summary_rows=(summary_row,)))
    with lab['factory']() as db:
        ResultDatasetRepository(db).create_dataset(invalid)
        db.commit()
    assert not ok(lab['client'].get(BASE + '/coverage'))['llcr_dataset']
    row = evidence(lab)[key()]
    assert row['review_required'] and row['previous_fail'] and row['linked']
    assert not (row['reported_fail'] or row['verified_fail'] or row['verified_pass'])


@pytest.mark.parametrize('samples', [[], ['SN1']])
def test_temperature_needs_sample_identity_even_when_an_outcome_was_saved(lab, samples):
    with lab['factory']() as db:
        db.get(ConfirmedMatrixRowModel, key()[1]).test_item = 'Temperature rise'
        db.commit()
    client = lab['client']
    state = ok(retain(lab, role='temperature', name='temperature.csv', content=(
        b'Ambient,I,T1\n20,100,26\n20,100,26\n20,200,45\n20,200,45\n')))
    request = dict(expected_revision=state['revision'], source_id=state['sources'][0]['source_id'],
                   kind='temperature', group_id=key()[0], row_id=key()[1], step_token='1',
                   sample_ids=samples, outcome='fail', acceptance_reason='Exceeded temperature limit',
                   temperature_selection=dict(header_row=1, start_row=2, end_row=5, ambient_column=1,
                                              current_column=2, temperature_columns=[3],
                                              thermocouples_per_sample=1, sample_count=1))
    preview = ok(client.post(BASE + '/results/preview', json=request))
    ok(client.post(BASE + '/results/confirm', json=dict(request, preview_sha256=preview['preview_sha256'])))
    row = evidence(lab)[key()]
    assert row['linked'] and row['verified_fail'] is bool(samples)
    assert row['review_required'] is not bool(samples)


def _prepared_cr(lab, outcome, *, alternative=False):
    client = lab['client']
    with lab['factory']() as db:
        test = db.get(ConfirmedMatrixRowModel, key()[1])
        test.test_item, test.condition, test.requirement = 'Contact Resistance (CR)', '100 A', '≤0.25mΩ'
        db.commit()
    path = original(lab)
    doc = Document(path)
    row = ok(client.get(PLAN))['groups'][0]['rows'][0]
    cells = next(t for t in doc.tables if len(t.columns) == 6).rows[1].cells
    cells[1].text, cells[2].text, cells[3].text = row['test'], row['requirement'], row['description']
    doc.save(path)
    sync(client)
    revision = _stored(lab).revision
    source = ok(retain(lab, revision=revision, role='cr', name='CR.csv', content=b'SN,V,I\nSN1,50,100\n'))
    state = confirm_cr(lab, source, outcome=outcome)
    row = evidence(lab)[key()]
    fact = 'not_applicable' if outcome == 'not_applicable' else f'verified_{outcome}'
    assert row[fact] and row['linked'] and not row['written']
    if alternative:
        state = confirm_cr(lab, state, outcome='pass')
    output = state['outputs'][-1]
    return path, dict(expected_revision=state['revision'], output_id=output['output_id'],
                      output_sha256=output['artifact']['sha256'], result_id=state['results'][0]['result_id'],
                      result_table=0, result_row=1, appendix_title='Appendix C: Contact resistance')


def _applied_cr(lab, outcome, *, alternative=False):
    path, request = _prepared_cr(lab, outcome, alternative=alternative)
    return path, ok(lab['client'].post(BASE + '/results/apply', json=request))


def test_stale_professional_fail_is_not_the_new_drafts_verdict(lab):
    client = lab['client']
    path, receipt = _applied_cr(lab, 'fail')
    ok(retain(lab, revision=receipt['revision'], role='cr', name='CR.csv', content=b'SN,V,I\nSN1,49,100\n'))
    _change_word_criteria(client, path)
    word = ok(client.get(WORD))
    result, comment = word['groups'][0]['rows'][0][-2:]
    assert comment == 'Fail'
    for version, text in enumerate(('Pending', 'Fail.')):
        ok(client.post(DRAFTS, json=edit(version, result='Rechecking', comment=text, observation='',
                                         basis=word['basis'], base_result=result, base_comment=comment)))
        row = evidence(lab)[key()]
        assert row['draft'] and row['body_basis_review'] and row['review_required']
        assert row['reported_fail'] is (text == 'Fail.')
        assert not (row['verified_fail'] or row['verified_pass'])


def test_applied_professional_exclusion_is_not_an_unsigned_na(lab):
    from tests.integration.test_workspace_progress import check
    _applied_cr(lab, 'not_applicable')
    group = check(lab['client'])
    assert group['status'] == 'not_applicable'
    assert group['summary']['applicable'] == 0 and group['steps'][0]['written']
    assert not group['steps'][0]['review_required'] and not group['steps'][0]['reasons']


@pytest.mark.parametrize('outcome,alternative', [('pass', False), ('fail', False), ('fail', True)])
def test_replaced_verdict_cannot_regain_authority_when_word_is_synchronized(lab, outcome, alternative):
    from tests.integration.test_worksheet_tested import TESTED, group_command
    client = lab['client']
    path, _ = _applied_cr(lab, outcome, alternative=alternative)
    ok(client.post(TESTED, json=group_command(client, 0)))
    assert evidence(lab)[key()][f'verified_{outcome}']
    doc = Document(path)
    cells = next(t for t in doc.tables if len(t.columns) == 6).rows[1].cells
    cells[4].text, cells[5].text = 'Rechecking new results', 'Pending'
    doc.save(path)
    before = path.read_bytes()
    for synchronized in (False, True):
        if synchronized:
            sync(client)
            coverage = ok(client.get(BASE + '/coverage'))['rows'][0]
            assert not coverage['applied_result_ids'] and coverage['evidence'][0]['status'] == 'available'
        row = evidence(lab)[key()]
        assert row['review_required'] and not row['verified_pass'] and not row['verified_fail']
        assert row['previous_fail'] is (outcome == 'fail') and not row['reported_fail']
        assert not ok(client.get('/api/projects/P1/group-completion'))['groups'][0]['passed']
    confirm_cr(lab, ok(client.get(BASE)), outcome='pass')
    row = evidence(lab)[key()]
    assert row['verified_pass'] and not (row['review_required'] or row['previous_fail'])
    assert path.read_bytes() == before


def test_written_retained_result_and_invalidated_source_do_not_rewrite_the_original(lab):
    client = lab['client']
    path, receipt = _applied_cr(lab, 'fail')
    before = path.read_bytes()
    assert ok(client.get(WORD))['groups'][0]['rows'][0][-1] == 'Fail'
    row = evidence(lab)[key()]
    assert row['verified_fail'] and row['linked'] and row['written'] and not row['reported_fail']
    ok(retain(lab, revision=receipt['revision'], role='cr', name='CR.csv', content=b'SN,V,I\nSN1,49,100\n'))
    row = evidence(lab)[key()]
    assert row['previous_fail'] and row['review_required']
    assert not (row['verified_fail'] or row['reported_fail'] or row['verified_pass'])
    assert path.read_bytes() == before


@pytest.mark.parametrize('other', ['fail', 'pending'])
def test_combined_ir_and_dwv_count_one_failed_step_even_with_review_pending(lab, other):
    with lab['factory']() as db:
        db.get(ConfirmedMatrixRowModel, key()[1]).test_item = 'IR & DWV'
        db.commit()
    workbook = load_workbook(BytesIO(book(value=.2, leakage=2000)))
    workbook['Group G2']['A2'] = 'Observation: breakdown'
    state = ok(retain(lab, role='evidence', name='IR-DWV.xlsx', content=_bytes(workbook)))
    route = BASE + '/electrical-workbook'
    params = dict(expected_revision=state['revision'], source_id=state['sources'][0]['source_id'])
    preview = ok(lab['client'].post(route + '/preview', json=params))
    choices = [dict(block_id=item['block_id'], group_id=key()[0], row_id=key()[1], step_token='1',
                    mapping_reason='Same set in Group G1', acceptance_reason='Reviewed source values',
                    outcome='fail' if item['metric'] == 'ir' else other,
                    breakdown_cell=next(iter(item['breakdown_sources']), ''))
               for item in preview['blocks']]
    confirmed = ok(lab['client'].post(route + '/confirm', json=dict(
        **params, preview_sha256=preview['preview_sha256'], blocks=choices, confirmed_by='Engineer')))
    assert len(confirmed['results']) == 2
    rows = evidence(lab)
    assert [k for k in rows if rows[k]['verified_fail']] == [key()]
    assert rows[key()]['review_required'] is (other == 'pending')
    assert not rows[key()]['verified_pass']


def test_report_word_readback_stays_independent_of_draft_presence(lab, monkeypatch):
    from tests.integration.test_incremental_report_save import SAVE, result_cells, snapshot, submit
    from backend.infrastructure.storage.repositories.results_worksheet import WorksheetRepository

    path = _manual_llcr_drafts(lab)
    client = lab['client']
    check = PLAN + '/check?matrix_id=cmv-1'
    assert not ok(client.get(check))['word'].get('body_receipts')
    ok(client.post(SAVE, json=submit(snapshot(lab))))
    original_rows = WorksheetRepository.rows
    initial = path.read_bytes()
    for limit in (2, 1, 0):
        # The same published report may be opened with a partial or absent draft read.
        monkeypatch.setattr(WorksheetRepository, 'rows',
                            lambda store, project, matrix: original_rows(store, project, matrix)[:limit])
        result = ok(client.get(check))
        assert len(result['drafts']['rows']) == limit
        assert not any(row.get('decision') for row in result['drafts']['rows'])
        facts = {step_key(row): row for row in result['word']['body_receipts']}
        assert facts.keys() == {key('2'), key('6')}
        current = evidence(lab)
        for token in ('2', '6'):
            assert result_cells(path, token) == ['Review sample', 'Fail']
            for field in ('written', 'body_basis_review', 'reported_fail'):
                assert facts[key(token)][field] is current[key(token)][field] is True
            assert 'decision' not in facts[key(token)]
        assert path.read_bytes() == initial

    document = Document(path)
    table = next(table for table in document.tables if len(table.columns) == 6)
    table.cell(1, 5).text = 'Human correction'
    document.save(path)
    assert not ok(client.get(check))['word'].get('body_receipts')
    sync(client)
    assert key('2') not in {step_key(row) for row in ok(client.get(check))['word'].get('body_receipts', [])}


def test_worksheet_new_text_must_not_inherit_older_receipt(lab):
    from tests.integration.test_incremental_report_save import SAVE, result_cells, snapshot, submit

    path = original(lab)
    client = lab['client']
    check = PLAN + '/check?matrix_id=cmv-1'
    ok(client.post(DRAFTS, json=edit(result='Damage', comment='Fail', observation='',
                                     basis=ok(client.get(WORD))['basis'])))
    ok(client.post(SAVE, json=submit(snapshot(lab))))
    current = ok(client.get(check))
    assert current['word']['body_receipts'][0]['draft_version'] == 1
    ok(client.post(DRAFTS, json=edit(1, result='Damage. See Figure 2.', comment='Fail', observation='',
                                     base_result='Damage', base_comment='Fail', basis=current['word']['basis'])))
    changed = ok(client.get(check))
    assert changed['drafts']['rows'][0]['word_state'] == 'outdated'
    assert result_cells(path) == ['Damage', 'Fail']
    assert 'body_receipts' not in changed['word']
    # Workspace still has a reportable original Fail in Word.
    row = evidence(lab)[key()]
    assert row['written'] and row['reported_fail'] and not row['verified_fail']
