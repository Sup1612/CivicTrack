"""OWNER: M3. Keeps prepared scenario data in memory, so moving the budget slider does not rebuild it.

The key must cover everything that changes the scenarios (input data, seed, scenario count) and nothing that does
not (the budget). The cache lives in one process; separate worker processes do not share it.
"""

import hashlib
import json
from collections import OrderedDict
from collections.abc import Callable
from threading import Lock

import numpy as np
from numpy.typing import NDArray


def content_key(**parts: NDArray[np.generic] | str | int | float | None) -> str:
    """SHA-256 over named parts. Arrays count by dtype, shape and bytes, so any changed value changes the key."""
    digest = hashlib.sha256()
    for name in sorted(parts):
        part = parts[name]
        if isinstance(part, np.ndarray):
            header: list[object] = [name, "array", part.dtype.str, list(part.shape)]
            body = np.ascontiguousarray(part).tobytes()
        else:
            header, body = [name, type(part).__name__, part], b""
        digest.update(json.dumps(header).encode() + b"\n" + body)
    return digest.hexdigest()


class ScenarioCache[T]:
    """Least-recently-used cache. Entries can be close to a gigabyte, so only a few are kept."""

    def __init__(self, max_entries: int = 2) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be >= 1")
        self._max_entries = max_entries
        self._entries: OrderedDict[str, T] = OrderedDict()
        self._lock = Lock()

    def __contains__(self, key: str) -> bool:
        with self._lock:
            return key in self._entries

    def get_or_build(self, key: str, build: Callable[[], T]) -> T:
        """Return the stored entry, or build and store it. Building holds the lock, so it never runs twice."""
        with self._lock:
            if key not in self._entries:
                self._entries[key] = build()
                if len(self._entries) > self._max_entries:
                    self._entries.popitem(last=False)
            self._entries.move_to_end(key)
            return self._entries[key]
