"""Compare measured CR inputs across completed execution rounds."""

from collections import defaultdict

from backend.domain.group_management import digest
from backend.domain.report_result_semantics import number
from backend.domain.resistance_review_limits import category_key
from . import llcr_assignments
from .delivery_scope import step_key

_RAW_SIGNATURE = "cr:voltage-current:"


def raw_signature(block):
    """Recognize the same measured voltage/current set despite relabeling or unit changes."""
    inputs = []
    for row in block["records"]:
        unit = row.get("source_unit")
        if unit not in {"V", "mV"} or row.get("current_source") != "measured":
            return None
        try:
            voltage_mv = number(row["raw_value"]) * (1000 if unit == "V" else 1)
            amperes = number(row["current_a"])
        except (KeyError, ValueError):
            return None
        inputs.append((category_key(row["category"]), voltage_mv.as_integer_ratio(), amperes.as_integer_ratio()))
    return _RAW_SIGNATURE + digest(sorted(inputs)) if inputs else None


def assigned_inputs(store, project_id, matrix_id, reviews, windows, sources=None):
    """Recognize originals with an explicit saved assignment before the request."""
    assignments = llcr_assignments.saved_blocks(store, project_id, matrix_id, reviews, windows, metric="cr")
    if not assignments:
        return
    if sources is None:
        sources = store.sources(project_id, source_ids={identity.split(":", 1)[0] for identity in assignments})
    for source in sources:
        for block in source["blocks"]:
            for key, row in assignments.get(source["id"] + ":" + block["block_id"], {}).items():
                if llcr_assignments.matches(row, source, block, metric="cr"):
                    if signature := raw_signature(block):
                        yield key, signature


def prior_inputs(store, project_id, matrix_id, limits, reviews, sources=None):
    """Use only original CR blocks linked to a completed retest boundary."""
    results = defaultdict(set)
    for key, limit in limits.items():
        results[key].update(value for value in limit["fingerprints"] if value.startswith(_RAW_SIGNATURE))
    # Older completions kept the request time and exact step but had no CR raw signatures.
    windows = {key: row["request"] for key, limit in limits.items()
               if (row := limit.get("legacy_basis")) and row.get("request")}
    for key, signature in assigned_inputs(store, project_id, matrix_id, reviews, windows, sources):
        results[key].add(signature)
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
        return results
    if sources is None:
        sources = store.sources(project_id, source_ids={source_id for source_id, _ in blocks})
    for source in sources:
        for block in source["blocks"]:
            keys = blocks.get((source["id"], block["block_id"]), ())
            if keys and (inputs := raw_signature(block)):
                for key in keys:
                    results[key].add(inputs)
    return results
