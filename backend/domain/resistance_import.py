"""Read resistance workbooks once and combine required categories into each stage."""
from collections import defaultdict
import re

from backend.domain.electrical_workbook_blocks import addr, at, clean, group_label
from backend.domain.llcr_statistics import statistic_matches
from backend.domain.measurement_facts import is_verdict_note
from backend.domain.resistance_import_layout import (
    RECORD_POINT_CATEGORY, category_name, layouts, numeric, summary_header, summary_stages,
)
from backend.domain.resistance_import_statistics import FIELDS, stat_label, statistics_row
from backend.domain.resistance_workbook_blocks import cr_blocks, macro_blocks


_REQUEST = re.compile(
    r"^(?:ltr(?:\s*(?:no\.?|number))?|request\s*(?:no\.?|number))"
    r"(?=$|[\s.:：#＃-])[\s.:：#＃-]*", re.I,
)


def _project_fields(sheet, end=None):
    """Keep inline and adjacent identifiers, including more than one ID on a merged form row."""
    fields, labels = {}, []
    for row, cells in enumerate(sheet.rows[:end], 1):
        request_row = False
        for col, value in enumerate(cells, 1):
            if not isinstance(value, str):
                continue
            text = clean(value)
            header = _REQUEST.match(text)
            if header:
                request_row = True
            if request_row and text:
                fields[f"{sheet.sheet_name}!{addr(row, col)}"] = text
                if not header or text[header.end():]:
                    labels.append(text)
    return fields, labels


def resistance_metric_conflict(metric, label):
    # Compare explicit measurement names before stripping them from the phase.
    return any(name.casefold() != metric for name in re.findall(r"\b(llcr|cr)\b", label, re.I))


def resistance_stage(label):
    # Summary often replaces LLCR with ΔR. Discard quantity words only for
    # comparing stage names, never when choosing the measurement itself.
    label = re.sub(r"[Δ∆]\s*r|\b(?:delta\s*r|absolute\s*r?|llcr|cr)\b", " ", label, flags=re.I)
    label = re.sub(r"\bpreconditioning\b", "pre", label, flags=re.I)
    return " ".join(label.casefold().split())


def _summary_columns(summary, categories, errors):
    if not summary:
        return {}
    first, left = summary_header(summary)
    columns = {}
    width = summary.width
    for j in range(left + 2, width + 1, 4):
        names = [stat_label(at(summary, first + 1, j + i)) for i in range(4)]
        title = clean(at(summary, first, j))
        if not title and not any(names):
            continue
        category = category_name(title)
        if title.casefold() in {"statistics", ""} and len(categories) == 1:
            category = categories[0]
        if not category or set(names) != set(FIELDS) or category in columns:
            errors.append(f"Check statistical headers at {summary.sheet_name}!{addr(first, j)}.")
        columns[category] = {name: j + i for i, name in enumerate(names) if name in FIELDS}
    for r in range(first + 2, len(summary.rows) + 1):
        if not clean(at(summary, r, left + 1)) and any(
                clean(at(summary, r, col)) for group in columns.values() for col in group.values()):
            errors.append(f"Unlabelled statistical row at {summary.sheet_name}!{addr(r, left+1)}.")
    return columns


