"""Locate historical macro measurement tables by header relationships."""
from dataclasses import dataclass
from decimal import Decimal
import re

from backend.domain.electrical_workbook_blocks import addr, at, clean, group_label
from backend.domain.report_result_semantics import number
from backend.domain.resistance_import_statistics import FIELDS, stat_label

RECORD_POINT_CATEGORY = "Point Category"
STAGE_POINT_SCOPE = "Stage Point Scope"
STAGE_NOT_SCHEDULED = "Not scheduled"
STAGE_TEST_CONDITION = "Stage Test Condition"
STAGE_SPECIFIED_CURRENT = "Stage Specified Current (A)"
STAGE_MEASURED_CURRENT = "Stage Measured Current (A)"


def resistance_heading(value):
    return bool(re.fullmatch(r"(?:(?:cable\s+)?bulk\s+)?resistance", clean(value), re.I))


def _unit(value):
    return re.sub(r"^(?i:unit)\s*[:：]\s*", "", clean(value))


def numeric(value):
    # Bound exponents before Decimal arithmetic or fixed-point serialization.
    result = number(value)
    if not -324 <= result.adjusted() <= 308:
        raise ValueError("Reading outside the workbook numeric range.")
    return result


def category_name(value):
    name = clean(value)
    name = re.sub(r"[\s_-]+(?:pins?|contacts?)$", "", name, flags=re.I)
    label = name.casefold()
    if label in {"p", "hp", "pwr", "power", "high power", "电源", "功率"}:
        return "Power"
    if label in {"s", "sig", "signal", "信号"}:
        return "Signal"
    return name


@dataclass(frozen=True)
class Layout:
    metric: str
    top: int
    header: int
    point: int
    end: int
    unit: str
    bulk_unit: str

    @property
    def bulk_col(self):
        return self.point - 1

    @property
    def bulk_range(self):
        return f"{addr(self.top+1, self.bulk_col)}:{addr(self.top+3, self.bulk_col)}"

    def bulk(self, sheet):
        values = [numeric(at(sheet, r, self.bulk_col)) for r in range(self.top + 1, self.top + 4)]
        if any(v < 0 for v in values):
            raise ValueError("Invalid negative bulk correction.")
        return sum(values) / Decimal(3)


def _serial(value):
    return bool(re.fullmatch(r"s\s*/?\s*n|serial\s+no\.?", clean(value), re.I))


def layouts(sheet):
    """The correction column precedes the raw point column, never its calculated copy."""
    heads = {}
    for row, cells in enumerate(sheet.rows, 1):
        for col, value in enumerate(cells, 1):
            if not isinstance(value, str):
                continue
            if col >= 2 and resistance_heading(value):
                heads[col] = ("llcr", row)
            elif col >= 2 and clean(value).casefold() == "voltage":
                heads[col] = ("cr", row)
            if not _serial(value) or col - 1 not in heads:
                continue
            metric, top = heads[col - 1]
            if row <= top + 3:
                continue
            unit = _unit(at(sheet, row, col - 2))
            bulk_unit = _unit(at(sheet, top, col - 2))
            # A generated raw unit may be an Excel reference with an empty cache.
            end = next((j for j in range(col + 1, len(cells) + 1)
                        if re.match(r"unit\s*[:：]", clean(cells[j-1]), re.I)
                        or _serial(at(sheet, row, j + 2)) or stat_label(cells[j-1]) in FIELDS),
                       sheet.width + 1)
            yield Layout(metric, top, row, col, end, unit or bulk_unit, bulk_unit or unit)


def summary_header(sheet):
    if sheet:
        for i, row in enumerate(sheet.rows, 1):
            for j, value in enumerate(row, 1):
                if isinstance(value, str) and clean(value).casefold() == "test step":
                    return i, j
    return None


def summary_stages(sheet):
    result = {}
    header = summary_header(sheet)
    if not header:
        return result
    first, col = header
    group = ""
    for r in range(first + 2, len(sheet.rows) + 1):
        group = group_label(at(sheet, r, col)) or group
        stage = clean(at(sheet, r, col + 1))
        if stage:
            result.setdefault(group.casefold(), []).append((stage, f"{sheet.sheet_name}!{addr(r, col+1)}"))
    return result
