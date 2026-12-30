"""NC3/NC4 read-only comparisons. No services, authority or command translation."""

from __future__ import annotations

from dataclasses import dataclass, replace
from math import isfinite
from typing import Any

from . import blueprint_heat_shadow as shadow
from . import hybrid_cost, room_day, room_night, room_pause, solar_boost
from . import joint_heat_advice as joint
from .delayed_house_plan import Bounds, Physics
from .native_feature_inventory import FeatureCopy


@dataclass(frozen=True, slots=True)
class Frame:
    entry: str
    zone: str
    revision: int
    forecast: int
    observed: float
    room_c: float
    outdoor_c: float
    running: bool
    elapsed_minutes: float
    defrost: bool
    learning: bool
    manual: bool
    protections_clear: bool
    target_c: float | None = None
    learned: room_pause.Learned = room_pause.Learned()
    minute: int | None = None        # of the local day, for a night target (#1642)
    paused: bool = False             # the unit stopped its compressor in a heating run (#1644)
    planned: str | None = None       # EMHASS, or DCM itself (#1912), plans "heat" or "rest" for the rooms now (#1893)
    night_cold: bool = False         # same night/profile cold latch as the live signal
    night_lead: int = 0              # minutes the night ends earlier, to be warm in time (#1923)
    night_active: bool | None = None  # live absolute-window result; None preserves historical replay


@dataclass(frozen=True, slots=True)
class Schedule:
    frame: Frame
    advice: joint.Advice
    spare_kwh: float
    solar_max_k: float
    tank: joint.Tank
    windows: tuple[joint.Window, ...]
    planned_at: float


def _fresh(frame: Frame, now: float) -> bool:
    return (bool(frame.entry and frame.zone) and type(frame.revision) is int and frame.revision > 0
            and type(frame.forecast) is int and frame.forecast > 0
            and all(type(x) in (int, float) and isfinite(x) for x in (
                now, frame.observed, frame.room_c, frame.outdoor_c, frame.elapsed_minutes))
            and 0 <= now - frame.observed <= 120 and frame.elapsed_minutes >= 0
            and 5 <= frame.room_c <= 40 and -50 <= frame.outdoor_c <= 60
            and type(frame.running) is bool and frame.defrost is False and frame.learning is False
            and frame.manual is False and frame.protections_clear is True)


def _selected(frame: Frame, copies: tuple[FeatureCopy, ...], now: float) -> dict[str, dict[str, Any]]:
    """Only for offline replay of already associated inputs within a single zone."""
    if not _fresh(frame, now):
        return {}
    selected = {}
    seen: set[str] = set()
    for item in copies:
        if item.entry != frame.entry or item.zone != frame.zone or item.instance in seen:
            return {}
        seen.add(item.instance)
        if item.enabled:
            if item.feature in selected:
                return {}
            selected[item.feature] = dict(item.inputs)
    return selected


def _number(value: Any) -> bool:
    return type(value) in (int, float) and isfinite(value)


def room_target(frame: Frame, room: dict[str, Any]) -> float | None:
    """The fixed value, or the room setpoint configured in DCM when the profile follows it (#1535).

    At night the night target counts, when it is lower (#1642) and not below the turnover limit (#1906)."""
    if not room.get("follow_room_setpoint"):
        return room_night.lowered(room, float(room["setpoint"]), frame.minute, frame.outdoor_c, was=frame.night_cold, lead=frame.night_lead, active=frame.night_active)
    value = frame.target_c
    if room_day.at(room, frame.minute) is not None:
        value = 0.0                     # the targets of the day count instead (#1912)
    elif value is None or not _number(value) or not 10 <= value <= 30:
        return None
    return room_night.lowered(room, float(value), frame.minute, frame.outdoor_c, was=frame.night_cold, lead=frame.night_lead, active=frame.night_active)


def _stop_k(frame: Frame, room: dict[str, Any]) -> float:
    """How far above the target heating may stop. A planned rest starts at the target itself (#1893)."""
    return 0.0 if frame.planned == "rest" else float(room["hysteresis"])