def _facts(sheet, layout, item):
    facts, conditions, specifications = {}, {}, {}
    shared_notes = {}
    title = sheet.sheet_name
    for r in range(layout.top, layout.header):
        cells = sheet.rows[r-1]
        label = clean(at(sheet, r, layout.point + 1))
        # The note scanner associates verdicts with their actual phase, even
        # when the cell lies above the entire grid or on a different row.
        remarks = re.match(r"^(?:remarks?|observations?|notes?|备注|观察)\b", label, re.I)
        for col, value in enumerate(cells, 1):
            text = clean(value)
            if remarks and text and (col == layout.point + 1 or is_verdict_note(text)):
                shared_notes[f"{title}!{addr(r, col)}"] = text
                continue
            if layout.metric == "llcr" and r == layout.top and col == layout.bulk_col:
                text = "Resistance"  # Compatible macro captions describe the same bulk correction.
            if not text:
                continue
            location = f"{title}!{addr(r, col)}"
            facts[location] = text
            if col <= layout.point + 1:
                continue
            if "condition" in label.casefold():
                conditions[location] = text
            elif re.search(r"req(?:u)?ir(?:e)?ment|specification", label, re.I):
                specifications[location] = text
    for col, name in enumerate(sheet.rows[layout.header - 1], 1):
        if re.search(r"date|temp|hum|equipment|operator|instrument|remark|observ", clean(name), re.I):
            value = clean(at(sheet, item["raw_row"], col))
            if value:
                separate = re.search(r"remark|observ", clean(name), re.I) and is_verdict_note(value)
                target = shared_notes if separate else facts
                target[f"{title}!{addr(item['raw_row'], col)}"] = f"{clean(name)}: {value}"
    if (column := item.get("stage_condition_column")) is not None:
        row = item["raw_row"]
        value = clean(at(sheet, row, column))
        # The per-stage condition supersedes the shared setup row.
        conditions = {f"{title}!{addr(row, column)}": value} if value else {}
        facts.update(conditions)
    item.update(facts=facts, conditions=conditions, specifications=specifications, shared_notes=shared_notes)


def _summary_positions(item, category, columns, summary):
    if not summary:
        return {}
    loc = item["summary_locator"]
    label = item["summary_label"]
    if not loc:
        item["issues"].append(f"Missing Summary stage for {item['sheet_name']}!{item['anchor']}.")
        return {}
    if (resistance_metric_conflict(item["metric"], item["stage"])
            or resistance_metric_conflict(item["metric"], label)
            or resistance_stage(item["stage"]) != resistance_stage(label)):
        item["issues"].append(f"Raw stage conflicts with {loc}. Check {item['sheet_name']}!{item['anchor']}.")
    if category not in columns:
        item["issues"].append(f"Check the Summary columns for {category}.")
        return {}
    row = int(re.search(r"\d+$", loc)[0])
    return {name: (row, col) for name, col in columns[category].items()}


def _macro_evidence(sheet, layout, item, category, columns, summary):
    _facts(sheet, layout, item)
    row = item["raw_row"]
    loc = f"{sheet.sheet_name}!{item['anchor']}"
    if not item["summary_locator"] and resistance_metric_conflict(item["metric"], item["stage"]):
        item["issues"].append(f"Check the measurement type at {loc} against the raw table.")
    if item.get("current_source") == "template":
        item["issues"].append(f"Verify the actual current at {loc}. A template current is not a measurement.")
    if item["summary_locator"]:
        item["facts"][item["summary_locator"]] = item["summary_label"]
    if layout.bulk_unit == layout.unit:
        avg_row = layout.top + 4
        cache = at(sheet, avg_row, layout.bulk_col)
        if cache is not None and stat_label(at(sheet, avg_row, layout.bulk_col - 1)) == "average":
            try:
                ok = statistic_matches(numeric(cache), layout.bulk(sheet))
            except ValueError:
                ok = False
            if not ok:
                item["issues"].append(f"Check bulk mean at {sheet.sheet_name}!{addr(avg_row, layout.bulk_col)}.")
    local = {stat_label(name): (row, j) for j, name in enumerate(sheet.rows[layout.header - 1], 1)
             if j >= layout.end and stat_label(name) in FIELDS}
    cells = _summary_positions(item, category, columns, summary)
    records = item["records"]
    readings = [r for r in records if r["raw_value"]]
    # A template may have extra unused columns or points. Keep any hole
    # inside the measured rectangle and expose the unused axes for review.
    empty_samples = {r["sample_id"] for r in records} - {r["sample_id"] for r in readings}
    empty_points = {r["pair"] for r in records} - {r["pair"] for r in readings}
    if readings and (empty_samples or empty_points):
        records = [r for r in records if r["sample_id"] not in empty_samples and r["pair"] not in empty_points]
        item["records"] = records
    for record in records:
        record.update(sheet_name=sheet.sheet_name, category=category)
    stats = statistics_row(item, records, category, sheet, local, summary, cells)
    stats.update(empty_samples=sorted(empty_samples), empty_points=sorted(empty_points))
    item["statistics"] = [stats]


