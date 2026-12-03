"""Project electrical record layouts. Recompute from raw cells before formatting."""
import re
from decimal import Decimal

from backend.domain.electrical_workbook_blocks import addr, at, block, clean, group_label
from backend.domain.report_result_semantics import display, number, resistance_measurement


def summary_stages(sheet):
    result = {}
    if not sheet or clean(at(sheet,1,1)).lower() != 'test step':
        return result
    group = ''
    for r in range(3, len(sheet.rows)+1):
        group = group_label(at(sheet,r,1)) or group
        stage = clean(at(sheet,r,2))
        if stage:
            result.setdefault(group.casefold(), []).append((stage, f'{sheet.sheet_name}!B{r}'))
    return result


def llcr_blocks(sheet, summary):
    if clean(at(sheet,1,2)).lower() != 'resistance' or clean(at(sheet,9,3)).lower() != 's/n':
        return []
    unit = re.sub(r'^unit\s*:\s*','',clean(at(sheet,9,1)), flags=re.I)
    # The second unit label starts the calculated view. Cached calculated cells
    # cannot substitute for a missing raw specimen column or a missing point.
    source_end = next((c for c in range(4, len(sheet.rows[8]) + 1)
                       if clean(at(sheet, 9, c)).casefold().startswith('unit:')), len(sheet.rows[8]) + 1)
    samples = [(c, clean(at(sheet, 9, c))) for c in range(4, source_end) if clean(at(sheet, 9, c))]
    unlabelled = [c for c in range(4, source_end) if not clean(at(sheet, 9, c))]
    if not samples:
        return []
    bulk_cells = [at(sheet,r,2) for r in (2,3,4)]
    try:
        bulk = sum(number(v) for v in bulk_cells) / 3
    except ValueError:
        bulk = None
    stages = summary_stages(summary)
    result = []
    group = ''
    index = -1
    initial = {}
    counts = set()
    item = None
    for r in range(10,len(sheet.rows)+1):
        if at(sheet,r,1):
            group = group_label(at(sheet,r,1))
            index = -1
            initial = {}
        label = clean(at(sheet,r,2))
        if label:
            index += 1
            candidates = stages.get(group.casefold(), [])
            stage, locator = candidates[index] if index<len(candidates) else (label, '')
            is_initial = bool(re.search(r'\binitial\b',label,re.I))
            is_delta = bool(re.search(r'[Δ∆]\s*R|\bdelta\b',stage, re.I))
            labels = [clean(at(sheet,1,6))] if clean(at(sheet,1,4)).casefold() == 'ltr' else []
            item = block(sheet,'llcr',label,r,2,group,project_labels=labels)
            result.append(item)
            if (index == 0 and not is_initial) or (index > 0 and is_initial):
                item['issues'].append('Initial baseline is missing or repeated in this Group.')
            if not is_initial and not is_delta and not re.search(r'absolute',stage,re.I):
                item['issues'].append('Confirm whether this stage reports absolute R or ΔR using the explicit cell import.')
            if locator and re.search(r'\binitial\b',stage,re.I) and not is_initial:
                item['issues'].append(f'Raw stage conflicts with {locator}.')
            quantity = 'delta_from_absolute' if is_delta else 'absolute'
            counts = set()
        if not item:
            continue
        for c in unlabelled:
            if at(sheet, r, c) is not None:
                item['issues'].append(f'Reading {addr(r,c)} has no sample identity at {addr(9,c)}.')
        if at(sheet,r,3) is None or not str(at(sheet,r,3)).strip():
            if any(at(sheet, r, c) is not None for c, _ in samples):
                item['issues'].append(f'Readings have no measured point at {addr(r,3)}.')
            continue
        point = str(at(sheet,r,3)).strip()
        for c,sample in samples:
            key = (point,sample)
            pos = addr(r,c)
            if key in counts:
                item['issues'].append(f'Repeated point/sample at {pos}.')
            counts.add(key)
            raw = at(sheet,r,c)
            try:
                corrected = number(raw) - bulk if raw is not None and bulk is not None else None
                if is_initial:
                    initial[key] = (corrected,pos)
                baseline, baseline_pos = initial.get(key,(None,''))
                if quantity == 'delta_from_absolute' and baseline is None:
                    data = {**resistance_measurement(item['stage'],'delta',None,unit,None),
                            'input_quantity':quantity}
                else:
                    data = resistance_measurement(item['stage'],quantity,corrected,unit,baseline)
            except ValueError as exc:
                item['issues'].append(f'{pos}: {exc}')
                continue
            item['records'].append({**data, 'raw_value': '' if raw is None else str(raw),
                'sample_id':sample,'pair':point,'source_cells':{'value':pos,'sample':addr(9,c),'pair':addr(r,3),
                    'bulk':'B2:B4','baseline':baseline_pos if is_delta else '', 'quantity':locator},
                'bulk_value': display(bulk) if bulk is not None else None})
    return result