def _planned_heat(frame: Frame, target: float) -> bool:
    """The plan wants heat now and the room can use it: below the target, so a planned rest never follows at once."""
    return frame.planned == "heat" and frame.room_c < target


def room_release(frame: Frame, room: dict[str, Any], held_s: float) -> str:
    """Why a stop that DCM holds must end, "" to keep it (#1535).

    A stopped system cannot produce a new heating run, so this may not depend
    on the last run, on hot water or on heating being settled."""
    if _number(frame.outdoor_c) and frame.outdoor_c <= room["frost_guard"]:
        return "frost"
    if held_s < room["min_off_minutes"] * 60:
        return ""
    target = room_target(frame, room)
    if not _number(frame.room_c) or not _number(frame.outdoor_c) or target is None:
        return "sensor"
    cold = frame.room_c < target - room["hysteresis"]
    mild = not room["only_above_turnover"] or frame.outdoor_c > room["turnover_fallback"] - .5
    return "" if mild and not cold and not _planned_heat(frame, target) else "demand"


def stop_review(frame: Frame, room: dict[str, Any]) -> dict[str, Any] | None:
    """What a stop would give: long enough a rest, and long enough a run after it (#1606)."""
    target = room_target(frame, room)
    if target is None or not _number(frame.room_c):
        return None
    return room_pause.review(frame.learned, room_c=frame.room_c, target_c=target, hysteresis_k=room["hysteresis"],
                             rest_min=room["min_off_minutes"], run_min=room["min_on_minutes"],
                             stop_k=_stop_k(frame, room))


def room_advice(frame: Frame, copies: tuple[FeatureCopy, ...], now: float) -> str:
    """Fixed, manual thermostat and turnover paths. Never infer control of a cap."""
    features = _selected(frame, copies, now)
    room = features.get("room_temp_climate_start_stop")
    guard = features.get("mild_weather_turnover_guard")
    if room and guard:
        return "conflicting_controllers"
    if room and not (room["house_settings"] or room["setpoint_entity"] or room.get("setpoint_unit") not in ("auto", "celsius")):
        target, delta = room_target(frame, room), room["hysteresis"]
        if target is None:
            return "keep_native"
        outdoor, threshold = frame.outdoor_c, room["turnover_fallback"]
        gate = room["only_above_turnover"]
        if outdoor <= room["frost_guard"]:
            return "defer_to_frost_protection"
        if frame.running and frame.elapsed_minutes >= room["min_on_minutes"] and (
            frame.room_c > target + _stop_k(frame, room) and (not gate or outdoor > threshold)
        ):
            return "keep_native" if (stop_review(frame, room) or {}).get("wait") else "consider_stop"
        if not frame.running and frame.elapsed_minutes >= room["min_off_minutes"] and (
            frame.room_c < target - delta or (gate and outdoor <= threshold - .5) or _planned_heat(frame, target)
        ):
            return "consider_start"
    if (guard and not guard["house_settings"] and guard.get("forecast_hold") is False
            and frame.elapsed_minutes >= guard["min_hold_minutes"] and frame.running
            and frame.outdoor_c > guard["turnover_fallback"]
            and frame.room_c > guard["target_temp"] + guard["hysteresis"]):
        return "turnover_risk"
    return "keep_native"


def pause_stop(frame: Frame, room: dict[str, Any]) -> bool:
    """Heating is on, but the unit paused its own compressor: a warm room needs no next run (#1644).

    The minimum run does not count here: this cuts no run short. Nor does a short run after the rest:
    without a stop the unit starts its next short run even sooner (#1923)."""
    target = room_target(frame, room)
    if not frame.paused or target is None or frame.room_c <= target + _stop_k(frame, room):
        return False
    mild = not room["only_above_turnover"] or frame.outdoor_c > room["turnover_fallback"]
    return bool(mild and frame.outdoor_c > room["frost_guard"] and (stop_review(frame, room) or {}).get("wait") != "rest")


