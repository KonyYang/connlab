"""Project electrical record layouts. Recompute from raw cells before formatting."""
import re

from backend.domain.electrical_workbook_blocks import addr, at, block, clean, group_label
from backend.domain.measurement_facts import is_verdict_note
from backend.domain.report_result_semantics import display, resistance_measurement
from backend.domain.resistance_import_statistics import FIELDS, stat_label
from backend.domain.resistance_import_layout import (
    STAGE_MEASURED_CURRENT, STAGE_NOT_SCHEDULED, STAGE_POINT_SCOPE, STAGE_SPECIFIED_CURRENT, STAGE_TEST_CONDITION,
    category_name, layouts, numeric, resistance_heading, summary_stages,
)

__all__ = ("llcr_blocks", "cr_blocks", "resistance_heading", "summary_stages")

_DELTA = re.compile(r"[Δ∆]\s*R|\bdelta\s*r?\b", re.I)
_INITIAL = re.compile(r"\binitial\b", re.I)


def _correction(sheet, layout, issues, *, stage_currents=False):
    try:
        if layout.bulk_unit != layout.unit:
            raise ValueError("Bulk correction and raw measurement units differ.")
        bulk = layout.bulk(sheet)
    except ValueError as exc:
        issues.append(f"Check bulk correction at {sheet.sheet_name}!{layout.bulk_range}. {exc}")
        bulk = None
    currents = {}
    if layout.metric == "llcr" or stage_currents:
        return bulk, currents
    for r in range(layout.top + 4, layout.header):
        label = clean(at(sheet, r, layout.bulk_col - 1))
        match = re.fullmatch(r"(?:(actual|measured|specified) )?current\s*\(\s*(?:unit\s*:\s*)?A\s*\)", label, re.I)
        if not match:
            continue
        source = "measured" if (match[1] or "").casefold() in {"actual", "measured"} else "template"
        _read_current(sheet, r, layout.bulk_col, source, currents, issues)
    if "measured" not in currents and "template" not in currents:
        issues.append(f"Missing measured CR current in amperes for {sheet.sheet_name}!{addr(layout.top, layout.bulk_col)}.")
    return bulk, currents


def _read_current(sheet, row, column, source, currents, issues):
    cell = addr(row, column)
    raw = at(sheet, row, column)
    if source == "template" and not clean(raw):
        return  # The Matrix remains authoritative for specified current.
    try:
        if source in currents:
            raise ValueError(f"More than one {source} current.")
        value = numeric(raw)
        if value <= 0:
            raise ValueError("Applied current must be positive.")
        currents[source] = (value, cell)
    except ValueError as exc:
        issues.append(f"{sheet.sheet_name}!{cell}: {exc}")
        currents[source] = (None, cell)


def _stage_setup_columns(sheet, layout, issues):
    names = {
        STAGE_TEST_CONDITION.casefold(): "condition",
        STAGE_POINT_SCOPE.casefold(): "point_scope",
        STAGE_SPECIFIED_CURRENT.casefold(): "template",
        STAGE_MEASURED_CURRENT.casefold(): "measured",
    }
    columns = {}
    for column, value in enumerate(sheet.rows[layout.header - 1], 1):
        field = names.get(clean(value).casefold())
        if not field:
            continue
        if column < layout.end or field in columns:
            issues.append(f"Check the stage setup column at {sheet.sheet_name}!{addr(layout.header, column)}.")
        else:
            columns[field] = column
    return columns


