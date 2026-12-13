"""Reconcile retained/imported measurements with the active plan, never with a Word label."""
import re
from decimal import Decimal

from backend.application.confirmed_matrix_test_record_preview_service import (
    is_llcr_test_item, project_confirmed_matrix,
)
from backend.domain.step_semantics import llcr_quantity


def llcr_intents(matrix):
    if not getattr(matrix, 'cells', ()):
        return []
    intents = []
    for group in project_confirmed_matrix(matrix).groups:
        stages = [step for step in group.steps if is_llcr_test_item(step.test_item)]
        for index, step in enumerate(stages):
            intents.append({
                'group_id': step.confirmed_group_id,
                'row_id': step.confirmed_row_id,
                'step_token': f'{step.sequence}{step.suffix_note or ""}',
                'quantity': llcr_quantity(step.requirement, index),
                'requirement': step.requirement,
            })
    return intents


def _intent(intents, group, row, token):
    return next((i for i in intents if (i['group_id'], i['row_id'], i['step_token']) == (group, row, token)), None)


def resistance_issue(context, target, data):
    intent = _intent(context.get('llcr_intents', ()), target['group_id'], target['row_id'], target['step_token'])
    if not intent or not intent['quantity']:
        return None  # Compound limits still require the explicit, reviewed source mapping.
    quantities = {row.get('quantity', data.get('quantity')) for row in data.get('rows', ())}
    if quantities != {intent['quantity']}:
        return ('The selected resistance quantity conflicts with the confirmed Matrix. '
                'Check absolute R versus ΔR and select the matching Group and Step.')
    return None


def llcr_dataset_issue(matrix, dataset):
    intents = llcr_intents(matrix)
    for entry in dataset.payload.entries:
        intent = _intent(intents, entry.confirmed_group_id, entry.confirmed_row_id, entry.matrix_step_token)
        quantity = 'delta' if entry.stage == 'delta' else 'absolute'
        if intent and intent['quantity'] and intent['quantity'] != quantity:
            return (f'Group {entry.group_label} Step {entry.matrix_step_token}: the stored LLCR quantity '
                    'conflicts with the Matrix. Reimport the workbook and confirm absolute R versus ΔR.')
        if entry.stage == 'initial' and entry.summary_min < 0:
            return f'Group {entry.group_label}: negative absolute LLCR. Review the readings and bulk correction.'
    if (dataset.parser_profile_version in {'connlab-llcr-macro-v1', 'connlab-llcr-macro-v2'}
            and dataset.payload.summary_rows):
        return _legacy_summary_issue(dataset.payload)
    return None


def _legacy_summary_issue(payload):
    # Old importers trusted cached statistics even when they described another
    # quantity. Match by group and stage, then reconcile to raw-derived values.
    remaining = list(payload.summary_rows)
    for entry in payload.entries:
        matches = [s for s in remaining if _group(s.group_label) == _group(entry.group_label)
                   and _stage(s.stage_label) == _stage(entry.stage_label)]
        if (len(matches) != 1 or bool(_DELTA.search(matches[0].stage_label)) != (entry.stage == 'delta')
                or not _same_statistics(matches[0], entry)):
            return (f'Group {entry.group_label} Step {entry.matrix_step_token}: legacy LLCR Summary '
                    'does not match the result. Review and reimport the workbook before updating Word.')
        remaining.remove(matches[0])
    if remaining:
        return 'The legacy LLCR Summary has unmatched rows. Reimport the workbook before updating Word.'
    return None


def _same_statistics(summary, entry):
    for field in ('summary_min', 'summary_max', 'summary_average'):
        expected = getattr(entry, field)
        if abs(getattr(summary, field) - expected) > max(Decimal("1e-12"), abs(expected) * Decimal("1e-12")):
            return False
    return True


def _group(label):
    return re.sub(r'^group\s+', '', label.strip().casefold())


_DELTA = re.compile(r'[Δ∆]\s*R|\bdelta\s*r\b', re.I)


def _stage(label):
    return ' '.join(re.sub(r'\bLLCR\b', '', _DELTA.sub('', label), flags=re.I).casefold().split())
