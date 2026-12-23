from copy import deepcopy

import pytest

from backend.domain.report_authoring import ReportAuthoringConflict
from backend.infrastructure.files.generation_journal import fingerprint
from backend.infrastructure.files.report_revision_archive_receipt import (
    begin_revision_archive, pending_revision_archive, revision_archive_journal,
)


@pytest.fixture
def receipt():
    plan = {
        'expected_revision': 4, 'output_id': 'current', 'prior_output_id': 'previous',
        'prior_file_name': 'DL-2026-11-001 Report_Rev_A.docx',
        'prior_facts': {'sha256': 'c' * 64, 'identity': [2, 3, 4, 5]},
        'revision_level': 'B', 'prior_level': 'A', 'index': 1,
        'binding': {'relative_path': 'DL-2026-11-001 Report_Rev_B.docx',
                    'folder_identity': [1, 2], 'dl_number': 'DL-2026-11-001'},
        'authority_sha256': 'a' * 64, 'receipts': [],
        'files': [{'role': 'internal', 'file_name': 'DL-2026-11-001 Report_Rev_B.docx',
                   'identity': [2, 5, 8, 10], 'sha256': 'b' * 64}],
    }
    return _seal(plan)


def _seal(plan):
    plan.pop('preview_sha256', None)
    token = fingerprint(plan)
    plan['preview_sha256'] = token
    return {'project_id': 'P1', 'version': 1, 'operation_id': token[:32], 'effects': {},
            'kind': 'report_revision_archive', 'status': 'moving', 'plan': plan}


def test_valid_receipt_blocks_second_intent_and_completed_receipt_is_inactive(tmp_path, receipt):
    journal = revision_archive_journal(tmp_path)
    begin_revision_archive(journal, receipt)
    assert pending_revision_archive(journal, 'P1') == receipt
    with pytest.raises(ReportAuthoringConflict, match='Recover the unfinished'):
        begin_revision_archive(journal, receipt)
    journal.save({**receipt, 'status': 'completed'})
    assert pending_revision_archive(journal, 'P1') is None


@pytest.mark.parametrize('corruption', ['digest', 'missing', 'path', 'identity', 'role'])
def test_recovery_refuses_malformed_intent(tmp_path, receipt, corruption):
    plan = deepcopy(receipt['plan'])
    if corruption == 'digest':
        damaged = {**receipt, 'operation_id': 'd' * 32}
    else:
        if corruption == 'missing':
            del plan['prior_facts']
        elif corruption == 'path':
            plan['files'][0]['file_name'] = '../outside.docx'
            plan['binding']['relative_path'] = '../outside.docx'
        elif corruption == 'identity':
            plan['files'][0]['identity'] = [2, 'wrong', 8, 10]
        else:
            plan['files'][0]['role'] = 'unknown'
        damaged = _seal(plan)
    journal = revision_archive_journal(tmp_path)
    journal.save(damaged)  # Generic envelope is valid; the archive receipt must still refuse it.
    with pytest.raises(ReportAuthoringConflict, match='archive recovery state is invalid'):
        pending_revision_archive(journal, 'P1')
