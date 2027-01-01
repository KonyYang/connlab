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


def validate_details(rows, entries, bindings, versions):
    if not entries:
        return
    files, measurements = _source_ids(rows)
    owners = {}
    for key, data in entries:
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
                    or type(item['done']) is not bool or 'execution_details' in item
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
