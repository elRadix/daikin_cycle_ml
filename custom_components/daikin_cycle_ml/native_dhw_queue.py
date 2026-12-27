"""Manual native DHW claim protocol. No independent dispatch path or authority.

The future caller must use the existing native fleet pending-effect transaction
and hold the one-off queue lock. Merely storing a row never authorizes equipment.
"""
from __future__ import annotations

import json
import math
import sqlite3
from typing import Any
from uuid import UUID

from .native_journal import digest, encode
from .native_provider import require

KEY = "dhw_one_off_v1"
PREFIX = "tank:oneoff:"


def number(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def request_key(row: dict[str, Any]) -> str:
    rid = row.get("request_id")
    start: Any = row.get("start_ts")
    end: Any = row.get("end_ts")
    target: Any = row.get("target_c")
    require(isinstance(rid, str) and len(rid) == 32 and UUID(hex=rid).hex == rid,
            "native_request_invalid")
    require(number(start) and number(end) and number(target)
            and 0 < start < end <= start + 3600 and 45 <= target <= 60, "native_request_invalid")
    return f"{PREFIX}{rid}:{float(start)}:{float(end)}:{float(target)}"


def claim(db: sqlite3.Connection, *, pending: dict[str, Any], binding: str, scope: str,
          profile_revision: int, mode: str, role: str, entity: str, limit: float | None,
          now: float) -> None:
    """Consume only the matching scheduled row while committing its pending native effect."""
    require(db.in_transaction, "native_request_not_atomic")
    data = db.execute("SELECT value_json FROM model_state WHERE key=?", (KEY,)).fetchone()
    require(data is not None, "native_request_missing")
    assert data is not None
    row = json.loads(data[0])
    require(isinstance(row, dict) and row.get("source") == "native" and row.get("state") == "scheduled"
            and row.get("route_binding") == binding and row.get("scope") == scope
            and type(profile_revision) is int and type(row.get("profile_revision")) is int
            and row.get("profile_revision") == profile_revision
            and mode in ("act", "ask") and row.get("mode") == mode and row.get("method") == role
            and row.get("entity") == entity, "native_request_changed")
    request = request_key(row)
    target = row["target_c"]
    require(number(now) and number(row.get("checked_ts")) and number(row.get("ready_by_ts"))
            and 0 <= now-row["checked_ts"] <= 120 and row["start_ts"] <= now <= row["end_ts"]-60
            and row["end_ts"] <= row["ready_by_ts"] and pending.get("last") == request
            and pending.get("pending") == 1 and pending.get("count") == 0
            and pending.get("phase") == "standalone" and pending.get("sent") == now
            and pending.get("until") == row["end_ts"], "native_request_changed")
    changes: Any = pending.get("changes")
    require(isinstance(changes, list) and len(changes) == 1 and isinstance(changes[0], dict)
            and changes[0].get("entity") == entity, "native_request_changed")
    change = changes[0]
    if role == "target":
        require(change.get("after") == target and change.get("operation") == "number.set_value"
                and change.get("attribute") == "value", "native_request_changed")
    else:
        require(number(limit) and limit == target and (
            (role == "switch" and change.get("before") == "off" and change.get("after") == "on" and
             change.get("operation") == "switch") or
            (role == "performance" and change.get("before") == "heat_pump" and change.get("after") == "performance"
             and change.get("operation") == "water_heater.set_operation_mode" and
             change.get("attribute") == "operation_mode")), "native_request_changed")
    row.update(state="dispatched", reason="awaiting_readback", claimed_ts=now,
               native_journal_binding=pending.get("binding"), native_request=request)
    changed = db.execute("UPDATE model_state SET value_json=?,updated_ts=? WHERE key=? AND value_json=?",
                         (encode(row), now, KEY, data[0])).rowcount
    require(changed == 1, "native_request_changed")


def reconcile(row: dict[str, Any], journal: str | None) -> str:
    """A durable claim can never be reissued just because its journal is unavailable."""
    if row.get("state") == "scheduled":
        return "unclaimed"
    if row.get("native_returned") is True:
        return "return_confirmed"
    if not journal or not row.get("native_journal_binding") or not row.get("native_request"):
        return "recovery"
    try:
        checksum, text = json.loads(journal)
        state = json.loads(text)
        if (digest(text) != checksum or state["binding"] != row["native_journal_binding"]
                or state["last"] not in (row["native_request"], row.get("native_recovery_key")) or state["phase"] != "standalone"):
            return "recovery"
        if state["pending"] > 0:
            return "waiting_readback"
        if state["pending"] < 0 or state["returning"]:
            return "return_pending"
        if state["count"] == len(state["changes"]) == 1 and state["held_since"] > 0:
            return "application_confirmed"  # a verified setting is not a running compressor
        if state["count"] == 0 and not state["changes"]:
            # An explicitly voided pre-send claim also leaves an empty journal.
            # Keep its recorded uncertainty, not a fictional verified return.
            return "recovery" if row.get("native_recovery") is True else "return_confirmed"
    except (ValueError, KeyError, TypeError):
        pass
    return "recovery"


def note(db: sqlite3.Connection, before: dict[str, Any], state: dict[str, Any], now: float) -> None:
    """Record independent journal confirmations, including a unit's verified self-return."""
    try:
        _note(db, before, state, now)
    except (ValueError, KeyError, TypeError, sqlite3.Error):
        # Never strand a verified return merely because optional request reporting failed.
        return


def _note(db: sqlite3.Connection, before: dict[str, Any], state: dict[str, Any], now: float) -> None:
    data = db.execute("SELECT value_json FROM model_state WHERE key=?", (KEY,)).fetchone()
    if not data:
        return
    row = json.loads(data[0])
    if (not isinstance(row, dict) or row.get("source") != "native" or not row.get("native_request")
            or row.get("native_returned") is True or row.get("native_journal_binding") != state.get("binding")
            or before.get("last") not in (row.get("native_request"), row.get("native_recovery_key"))):
        return
    if state.get("phase") == "recovery":
        row["native_recovery"] = True
    elif before.get("changes") and not state.get("changes") and state.get("pending") == state.get("count") == 0:
        if before.get("pending") == -1 or before.get("count", 0) > 0 or before.get("phase") == "recovery":
            row["native_returned"] = True
            row["native_returned_ts"] = now
            row["native_recovery"] = False
        else:
            # The pre-send fence can void a claim; never synthesize readback.
            row["native_recovery"] = True
    elif (before.get("pending") == 1 and state.get("pending") == 0 and state.get("count") == 1
          and len(state.get("changes", ())) == 1 and state.get("held_since", 0) > 0):
        row["native_applied"] = True
    if state.get("last") != before.get("last") and state.get("changes"):
        row["native_recovery_key"] = state.get("last")
    db.execute("UPDATE model_state SET value_json=?,updated_ts=? WHERE key=?", (encode(row), now, KEY))


def persisted(journal: Any) -> dict[str, Any] | None:
    """Read the committed native queue state without a shared Recorder snapshot."""
    from contextlib import closing

    from .native_fleet import PREFIX as FLEET_PREFIX
    from .native_profiles import HOT

    with closing(sqlite3.connect(journal.path.as_uri()+"?mode=ro", uri=True, timeout=5)) as db:
        data = db.execute("SELECT value_json FROM model_state WHERE key=?", (KEY,)).fetchone()
        receipt = db.execute("SELECT value_json FROM model_state WHERE key=?", (FLEET_PREFIX+HOT,)).fetchone()
    if data:
        row = json.loads(data[0])
        if isinstance(row, dict) and row.get("source") == "native":
            # A missing or mismatched journal is uncertainty, not permission to replay.
            if row.get("native_request"):
                outcome = reconcile(row, receipt[0] if receipt else None)
                if outcome == "recovery":
                    row["native_recovery"] = True
                elif outcome == "application_confirmed":
                    row["native_applied"] = True
                elif outcome == "return_confirmed":
                    row["native_returned"] = True
                    row["native_recovery"] = False
            return row
    return None
