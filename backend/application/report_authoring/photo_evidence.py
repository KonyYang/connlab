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
            active[key] = (assignment, slots.get(key), matrices.get(assignment.get('group_id')) if matrices else matrix)
    return active


def photo_dependencies(ancestors):
    return {assignment['source_id'] for assignment, _, _ in active_photos(ancestors).values()}
