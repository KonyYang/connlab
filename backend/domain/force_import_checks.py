"""Cross-check force sources without inferring an identity from their row order."""
from collections import defaultdict
from decimal import Decimal
import re

from backend.domain.electrical_workbook_blocks import addr, at, clean
from backend.domain.force_import_layout import _number, statistics, text, unit
from backend.domain.llcr_statistics import statistic_matches
from backend.domain.measurement_facts import _statements, is_verdict_note, outside_findings, record_note
from backend.domain.resistance_import_statistics import FIELDS, stat_label, statistics_for
from backend.domain.results_worksheet import _execution_issue


def check_statistics(sheet, grid, item, end):
    """Cached summaries can contradict measurements but can never replace them."""
    if grid.fields.keys() & {"group", "stage"}:
        return  # An aggregate across multiple stages has no clear per-stage meaning.
    readings = defaultdict(list)
    last = grid.header
    for record in item["records"]:
        cell = record["source_cells"]["value"]
        letters, row = re.fullmatch(r"([A-Z]+)(\d+)", cell).groups()
        last = max(last, int(row))
        if record["value"]:
            readings[letters].append(Decimal(record["value"]))
    expected = {}
    for row in range(last + 1, end):
        names = [stat_label(text(sheet, row, col)) for col in range(grid.left, grid.columns[0].col)]
        key = next((label for label in names if label in FIELDS), "")
        if not key:
            break
        for column in grid.columns:
            col = column.col
            letters = addr(row, col).rstrip("0123456789")
            raw = text(sheet, row, col)
            if not raw or letters not in readings:
                continue
            if len(readings[letters]) == 1 and key == "stdev" and raw.lower() == "n/a":
                continue
            if letters not in expected:
                expected[letters] = statistics_for(readings[letters])
            position = f"{sheet.sheet_name}!{addr(row, col)}"
            item["facts"][position] = raw
            number = _number(raw)
            if not number or not statistic_matches(Decimal(number), Decimal(expected[letters][key])):
                item["issues"].append(f"Check the recorded {key} against the readings at {position}.")


def _signed_pair(sheet):
    for row, cells in enumerate(sheet.rows, 1):
        labels = [clean(v).casefold() for v in cells]
        if "specification" not in labels or "rmax" not in labels:
            continue
        identity = labels.index("specification") + 1
        cols = {}
        for j, label in enumerate(labels, 1):
            if label not in {"max", "rmax"}:
                continue
            symbol = unit(text(sheet, row + 1, j))
            if symbol in {"kgf", "N"}:
                cols["mating" if label == "max" else "unmating"] = (j, symbol)
        if len(cols) == 2:
            return row, identity, cols
    return None


def signed_curves(sheet, items):
    """Link the bidirectional instrument series only by an explicit, unique curve ID."""
    paired = [item for item in items if item["kind"] == "mating"]
    if not paired or not (source := _signed_pair(sheet)):
        return
    header, id_col, columns = source
    curves = defaultdict(list)
    for row in range(header + 2, len(sheet.rows) + 1):
        identifier = text(sheet, row, id_col)
        if statistics(identifier):
            break
        if re.fullmatch(r"\d+(?:[.,]\d+)?", identifier):
            curves[identifier].append(row)
    used = {}
    for item in paired:
        for record in item["records"]:
            direction, curve = record["direction"], record["curve"]
            key = direction, curve
            pos = record["source_cells"]["value"]
            if len(curves[curve]) != 1 or key in used:
                issue = f"Check the instrument curve identity for {pos}."
                item["issues"].append(issue)
                if key in used:
                    used[key]["issues"].append(issue)
                continue
            used[key] = item
            row = curves[curve][0]
            col, units = columns[direction]
            raw = at(sheet, row, col)
            actual = _number(raw)
            value = record["value"]
            origin = addr(row, col)
            if not (actual and value and units == record["unit"]):
                item["issues"].append(f"Check the force and unit at {origin} and {pos}.")
                continue
            signed, report = Decimal(actual), Decimal(value)
            if signed != report and not (direction == "unmating" and signed < 0 and -signed == report):
                item["issues"].append(f"Conflicting readings at {origin} and {pos}.")
            item["facts"][f"{sheet.sheet_name}!{pos}"] = record["raw_value"]
            record.update(raw_value=str(raw), value=actual)
            record["source_cells"].update(value=origin, summary=pos, instrument_id=addr(row, id_col))
    if any((direction, curve) not in used for direction in columns for curve in curves):
        for item in paired:
            item["issues"].append("Check unassigned readings in the original instrument table.")


