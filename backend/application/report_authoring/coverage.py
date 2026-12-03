"""Matrix evidence coverage, separate from file generation and engineering approval."""
from collections import Counter
from dataclasses import asdict
import re
from backend.domain.electrical_workbook_blocks import component_key, step_families


def report_coverage(state, context, *, applied_result_ids, result_errors, projected_results=()):
    from backend.application.report_authoring.force_adoption import current_differences
    from backend.application.report_authoring.word_verdicts import current, row_id
    verdicts = current(state)
    differences = current_differences(state)
    applied = set(applied_result_ids)
    rows = []
    for step in context["steps"]:
        results = [item for item in (*state.results, *projected_results) if all(
            item["target"][key] == step[key] for key in ("group_id", "row_id", "step_token"))]
        valid = [item for item in results if item["result_id"] not in result_errors]
        active = [item for item in valid if item["result_id"] in applied]
        # The working copy records the operator's selection. Historical alternatives
        # remain available, but do not make a valid applied choice ambiguous again.
        relevant = active or valid
        reasons = []
        status = "missing"
        if results:
            if not active:
                reasons.extend(dict.fromkeys(result_errors[item["result_id"]]
                                             for item in results if item["result_id"] in result_errors))
            if not relevant:
                status = "needs_review"
            elif len(relevant) > 1:
                status = "needs_review"
                reasons.append("Multiple confirmed results address this step. Choose the applicable evidence before assembly.")
            else:
                result = relevant[0]
                if result['data'].get('missing') or result['data'].get('selection_confirmed') is False:
                    status = 'needs_review'
                    reasons.append('Source measurements are incomplete or their stage/quantity mapping is not confirmed.')
                elif result["outcome"] == "pending":
                    status = "needs_review"
                    reasons.append("Measurements are available for a review copy; engineering acceptance is still pending.")
                elif result["outcome"] == "not_applicable":
                    status = "not_applicable"
                else:
                    status = "ready"
                if result["kind"] == "temperature" and not result["data"].get("sample_ids"):
                    status = "needs_review"
                    reasons.append("Confirm the specimen identities; channel groups alone are not sample IDs.")
        else:
            reasons.append("No confirmed result is retained for this Matrix step.")
        word_differences = [differences[r['result_id']] for r in results if r['result_id'] in differences]
        def measurement(item):
            return item['data'].get('force_component') or component_key(item)
        chosen = {measurement(r):r['result_id'] for r in active if measurement(r)}
        word_differences = [d for d in word_differences if chosen.get(d['direction'], d['result_id']) == d['result_id']]
        if valid and all(measurement(r) for r in valid):
            required = {measurement(r) for r in results if measurement(r) and
                        r.get('matrix_id', context['matrix_id']) == context['matrix_id']}
            if {'mating','unmating'} & required and re.search(r'\bmating\b.*un[\s/-]*mating', step['test_item'], re.I):
                required.update({'mating','unmating'})
            required.update(step_families(step) & {'ir','dwv'})
            required.update(k for item in valid for k in item.get('profile', {}).get('required_components', []))
            reasons = []
            if 'llcr' in required and required & {'llcr:power','llcr:signal'}:
                scoped = required & {'llcr:power','llcr:signal'}
                if 'llcr' in chosen and not scoped.intersection(chosen):
                    required.difference_update(scoped)
                elif 'llcr' not in chosen and scoped.intersection(chosen):
                    required.discard('llcr')
                else:
                    reasons.append('Unscoped and pin-specific LLCR both claim this step. Select the applicable evidence.')
            for direction in sorted(required):
                choices = [r for r in valid if measurement(r) == direction]
                used = [r for r in choices if r['result_id'] in applied]
                if not choices:
                    reasons.append(f'Missing reviewed {direction} measurement.')
                elif not used and len(choices) > 1:
                    reasons.append(f'Multiple sources compete for {direction}.')
                elif active and not used:
                    reasons.append(f'The reviewed {direction} measurement is absent from the Word copy.')
                for item in used or choices:
                    if item['data'].get('missing') or item['data'].get('selection_confirmed') is False:
                        reasons.append(f'Incomplete measurements or unconfirmed mapping for {direction}.')
                    if item['outcome'] == 'pending':
                        reasons.append(f'Engineering acceptance is pending for {direction}.')
            for difference in word_differences:
                if not difference.get('resolution'):
                    reasons.append(f"Word differs at {difference['source_cell']}: expected {difference['expected']}; found {difference['actual']}")
            status = 'needs_review' if reasons else 'ready'
        row_verdict = verdicts.get(row_id(tuple(step[k] for k in ('group_id','row_id','step_token'))))
        if row_verdict:
            word_differences.append(row_verdict)
            if not row_verdict.get('resolution'):
                reasons.append(f"Word verdict differs: expected {row_verdict['expected']}; found {row_verdict['actual'] or '(empty)'}.")
                status = 'needs_review'
        ids = [item["result_id"] for item in results]
        rows.append({**step, "status": status, "reasons": reasons, "result_ids": ids,
                     "word_differences": word_differences,
                     "usable_result_ids": [item["result_id"] for item in valid],
                     "applied_result_ids": [item["result_id"] for item in active]})
    pending = [asdict(item) for item in state.mappings if item.status != "confirmed"]
    # Ready is an assembly state, not Pass. Even a checked Fail can be reported.
    complete = bool(rows) and not pending and all(
        row["status"] in {"ready", "not_applicable"} and row["applied_result_ids"] for row in rows)
    return {"matrix_id": context["matrix_id"], "has_confirmed_matrix": bool(context["matrix_id"]),
            "rows": rows, "pending_mappings": pending, "complete": complete,
            "counts": dict(Counter(row["status"] for row in rows)),
            "note": "Evidence coverage is not formal approval or report release."}
