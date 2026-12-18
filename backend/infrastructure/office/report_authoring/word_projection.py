"""Bounded reuse of a pure projection of word/document.xml, never a file or a review."""
from copy import deepcopy
from hashlib import sha256
from threading import Lock


class LastWordProjection:
    """Each reader retains only its last small body projection, without XML or package bytes."""

    def __init__(self):
        self._lock = Lock()
        self._last = None

    def read(self, xml, project):
        if len(xml) > 8 * 1024 * 1024:
            return project()
        digest = sha256(xml).digest()
        with self._lock:
            previous = self._last
        if previous and previous[0] == digest:
            return deepcopy(previous[1])
        # Chapter tools annotate their results. Keep that state entirely request-local.
        result = project()
        snapshot = deepcopy(result)
        with self._lock:
            self._last = digest, snapshot
        return result
