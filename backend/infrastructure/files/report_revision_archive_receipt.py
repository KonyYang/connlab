"""Durable intent for moving an unissued report out of the current workspace."""

import re

from backend.domain.report_authoring import ReportAuthoringConflict
from backend.infrastructure.files.generation_journal import GenerationJournal, fingerprint
from backend.infrastructure.files.report_delivery_receipt import safe_path


_HASH = re.compile(r'[a-f0-9]{64}\Z')
_LEVEL = re.compile(r'[A-Z]+\Z')
_PLAN_FIELDS = {'expected_revision', 'output_id', 'prior_output_id', 'prior_file_name', 'prior_facts',
                'revision_level', 'prior_level', 'binding', 'authority_sha256', 'files', 'index',
                'receipts', 'preview_sha256'}


def _sha(value):
    return isinstance(value, str) and _HASH.fullmatch(value) is not None


def _word(value):
    return (isinstance(value, str) and len(value) > 5 and value.casefold().endswith('.docx')
            and not any(char in '/\\:<>"|?*' or ord(char) < 32 for char in value))


def _integer(value):
    return type(value) is int and value >= 0


def _facts(value):
    identity = value.get('identity') if isinstance(value, dict) else None
    return (isinstance(identity, list) and len(identity) == 4 and all(_integer(item) for item in identity)
            and identity[1] > 0 and _sha(value.get('sha256')))


def _valid_plan(receipt):
    plan = receipt.get('plan')
    if not isinstance(plan, dict) or plan.keys() != _PLAN_FIELDS:
        return False
    token = plan['preview_sha256']
    if (not _sha(token) or receipt.get('operation_id') != token[:32]
            or fingerprint({k: v for k, v in plan.items() if k != 'preview_sha256'}) != token):
        return False
    files = plan['files']
    if (not isinstance(files, list) or not all(isinstance(item, dict)
            and set(item) == {'role', 'file_name', 'sha256', 'identity'}
            and _word(item['file_name']) and _facts(item) for item in files)
            or [item['role'] for item in files] not in (['internal'], ['internal', 'customer'])):
        return False
    binding = plan['binding']
    if (not isinstance(binding, dict) or set(binding) != {'relative_path', 'folder_identity', 'dl_number'}
            or binding['relative_path'] != files[0]['file_name']
            or not isinstance(binding['folder_identity'], list)
            or not isinstance(binding['dl_number'], str)
            or not re.fullmatch(r'[A-Za-z0-9-]+', binding['dl_number'])):
        return False
    return (_integer(plan['expected_revision']) and _integer(plan['index']) and plan['index'] > 0
            and all(isinstance(plan[key], str) and plan[key] for key in ('output_id', 'prior_output_id'))
            and all(isinstance(plan[key], str) and _LEVEL.fullmatch(plan[key]) for key in ('revision_level', 'prior_level'))
            and _word(plan['prior_file_name']) and _facts(plan['prior_facts']) and _sha(plan['authority_sha256'])
            and len({item['file_name'].casefold() for item in files} | {plan['prior_file_name'].casefold()}) == len(files) + 1
            and isinstance(plan['receipts'], list) and all(isinstance(item, str) for item in plan['receipts']))


def revision_archive_journal(data_dir):
    return GenerationJournal(data_dir / 'report_revision_archive')


def pending_revision_archive(journal, project_id):
    if journal is None:
        return None
    safe_path(journal.project_path(project_id) / 'operation.json')
    receipt = journal.read(project_id)
    if receipt is None:
        return None
    if (receipt.get('kind') != 'report_revision_archive'
            or receipt.get('status') not in {'moving', 'completed'}
            or not _valid_plan(receipt)):
        raise ReportAuthoringConflict('Revision archive recovery state is invalid. Keep the project files intact.')
    return receipt if receipt['status'] == 'moving' else None


def require_report_revision_archive_clear(data_dir, project_id):
    try:
        pending = pending_revision_archive(revision_archive_journal(data_dir), project_id)
    except (ValueError, OSError, RuntimeError) as exc:
        raise ReportAuthoringConflict('Revision archive recovery state cannot be read. Keep the report files for recovery.') from exc
    if pending is not None:
        raise ReportAuthoringConflict('A revision archive is unfinished. Reload Report Workbench to recover it before continuing.')


def begin_revision_archive(journal, receipt):
    if not _valid_plan(receipt):
        raise ReportAuthoringConflict('The reviewed revision archive intent is invalid. No file was moved.')
    if pending_revision_archive(journal, receipt['project_id']) is not None:
        raise ReportAuthoringConflict('Recover the unfinished revision archive before starting another.')
    journal.save(receipt)
