"""Legacy contact matrices, cable readings and labelled instrument curves."""
import re

from backend.domain.electrical_workbook_blocks import addr, clean, group_label
from backend.domain.force_import_checks import finding
from backend.domain.force_import_evidence import _metadata, _new, _reading
from backend.domain.force_import_layout import _SAMPLE, part_name, statistics, text, unit


_ID = re.compile(r"(?:#\d+|\d+#)")
_POINT = re.compile(r"test point|position|测点", re.I)
_RETENTION = re.compile(r"retention|固持力", re.I)
_POLAR = re.compile(r"polari[sz]ation", re.I)


def _axes(sheet, row, left):
    """A report can put the sample headings above a second 'Force' heading."""
    if _POINT.fullmatch(text(sheet, row, left)) and _SAMPLE.fullmatch(text(sheet, row - 1, left)):
        headers = row - 1
    else:
        headers = row
    axis = []
    current = ("", "")
    for col in range(left + 1, len(sheet.rows[headers - 1]) + 1):
        sample = text(sheet, headers, col)
        if not _ID.fullmatch(sample):
            if axis:
                break
            continue
        if label := text(sheet, headers - 1, col):
            current = part_name(label), addr(headers - 1, col)
        axis.append((col, sample, *current))
    return headers, axis


def _point_grid(sheet, row, left, group):
    headers, axis = _axes(sheet, row, left)
    units = unit(text(sheet, headers - 1, left))
    if not axis or units not in {"N", "kgf", "kN", "mN", "lbf"}:
        return
    point = axis[0][0] - 1
    item = _new(sheet, row, left, "retention", group)
    current = ("", "")
    for r in range(row + 1, len(sheet.rows) + 1):
        position = text(sheet, r, point)
        if not position or statistics(position) or _POINT.fullmatch(position):
            break
        if point != left and (title := text(sheet, r, left)):
            current = part_name(title), addr(r, left)
        for col, sn, part, source in axis:
            cells = {"sample_id": addr(headers, col), "position": addr(r, point)}
            if current[0]:
                part, source = current
            if source:
                cells["part"] = source
            _reading(item, sheet, r, col, "retention", units, cells=cells,
                     sample_id=sn, part=part, position=position)
    if not item["records"]:
        return
    _metadata(sheet, item, 1, len(sheet.rows) + 1)
    # A range labels a batch. It does not assign individual curves to test points.
    for r, values in enumerate(sheet.rows, 1):
        if text(sheet, r, left).lower() == "id range":
            for col, *_ in axis:
                if value := text(sheet, r, col):
                    item["facts"][f"{sheet.sheet_name}!{addr(r, col)}"] = value
        elif r == headers:
            for j, title in enumerate(values, 1):
                if clean(title).lower() == "curve":
                    for k in range(row + 1, row + 1 + len(item["records"]) // len(axis)):
                        if value := text(sheet, k, j):
                            item["facts"][f"{sheet.sheet_name}!{addr(k, j)}"] = value
    return item


def _cable_grid(sheet, row, left, units):
    kind = "pull" if units == "mm" else "torsion"
    item = _new(sheet, row, left, kind)
    for r in range(row + 1, len(sheet.rows) + 1):
        sn = text(sheet, r, left)
        if not _ID.fullmatch(sn):
            break
        _reading(item, sheet, r, left + 1, kind, units, sample_id=sn,
                 part=text(sheet, row, left + 1),
                 cells={"sample_id": addr(r, left), "part": addr(row, left + 1)})
    if item["records"]:
        _metadata(sheet, item, 1, len(sheet.rows) + 1)
        return item


def auxiliary_tables(sheet):
    name = sheet.sheet_name
    retention = _RETENTION.search(name)
    cable = re.search(r"cable.*(?:offset|torsion|pull)", name, re.I)
    group = ""
    if _POLAR.search(name):
        yield from _polarisation(sheet)
        return
    for row, values in enumerate(sheet.rows, 1):
        for j, value in enumerate(values, 1):
            if not isinstance(value, str):
                continue
            label = clean(value)
            retention = retention or _RETENTION.search(label)
            group = group_label(label) or group
            if cable and unit(label) in {"mm", "°"} and re.match("cable", text(sheet, row, j + 1), re.I):
                if item := _cable_grid(sheet, row, j, unit(label)):
                    yield item
            if retention and (_POINT.fullmatch(label) or _SAMPLE.fullmatch(label)):
                if item := _point_grid(sheet, row, j, group):
                    yield item


def _polar_links(sheet, row, left):
    """Use the printed Curve cross-reference, never section order or plot colour."""
    labels = sheet.rows[row]
    if (text(sheet, row + 1, left + 2).lower() == "result"
            and text(sheet, row + 1, left + 3).lower() == "curve"):
        for r in range(row + 2, len(sheet.rows) + 1):
            if not text(sheet, r, left + 1):
                break
            yield (r, left + 3), (r, left + 1), (r, left + 2), text(sheet, r, left)
        return
    columns = []
    for col in range(left + 2, len(labels) + 1):
        if not _ID.fullmatch(text(sheet, row + 1, col)):
            break
        columns.append(col)
    if not columns:
        return
    # A second panel can continue the very same vertical Curve column.
    curve_col = columns[-1] + 1
    vertical = text(sheet, row + 1, curve_col).lower() == "curve"
    if not text(sheet, row + 1, curve_col) and text(sheet, row + 2, curve_col):
        vertical = any(text(sheet, r, curve_col).lower() == "curve" for r in range(1, row))
    part = f"{text(sheet, row + 2, left)} / {text(sheet, row, columns[0])}"
    for n, col in enumerate(columns):
        r = row + 2 + n
        coordinate = (r, columns[-1] + 1) if vertical else (row + 2 + len(columns), col)
        if vertical or text(sheet, coordinate[0], left + 1).lower() == "curve":
            yield coordinate, (r, left + 1), (r, col), part


def _instrument(sheet):
    for i, values in enumerate(sheet.rows, 1):
        for j, label in enumerate(values, 1):
            if clean(label).casefold() not in {"curve", "specification"}:
                continue
            for col in range(j + 1, len(values) + 1):
                header = text(sheet, i, col)
                if (header.casefold().startswith("max") and (unit(header) or unit(text(sheet, i + 1, col))) == "N"):
                    yield i, j, col


def _polarisation(sheet):
    links = {}
    issues = []
    for i, row in enumerate(sheet.rows[:-1], 1):
        for j, value in enumerate(row, 1):
            if not _POLAR.fullmatch(clean(value)):
                continue
            for curve, sn, observation, part in _polar_links(sheet, i, j):
                key = text(sheet, *curve)
                if not key or key in links:
                    issues.append(f"Check the polarisation curve mapping at {addr(*curve)}.")
                links[key] = dict(sample_id=text(sheet, *sn), part=part, observation=text(sheet, *observation),
                                  cells={"sample_id": addr(*sn), "observation": addr(*observation),
                                         "curve_link": addr(*curve)})
    # A vertical list of curves alone is not a sample-to-code assignment.
    for top, curve_col, value_col in _instrument(sheet):
        item = _new(sheet, top, value_col, "polarisation")
        seen = set()
        for r in range(top + 1, len(sheet.rows) + 1):
            curve = text(sheet, r, curve_col)
            if not re.fullmatch(r"\d+(?:\.\d+)?", curve):
                if statistics(curve) or (seen and not curve) or curve.casefold() == "curve":
                    break
                continue
            if links and curve not in links:
                continue  # The mixed sheet contains a distinct Mis-mating section.
            seen.add(curve)
            row = links.get(curve, {"cells": {}})
            _reading(item, sheet, r, value_col, "polarisation", "N", curve=curve, quantity="peak",
                     **(row | {"cells": row["cells"] | {"curve": addr(r, curve_col)}}))
        if not item["records"]:
            continue
        item["issues"].extend(issues)
        if not links or set(links) != seen:
            item["issues"].append("Identify the polarisation samples and curves separately from Mis-mating.")
        stop = len(sheet.rows) + 1
        for i, row in enumerate(sheet.rows, 1):
            if any("item/process" in clean(v).casefold() for v in row) and any(_POLAR.search(clean(v)) for v in row):
                # Figures and empty rows can separate a finding from its process.
                # Only the next information form starts a new condition scope.
                for j in range(i + 1, stop):
                    if any(re.match(r"^(?:ltr|test date|test condition|item/process)\s*[:：]", clean(v), re.I)
                           for v in sheet.rows[j - 1]):
                        stop = j
                        break
                break
        _metadata(sheet, item, 1, stop)
        for i in range(stop, len(sheet.rows) + 1):
            for j, value in enumerate(sheet.rows[i - 1], 1):
                if _POLAR.search(clean(value)):
                    finding(item, f"{sheet.sheet_name}!{addr(i, j)}", clean(value))
        yield item
        return
