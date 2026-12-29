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
        for metric in sorted(kinds.intersection(target["metrics"], {"llcr", "cr", "force"})):
            if (target["id"], metric) not in mapped:
                missing[metric].append(f"{target['group_label']} · {target['step_token']}")
    return [f"{metric.upper()} · {len(steps)} unmapped Matrix steps (Group · Step): "
            + ", ".join(steps[:10]) + (" …" if len(steps) > 10 else "") for metric, steps in missing.items()]


def same_assignment(initial, delta):
    return (initial.get("group_id") == delta.get("group_id")
            and initial["allocation"] == delta["allocation"]
            and set(initial["specimens"]) == set(delta["specimens"]))


def report_reference(record):
    """Retain the exact specialist review and its original imported workbook block."""
    fields = ("id", "version", "metric", "source_id", "source_sha256", "source_fingerprint",
              "sheet_name", "anchor", "confirmed_by", "confirmed_at", "suggested")
    if (record.get("status") != "confirmed" or record.get("metric") not in {"llcr", "cr"}
            or record.get("suggested") not in {"pass", "fail"}
            or not all(record.get(field) for field in fields)):
        return None
    return dict({field: record[field] for field in fields},
                draft_version=record["draft_version"], stage=record.get("stage"),
                baseline=record.get("initial_revision"),
                retest_completion=record.get("retest_completion"))


def baseline_applies(initial, delta):
    """An unchanged file can still have a new initial confirmation or allocation."""
    return (initial and initial["status"] == "confirmed" and delta
            and delta.get("initial_revision") == [initial["id"], initial["version"]]
            and same_assignment(initial, delta))


def check_baselines(rows):
    # Every delta is calculated from a specific original, never from another
    # workbook carrying the same stage label. Refresh its applicability too.
    for row in rows.values():
        if not (base := row.get("baseline_id")) or row["excluded"]:
            continue
        initial = rows[base]
        if initial["status"] not in ("ready", "fail", "confirmed") or not same_assignment(initial, row):
            row["issues"].append("Check the corresponding initial stage and specimen allocation first.")
            row.update(status="review", suggested="pending", confirmed_by="", confirmed_at="", can_exclude=True)
        elif row["status"] == "confirmed" and initial["status"] != "confirmed":
            row.update(status="review", suggested="pending", confirmed_by="", confirmed_at="", can_exclude=True)
            row["issues"].append("Reconfirm the initial reference first.")


def require_initial(rows, accepted, changes, skipped, previous):
    signed = {r["id"]: r for r in accepted if r["status"] == "confirmed"}
    pending = set()
    for record in signed.values():
        if not (base := record.get("baseline_id")):
            continue
        initial = signed.get(base)
        if not initial and rows[base]["status"] == "confirmed":
            initial = previous(base)
        if not initial or not same_assignment(initial, record):
            pending.add(record["id"])
        else:
            record["initial_revision"] = [initial["id"], initial["version"]]
    if pending:
        skipped.extend(key + " · Confirm the initial measurements first or together." for key in sorted(pending))
        accepted[:] = [r for r in accepted if r["id"] not in pending]
        changes[:] = [change for change in changes if change[0]["measurement_id"] not in pending]
