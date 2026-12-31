"""Map electrical evidence to confirmed steps and their applicable point sets."""
from collections import Counter
import re

from backend.application.confirmed_matrix_llcr_cr_record_projection import matrix_record_type
from backend.application.contact_point_profile_expression import parse_point_expression
from backend.application.matrix_test_points_authority import effective_matrix_point_profile
from backend.domain.electrical_workbook_blocks import explicit_step
from backend.domain.resistance_import import resistance_stage
from .electrical_workbooks import group_key, matrix_families, target_options

RESISTANCE = frozenset(("llcr", "cr"))


def step_metrics(snapshot):
    """Keep the same historical structured-only rows as the record projection."""
    plans = {(q.confirmed_group_id, q.confirmed_row_id, q.step_sequence, q.step_suffix_note or ""): q
             for q in snapshot.step_quantities}
    rows = {r.confirmed_row_id: r for r in snapshot.rows}

    def metrics(step):
        kinds = matrix_families(step.test_item)
        quantity = plans.get((step.confirmed_group_id, step.confirmed_row_id, step.sequence, step.suffix_note or ""))
        if "llcr" not in kinds and quantity and (metric := matrix_record_type(rows.get(step.confirmed_row_id), quantity)):
            kinds.add(metric)
        return sorted(kinds)
    return metrics


def _expected(profile, metric, identity):
    if not profile or not profile.is_usable:
        return {}, ["Check the confirmed Matrix point IDs before confirming this result."]
    selected = set(profile.cr_category_ids)
    override = next((o for o in profile.step_overrides if
                     (o.draft_group_id, o.draft_row_id, o.step_sequence, o.step_suffix_note) == identity), None)
    subset = {c.prefix.casefold(): c.point_expression for c in override.categories} if override else {}
    expected = {}
    for cat in profile.categories:
        if not cat.get("included", True):
            continue
        if (metric == "cr" and (selected or profile.cr_selection_explicit)
                and cat["category_id"] not in selected):
            continue
        prefix = str(cat.get("record_prefix") or cat["label"]).strip()
        if override and prefix.casefold() not in subset:
            continue
        expression = subset.get(prefix.casefold()) if override else cat.get("point_expression")
        points = list(parse_point_expression(expression).points)
        if not override and len(points) != int(cat.get("count_per_sample") or 0):
            return {}, ["The point IDs disagree with the confirmed category count."]
        if prefix in expected:
            return {}, ["Resolve repeated point categories in the confirmed plan."]
        expected[prefix] = points
    return expected, [] if expected else ["No applicable points in the confirmed Matrix."]


def contact_plan(snapshot, plan, read_profile):
    groups = {g.confirmed_group_id: g.draft_group_id for g in snapshot.groups}
    rows = {r.confirmed_row_id: r for r in snapshot.rows}
    try:
        profile = effective_matrix_point_profile(snapshot)
        if profile is None and read_profile:
            profile = read_profile(plan["project_id"])
    except ValueError:
        profile = None

    def coverage(step, metric):
        row = rows[step.confirmed_row_id]
        identity = (groups[step.confirmed_group_id], row.draft_row_id, step.sequence, step.suffix_note or "")
        try:
            points, issues = _expected(profile, metric, identity)
        except (ValueError, TypeError):
            points, issues = {}, ["Recheck the confirmed point list and the applicable subset."]
        return dict(expected_points=points, point_issues=issues,
                    raw_requirement=step.requirement if step.requirement_is_override else row.requirement,
                    delta_r_enabled=profile.delta_r_enabled if profile else None)
    return coverage


def add_stage_numbers(items):
    # Count within one confirmed Group. Never use the workbook order as a step token.
    counts = Counter(m for item in items for m in item["metrics"] if m in RESISTANCE)
    seen = Counter()
    for item in items:
        for metric in item["metrics"]:
            if metric in RESISTANCE:
                item.update(stage_index=seen[metric], stage_count=counts[metric])
                seen[metric] += 1


def options(block, targets):
    choices, proposed, message = target_options(block, targets)
    if block["metric"] not in RESISTANCE or proposed or explicit_step(block["stage"]) != "":
        return choices, proposed, message
    group = group_key(block["group"] or block.get("sheet_group", ""))
    if not group or (block["group"] and block.get("sheet_group") and group != group_key(block["sheet_group"])):
        return choices, None, message
    phase = resistance_stage(block["stage"])
    matches = [item for item in choices if group_key(item["group_label"]) == group
               and phase and phase == resistance_stage(item["description"])]
    if len(matches) == 1:
        return choices, matches[0], ""
    return choices, None, message


def dataset_steps(ws, project, matrix, targets):
    """The selected legacy Dataset retains ownership. Nothing is copied or resigned."""
    sections = ws.authoring.sections
    if not sections or not hasattr(sections, "current_llcr_dataset"):
        return set()
    current, _ = sections.current_llcr_dataset(project, matrix)
    if not current:
        return set()
    return dataset_claims(current, targets)


def dataset_claims(current, targets):
    claims = {(e.confirmed_group_id, e.confirmed_row_id, e.matrix_step_sequence, e.matrix_step_token)
              for e in current.payload.entries}
    blocked = {(group, row, token) for group, row, _, token in claims}
    # The former Source Step format wraps the entire suffix, including
    # punctuation. Project each actual target forward, never strip or guess
    # an old suffix (e.g. '*' and '#' are distinct from the unsuffixed step).
    for target in targets.values():
        token = target["step_token"]
        match = re.fullmatch(r"(\d+)(\D.*)", token)
        if not match or "llcr" not in target["metrics"]:
            continue
        number, suffix = match.groups()
        identity = target["group_id"], target["row_id"]
        if (*identity, int(number), f"{number}({suffix})") in claims:
            blocked.add((*identity, token))
    return blocked


def retained_dataset_steps(ws, plan):
    """An unverified or stale LLCR revision also owns its original steps until reviewed."""
    sections = ws.authoring.sections
    project, matrix = plan['project_id'], plan['matrix_id']
    if not sections:
        return set()
    if getattr(sections, 'dataset_store', None):
        dataset = sections.dataset_store.latest_dataset(project)
        if not dataset or dataset.confirmed_matrix_id != matrix:
            return set()
    elif hasattr(sections, 'current_llcr_dataset'):
        dataset, _ = sections.current_llcr_dataset(project, matrix)
        if not dataset:
            return set()
    else:
        return set()
    targets = {(g['id'], s['row_id'], s['token']): dict(
        group_id=g['id'], row_id=s['row_id'], step_token=s['token'], metrics=s.get('metrics', ()))
        for g in plan['groups'] for s in g['rows']}
    return dataset_claims(dataset, targets)
