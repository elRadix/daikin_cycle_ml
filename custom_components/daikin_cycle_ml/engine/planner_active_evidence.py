"""Offline-only conditional room replay for independently labeled active heat."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TypeGuard, cast

from .delayed_house_plan import Physics, State, advance
from .heat_arrival_evidence import HEAT_MAX_AGE_S
from .heat_model import house_next
from .planner_coast_evidence import EMITTERS, HORIZON_S, ROOM_AGE_S, WX_AGE_S

MAX_INTERVALS = 60


@dataclass(frozen=True)
class Origin:
    """Common model and weather inputs known at issue time."""

    at: float
    emitter: str
    room_c: float
    room_at: float
    outside_c: float
    weather_at: float
    weather_fit_c: tuple[float, float]
    loss_kw_k: float
    capacity_kwh_k: float
    gains_kw: float
    tau_h: float
    arriving_kw: tuple[float, float]


@dataclass(frozen=True)
class Delivery:
    """Externally verified full-interval label, not a held sample or a plan.

    The caller must independently verify mode and coverage over the whole
    interval, including confounders. No deployed adapter constructs these.
    """

    start: float
    end: float
    kw: float
    source: str
    mode: str


@dataclass(frozen=True)
class Endpoint:
    """Verified room reading plus the next independent reading."""

    at: float
    c: float
    next_at: float
    next_c: float


@dataclass(frozen=True)
class Result:
    status: str
    immediate_abs_k: float | None = None
    delayed_abs_k: float | None = None
    covered: bool | None = None


def _in(v: float | None, lo: float, hi: float) -> TypeGuard[float]:
    return type(v) in (float, int) and lo <= cast(float, v) <= hi


def _valid(o: Origin) -> bool:
    lo, hi = o.weather_fit_c
    lower, upper = o.arriving_kw
    return (o.emitter in EMITTERS and _in(o.at, 1, 1e12)
            and _in(o.room_c, 5, 35) and _in(o.room_at, max(1, o.at - ROOM_AGE_S), o.at)
            and _in(o.weather_at, max(1, o.at - WX_AGE_S), o.at)
            and _in(lo, -60, 45) and _in(hi, lo, 45) and _in(o.outside_c, lo, hi)
            and _in(o.loss_kw_k, .01, 3) and _in(o.capacity_kwh_k, .5, 100)
            and _in(o.gains_kw, 0, 25) and _in(o.tau_h, .5, 8)
            and _in(lower, 0, 100) and _in(upper, lower, 100))


def compare(origin: Origin, delivery: tuple[Delivery, ...], endpoint: Endpoint | None) -> Result:
    """Compare room physics conditional on the same recorded heat, not plan accuracy."""
    if not _valid(origin):
        return Result("invalid_origin")
    end = origin.at + HORIZON_S
    if (endpoint is None or not _in(endpoint.at, end - ROOM_AGE_S, end)
            or not _in(endpoint.next_at, end, end + ROOM_AGE_S) or endpoint.next_at <= endpoint.at
            or not _in(endpoint.c, 5, 35) or not _in(endpoint.next_c, 5, 35)):
        return Result("no_room_endpoint")
    if len(delivery) > MAX_INTERVALS:
        return Result("no_verified_delivery")
    cursor, total = origin.at, 0.0
    for step in delivery:
        if (step.start != cursor or not _in(step.end, cursor, min(end, cursor + HEAT_MAX_AGE_S))
                or step.end <= cursor or step.source != "measured_water_side" or not _in(step.kw, 0, 100)
                or not ((step.mode == "clean_space_heat" and step.kw > 0)
                        or (step.mode == "verified_idle" and step.kw == 0))):
            return Result("no_verified_delivery")
        total += step.kw * (step.end - cursor)
        cursor = step.end
    if cursor != end:
        return Result("no_verified_delivery")
    if total <= 0:
        return Result("no_active_heat")
    p = Physics(0, origin.tau_h, origin.loss_kw_k, origin.capacity_kwh_k)
    a, b = (State(origin.room_c, arrival) for arrival in origin.arriving_kw)
    immediate = origin.room_c
    for step in delivery:
        h = (step.end - step.start) / 3600.0
        immediate = house_next(immediate, heat_kwh=step.kw * h, outdoor_c=origin.outside_c,
                               ua_w_k=origin.loss_kw_k * 1000, capacity_kwh_k=origin.capacity_kwh_k,
                               gains_kw=origin.gains_kw, dt_h=h)
        physics = replace(p, step_h=h)
        a = advance(a, physics, step.kw, origin.outside_c, origin.gains_kw)[0]
        b = advance(b, physics, step.kw, origin.outside_c, origin.gains_kw)[0]
    return Result("scored", abs(immediate - endpoint.c), abs((a.room_c + b.room_c) / 2 - endpoint.c),
                  a.room_c <= endpoint.c <= b.room_c)
