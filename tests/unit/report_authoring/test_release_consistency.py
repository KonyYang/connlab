from copy import deepcopy
from types import SimpleNamespace

import pytest

from backend.application.report_authoring import consistency
from backend.application.report_authoring.release_consistency import ReleaseCopy, release_differences
from backend.application.report_authoring.equipment_review import release_issues
from tests.unit.report_authoring.test_equipment_review import sections, CHAMBER, MICROSCOPE


DL = 'DL-2026-12-003'


def pair():
    content = sections([MICROSCOPE, CHAMBER])
    headers = content[0]['blocks']
    for key, value in [('report_number', DL), ('title', 'CPI-500 Rec'), ('title', 'Thermal Shock Testing'),
                       ('report_date', '16/Dec/2026')]:
        headers.append(dict(header_area='first', field_key=key, text=value))
    content.append(dict(number=8, blocks=[dict(rows=[
        ['Revision Level', 'Affected Pages', 'Description', 'Revision Date'],
        ['A', 'All', 'Original Release', '16/Dec/2026']])]))
    customer = deepcopy([content[0], content[2]])
    customer[0]['blocks'][1]['text'] += '-CR'
    suffix = ' CPI-500 Rec Thermal Shock Testing Report_Rev_A.docx'
    return ReleaseCopy(DL + suffix, content), ReleaseCopy(DL + '-CR' + suffix, customer)


def test_two_line_title_and_customer_without_internal_equipment():
    internal, customer = pair()
    assert not list(release_differences(internal, customer, DL, False, True))
    customer.chapters[-1]['blocks'][0]['rows'][1][2] = 'Different release'
    customer.headers[1]['text'] = DL
    assert {i['id'] for i in release_differences(internal, customer, DL, False, True)
            if i['blocking']} == {'customer-record', 'customer-cover-id'}


def test_partial_calibration_requires_usage_within_both_periods_and_a_source():
    partial = [*CHAMBER[:3], '10-Dec-2026', '09-Dec-2027']
    item, = release_issues(sections([partial]))
    assert not item['blocking']
    class Delivery:
        authoring = SimpleNamespace(_editable=lambda *_: (SimpleNamespace(), None),
                                    _current_output=lambda *_: {})

        def preview(self, *_):
            return dict(consistency=dict(sha256='check', items=[item]), scope=dict(scope_id='scope'))
    for reason in ('ok', '2026-12-09 | certificate 32', '2026-12-15 | certificate 32', '2026-12-11 | OK'):
        with pytest.raises(ValueError, match='usage'):
            consistency.confirm(Delivery(), 'project', dict(expected_revision=1, output_id='id',
                consistency_sha256='check', decisions=[dict(id=item['id'], reason=reason)]))
    assert consistency.valid_usage(item, '2026-12-10 to 2026-12-14 | certificate 32')
