"""Release comparison uses what the engineer wrote, independent of Matrix coverage."""
from types import SimpleNamespace

import pytest

from backend.application.report_authoring.consistency import compare
from backend.application.report_authoring.wording_scope import check_review
from tests.unit.report_authoring.test_wording_measurements import measured
from tests.unit.report_authoring.test_wording_scenarios import row


def comparison(conclusion, *, title='', purpose='', samples=(), review=None, sha='copy'):
    sections = [
        dict(number=0, blocks=[dict(kind='paragraph', field_key='title', text=title)]),
        dict(number=1, blocks=[dict(id='p', kind='paragraph', text=purpose)]),
        dict(number=2, blocks=[dict(id='c', kind='paragraph', text=conclusion)]),
        dict(number=3, blocks=[dict(kind='table', rows=[['Part #', 'Product description'], *samples],
                                    sample_grid=dict(columns=[
                                        dict(role='lot', hidden=True), dict(role='part_number'),
                                        dict(role='description')]))]),
    ]
    output = dict(artifact=dict(sha256=sha), consistency_reviews={'full': review or {}})
    return compare(SimpleNamespace(outputs=[]), output, None, None, dict(scope_id='full'), sections)


def test_product_model_in_saved_conclusion_locates_each_source_without_matrix_or_basic_information():
    result = comparison('The maximum temperature rise was ≤52.1 °C when the EK550 connectors were energized at 550 A.',
                        title='EK500 Connectors', purpose='Temperature rise test conducted on EK-500 connectors.',
                        samples=[['EK550', 'EK500 Rec.'], ['1234', 'EK500 Plug']])
    item, = result['items']
    assert item['chapter'] == 2 and item['id'].startswith('product-model-')
    assert 'EK550' in item['current'] and 'EK500' in item['proposed']
    assert all(label in item['proposed'] for label in ('Title', 'Purpose', 'Sample', '1', '2'))
    assert not item['reason'] and not item['blocking']


@pytest.mark.parametrize('text, references', [
    ('EK550 connectors', dict(title='EK500 Connectors')),
    ('EK550 connectors', dict(samples=[['P123', 'EK500 Plug']])),
    ('CPI 510 and CPI 500', dict(purpose='Testing on CPI 500 connectors')),
])
def test_product_model_review_needs_specific_support_and_expires_after_edit(text, references):
    result = comparison(text, **references)
    item, = result['items']
    reason = 'Drawing 510 Rev B | The alternate designation is confirmed by the drawing.'
    record = dict(sha256=result['sha256'], reasons={item['id']: reason})
    assert comparison(text, **references, review=record)['items'][0]['reason'] == reason
    assert not comparison(text, **references, review=record, sha='edited')['items'][0]['reason']
    for invalid in ('Checked', ' | OK', 'N/A | approved', 'AR-007 | ', 'AR-007 | OK', 'x | y',
                    'Checked | reviewed', 'Verified | OK', '已检查 | 已确认'):
        record['reasons'][item['id']] = invalid
        assert not comparison(text, **references, review=record)['items'][0]['reason']


@pytest.mark.parametrize('text, references', [
    ('EK500', dict(title='EK-500 Connectors', purpose='EK 500', samples=[['EK550', 'ek500 Plug']])),
    ('EK550', dict(title='EK500 and EK550 connectors', samples=[['123', 'EK500 plug'], ['456', 'EK550 rec.']])),
    ('EK550', dict(title='EK500/550 connectors')),
    ('CPI 500', dict(samples=[['CPI510', 'Power receptacle']])),
    ('The samples met GS-12-1234.', dict(title='GS-12-5678')),
    ('Temperature at 550 A after 48 hours.', dict(purpose='Measurements at 480 A after 72 hours.')),
    ('AT 550 A AFTER 48 HOURS.', dict(purpose='AT 480 A AFTER 72 HOURS.')),
    ('Section 12.1', dict(purpose='Section 10.1')),
    ('Tested to EIA-364 and IEC 607.', dict(title='EIA-365 and IEC 608')),
    ('Verified P/N EK550.', dict(title='EK500 Connectors')),
    ('Verified P/N. EK550.', dict(title='EK500 Connectors')),
    ('Part #: EK550.', dict(title='EK500 Connectors')),
    ('Current 40 A', dict(title='Current 20 A')),
    ('Duration 30 minutes', dict(title='Duration 20 minutes')),
    ('Force 45N', dict(title='Force 50N')),
])
def test_product_model_avoids_part_numbers_units_different_components_and_abbreviations(text, references):
    assert not comparison(text, **references)['items']


@pytest.mark.parametrize('conclusion,title', [('ek 550 connectors at 550 A', 'EK500'), ('EK550','ek 500'),
                                            ('cpi 510','CPI 500')])
def test_lowercase_spaced_models_still_need_review(conclusion, title):
    assert comparison(conclusion, title=title)['items']


def test_product_model_short_form_in_compliance_and_measurement_review(measured):
    product = 'EK-500 receptacle and plug'
    rows = [row('1', 'pass')]
    state, context, thermal = measured
    thermal[0].update(status='needs_review', group_label='A')

    def compliance(name):
        check_review(f'The {name} successfully completed the tested items and met the specified requirements.',
                     dict(rows=rows), rows, {}, SimpleNamespace(results=[]), {},
                     basis=dict(scenario='qualification', values=dict(product=product)))

    def temperature(name):
        check_review(f'The maximum temperature rise of the {name} was 21.02 °C at 480.0 A '
                     'with 60.00 °C ambient temperature.', dict(rows=thermal), thermal, {}, state, context,
                     product=product)

    for review in (compliance, temperature):
        review('EK500 connectors')
        review('EK 500')
        for different in ('EK550 connectors', 'EK500 Power', 'Old connector'):
            with pytest.raises(ValueError, match='product'):
                review(different)

    for model in ('EK500A', 'PWR 200A'):
        product = model + ' receptacle and plug'
        temperature(model + ' connectors')
