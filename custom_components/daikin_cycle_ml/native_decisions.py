"""One read-only decision per installation. No service access or execution grants."""
from __future__ import annotations

from dataclasses import replace
from math import isfinite
from typing import Any

from .engine.native_advice_words import advised
from .engine.native_feature_inventory import FeatureCopy
from .engine.native_heat_plan import Frame, _fresh, curve_difference, room_target, stop_review
from .engine.native_trim_advice import room_target as trim_target
from .engine.room_night import lowered
from .engine.trim_advice_cooldown import Advice, wait_until
from .native_profiles import CURVE, GUARD, HOT, MILD, PRICE, ROOM, SCHEDULE, SUN, TRIM
from .native_quiet import quiet_start


def finite(*values: Any) -> bool:
    try:
        return all(type(x) in (float, int) and isfinite(x) for x in values)
    except OverflowError:
        return False


def degraded_signal(day: dict[str, Any], name: str) -> bool:
    """A degraded PV or price forecast cannot justify a discretionary start."""
    freshness = day.get("input_freshness") or {}
    signal = freshness.get("price" if name == PRICE else "pv") or {}
    return bool(signal.get("status") in ("cached", "partial", "unavailable")
                and not (name == PRICE and day.get("price_kind") == "fixed"))


def rolling_priority(day: dict[str, Any], now: float, end: float, name: str) -> str:
    """Only veto optional heating overlapping an existing higher-priority reservation."""
    roll = day.get("rolling") or {}
    if not finite(roll.get("start"), end) or not 0 <= now-roll["start"] <= 1800 or end <= now:
        return ""
    if any(start < end and start+3600 > now for start in roll.get("tank_reservations", ())):
        return "hot_water_priority"
    if name == PRICE and any(a["kind"] == "solar_boost" and a["start"] < end and a["end"] > now
                             for a in roll.get("actions", ())):
        return "solar_priority"
    return ""


def fits_limit(day: dict[str, Any], solar_plan: dict[str, Any] | None, *, measured: bool = False) -> bool:
    """The planner's heat-pump power on top of the busiest usual hour of the house stays within the user's limit.

    ``measured``: an unknown use of the house does not fit (#1843)."""
    from .plan_builder import BASE_LOAD_KW, DEFAULT_HP_KW

    cap = (day.get("house") or {}).get("cap")
    if not cap:
        return True
    limit = cap.get("limit_kw") if isinstance(cap, dict) else None
    if limit is None or not finite(limit) or limit < 0:
        return False
    usual = [kw for hours in ((solar_plan or {}).get("base_load") or {}).values() for kw in hours if kw is not None]
    if (measured and not usual) or any(not finite(kw) or kw < 0 for kw in usual):
        return False
    return bool(DEFAULT_HP_KW + max([BASE_LOAD_KW, *usual]) <= limit)


def defrost_delay(day: dict[str, Any], now: float) -> bool:
    return any(_delayed(plan, now) for plan in (day, day.get("rolling") or {}))


def _delayed(day: dict[str, Any], now: float) -> bool:
    """A shift may veto an optional boost. It cannot grant equipment authority."""
    shift = day.get("defrost_shift") or {}
    return bool(shift and finite(day.get("now"), shift.get("modeled_input_reduction_kwh"))
                and 0 <= now-day["now"] <= 1800 and shift["modeled_input_reduction_kwh"] > 0
                and any(finite(t) and t <= now < t+3600 for t in shift.get("reduced_hours", ())))


