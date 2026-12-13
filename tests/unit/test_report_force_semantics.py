"""Exercise Matrix identity, result adoption and actual Word cells on isolated reports."""
from dataclasses import replace
from io import BytesIO

from docx import Document
import pytest

from backend.application.report_authoring.conclusion_draft import conclusion_draft
from backend.application.report_authoring.force_adoption import keep_word, write_selected
from backend.application.report_authoring.word_verdicts import expected_verdict, restore
from backend.domain.report_authoring import ReportAuthoringConflict
from backend.infrastructure.office.report_authoring.batch_document import ReportBatchDocument
from tests.unit.test_report_force_workbook import lab, report, review, select, source, workbook, write_request


def steps(lab, item):
    for step in lab.project_context('project')['steps']:
        step['test_item'] = item
    doc = report()
    for row in doc.tables[0].rows[1:]:
        row.cells[1].text = item
    return doc


@pytest.mark.parametrize('item', ['Mis-mating', 'Mis mating', 'Mis‑mating', 'Mismating', 'wrong group'])
def test_incompatible_step_is_never_a_force_candidate_even_without_alternatives(lab, item):
    if item == 'wrong group':
        for row in lab.project_context('project')['steps']:
            row['group_label'] = '4'
    else:
        steps(lab, item)
    request = dict(source_id=source(lab, 'mechanical', 'force.xlsx', workbook()),
                   expected_revision=lab.repository.state.revision)
    preview = lab.force_workbook.preview('project', request)
    component = preview['components'][0]
    assert not component['candidates']
    choice = dict(key=component['key'], group_id='g', row_id='force', step_token='5',
                  precision=1, bounded=False, limit='15', basis='Test requirement')
    with pytest.raises(ValueError, match='Group and Step'):
        lab.force_workbook.confirm('project', dict(request, preview_sha256=preview['preview_sha256'],
            selections=[choice], confirmed_by='Engineer'))
    assert not lab.repository.state.results


def test_word_single_direction_cannot_receive_a_paired_force_result(lab, tmp_path):
    first = review(lab)[0]
    doc = report()
    doc.tables[0].cell(1, 1).text = 'Mating force'
    original = tmp_path / 'single.docx'
    doc.save(original)
    plan = ReportBatchDocument().preview(original, fact_replacements=[], photos=[],
                                        results=[{'result': first}])
    assert not plan['ready']


def test_historical_incomplete_pass_is_neither_adopted_nor_restored(lab):
    first = review(lab)[0]
    state = select(lab, report())
    state = write_selected(lab, 'project', write_request(state, result_ids=[first['result_id']]))
    _, raw = lab.output_content('project', state.outputs[-1]['output_id'])
    doc = Document(BytesIO(raw))
    doc.tables[0].cell(1, 3).text = 'Fail'
    state.outputs[-1]['evidence']['written_verdicts'][0]['expected'] = 'Pass'
    reopened = select(lab, doc)
    diff, = reopened.outputs[-1]['evidence']['word_verdicts']
    assert diff['expected'] == 'Pending'
    # An older installation also could have frozen the incorrect Pass as a restoration choice.
    diff.update(expected='Pass')
    with pytest.raises(ReportAuthoringConflict, match='force'):
        restore(lab, 'project', write_request(reopened, result_id=diff['result_id'],
                                              actual='Fail', confirmed_by='Engineer'))
    assert lab.repository.state == reopened


def test_inconsistent_direction_outcomes_cannot_be_ready(lab):
    first, second = review(lab)[:2]
    pair = (first, {**second, 'outcome': 'not_applicable'})
    lab.repository.state = replace(lab.repository.state, results=pair)
    assert expected_verdict(pair) == 'Pending'
    assert lab.coverage('project')['rows'][0]['status'] == 'needs_review'


def test_deleted_direction_cannot_be_kept_or_supply_a_pass_restoration(lab):
    first, second = review(lab)[:2]
    ids = [first['result_id'], second['result_id']]
    state = write_selected(lab, 'project', write_request(select(lab, report()), result_ids=ids))
    _, raw = lab.output_content('project', state.outputs[-1]['output_id'])
    edited = Document(BytesIO(raw))
    edited.tables[0].cell(1, 2).paragraphs[1].text = ''
    edited.tables[0].cell(1, 3).text = 'Fail'
    reopened = select(lab, edited)
    evidence = reopened.outputs[-1]['evidence']
    verdict, = evidence['word_verdicts']
    assert verdict['expected'] == 'Pending'
    missing = next(item for item in evidence['force_reconciliation'] if item['result_id'] == ids[1])
    assert missing['actual'] == ''
    with pytest.raises(ValueError, match='missing'):
        keep_word(lab, 'project', write_request(reopened, result_id=ids[1], actual='', confirmed_by='Engineer'))
    verdict.update(expected='Pass')
    with pytest.raises(ReportAuthoringConflict, match='force'):
        restore(lab, 'project', write_request(reopened, result_id=verdict['result_id'],
                                              actual='Fail', confirmed_by='Engineer'))
    assert lab.repository.state == reopened


