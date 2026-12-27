"""Raw LLCR inputs shared by the dataset, workbook-block and selected-cell importers."""
from collections import Counter, defaultdict

from backend.domain.group_management import digest
from backend.domain.resistance_import_layout import numeric
from . import llcr_assignments
from .delivery_scope import step_key

_RAW = 'llcr:raw:'
_SCOPE = 'llcr:scope:'
_POSITION = 'llcr:column-values:'
_UNAVAILABLE = _RAW + 'unavailable'
_ASSIGNED = 'llcr:assigned:'
_POINT = 'llcr:point:'
POINT_HISTORY = 'llcr:points:v1'


def entry_key(entry):
    return entry.confirmed_group_id, entry.confirmed_row_id, entry.matrix_step_token


def _point_inputs(kind, readings):
    # Permuting even one point can change every sample vector. Count all
    # readings per category, including duplicates. An equivalent re-upload
    # or later event must not add another copy of the same set of readings.
    counts = Counter((sheet, value) for (sheet, _), rows in readings.items() for _, value in rows)
    origin = digest(sorted(counts.items()))
    for reading, count in counts.items():
        yield f'{_POINT}{kind}:{origin}:{digest(reading)}:{count}'


def _point_counts(inputs):
    totals = defaultdict(Counter)
    for item in inputs:
        if item.startswith(_POINT):
            kind, _, reading, count = item[len(_POINT):].split(':')
            totals[kind][reading] += int(count)
    return totals


def _samples(rows):
    # The legacy importer confirms a whole step. Changing a different specimen
    # or the shared bulk correction cannot verify an unchanged sample.
    samples, cells = defaultdict(list), defaultdict(list)
    for sheet, sample, point, unit, value in rows:
        if not sheet or not sample or not point or unit not in ('mΩ', 'Ω'):
            return {_UNAVAILABLE}
        try:
            raw = numeric(value)
        except ValueError:
            return {_UNAVAILABLE}
        milliohms = raw * 1000 if unit == 'Ω' else raw
        key = sheet, str(sample).removesuffix('#')
        samples[key].append((point, milliohms.as_integer_ratio()))
        cells[key].append((point, raw.as_integer_ratio()))
    if not samples:
        return {_UNAVAILABLE}
    scope = [(key, sorted(point for point, _ in values)) for key, values in samples.items()]
    # A manual unit change can alter the converted result while leaving
    # every selected cell untouched. Check both forms independently.
    result = {_SCOPE + digest(sorted(scope))}
    # Raw rows enumerate specimens in column order within each sheet.
    # A changed label cannot renew an unchanged column. Compare the full
    # point vector, not a single reading shared with some other specimen.
    for kind, readings in (('physical', samples), ('cell', cells)):
        result.update(_point_inputs(kind, readings))
        positions = defaultdict(int)
        series = []
        for (sheet, sample), points in readings.items():
            positions[sheet] += 1
            # Keep multiplicities, but do not let renumbering points renew
            # the same readings. The exact point mapping is checked below.
            vector = sorted(value for _, value in points)
            result.add('llcr:values:' + digest([kind, sheet, sample, vector]))
            result.add(_POSITION + digest([kind, sheet, positions[sheet], vector]))
            series.append((sheet, vector))
        # Also reject a complete permutation of the old reading vectors.
        result.add('llcr:series:' + digest([kind, sorted(series)]))
    for key, values in samples.items():
        result.add(_RAW + digest([key, sorted(values)]))
        result.add('llcr:cell:' + digest([key, sorted(cells[key])]))
    return result


def _location(reading):
    return reading.source_sheet, reading.sample_index, reading.position


def dataset_inputs(dataset, selected):
    """Match the importer's first stage per group, including ΔR point subsets."""
    initial, baselines = {}, {}
    for entry in dataset.payload.entries:
        key = entry_key(entry)
        first = initial.setdefault(key[0], key)
        if key in selected:
            yield key, key, _samples((*_location(m), m.raw_unit, m.raw_value) for m in entry.measurements)
        if entry.stage == 'delta' and first in selected:
            baseline = baselines.get(first, {})
            yield key, first, _samples((*_location(m), *baseline.get(_location(m), ('', None)))
                                       for m in entry.measurements)
        if key == first and key in selected and entry.stage == 'initial':
            baselines[first] = {_location(m): (m.raw_unit, m.raw_value) for m in entry.measurements}


def block_inputs(sheet, records, *, baseline=False):
    def rows():
        for row in records:
            value, unit = row.get('raw_value'), row.get('source_unit')
            if baseline:
                value = row.get('baseline_raw_value')
                if value is None and 'bulk_value' not in row:
                    value = row.get('baseline_mohm')
                    if value is not None and unit == 'Ω':
                        value = numeric(value) / 1000
            yield row.get('sheet_name') or sheet, row.get('sample_id'), row.get('pair'), unit, value
    return _samples(rows())