def forecast(day: dict[str, Any], now: float, prefs: dict[str, Any], at: float | None = None) -> dict[str, Any] | None:
    """Use only the planner's bounded heat-arrival comparison against a feasible reference.

    ``at``: the moment to look at, when that is not now. ``agreed``: until when it keeps heating, or not (#1847)."""
    at = now if at is None else at
    model = day.get("delayed_heat_advice") or {}
    weather = (day.get("input_freshness") or {}).get("weather") or {}
    if (model.get("model") != "measured_heat_arrival" or model.get("reference_feasible") is not True
            or not finite(day.get("now"), model.get("modeled_saving")) or model["modeled_saving"] < 0
            or not 0 <= now - day["now"] <= 1800 or weather.get("status") in ("cached", "partial", "unavailable")):
        return None
    series = [model.get(k) or [] for k in ("starts", "ends", "room_low_c", "room_high_c", "heat_kw")]
    if not series[0] or len({len(a) for a in series}) != 1:
        return None
    prior = None
    active = None
    for start, end, lo, hi, heat in zip(*series, strict=True):
        if (not finite(start, end, lo, hi, heat) or not start < end <= start + 3600 or heat < 0
                or (prior is not None and prior != start) or not prefs["min_room_c"] <= lo <= hi <= prefs["max_room_c"]):
            return None
        if start <= at < end:
            active = {"through": end, "agreed": end, "low_c": lo, "high_c": hi, "heat_kw": heat}
        elif active and active["agreed"] == start and (heat > 0) == (active["heat_kw"] > 0):
            active["agreed"] = end
        prior = end
    return active


def water_frame(frame: Frame, auto: dict[str, Any], held: bool) -> Frame:
    """Hot water needs fresh readings, no defrost and no manual change. It does not need a heating run (#1586)."""
    busy = held or auto.get("defrost") is not False or frame.running is None
    return frame if frame.protections_clear or busy else replace(
        frame, protections_clear=True, elapsed_minutes=frame.elapsed_minutes or 0)


