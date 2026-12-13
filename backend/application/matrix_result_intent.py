"""Reconcile retained/imported measurements with the active plan, never with a Word label."""
import re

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
        if dataset.parser_profile_version in {'connlab-llcr-macro-v1', 'connlab-llcr-macro-v2'}:
            # Older importers computed changes for all later stages, including
            # absolute limits. Never promote their cached summary to fresh evidence.
            for summary in dataset.payload.summary_rows:
                if (entry.group_label.casefold() == summary.group_label.casefold()
                        and _stage(entry.stage_label) == _stage(summary.stage_label)
                        and bool(_DELTA.search(summary.stage_label)) != (entry.stage == 'delta')):
                    return (f'Group {entry.group_label}: legacy LLCR Summary and result quantities differ. '
                            'Review and reimport the workbook before updating Word.')
    return None


_DELTA = re.compile(r'[Δ∆]\s*R|\bdelta\s*r\b', re.I)


def _stage(label):
    return ' '.join(re.sub(r'\bLLCR\b', '', _DELTA.sub('', label), flags=re.I).casefold().split())
