"""Read-only force measurements. The caller owns mapping, decisions and adoption."""
from collections import defaultdict
import re

from backend.domain.electrical_workbook_blocks import addr, group_label
from backend.domain.force_import_checks import check_notes, check_statistics, signed_curves
from backend.domain.force_import_evidence import _new, _reading, _metadata, _LABEL
from backend.domain.force_import_layout import (
    _HOLD, _SAMPLE, grids, part_name, sample_parts, statistics, text,
)
from backend.domain.force_import_tables import auxiliary_tables

_FORCE_TITLE = re.compile(
    r"\b(?:retention|torsion|withdraw|polari[sz]ation|hold force|pull force)\b|"
    r"(?:mating|mf[_ /&-]+umf|cable offset|插拔力|保持力|固持力)", re.I)
_FORCE_CELL = re.compile(
    r"^(?:units?\s*[:：(]\s*(?:kgf|[mk]?N)\b|(?:initial |final )?(?:u?mf\b|(?:un-?)?mating\b|"
    r"w(?:it|ti)hdraw|insertion force|拔出力|插入力)|(?:contact |peak )?retention|hold force|"
    r"fend section|pull force|torsion|torque|polari[sz]ation force|fmax\s*[\[(]N)", re.I)


def _details(sheet, grid, row, sample_row, column):
    values, cells, conflicts = {}, {}, []
    if grid.sample and sample_row:
        raw_id = text(sheet, sample_row, grid.sample)
        parts = sample_parts(raw_id)
        values["sample_id"] = parts.pop("sample")
        cells["sample_id"] = addr(sample_row, grid.sample)
        for field, name in parts.items():
            if name:
                values[field] = name
                cells[field] = cells["sample_id"]
    for key, label in (("part", column.part), ("colour", column.colour)):
        if label and values.setdefault(key, label).casefold() != label.casefold():
            conflicts.append(f"Conflicting {key} for {addr(row, column.col)}.")
    if column.curve:
        values["curve"] = text(sheet, row, column.curve)
        cells["curve"] = addr(row, column.curve)
    for field, index in grid.fields.items():
        if value := text(sheet, row, index):
            value = part_name(value) if field == "part" else value
            if field in values and values[field].casefold() != value.casefold():
                conflicts.append(f"Conflicting {field} at {addr(row, index)}.")
            values[field] = value
            cells[field] = addr(row, index)
    if column.conflicting_unit:
        conflicts.append(f"Conflicting unit at {addr(grid.header, column.col)}.")
    return values, cells, conflicts


def _sections(sheet, grid, end):
    sections = {}
    sample_row = 0
    gap = None
    for row in range(grid.header + 1, end):
        sample = text(sheet, row, grid.sample)
        identity = [text(sheet, row, col) for col in range(grid.left, grid.columns[0].col)]
        if any(statistics(v) or _LABEL.match(v) or _SAMPLE.fullmatch(v) for v in identity):
            break
        if not any(identity) and not any(text(sheet, row, c.col) for c in grid.columns):
            gap = gap or row
            sample_row = 0
            continue
        if gap:
            if not any(text(sheet, row, c.col) for c in grid.columns):
                break
            for item in sections.values():
                item["issues"].append(f"Check the gap in the source measurements at row {gap}.")
            gap = None
        if sample:
            sample_row = row
        elif not any(text(sheet, row, grid.fields.get(k, 0)) for k in ("part", "colour", "position")):
            sample_row = 0  # A blank SN alone is not proof that the preceding sample applies.
        occurrence = defaultdict(int)
        for column in grid.columns:
            values, cells, conflicts = _details(sheet, grid, row, sample_row, column)
            stage = values.pop("stage", column.stage)
            group = values.pop("group", column.group)
            group = group_label(group) or group
            kind = "mating" if column.direction == "unmating" else column.direction
            token = (group, stage, kind, column.direction, column.part, column.colour)
            key = group, stage, kind, occurrence[token]
            occurrence[token] += 1
            if key not in sections:
                item = _new(sheet, grid.header, column.col, kind, group, stage)
                if "stage" in grid.fields or "group" in grid.fields:
                    item["block_id"] += ":" + addr(row, column.col)
                sections[key] = item
            item = sections[key]
            item["issues"].extend(conflicts)
            heading = addr(grid.header, column.col)
            name = text(sheet, grid.header, column.col)
            item["facts"][f"{sheet.sheet_name}!{heading}"] = name
            if kind == "hold" and "fmax" in name.casefold():
                values["quantity"] = "peak"
                item["issues"].append(f"Peak at {heading} does not establish held force.")
            if grid.sample and not sample_row:
                item["issues"].append(f"Missing sample at {addr(row, grid.sample)}.")
            if column.curve and not values["curve"]:
                item["issues"].append(f"Missing curve at {cells['curve']}.")
            _reading(item, sheet, row, column.col, column.direction, column.unit,
                     cells=cells, **values)
    return sections.values()