def review(frame: Frame, now: float, items: tuple[FeatureCopy, ...], blocked: frozenset[str],
           advice: dict[str, Any], auto: dict[str, Any], day: dict[str, Any], water: dict[str, Any],
           hybrid: dict[str, Any], curve: tuple[float, ...], joint_reason: str, held: bool = False, *,
           trim_scope: str | None = None, previous_trim: Advice | None = None) -> dict[str, Any]:
    """Explain suppression and resolve overlapping proposals before publishing any preference."""
    choices = {i.feature: i for i in items}
    decisions = dict.fromkeys(choices, "no_opportunity")
    out: dict[str, Any] = {"decisions": decisions, "priority": "keep_native"}
    if not _fresh(frame, now):
        settling = auto.get("heating") is True and not held and _fresh(replace(frame, protections_clear=True), now)
        cause = "defrost" if frame.defrost else "learning" if frame.learning else (
            "run_settling" if settling else "protected_or_stale")
        out["decisions"] = dict.fromkeys(choices, cause)
        if GUARD in choices and frame.learning and _fresh(replace(frame, learning=False), now):
            out["decisions"][GUARD] = "pause_dependents"
        tank = water_frame(frame, auto, held)
        if HOT in choices and tank is not frame and _fresh(tank, now):
            only = review(tank, now, (choices[HOT],), blocked, advice, auto, day, water, hybrid, curve, joint_reason)
            out["decisions"][HOT] = only["decisions"][HOT]
            out["priority"] = only["priority"]
        return out
    if blocked.intersection(i.instance for i in items):
        out["decisions"] = dict.fromkeys(choices, "existing_owner")
        return out
    if GUARD in choices:
        decisions[GUARD] = "learning_clear"
    if CURVE in choices:
        differences = curve_difference(choices[CURVE], frame, now, measured=curve, verified=bool(curve))
        if differences is None:
            decisions[CURVE] = "curve_unverified"
        else:
            decisions[CURVE] = "different" if differences else "matches"
            out["curve_differences"] = list(differences)
    if hybrid.get("cheaper") in ("heat_pump", "boiler") and hybrid.get("eta_source") == "measured":
        out["lower_cost_source"] = hybrid["cheaper"]
    if day.get("defrost_outlook"):
        out["defrost_outlook"] = day["defrost_outlook"]
    candidates: list[str] = []
    if HOT in choices:
        hot = dict(choices[HOT].inputs)
        move = hot["strategy"] == "move"
        signal = auto.get("dhw_move" if move else "dhw_boost") or {}
        if move and signal.get("want") == "restore":
            decisions[HOT] = "restore_with_original_owner"
            out["priority"] = HOT
            return out
        # #1610: a low tank has no draw profile to wait for. That is the reason, not missing data.
        short = joint_reason == "draw_profile_unverified" and water.get("status") == "low"
        if (joint_reason != "joint_model_unverified" and not short) or hot["peak_limit_kw"]:
            decisions[HOT] = "tank_or_schedule_guard"
        elif water.get("status") == "low" and (water.get("next") or {}).get("reason") == "after_use":
            decisions[HOT] = "wait_for_use"
        elif water.get("status") == "low" and move and signal.get("want") == "move" and (
                signal.get("plan") or {}).get("quiet") is True:
            decisions[HOT] = "review_schedule_move"      # #1612
            candidates.append(HOT)
        elif water.get("status") == "low":
            decisions[HOT] = "preserve_reserve"
            out["priority"] = HOT
            return out
        elif water.get("status") == "enough":
            if hot.get("learned_timing"):
                later = (water.get("learned_window") or {}).get("later_block")
                decisions[HOT] = "review_schedule_move" if later else "keep_schedule"
                if later:
                    candidates.append(HOT)
            elif hot.get("learned_water"):
                learned = water.get("learned_window") or {}
                if (not learned.get("hold_only") and finite(learned.get("as_of"), learned.get("start_ts"), learned.get("end_ts"))
                        and 0 <= now - learned["as_of"] <= 120 and learned["start_ts"] <= now < learned["end_ts"]):
                    decisions[HOT] = "review_boost"
                    candidates.append(HOT)
                else:
                    decisions[HOT] = "keep_schedule"
            elif move and signal.get("want") == "move":
                decisions[HOT] = "review_schedule_move"
                candidates.append(HOT)
            elif not move and signal.get("want") is True and finite(signal.get("target_c"), water.get("tank_c")) and (
                    0 < signal["target_c"] - water["tank_c"] <= hot["boost_k"]):
                decisions[HOT] = "review_boost"
                candidates.append(HOT)
            else:
                decisions[HOT] = "keep_schedule"
    for name in (ROOM, MILD, SCHEDULE):
        if name in choices:
            prefs = dict(choices[name].inputs)
            decisions[name] = ("settings_unresolved" if prefs["house_settings"] or prefs.get("setpoint_entity")
                               or prefs.get("forecast_hold") else advice["room"])
            if name in (MILD, SCHEDULE) and "quiet_hours" in prefs:
                decisions[name] = "quiet_window" if quiet_start(prefs, frame, now) else "keep_native"
            if decisions[name] in ("consider_start", "consider_stop", "turnover_risk", "quiet_window"):
                candidates.append(name)
            elif decisions[name] != "keep_native":
                return out
    if TRIM in choices:
        trim = dict(choices[TRIM].inputs)
        target: Any = trim_target(trim, auto)
        if finite(target) and ROOM in choices:
            target = lowered(dict(choices[ROOM].inputs), target, frame.minute, frame.outdoor_c, was=frame.night_cold,
                             lead=frame.night_lead, active=frame.night_active)  # one house, one target (#1642)
        if trim["house_settings"] or trim["follow_advice"] or not finite(target) or not 15 <= target <= 26:
            decisions[TRIM] = "settings_unresolved"
        else:
            error = round(target - frame.room_c, 2)
            out["trim"] = {"target_c": target, "band_k": trim["deadband"], "step_k": 1 if error > 0 else -1,
                           "min_lwt_c": trim["min_lwt"], "max_lwt_c": trim["max_lwt"]}
            decisions[TRIM] = "inside_deadband"
            if abs(error) > trim["deadband"]:
                direction = "room_cold" if error > 0 else "room_warm"
                until = (wait_until(previous_trim, trim_scope, target, direction,
                                    trim["cooldown_hours"], now, frame.observed)
                         if advised(direction, out["trim"], auto) == direction else None)
                if until is None:
                    decisions[TRIM] = direction
                    candidates.append(TRIM)
                else:
                    decisions[TRIM] = "trim_reverse_wait"
                    # Nothing new is proposed during the response window.
                    out["trim"].pop("step_k")
                    out["trim"]["reverse_until"] = until
    for name in (SUN, PRICE):
        if name not in choices:
            continue
        prefs = dict(choices[name].inputs)
        if name == PRICE:
            interval = forecast(day, now, prefs)
            if interval:
                out["forecast"] = interval
            if day.get("delayed_heat_advice") and not interval:
                decisions[name] = "forecast_outside_limits"
                continue
        if name in advice:
            if defrost_delay(day, now) and (name == SUN or (auto.get("price_shift") or {}).get("want") == "preheat"):
                decisions[name] = "defrost_rescheduled"
                continue
            signal = auto.get("solar_boost" if name == SUN else "price_shift") or {}
            window = signal.get("boost" if name == SUN else "window") or {}
            end = window.get("end", now + 1)
            if degraded_signal(day, name) or not finite(end) or (
                    name == PRICE and out.get("forecast") and end > out["forecast"]["agreed"]):
                decisions[name] = "unverified_prediction"
                continue
            reservation = rolling_priority(day, now, end, name)
            if reservation:
                decisions[name] = reservation
                continue
            decisions[name] = "review_solar" if name == SUN else "review_price_window"
            candidates.append(name)
    if candidates:
        winner = candidates[0]
        out["priority"] = winner
        for other in candidates[1:]:
            decisions[other] = "deferred_for_" + winner
        if winner in (SUN, PRICE):
            out["comparison"] = advice[winner]
    return out


