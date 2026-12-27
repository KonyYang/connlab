"""Raw LLCR inputs shared by the dataset, workbook-block and selected-cell importers."""
from collections import defaultdict

from backend.domain.group_management import digest
from backend.domain.resistance_import_layout import numeric
from .delivery_scope import step_key

_RAW = 'llcr:raw:'
_SCOPE = 'llcr:scope:'
_UNAVAILABLE = _RAW + 'unavailable'


def entry_key(entry):
    return entry.confirmed_group_id, entry.confirmed_row_id, entry.matrix_step_token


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


def reviewed_inputs(store, project, reviews, selected, *, legacy=False):
    # Only read the immutable block payloads if this completion actually
    # concerns signed LLCR blocks. No workbook reads or per-step queries.
    signed = {}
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
            signed[row['id']] = key
    if signed:
        for source in store.sources(project):
            for block in source['blocks']:
                key = signed.get(source['id'] + ':' + block['block_id'])
                if key:
                    yield key, block_inputs(block['sheet_name'], block['records'])


def legacy_basis(row, prior):
    # Keep the last direct event. A subsequent dependent-only retest has
    # a different set of result IDs and cannot replace this boundary.
    if row['dependent']:
        return prior.get('legacy_basis')
    if not any(f.startswith(_RAW) for f in row['fingerprints']):
        return row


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


def restore_history(limits, targets, project, matrix, datasets, results, measurements):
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
    if signed and measurements:
        reviews = measurements.reviews(project, matrix)
        for key, samples in reviewed_inputs(measurements, project, reviews, signed, legacy=True):
            limits[key]['fingerprints'].update(samples)


def indistinguishable(prior, samples):
    if _UNAVAILABLE in samples or _UNAVAILABLE in prior:
        return True
    # A different set of cells or specimen labels is not proof of new readings.
    for sample in samples:
        if sample.startswith(_SCOPE):
            if sample not in prior:
                return True
        elif sample in prior:
            return True
    return False


def prior_inputs(limits):
    return {key: limit['fingerprints'] for key, limit in limits.items()
            if any(f.startswith(_RAW) for f in limit['fingerprints'])}


def stale_result(limits, target, data, context):
    if data.get('quantity') != 'resistance_stages':
        return False
    key = step_key(target)
    direct = limits.get(key, {}).get('fingerprints', ())
    if any(f.startswith(_RAW) for f in direct):
        if any(row.get('input_quantity') == 'delta' for row in data['rows']):
            return True  # A derived difference alone cannot attest the retested raw final.
        if indistinguishable(direct, block_inputs(data.get('sheet_name'), data['rows'])):
            return True
    if any(row.get('quantity') == 'delta' for row in data['rows']):
        initial = next((step_key(step) for step in context.get('llcr_intents', ())
                        if step['group_id'] == key[0]), None)
        old = limits.get(initial, {}).get('fingerprints', ())
        if any(f.startswith(_RAW) for f in old):
            return indistinguishable(old, block_inputs(data.get('sheet_name'), data['rows'], baseline=True))
    return False