_PHASE = re.compile(r"\b(initial|final|after|before)\b", re.I)
_NOTE_SHEET = re.compile(r"notes?|remarks?|observations?|comments?|说明|备注|异常|复测", re.I)
_KIND = {
    "mating": r"\b(?:u?mf|(?:un-?)?mating|withdraw(?:al)?)\b|插拔力",
    "retention": r"\bretention\b|固持力", "hold": r"\bhold\b|保持力",
    "pull": r"\b(?:pull|offset)\b", "torsion": r"\b(?:torsion|torque)\b",
    "polarisation": r"\bpolari[sz]ation\b",
}


_GROUP = re.compile(r"\bgroup\s+([a-z0-9]+(?:[.-][a-z0-9]+)*)", re.I)
_DAMAGE = r"(?:damage|separation|breakage|slippage|disengagement)"
_DAMAGE_SIGNAL = re.compile(rf"\b{_DAMAGE}\s+(?:(?:was|is)\s+)?(?:observed|detected|found|occurred)\b", re.I)
_NO_DAMAGE = re.compile(
    rf"\b(?:no|without)\s+(?:evidence of\s+)?(?:visible\s+)?{_DAMAGE}"
    rf"(?:\s*(?:or|and|/)\s*(?:visible\s+)?{_DAMAGE})*\b", re.I)


def is_force_note(note):
    return is_verdict_note(note) or bool(_DAMAGE_SIGNAL.search(note))


def _relevant(item, note):
    # Split before applying the electrical reader's inherited metric. A preceding
    # LLCR verdict must not convert a separately labelled Final MF into LLCR.
    group, phases, kinds = set(), set(), set()
    name = (item.get("group") or item.get("sheet_group") or "").casefold()
    source = {s.casefold() for s in _PHASE.findall(item.get("stage", ""))}
    for part in _statements(note):
        labels = {label.casefold() for label in _GROUP.findall(part)}
        if labels and labels != group:
            group, phases, kinds = labels, set(), set()
        phases = {s.casefold() for s in _PHASE.findall(part)} or phases
        kinds = {key for key, pattern in _KIND.items() if re.search(pattern, part, re.I)} or kinds
        if name and group and name not in group:
            continue
        if source and phases and source.isdisjoint(phases):
            continue
        if (not kinds or item["kind"] in kinds) and is_force_note(part):
            yield part


def finding(item, pos, note):
    """Route individual clauses from workbook notes or a PDF line to the affected test."""
    if not is_force_note(note):
        return
    messages = []
    for part in _relevant(item, note):
        if item["kind"] == "polarisation":
            for metric, repeat, adverse in outside_findings(part):
                if metric == "dwv":
                    item["retest"] |= repeat
                    if adverse:
                        item["issues"].append(f"Review the dielectric finding for polarisation at {pos}.")
                    messages.append(part)
        message = record_note(item, pos, part)
        if not message:
            continue
        messages.append(message)
        if _execution_issue(condition="", description=message, method="", sample_note=""):
            item["issues"].append(f"Review incomplete mechanical test coverage at {pos}.")
        if _DAMAGE_SIGNAL.search(_NO_DAMAGE.sub(" ", message)):
            item["issues"].append(f"Review the observed mechanical damage or separation at {pos}.")
    if messages:
        item["facts"][pos] = "; ".join(dict.fromkeys(messages))


def check_notes(tables, blocks):
    """Unscoped adverse notes remain reviewable even when stored apart from the table."""
    for sheet in tables:
        if not _NOTE_SHEET.search(sheet.sheet_name):
            continue
        for row, values in enumerate(sheet.rows, 1):
            texts = [(j, clean(v)) for j, v in enumerate(values, 1) if isinstance(v, str) and v.strip()]
            if not texts:
                continue
            note = " ".join(value for _, value in texts)
            if not is_force_note(note):
                continue
            pos = f"{sheet.sheet_name}!{addr(row, texts[0][0])}"
            for item in blocks:
                finding(item, pos, note)
