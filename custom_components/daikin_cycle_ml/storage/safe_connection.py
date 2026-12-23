"""#1572: a SQLite connection that lets go after a refused write.

Python opens a transaction before a write. When another writer holds the
database, SQLite refuses the statement but the transaction stays open, on the
old snapshot. Every later write on that connection then fails with "database is
locked". This connection ends such a transaction in the same step, on its own
thread, so no other statement can slip in between."""
from __future__ import annotations

import sqlite3
from typing import Any


def is_busy(err: sqlite3.OperationalError) -> bool:
    """Primary code, so the extended BUSY and LOCKED codes count too."""
    return (getattr(err, "sqlite_errorcode", 0) & 0xFF) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


class SafeConnection(sqlite3.Connection):
    """A caller's own open transaction is left alone; a refused statement wrote
    nothing, so there is nothing to lose in the one it opened itself."""

    def _guard(self, run: Any, *args: Any) -> sqlite3.Cursor:
        outer = self.in_transaction
        try:
            return run(*args)  # type: ignore[no-any-return]
        except sqlite3.OperationalError as err:
            if is_busy(err) and self.in_transaction and not outer:
                self.rollback()
            raise

    def execute(self, *args: Any) -> sqlite3.Cursor:
        return self._guard(super().execute, *args)

    def executemany(self, *args: Any) -> sqlite3.Cursor:
        return self._guard(super().executemany, *args)
