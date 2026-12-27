"""Project defaults and compatible Word targets for section 0."""
from backend.domain.report_authoring import ReportAuthoringConflict
from backend.domain.report_naming import suggested_title
from backend.domain.report_revision import matches_report_number
from .project_information import digest


_REPORT_TEXT_FIELDS = ('title', 'requestor')
_NUMBER_PLACEHOLDERS = {'', 'ww-xxxx-yy-zzz', 'xx-yy-zzz', '[to be confirmed]', '[to be assigned]', 'tbd'}
_UNASSIGNED_TITLES = {'', '[to be confirmed]', '[to be assigned]', 'tbd'}


def project_header_fields(report):
    return {'report_number': report.report_number,
            'title': suggested_title(report.product_name, report.test_description),
            'requestor': report.requestor}


def report_number_matches(current, registered):
    return matches_report_number(current, registered)


def structured_value(value):
    return any(separator in value for separator in ('\r', '\n', '\t'))


def _project_header_defaults(information):
    schedule = information.schedule
    return {
        'project': project_header_fields(information.report),
        'basic_confirmed': information.basic_confirmed,
        'schedule': {'start': schedule.test_start_date, 'end': schedule.test_complete_date,
                     'report_date': schedule.estimated_completion_date} if schedule else None,
        'leader': information.report.project_leader,
        'approver': {'name': information.approver_name, 'title': information.approver_title},
    }


def _header_source_sha256(registered, prepared_title_edit):
    # Protect the registered number and any automatic title write the operator
    # actually saw. Other project values only seed the initial Word document.
    return digest([registered, prepared_title_edit])


def _first_page_fields(chapter, key):
    return [block for block in chapter['blocks']
            if block['field_key'] == key and block['header_area'] == 'first']


def _report_number_edit(registered, chapter):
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
    defaults = _project_header_defaults(information)
    registered = defaults['project']['report_number']
    number_edit, review_number = _report_number_edit(registered, chapter)
    editable_fields = _editable_report_fields(chapter)
    needs_word_review = [key for key in _REPORT_TEXT_FIELDS if key not in editable_fields]
    if review_number:
        needs_word_review.insert(0, 'report_number')
    title_edit = _prepared_title_edit(chapter, information.prepared_title)
    values = {edit['id']: edit['text'] for edit in (number_edit, title_edit) if edit}
    for block in chapter['blocks']:
        if (value := values.get(block.get('linked_field_id'))) is not None:
            values[block['id']] = block['linked_prefix'] + value + block['linked_suffix']
    return {**defaults, 'source_sha256': _header_source_sha256(registered, title_edit),
            'pending': bool(number_edit or title_edit), 'needs_word_review': needs_word_review,
            'editable_word_fields': editable_fields, 'word_values': values}


def apply_header_source(information, chapter, token, submitted, *, auto_fill=True):
    registered, title_edit = check_header_source(information, chapter, token)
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
    number_edit, _ = _report_number_edit(registered, chapter)
    edits = list(submitted)
    if not auto_fill:
        return edits
    if number_edit:
        edits.append(number_edit)
    if title_edit and not any(edit['id'] == title_edit['id'] for edit in submitted):
        edits.append(title_edit)
    return edits


def check_header_source(information, chapter, token):
    registered = information.report.report_number
    title_edit = _prepared_title_edit(chapter, information.prepared_title)
    if _header_source_sha256(registered, title_edit) != token:
        raise ReportAuthoringConflict('The registered report number or suggested prepared-by title changed. Reload the header before saving.')
    return registered, title_edit
