"""The water setpoint of the heat pump just before DCM sent an offset (#1561).

Without it a restart would forget the starting point, and a heat pump that never
moved could pass as confirmed. It is stored in the same transaction as the
command, in its own row: the command record keeps its format.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from typing import TYPE_CHECKING, Any

from .native_profiles import KEY, PRICE, SUN

if TYPE_CHECKING:
    from .native_journal import Journal

WITNESS = KEY + ".witness."
# Sensor of the offset, that offset, and the water setpoint the heat pump showed with it.
Reading = tuple[str, float, float]


def note(db: sqlite3.Connection, name: str, before: dict[str, Any], state: Any, reading: Reading | None, now: float) -> None:
    """Keep the reading from before the command until the heat pump has answered it."""
    if not state.changes:
        db.execute("DELETE FROM model_state WHERE key=?", (WITNESS+name,))
    elif reading and not (state.pending and before["pending"]):
        db.execute("INSERT OR REPLACE INTO model_state(key,value_json,updated_ts) VALUES(?,?,?)",
                   (WITNESS+name, json.dumps(reading), now))


def load(journal: Journal, prefix: str) -> dict[str, dict[str, Any]]:
    """Offsets waiting for an answer or held after verified confirmation."""
    waiting = {}
    with closing(sqlite3.connect(journal.path.as_uri()+"?mode=ro", uri=True)) as db:
        for name in (SUN, PRICE):
            rows = dict(db.execute("SELECT key,value_json FROM model_state WHERE key IN (?,?)",
                                   (prefix+name, WITNESS+name)))
            if prefix+name not in rows:
                continue
            state = json.loads(json.loads(rows[prefix+name])[1])
            if state["changes"] and (state["pending"] or state["count"]):
                start = json.loads(rows.get(WITNESS+name, "null"))
                change = state["changes"][0]
                waiting[name] = {"from": start, "step": (change["before"], change["after"]),
                                 "sent": state["sent"], "returning": state["returning"],
                                 "held": not state["pending"]}
    return waiting
