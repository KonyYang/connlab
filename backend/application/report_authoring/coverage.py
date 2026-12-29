"""Matrix evidence coverage, separate from file generation and engineering approval."""
from collections import Counter
from dataclasses import asdict
from backend.domain.force_semantics import force_direction, force_directions, force_issue, force_row_verdict
from backend.application.report_authoring.coverage_evidence import evidence_row, measurement, step_evidence
from backend.domain.electrical_workbook_blocks import step_families


def temperature_choice(row, basis):
    """Resolve only an explicit, still-current same-component choice, never a delivery receipt."""
    if not basis or not basis.get('alternatives') or row.get('word_differences'):
        return None
    source = basis['result_id']
    if (basis['alternatives'] != sorted(row['usable_result_ids']) or source not in row['usable_result_ids']
            or row['applied_result_ids'] not in ([], [source])):
        return None
    if row.get('temperature_selection_required'):
        return source
    if row['status'] == 'ready' and row['applied_result_ids'] == [source]:
        return source


def report_coverage(state, context, *, applied_result_ids, result_errors, projected_results=(),
                    dataset_issues=None, stale_projected=()):
    from backend.application.report_authoring.force_adoption import current_differences
    from backend.application.report_authoring.word_verdicts import current, row_id
    verdicts = current(state)
    differences = current_differences(state)
    applied = set(applied_result_ids)
    sources = {source.source_id: source for source in getattr(state, 'sources', ())}
    dataset_issues = dataset_issues or {}
    rows = []
    result_errors = dict(result_errors)
    for step in context["steps"]:
        results = [item for item in (*state.results, *projected_results) if all(
            item["target"][key] == step[key] for key in ("group_id", "row_id", "step_token"))]
        for item in results:
            if issue := force_issue(step, item, retained=True):
                result_errors.setdefault(item['result_id'], issue)
        valid = [item for item in results if item["result_id"] not in result_errors]
        active = [item for item in valid if item["result_id"] in applied]
        # The working copy records the operator's selection. Historical alternatives
        # remain available, but do not make a valid applied choice ambiguous again.
        relevant = active or valid
        reasons = []
        temperature_selection = False
        status = "missing"
        if results:
            if not active:
                reasons.extend(dict.fromkeys(result_errors[item["result_id"]]
                                             for item in results if item["result_id"] in result_errors))
            if not relevant:
                status = "needs_review"
            elif len(relevant) > 1:
                status = "needs_review"
                temperature_selection = not reasons and all(r['kind'] == 'temperature' for r in relevant)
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
        chosen = {measurement(r):r['result_id'] for r in active if measurement(r)}
        word_differences = [d for d in word_differences if chosen.get(d['direction'], d['result_id']) == d['result_id']]
        if relevant and all(measurement(r) for r in relevant):
            required = {measurement(r) for r in results if measurement(r) and
                        r.get('matrix_id', context['matrix_id']) == context['matrix_id']}
            if {'mating', 'unmating'} & required:
                required.update(force_directions(step['test_item']))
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
            if (not reasons and force_direction(relevant[0])
                    and force_row_verdict(relevant[0], relevant, include_peers=False) == 'Pending'):
                reasons.append('Review incompatible outcomes for the required force directions.')
            status = 'needs_review' if reasons else 'ready'
            if not reasons and all(item['outcome'] == 'not_applicable' for item in relevant):
                status = 'not_applicable'
        row_verdict = verdicts.get(row_id(tuple(step[k] for k in ('group_id','row_id','step_token'))))
        if row_verdict:
            word_differences.append(row_verdict)
            if not row_verdict.get('resolution'):
                reasons.append(f"Word verdict differs: expected {row_verdict['expected']}; found {row_verdict['actual'] or '(empty)'}.")
                status = 'needs_review'
        ids = [item["result_id"] for item in results]
        evidence = step_evidence(results, sources, applied, result_errors, dataset_issues, word_differences)
        risks = [result_errors[key] for key in ids if key in applied and key in result_errors]
        risks.extend(issue for key in ids for issue in dataset_issues.get(key, []))
        for old in stale_projected:
            if all(old['target'][key] == step[key] for key in ('group_id', 'row_id', 'step_token')):
                reason = 'The Word copy references an older LLCR dataset. Review the current dataset before updating it.'
                evidence.append(evidence_row(old, sources, 'stale', [reason]))
                risks.append(reason)
        if risks:
            status = 'needs_review'
            reasons = list(dict.fromkeys([*reasons, *risks]))
        rows.append({**step, "status": status, "reasons": reasons, "result_ids": ids, "evidence": evidence,
                     "word_differences": word_differences,
                     "usable_result_ids": [item["result_id"] for item in valid],
                     "applied_result_ids": [item["result_id"] for item in active]})
        if temperature_selection and not risks and not word_differences:
            rows[-1]['temperature_selection_required'] = True
    pending = [asdict(item) for item in state.mappings if item.status != "confirmed"]
    # Ready is an assembly state, not Pass. Even a checked Fail can be reported.
    complete = bool(rows) and not pending and not dataset_issues and all(
        row["status"] in {"ready", "not_applicable"} and row["applied_result_ids"] for row in rows)
    return {"matrix_id": context["matrix_id"], "has_confirmed_matrix": bool(context["matrix_id"]),
            "rows": rows, "pending_mappings": pending, "complete": complete,
            "counts": dict(Counter(row["status"] for row in rows)),
            "note": "Evidence coverage is not formal approval or report release."}
