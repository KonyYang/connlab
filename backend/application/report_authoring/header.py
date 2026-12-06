"""Project facts and compatible Word targets for section 0."""
import re

from backend.domain.report_authoring import ReportAuthoringConflict
from .project_information import digest


PROJECT_HEADER_KEYS = {'report_number', 'title', 'requestor'}
_NUMBER_PLACEHOLDERS = {'', 'ww-xxxx-yy-zzz', 'xx-yy-zzz', '[to be confirmed]', '[to be assigned]', 'tbd'}


def project_header_fields(report):
    return {'report_number': report.report_number,
            'title': f'{report.product_name} {report.test_description}'.strip(),
            'requestor': report.requestor}


def report_number_matches(current, registered):
    return bool(re.fullmatch(re.escape(registered) + r'(?:\s+Rev\.?\s*[\w.-]+)?',
                             current.strip(), re.I))


def structured_value(value):
    return any(separator in value.strip() for separator in ('\r', '\n', '\t'))


def project_header_source(information):
    schedule = information.schedule
    source = {
        'project': project_header_fields(information.report),
        'basic_confirmed': information.basic_confirmed,
        'schedule': {'start': schedule.test_start_date, 'end': schedule.test_complete_date,
                     'report_date': schedule.estimated_completion_date} if schedule else None,
        'leader': information.report.project_leader,
        'approver': {'name': information.approver_name, 'title': information.approver_title},
    }
    return {**source, 'source_sha256': digest(source)}


def _project_edits(source, chapter):
    edits, needs_word_review = [], []
    for key, value in source['project'].items():
        fields = [b for b in chapter['blocks'] if b['field_key'] == key and b['header_area'] == 'first']
        if not value:
            if key != 'report_number' and source['basic_confirmed'] and any(b['text'].strip() for b in fields):
                needs_word_review.append(key)
            continue
        if key != 'report_number' and not source['basic_confirmed']:
            continue
        if len(fields) != 1:
            needs_word_review.append(key)
            continue
        field = fields[0]
        current = field['text'].strip()
        if (report_number_matches(current, value) if key == 'report_number' else current == value):
            continue
        if (not field['editable'] or structured_value(current)
                or (key == 'report_number' and current.casefold() not in _NUMBER_PLACEHOLDERS)):
            needs_word_review.append(key)
            continue
        edits.append({'id': field['id'], 'text': value})
    return edits, needs_word_review


def header_view(information, chapter):
    source = project_header_source(information)
    edits, needs_word_review = _project_edits(source, chapter)
    values = {e['id']: e['text'] for e in edits}
    for block in chapter['blocks']:
        if (value := values.get(block.get('linked_field_id'))) is not None:
            values[block['id']] = block['linked_prefix'] + value + block['linked_suffix']
    return {**source, 'pending': bool(edits), 'needs_word_review': needs_word_review, 'word_values': values}


def apply_header_source(information, chapter, token, submitted):
    source = check_header_source(information, token)
    project_ids = {b['id'] for b in chapter['blocks']
                   if b['field_key'] in PROJECT_HEADER_KEYS or b.get('linked_field_id')}
    if any(edit['id'] in project_ids for edit in submitted):
        raise ValueError('Edit project fields in Basic Information and return to the report.')
    edits, _ = _project_edits(source, chapter)
    return [*submitted, *edits]


def check_header_source(information, token):
    source = project_header_source(information)
    if source['source_sha256'] != token:
        raise ReportAuthoringConflict('Basic Information or Schedule changed. Reload the header before saving.')
    return source
