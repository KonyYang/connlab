"""Retain the original once, keep origin/version history distinct from parsing."""
from hashlib import sha256
from pathlib import PurePath
import re
from uuid import uuid4

from backend.domain.resistance_evidence import extract_measurements
from backend.domain.force_import import extract_force
from .force_evidence import index_force
from backend.domain.report_authoring import ReportSource, ReportAuthoringConflict
from .worksheet_drafts import _digest

PROFILE = 'worksheet.ir-dwv.v4'
RESISTANCE_PROFILE = 'worksheet.resistance.v3'
FORCE_PROFILE = 'worksheet.force.v1'
# These readers stored complete block fingerprints, but could miss compound
# remarks. Earlier IR/DWV versions cannot establish equivalent facts at all.
RECHECK_PROFILES = ('worksheet.ir-dwv.v3', 'worksheet.resistance.v1', 'worksheet.resistance.v2')
_LIMIT = 256 * 1024 * 1024
_PROJECT = re.compile(r'DL-\d{4}-\d{2}-\d{3}(?:[a-z][a-z0-9]*)?(?![a-z0-9])', re.I)


def valid_profile(source):
    """The blocks can be compared. Reusing a signature also requires SourceChecks."""
    return source['profile'] in (PROFILE, RESISTANCE_PROFILE, FORCE_PROFILE) or source['profile'] in RECHECK_PROFILES


def needs_expanded_scan(source):
    # Never reuse pre-fix readings as a fresh import, even after A -> B -> A.
    if source['profile'] == PROFILE and any(
            w.startswith('Verified Tools mechanical package.') for w in source['warnings']):
        return True
    return source['profile'] in RECHECK_PROFILES or (
        source['profile'] == PROFILE and not source.get('resistance_checked')
        and any(w.endswith('No supported IR/DWV block found.') for w in source['warnings']))


def _redirect(current, old, new):
    for origin, identity in current.items():
        if identity == old:
            current[origin] = new


def stored_file(source):
    return ReportSource(source['id'], 'evidence', source['name'], source['sha256'],
                        source['size_bytes'], source['created_at'])


def source_index(history):
    """Aliases can point at identical retained bytes without duplicating measurements."""
    current = {}
    canonical = {}
    for source in history:
        if not source.get('ref_id'):
            canonical[source['id']] = {**source, 'aliases': list(source['aliases'])}
        identity = source.get('ref_id') or source['id']
        if older := source.get('reindexed_from'):
            previous = canonical[older]
            if previous['sha256'] != source['sha256'] or older not in current.values():
                raise ReportAuthoringConflict('The new reading index does not match the original source.')
            _redirect(current, older, identity)
            names = [previous['name'], *previous['aliases']]
            canonical[identity]['aliases'] = [name for name in names if name != source['name']]
        current[source['origin']] = identity
        names = canonical[identity]['aliases']
        if source['name'] != canonical[identity]['name'] and source['name'] not in names:
            names.append(source['name'])
    active = set(current.values())
    for source in canonical.values():
        source['current'] = source['id'] in active
    return current, canonical


def source_options(report):
    return [dict(source_id=s.source_id, file_name=s.file_name, role=s.role)
            for s in report.sources if s.role in {'cr', 'mechanical', 'evidence', 'tools_result_package'}]


def selected_files(authoring, project, uploads, selection):
    yield from ((name, 'upload:'+name.casefold(), blob) for name, blob in uploads)
    for item in selection['items']:
        data = authoring.inventory.read_selected(project, root_token=selection['root_token'], **item)
        yield data['file_name'], 'folder:'+data['source_locator'].casefold(), data['content']
    if selection['source_ids']:
        report = authoring.repository.get(project)
        for key in selection['source_ids']:
            s = authoring._source(report, key)
            if s.role not in {'cr', 'mechanical', 'evidence', 'tools_result_package'}:
                raise ValueError('Choose a retained measurement source.')
            yield s.file_name, 'report:'+key, authoring.assets.read(project, s)


