"""FIFO admission for known independent, short-lived WAL writers.

External processes and unrelated writers still use SQLite's normal bounded
contention handling. History quarantine is deliberately independent: a real
observation may arrive while an importer awaits its canonical COMMIT.
"""
from __future__ import annotations

import asyncio
import os
from weakref import WeakValueDictionary

_LOCKS: WeakValueDictionary[tuple[asyncio.AbstractEventLoop, str], asyncio.Lock] = WeakValueDictionary()


def for_path(path: str) -> asyncio.Lock:
    """Share admission within one HA event loop and database, not other DBs."""
    key = asyncio.get_running_loop(), os.path.abspath(path)
    lock = _LOCKS.get(key)
    if lock is None:
        lock = _LOCKS[key] = asyncio.Lock()
    return lock