def reviewed_inputs(store, project, matrix, reviews, selected, windows, *, legacy=False, sources=None):
    signed = defaultdict(set)
    for review in reviews:
        for row in review['rows']:
            if row['status'] != 'confirmed' or row.get('metric') != 'llcr':
                continue
            key = step_key(row)
            if key not in selected:
                continue
            if legacy:
                basis = selected[key]
                if row.get('source_sha256') not in basis['sources']:
                    continue
                if basis['fingerprints'] and row.get('source_fingerprint') not in basis['fingerprints']:
                    continue
            signed[row['id']].add(key)
    pending = llcr_assignments.saved_blocks(store, project, matrix, reviews, windows)
    ids = signed.keys() | pending.keys()
    if not ids:
        return
    if sources is None:
        sources = store.sources(project, source_ids={ident.split(':', 1)[0] for ident in ids})
    for source in sources:
        for block in source['blocks']:
            ident = source['id'] + ':' + block['block_id']
            for key in signed.get(ident, ()):
                yield key, block_inputs(block['sheet_name'], block['records'])
            for key, row in pending.get(ident, {}).items():
                if llcr_assignments.matches(row, source, block):
                    samples = unified_inputs(block)
                    # A saved draft cannot authorize a new scope or make an
                    # incomplete measurement a permanent ban on all readings.
                    if _UNAVAILABLE not in samples:
                        yield key, {_ASSIGNED + f for f in samples if not f.startswith(_SCOPE)}


def legacy_basis(row, prior, request):
    # Keep the last direct event. A subsequent dependent-only retest has
    # a different set of result IDs and cannot replace this boundary.
    if row['dependent']:
        return prior.get('legacy_basis')
    if POINT_HISTORY not in row['fingerprints']:
        return dict(row, request=request)


def _restore_datasets(limits, legacy, project, matrix, store):
    missing = {k: row['dataset_revision'] for k, row in legacy.items()
               if row.get('dataset_revision') and any(i.startswith('llcr:') for i in row['result_ids'])}
    if not missing:
        return
    found = set()
    for older in store.list_datasets(project) if store else ():
        if older.confirmed_matrix_id != matrix:
            continue
        for _, source, samples in dataset_inputs(older, missing):
            if older.revision <= missing[source]:
                limits[source]['fingerprints'].update(samples)
            if older.revision == missing[source]:
                found.add(source)
    for key in missing.keys() - found:
        limits[key]['fingerprints'].add(_UNAVAILABLE)


def restore_history(limits, targets, project, matrix, datasets, results, measurements, *, reviews=None, sources=None):
    """Reconstruct only what the pre-fingerprint client linked to the direct retest."""
    legacy = {key: limit['legacy_basis'] for key, limit in limits.items()
              if limit['legacy_basis'] and (key in targets or any(
                  ident.startswith('llcr:') for ident in limit['legacy_basis']['result_ids']))}
    if not legacy:
        return
    _restore_datasets(limits, legacy, project, matrix, datasets)
    retained = {ident: key for key, row in legacy.items() for ident in row['result_ids']
                if not ident.startswith('llcr:')}
    if retained:
        for result in results():
            key = retained.get(result['result_id'])
            if (key and result['matrix_id'] == matrix and key == step_key(result['target'])
                    and result['kind'] == 'resistance_stages'):
                data = result['data']
                limits[key]['fingerprints'].update(block_inputs(data.get('sheet_name'), data['rows']))

    # Older unified signatures have a source digest and a block fingerprint.
    # Do not absorb later reviews of another source in the same Matrix.
    signed = {k: row for k, row in legacy.items() if row['fingerprints'] or (
        row['sources'] and not row['result_ids'])}
    windows = {k: row['request'] for k, row in legacy.items() if row['request']}
    if (signed or windows) and measurements:
        if reviews is None:
            reviews = measurements.reviews(project, matrix)
        for key, samples in reviewed_inputs(
                measurements, project, matrix, reviews, signed, windows, legacy=True, sources=sources):
            limits[key]['fingerprints'].update(samples)


