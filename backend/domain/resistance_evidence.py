"""Join the resistance grids to their annotations without making new sources or decisions."""
from collections import defaultdict
import re

from .electrical_workbook_blocks import addr, clean, explicit_step, group_label
from .measurement_facts import _GUIDANCE, _METRIC, _PHASE, _RESISTANCE, measurement_clauses, outside_findings
from .measurement_facts import _risks as note_risks
from .results_worksheet import _execution_issue
from .measurement_import import _link_notes, _locate_findings, _named_groups, extract
from .resistance_import import extract_resistance, resistance_stage


_FIRST = re.compile(r"\binitial\b", re.I)


def _risks(text):
    for clause in measurement_clauses(text):
        clause = clause.strip()
        if not clause:
            continue
        kinds = {"llcr" if match[1] else "cr" for match in _RESISTANCE.finditer(clause)}
        electrical = _METRIC.search(clause)
        if not kinds and electrical:
            continue
        note = _RESISTANCE.sub("", clause).strip(" .:：")
        if _GUIDANCE.search(note):
            continue
        if _execution_issue(condition="", description=note, method="", sample_note=""):
            yield clause, kinds, note_risks(note)[0], True
            continue
        for metric, repeat, failure in outside_findings(_RESISTANCE.sub("test ", clause)):
            if not metric or (kinds and electrical):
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


def _phases(text):
    phases = set()
    # "failed after retest" describes a verdict, not an intermediate treatment.
    text = re.sub(r"\bafter\s+(?:(?:a|the)\s+)?re[ -]?test(?:ing)?\b", "", text, flags=re.I)
    for token in _PHASE.findall(text):
        phases.add({"初测": "initial", "终测": "final", "最终": "final"}.get(token, token.casefold()))
    # In "Final LLCR after X", X qualifies the endpoint, not a second stage.
    return (phases - {"after"}) or phases


def _candidates(blocks, sheet_name, owners, clause, kinds):
    groups = _named_groups(clause)
    items = [b for b in blocks if not kinds or b["metric"] in kinds]
    sheet_group = group_label(sheet_name).casefold()
    if not groups and sheet_group and any(b["group"].casefold() == sheet_group for b in items):
        groups = {sheet_group}
    if groups:
        items = [b for b in items if not b["group"] or b["group"].casefold() in groups]
    step, phases = explicit_step(clause), _phases(clause)
    numbered = [b for b in items if step and explicit_step(b["stage"]) == step]
    named = [b for b in items if phases & _phases(b["stage"])]
    if phases == {"after"} and len(named) > 1:
        text = resistance_stage(clause)
        specified = [b for b in named if resistance_stage(b["stage"]) in text]
        if specified:
            named = specified
    if numbered and named:
        common = [b for b in numbered if b in named]
        # Contradictory explicit references cannot exonerate either candidate.
        return common or [b for b in items if b in numbered or b in named]
    if numbered or named:
        return numbered or named
    local = [b for b in items if any(r["sheet_name"] == sheet_name for r in b["records"])]
    return [b for b in items if b in owners] or local or items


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
    return dict(blocks=blocks + electrical["blocks"], warnings=warnings, shared_notes=result["shared_notes"])