def match_interval(prior: dict[str, Any], scope: str, now: float, observed: float, room: float,
                   interval: dict[str, Any] | None, clear: bool) -> dict[str, Any]:
    """Freeze the first prediction per interval. Later revisions cannot change a score."""
    record: dict[str, Any] = dict(prior) if prior.get("scope") == scope else {"scope": scope, "matched": 0, "missed": 0,
                                                             "inside": 0, "absolute_error": 0.0}
    pending = record.get("pending")
    valid = clear and finite(now, observed, room) and 0 <= now - observed <= 120 and 5 <= room <= 40
    if pending:
        end = pending["through"]
        if not valid or now > end + 120 or now < pending["issued"]:
            record["missed"] += 1
            del record["pending"]
        elif observed >= end:
            low, high = pending["low_c"], pending["high_c"]
            record["matched"] += 1
            record["inside"] += int(low <= room <= high)
            record["absolute_error"] += abs(room - (low + high) / 2)
            del record["pending"]
    if (valid and interval and "pending" not in record and now + 300 <= interval["through"]
            and record.get("last_end", 0) < interval["through"]):
        record.update(pending={**interval, "issued": now}, last_end=interval["through"])
    return record


def idle_room(frame: Frame, now: float, items: tuple[FeatureCopy, ...], auto: dict[str, Any],
              snap: Any, held: bool) -> str | None:
    """Only room demand can be compared during a confirmed heating pause."""
    from .engine.native_heat_plan import room_advice

    last = getattr(snap, "last_record", None) or {}
    end: Any = last.get("end_ts")
    if (frame.running is not False or held or getattr(snap, "state", None) != "idle"
            or last.get("mode") != "heating" or auto.get("mode") not in ("heating", "idle")
            or getattr(snap, "boiler_active", None) is True or getattr(snap, "retained_individual", False)
            or (auto.get("heating_schedule") or {}).get("block", "comfort") != "comfort"
            or not finite(end, snap.last_sample_ts, snap.last_success_ts)
            or not 0 < end <= snap.last_sample_ts <= now or not 0 <= now - snap.last_success_ts <= 120):
        return None
    rested = replace(frame, protections_clear=True, elapsed_minutes=(snap.last_sample_ts - end) / 60)
    if not _fresh(rested, now):
        return None
    return room_advice(rested, items, now)


def room_stop(frame: Frame, items: tuple[FeatureCopy, ...], auto: dict[str, Any]) -> dict[str, Any] | None:
    """What Room start/stop learned about this home, and why it leaves a warm room heated for now (#1606)."""
    room = next((dict(i.inputs) for i in items if i.feature == ROOM and i.enabled), None)
    found = stop_review(frame, room) if room else None
    if found and not (frame.running is True and auto.get("mode") == "heating"):
        found["wait"] = None            # nothing to stop now
    if room and found and frame.planned:
        # #1893, #1912: the card says that a plan sets the time
        found.update(planned=frame.planned, target_c=room_target(frame, room))
    return found
