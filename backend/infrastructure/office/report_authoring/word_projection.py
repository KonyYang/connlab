"""Bounded reuse of a pure projection of verified Word content, never a file or a review."""
from collections import OrderedDict
from copy import deepcopy
from hashlib import sha256
from threading import Lock


_MAX_SOURCE_BYTES = 8 * 1024 * 1024


class LastWordProjection:
    """Reuse small projections within one reader, without retaining XML or package bytes."""

    def __init__(self, *, capacity=1):
        if capacity < 1:
            raise ValueError('Projection capacity must be positive.')
        self._capacity = capacity
        self._lock = Lock()
        self._recent = OrderedDict()

    def read(self, xml, project):
        if len(xml) > _MAX_SOURCE_BYTES:
            return project()
        digest = sha256(xml).digest()
        with self._lock:
            previous = self._recent.get(digest)
            if previous is not None:
                self._recent.move_to_end(digest)
        if previous is not None:
            return deepcopy(previous[1])
        # Chapter tools annotate their results. Keep that state entirely request-local.
        result = project()
        snapshot = deepcopy(result)
        with self._lock:
            self._recent[digest] = len(xml), snapshot
            self._recent.move_to_end(digest)
            # The original source-size limit applies across all retained versions.
            while (len(self._recent) > self._capacity
                   or sum(size for size, _ in self._recent.values()) > _MAX_SOURCE_BYTES):
                self._recent.popitem(last=False)
        return result
