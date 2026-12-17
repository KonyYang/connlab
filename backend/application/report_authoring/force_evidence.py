"""Project complementary evidence onto one review, never mutate the retained history."""
from collections import defaultdict

from backend.domain.force_review_mapping import complementary_contacts, directions, force_options, required_directions
from .worksheet_drafts import _digest


def index_force(block):
    """Keep exactly the evidence needed for matching without reloading instrument rows."""
    block['directions'] = sorted(directions(block))
    block['curves'] = list(dict.fromkeys(r['curve'] for r in block['records']
                                         if r.get('curve') and not r.get('sample_id')))


def force_readings(block, row):
    if not block.get('needs_hold_field'):
        if row['hold_field']:
            row['issues'].append('The selected hold field does not apply to this measurement.')
        return block
    field = row['hold_field']
    if not field:
        row['issues'].append('Choose the measured hold force field from the instrument export.')
        return block
    records = []
    for record in block['records']:
        if field in record:
            record = dict(record, value=record[field], raw_value=record[field],
                          source_cells=dict(record['source_cells'], value=record['source_cells'][field]))
        records.append(record)
    return dict(block, records=records)


def _fingerprint(block):
    return block.get('fingerprint') or _digest(block)


def _pair(owner, first, peer, second):
    # An unchanged primary must not inherit a decision if the auxiliary
    # source was replaced, even when its displayed peak is identical.
    parts = [first, second]
    facts = {f'{i} · {k}': v for i, part in enumerate(parts, 1) for k, v in part.get('facts', {}).items()}
    lineage = 'same-source' if owner is peer else peer['id']
    joint = _digest([_fingerprint(first), lineage, second['block_id'], _fingerprint(second)])
    condition = ' · '.join(dict.fromkeys(p.get('condition', '') for p in parts if p.get('condition')))
    return dict(first, components=parts, condition=condition, component_sources=[owner['name'], peer['name']],
                peer_id=peer['id'], fingerprint=joint, facts=facts,
                project_labels=[*first.get('project_labels', []), *second.get('project_labels', []),
                                peer['name'], *peer['aliases']],
                retest=any(p.get('retest') for p in parts),
                needs_hold_field=any(p.get('needs_hold_field') for p in parts),
                tools_field=first.get('tools_field') or second.get('tools_field', ''),
                tools_magnitude=any(p.get('tools_magnitude') for p in parts),
                curves=list(dict.fromkeys(c for p in parts for c in p.get('curves', []))),
                directions=sorted(directions(first) | directions(second)),
                records=[dict(r, source_name=s['name']) for s, b in ((owner, first), (peer, second))
                         for r in b['records']],
                issues=[issue for p in parts for issue in p.get('issues', [])])


def join_force(canonical, targets):
    """Join only one unambiguous pair in the same Group, Step and phase."""
    possible = defaultdict(list)
    plans = [t for t in targets.values() if 'force' in t['metrics']]
    for source in canonical.values():
        if not source['current']:
            continue
        for block in source['blocks']:
            if block['metric'] == 'force':
                _, target, _ = force_options(block, plans)
                if target:
                    possible[target['id']].append((source, block))
    for identity, candidates in possible.items():
        if len(candidates) != 2:
            continue
        (owner, first), (peer, second) = sorted(
            candidates, key=lambda pair: not directions(pair[1]).intersection({'mating', 'retention'}))
        a, b = directions(first), directions(second)
        peak_and_hold = targets[identity]['kind'] == 'retention' and a | b == {'retention', 'hold'}
        contact_set = owner is peer and complementary_contacts(first, second, targets[identity])
        if not contact_set and (not a or not b or a & b or
                                not (peak_and_hold or a | b == required_directions(targets[identity]))):
            continue
        merged = _pair(owner, first, peer, second)
        owner['blocks'] = [merged if item is first else item for item in owner['blocks']]
        peer['blocks'] = [item for item in peer['blocks'] if item is not second]


def check_components(checks, source, block, fingerprint):
    if peer := block.get('peer_id'):
        secondary = block['components'][1]
        if issue := checks.issue(checks.canonical[peer], secondary['block_id'], _fingerprint(secondary)):
            return issue
    return checks.issue(source, block['block_id'], fingerprint)