def reuse_reason(prior, samples):
    if _UNAVAILABLE in samples or _UNAVAILABLE in prior:
        return 'prior'
    assigned = False
    for sample in samples:
        if sample.startswith(_POINT):
            continue
        if sample.startswith(_SCOPE):
            if sample not in prior and any(f.startswith(_SCOPE) for f in prior):
                return 'prior'
        elif sample in prior:
            return 'prior'
        elif _ASSIGNED + sample in prior:
            assigned = True
    # Cross-round splicing can change every point as well as every column.
    # Require the complete candidate in a single representation, never a
    # mixture of raw cell values and converted physical quantities.
    current = _point_counts(samples)
    if current:
        signed = _point_counts(prior)
        if any(values <= signed[kind] for kind, values in current.items()):
            return 'prior'
        extra = _point_counts(f[len(_ASSIGNED):] for f in prior
                              if f.startswith(_ASSIGNED + _POINT) and f[len(_ASSIGNED):] not in prior)
        if any(values <= signed[kind] + extra[kind] for kind, values in current.items()):
            return 'assigned'
    return 'assigned' if assigned else None


def indistinguishable(prior, samples):
    return reuse_reason(prior, samples) is not None


def _has_inputs(fingerprints):
    return any(f.startswith((_RAW, _ASSIGNED)) for f in fingerprints)


def prior_inputs(limits):
    return {key: limit['fingerprints'] for key, limit in limits.items()
            if _has_inputs(limit['fingerprints'])}


def unified_inputs(block):
    # The dependency is checked separately against the exact initial block.
    # A directly retested final still needs its own absolute readings.
    if any(r.get('input_quantity') == 'delta' for r in block['records']):
        return {_UNAVAILABLE}
    return block_inputs(block['sheet_name'], block['records'])


def _vi_inputs(data, baseline):
    # The V/I mapper retains the input pairs. Equal calculated R alone
    # does not imply equal measurements. Record labels aren't new samples.
    raw, converted = defaultdict(list), defaultdict(list)
    for row in data['rows']:
        sample = row['sample_id']
        if baseline:
            value = numeric(row['initial_mohm']).as_integer_ratio()
            raw[sample].append(value)
            converted[sample].append(value)
        else:
            current = numeric(row['current_a']).as_integer_ratio()
            voltage = numeric(row['voltage'])
            raw[sample].append((current, voltage.as_integer_ratio()))
            mv = voltage * 1000 if row['voltage_unit'] == 'V' else voltage
            converted[sample].append((current, mv.as_integer_ratio()))
    result = {_SCOPE + digest(sorted((k, len(values)) for k, values in raw.items()))}
    for sample in raw:
        result.add('cell:' + digest([sample, sorted(raw[sample])]))
        result.add('mv:' + digest([sample, sorted(converted[sample])]))
    return result


def restore_vi_history(limits, events, matrix, intents, results):
    """Use the immutable result IDs captured at completion, also for old events."""
    initial = {}
    for step in intents:
        initial.setdefault(step['group_id'], step_key(step))
    targets = limits.keys() & {step_key(step) for step in intents}
    if not targets:
        return
    retained = {r['result_id']: r for r in results if r['matrix_id'] == matrix and r['kind'] == 'cr'
                and r['data'].get('test_type') == 'contact_resistance'}
    if not retained:
        return
    for event in events:
        if event['matrix_id'] != matrix or event['action'] != 'complete':
            continue
        group = event['group_id']
        affected = {(group, r['row_id'], r['step_token']): r for r in event['basis']['rows']}
        for key in targets.intersection(affected):
            row = affected[key]
            for ident in row['result_ids']:
                result = retained.get(ident)
                if not result or step_key(result['target']) != key:
                    continue
                data = result['data']
                if not row['dependent']:
                    limits[key].setdefault('vi', set()).update(_vi_inputs(data, False))
                if initial[group] in affected and data.get('quantity') == 'delta':
                    limits[key].setdefault('vi_base', set()).update(_vi_inputs(data, True))


def stale_result(limits, target, data, context):
    key = step_key(target)
    if data.get('test_type') == 'contact_resistance' and data.get('quantity') in ('absolute', 'delta'):
        limit = limits.get(key, {})
        if limit.get('vi') and indistinguishable(limit['vi'], _vi_inputs(data, False)):
            return True
        if limit.get('vi_base') and data['quantity'] == 'delta':
            return indistinguishable(limit['vi_base'], _vi_inputs(data, True))
    if data.get('quantity') != 'resistance_stages':
        return False
    direct = limits.get(key, {}).get('fingerprints', ())
    if _has_inputs(direct):
        if any(row.get('input_quantity') == 'delta' for row in data['rows']):
            return True  # A derived difference alone cannot attest the retested raw final.
        if indistinguishable(direct, block_inputs(data.get('sheet_name'), data['rows'])):
            return True
    if any(row.get('quantity') == 'delta' for row in data['rows']):
        initial = next((step_key(step) for step in context.get('llcr_intents', ())
                        if step['group_id'] == key[0]), None)
        old = limits.get(initial, {}).get('fingerprints', ())
        if _has_inputs(old):
            return indistinguishable(old, block_inputs(data.get('sheet_name'), data['rows'], baseline=True))
    return False
