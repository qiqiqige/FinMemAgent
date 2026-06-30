from __future__ import annotations

"""Thread-safe shared-state wrappers for concurrent question processing.

Provides minimal synchronized primitives—AtomicCounter and LockedDict—to
protect the global token budget and consolidation state across worker threads.
"""

import threading
from typing import Any


class AtomicCounter:
    """Thread-safe monotonic integer counter.

    Wraps a plain int behind a ``threading.Lock`` so that multiple workers can
    atomically increment the global token-spent tracker without data races.
    """

    def __init__(self, initial: int = 0) -> None:
        self._value: int = initial
        self._lock = threading.Lock()

    def add(self, delta: int) -> int:
        """Add *delta* and return the new value."""
        with self._lock:
            self._value += delta
            return self._value

    @property
    def value(self) -> int:
        with self._lock:
            return self._value

    def __repr__(self) -> str:
        return f"AtomicCounter({self.value})"


class LockedDict:
    """Thread-safe dictionary wrapper with recursive-lock semantics.

    ``threading.RLock`` allows the same thread to re-acquire the lock (e.g.
    nested ``get`` → ``set`` calls) without deadlocking.
    """

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._lock = threading.RLock()

    # -- dict-like interface --------------------------------------------------

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            self._data[key] = value

    def update(self, d: dict[str, Any]) -> None:
        with self._lock:
            self._data.update(d)

    def pop(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._data.pop(key, default)

    def keys(self) -> list[str]:
        with self._lock:
            return list(self._data.keys())

    def values(self) -> list[Any]:
        with self._lock:
            return list(self._data.values())

    def items(self) -> list[tuple[str, Any]]:
        with self._lock:
            return list(self._data.items())

    def __contains__(self, key: str) -> bool:
        with self._lock:
            return key in self._data

    def __len__(self) -> int:
        with self._lock:
            return len(self._data)

    def __getitem__(self, key: str) -> Any:
        with self._lock:
            return self._data[key]

    def __setitem__(self, key: str, value: Any) -> None:
        with self._lock:
            self._data[key] = value

    def __repr__(self) -> str:
        with self._lock:
            return repr(self._data)
