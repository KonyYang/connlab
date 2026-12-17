from dataclasses import replace
from types import SimpleNamespace

from docx import Document
import pytest

from backend.application.confirmed_matrix_test_record_preview_service import (
    ConfirmedMatrixTestRecordPreviewGroup as Group,
    ConfirmedMatrixTestRecordPreviewStep as Step,
)
from backend.application.report_authoring.consistency import compare
from backend.application.report_authoring.project_information import ProjectInformation
from backend.application.report_authoring.wording_workflow import prepare_report
from backend.application.test_report_draft_service import TestReportDraftData as Report


def report():
    step = Step(2, '2', 'Thermal Shock', '8.3', 'USCAR-2  5.6.1',
                '-40℃~125℃, 30minutes/dwell time, 100cycles', 'No damage')
    visual = Step(1, '1', 'Visual Examination', '', '', '10x magnification', 'No damage')
    group = Group('g1', '1', '17', 3, (visual, step, replace(visual, sequence=3, raw_token='3')))
    return Report('p', 'DL-2026-12-003', 'CPI-500 Rec', 'Thermal Shock',
                  'GS-12-2226 (Rev.1, 2025/12/18)', '2026-11-19', '', '', '', '', '',
                  'matrix', (group,), None, sample_condition='Acceptable')


def test_single_test_uses_two_different_clauses_without_inventing_an_edition():
    draft = prepare_report(report())
    assert 'Thermal Shock testing (Group 1)' in draft.suggested_wording
    assert 'USCAR-2 Section 5.6.1' in draft.suggested_wording
    assert 'GS-12-2226 (Rev.1, 2025/12/18) Section 8.3' in draft.suggested_wording
    assert 'Rev.7' not in draft.suggested_wording
    assert 'qualification' not in draft.suggested_wording
    manual = replace(report(), purpose_text='Retain manual text.')
    assert prepare_report(manual) == manual


def test_matching_groups_and_unresolved_or_mixed_scopes():
    r = report()
    other = replace(r.groups[0], group_key='g2', group_label='Ab')
    both = replace(r, groups=r.groups + (other,))
    assert 'Groups 1 and Ab' in prepare_report(both).suggested_wording
    changed = replace(other, steps=(replace(other.steps[1], section='9.1'),))
    assert 'Section 8.3' not in prepare_report(replace(both, groups=r.groups + (changed,))).suggested_wording
    assert 'Section 8.3' not in prepare_report(replace(both, test_description='Qualification testing')).suggested_wording
    assert 'GS-' not in prepare_report(r, basis_review='Specification conflict').suggested_wording


def test_active_application_only_and_explicit_adoption_of_real_inspection():
    from backend.application.report_authoring.project_basis import with_application
    from backend.application.report_authoring.report_facts import add_chapter_facts
    r = replace(report(), sample_rows=(SimpleNamespace(source_form_id='active'),))
    app = SimpleNamespace(form_id='active', requested_testing='Thermal Shock', reference_doc='',
                          additional_information='依据标准：GS-12-2226中的8.3 转移时间：≤ 30 s')
    old = SimpleNamespace(form_id='old', requested_testing='Other', reference_doc='GS-12-3333',
                          additional_information='')
    info = with_application(ProjectInformation(r, True, None, None, ()), [app, old])
    assert not info.basis_review
    chapters = [dict(number=n, blocks=[]) for n in (1, 3)]
    add_chapter_facts(chapters, info, None)
    notes = ' '.join(chapters[0]['fact_notes'])
    assert '30' in notes and 'USCAR' in notes
    sample = chapters[1]
    assert 'low magnification' in sample['inspection_suggestion']
    assert 'Figure' not in sample['inspection_suggestion'] and not sample['blocks']
    for condition in ('', 'Damaged', 'Not acceptable'):
        add_chapter_facts(chapters, replace(info, report=replace(r, sample_condition=condition)), None)
        assert not sample['inspection_suggestion']
    app.additional_information = '依据标准：GS-12-8888中的8.3'
    assert with_application(info, [app]).basis_review


@pytest.mark.parametrize('text', ['GS-12-2226 (Rev.2, 2025/12/18)', 'GS-12-2226 (Rev.1, 2024/12/18)',
                                  'GS-12-2226 Section 9.1', 'Thermal Shock testing (Group 9)'])
