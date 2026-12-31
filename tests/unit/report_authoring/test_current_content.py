"""Latest editable content must retain evidence without re-reading prior documents."""
from types import SimpleNamespace
from dataclasses import dataclass

from backend.application.report_authoring.document_review import _region_history
from backend.application.report_authoring.internal_content import current_record
from backend.application.report_authoring.llcr_projection import applied_dataset_evidence, coverage_adoption
from backend.application.report_authoring.photo_evidence import active_photos
from backend.application.report_authoring.service import ReportAuthoringService


def _save(previous, operation='chapter_update', *, results=(), **evidence):
    edit = dict(operation=operation, evidence=evidence, output_id='next')
    return current_record(SimpleNamespace(outputs=(previous, edit), results=results))


def test_region_moves_and_two_photo_groups_keep_their_own_source():
    before = dict(operation='photo_replacement', output_id='first',
                  region_decisions=[dict(region_id='word/document.xml:2', decision='protect')],
                  evidence=dict(assignments=[dict(slot_id='s1', group_id='G', source_id='source')],
                                result_group=dict(group_id='G', matrix_id='M')))
    saved = _save(before, paragraph_remap={'2': 4}, photo_slot_remap={'s1': 's3'},
                  assignments=[dict(slot_id='s2', group_id='H', source_id='other')],
                  result_group=dict(group_id='H', matrix_id='M2'))
    saved = _save(saved, chapter=1)
    assert _region_history([saved])[0]['word/document.xml:4']['decision'] == 'protect'
    photos = active_photos([saved])
    assert photos['s3'][2] == 'M' and photos['s3'][0]['slot_id'] == 's3'
    assert photos['s2'][2] == 'M2'


def test_active_temperature_credit_can_be_replaced_without_losing_its_disclosure():
    key = dict(group_id='G', row_id='R', step_token='2')
    results = (dict(result_id='t', kind='temperature', target=key),)
    first = dict(operation='result_update', evidence=dict(result_id='t'))
    current = _save(first, chapter=1, results=results)
    state = SimpleNamespace(results=results, outputs=(current,))
    assert ReportAuthoringService.active_result_ids(state) == ['t']
    replaced = _save(current, 'incremental_save', worksheet_body=[key], results=results)
    state.outputs = (_save(replaced, chapter=2, results=results),)
    assert ReportAuthoringService.active_result_ids(state) == []
    assert ReportAuthoringService.active_result_ids(state, include_retained_regions=True) == ['t']


@dataclass
class _Dataset:
    dataset_id: str
    payload: dict


def test_current_dataset_credits_only_untouched_steps():
    key = dict(group_id='G', row_id='R', step_token='2')
    dataset = _Dataset('L', dict(entries=[]))
    first = dict(operation='llcr_update', evidence=dict(dataset_revision_id='L', llcr_dataset_sha256=None))
    saved = _save(first, chapter=1)
    assert applied_dataset_evidence([saved])['dataset_id'] == 'L'
    saved = _save(saved, 'incremental_save', worksheet_body=[key])
    state = SimpleNamespace(results=(), outputs=(_save(saved, chapter=4),))
    projected = [dict(result_id='x', target=key), dict(result_id='y', target=dict(key, step_token='3'))]
    adopted, _ = coverage_adoption(state, dataset, [], projected)
    assert set(adopted) == {'y'}
