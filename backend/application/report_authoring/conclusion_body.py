"""Compare report wording only. Never add a verdict to the engineering coverage."""
from collections import Counter, defaultdict

from backend.infrastructure.office.report_authoring.interim_scope import _GROUP_HEADING
from backend.infrastructure.office.report_authoring.results_worksheet import is_group_result_grid

from .conclusion_claims import claim_subjects
from .delivery_scope import STEP_KEYS, step_key
from .wording_scope import measured_subset
from .worksheet_adoption import _index
from .worksheet_drafts import _label


def _grids(chapter):
    # Reuse the chapter projection. A heading owns only its immediate six-column grid.
    heading = ''
    for block in chapter['blocks']:
        if block['kind'] == 'paragraph':
            heading = ' '.join(block['text'].split())
            continue
        rows = block.get('rows', ())
        if is_group_result_grid(heading, rows):
            yield dict(label=_GROUP_HEADING.fullmatch(heading)[1], rows=rows[1:])
        heading = ''


def explicit_fail(text):
    return text.strip().casefold().rstrip('.。') in ('fail', 'failed', 'failure')


def _failed_rows(chapter, rows):
    index = _index(list(_grids(chapter)), {})
    # Reused row IDs, similar labels and suffixes must not link to a different step.
    groups = defaultdict(set)
    locations = Counter()
    for row in rows:
        label = _label({'label': row['group_label']})
        groups[label].add(row['group_id'])
        locations[label, row['step_token']] += 1
    for row in rows:
        label = _label({'label': row['group_label']})
        key = label, row['step_token']
        entry = index.get(key)
        if not entry or len(groups[label]) != 1 or locations[key] != 1:
            continue
        if entry[0][0].casefold() != ' '.join(row['test_item'].split()).casefold():
            continue
        if any(explicit_fail(cell) for cell in entry[2]):
            yield row


def body_conflicts(text, chapters, coverage, review):
    """Return navigable contradictions from the exact Word being read or proposed."""
    results = [chapter for chapter in chapters if chapter['number'] == 6]
    if len(results) != 1 or sum(c['number'] == 2 for c in chapters) != 1:
        return []
    rows = coverage['rows']
    failed = list(_failed_rows(results[0], rows))
    if not failed:
        return []
    claimed = {step_key(row) for row in claim_subjects(text, rows)}
    if review['status'] == 'current':
        claimed.intersection_update(step_key(row) for row in review['scope'])
    elif review['status'] == 'unreviewed' and measured_subset(text):
        claimed.intersection_update(step_key(row) for row in rows
                                    if row.get('applied_result_ids') or row.get('word_differences'))
    reason = 'Chapter 6 says Fail, but Chapter 2 claims success. Review both entries and check the evidence.'
    return [dict({field: row[field] for field in (*STEP_KEYS, 'group_label')}, reason=reason)
            for row in failed if step_key(row) in claimed]
