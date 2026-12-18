from types import SimpleNamespace

import pytest

from backend.application.report_authoring.header import project_header_fields
from backend.infrastructure.office.report_authoring.live_workspace import official_name


@pytest.mark.parametrize('test,expected', [
    ('Thermal Shock', 'Thermal Shock Testing'),
    ('Qualification', 'Qualification Testing'),
    ('Qualification test', 'Qualification test'),
    ('Qualification Testing', 'Qualification Testing'),
    ('Current Rating and CR Testing', 'Current Rating and CR Testing'),
    ('Retest', 'Retest'),
    ('Interim Qualification Test', 'Interim Qualification Test'),
    ('Thermal Shock Retest', 'Thermal Shock Retest'),
    ('Thermal Shock Testing Report', 'Thermal Shock Testing'),
    ('CPI-500 Rec Thermal Shock', 'Thermal Shock Testing'),
    ('Test Plan Review', 'Test Plan Review'),
    ('', ''),
])
def test_title_and_first_target_come_from_the_same_project_words(test, expected):
    report = SimpleNamespace(report_number='DL-2026-12-003', product_name='CPI-500 Rec',
                             test_description=test, requestor='')
    title = f'CPI-500 Rec {expected}'.strip()
    assert project_header_fields(report)['title'] == title
    assert official_name(report) == f'DL-2026-12-003 {title} Report_Rev_A.docx'


def test_check_name_uses_actual_pair_and_treats_manual_wording_as_reviewable():
    from backend.domain.report_naming import naming_issues

    dl = 'DL-2026-09-002A'
    title = 'PBU R/A Qualification Testing'
    standard = f'{dl} PBU R-A Qualification Testing Report_Rev_B.docx'
    customer = standard.replace(dl, dl+'-CR').replace('Report_', 'Report_Customer_')
    assert not naming_issues(standard, dl, 'B', title)
    assert not naming_issues(standard.replace('PBU', 'PBU Rev. C'), dl, 'B', title.replace('PBU', 'PBU Rev. C'))
    assert not naming_issues(customer, dl, 'B', title, customer=True)
    for name in [standard.replace(dl, dl[:-1]), standard.replace('_B.', '_A.'), customer, standard.replace('_B.', '_1.'),
                 f'Old copy DL-2025-09-002 {standard}', f'{dl} Report_Rev_A (1).docx']:
        assert any(hard for _, hard in naming_issues(name, dl, 'B', title))
    for name in [standard.replace('R-A', 'modified'), 'Handwritten title.docx']:
        warnings = naming_issues(name, dl, 'B', title)
        assert warnings and not any(hard for _, hard in warnings)


def test_windows_limits_are_measured_on_the_internal_and_customer_filenames():
    from backend.domain.report_naming import named_report

    dl = 'DL-2026-12-003'
    long = '机械' * 80 + '😀' * 29
    assert long in named_report(dl, long)
    with pytest.raises(ValueError, match='Windows'):
        named_report(dl, long + '😀')