def source_advice(frame: Frame, now: float, *, electricity: float, gas: float, efficiency: float,
                  cop: float, verified: bool) -> str | None:
    """Like-for-like fuel costs only. Neither co-fire nor an unverified tariff qualifies."""
    if (verified is not True or not _fresh(frame, now)
            or not all(type(v) in (float, int) and isfinite(v) for v in (electricity, gas, efficiency, cop))
            or not 0 < efficiency <= 1):
        return None
    cheaper: str | None = hybrid_cost.compare(electricity, gas, efficiency, cop)["cheaper"]
    return cheaper


def coordinate(
    frame: Frame, copies: tuple[FeatureCopy, ...], *, now: float, tank: joint.Tank,
    windows: tuple[joint.Window, ...], options: tuple[joint.TankOption, ...],
    space: joint.Space | None, active_dhw: bool, rest_s: float, min_run_s: float,
    room_hold_until: float | None = None,
) -> Schedule | None:
    """Share one horizon and residual PV allocation. Preserve all native tank slots."""
    selected = _selected(frame, copies, now)
    hot = selected.get("smart_hot_water")
    heat = selected.get("cheap_hours_preheat")
    if not hot and not heat:
        return None
    if (room_advice(frame, copies, now) != "keep_native"
            or (hot and (hot["peak_limit_kw"] or hot["strategy"] != "move"))
            or (heat and heat["peak_limit_kw"])):
        return None
    if not heat or (space and (space.room_peak_c > heat["max_room_c"] or frame.room_c < heat["min_room_c"])):
        space = None
    if not hot:
        options = tuple(opt for opt in options if opt.native)
    advice = joint.plan(now=now, tank=tank, windows=windows, tank_options=options, space=space,
                        protections_clear=frame.protections_clear, active_dhw=active_dhw,
                        rest_s=rest_s, min_run_s=min_run_s, room_hold_until=room_hold_until)
    solar = selected.get("solar_boost")
    spare = 0.0
    if (advice.next is not None and solar and not solar["peak_limit_kw"]
            and solar["method"] not in ("offset", "room")):
        spare = next((w.spare_kwh or 0.0 for w in windows if w.start == advice.next.start), 0.0)
    return Schedule(frame, advice, spare, float(solar["dhw_up_k"]) if solar else 0.0, tank, windows, now)


def recheck(schedule: Schedule, live: Frame, now: float) -> joint.Action | None:
    """Never reuse a plan across a changed observation, owner, forecast or policy."""
    step = schedule.advice.next
    if (now < schedule.planned_at or live != schedule.frame or not _fresh(live, now) or step is None
            or not step.start <= now < step.end):
        return None
    return step


def surplus_available(
    schedule: Schedule, live: Frame, now: float, *, battery_ready: bool, peak_clear: bool,
    residual_kwh: float, boost: dict[str, Any],
) -> bool:
    """Annotate an already selected action. Never schedule a second use of its energy."""
    step = recheck(schedule, live, now)
    if (step is None or step.kind != "dhw" or schedule.spare_kwh < step.electrical_kwh or battery_ready is not True
            or peak_clear is not True or type(residual_kwh) not in (int, float)
            or not isfinite(residual_kwh) or residual_kwh < step.electrical_kwh
            or boost.get("start") != step.start or boost.get("end") != step.end
            or boost.get("boost_kwh") != step.electrical_kwh):
        return False
    for key in ("heat_kwh", "window_spare_kwh", "extra_k"):
        number = boost.get(key)
        if number is None or type(number) not in (int, float) or not isfinite(number) or number <= 0:
            return False
    return bool(boost.get("ok") is True and boost["extra_k"] <= schedule.solar_max_k
                and boost["heat_kwh"] == step.tank_added_kwh
                and boost["window_spare_kwh"] >= step.electrical_kwh
                and solar_boost.decide(boost, now=now, defrost=live.defrost)["want"])


