"""Compare measured CR inputs across completed execution rounds."""

from collections import defaultdict

from backend.domain.report_result_semantics import number
from backend.domain.resistance_review_limits import category_key
from .delivery_scope import step_key


def raw_inputs(block):
    """Recognize the same measured voltage/current set despite relabeling or unit changes."""
    inputs = []
    for row in block["records"]:
        unit = row.get("source_unit")
        if unit not in {"V", "mV"} or row.get("current_source") != "measured":
            return ()
        try:
            voltage_mv = number(row["raw_value"]) * (1000 if unit == "V" else 1)
            amperes = number(row["current_a"])
        except (KeyError, ValueError):
            return ()
        inputs.append((category_key(row["category"]), voltage_mv, amperes))
    return tuple(sorted(inputs))


def prior_inputs(store, project_id, limits, reviews, sources=None):
    """Use only original CR blocks linked to a completed retest boundary."""
    blocks = defaultdict(set)
    for receipt in reviews:
        for row in receipt["rows"]:
            if row["status"] != "confirmed" or row.get("metric") != "cr":
                continue
            key = step_key(row)
            limit = limits.get(key)
            if (limit and row.get("retest_completion") != limit["completion"]
                    and row.get("source_sha256") in limit["sources"]
                    and row.get("source_fingerprint") in limit["fingerprints"]):
                blocks[(row["source_id"], row["id"].removeprefix(row["source_id"] + ":"))].add(key)
    if not blocks:
        return {}
    if sources is None:
        sources = store.sources(project_id, source_ids={source_id for source_id, _ in blocks})
    results = defaultdict(set)
    for source in sources:
        for block in source["blocks"]:
            keys = blocks.get((source["id"], block["block_id"]), ())
            if keys and (inputs := raw_inputs(block)):
                for key in keys:
                    results[key].add(inputs)
    return results