def test_narrative_mismatch_is_reviewable_without_rewriting(text):
    from backend.application.report_authoring.report_facts import add_chapter_facts
    chapter = {'number': 1, 'blocks': [{'kind': 'paragraph', 'text': text}]}
    add_chapter_facts([chapter], ProjectInformation(report(), True, None, None, ()), None)
    assert any('Chapter 1' in note for note in chapter['fact_notes'])
    assert chapter['blocks'][0]['text'] == text


def test_continuation_and_footer_ids_cannot_be_silently_accepted(tmp_path):
    doc = Document()
    doc.sections[0].different_first_page_header_footer = True
    doc.sections[0].first_page_header.paragraphs[0].text = 'Report No. DL-2026-12-003'
    head = doc.sections[0].header.paragraphs[0]
    head.text = 'Report No. DL-2026-'
    head.add_run('11-101')
    doc.sections[0].footer.paragraphs[0].text = 'DL-2025-02-054 Rev.A'
    path = tmp_path / 'mine.docx'
    doc.save(path)
    original = path.read_bytes()
    result = compare(SimpleNamespace(outputs=[]), dict(artifact={'sha256': 'a'}), path,
                     ProjectInformation(report(), True, None, None, ()), {'scope_id':'s','kind':'all'}, [])
    found = [x['current'] for x in result['items'] if x['blocking'] and x['id'].startswith('identity-')]
    assert set(found) == {'DL-2026-11-101', 'DL-2025-02-054'}
    assert path.read_bytes() == original


@pytest.mark.parametrize('text', [
    'USCAR-2 (Rev.8, February 2020) Section 5.6.1',
    'USCAR-2 (Rev.7, March 2020) Section 5.6.1',
    'USCAR-20 Section 5.6.1',
    'Thermal Shock testing (Groups 1 and 8) conducted on CPI-500 Rec.',
    'Thermal Shock testing (Group 1) conducted on EK500.',
    'Report No. DL-2026-11-101',
])
def test_precise_project_identifiers(text):
    from backend.application.report_authoring.report_facts import add_chapter_facts
    group = report().groups[0]
    step = replace(group.steps[1], method='USCAR-2 (Rev.7, 2020/02/01) 5.6.1')
    r = replace(report(), groups=(replace(group, steps=(step,)),))
    info = ProjectInformation(r, True, None, None, ())
    ch = dict(number=1, blocks=[dict(kind='paragraph', text=text)])
    add_chapter_facts([ch], info, None)
    assert any('Chapter 1' in note for note in ch['fact_notes'])
    ch['blocks'][0]['text'] = ('Related Report No. DL-2026-11-101. Thermal Shock testing (Group 1) '
                               'conducted on CPI-500 Rec connector to assess conformance to '
                               'SAE/USCAR-2 (Rev.7, February 2020) Section 5.6.1.')
    add_chapter_facts([ch], info, None)
    assert not ch['fact_notes']


def test_distinct_method_clause_and_product_clause_remain_stable_when_pattern_is_saved():
    from backend.application.report_authoring.project_basis import purpose_basis
    from backend.application.report_authoring.wording import preview_template
    r = report()
    values = purpose_basis(r)['values']
    choice = preview_template(1, prepare_report(r).suggested_wording, '', values, [])
    assert choice['scenario'] == 'test'
    assert '{{group_scope}}' in choice['text']

def test_named_manual_conclusion_may_refer_only_to_the_current_product_clause():
    from backend.application.report_authoring.conclusion_consistency import conflict
    from tests.unit.report_authoring.test_conclusion_consistency import thermal_project

    state, info, coverage = thermal_project()
    info.report = report()
    sentence = 'The CPI-500 Rec successfully completed the Thermal Shock test item per Section 8.3.'
    review = {'status': 'unreviewed'}
    assert not conflict(sentence, coverage, state, {}, info, review)
    assert conflict(sentence.replace('8.3', '5.6.1'), coverage, state, {}, info, review)
    info.basis_review = 'Unresolved discrepancy.'
    assert conflict(sentence, coverage, state, {}, info, review)


def test_explicit_preference_precedes_full_citation_then_general_history():
    from backend.application.report_authoring.project_basis import purpose_basis
    from backend.application.report_authoring.wording import choose, seed_templates

    facts, options = purpose_basis(report()), seed_templates(1)
    old = next(option for option in options if option['id'] == 'seed-p02')
    old['uses'] = 20
    assert choose(facts, options)['selected_id'] == 'seed-p-method'
    old['preferred'] = True
    assert choose(facts, options)['selected_id'] == old['id']
