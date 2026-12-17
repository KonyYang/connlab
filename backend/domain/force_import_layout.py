"""Locate quantitative mechanical columns without depending on Office objects."""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import re

from backend.domain.electrical_workbook_blocks import at, clean, group_label
from backend.domain.force_semantics import force_directions, is_mis_mating
from backend.domain.resistance_import_statistics import stat_label


_SAMPLE_PART = re.compile(
    r"(#?\d+#?)[- _]+(Orange|Black|Rec|Recept|Receptacle|Header|Plug|Busbar|Board|Pin|Socket)", re.I)
_PART = re.compile(r"(?:Pin|Socket|Header|Recept(?:acle)?|Rec|Plug|Board|Busbar|Cable)\b", re.I)
_COLOUR = re.compile(r"(?:orange|black|blue|red|green|white|grey|gray|yellow|brown|purple|橙色?|黑色?)", re.I)
_SAMPLE = re.compile(r"(?:s\s*/?\s*n|(?:sample|specimen)(?:\s*(?:id|no\.?|number|#))?|样品(?:编号)?)", re.I)
_CURVE = re.compile(r"(?:(?:initial|final)\s+id|curve(?:\s*(?:id|no\.?|#))?|test id|曲线(?:编号)?)", re.I)
_STAGE = re.compile(r"(?:initial|final|after|before|step\s*\d|re[ -]?test)\b.*|(?:初测|终测|复测).*", re.I)
_UNIT = re.compile(r"(?:\bunits?\s*[:：]?\s*[\[(（]?|[\[(（])\s*(kgf|[km]?N|lbf|mm|°|⁰|deg|N[.· ]m)\s*[\])）]?$", re.I)
_STATS = {"min", "max", "average", "stdev", "mini", "maxi", "sdev", "avrg", "range", "rang",
          "cpk", "n", "count", "std", "标准差", "最小值", "最大值", "平均值"}
_FIELDS = {
    "colour": r"colou?r|颜色", "part": r"part|component|部件", "position": r"position|test point|测点",
    "observation": r"observations?|actual observation|result|remarks?|notes?|观察|备注|结果",
    "duration_s": r"(?:actual |measured )?(?:hold |holding )?(?:duration|time)\s*[\[(]s[\])]|持续时间\(s\)",
    "stage": r"stage|phase|阶段", "group": r"group|组",
}
_HOLD = re.compile(r"\b(?:hold|keep|maintain(?:ed)?)\b|\d\s*N\s*/\s*\d+\s*s\b|保持", re.I)


_NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d{1,3})?")


def _number(raw):
    token = clean(raw).replace("−", "-")
    if len(token) > 100 or not _NUMBER.fullmatch(token):
        return ""
    try:
        value = Decimal(token)
    except InvalidOperation:
        return ""
    if not -324 <= value.adjusted() <= 308:
        return ""
    return format(value, "f")


def sample_parts(value: str) -> dict:
    """Only an explicit separator and descriptor identify a compound sample."""
    match = _SAMPLE_PART.fullmatch(value)
    if not match:
        return {"sample": value, "colour": "", "part": ""}
    label = match[2].capitalize()
    colour = label if _COLOUR.fullmatch(label) else ""
    return {"sample": "#" + match[1].strip("#"), "colour": colour,
            "part": "" if colour else part_name(label)}


def part_name(label):
    return "Receptacle" if label.casefold() in {"rec", "recept"} else label


def text(sheet, row, col):
    return clean(at(sheet, row, col))


def unit(value):
    match = _UNIT.search(value)
    if not match:
        return ""
    word = match[1]
    if word == "MN":  # A case change would turn meganewtons into millinewtons.
        return ""
    return {"n": "N", "kn": "kN", "mn": "mN", "⁰": "°", "deg": "°", "n.m": "N·m",
            "n m": "N·m", "n·m": "N·m"}.get(word.lower(), word.lower())


def statistics(label):
    return stat_label(label) in _STATS or label.lower().startswith(("original stat", "statistics"))


def _direction(label, retention, hold):
    name = _UNIT.sub("", label).strip()
    name = re.sub(r"^((?:initial|final)\s+)", "", name, flags=re.I)
    if re.fullmatch(r"(?:hold(?: force)?|fend section(?: 1)?|保持力)", name, re.I):
        return "hold"
    if re.fullmatch(r"(?:peak )?(?:contact )?retention(?: force)?|固持力", name, re.I):
        return "retention"
    if re.fullmatch(r"pull(?: force)?|拉力", name, re.I):
        return "pull"
    if re.fullmatch(r"torsion|torque|rotation|扭矩", name, re.I):
        return "torsion"
    if re.fullmatch(r"polari[sz]ation(?: force)?", name, re.I):
        return "polarisation"
    if retention and (_PART.fullmatch(name) or name.lower() in {"peak", "fmax", "force", "mating"}):
        return "hold" if hold else "retention"
    # One legacy report caption transposes the 'it'. Keep the original in facts.
    name = re.sub("wtihdraw", "withdraw", name, flags=re.I)
    if re.fullmatch(r"(?:(?:un[ -]?)?mating|withdraw(?:al)?|insert(?:ion)?|unplug(?:ging)?|u?mf)"
                    r"(?: force)?|插入(?:力)?|拔出(?:力)?", name, re.I):
        return next(iter(force_directions(name)), "")
    return ""


@dataclass(frozen=True)
class Column:
    col: int
    direction: str
    group: str
    stage: str
    unit: str
    conflicting_unit: bool
    part: str
    colour: str
    curve: int


@dataclass(frozen=True)
class Grid:
    top: int
    header: int
    left: int
    right: int  # exclusive
    sample: int
    fields: dict
    columns: tuple[Column, ...]


