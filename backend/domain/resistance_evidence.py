"""Join the resistance grids to their annotations without making new sources or decisions."""
from collections import defaultdict
import re

from .electrical_workbook_blocks import addr, clean, explicit_step, group_label, step_families
from .measurement_facts import _GUIDANCE, outside_findings
from .results_worksheet import _execution_issue
from .measurement_import import _link_notes, _locate_findings, extract
from .resistance_import import extract_resistance


_TEST = re.compile(r"(?<![a-z])(?:llcr|cr|(?:low[ -]level )?contact resistance)(?![a-z])", re.I)
_FIRST = re.compile(r"\binitial\b", re.I)
_PHASE = re.compile(r"\b(initial|final)\b", re.I)


def _risks(text):
    # A verdict about the next named test must not consume or override the
    # preceding observation. Leave commas within a single observation intact.
    parts = re.split(r"[;\n；。]|(?:[,，]|\band\b)\s*(?=(?:llcr|cr|ir|dwv)\b)", text, flags=re.I)
    for clause in parts:
        clause = clause.strip()
        if not clause:
            continue
        kinds = step_families({"test_item": clause})
        if kinds and not kinds.intersection({"cr", "llcr"}):
            continue
        note = _TEST.sub("", clause).strip(" .:：")
        if _GUIDANCE.search(note):
            continue
        if _execution_issue(condition="", description=note, method="", sample_note=""):
            yield clause, kinds, False, True
            continue
        for metric, repeat, failure in outside_findings(_TEST.sub("test", clause)):
            if not metric:
                yield clause, kinds, repeat, failure


def _owners(blocks):
    cells = defaultdict(list)
    for block in blocks:
        for entry in block["records"]:
            loc = entry["source_cells"]["value"]
            cells[entry["sheet_name"], loc.lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ")].append(block)
        if ref := block.get("summary_locator"):
            sheet, _, pos = ref.rpartition("!")
            cells[sheet, pos.lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ")].append(block)
    return cells


def _candidates(blocks, sheet_name, owners, clause, kinds):
    group = group_label(clause) or group_label(sheet_name)
    stage = _PHASE.search(clause)
    step = explicit_step(clause)
    local = [b for b in blocks if any(r["sheet_name"] == sheet_name for r in b["records"])]
    items = [b for b in blocks if not kinds or b["metric"] in kinds]
    for match in (
        [b for b in items if group and b["group"].casefold() == group.casefold()],
        [b for b in items if step and explicit_step(b["stage"]) == step],
        [b for b in items if stage and stage[1].casefold() in b["stage"].casefold()],
        owners, local,
    ):
        narrowed = [b for b in items if b in match]
        if narrowed:
            items = narrowed
    return items


def _attach_notes(tables, blocks, cross_sheets):
    alerts = {}
    cells = _owners(blocks)
    for sheet in tables:
        title = sheet.sheet_name
        for i, row in enumerate(([title], *sheet.rows)):
            for j, raw in enumerate(row, 1):
                if not isinstance(raw, str) or not raw.strip():
                    continue
                text = clean(raw)
                loc = f"{title}!{addr(i, j)}" if i else title
                if title in cross_sheets:
                    # An IR/DWV test can be explicitly referenced on a resistance sheet.
                    for group, step, (metric, _, _) in _locate_findings(text, group_label(title).casefold()):
                        if metric:
                            alerts.setdefault((group, metric, step), (loc, text))
                for clause, kinds, repeat, failure in _risks(text):
                    for block in _candidates(blocks, title, cells.get((title, str(i)), []), clause, kinds):
                        block["facts"][loc] = text
                        if repeat:
                            block["retest"] = True
                        if failure:
                            block["issues"].append(f"Check the adverse test record at {loc}.")
    return alerts


def _baselines(blocks):
    for block in blocks:
        if block["quantity"] != "delta":
            continue
        choices = [b for b in blocks if b["group"].casefold() == block["group"].casefold()
                   and b["metric"] == block["metric"] and b["quantity"] == "absolute"
                   and _FIRST.search(b["stage"])]
        if len(choices) != 1 or not block["group"]:
            block["issues"].append("Check the unique initial stage for this Group.")
        else:
            block["baseline_id"] = choices[0]["block_id"]


def extract_measurements(tables):
    """Parse each original once. Keep old IR/DWV blocks byte-equivalent."""
    result = extract_resistance(tables)
    blocks = result["blocks"]
    if not blocks:
        electrical = extract(tables)
        if result["warnings"]:
            electrical["warnings"].extend(result["warnings"])
        return dict(electrical, resistance_checked=True)
    other = [s for s in tables if s.sheet_name not in result["sheet_names"]]
    electrical = extract(other)
    warnings = result["warnings"]
    alerts = _attach_notes(tables, blocks, set(result["sheet_names"]) if electrical["blocks"] else set())
    _baselines(blocks)
    if electrical["blocks"]:
        warnings = warnings + electrical["warnings"]
        _link_notes(electrical["blocks"], alerts, warnings)
    return dict(blocks=blocks + electrical["blocks"], warnings=warnings)
