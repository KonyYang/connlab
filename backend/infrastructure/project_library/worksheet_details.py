"""Validate execution detail ownership on a detached project capture, including historical rows."""
import json
import re
from uuid import UUID

from backend.application.report_authoring.detail_outcomes import (
    detail_complete, detail_summary, evaluate_detail,
)
from backend.domain.group_progress import FINISHED_OUTCOMES


def _source_ids(rows):
    files = {s['source_id'] for record in rows.get('report_authoring_revisions', ())
             for s in json.loads(record['payload_json']).get('sources', ())}
    measurements = {'measurement-' + s['source_id'] for s in rows.get('measurement_source_revisions', ())}
    return files, measurements


def _references(item, files, measurements):
    for ref in item.get('references', ()):
        kind, key = ref['kind'], ref['id']
        if (kind == 'table' and re.fullmatch('[a-f0-9]{64}', key)
                or kind == 'figure' and key in files
                or kind == 'source' and (key in files or key in measurements)):
            if (isinstance(ref['label'], str) and isinstance(ref.get('section', ''), str)
                    and set(ref) <= {'kind', 'id', 'label', 'section'}):
                continue
        raise ValueError('An execution detail has a missing or foreign reference.')


def _validate_ordinary_history(rows, entries):
    """References to former decisions must stay on their original step, without granting credit."""
    from backend.application.report_authoring.worksheet_adoption import _cells, _digest, _signature
    from backend.application.report_authoring.ordinary_history import ordinary_confirmation
    records = {(r['matrix_id'], r['group_id'], r['row_id'], r['step_token'], r['version']):
               json.loads(r['payload_json']) for r in rows['results_worksheet_revisions']}
    receipts = {}
    for revision in rows.get('report_authoring_revisions', ()):
        state = json.loads(revision['payload_json'])
        for output in state.get('outputs', ()):
            for receipt in output.get('evidence', {}).get('worksheet_rows', ()):
                receipts[_digest([state.get('base_source_id'), receipt])] = receipt
    for key, data in entries:
        if len(key) == 3:
            key = (rows['confirmed_matrix_versions'][0]['confirmed_matrix_id'], *key)
        version = data['historical_version']
        signed = records.get((*key, version))
        if (type(version) is not int or not signed or version >= data['version'] or signed['version'] != version
                or data.get('current_execution') is not True or not signed.get('reviewed_scope')
                or not ordinary_confirmation(signed)
                or any(data.get(k) for k in ('decision', 'historical_decision', 'reviewed_scope', 'tested_confirmation'))
                or any(row.get(k) for row in (signed, data) for k in (
                    'temperature_basis', 'measurement_id', 'revocation', 'retest_review'))):
            raise ValueError('Invalid execution detail or ordinary observation history.')
        if 'detail_origin' not in data:
            if any(data.get(k) or signed.get(k) for k in ('base_result', 'base_comment')):
                raise ValueError('The original report receipt is missing.')
            continue
        receipt = receipts.get(data['detail_origin'])
        if not receipt or tuple(receipt[k] for k in ('matrix_id', 'group_id', 'row_id', 'step_token')) != key:
            raise ValueError('The original report receipt belongs to another step.')
        source = records.get((*key, receipt['version']))
        if (not source or source.get('reviewed_scope') != signed['reviewed_scope']
                or _signature(source) != receipt['signature'] or _cells(source) != _cells(signed)
                or _cells(receipt) != _cells(signed) or source['decision']['outcome'] != signed['decision']['outcome']):
            raise ValueError('The signed observation does not match the original report receipt.')


def validate_details(rows, entries, bindings, versions):
    if not entries:
        return
    history = [(key, row) for key, row in entries if 'historical_version' in row]
    if history:
        _validate_ordinary_history(rows, history)
    files, measurements = _source_ids(rows)
    owners = {}
    for key, data in entries:
        if 'execution_details' not in data:
            continue
        identity, scope = bindings[key]
        items = data['execution_details']
        # Legacy snapshots are immutable. Only an in-place current plan can
        # have older worksheet revisions bound to an earlier execution scope.
        check_scope = versions is None or data['version'] == versions[key]
        if (not isinstance(items, list) or not items or data.get('step_id') != identity
                or data.get('current_execution') is not True
                or check_scope and data.get('execution_scope_id') != scope
                or 'detail_origin' in data and not re.fullmatch('[a-f0-9]{64}', data['detail_origin'])
                or any(data.get(k) for k in ('result', 'comment', 'decision', 'measurement_id', 'temperature_basis'))):
            raise ValueError('Execution details do not match the parent step and conditions.')
        seen = set()
        for item in items:
            detail_id = item['detail_id']
            if (not isinstance(detail_id, str) or str(UUID(detail_id)) != detail_id
                    or detail_id in seen or owners.setdefault(detail_id, identity) != identity
                    or type(item['done']) is not bool or any(field in item for field in (
                        'execution_details', 'decision', 'historical_decision', 'reviewed_scope', 'signature'))
                    or not all(isinstance(item[k], str) for k in (
                        'test', 'method', 'condition', 'description', 'requirement', 'result', 'comment'))):
                raise ValueError('Invalid or duplicate execution detail.')
            seen.add(detail_id)
            _references(item, files, measurements)
            # Never let an edited packet grant a Pass, exclusion or completion.
            if item['outcome'] in FINISHED_OUTCOMES or item['outcome'] == 'not_applicable':
                if evaluate_detail(item, {}, item)['outcome'] != item['outcome']:
                    raise ValueError('An execution detail has an inconsistent outcome.')
        summary = detail_summary(items)
        if data['detail_summary'] != summary or data['done'] is not detail_complete(summary):
            raise ValueError('The execution detail summary is inconsistent.')