def test_retained_manual_direction_cannot_auto_grade_a_later_update(lab):
    first, second = review(lab)[:2]
    ids = [first['result_id'], second['result_id']]
    state = write_selected(lab, 'project', write_request(select(lab, report()), result_ids=ids))
    _, raw = lab.output_content('project', state.outputs[-1]['output_id'])
    edited = Document(BytesIO(raw))
    cell = edited.tables[0].cell(1, 2)
    cell.paragraphs[0].text = 'Maximum mating force: 11.0 kgf'
    manual = 'Minimum un-mating force: 1.1 kgf'
    cell.paragraphs[1].text = manual
    reopened = select(lab, edited)
    kept = keep_word(lab, 'project', write_request(reopened, result_id=ids[1], actual=manual, confirmed_by='Engineer'))
    updated = write_selected(lab, 'project', write_request(kept, result_ids=[ids[0]]))
    _, raw = lab.output_content('project', updated.outputs[-1]['output_id'])
    doc = Document(BytesIO(raw))
    assert manual in doc.tables[0].cell(1, 2).text
    assert doc.tables[0].cell(1, 3).text == 'Pending'


def test_mis_mating_keeps_observation_table_without_inheriting_its_pass(lab):
    from tests.integration.test_report_semantic_results_api import qualitative_package
    from tests.unit.test_report_tools_package import service

    steps(lab, 'Mis-mating')
    lab.tools_packages = service()
    name, content = qualitative_package()
    sid = source(lab, 'tools_result_package', name, content)
    entry = lab.tools_packages.inspect(content)['entries'][0]
    request = dict(expected_revision=lab.repository.state.revision, kind='mechanical_qualitative',
                   source_id=sid, package_entry_id=entry['entry_id'], source_project_confirmed=True,
                   outcome='pending', acceptance_reason='',
                   group_id='g', row_id='force', step_token='5', confirmed_by='QA')
    preview = lab.preview_result('project', request)
    assert preview['data']['tables'][0]['results'] == [['Pass']]
    assert preview['outcome'] == 'pending'


@pytest.mark.parametrize('label,index', [('Mating force', 0), ('Un-mating force', 1)])
def test_generic_single_direction_does_not_erase_manual_notes(lab, label, index):
    fields = force_inputs(lab, False)[index]
    doc = steps(lab, label)
    doc.tables[0].cell(1, 2).text = 'Reference fixture note'
    doc.tables[0].cell(1, 3).text = 'Keep engineering note'
    select(lab, doc)
    req = dict(**fields, expected_revision=lab.repository.state.revision, kind='mechanical',
               outcome='pass', acceptance_reason='Reviewed', group_id='g', row_id='force',
               step_token='5', confirmed_by='QA')
    preview = lab.preview_result('project', req)
    state = lab.confirm_result('project', {**req, 'preview_sha256': preview['preview_sha256']})
    state = lab.apply_result('project', dict(expected_revision=state.revision,
        output_id=state.outputs[-1]['output_id'], output_sha256=state.outputs[-1]['artifact']['sha256'],
        result_id=state.results[-1]['result_id'], result_table=0, result_row=1, appendix_table=None,
        appendix_title='Appendix A'))
    _, content = lab.output_content('project', state.outputs[-1]['output_id'])
    table = Document(BytesIO(content)).tables[0]
    assert 'Reference fixture note' in table.cell(1, 2).text
    assert table.cell(1, 3).text.splitlines() == ['Keep engineering note', 'Pass']
    assert lab.coverage('project')['rows'][0]['status'] == 'ready'


def test_stale_mis_mating_result_is_not_reused_or_written(lab, tmp_path):
    old = review(lab)[0]
    doc = steps(lab, 'Mis-mating')
    # Historical entries created by the old, overly broad matcher.
    retained = {**old, 'target': {**old['target'], 'test_item': 'Mis-mating'}}
    lab.repository.state = replace(lab.repository.state, results=(retained,))
    state = select(lab, doc)
    assert expected_verdict([retained]) == 'Pending'
    assert not lab.coverage('project')['rows'][0]['usable_result_ids']
    with pytest.raises(ValueError, match='force'):
        write_selected(lab, 'project', write_request(state, result_ids=[retained['result_id']]))
    original = tmp_path / 'original.docx'
    doc.save(original)
    plan = ReportBatchDocument().preview(original, fact_replacements=[], photos=[],
                                        results=[{'result': retained}])
    assert not plan['ready']


@pytest.mark.parametrize('label', ['Mating/Withdraw force', 'Mating and Withdrawal force',
                                   'Insertion/Withdrawal Force', 'MF / UMF'])
