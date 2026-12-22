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
from .native_profiles import ORDER, priority
from .native_provider import Blocked, require, resolve

KEY = "native.main.trim.observation.1"


def observe(journal: Journal, binding: str, now: float, stamp: float, error: float,
            band: float, valid: bool, key: str = KEY, progress: dict[str, Any] | None = None) -> tuple[int, bool]:
    """Score only a subsequent independent room sample, never the prediction itself."""
    with closing(sqlite3.connect(journal.path.as_uri()+"?mode=rw", uri=True, timeout=1)) as db, db:
        def observation() -> tuple[dict[str, Any], bool]:
            row = db.execute("SELECT value_json FROM model_state WHERE key=?", (key,)).fetchone()
            data: dict[str, Any] = {}
            if row:
                checksum, raw = json.loads(row[0])
                require(checksum == digest(raw), "history_invalid")
                data = json.loads(raw)
            if data.get("scope") != binding or not 0 <= now-data["last"] <= 86400:
                reset = ("scope" if data.get("scope") != binding else "gap") if data else None
                data = dict(scope=binding, since=now, last=0, scored=False, reset=reset)
            accepted = valid and type(stamp) in (float, int) and 0 <= now-stamp <= 120 and stamp > data["last"]
            return data, accepted

        data, accepted = observation()
        if accepted:
            # A different sample may have committed while acquiring the lock.
            db.execute("BEGIN IMMEDIATE")
            data, accepted = observation()
        if accepted:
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
        days = max(0, int((data["last"]-data["since"])//86400))
        if progress is not None:
            # Consecutive scans of one recent observation do not mean learning paused.
            collecting = valid and now - data["last"] <= 120
            progress.update(since=data["since"] if data["last"] else None, last=data["last"] or None,
                            reset=data.get("reset"), scored=data["scored"], collecting=collecting)
        return days, data["scored"]


def route(runtime: Any, cycle: Any, *, pinned: tuple[str, str] | tuple[str, str, str] | None = None,
          minimum: int = 20, order: str = str(ORDER.default)) -> tuple[str, str, str]:
    """Choose a reviewed alternate only when commissioning a new, idle trim route."""
    from .native_pairing import reviewed_alternate, reviewed_p1p2
    from .native_p1p2 import diagnostic

    def bound_route(backend: str, target: str, *, native: bool = True) -> tuple[str, str, str]:
        sensor = feedback(runtime, backend, target, native=native)
        bound = resolve(runtime, backend, target, sensor, cycle, native=native)
        return backend, target, digest(repr(bound))

    if pinned:
        kept_backend, kept_target = pinned[0], pinned[1]
        fingerprint = pinned[2] if len(pinned) == 3 else ""
        # A route chosen as installation-scoped (native=False) must be
        # re-resolved the same way, or a review that became fresh in the
        # meantime yields another fingerprint (#1464). Try the reviewed
        # resolution first, then the installation-scoped one, and keep the
        # one that reproduces the recorded fingerprint.
        first: tuple[str, str, str] | None = None
        failure: Blocked | None = None
        for native in (True, False):
            try:
                found = bound_route(kept_backend, kept_target, native=native)
            except Blocked as error:
                failure = failure or error
                continue
            if not fingerprint or found[2] == fingerprint:
                return found
            first = first or found
        if first is not None:
            return first  # the caller reports binding_changed
        assert failure
        raise failure
    ranking = priority({"backend_order": order})
    choices = []
    pair = reviewed_p1p2(runtime.hass, runtime.entry)
    if pair is not None:
        if not diagnostic(runtime.hass, pair)["blockers"]:
            budget = runtime.hass.states.get(pair.budget)
            if budget and float(budget.state) >= minimum + 2:
                choices.append(bound_route("p1p2", pair.target))
    else:
        # An already installation-scoped P1/P2 route stays preferred when it is usable.
        from .native_routes import Route as LiveRoute, fresh, observe as live_observe

        direct = (cycle.attributes["controls"].get("p1p2") or {}).get("lwt_offset")
        if direct:
            try:
                sensor = feedback(runtime, "p1p2", direct)
                bound = resolve(runtime, "p1p2", direct, sensor, cycle)
                assert bound.budget
                now = time.time()
                live_observe(runtime.hass, LiveRoute("p1p2", "offset", (direct,), (sensor,), bound.budget.entity, ""), now)
                budget_value = float(fresh(runtime.hass, bound.budget.entity, now).state)
                require(budget_value.is_integer() and minimum + 2 <= budget_value <= 100, "write_budget")
                choices.append(("p1p2", direct, digest(repr(bound))))
            except (ValueError, KeyError, TypeError, OverflowError):
                pass
    # An absolute ESP RAM target is not a weather-dependent deviation.
    # Without a separately verified release to the *current* device curve,
    # restoring the captured absolute target could hold an obsolete setpoint.
    # A reviewed RAM-only mapping alone cannot establish that equivalence.
    # Existing installation-scoped absolute routes and pinned recoveries are
    # resolved by their own paths, not promoted as offset fallbacks here.
    try:
        choice = reviewed_alternate(runtime.hass, runtime.entry, "onecta", "heating_offset")
        if choice:
            choices.append(bound_route("onecta", choice["target"]))
    except Blocked:
        pass
    controls = cycle.attributes["controls"]
    # A temporary absolute setpoint is equivalent only in fixed water mode.
    if (controls.get("unit_control") or {}).get("setpoint_mode") == "fixed":
        try:
            ram = reviewed_alternate(runtime.hass, runtime.entry, "espaltherma_v2", "heating_target")
            if ram:
                choices.append(bound_route("espaltherma_v2", ram["target"]))
        except Blocked:
            pass
    for backend in ("onecta", "espaltherma_v2"):
        key = "lwt_target" if backend == "espaltherma_v2" else "lwt_offset"
        target = (controls.get(backend) or {}).get(key)
        if target:
            try:
                choices.append(bound_route(backend, target, native=False))
            except Blocked:
                continue
    if choices:
        return min(choices, key=lambda route: ranking.index(route[0]))
    if pair is not None:
        # Preserve its original diagnostic when there is no verified alternative.
        return bound_route("p1p2", pair.target)
    raise Blocked("missing_or_ambiguous_feedback")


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
    require(route(runtime, cycle, pinned=(data["inputs"]["backend"], data["target"], data["route"]))
            == (data["inputs"]["backend"], data["target"], data["route"]),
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
    prefs = profile["values"].copy()
    order = prefs.pop("backend_order", ORDER.default)
    pinned: tuple[str, str, str] | None = None
    if row and row.native and (row.autonomy or row.command or runtime.provider or runtime.transfer
                               or FEATURE in runtime.live.field.pins or FEATURE in runtime.live.field.sources):
        prior = json.loads(row.original)
        pinned = prior["inputs"]["backend"], prior["target"], prior.get("route", "")
    backend, target, fingerprint = route(runtime, cycle, pinned=pinned, minimum=int(prefs.get("min_write_budget", 20)), order=order)
    absolute = backend == "espaltherma_v2"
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
    progress: dict[str, Any] = {}
    days, scored = await runtime.hass.async_add_executor_job(
        observe, runtime.journal, digest(anchor), time.time(), tracker.coordinator.data.last_sample_ts,
        prefs["target_temp"]-room if valid else 0, prefs["deadband"], valid, KEY, progress)
    controls = cycle.attributes["controls"]
    controls = {**controls, backend: {"lwt_target" if absolute else "lwt_offset": target}}
    check = readiness(runtime.hass, tracker.coordinator, controls)[FEATURE]
    runtime.native_gate = dict(act_allowed(check, bool(check.get("backtest")), days, scored), gated=True)
    from .engine.heat_loss import MIN_DAYS
    from .engine.readiness import MIN_HISTORY_DAYS

    model = getattr(tracker.coordinator, "_heat_loss", None) or {}
    history = getattr(tracker.coordinator, "backtest", None) or {}
    progress.update(history=history.get("history_days"), history_need=MIN_HISTORY_DAYS,
                    heating=model.get("valid_days"), heating_need=MIN_DAYS, model=bool(model.get("published")),
                    backtest=bool(check.get("backtest")))
    status["native_trim"] = dict(runtime.native_gate, progress=progress)
    if profile["mode"] in ("ask", "act"):
        runtime.anchor = anchor
        if not row or (not row.autonomy and not row.command and row.original != anchor):
            row = await runtime.journal.advance(row or Record(runtime.entry.entry_id, anchor),
                                                 "shadow", original=anchor, route="", mode="off")
    return row