def inspect_source(authoring, read_tables, name, blob, dl, *, legacy_notes=None):
    ext = PurePath(name).suffix.lower()
    if ext == '.zip':
        authoring.inspect_upload(name, blob, 'tools_result_package', dl)
        package = authoring.tools_packages.inspect(blob)
        if package['kind'] != 'mechanical':
            return dict(blocks=[], warnings=[
                f"Verified Tools {package['kind']} package. Use Import Tools result package in the full report."])
        from .force_sources import package_force
        data = package_force(package, read_tables, dl)
    elif ext == '.pdf':
        from .force_sources import instrument_force
        data = instrument_force(name, read_tables(name, blob, dl))
    elif ext == '.xlsx':
        tables = read_tables(name, blob, dl)
        # The worksheet resolves competing claims after matching the actual Matrix.
        # A parser-only warning here would also flag complementary Power/Signal evidence.
        mechanical = extract_force(tables, compare_scopes=False)
        others = [s for s in tables if s.sheet_name not in mechanical['sheet_names']]
        data = extract_measurements(others) if others else dict(blocks=[], warnings=[])
        if mechanical['blocks']:
            if not data['blocks']:
                data['warnings'] = [w for w in data['warnings'] if not w.endswith('No supported IR/DWV block found.')]
            data['blocks'].extend(mechanical['blocks'])
            data['warnings'].extend(mechanical['warnings'])
    else:
        raise ValueError('Use an IR/DWV, LLCR/CR or mechanical XLSX, an instrument PDF or a Tools package.')
    shared = data.pop('shared_notes', {})
    if legacy_notes is not None:
        legacy_notes.update(shared)
    if not data['blocks']:
        raise ValueError('No supported IR/DWV, LLCR/CR or force records recognized. Check the layout or use the original import tools.')
    if len({b['block_id'] for b in data['blocks']}) != len(data['blocks']):
        raise ValueError('Repeated block location. Check the workbook before review.')
    if len(data['blocks']) > 1000 or sum(len(b['records']) for b in data['blocks']) > 50000:
        raise ValueError('Select a smaller set of measurements.')
    # Bind changes to initial facts (not just the rounded initial value) to
    # dependent deltas, without invalidating independent absolute stages.
    by_id = {b['block_id']: b for b in data['blocks']}
    for block in data['blocks']:
        if block['metric'] == 'force':
            index_force(block)
        if baseline := block.get('baseline_id'):
            block['baseline_fingerprint'] = _digest(by_id[baseline])
    data['index'] = [
        {k: b.get(k, '') for k in ('block_id','group','sheet_group','sheet_name','anchor','stage','metric')}
        | {k: b[k] for k in ('quantity', 'baseline_id') if k in b}
        | ({k: b[k] for k in ('kind', 'condition', 'directions', 'facts') if k in b} if b['metric']=='force' else {})
        | dict(fingerprint=_digest(b), records=[]) for b in data['blocks']]
    return data


def project_mismatch(block, names, dl):
    labels = [*names, *block.get('project_labels', [])]
    return any(m.casefold() != dl.casefold() for text in labels for m in _PROJECT.findall(text))


def _other_projects(name, dl):
    # Removing our own project prefix is a rename. A different project
    # identifier must remain separately reviewable even for identical bytes.
    return {code.casefold() for code in _PROJECT.findall(name) if code.casefold() != dl.casefold()}


def _changes(old, data):
    before = {b['block_id']:b['fingerprint'] for b in old.get('index', [])}
    after = {b['block_id']:b['fingerprint'] for b in data.get('index', [])}
    same = sum(before[k] == after[k] for k in before.keys() & after.keys())
    changed = len(before.keys() & after.keys()) - same
    return (f"Compared with v{old['version']} · {same} unchanged · {changed} changed · "
            f"{len(after.keys() - before.keys())} added · {len(before.keys() - after.keys())} removed.")


