"""Read-only interpretations of installed policies. No authority or device services."""

from dataclasses import dataclass, replace
from math import ceil, isfinite

from . import dhw_boost, price_shift, solar_boost
from .native_feature_inventory import FeatureCopy
from .native_heat_plan import Frame, _selected


@dataclass(frozen=True, slots=True)
class Opportunity:
    """One already selected channel and one upstream planning window."""

    backend: str
    role: str
    current: float
    minimum: float
    maximum: float
    start: float
    end: float
    kind: str
    verified: bool
    peak_clear: bool
    battery_ready: bool = False
    spare_kwh: float = 0
    demand_kwh: float = 0
    heat_kwh: float = 0
    extra_k: float = 0
    tank_c: float | None = None
    ram_only: bool = False
    bridge_budget: int | None = None
    solar_active: bool = False


def _finite(*values: float) -> bool:
    return all(type(x) in (float, int) and isfinite(x) for x in values)


def comparison(frame: Frame, item: FeatureCopy, slot: Opportunity, now: float,
               target: str = "", at: float | None = None) -> float | None:
    """Return a hypothetical number for comparison with the installed YAML.

    An imported original may name its actuator as control_entity. Execution passes the
    verified route target, so that reference is accepted only when it is that target.
    ``at``: the moment to judge, when a plan is prepared before it starts (#1847).
    """
    at = now if at is None else at
    prefs = _selected(frame, (item,), now).get(item.feature)
    if (not prefs or item.feature not in ("smart_hot_water", "solar_boost", "cheap_hours_preheat")
            or slot.verified is not True or slot.peak_clear is not True
            or not _finite(slot.start, slot.end, slot.current, slot.minimum, slot.maximum)
            or not 0 <= slot.start <= at < slot.end <= 253402300799 or not slot.minimum <= slot.current <= slot.maximum
            or prefs.get("method") not in ("auto", slot.role) or prefs.get("peak_limit_kw")
            or any(key != "dcm_sensor" and not (target and (key, ref) == ("control_entity", target))
                   for key, ref in item.references)):
        return None
    if slot.backend == "p1p2" and (type(slot.bridge_budget) is not int
                                   or not prefs["min_write_budget"] < slot.bridge_budget <= 100):
        return None
    if item.feature == "smart_hot_water":
        if (item.version != "1.1.5" or slot.backend not in ("p1p2", "espaltherma_v2") or slot.role != "target"
                or slot.ram_only is not True or prefs["strategy"] != "extra" or slot.kind != "boost"
                or slot.tank_c is None or not _finite(slot.tank_c) or not 0 <= slot.tank_c <= 70):
            return None
        due = dhw_boost.decide({"boost": {"start_ts": slot.start, "end_ts": slot.end}},
                               now=now, tank_c=slot.tank_c, setpoint_c=slot.current)
        boost_target = min(slot.current + float(prefs["boost_k"]), slot.maximum, 60.)
        return boost_target if due["want"] and boost_target > slot.current else None
    room = slot.role == "room"
    if ((slot.backend, slot.role) not in {("onecta", "room"), ("onecta", "offset"), ("p1p2", "offset")}
            or frame.elapsed_minutes < prefs["min_off_min"]):
        return None
    if item.feature == "solar_boost":
        if (slot.kind != "solar" or slot.battery_ready is not True
                or not _finite(slot.demand_kwh, slot.spare_kwh, slot.heat_kwh, slot.extra_k)
                or slot.heat_kwh <= 0 or not 0 < slot.extra_k <= 10 or not 0 < slot.demand_kwh <= slot.spare_kwh):
            return None
        solar = solar_boost.decide(dict(ok=True, start=slot.start, end=slot.end, extra_k=slot.extra_k,
                                      boost_kwh=slot.demand_kwh, heat_kwh=slot.heat_kwh, window_spare_kwh=slot.spare_kwh),
                                 now=at, defrost=frame.defrost)
        if not solar["want"] or solar["boost"]["boost_kwh"] <= 0:
            return None
    else:
        plan = {"house": {"ok": True}, "actions": [{"start": slot.start, "end": slot.end, "kind": slot.kind}]}
        shift = price_shift.decide(plan, now=at, defrost=frame.defrost, solar_want=slot.solar_active)
        if shift["want"] == "coast" and frame.room_c > prefs["min_room_c"]:
            delta = float(prefs["room_down_k" if room else "offset_down_k"])
            lower = max(slot.current - delta, slot.minimum, float(prefs["min_room_c"]) if room else slot.minimum)
            return lower if lower < slot.current else None
        if shift["want"] != "preheat":
            return None
    delta = float(prefs["room_up_k" if room else "offset_up_k"])
    if room and item.feature == "solar_boost":
        delta = min(delta, max(.5, ceil(slot.extra_k * 2) / 2))
    higher = min(slot.current + delta, slot.maximum, float(prefs["max_room_c"]) if room else slot.maximum)
    return higher if frame.room_c < prefs["max_room_c"] and higher > slot.current else None


def learning_changes(frame: Frame, item: FeatureCopy, now: float, *, running: frozenset[str],
                     paused_here: frozenset[str], settled: bool) -> tuple[str, ...]:
    """Pause only active dependents and resume only the recorded subset."""
    selected = _selected(replace(frame, learning=False), (item,), now)
    guard = selected.get("learning_phase_guard")
    if not guard or type(frame.learning) is not bool:
        return ()
    members = tuple(str(entity) for entity in guard["automations"])
    if frame.learning:
        return tuple(entity for entity in members if entity in running)
    return tuple(entity for entity in members if settled is True and entity in paused_here and entity not in running)
