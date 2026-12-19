"""Owner and readiness evidence for native main-zone comfort adjustment."""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing
from typing import Any

from .backtest_runner import readiness
from .blueprint_support import installation_source_identity
from .const import DOMAIN
from .engine.readiness import act_allowed
from .native_background import feedback
from .native_coordination import trim_available
from .native_execution import FEATURE
from .native_journal import Journal, Record, digest, encode
from .native_provider import Blocked, require, resolve

KEY = "native.main.trim.observation.1"


def observe(journal: Journal, binding: str, now: float, stamp: float, error: float,
            band: float, valid: bool, key: str = KEY) -> tuple[int, bool]:
    """Score only a subsequent independent room sample, never the prediction itself."""
    with closing(sqlite3.connect(journal.path.as_uri()+"?mode=rw", uri=True, timeout=1)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT value_json FROM model_state WHERE key=?", (key,)).fetchone()
        data: dict[str, Any] = {}
        if row:
            checksum, raw = json.loads(row[0])
            require(checksum == digest(raw), "history_invalid")
            data = json.loads(raw)
        if data.get("scope") != binding or not 0 <= now-data["last"] <= 86400:
            data = dict(scope=binding, since=now, last=0, scored=False)
        if valid and type(stamp) in (float, int) and 0 <= now-stamp <= 120 and stamp > data["last"]:
            pending = data.get("pending")
            if pending and stamp-pending[0] >= 1800:
                if stamp-pending[0] <= 3600 and error*pending[1] > 0 and abs(error) > band:
                    data["scored"] = True
                del data["pending"]
            if abs(error) > band:
                data.setdefault("pending", [stamp, error])
            data["last"] = stamp
            raw = encode(data)
            db.execute("INSERT OR REPLACE INTO model_state(key,value_json,updated_ts) VALUES(?,?,?)",
                       (key, encode([digest(raw), raw]), now))
        return max(0, int((data["last"]-data["since"])//86400)), data["scored"]


def route(runtime: Any, cycle: Any) -> tuple[str, str, str]:
    """Resolve telemetry, registry device, main channel, limits and independent sensor."""
    candidates = []
    for backend in ("p1p2", "espaltherma_v2", "onecta"):
        key = "lwt_target" if backend == "espaltherma_v2" else "lwt_offset"
        target = (cycle.attributes["controls"].get(backend) or {}).get(key)
        if target:
            try:
                sensor = feedback(runtime, backend, target)
                bound = resolve(runtime, backend, target, sensor, cycle)
                candidates.append((backend, target, digest(repr(bound))))
            except Blocked:
                continue
    require(len(candidates) == 1, "missing_or_ambiguous_feedback")
    return candidates[0]


def exclusive(runtime: Any, cycle: Any, data: dict[str, Any], sensor: str = "") -> None:
    from .control import discover_instances
    entry = runtime.entry.entry_id
    device = installation_source_identity(runtime.hass, runtime.entry)
    require(device and not any(other.entry_id != entry and
            (installation_source_identity(runtime.hass, other) or (None,))[0] == device[0]
            for other in runtime.hass.config_entries.async_entries(DOMAIN)), "shared_installation")
    require(runtime.current() and runtime.anchor == encode(data) and not runtime.function_ports
            and trim_available(runtime, cycle, data, sensor) and not runtime.tracker.state.get("held")
            and not any(i["enabled"] and (entry in (i["source_entry_id"], i["entry_id"])
                        or data["target"] in i["targets"]) for i in discover_instances(runtime.hass).values()),
            "competing_or_unknown_owner")
    require(route(runtime, cycle) == (data["inputs"]["backend"], data["target"], data["route"]),
            "binding_changed")


def retired(row: Record, profile: dict[str, Any]) -> bool:
    """An idle native slot whose profile no longer stages Act."""
    wanted = profile["source"] == "native" and profile["effective"] == "advise" and profile["mode"] in ("ask", "act")
    return (row.native and not wanted and not row.autonomy and not row.command
            and row.phase in ("shadow", "restored"))


async def prepare(runtime: Any, cycle: Any, profile: dict[str, Any], row: Record | None,
                  status: dict[str, Any]) -> Record | None:
    """Ask and Act stage a review. Each requires explicit, mode-specific consent."""
    runtime.anchor = ""
    runtime.native_gate = {}
    if profile["source"] != "native" or profile["effective"] != "advise":
        return row
    backend, target, fingerprint = route(runtime, cycle)
    absolute = backend == "espaltherma_v2"
    prefs = profile["values"]
    inputs = dict(prefs, backend=backend, run_mode=profile["mode"], dcm_sensor=cycle.entity_id,
                  esp_working_memory=absolute)
    inputs["esp_target_entity" if absolute else "offset_entity"] = target
    anchor = encode(dict(anchor="native_trim_v1", entity="native.main_trim", zone="main",
                         route=fingerprint, scope=profile["scope"], target=target, inputs=inputs))
    tracker = runtime.tracker
    auto = cycle.attributes["automation"]
    room = auto.get("room_c")
    valid = (type(room) in (float, int) and 5 <= room <= 40 and auto.get("safe_to_adjust") is True
             and auto.get("heating") is True and auto.get("defrost") is False
             and auto.get("curve_learning") is False and not tracker.state.get("held")
             and not any(time.time()-c["ts"] <= 1800 for c in tracker.state["changes"]))
    days, scored = await runtime.hass.async_add_executor_job(
        observe, runtime.journal, digest(anchor), time.time(), tracker.coordinator.data.last_sample_ts,
        prefs["target_temp"]-room if valid else 0, prefs["deadband"], valid)
    check = readiness(runtime.hass, tracker.coordinator, cycle.attributes["controls"])[FEATURE]
    runtime.native_gate = dict(act_allowed(check, bool(check.get("backtest")), days, scored), gated=True)
    status["native_trim"] = runtime.native_gate
    if profile["mode"] in ("ask", "act"):
        runtime.anchor = anchor
        if not row or (not row.autonomy and not row.command and row.original != anchor):
            row = await runtime.journal.advance(row or Record(runtime.entry.entry_id, anchor),
                                                 "shadow", original=anchor, route="", mode="off")
    return row