def cr_reading(item, sheet, r, c, sample, point, sample_cell, point_cell, current, current_cell, unit, circuit=''):
    raw = at(sheet,r,c)
    try:
        if current_cell:
            actual = number(current) if current is not None else None
            if actual is not None and actual <= 0:
                raise ValueError('Applied current must be positive.')
            resistance = number(raw) / actual * (1000 if unit=='V' else 1) if actual and raw is not None else None
        else:
            resistance = raw
        data = resistance_measurement(item['stage'],'absolute',resistance,'mΩ' if current_cell else unit,None)
        item['records'].append({**data,'sample_id':sample,'pair':point,
            'missing':data['missing'] or not sample or not point, 'circuit':circuit,
            'raw_value':'' if raw is None else str(raw),'source_unit':unit,
            'current_a':str(current) if current is not None else None,
            'source_cells':{'value':addr(r,c),'sample':sample_cell,'pair':point_cell,'current':current_cell}})
    except ValueError as exc:
        item['issues'].append(f'{addr(r,c)}: {exc}')


def cr_blocks(sheet):
    if sheet.sheet_name.strip().casefold() not in {'cr', 'contact resistance'}:
        return []
    result = []
    if clean(at(sheet,5,3)).lower() == 'position' and 'current' in clean(at(sheet,2,3)).lower():
        # Native Group/point rows with a measured current and sample columns.
        heading = clean(at(sheet,4,3))
        voltage = re.search(r'(?i:unit)\s*:\s*(mV|V)\b',heading)
        if not voltage or not re.search(r'unit\s*:\s*A\b',clean(at(sheet,2,3)),re.I):
            return []
        item = block(sheet,'cr','CR',4,3,group_label(heading))
        result.append(item)
        # Legacy records may have spacer rows. A missing label with numbers is a
        # local source error, not an end-of-table marker.
        source_unit = 'mV' if voltage[1].lower() == 'mv' else 'V'
        end = next((r for r in range(6,len(sheet.rows)+1) if clean(at(sheet,r,3)).lower()
                    in {'contact resistance','min','max','average','avg','stdev'}),len(sheet.rows)+1)
        rows = range(6,end)
        width = max((len(sheet.rows[r-1]) for r in rows),default=0)
        for r in rows:
            point = clean(at(sheet,r,3))
            if not point:
                if any(at(sheet,r,c) is not None for c in range(4,width+1)):
                    item['issues'].append(f'Readings have no measured point at {addr(r,3)}.')
                continue
            for c in range(4,max(width,len(sheet.rows[4]))+1):
                sample = clean(at(sheet,5,c))
                if sample:
                    cr_reading(item,sheet,r,c,sample,point,addr(5,c),addr(r,3),at(sheet,2,4),'D2',source_unit)
                elif at(sheet,r,c) is not None:
                    item['issues'].append(f'Reading {addr(r,c)} has no sample identity at {addr(5,c)}.')
    elif clean(at(sheet,3,3)).lower() == 'no.' and re.fullmatch(r'(?i:unit)\s*\(mV\)', clean(at(sheet,2,3))):
        # The raw current row labels Power and Signal separately. The calculated
        # resistance table identifies which point belongs to which current band.
        current_row = next((r for r in range(4, len(sheet.rows) + 1)
                            if clean(at(sheet, r, 3)).casefold().startswith('current')), None)
        item = block(sheet, 'cr', 'CR', 3, 3)
        if current_row is None or not re.fullmatch(r'(?i:current)\s*\(A\)', clean(at(sheet, current_row, 3))):
            item['issues'].append('The current row must identify the applied current in amperes.')
            return [item]
        ohms_row = next((r for r in range(current_row + 1, len(sheet.rows) + 1)
                         if re.fullmatch(r'(?i:unit)\s*\(mΩ\)', clean(at(sheet, r, 3)))), None)
        point_row = next((r for r in range((ohms_row or current_row) + 1, len(sheet.rows) + 1)
                          if clean(at(sheet, r, 3)).casefold() == 'no.'), None)
        if not ohms_row or not point_row:
            item['issues'].append('The calculated resistance table does not identify the point/current categories.')
            return [item]
        item['group'] = group_label(at(sheet, ohms_row, 4))
        currents = {}
        for c in range(4, len(sheet.rows[current_row - 1]) + 1):
            category = clean(at(sheet, current_row, c)).lower().strip(': ')
            if category in {'power', 'signal'}:
                currents[category] = (at(sheet, current_row, c + 1), addr(current_row, c + 1))
        category = ''
        width = max(len(sheet.rows[r - 1]) for r in (*range(3, current_row), point_row))
        for c in range(4, width + 1):
            point = clean(at(sheet, 3, c))
            if not point:
                if any(at(sheet, r, c) is not None for r in range(4, current_row)):
                    item['issues'].append(f'Readings have no measured point at {addr(3, c)}.')
                continue
            next_label = clean(at(sheet, point_row - 1, c)).lower()
            if next_label:
                category = next_label.split()[0]
            if clean(at(sheet, point_row, c)) != point or category not in currents:
                item['issues'].append(f'No matching current category for {addr(3, c)}.')
                continue
            current, current_cell = currents[category]
            for r in range(4, current_row):
                sample = clean(at(sheet, r, 3))
                if sample:
                    cr_reading(item, sheet, r, c, sample, point, addr(r, 3), addr(3, c), current, current_cell, 'mV', category)
                elif at(sheet, r, c) is not None:
                    item['issues'].append(f'Reading {addr(r, c)} has no sample identity at {addr(r, 3)}.')
        result.append(item)
    elif 'voltage' in clean(at(sheet,20,5)).lower() and 'mv' in clean(at(sheet,20,5)).lower() and 'apply amp' in clean(at(sheet,21,3)).lower():
        item = block(sheet,'cr','CR',20,5)
        amp = re.fullmatch(r'at\s*:\s*(\d+(?:\.\d+)?)\s*A',clean(at(sheet,22,3)),re.I)
        for r in range(22,len(sheet.rows)+1):
            if clean(at(sheet,r,3)).lower() in {'min','max','avg','stdev'}:
                break
            point = clean(at(sheet,r,4))
            if not point and at(sheet,r,5) is not None:
                item['issues'].append(f'Reading {addr(r,5)} has no measured point ID.')
                continue
            if not point.startswith('#'): break
            cr_reading(item,sheet,r,5,'',point,'',addr(r,4),amp[1] if amp else None,'C22','mV')
        result.append(item)
    elif 'mΩ' in clean(at(sheet,2,3)) and clean(at(sheet,3,3)).lower()=='no.':
        item = block(sheet,'cr','CR',3,3,group_label(at(sheet,2,4)))
        for r in range(4,len(sheet.rows)+1):
            sample = clean(at(sheet,r,3))
            if not re.fullmatch(r'(?:#\d+|\d+#)', sample): break
            for c in range(4,len(sheet.rows[2])+1):
                point=clean(at(sheet,3,c))
                if point:
                    cr_reading(item,sheet,r,c,sample,point,addr(r,3),addr(3,c),None,'','mΩ')
        result.append(item)
    for item in result:
        identities = set()
        for record in item['records']:
            identity = (record['sample_id'], record['pair'])
            if identity in identities:
                item['issues'].append('Repeated sample and point at ' + record['source_cells']['value'] + '.')
            identities.add(identity)
        if not item['records']:
            item['issues'].append('No measured points are identified in this source block.')
    return result