def _add_dependency(item, reference):
    if item["quantity"] != "delta":
        return
    if reference is None:
        item["issues"].append("No reliable initial reference for the current Group and category.")
        return
    item["facts"].update(reference["facts"])
    item["shared_notes"].update(reference["shared_notes"])
    if reference["issues"]:
        item["issues"].append(f"Resolve the initial reference at {reference['sheet_name']}!{reference['anchor']}.")
    first = {(r["sample_id"], r["pair"]) for r in reference["records"]}
    later = {(r["sample_id"], r["pair"]) for r in item["records"]}
    if not later.issubset(first):
        item["issues"].append("Check the sample and point coverage against the initial reference.")


def _combine(items, categories):
    merged = items[0]
    merged["categories"] = [b["statistics"][0]["category"] for b in items]
    for other in items[1:]:
        if resistance_stage(merged["stage"]) != resistance_stage(other["stage"]) or merged["quantity"] != other["quantity"]:
            merged["issues"].append(f"Stage or quantity differs at {other['sheet_name']}!{other['anchor']}.")
        for field in ("records", "statistics", "issues", "project_labels"):
            merged[field].extend(other[field])
        for field in ("facts", "conditions", "specifications", "shared_notes"):
            merged[field].update(other[field])
    if len(set(merged["categories"])) != len(items):
        merged["issues"].append("Repeated category or stage in this Group.")
    for missing in sorted(set(categories) - set(merged["categories"])):
        merged["issues"].append(f"Check missing {missing} measurements for this stage.")
    merged["issues"] = list(dict.fromkeys(merged["issues"]))
    return merged


def _macro_category(sheet, layout):
    for row in range(layout.top, layout.header):
        if clean(at(sheet, row, layout.point + 1)).casefold() == RECORD_POINT_CATEGORY.casefold():
            value = clean(at(sheet, row, layout.point + 3))
            if value:
                return category_name(value)
    return None


def _collect_macro(tables, summary, errors, warnings):
    stages = summary_stages(summary)
    shared, requests = _project_fields(summary, summary_header(summary)[0] - 1) if summary else ({}, [])
    explicit_categories = [_macro_category(sheet, layout) for sheet, layout in tables]
    categories = [category or category_name(sheet.sheet_name)
                  for (sheet, _), category in zip(tables, explicit_categories, strict=True)]
    columns = _summary_columns(summary, categories, errors)
    by_stage = defaultdict(list)
    seen = set()
    for (sheet, layout), category, explicit in zip(tables, categories, explicit_categories, strict=True):
        initial = {}
        fields, labels = _project_fields(sheet, layout.header - 1)
        parts = macro_blocks(sheet, layout, stages)
        if not parts:
            errors.append(f"Missing raw {category} stages on {sheet.sheet_name}.")
        for item in parts:
            if explicit and item.get("stage_not_scheduled"):
                if not any(row["raw_value"] for row in item["records"]):
                    continue
                item["issues"].append(f"Unexpected readings for an unscheduled category at {sheet.sheet_name}!{item['anchor']}.")
            group = item["group"].casefold()
            item.update(sheet_group=group_label(sheet.sheet_name), retest=False)
            _macro_evidence(sheet, layout, item, category, columns, summary)
            item["facts"].update(shared)
            item["facts"].update(fields)
            item["project_labels"] = [*labels, *requests]
            _add_dependency(item, initial.get(group))
            if re.search(r"\binitial\b", item["stage"], re.I):
                initial[group] = item
            if item["summary_locator"]:
                seen.add(item["summary_locator"])
            by_stage[(item["metric"], group, item["stage_index"])].append(item)
    missing = [(g, loc) for g, rows in stages.items() for _, loc in rows if loc not in seen]
    for _, loc in missing:
        warnings.append(f"Summary stage {loc} has no matching raw measurements.")
    results = []
    for (_, group, _), parts in by_stage.items():
        # Generated sheets carry scope; Matrix review still checks actual coverage per stage.
        expected = set(categories) | set(columns) if None in explicit_categories else ()
        item = _combine(parts, expected)
        item["issues"].extend(f"Check the unmatched Summary stage at {loc}." for g, loc in missing if g == group)
        item["issues"].extend(errors)
        results.append(item)
    return results


