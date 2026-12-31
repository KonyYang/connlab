"""Optional E-036 structural projection. Never project execution results into a blank record."""
from dataclasses import replace

from backend.application.confirmed_matrix_test_record_preview_service import project_confirmed_matrix
from backend.application.matrix_editor_test_record_authority import (
    ConfirmedMatrixTestRecordAuthorityMatcher, build_matrix_editor_test_record_signature,
)


class RecordDetails:
    def __init__(self, matrices, worksheet):
        self.matrices = matrices
        self.worksheet = worksheet

    def selected(self, project, matrix):
        if not self.matrices.is_current_copy(matrix):
            return {}
        return {(r['group_id'], r['row_id'], r['step_token']): r['execution_details']
                for r in self.worksheet.rows(project, matrix) if r.get('expand_record') and r.get('execution_details')}

    def editor_groups(self, command, groups):
        snapshot = self.matrices.get_active_by_project(command.project_id)
        if not snapshot:
            return groups
        selected = self.selected(command.project_id, snapshot.version.confirmed_matrix_id)
        if not selected:
            return groups
        signature = build_matrix_editor_test_record_signature(
            groups=command.groups, rows=command.rows, step_text_overrides=command.step_text_overrides)
        if not ConfirmedMatrixTestRecordAuthorityMatcher(self.matrices).matches_active_authority(
                command.project_id, signature):
            return groups
        return expand_record(project_confirmed_matrix(snapshot), selected).groups

    def structure(self, project):
        snapshot = self.matrices.get_active_by_project(project)
        if not snapshot:
            return []
        return structure(self.selected(project, snapshot.version.confirmed_matrix_id))


def structure(selected):
    return [[*key, [[d[k] for k in ('detail_id', 'test', 'description', 'method', 'condition', 'requirement')]
                    for d in items]] for key, items in sorted(selected.items())]


def expand_record(preview, selected):
    if not selected:
        return preview
    groups, remaining = [], dict(selected)
    for group in preview.groups:
        steps = []
        for step in group.steps:
            key = step.confirmed_group_id, step.confirmed_row_id, str(step.sequence) + (step.suffix_note or '')
            entries = remaining.pop(key, None)
            if not entries:
                steps.append(step)
                continue
            for number, item in enumerate(entries, 1):
                if not item['test'].strip():
                    raise ValueError(f'Group {group.group_label} Step {key[2]}-{number} requires a test name.')
                steps.append(replace(
                    step, record_index=number, test_item=item['test'], method=item['method'],
                    condition=item['condition'], description=item['description'] or item['test'],
                    requirement=item['requirement'], requirement_is_override=True, quantity=None,
                ))
        groups.append(replace(group, steps=tuple(steps), step_count=len(steps)))
    if remaining:
        raise ValueError('Recheck the selected execution details against the current Matrix.')
    return replace(preview, groups=tuple(groups))