def matched_replay(
    schedule: Schedule, *, actual_draws: tuple[tuple[float, float], ...],
    reference: tuple[joint.Action, ...], physics: Physics, initial: Bounds,
    weather: tuple[shadow.Window, ...],
) -> dict[str, joint.Estimate] | None:
    """Compare two synthetic trajectories on one clock through recovery.

    No savings estimate if either path misses reserve, temperature or terminal
    constraints. Use held-out draws only for scoring, never to select a plan.
    """
    now, windows = schedule.planned_at, schedule.windows
    if (not reference or not schedule.advice.ordered or not windows or len(weather) != len(windows)
            or windows[0].start != now or windows[-1].end != schedule.tank.through_ts
            or any(a.end != b.start for a, b in zip(windows, windows[1:]))):
        return None
    try:
        results = joint.replay(now=now, tank=schedule.tank, actual_draws=actual_draws, windows=windows,
                               advice=schedule.advice, native=reference)
    except ValueError:
        # Out-of-horizon draws and invalid baselines cannot support a comparison.
        return None
    tank = replace(schedule.tank, draws=actual_draws)
    ends: list[tuple[float, Bounds]] = []
    for name, actions in (("native", reference), ("joint", schedule.advice.ordered)):
        estimate = results[name]
        if estimate.cost is None or estimate.reserve_shortfall_kwh > joint.EPS:
            return None
        water = next((a for a in actions if a.kind in ("dhw", "native")), None)
        terminal = joint.reserve_outcome(tank, now, water)[1]
        dispatch = []
        for slot, interval in zip(windows, weather, strict=True):
            if (interval.duration_h <= 0 or interval.duration_h * 3600 != slot.end - slot.start or interval.cop is None
                    or interval.price != slot.import_rate):
                return None
            electricity = sum(a.electrical_kwh for a in actions
                              if a.start == slot.start and a.kind in ("space", "deferred_space"))
            dispatch.append(electricity * interval.cop / interval.duration_h)
        result = shadow._evaluate(physics, initial, weather, dispatch, price=True)
        if result is None or not result.safe:
            return None
        ends.append((terminal, result.end))
    (fuel_a, room_a), (fuel_b, room_b) = ends
    if (results["native"].starts != results["joint"].starts or abs(fuel_a - fuel_b) > .05 or any(
        abs(a.room_c - b.room_c) > .05 or abs(a.arriving_kw - b.arriving_kw) * physics.tau_h > .1
        for a, b in ((room_a.low, room_b.low), (room_a.high, room_b.high))
    )):
        return None
    return {"native": results["native"], "joint": results["joint"]}


def curve_difference(
    script: FeatureCopy, frame: Frame, now: float, *,
    measured: tuple[float, ...], verified: bool,
) -> tuple[str, ...] | None:
    """Compare four ordered P1/P2 main-zone fields in °C. Never infer write support."""
    if (verified is not True or not _fresh(frame, now) or script.entry != frame.entry
            or script.zone != frame.zone or script.feature != "p1p2_curve_sync"
            or not script.enabled or len(measured) != 4
            or any(type(v) not in (int, float) or not isfinite(v) for v in measured)):
        return None
    saved = dict(script.inputs)
    names = ("low_amb", "high_amb", "low_amb_lwt", "high_amb_lwt")
    if (measured[0] >= measured[1] or measured[2] < measured[3]
            or saved["low_amb_lwt"] < saved["high_amb_lwt"] or saved["force_unit_type"]):
        return None
    return tuple(name for name, actual in zip(names, measured, strict=True) if saved[name] != actual)


@dataclass(frozen=True, slots=True)
class Horizon:
    """One installation's forecast and constraints, all on the frame's clock."""

    frame: Frame
    copies: tuple[FeatureCopy, ...]
    windows: tuple[joint.Window, ...]
    tank: joint.Tank
    options: tuple[joint.TankOption, ...]
    space: joint.Space | None
    active_dhw: bool
    forecast_fresh: bool
    battery_ready: bool
    peak_clear: bool
    rest_s: float
    min_run_s: float
    room_hold_until: float | None = None
    blocked_starts: frozenset[float] = frozenset()
    blocked_instances: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class Review:
    source: Horizon
    reason: str
    schedule: Schedule | None = None

    def current(self, live: Horizon, now: float) -> joint.Action | None:
        """Any changed constraint, inventory or forecast requires a new review."""
        if live != self.source or self.schedule is None:
            return None
        return recheck(self.schedule, live.frame, now)


