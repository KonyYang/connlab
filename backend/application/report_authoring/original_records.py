"""Original readings are a separate requirement from an operator's Done and Comment."""
from collections import Counter
from functools import cache

from .result_templates import measured_comment, missing_reading

# Use the worksheet's measurement targets, including Matrix point assignments.
# An input template alone (e.g. an ordinary temperature transcription) is not a file requirement.
_LABELS = {'llcr': 'LLCR', 'cr': 'Contact resistance', 'ir': 'Insulation resistance',
           'dwv': 'Dielectric withstand voltage', 'force': 'Force'}


def record_label(step):
    return ' / '.join(_LABELS[k] for k in step.get('metrics', ()) if k in _LABELS)


def manual_record(step, draft, row, *, explain_unverified=False):
    """Only a complete attributable pair with a checked format can supply a provisional outcome."""
    from .current_results import result_conflict
    from .worksheet_drafts import authored_fields

    label = record_label(step)
    if (not label or step.get('execution_issue') or not draft or row['linked']
            or row['review_required'] or row.get('result_conflict') or row['pending']
            or any(draft.get(k) for k in ('decision', 'revocation', 'suggestion_id', 'quick_fill',
                                          'temperature_basis', 'retest_completion', 'excluded_from_execution'))
            or not (draft.get('current_execution') or draft.get('body_fields'))):
        return
    fields = authored_fields(draft)
    if any(fields.get(key) != 'set' for key in ('result', 'comment')):
        return
    value = draft['result']
    comment = draft['comment'].strip().rstrip('.。').casefold()
    if comment not in ('pass', 'acceptable', 'fail', 'failed') or not value.strip() or missing_reading(step, value):
        return
    measured = measured_comment(step, value)
    issue = result_conflict(step, draft)
    if not issue and measured in ('Pass', 'Fail') and (measured == 'Pass') != (comment in ('pass', 'acceptable')):
        issue = f'Measured values indicate {measured}. Check Result and Comment against the requirement.'
    if issue:
        return issue
    if measured not in ('Pass', 'Fail'):
        if explain_unverified:
            if 'dwv' in step.get('metrics', ()):
                reading = ('In Results, enter the leakage current with its unit and record whether '
                           'arc-over or insulation breakdown occurred.')
                if 'ir' in step['metrics']:
                    reading += ' Include the insulation resistance and its unit.'
            else:
                reading = f'Enter the complete {label} readings with units in Results.'
            row['unverified_reading_hint'] = f'{reading} Or select Import measurement data.'
        return
    row.update(saved_result=value, saved_comment=draft['comment'], missing_records=[dict(label=label)])


def detail_records(step, draft):
    """Every detail has its own target. Never carry the parent's file or a sibling's table across."""
    from .detail_outcomes import checked_detail, detail_step
    for detail in draft['execution_details']:
        if checked_detail(detail, step)['outcome'] not in ('pass', 'acceptable', 'fail'):
            continue
        target = detail_step(detail, step)
        if record_label(target):
            yield detail, target


def original_difference(step, draft, source):
    """Compare only a single validated temperature stage at the exact Matrix rating."""
    from decimal import Decimal, DecimalException
    from .current_results import _reading
    from .quick_temperature import _rating
    from .wording_measurements import _peak
    from .worksheet_drafts import authored_fields

    if (not source or source.get('kind') != 'temperature' or draft.get('decision')
            or draft.get('measurement_id') or authored_fields(draft).get('result') != 'set'):
        return
    try:
        value = _reading(draft['result'])
        if value is None:
            return
        point, _ = _peak(source['data'], _rating(step), claimed_pass=source['outcome'] == 'pass')
        if Decimal(point['max_rise'].split()[0]) != value:
            return 'The reported temperature rise differs from the original measurement.'
    except (ValueError, KeyError, TypeError, IndexError, DecimalException):
        # Unverifiable or multi-stage data still requires specialist review.
        return


def detail_files(ws, state, store):
    """Only resolve files explicitly referenced by a detail. A link never signs a measurement."""
    from .measurement_sources import source_index, stored_file

    @cache
    def retained():
        return {s.source_id: s for s in state.sources}

    @cache
    def instruments():
        return source_index(store.sources(state.project_id, details=False))[1]

    @cache
    def check(identity):
        if identity.startswith('measurement-'):
            source = instruments().get(identity.removeprefix('measurement-'))
            if not source or not source['current']:
                return None
            metrics = {b['metric'] for b in source.get('index', ())}
            file = stored_file(source)
        else:
            file = retained().get(identity)
            if not file:
                return None
            metrics = {'cr': {'cr', 'llcr'}, 'mechanical': {'force'},
                       'evidence': set(_LABELS)}.get(file.role, set())
        if metrics:
            try:
                ws.authoring.assets.read(state.project_id, file)
            except (OSError, ValueError, LookupError):
                return None
        return metrics

    return check


def detail_gaps(required, check):
    """A shared file needs distinct locations. Do not guess from row order or test names."""
    def locations(item):
        return [(r['id'], r.get('section', '').strip().casefold())
                for r in item.get('references', ()) if r['kind'] == 'source']

    counts = Counter(key for item, _ in required for key in locations(item))
    missing = []
    for item, target in required:
        if check:
            for key in locations(item):
                metrics = check(key[0])
                if metrics is None:
                    return [], 'Restore or relink the unavailable source in the execution details.'
                if metrics.intersection(target['metrics']):
                    if counts[key] != 1:
                        return [], 'Specify a distinct source section for each measurement stage in Details.'
                    break
            else:
                missing.append(dict(label=record_label(target), detail_id=item['detail_id']))
        elif not locations(item):
            missing.append(dict(label=record_label(target), detail_id=item['detail_id']))
    return missing, None