def _validate(item):
    seen, curves = set(), set()
    for r in item["records"]:
        identity = (r["direction"], r["sample_id"] or r["curve"], r["colour"], r["part"], r["position"])
        if identity in seen:
            item["issues"].append(f"Duplicate measurement at {r['source_cells']['value']}.")
        seen.add(identity)
        curve = r["direction"], r["curve"], r["part"]
        if r["curve"] and curve in curves:
            item["issues"].append(f"Duplicate curve at {r['source_cells']['value']}.")
        curves.add(curve)
    item["issues"] = list(dict.fromkeys(item["issues"]))


def _quantitative(sheet):
    layouts = list(grids(sheet))
    starts = sorted({g.header for g in layouts})
    bounds = dict(zip(starts, [*starts[1:], len(sheet.rows) + 1]))
    for grid in layouts:
        end = bounds[grid.header]
        first = 1 if grid.header == starts[0] else grid.top
        for item in _sections(sheet, grid, end):
            if item["kind"] == "hold":
                # A separate figure caption can precede the FEnd grid by many rows.
                for i in range(grid.header - 1, 0, -1):
                    if i in bounds:
                        break
                    if any(isinstance(v, str) and _HOLD.search(v) and re.search(r"\d\s*N\b", v, re.I)
                           for v in sheet.rows[i - 1]):
                        first = min(first, i)
                        break
            check_statistics(sheet, grid, item, end)
            _metadata(sheet, item, first, end)
            yield item


def extract_force(tables, *, compare_scopes=True):
    """Return independent review units. Never choose between competing sources."""
    tables = tuple(tables)
    blocks, warnings, used = [], [], set()
    scopes = {}
    for sheet in tables:
        if not _FORCE_TITLE.search(sheet.sheet_name) and not any(
                isinstance(cell, str) and _FORCE_CELL.match(cell.strip()) for row in sheet.rows for cell in row):
            continue
        local = list(_quantitative(sheet))
        local.extend(auxiliary_tables(sheet))
        if not local and _FORCE_TITLE.search(sheet.sheet_name):
            warnings.append(f"{sheet.sheet_name}: Check the force layout and measurement coverage.")
        if not local:
            continue
        if any(item["kind"] == "retention" for item in local) and not any(item["kind"] == "hold" for item in local):
            if any(isinstance(v, str) and _HOLD.search(v) and re.search(r"\d\s*N\b", v, re.I)
                   for row in sheet.rows for v in row):
                warnings.append(f"{sheet.sheet_name}: A hold condition has no identifiable held-force readings.")
                for item in local:
                    if item["kind"] == "retention":
                        item["requires_hold"] = True
        signed_curves(sheet, local)
        used.add(sheet.sheet_name)
        for item in local:
            _validate(item)
            group = item["group"] or item["sheet_group"]
            scope = group.casefold(), item["stage"].casefold(), item["kind"]
            if compare_scopes and scope in scopes:
                warnings.append(f"Review competing force sources {scopes[scope]} and {item['block_id']}.")
            scopes[scope] = item["block_id"]
            blocks.append(item)
    if blocks:
        check_notes(tables, blocks)
    return dict(blocks=blocks, warnings=warnings, sheet_names=used)