def _markers(row):
    return [(j, clean(v)) for j, v in enumerate(row, 1) if isinstance(v, str) and v.strip()]


def _segments(headers, samples, width):
    # The raw instrument table and an operator's summary can occupy the same rows.
    curves = [j for j, v in headers if _CURVE.fullmatch(v)]
    if not samples:
        for start, stop in zip(curves, curves[1:] + [width + 1]):
            yield start, stop, 0
        return
    descriptors = {j for j, v in headers if any(re.fullmatch(p, v, re.I) for p in _FIELDS.values())}
    starts = []
    for sample in samples:
        start = sample
        while start - 1 in descriptors or start - 1 in curves:
            start -= 1
        starts.append(start)
    if curves and curves[0] < starts[0]:
        yield curves[0], starts[0], 0
    for i, start in enumerate(starts):
        yield start, starts[i + 1] if i + 1 < len(starts) else width + 1, samples[i]


def _fields(headers, sample, first, sheet, row):
    result = {}
    for col, label in headers:
        for key, pattern in _FIELDS.items():
            if re.fullmatch(pattern, label, re.I):
                result[key] = col
    # Older worksheets leave the colour column untitled, even under a merged SN.
    if sample:
        for col in range(sample + 1, first):
            if col in result.values():
                continue
            first_value = text(sheet, row + 1, col)
            if _COLOUR.fullmatch(first_value):
                result["colour"] = col
            elif _PART.fullmatch(first_value):
                result["part"] = col
    return result


def _band_value(band, col, predicate):
    available = [(j, v) for j, v in band if predicate(v)]
    if not available:
        return ""
    # Some forms put the one group label above the last direction.
    return next((value for j, value in reversed(available) if j <= col), available[0][1])


def _column(col, label, direction, band, curves, fields, context):
    group = group_label(_band_value(band, col, group_label))
    phase = _band_value(band, col, _STAGE.fullmatch)
    if match := re.match(r"^(initial|final)\s+", label, re.I):
        phase = match[1]
    header_unit = unit(_band_value(band, col, unit))
    unit_name = unit(label) or header_unit
    part = part_name(_band_value(band, col, _PART.fullmatch))
    colour = "" if "colour" in fields else _band_value(band, col, _COLOUR.fullmatch)
    plain = _UNIT.sub("", label).strip()
    if _PART.fullmatch(plain):
        part = part_name(plain)
    elif not part and "part" not in fields:
        if hint := re.search(r"\b(Header|Receptacle|Pin|Socket)\s+(?:Curve|keep|hold|[\d.]+\s*N)", context, re.I):
            part = hint[1]
    curve = 0
    if curves:
        named = [k for k, v in curves if phase and v.casefold().startswith(phase.casefold())]
        curve = named[0] if len(named) == 1 else min((k for k, _ in curves), key=lambda k: abs(col - k))
    return Column(col, direction, group, phase, unit_name,
                  bool(header_unit and header_unit != unit_name), part, colour, curve)


def _grid(sheet, row, top, left, right, sample, headers, previous):
    if previous and any(v.lower().startswith("original stat") for _, v in previous[-1]):
        return
    header = [(j, v) for j, v in headers if left <= j < right]
    near = [(j, v) for line in previous for j, v in line]
    band = [(j, v) for j, v in near if left <= j < right and
            (not _STAGE.fullmatch(v) or not re.search(r"date|id\b", v, re.I))]
    context = " ".join(v for _, v in near)
    if is_mis_mating(context) or is_mis_mating(sheet.sheet_name):
        return
    retention = re.search(r"retention|固持力", sheet.sheet_name + " " + context, re.I)
    hold = _HOLD.search(context)
    candidates = [(j, v, d) for j, v in header if (d := _direction(v, retention, hold))]
    if not candidates:
        return
    if any(re.match("fend section", v, re.I) for _, v, _ in candidates):
        candidates = [(j, v, d) for j, v, d in candidates if not v.casefold().startswith("fmax")]
    first = candidates[0][0]
    fields = _fields(header, sample, first, sheet, row)
    curves = [(j, v) for j, v in header if _CURVE.fullmatch(v)]
    if not curves and sample > 1 and re.search(r"\bcurve\b", context + " " + " ".join(v for _, v in headers), re.I):
        if text(sheet, row + 1, sample - 1) and not text(sheet, row, sample - 1):
            curves = [(sample - 1, "Curve")]
    context += " " + " ".join(v for _, v in headers)
    columns = tuple(_column(j, v, d, band, curves, fields, context)
                    for j, v, d in candidates)
    if not any(c.unit for c in columns) and re.search(
            r"\b(?:LLCR|CR|IR|DWV)\b|[ΩΩ]|\b[mμµun]A\b", sheet.sheet_name + " " + context, re.I):
        return
    return Grid(top, row, left, right, sample, fields, columns)


def grids(sheet):
    """Support either a flat SN/force row or a two-level Group/phase/direction band."""
    previous = []
    for row, cells in enumerate(sheet.rows, 1):
        headers = _markers(cells)
        if any(v.lower() == "sample id" for _, v in headers):
            headers = [(j, "Curve" if v.lower() == "specimen no." else v) for j, v in headers]
        samples = [j for j, v in headers if _SAMPLE.fullmatch(v)]
        if not samples and previous:
            samples = [j for j, v in previous[-1] if _SAMPLE.fullmatch(v) and not text(sheet, row, j)]
        if samples or any(_CURVE.fullmatch(v) for _, v in headers):
            for left, right, sample in _segments(headers, samples, len(cells)):
                if grid := _grid(sheet, row, max(1, row - len(previous)), left, right,
                                 sample, headers, previous):
                    yield grid
        previous = [*previous[-2:], headers]