def _reading(item, row, sample, c, raw, initial, duplicate, correction, layout):
    point = row["pair"]
    key = (sample, point)
    pos = addr(row["index"], c)
    location = f"{item['sheet_name']}!{pos}"
    bulk, currents = correction
    delta = item["quantity"] == "delta"
    reference = initial.get(key) if delta else None
    baseline, baseline_pos, initial_raw = reference or (None, "", None)
    raw_value = clean(raw)
    unit = layout.unit
    cells = {"value": pos, "sample": addr(layout.header, c), "pair": addr(row["index"], layout.point),
             "bulk": layout.bulk_range, "baseline": baseline_pos, "quantity": item["summary_locator"]}
    if duplicate:
        item["issues"].append(f"Repeated point/sample at {location} ({point}, {sample}).")
    if delta and baseline is None and raw_value:
        item["issues"].append(f"Missing or ambiguous initial reference for {point}, {sample} at {location}.")
    try:
        corrected = numeric(raw) - bulk if raw_value and bulk is not None else None
        if item["metric"] == "cr":
            if unit not in {"mV", "V"}:
                raise ValueError("Check the measured voltage unit.")
            current, cells["current"] = currents.get(item["current_source"], (None, ""))
            corrected = corrected / current * (1000 if unit == "V" else 1) if current and corrected is not None else None
            unit = "mΩ"
        absolute = resistance_measurement(item["stage"], "absolute", corrected, unit, None)["value"]
        if delta and reference and absolute is not None:
            # Same correction applies to both readings. Cancel it before
            # subtraction so a repeating bulk mean cannot shift the limit.
            value = display((numeric(raw) - numeric(initial_raw)) * (1000 if unit == "Ω" else 1))
        else:
            value = None if delta else absolute
    except ValueError as exc:
        item["issues"].append(f"{location}: {exc}")
        absolute = value = None
    if _INITIAL.search(item["stage"]) and not delta:
        initial[key] = (absolute, pos, raw_value) if absolute is not None and not duplicate and point else None
    record = dict(stage=item["stage"], quantity=item["quantity"], input_quantity="delta_from_absolute" if delta else "absolute",
                  raw_value=raw_value, sample_id=sample, pair=point, source_cells=cells, source_unit=layout.unit,
                  value=value, unit="mΩ", missing=value is None or not sample or not point,
                  corrected_value=absolute, baseline_mohm=baseline, baseline=baseline, baseline_raw_value=initial_raw,
                  bulk_value=display(bulk) if bulk is not None else None)
    if item["metric"] == "cr":
        current, _ = currents.get(item["current_source"], (None, ""))
        record["current_a"] = display(current) if current else None
        if "template" in currents:
            specified, cells["specified_current"] = currents["template"]
            record["specified_current_a"] = display(specified) if specified else None
        record["current_source"] = item["current_source"]
    return record