def _legacy_current(sheet, item):
    """Native voltage grid, per-category applied current, setup record, or direct mΩ."""
    fields, labels = _project_fields(sheet)
    item.update(sheet_group=group_label(sheet.sheet_name), retest=False, project_labels=labels, stage_index=0,
                quantity="absolute", statistics=[], conditions={}, specifications={}, facts=fields)
    metadata = re.compile(r"^(?:test(?:ed)? (?:by|date|equipment)|instrument|equipment|gage id|"
                          r"start date|finish date|end date|date|test condition)", re.I)
    for row, cells in enumerate(sheet.rows, 1):
        for col, label in enumerate(cells, 1):
            if isinstance(label, str) and metadata.match(clean(label)):
                for c in range(col, col + 2):
                    value = clean(at(sheet, row, c))
                    if value:
                        item["facts"][f"{sheet.sheet_name}!{addr(row, c)}"] = value
    parts = defaultdict(list)
    for r in item["records"]:
        category = category_name(r.get("circuit") or "CR")
        current_source = item.get("current_source", "measured")
        r.update(category=category, sheet_name=sheet.sheet_name, corrected_value=r["value"],
                 baseline=None, bulk_value=None, current_source=current_source)
        if current_source == "specified":
            r["specified_current_a"] = r["current_a"]
            r["current_a"] = None
        if not r["current_a"]:
            item["issues"].append("Check the actual measured current and sample identity.")
        parts[category].append(r)
    item["categories"] = list(parts)
    for category, records in parts.items():
        coordinate = records[0]["source_cells"]["value"]
        col = next(i for i in range(1, sheet.width + 1) if addr(1, i)[:-1] == coordinate.rstrip("0123456789"))
        if item["anchor"] == "E20":
            col += 1
        cells = {stat_label(at(sheet, r, 3)): (r, col) for r in range(1, len(sheet.rows) + 1)
                 if stat_label(at(sheet, r, 3)) in FIELDS}
        item["statistics"].append(statistics_row(item, records, category, sheet, cells))
    item["issues"] = list(dict.fromkeys(item["issues"]))
    return item


def _suspected_grid(sheet):
    # A Notes sheet may mention LLCR or a retest. Its wording is handled
    # elsewhere and is not evidence that a measurement grid went missing.
    for row in sheet.rows:
        if any(isinstance(cell, str) and re.fullmatch(r"(?:cable )?bulk\s*1", clean(cell), re.I)
               for cell in row):
            return True
        if sheet.sheet_name.strip().casefold() == "summary":
            if {"min", "max", "stdev"}.issubset(stat_label(cell) for cell in row):
                return True
    return False


def extract_resistance(tables):
    """Return one review block per stage without discarding per-category provenance."""
    macro, summaries, blocks, names, warnings, errors = [], [], [], [], [], []
    for sheet in tables:
        if summary_header(sheet):
            summaries.append(sheet)
        elif layouts_found := list(layouts(sheet)):
            if len(layouts_found) == 1:
                macro.append((sheet, layouts_found[0]))
            else:
                errors.append(f"Several resistance grids on {sheet.sheet_name}. Verify their scope.")
        elif current := cr_blocks(sheet):
            blocks.extend(_legacy_current(sheet, item) for item in current)
        elif sheet.sheet_name.strip().casefold() in {"cr", "contact resistance"}:
            warnings.append(f"Check the unrecognized CR layout on {sheet.sheet_name}.")
        elif _suspected_grid(sheet):
            errors.append(f"Unrecognized resistance layout on {sheet.sheet_name}. Check sample and point labels.")
        else:
            continue
        names.append(sheet.sheet_name)
    if len(summaries) > 1:
        errors.append("More than one resistance Summary. Check stage and category associations.")
    if macro:
        blocks.extend(_collect_macro(macro, summaries[0] if len(summaries) == 1 else None, errors, warnings))
    elif summaries:
        warnings.append("No raw resistance data corresponding to the Summary.")
    # Older readers copied these cells into every phase. Keep them separate
    # for an exact comparison of immutable v1 evidence, never as new findings.
    shared = {b["block_id"]: b.pop("shared_notes", {}) for b in blocks}
    return dict(blocks=blocks, warnings=list(dict.fromkeys(errors + warnings)), sheet_names=names,
                shared_notes={key: notes for key, notes in shared.items() if notes})