def test_both_directions_required_in_coverage_preview_and_written_word(lab, tmp_path, label):
    doc = steps(lab, label)
    first, second = review(lab)[:2]
    assert expected_verdict([first]) == 'Pending'
    lab.repository.state = replace(lab.repository.state, results=(first,))
    assert lab.coverage('project')['rows'][0]['status'] == 'needs_review'
    lab.repository.state = replace(lab.repository.state, results=(first, second))
    original = tmp_path / 'original.docx'
    doc.save(original)
    writer = ReportBatchDocument()
    for results, verdict in [([first], 'Pending'), ([first, second], 'Pass'),
                             ([first, {**second, 'outcome': 'fail'}], 'Fail')]:
        args = dict(fact_replacements=[], photos=[], results=[{'result': v} for v in results])
        plan = writer.preview(original, **args)
        assert plan['ready'], plan['conflicts']
        assert {r['new_comment'] for r in plan['results']} == {verdict}
        out = tmp_path / f'{verdict}.docx'
        writer.update(original, out, plan, **args)
        assert Document(out).tables[0].cell(1, 3).text == verdict
    state = select(lab, doc)
    for result, verdict in [(first, 'Pending'), (second, 'Pass')]:
        state = write_selected(lab, 'project', write_request(state, result_ids=[result['result_id']]))
        _, content = lab.output_content('project', state.outputs[-1]['output_id'])
        assert Document(BytesIO(content)).tables[0].cell(1, 3).text == verdict
        assert (lab.coverage('project')['rows'][0]['status'] == 'ready') == (verdict == 'Pass')


def force_inputs(lab, via_tools):
    if via_tools:
        from tests.unit.test_report_tools_package import analyze_folder, instrument_pdf, service, workbook_bytes
        lab.tools_packages = service()
        lab.tools_packages.mechanical_renderer = workbook_bytes
        raw = instrument_pdf(['DL-2026-07-115', 'MF UMF Fmax', '72 1 107 -310 107 15.2', '73 1 109 -330 109 16.2'])
        files = [('Test results/mating.pdf', raw)]
        analysis = analyze_folder(files)
        section = analysis['sections'][0]
        plan = {'project': analysis['project'], 'sections': {section['id']: {
            'rows': [{'curve': '72', 'sample': '#1', 'colour': 'Orange', 'part': ''},
                     {'curve': '73', 'sample': '#1', 'colour': 'Black', 'part': ''}],
            'withdraw_magnitude': True}}}
        name, content = lab.tools_packages.export_mechanical(files, plan)
        sid = source(lab, 'tools_result_package', name, content)
        return [dict(source_id=sid, package_entry_id=e['entry_id'])
                for e in lab.tools_packages.inspect(content)['entries']]
    sid = source(lab, 'mechanical', 'force.csv', b'SN,MF,UMF\nSN1,107,310\nSN2,109,330\n')
    return [dict(source_id=sid, sheet_name='', start_row=2, end_row=3, unit='N', measurement_kind='peak',
                 columns={'sample':1, 'value':col}, test_type=direction)
            for col, direction in [(2, 'mating'), (3, 'unmating')]]


@pytest.mark.parametrize('via_tools', [True, False])
def test_generic_result_preserves_both_sources_and_rejects_wrong_step(lab, via_tools):
    first, second = force_inputs(lab, via_tools)

    def request(fields):
        return dict(**fields, expected_revision=lab.repository.state.revision, kind='mechanical', outcome='pass',
                    acceptance_reason='Reviewed', group_id='g', row_id='force', step_token='5', confirmed_by='QA')

    steps(lab, 'Mis-mating')
    with pytest.raises(ValueError, match='force'):
        lab.preview_result('project', request(first))
    doc = steps(lab, 'Mating/Withdraw force')
    select(lab, doc)
    for fields, verdict, suffix in [(first, 'Pending', 'A'), (second, 'Pass', 'B')]:
        req = request(fields)
        preview = lab.preview_result('project', req)
        state = lab.confirm_result('project', {**req, 'preview_sha256': preview['preview_sha256']})
        state = lab.apply_result('project', dict(expected_revision=state.revision,
            output_id=state.outputs[-1]['output_id'], output_sha256=state.outputs[-1]['artifact']['sha256'],
            result_id=state.results[-1]['result_id'], result_table=0, result_row=1, appendix_table=None,
            appendix_title='Appendix ' + suffix))
        _, content = lab.output_content('project', state.outputs[-1]['output_id'])
        result = Document(BytesIO(content))
        assert result.tables[0].cell(1, 3).text == verdict
        row = lab.coverage('project')['rows'][0]
        assert (row['status'] == 'ready') == (verdict == 'Pass')
        draft = conclusion_draft([row], [row])
        assert ('met the requirements' in draft) == (verdict == 'Pass')
    assert '107' in result.tables[0].cell(1, 2).text and '310' in result.tables[0].cell(1, 2).text
    assert len(row['applied_result_ids']) == 2
    assert sum(p.text.startswith('Appendix ') for p in result.paragraphs) == 2
    cell = result.tables[0].cell(1, 2)
    withdrawal = next(p for p in cell.paragraphs if '310' in p.text)
    withdrawal._p.getparent().remove(withdrawal._p)
    result.tables[0].cell(1, 3).text = 'Pending'
    reopened = select(lab, result)
    ledger = reopened.outputs[-1]['evidence']
    missing = next(r for r in ledger['electrical_reconciliation'] if r['direction'] == 'unmating')
    assert not missing['actual']
    assert not ledger['word_verdicts']