def macro_blocks(sheet, layout, stages, *, legacy=False):
    """Collect raw rows first. Missing identities are never replaced by row ordinals."""
    point = layout.point
    samples = [(c, clean(at(sheet, layout.header, c))) for c in range(point + 1, layout.end)]
    shared = []
    if not any(label for _, label in samples):
        shared.append(f"No sample identities in the raw measurement table at {sheet.sheet_name}!{addr(layout.header, point)}.")
    columns = _stage_setup_columns(sheet, layout, shared)
    cr = layout.metric == "cr"
    stage_currents = cr and ("measured" in columns or "template" in columns)
    if stage_currents and not {"measured", "template"} <= columns.keys():
        shared.append(f"Check both stage current columns on {sheet.sheet_name}.")
    bulk, shared_currents = _correction(sheet, layout, shared, stage_currents=stage_currents)
    correction = bulk, shared_currents
    group, index, initial, seen, item = "", -1, {}, set(), None
    result = []
    for r in range(layout.header + 1, len(sheet.rows) + 1):
        # Free-form notes may sit in the stage column, including below
        # statistics. Only a point row, raw cell or an identifiable missing
        # stage can start a new measurement. The separate note scan owns text.
        label = clean(at(sheet, r, point - 1))
        point_id = clean(at(sheet, r, point))
        if not point_id and not any(at(sheet, r, col) is not None for col, _ in samples):
            if is_verdict_note(label) or not re.match(r"^(?:initial|final|after|step)\b", label, re.I):
                continue
        if stat_label(label) in FIELDS and not point_id:
            continue
        new_group = clean(at(sheet, r, point - 2))
        if new_group:
            group = group_label(new_group)
            index, initial, item = -1, {}, None
        if label:
            index += 1
            candidates = stages.get(group.casefold(), [])
            stage, locator = candidates[index] if index < len(candidates) else (label, "")
            first = bool(_INITIAL.search(label))
            delta = not cr and bool(_DELTA.search(stage) or _DELTA.search(label))
            item = block(sheet, layout.metric, label, r, point - 1, group, project_labels=[], raw_row=r,
                         stage_index=index, summary_label=stage, summary_locator=locator,
                         quantity="delta" if delta else "absolute")
            anchor = f"{sheet.sheet_name}!{item['anchor']}"
            if (condition_column := columns.get("condition")) is not None:
                item["stage_condition_column"] = condition_column
            if (scope_column := columns.get("point_scope")) is not None:
                item["stage_not_scheduled"] = clean(at(sheet, r, scope_column)).casefold() == STAGE_NOT_SCHEDULED.casefold()
            if cr:
                currents = shared_currents
                if stage_currents:
                    currents = {}
                    for source in ("template", "measured"):
                        if source in columns:
                            _read_current(sheet, r, columns[source], source, currents, item["issues"])
                correction = bulk, currents
                item["current_source"] = "measured" if "measured" in currents else "template"
                if _DELTA.search(stage) or _DELTA.search(label):
                    item["issues"].append(f"Verify the CR quantity at {anchor}. Voltage/current provides absolute resistance.")
            if clean(at(sheet, layout.top, point + 1)).casefold() == "ltr":
                item["project_labels"] = [clean(at(sheet, layout.top, point + 3))]
            item["issues"].extend(shared)
            result.append(item)
            if not group:
                item["issues"].append(f"Missing group at {anchor}.")
            if not cr:
                if delta and re.search(r"\babsolute\b", f"{label} {stage}", re.I):
                    item["issues"].append(f"Absolute R and ΔR conflict at {anchor} and {locator or label}.")
                if (legacy and index == 0 and not first) or (index > 0 and first) or (first and delta):
                    item["issues"].append(f"Initial baseline is missing or repeated in this Group at {anchor}.")
                if legacy and not first and not delta and not re.search(r"absolute", stage, re.I):
                    item["issues"].append(f"Confirm whether this stage reports absolute R or ΔR at {anchor} using the explicit cell import.")
                if locator and bool(_INITIAL.search(stage)) != first:
                    item["issues"].append(f"Raw stage conflicts with {locator}. Check {anchor}.")
            seen = set()
        if not item:
            if point_id or any(at(sheet, r, col) is not None for col, _ in samples):
                shared.append(f"Check the unidentified measurement row at {sheet.sheet_name}!{addr(r, point)}.")
            continue
        if not point_id:
            item["issues"].append(f"Readings have no measured point at {sheet.sheet_name}!{addr(r, point)}.")
        for col, sample in samples:
            raw = at(sheet, r, col)
            if not sample:
                if raw is not None:
                    item["issues"].append(
                        f"Reading {sheet.sheet_name}!{addr(r, col)} has no sample identity at "
                        f"{sheet.sheet_name}!{addr(layout.header, col)}."
                    )
                else:
                    continue
            key = (sample, point_id)
            row = {"index": r, "pair": point_id}
            item["records"].append(_reading(item, row, sample, col, raw, initial, key in seen, correction, layout))
            seen.add(key)
    for item in result:
        item["issues"] = list(dict.fromkeys(shared + item["issues"]))
    return result


def llcr_blocks(sheet, summary):
    stages = summary_stages(summary)
    return [b for layout in layouts(sheet) if layout.metric == "llcr"
            for b in macro_blocks(sheet, layout, stages, legacy=True)]


