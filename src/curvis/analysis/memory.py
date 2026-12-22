"""What an analysis can use again from its earlier runs.

An edit usually changes one series of an analysis, but the analysis runs again as a
whole. A slow part of it that depends on one series only (its profile-likelihood
intervals) is kept with a key made from everything it was computed from, so the next run
computes only what has a new key.

Heavy analyses run in one of several worker processes, so the kept values travel with the
job: the main process passes those of the earlier runs to :func:`run_with_memory` and gets
the ones this run used back with the result.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

import numpy as np

ROUNDS = 3
"""The kept values are at most this many times those of the latest run, so that undoing the
last edits finds theirs again."""


@dataclass
class Memory:
    """Values by key. ``known`` is not changed by a run; ``used`` are the ones it needed."""

    known: Mapping[bytes, Any] = field(default_factory=dict)
    used: dict[bytes, Any] = field(default_factory=dict)

    def get(self, key: bytes) -> Any | None:
        value = self.known.get(key)
        if value is not None:
            self.used[key] = value
        return value

    def keep(self, key: bytes, value: Any) -> None:
        self.used[key] = value

    def followed_by(self, used: Mapping[bytes, Any]) -> Memory:
        """The memory for the next run, after one that used ``used``: the latest last, the
        oldest dropped."""
        known = {k: v for k, v in self.known.items() if k not in used} | dict(used)
        extra = len(known) - ROUNDS * len(used)
        return Memory(dict(list(known.items())[max(extra, 0) :]))


@dataclass(frozen=True)
class Remembered:
    """The result of a run with the values it used."""

    result: Any
    used: dict[bytes, Any]


_current: ContextVar[Memory | None] = ContextVar("curvis_analysis_memory", default=None)


def current() -> Memory | None:
    """The memory of the analysis that is running, or None when it has none."""
    return _current.get()


def key_of(*parts: Any) -> bytes:
    """A key for a value computed from ``parts``: arrays, and plain values in tuples and
    lists. Equal parts give the same key in every process."""
    digest = hashlib.sha256()

    def add(part: Any) -> None:
        if isinstance(part, np.ndarray):
            digest.update(f"a{part.dtype.str}{part.shape}:".encode())
            digest.update(part.tobytes())
        elif isinstance(part, (tuple, list)):
            digest.update(f"({len(part)}:".encode())
            for item in part:
                add(item)
        elif part is None or isinstance(part, (str, int, float)):
            value = part.item() if isinstance(part, np.generic) else part
            text = repr(value)
            digest.update(f"{type(value).__name__}{len(text)}:{text}".encode())
        else:
            raise TypeError(f"no key for a {type(part).__name__}")

    add(parts)
    return digest.digest()


def run_with_memory(run: Callable[..., Any], args: tuple[Any, ...], memory: Memory) -> Remembered:
    """``run(*args)`` with ``memory``. Module-level, so that a worker process can run it."""
    mine = Memory(memory.known)
    token = _current.set(mine)
    try:
        return Remembered(run(*args), mine.used)
    finally:
        _current.reset(token)
