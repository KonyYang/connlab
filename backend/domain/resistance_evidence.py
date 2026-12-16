"""Join the resistance grids to their annotations without making new sources or decisions."""
from collections import defaultdict
import re

from .electrical_workbook_blocks import addr, clean, explicit_step, group_label, step_families
from .measurement_facts import outside_findings
from .measurement_import import extract
from .resistance_import import extract_resistance


_TEST = re.compile(r"(?<![a-z])(?:llcr|cr|(?:low[ -]level )?contact resistance)(?![a-z])", re.I)
_FIRST = re.compile(r"\binitial\b", re.I)
_PHASE = re.compile(r"\b(initial|final)\b", re.I)


def _risks(text):
    # Use the same negative statements, test instructions and failure rules as
    # IR/DWV. Keep the original statement and its address as the audit fact.
    for clause in re.split(r"[;\n；。]", text):
        if not clause:
            continue
        kinds = step_families({"test_item": clause})
        if kinds and not kinds.intersection({"cr", "llcr"}):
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


def _attach_notes(tables, blocks):
    cells = _owners(blocks)
    for sheet in tables:
        title = sheet.sheet_name
        for i, row in enumerate(([title], *sheet.rows)):
            for j, raw in enumerate(row, 1):
                if not isinstance(raw, str) or not raw.strip():
                    continue
                text = clean(raw)
                for clause, kinds, repeat, failure in _risks(text):
                    loc = f"{title}!{addr(i, j)}" if i else title
                    for block in _candidates(blocks, title, cells.get((title, str(i)), []), clause, kinds):
                        block["facts"][loc] = text
                        if repeat:
                            block["retest"] = True
                        if failure:
                            block["issues"].append(f"Check the adverse test record at {loc}.")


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
        return electrical
    _attach_notes(tables, blocks)
    _baselines(blocks)
    other = [s for s in tables if s.sheet_name not in result["sheet_names"]]
    electrical = extract(other)
    warnings = result["warnings"]
    if electrical["blocks"]:
        warnings = warnings + electrical["warnings"]
    return dict(blocks=blocks + electrical["blocks"], warnings=warnings)
