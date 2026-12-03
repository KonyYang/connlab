"""Display provenance for the same exact Matrix targets used by report coverage."""
from backend.domain.electrical_workbook_blocks import component_key


def measurement(item):
    return item['data'].get('force_component') or component_key(item)


def _locator(item, source):
    data = item['data']
    profile = item.get('profile', {})
    adoption = data.get('adoption') or {}
    if adoption.get('source_locator'):
        return adoption['source_locator']
    if data.get('source_range'):
        return data['source_range']
    sheet = data.get('sheet_name') or profile.get('sheet_name', '')
    anchor = data.get('source_cell') or profile.get('anchor')
    if anchor:
        return f'{sheet}!{anchor}' if sheet else anchor
    selection = data.get('selection') or profile
    if selection.get('start_row') and selection.get('end_row'):
        return ' '.join(filter(None, [sheet, f"rows {selection['start_row']}–{selection['end_row']}"]))
    return sheet or getattr(source, 'source_locator', '')


def evidence_row(item, sources, status, reasons):
    source = sources.get(item.get('source_id'))
    data = item['data']
    notes = list(reasons)
    if status != 'stale':
        if data.get('missing') or data.get('selection_confirmed') is False:
            notes.append('Measurements are incomplete or their mapping needs confirmation.')
        if item['outcome'] == 'pending':
            notes.append('Engineering acceptance is pending.')
        if item['kind'] == 'temperature' and not data.get('sample_ids'):
            notes.append('Confirm specimen identities.')
    return {
        'result_id': item['result_id'],
        'component': measurement(item) or item['kind'],
        'source': getattr(source, 'file_name', '') or data.get('source_file_name', ''),
        'locator': _locator(item, source),
        'outcome': item['outcome'],
        'status': status,
        'reason': ' '.join(dict.fromkeys(notes)),
    }


def step_evidence(results, sources, applied, errors, issues, differences):
    rows = []
    for item in results:
        key = item['result_id']
        status = 'stale' if key in errors else 'applied' if key in applied else 'available'
        reasons = [errors[key]] if key in errors else list(issues.get(key, []))
        for difference in differences:
            if key not in difference.get('measurement_ids', [difference['result_id']]):
                continue
            if difference.get('resolution') == 'keep_word':
                reasons.append('The reviewed Word value was retained.')
            elif not difference.get('resolution'):
                reasons.append('Check the difference between Word and the reviewed source.')
        rows.append(evidence_row(item, sources, status, reasons))
    return rows
