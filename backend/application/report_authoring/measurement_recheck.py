"""Recheck old workbook readings without replacing a source, a review or a draft."""
from collections import OrderedDict
from threading import Lock

from .measurement_sources import RECHECK_PROFILES, inspect_source, stored_file, valid_profile
from .worksheet_drafts import _digest

# Retain only block IDs and hashes. Each request still verifies the original
# via assets.read, including when a different request populated this cache.
_INDEXES = OrderedDict()
_LOCK = Lock()
_RESELECT = 'The reading history needs a new check. Re-select the original workbook before confirming.'


def _fingerprints(ws, project, dl, source, content):
    key = project, dl, source['id'], source['sha256']
    with _LOCK:
        if key in _INDEXES:
            _INDEXES.move_to_end(key)
            return _INDEXES[key]
    shared = {}
    data = inspect_source(ws.authoring, ws.measurement_tables, source['name'], content, dl, legacy_notes=shared)
    # Reconstruct only the extra header cells in v1. Both projections use
    # today's failure flags, facts, measurements and baseline dependencies.
    result = {b['block_id']: (b['fingerprint'],) for b in data['index']}
    if shared:
        for block in sorted(data['blocks'], key=lambda b: bool(b.get('baseline_id'))):
            part = block['block_id']
            if part in shared:
                block['facts'] = shared[part] | block['facts']
            if base := block.get('baseline_id'):
                block['baseline_fingerprint'] = result[base][-1]
            result[part] += (_digest(block),)
    with _LOCK:
        _INDEXES[key] = result
        if len(_INDEXES) > 16:
            _INDEXES.popitem(last=False)
    return result


class SourceChecks:
    """Check each original at most once in a review, including bulk previews."""

    def __init__(self, ws, project, dl, canonical):
        self.ws, self.project, self.dl = ws, project, dl
        self.canonical = canonical
        self.checked = {}

    def _check(self, source):
        if not valid_profile(source):
            return 'Older measurement format. Re-import the original to verify its test history.', None
        try:
            content = self.ws.authoring.assets.read(self.project, stored_file(source))
        except (OSError, ValueError, LookupError):
            return 'The retained original is missing or changed. Restore it before confirming.', None
        if source['profile'] not in RECHECK_PROFILES:
            return '', None
        if not self.dl or not self.ws.measurement_tables:
            return _RESELECT, None
        try:
            return '', _fingerprints(self.ws, self.project, self.dl, source, content)
        except (OSError, ValueError, LookupError):
            return _RESELECT, None

    def issue(self, source, part, fingerprint):
        key = source['id']
        if key not in self.checked:
            self.checked[key] = self._check(source)
        issue, index = self.checked[key]
        if index is not None and (not fingerprint or fingerprint not in index.get(part, ())):
            return _RESELECT
        return issue

    def previous(self, key, latest, links):
        # A legacy reader could have ignored a note that a later revision
        # removed. Equal stored blocks alone cannot carry that signature.
        inherited = []
        while key not in latest and key in links:
            newer = self.canonical[key.split(':', 1)[0]]
            key = links[key]
            prior, part = key.split(':', 1)
            older = self.canonical[prior]
            if older['profile'] in RECHECK_PROFILES:
                inherited.append((older, part, newer))
        previous = latest.get(key)
        if not previous or not self.dl:
            return previous
        for older, part, newer in reversed(inherited):
            if self.issue(older, part, previous.get('source_fingerprint')):
                return None
            if newer['profile'] not in RECHECK_PROFILES:
                current = self.checked[older['id']][1][part][0]
                if not any(b['block_id'] == part and b['fingerprint'] == current for b in newer['index']):
                    return None
                # Adapt this comparison only. Preserve the signed revision.
                previous = dict(previous, source_fingerprint=current)
        return previous
