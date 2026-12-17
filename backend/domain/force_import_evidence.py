"""Keep source observations, metadata and axes with the actual measurement."""
import re

from backend.domain.electrical_workbook_blocks import addr, at, block, clean, group_label
from backend.domain.force_import_checks import finding, is_force_note
from backend.domain.force_import_layout import _HOLD, _number
from backend.domain.measurement_facts import PROJECT_CODE


_LABEL = re.compile(
    r"^(?:(?:initial|final)\s+)?(ltr(?: no\.?)?|request (?:no\.?|number)|test date|tested by|"
    r"equipment(?: id)?|test equipment id|instrument(?: id)?|load cell|amb temp.*?hum\.?|"
    r"(?:test )?condition|item/process|remarks?|notes?|observations?|source|specification|"
    r"requirements?|limits?|仪器编号|设备编号|测试日期|测试条件|备注|要求)\s*[:：]\s*(.*)$", re.I | re.S)



def _new(sheet, row, col, kind, group="", stage=""):
    return block(sheet, "force", stage, row, col, group, kind=kind,
                 sheet_group=group_label(sheet.sheet_name), facts={}, condition="",
                 retest=False, project_labels=[], specifications={})


def _reading(item, sheet, row, col, direction, unit, *, cells, **fields):
    position = addr(row, col)
    raw = at(sheet, row, col)
    number = _number(raw)
    record = dict(direction=direction, raw_value="" if raw is None else str(raw), value=number,
                  unit=unit, sheet_name=sheet.sheet_name, source_cells={"value": position, **cells})
    record.update(sample_id="", curve="", colour="", part="", position="")
    record.update(fields)
    if not number:
        record["missing"] = True
        item["issues"].append(f"Missing or invalid measurement at {position}.")
    if not unit:
        item["issues"].append(f"Check the source unit at {position}.")
    if note := record.get("observation"):
        finding(item, f"{sheet.sheet_name}!{cells['observation']}", note)
    item["records"].append(record)
    return record


def _metadata(sheet, item, first, end):
    """Keep each Tools information form with its own table, including footer findings."""
    for i in range(first, end):
        cells = [(j, clean(v)) for j, v in enumerate(sheet.rows[i - 1], 1) if clean(v)]
        for index, (j, value) in enumerate(cells):
            if not isinstance(at(sheet, i, j), str):
                continue
            pos = f"{sheet.sheet_name}!{addr(i, j)}"
            if match := re.match(r"^(initial|final) test date", value, re.I):
                if item["stage"] and match[1].lower() != item["stage"].lower():
                    continue
            label = _LABEL.match(value)
            body = value
            if label:
                body = label[2]
                if not body and index + 1 < len(cells):
                    col, body = cells[index + 1]
                    value += " " + body
                    pos = f"{sheet.sheet_name}!{addr(i, col)}"
                field = label[1].lower()
                if field.endswith(("condition", "测试条件")):
                    item["condition"] = body
                elif field.startswith(("specification", "requirement", "limit", "要求")):
                    item["specifications"][pos] = body
                elif field == "item/process":
                    _group_hint(item, group_label(body), pos)
                elif field.startswith(("ltr", "request")) and body and not PROJECT_CODE.search(body):
                    item["project_labels"].append(body)
            elif is_force_note(value):
                finding(item, pos, value)
                item["project_labels"].extend(PROJECT_CODE.findall(value))
                continue
            elif group_label(value) and re.search(r"mm\s*/\s*min", value, re.I):
                if not item["condition"]:
                    item["condition"] = value
            elif _HOLD.search(value) and re.search(r"\d\s*N\b", value, re.I):
                if item["kind"] == "retention":
                    item["facts"][pos] = value
                    item["requires_hold"] = True
                    continue
                if item["kind"] != "hold":
                    continue
                if match := re.match(r"(Header|Receptacle|Pin|Socket)\b", value, re.I):
                    for record in item["records"]:
                        if not record["part"]:
                            record["part"] = match[1]
                            record["source_cells"]["part"] = addr(i, j)
                        elif record["part"].casefold() != match[1].casefold():
                            item["issues"].append(f"Check the component against the hold caption at {pos}.")
                if not item["condition"]:
                    item["condition"] = value
            elif not PROJECT_CODE.search(value):
                continue
            item["project_labels"].extend(PROJECT_CODE.findall(value))
            if is_force_note(value):
                finding(item, pos, value)
            else:
                item["facts"][pos] = value
    item["project_labels"] = list(dict.fromkeys(item["project_labels"]))


def _group_hint(item, label, pos):
    if not label:
        return
    if item["group"] and label.casefold() != item["group"].casefold():
        item["issues"].append(f"Conflicting Group at {pos}.")
    else:
        item["group"] = label
