"""Keep verified Word cell receipts aligned without altering signed observations."""

from backend.domain.report_authoring import ReportAuthoringConflict
from .worksheet_adoption import _cells, _index, receipts
from .worksheet_drafts import _digest, _label


def record_references(service, state, context, source, target, result, evidence):
    if not result.get('figure_remap'):
        return
    evidence['figure_remap'] = result['figure_remap']
    changes = result.get('figure_result_changes')
    if not changes:
        return
    evidence['figure_result_changes'] = changes
    rows = {}
    for change in changes:
        key = _label({'label': change['group_label']}), change['step']
        rows.setdefault(key, {})[change['field']] = change

    # A manual result or a different Matrix must never acquire a receipt.
    relevant = [(key, receipt) for receipt in receipts(state).values()
                if receipt['matrix_id'] == context.get('matrix_id')
                and (key := (receipt['label'], receipt['step_token'])) in rows]
    if not relevant:
        return
    before, after = (_index(*service.read_worksheet(path.read_bytes())) for path in (source, target))
    for key, receipt in relevant:
        entry = before.get(key)
        if not entry or entry[2] != _cells(receipt) or _digest(entry[:2]) != receipt['context']:
            continue
        expected = list(entry[2])
        for i, field in enumerate(('result', 'comment')):
            change = rows[key].get(field)
            if change and change['before'] == expected[i]:
                expected[i] = change['after']
        if after.get(key) != (*entry[:2], tuple(expected)):
            raise ReportAuthoringConflict('Word result changed beyond figure references. Review the Group in Word.')
        evidence.setdefault('worksheet_rows', []).append(dict(receipt, result=expected[0], comment=expected[1]))
