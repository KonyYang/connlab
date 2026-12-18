"""Compare actual report identifiers to the current Chapter 8 level on each copy."""
import pytest

from backend.application.report_authoring.header import report_number_matches
from backend.application.report_authoring.release_consistency import ReleaseCopy, release_differences
from backend.infrastructure.office.customer_report_document_gateway import _customer_report_number
from tests.unit.report_authoring.test_release_consistency import DL, pair


def issues(copies):
    return {issue['id'] for issue in release_differences(*copies, DL, False, True) if issue['blocking']}


@pytest.mark.parametrize('suffix', [' Revision A', ' Rev_A', ' rev-a', ' REVISION : A', '_Rev_A', ' | Rev_A', ' / Rev-A'])
def test_matching_numbers_on_both_copies_and_customer_conversion(suffix):
    copies = pair()
    for doc in copies:
        number = doc.first('report_number') + suffix
        doc.headers[1]['text'] = number
        doc.chapters[0]['blocks'].append(dict(header_area='continuation', text='Report No. ' + number))
    assert not issues(copies)
    assert report_number_matches(DL + suffix, DL)
    customer = DL + '-CR' + suffix
    assert _customer_report_number(DL + suffix) == customer
    assert _customer_report_number(customer) == customer


@pytest.mark.parametrize('suffix', [' Rev_B', ' Rev-B', ' Rev. 2', ' Revision B', ' Rev. A1',
                                    ' Rev. A.2', ' Rev. A Rev-B', '_Rev_B', ' Rev.', ' Revision', ' Rev. A-2'])
@pytest.mark.parametrize('customer', [False, True])
def test_explicit_conflict_never_degrades_to_an_unversioned_number(suffix, customer):
    copies = pair()
    doc = copies[customer]
    number = doc.first('report_number') + suffix
    doc.headers[1]['text'] = number
    doc.chapters[0]['blocks'].append(dict(header_area='continuation', text='Report No. ' + number))
    prefix = 'customer-' if customer else ''
    assert issues(copies) == {prefix + 'cover-id', prefix + 'continuation-id'}


@pytest.mark.parametrize('reference', ['Previous report No.', 'Supersedes', 'Reference:', 'Reference: Report No.',
                                       'Related report', 'Previous revision:', 'Reference to previous report no.'])
def test_other_report_reference_does_not_hide_a_later_current_conflict(reference):
    copies = pair()
    blocks = copies[0].chapters[0]['blocks']
    blocks.append(dict(header_area='continuation', text=f'{reference} DL-2025-01-123 Rev. D | Report No. {DL}'))
    assert not issues(copies)
    blocks[-1]['text'] += ' Revision B'
    assert issues(copies) == {'continuation-id'}


@pytest.mark.parametrize('suffix', [' | Rev_B', ' / Rev-B', ' | Rev. 2', ' [Rev_B]'])
def test_separated_continuation_level_must_match_even_before_a_historical_reference(suffix):
    copies = pair()
    blocks = copies[0].chapters[0]['blocks']
    history = '(previous revision: DL-2025-01-123 Rev. D)'
    blocks.append(dict(header_area='continuation', text=f'Report No. {DL}{suffix} {history}'))
    assert issues(copies) == {'continuation-id'}
    blocks[-1]['text'] = f'Report No. {DL} {history}'
    assert not issues(copies)
    blocks[-1]['text'] = f'Report No. {DL}{suffix}'
    assert issues(copies) == {'continuation-id'}


@pytest.mark.parametrize('marker', ['Revision B', 'REV-B', 'Rev_B', 'rev. B'])
def test_chapter_8_controls_both_filenames_and_headers_not_product_revision(marker):
    copies = []
    for original in pair():
        original.chapters[-1]['blocks'][0]['rows'].append(['B', 'All', 'Correction', '16/Dec/2026'])
        number = original.first('report_number') + ' ' + marker
        original.headers[1]['text'] = number
        original.chapters[0]['blocks'].append(dict(header_area='continuation', text='Report No. ' + number))
        name = original.name.replace('CPI', 'Housing Rev. C CPI').replace('_Rev_A', ' ' + marker)
        copies.append(ReleaseCopy(name, original.chapters))
    assert not issues(copies)
    copies[1] = ReleaseCopy(copies[1].name.replace(marker, 'Revision A'), copies[1].chapters)
    assert issues(copies) == {'customer-name-0'}


@pytest.mark.parametrize('suffix', [' Rev. A.2', ' RevA1', ' RevB', ' Rev. A-2', ' Rev_A_Rev_B'])
def test_explicit_filename_conflict_is_blocking(suffix):
    internal, customer = pair()
    changed = ReleaseCopy(internal.name.replace('_Rev_A', suffix), internal.chapters)
    assert issues([changed, customer]) == {'name-0'}


def test_explicit_manual_filename_is_reviewable_but_cannot_become_a_revision_target():
    from backend.domain.report_authoring import report_file_at_revision, report_file_revision
    from backend.domain.report_naming import naming_issues

    name = f'{DL} Product Rev. B Thermal Shock Testing Report Revision A.docx'
    assert not any(hard for _, hard in naming_issues(name, DL, 'A'))
    assert report_file_revision(name) is None
    with pytest.raises(ValueError):
        report_file_at_revision(name, 'B')
