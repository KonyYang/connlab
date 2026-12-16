"""Recompute statistics from measured quantities, independent of cached Excel values."""
from decimal import Decimal
from statistics import mean, stdev

from backend.domain.electrical_workbook_blocks import addr, at, clean
from backend.domain.llcr_statistics import statistic_matches
from backend.domain.report_result_semantics import display, number


FIELDS = ("min", "max", "average", "stdev")


def statistics_for(values):
    """Return the same four unrounded values for review and the report projection."""
    values = tuple(values)
    return dict(min=display(min(values)), max=display(max(values)),
                average=display(mean(values)), stdev=display(stdev(values)) if len(values) > 1 else "0")


def stat_label(value):
    label = clean(value).casefold().replace(".", "").replace(" ", "")
    return {"avg": "average", "mean": "average", "stddev": "stdev", "stdevs": "stdev",
            "minimum": "min", "maximum": "max"}.get(label, label)


def _check_cached(item, stats, sheet, positions, key):
    cached = {}
    cells = {}
    for name, (row, column) in positions.items():
        cells[name] = f"{sheet.sheet_name}!{addr(row, column)}"
        value = clean(at(sheet, row, column))
        if value:
            cached[name] = value
    stats[key] = cached
    stats["summary_cells" if key == "cached" else "statistic_cells"] = cells
    # A workbook saved without any formula cache can be recomputed from raw cells.
    # A partially populated cache is evidence and must agree in all applicable fields.
    if not cached:
        return
    for name in FIELDS:
        if name == "stdev" and stats["count"] < 2 and name not in cached:
            continue
        pos = cells.get(name, sheet.sheet_name)
        try:
            value = number(cached.get(name))
            if not -324 <= value.adjusted() <= 308:
                raise ValueError("Cached statistic outside the Excel number range.")
        except ValueError:
            item["issues"].append(f"Missing or invalid {name} at {pos}.")
            continue
        if (not stats.get(name) or not statistic_matches(value, Decimal(stats[name]))
                or (name == "stdev" and value < 0)):
            item["issues"].append(
                f"The {name} at {pos} does not match the raw readings. "
                f"Cached {cached[name]} mΩ, recalculated {stats.get(name, 'unavailable')} mΩ."
            )


def statistics_row(item, records, category, sheet, local_cells, summary=None, summary_cells=None):
    values = [Decimal(r["value"]) for r in records if r["value"] is not None]
    stats = dict(category=category, quantity=item["quantity"], count=len(values),
                 anchor=item["anchor"], sheet_name=sheet.sheet_name, summary_cells={}, cached={})
    if values:
        stats.update(statistics_for(values))
    if len(values) != len(records) or not values:
        item["issues"].append(f"Check missing {category} measurements at {sheet.sheet_name}!{item['anchor']}.")
    if local_cells:
        _check_cached(item, stats, sheet, local_cells, "local_cached")
    if summary_cells:
        _check_cached(item, stats, summary, summary_cells, "cached")
    return stats
