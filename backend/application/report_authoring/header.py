"""Project defaults and compatible Word targets for section 0."""
import re

from backend.domain.report_authoring import ReportAuthoringConflict
from .project_information import digest


_REPORT_TEXT_FIELDS = ('title', 'requestor')
_NUMBER_PLACEHOLDERS = {'', 'ww-xxxx-yy-zzz', 'xx-yy-zzz', '[to be confirmed]', '[to be assigned]', 'tbd'}
_UNASSIGNED_TITLES = {'', '[to be confirmed]', '[to be assigned]', 'tbd'}


def project_header_fields(report):
    return {'report_number': report.report_number,
            'title': f'{report.product_name} {report.test_description}'.strip(),
            'requestor': report.requestor}


def report_number_matches(current, registered):
    return bool(re.fullmatch(re.escape(registered) + r'(?:\s+Rev\.?\s*[\w.-]+)?',
                             current.strip(), re.I))


def structured_value(value):
    return any(separator in value for separator in ('\r', '\n', '\t'))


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
    # Title and requestor describe the defaults used at initialization. After
    # that, saving either to the current Word does not depend on those defaults.
    authority = [source['project']['report_number'], source['schedule'], source['leader'],
                 source['approver'], information.prepared_title]
    return {**source, 'source_sha256': digest(authority)}


def _first_page_fields(chapter, key):
    return [block for block in chapter['blocks']
            if block['field_key'] == key and block['header_area'] == 'first']


def _report_number_edit(source, chapter):
    registered = source['project']['report_number']
    if not registered:
        return None, False
    fields = _first_page_fields(chapter, 'report_number')
    if len(fields) != 1:
        return None, True
    field = fields[0]
    current = field['text'].strip()
    if report_number_matches(current, registered):
        return None, False
    if not field['editable'] or structured_value(field['text']) or current.casefold() not in _NUMBER_PLACEHOLDERS:
        return None, True
    return {'id': field['id'], 'text': registered}, False


def _editable_report_fields(chapter):
    targets = {}
    for key in _REPORT_TEXT_FIELDS:
        fields = _first_page_fields(chapter, key)
        if len(fields) == 1 and fields[0]['editable'] and not structured_value(fields[0]['text']):
            targets[key] = fields[0]['id']
    return targets


def _prepared_title_edit(chapter, prepared_title):
    fields = _first_page_fields(chapter, 'prepared_title')
    if len(fields) != 1:
        return None
    field = fields[0]
    text = field['text']
    if field['editable'] and not structured_value(text) and text.strip().casefold() in _UNASSIGNED_TITLES:
        return {'id': field['id'], 'text': prepared_title}
    return None


def header_view(information, chapter):
    source = project_header_source(information)
    number_edit, review_number = _report_number_edit(source, chapter)
    editable_fields = _editable_report_fields(chapter)
    needs_word_review = [key for key in _REPORT_TEXT_FIELDS if key not in editable_fields]
    if review_number:
        needs_word_review.insert(0, 'report_number')
    title_edit = _prepared_title_edit(chapter, information.prepared_title)
    values = {edit['id']: edit['text'] for edit in (number_edit, title_edit) if edit}
    for block in chapter['blocks']:
        if (value := values.get(block.get('linked_field_id'))) is not None:
            values[block['id']] = block['linked_prefix'] + value + block['linked_suffix']
    return {**source, 'pending': bool(number_edit or title_edit), 'needs_word_review': needs_word_review,
            'editable_word_fields': editable_fields, 'word_values': values}


def apply_header_source(information, chapter, token, submitted):
    source = check_header_source(information, token)
    by_id = {block['id']: block for block in chapter['blocks']}
    editable_fields = _editable_report_fields(chapter)
    for edit in submitted:
        field = by_id.get(edit['id'])
        if not field:
            continue  # The Word writer validates unknown and duplicate locations.
        key = field['field_key']
        if key == 'report_number' or field.get('linked_field_id') or field.get('report_number_alias'):
            raise ValueError('The report number comes from project registration.')
        if key in _REPORT_TEXT_FIELDS:
            if editable_fields.get(key) != edit['id']:
                raise ValueError(f'Check the structured {field["label"]} in Word.')
            if structured_value(edit.get('text') or ''):
                raise ValueError(f'Enter {field["label"]} without line breaks or tabs.')
    number_edit, _ = _report_number_edit(source, chapter)
    title_edit = _prepared_title_edit(chapter, information.prepared_title)
    edits = list(submitted)
    if number_edit:
        edits.append(number_edit)
    if title_edit and not any(edit['id'] == title_edit['id'] for edit in submitted):
        edits.append(title_edit)
    return edits


def check_header_source(information, token):
    source = project_header_source(information)
    if source['source_sha256'] != token:
        raise ReportAuthoringConflict('Project information, Schedule or Project Leader settings changed. Reload the header before saving.')
    return source