def cr_reading(item, sheet, r, c, sample, point, sample_cell, point_cell, current, current_cell, unit, circuit=''):
    raw = at(sheet,r,c)
    try:
        if current_cell:
            actual = numeric(current) if current is not None else None
            if actual is not None and actual <= 0:
                raise ValueError('Applied current must be positive.')
            resistance = numeric(raw) / actual * (1000 if unit=='V' else 1) if actual and raw is not None else None
        else:
            resistance = numeric(raw) if raw is not None else None
        data = resistance_measurement(item['stage'],'absolute',resistance,'mΩ' if current_cell else unit,None)
        item['records'].append({**data,'sample_id':sample,'pair':point,
            'missing':data['missing'] or not sample or not point, 'circuit':circuit,
            'raw_value':'' if raw is None else str(raw),'source_unit':unit,
            'current_a':str(current) if current is not None else None,
            'source_cells':{'value':addr(r,c),'sample':sample_cell,'pair':point_cell,'current':current_cell}})
    except ValueError as exc:
        item['issues'].append(f'{addr(r,c)}: {exc}')
        item['records'].append({**resistance_measurement(item['stage'], 'absolute', None, 'mΩ', None),
            'sample_id': sample, 'pair': point, 'circuit': circuit, 'raw_value': clean(raw),
            'source_unit': unit, 'current_a': clean(current) or None,
            'source_cells': {'value': addr(r,c), 'sample': sample_cell, 'pair': point_cell, 'current': current_cell}})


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
        # Bare Current is the applied-current field of this native Position
        # grid only. A unit label alone says nothing about actual testing.
        label = clean(at(sheet, 2, 3)).removesuffix(":").rstrip()
        if not re.fullmatch(r"(?i:(?:(?:actual|measured|applied)\s+)?current)\s*\(?(?i:unit)\s*:\s*A\)?", label):
            specified = re.search(r"\b(?:specified|required|rated|nominal|target|planned)\b", label, re.I)
            item["current_source"] = "specified" if specified else "template"
            item["issues"].append(f"Check the actual measured current. Its identity is unclear at {sheet.sheet_name}!C2.")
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
            label = clean(at(sheet, current_row, c)).strip(':： ')
            if label and any(ch.isalpha() for ch in label):
                category = category_name(label).casefold()
                if category in currents:
                    item['issues'].append(f"Repeated {category} current category at {addr(current_row, c)}.")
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
                category = category_name(next_label).casefold()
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
        item["current_source"] = "specified"
        amp = re.fullmatch(r'at\s*:\s*(\d+(?:\.\d+)?)\s*A',clean(at(sheet,22,3)),re.I)
        for r in range(22,len(sheet.rows)+1):
            if clean(at(sheet,r,3)).lower() in {'min','max','avg','stdev'}:
                break
            point = clean(at(sheet,r,4))
            if not point and at(sheet,r,5) is not None:
                item['issues'].append(f'Reading {addr(r,5)} has no measured point ID at {addr(r,4)}.')
            if not point and at(sheet,r,5) is None:
                continue
            if point and not point.startswith('#'):
                item['issues'].append(f'Check the measured point at {addr(r,4)}.')
            cr_reading(item,sheet,r,5,'',point,'',addr(r,4),amp[1] if amp else None,'C22','mV')
        result.append(item)
    elif 'mΩ' in clean(at(sheet,2,3)) and clean(at(sheet,3,3)).lower()=='no.':
        item = block(sheet,'cr','CR',3,3,group_label(at(sheet,2,4)))
        for r in range(4, len(sheet.rows) + 1):
            sample = clean(at(sheet,r,3))
            if stat_label(sample) in FIELDS:
                break
            if not sample and not any(v is not None for v in sheet.rows[r-1][3:]):
                continue
            if not re.fullmatch(r'(?:#\d+|\d+#)', sample):
                item["issues"].append(f"Check the sample at {addr(r,3)}.")
            for c in range(4, max(len(sheet.rows[2]), len(sheet.rows[r-1])) + 1):
                point=clean(at(sheet,3,c))
                if point or at(sheet,r,c) is not None:
                    if not point:
                        item["issues"].append(f"Missing point label at {addr(3,c)}.")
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
