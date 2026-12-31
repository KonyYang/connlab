"""Identity of a managed link must survive numbering, not a new stage or another file."""
from types import SimpleNamespace

import pytest

from backend.application.report_authoring.detail_outcomes import output_values
from backend.application.report_authoring.detail_references import catalog, refresh_references


def content(title):
    return dict(blocks=[dict(kind='paragraph', text=title),
                        dict(kind='table', rows=[['Test', 'Value'], ['Rise', '12']])])


def state(*titles):
    return SimpleNamespace(live={'content': {'chapters': [content(label) for label in titles]}},
                           sources=[], outputs=[], project_id='P1')


def test_reference_follows_renumbering_but_not_a_different_stage_or_an_ambiguous_table():
    table, = catalog(state('Table 6: Initial'), None)
    current = state('Table 7: Initial')
    service = SimpleNamespace(measurement_store=None, repository=SimpleNamespace(get=lambda project: current))
    item = dict(references=[table], done=True, result='', comment='Refer', outcome='refer')
    row = dict(execution_details=[item])
    refresh_references(SimpleNamespace(authoring=service), 'P1', [row])
    assert row['done'] and output_values(item) == ('Table 7', 'Refer')
    assert not catalog(state('Table 6: Initial', 'Table 7: Initial'), None)
    current = state('Table 7: After cycling')
    refresh_references(SimpleNamespace(authoring=service), 'P1', [row])
    assert not row['done'] and item['outcome'] == 'review' and item['issue']


@pytest.mark.parametrize(('manual', 'label'), [('Table 60', 'Table 6'), ('Fig. 10', 'Fig. 1')])
def test_manual_reference_cannot_hide_a_different_link(manual, label):
    item = dict(references=[dict(kind='table', label=label)], done=True, outcome='refer',
                result='See ' + manual, comment='Ref.')
    assert output_values(item) == ('See ' + manual + '\n' + label, 'Ref.')
    assert output_values(dict(item, result='See ' + label)) == ('See ' + label, 'Ref.')
