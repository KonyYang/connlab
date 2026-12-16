"""Cross-row invariants shared by measurement review, signing and restoration."""
from collections import defaultdict


def coverage_warnings(rows, targets):
    kinds, mapped = set(), set()
    for row in rows.values():
        if not row["excluded"]:
            kinds.add(row["metric"])
            mapped.add((row["target_id"], row["metric"]))
    missing = defaultdict(list)
    for target in targets.values():
        for metric in sorted(kinds.intersection(target["metrics"], {"llcr", "cr"})):
            if (target["id"], metric) not in mapped:
                missing[metric].append(f"{target['group_label']} · {target['step_token']}")
    return [f"{metric.upper()} · {len(steps)} unmapped Matrix steps (Group · Step): "
            + ", ".join(steps[:10]) + (" …" if len(steps) > 10 else "") for metric, steps in missing.items()]


def check_baselines(rows):
    # Every delta is calculated from a specific original, never from another
    # workbook carrying the same stage label. Refresh its applicability too.
    for row in rows.values():
        if not (base := row.get("baseline_id")) or row["excluded"]:
            continue
        initial = rows[base]
        same_scope = (initial.get("group_id") == row.get("group_id")
                      and initial["allocation"] == row["allocation"]
                      and set(initial["specimens"]) == set(row["specimens"]))
        if initial["status"] not in ("ready", "fail", "confirmed") or not same_scope:
            row["issues"].append("Check the corresponding initial stage and specimen allocation first.")
            row.update(status="review", confirmed_by="", confirmed_at="", can_exclude=True)
        elif row["status"] == "confirmed" and initial["status"] != "confirmed":
            row.update(status="review", confirmed_by="", confirmed_at="", can_exclude=True)
            row["issues"].append("Reconfirm the initial reference first.")


def require_initial(rows, accepted, changes, skipped):
    confirmed = {key for key, row in rows.items() if row["status"] == "confirmed"}
    confirmed.update(record["id"] for record in accepted if record["status"] == "confirmed")
    pending = {r["id"] for r in accepted if r["status"] == "confirmed" and r.get("baseline_id")
               and r["baseline_id"] not in confirmed}
    if pending:
        skipped.extend(key + " · Confirm the initial measurements first or together." for key in sorted(pending))
        accepted[:] = [r for r in accepted if r["id"] not in pending]
        changes[:] = [change for change in changes if change[0]["measurement_id"] not in pending]