def retain(store, authoring, read_tables, project, dl, uploads, selection, request_id):
    existing = store.sources(project, details=False)
    current, known = source_index(existing)
    retained = set(known)
    prepared, warnings, received, total = [], [], {}, 0
    for name, origin, blob in selected_files(authoring, project, uploads, selection):
        total += len(blob)
        if total > _LIMIT:
            raise ValueError('Select no more than 256 MB per import.')
        if not name or len(name) > 255 or re.search(r'[\\/:*?"<>|\x00-\x1f]', name):
            raise ValueError('Choose a valid source file name.')
        digest = sha256(blob).hexdigest()
        if origin in received and received[origin] != digest:
            raise ValueError('Two different files share the same upload name. Select each version separately.')
        received[origin] = digest
        latest = known.get(current.get(origin))
        if latest and latest['sha256'] == digest and valid_profile(latest) and not needs_expanded_scan(latest):
            if latest['id'] in retained:
                authoring.assets.read(project, stored_file(latest))
            continue
        matches = [s for s in reversed(list(known.values())) if s['sha256'] == digest
                   and valid_profile(s)
                   and PurePath(s['name']).suffix.lower() == PurePath(name).suffix.lower()]
        peer = next((s for s in matches if s['id'] in current.values()
                     and _other_projects(name, dl) == _other_projects(s['name'], dl)), None)
        reindex = peer if peer and needs_expanded_scan(peer) else None
        matches = [s for s in matches if not needs_expanded_scan(s)]
        try:
            if reindex:
                authoring.assets.read(project, stored_file(reindex))
                data = inspect_source(authoring, read_tables, name, blob, dl)
                data['reindexed_from'] = reindex['id']
                peer = None
            elif peer:
                if peer['id'] in retained:
                    authoring.assets.read(project, stored_file(peer))
                data = dict(ref_id=peer['id'], blocks=[], warnings=[])
            elif matches:
                # A re-selected historical file receives a new source identity.
                # Reuse the reading table, never an intervening superseded signature.
                cached = matches[0]
                if 'blocks' not in cached:
                    cached = next(s for s in store.sources(project) if s['id'] == cached['id'])
                data = dict(reused_from=cached['id'], blocks=cached['blocks'], resistance_checked=True,
                            index=cached.get('index', []), warnings=cached['warnings'])
                warnings.append(f"{name}: reused readings from v{cached['version']}. Check the current scope.")
            else:
                data = inspect_source(authoring, read_tables, name, blob, dl)
        except ValueError as exc:
            if latest:
                raise ValueError(f'{name}: replacement could not be checked. Review the retained version. {exc}') from exc
            warnings.append(f'{name}: {exc}')
            continue
        if latest:
            warnings.append(name + ' · ' + _changes(latest, peer or data))
        profile = peer['profile'] if peer else (
            FORCE_PROFILE if any(b['metric'] == 'force' for b in data['blocks']) else
            RESISTANCE_PROFILE if any(b['metric'] in ('llcr', 'cr') for b in data['blocks']) else PROFILE)
        source = dict(data, id=uuid4().hex, name=name, sha256=digest, size_bytes=len(blob),
                      origin=origin, profile=profile, version=len(existing)+len(prepared)+1,
                      created_at=authoring._now(), aliases=[], request_id=request_id)
        if not peer:
            known[source['id']] = source
        if reindex:
            _redirect(current, reindex['id'], source['id'])
        current[origin] = (peer or source)['id']
        prepared.append((source, blob))
    if not received:
        raise ValueError('Select one or more measurement sources.')
    old = [s for s in existing if s.get('request_id') == request_id]
    if old and (prepared or any(received.get(s['origin']) != s['sha256'] for s in old)):
        raise ReportAuthoringConflict('This request was used for another import. Reopen current sources.')
    if prepared:
        for source, blob in prepared:
            if not source.get('ref_id'):
                authoring.assets.retain(project, stored_file(source), blob)
        store.append_sources(project, [s for s, _ in prepared])
    return warnings
