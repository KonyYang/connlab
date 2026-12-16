"""Recheck old workbook readings without replacing a source, a review or a draft."""
from collections import OrderedDict
from threading import Lock

from .measurement_sources import RECHECK_PROFILES, inspect_source, stored_file, valid_profile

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
    data = inspect_source(ws.authoring, ws.measurement_tables, source['name'], content, dl)
    result = {b['block_id']: b['fingerprint'] for b in data['index']}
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
        if index is not None and (not fingerprint or index.get(part) != fingerprint):
            return _RESELECT
        return issue

    def previous(self, key, latest, links):
        # A legacy reader could have ignored a note that a later revision
        # removed. Equal stored blocks alone cannot carry that signature.
        # Re-indexing the same bytes already validates the surviving blocks.
        inherited = []
        while key not in latest and key in links:
            newer = self.canonical[key.split(':', 1)[0]]
            key = links[key]
            prior, part = key.split(':', 1)
            older = self.canonical[prior]
            if older['profile'] in RECHECK_PROFILES and older['sha256'] != newer['sha256']:
                inherited.append((older, part))
        previous = latest.get(key)
        if previous and self.dl and any(self.issue(s, b, previous.get('source_fingerprint')) for s, b in inherited):
            return None
        return previous
