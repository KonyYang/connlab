"""Follow physical photographs when inserting sample pictures renumbers Word slots."""


def active_photos(ancestors):
    """Return the last assignment, exact slot snapshot and optional Matrix binding."""
    active = {}
    for output in reversed(list(ancestors)):
        evidence = output.get('evidence', {})
        if 'photo_slot_remap' in evidence:
            moved = {}
            for old, new in evidence['photo_slot_remap'].items():
                if old in active:
                    assignment, slot, matrix = active[old]
                    snapshot = {**slot, 'slot_id': new} if slot else None
                    changes = evidence.get('sample_slot_changes', {}).get(old, {})
                    if snapshot:
                        for key in ('width_emu', 'height_emu', 'caption', 'rotation'):
                            if key in changes and snapshot.get(key) == changes[key][0]:
                                snapshot[key] = changes[key][1]
                    moved[new] = (assignment, snapshot, matrix)
            active = moved
        slots = {slot['slot_id']: slot for slot in evidence.get('applied_photo_slots', [])}
        matrix = (evidence.get('photo_plan') or evidence.get('result_group') or {}).get('matrix_id')
        matrices = {g['group_id']: g['matrix_id'] for g in evidence.get('result_groups', ())}
        for assignment in evidence.get('assignments', []):
            key = assignment['slot_id']
            binding = matrices.get(assignment.get('group_id')) if matrices else matrix
            active[key] = (assignment, slots.get(key), evidence.get('photo_matrices', {}).get(key, binding))
    return active


def photo_dependencies(ancestors):
    return {assignment['source_id'] for assignment, _, _ in active_photos(ancestors).values()}


def project_photo_steps(service, project_id, matrix_id, mappings):
    """Relocate display references only. Never rewrite a photo, signature or formal evidence."""
    stale = [item for item in mappings if item['kind'] == 'photo' and item.get('group_id')
             and item.get('matrix_id') and item['matrix_id'] != matrix_id]
    if not matrix_id or not stale:
        return
    targets = service.worksheet().store.current_step_references(project_id, matrix_id)
    for item in stale:
        key = item['matrix_id'], item['group_id'], item['row_id'], item['step_token']
        if key in targets:
            group, row, token = targets[key]
            item.update(matrix_id=matrix_id, group_id=group, row_id=row, step_token=token)