def review_horizon(data: Horizon, now: float) -> Review:
    """Advisory only. Never spend the same PV, compressor or hold twice."""
    live = data.frame
    chosen = _selected(live, data.copies, now)
    if not chosen or data.peak_clear is not True or data.active_dhw is not False:
        return Review(data, "protected_or_unverified")
    if any(item.enabled and item.instance in data.blocked_instances for item in data.copies):
        return Review(data, "existing_owner")
    if data.forecast_fresh is not True:
        return Review(data, "keep_native_forecast")
    windows = data.windows
    if (not windows or windows[0].start != now or windows[-1].end != data.tank.through_ts
            or any(a.end != b.start for a, b in zip(windows, windows[1:]))
            or not data.blocked_starts.issubset({w.start for w in windows})):
        return Review(data, "incomplete_horizon")
    if any(w.import_rate is None or w.export_rate is None for w in windows):
        return Review(data, "keep_native_tariff")
    if any(item.enabled and item.feature == "smart_hot_water" and item.version != "1.1.5"
           for item in data.copies):
        return Review(data, "archived_schedule")
    if room_advice(live, data.copies, now) != "keep_native":
        return Review(data, "room_priority")
    solar = chosen.get("solar_boost")
    use_pv = (solar is not None and data.battery_ready is True and not solar["peak_limit_kw"]
              and solar["method"] != "notify" and all(w.spare_kwh is not None for w in windows))
    if not use_pv:
        # Without credible residual energy, compare grid-only candidates.
        windows = tuple(replace(w, spare_kwh=0.) for w in windows)
    space = data.space
    if space and (space.earlier in data.blocked_starts or space.later in data.blocked_starts
                  or (data.room_hold_until is not None and space.earlier < data.room_hold_until)):
        space = None
    options = tuple(opt for opt in data.options if opt.native or opt.start not in data.blocked_starts)
    proposal = coordinate(live, data.copies, now=now, tank=data.tank, windows=windows, options=options,
                          space=space, active_dhw=data.active_dhw, rest_s=data.rest_s,
                          min_run_s=data.min_run_s, room_hold_until=data.room_hold_until)
    if proposal is None:
        return Review(data, "unsupported_policy")
    advice = proposal.advice
    if advice.next is None:
        return Review(data, advice.reason)
    if advice.estimated is None or advice.estimated.reserve_shortfall_kwh > joint.EPS:
        return Review(data, "reserve_not_met")
    return Review(data, advice.reason if use_pv else "grid_only_" + advice.reason, proposal)


@dataclass(frozen=True, slots=True)
class SourceObservation:
    """One metered source interval for a local shadow comparison only."""

    frame: Frame
    active: str
    since: float
    electricity: float
    gas: float
    efficiency: float
    cop: float
    target: float
    verified_until: float
    metered: bool
    capacity_clear: bool
    defrost_clear: bool


def source_shadow(sample: SourceObservation, now: float, *, dwell_min: float, margin: float) -> str:
    """Counterfactual preference only. No target, command, actuator permission or savings."""
    f = sample.frame
    cheaper = source_advice(f, now, electricity=sample.electricity, gas=sample.gas,
                            efficiency=sample.efficiency, cop=sample.cop, verified=sample.metered)
    if (not cheaper or sample.active not in ("heat_pump", "boiler") or not f.running
            or not all(type(v) in (float, int) and isfinite(v) for v in (
                dwell_min, margin, sample.target, sample.since, sample.verified_until))
            or not 0 < dwell_min <= 1440 or not 0 < margin < 1
            or not 0 <= sample.since <= f.observed <= now < sample.verified_until
            or not 10 <= sample.target <= 30 or sample.electricity <= 0):
        return "insufficient_evidence"
    if sample.capacity_clear is not True or sample.defrost_clear is not True or f.room_c < sample.target:
        return "manufacturer_priority"
    if now - sample.since < dwell_min * 60:
        return "minimum_dwell"
    costs = {"heat_pump": sample.electricity / sample.cop, "boiler": sample.gas / sample.efficiency}
    if costs[cheaper] >= costs[sample.active] * (1 - margin):
        return "keep_source"
    return cheaper
