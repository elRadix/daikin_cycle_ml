"""One bounded space/DHW advice comparison, never actuator authorization."""
from __future__ import annotations

from dataclasses import dataclass
import math

EPS = 1e-8
MAX_HORIZON_S = 36 * 3600
MAX_ROWS = 96


@dataclass(frozen=True)
class Window:
    start: float
    end: float
    spare_kwh: float | None  # credible residual after all house and battery allocations
    import_rate: float | None
    export_rate: float | None


@dataclass(frozen=True)
class Tank:
    sample_ts: float
    reserve_kwh: float  # already delivered/usable, not physical fill
    loss_kwh_per_hour: float
    kwh_per_k: float  # supported target -> usable reserve conversion
    minimum_use_c: float
    buffer_kwh: float
    through_ts: float  # next realistic guaranteed replenishment boundary
    draws: tuple[tuple[float, float], ...]  # held-out or predicted UTC draw instants, kWh
    verified: bool


@dataclass(frozen=True)
class TankOption:
    start: float
    target_c: float
    cop: float
    max_usable_heat_kwh: float  # credible compressor delivery in the bounded window
    native: bool = False  # keeping the existing schedule, not an instruction to start
    supported: bool = False


@dataclass(frozen=True)
class Space:
    earlier: float
    later: float
    early_kwh: float
    deferred_kwh: float
    heat_displaced_kwh: float  # useful at the *later* time after modeled losses and lag
    demand_kwh: float
    room_peak_c: float
    room_limit_c: float
    verified: bool


@dataclass(frozen=True)
class Action:
    kind: str  # "dhw", "native", "space" or "deferred_space"
    start: float
    end: float
    electrical_kwh: float
    target_c: float | None = None
    tank_reserve_after_kwh: float | None = None  # target, not credited until modeled completion
    tank_added_kwh: float | None = None  # finite delivered budget, including in held-out replay


@dataclass(frozen=True)
class Estimate:
    total_kwh: float
    import_kwh: float | None
    export_kwh: float | None
    cost: float | None
    reserve_shortfall_kwh: float
    starts: int
    mode_changes: int
    space_heat_displaced_kwh: float | None
    backup_heat_kwh: float | None = None  # unknown; never invented as zero


@dataclass(frozen=True)
class Advice:
    reason: str
    next: Action | None = None
    ordered: tuple[Action, ...] = ()
    baseline: Estimate | None = None
    estimated: Estimate | None = None
    mode: str = "advice"


def _num(value: float | None) -> bool:
    return type(value) in (float, int) and value is not None and -math.inf < value < math.inf


def _window_ok(w: Window, now: float, through: float) -> bool:
    return (all(_num(t) for t in (w.start, w.end))
            and now <= w.start < w.end <= through and w.end - w.start <= 2 * 3600
            and (w.spare_kwh is None or (_num(w.spare_kwh) and w.spare_kwh >= 0))
            and all(rate is None or _num(rate) for rate in (w.import_rate, w.export_rate)))


def _reserve_replay(tank: Tank, now: float, action: Action | None) -> float:
    return reserve_outcome(tank, now, action)[0]


def reserve_outcome(tank: Tank, now: float, action: Action | None) -> tuple[float, float]:
    """Return cumulative unmet draw plus buffer gap, and terminal usable energy."""
    reserve, last, unmet = tank.reserve_kwh, now, 0.0
    events = [(ts, 2, demand) for ts, demand in tank.draws]
    events.append((tank.through_ts, 2, 0.0))
    if action is not None:
        assert action.tank_reserve_after_kwh is not None and action.tank_added_kwh is not None
        events.append((action.end, 1, action.tank_reserve_after_kwh))
    buffer_gap = max(0.0, tank.buffer_kwh - reserve)
    for ts, kind, value in sorted(events):
        reserve = max(0.0, reserve - tank.loss_kwh_per_hour * (ts - last) / 3600)
        if kind == 1:
            assert action is not None and action.tank_added_kwh is not None
            reserve = max(reserve, min(value, reserve + action.tank_added_kwh))
        else:
            unmet += max(0.0, value - reserve)
            reserve = max(0.0, reserve - value)
        buffer_gap = max(buffer_gap, tank.buffer_kwh - reserve)
        last = ts
    return unmet + buffer_gap, reserve


def _option(tank: Tank, now: float, w: Window, opt: TankOption) -> Action | None:
    if (opt.supported is not True or not all(_num(v) for v in (opt.target_c, opt.cop, opt.max_usable_heat_kwh))
            or not tank.minimum_use_c <= opt.target_c <= 65 or not 1 <= opt.cop <= 8
            or not 0 < opt.max_usable_heat_kwh <= 100):
        return None
    target = (opt.target_c - tank.minimum_use_c) * tank.kwh_per_k
    # Reserve decays during the run, and draws before completion cannot use the target.
    available = tank.reserve_kwh
    prev = now
    for ts, demand in tank.draws:
        if ts >= w.end:
            break
        available = max(0.0, available - tank.loss_kwh_per_hour * (ts - prev) / 3600 - demand)
        prev = ts
    available = max(0.0, available - tank.loss_kwh_per_hour * (w.end - prev) / 3600)
    added = target - available
    if not EPS < added <= opt.max_usable_heat_kwh:
        return None
    return Action("native" if opt.native else "dhw", w.start, w.end, added / opt.cop, opt.target_c, target, added)


def _valid_tank(tank: Tank, now: float) -> bool:
    if (tank.verified is not True or not all(_num(v) for v in (
        tank.sample_ts, tank.reserve_kwh, tank.loss_kwh_per_hour, tank.kwh_per_k,
        tank.minimum_use_c, tank.buffer_kwh, tank.through_ts,
    )) or not 0 <= now - tank.sample_ts <= 300 or not now < tank.through_ts <= now + MAX_HORIZON_S
            or not 0 <= tank.reserve_kwh <= 50 or not 0 <= tank.loss_kwh_per_hour <= 5
            or not 0 < tank.kwh_per_k <= 2 or not 25 <= tank.minimum_use_c <= 55
            or not 0 < tank.buffer_kwh <= 20 or len(tank.draws) > MAX_ROWS):
        return False
    last = now
    for ts, kwh in tank.draws:
        if not _num(ts) or not _num(kwh) or not last <= ts <= tank.through_ts or not 0 <= kwh <= 30:
            return False
        last = ts
    return True


def _space_options(space: Space | None, windows: dict[float, Window]) -> tuple[Action, Action] | None:
    if (space is None or space.verified is not True or not all(_num(v) for v in (
        space.earlier, space.later, space.early_kwh, space.deferred_kwh, space.heat_displaced_kwh,
        space.demand_kwh, space.room_peak_c, space.room_limit_c,
    )) or space.earlier not in windows or space.later not in windows
            or not 0 < space.early_kwh <= space.deferred_kwh <= 100
            or not 0 < space.heat_displaced_kwh <= space.demand_kwh
            or not 10 <= space.room_peak_c <= space.room_limit_c <= 32):
        return None
    early, late = windows[space.earlier], windows[space.later]
    # The producer's lag/useful-load model must compare the same heat later.
    if early.end > late.start or early.spare_kwh is None or early.spare_kwh < space.early_kwh:
        return None
    return (Action("space", early.start, early.end, space.early_kwh),
            Action("deferred_space", late.start, late.end, space.deferred_kwh))


def _estimate(tank: Tank, now: float, ordered: tuple[Action, ...], windows: dict[float, Window],
              space_heat: float | None) -> Estimate:
    cost = grid = 0.0
    export_known = all(w.spare_kwh is not None for w in windows.values())
    export = sum(w.spare_kwh or 0.0 for w in windows.values())
    balance_known = cost_known = True
    for action in ordered:
        w = windows[action.start]
        if w.spare_kwh is None:
            balance_known = cost_known = False
            continue
        take = min(w.spare_kwh, action.electrical_kwh)
        need = action.electrical_kwh - take
        grid += need
        export -= take
        if w.import_rate is None or w.export_rate is None:
            cost_known = False
        else:
            cost += need * w.import_rate + take * w.export_rate
    water = next((a for a in ordered if a.kind in {"dhw", "native"}), None)
    shortfall = _reserve_replay(tank, now, water)
    return Estimate(sum(a.electrical_kwh for a in ordered), grid if balance_known else None,
                    export if export_known else None, cost if cost_known else None,
                    shortfall, len(ordered), max(0, len(ordered) - 1), space_heat)


def plan(*, now: float, tank: Tank, windows: tuple[Window, ...], tank_options: tuple[TankOption, ...],
         space: Space | None = None, protections_clear: bool = False,
         active_dhw: bool = False, room_hold_until: float | None = None,
         rest_s: float = 0.0, min_run_s: float = 0.0) -> Advice:
    """Compare eligible native, DHW and useful room schedules at estimated equal comfort.

    Each candidate is exactly one verified window, uses PV at most once, and
    replaces rather than adds to one known future room block. This first slice
    avoids pretending off-grid rates, inferred topology or missing coverage are safe.
    """
    if protections_clear is not True or active_dhw is not False:
        return Advice("keep_native_or_active")
    if (not _num(now) or not _valid_tank(tank, now) or len(windows) > MAX_ROWS
            or len(tank_options) > MAX_ROWS or not _num(rest_s) or not 0 <= rest_s <= 3600
            or not _num(min_run_s) or not 0 <= min_run_s <= 2 * 3600
            or (room_hold_until is not None and not _num(room_hold_until))):
        return Advice("unverified_inputs_keep_native")
    latest = now
    by_start: dict[float, Window] = {}
    for w in windows:
        if not _window_ok(w, now, tank.through_ts) or w.start < latest:
            return Advice("invalid_windows_keep_native")
        by_start[w.start], latest = w, w.end
    native_opts = [opt for opt in tank_options if opt.native]
    if len(native_opts) > 1:
        return Advice("ambiguous_native_keep_native")
    options: list[Action] = []
    for opt in tank_options:
        window = by_start.get(opt.start)
        if window is not None and window.end - window.start >= min_run_s:
            candidate = _option(tank, now, window, opt)
            if candidate is not None:
                options.append(candidate)
    native = next((a for a in options if a.kind == "native"), None)
    no_heat_shortfall = _reserve_replay(tank, now, None)
    enough = no_heat_shortfall <= EPS
    if native_opts and native is None and not enough:
        return Advice("unverified_native_keep_native")
    actionable = [a for a in options if a.kind == "dhw" and (room_hold_until is None or a.start >= room_hold_until)]
    if not enough and native is None and not actionable:
        return Advice("need_safe_reheat")
    # At each time use the lowest supported target that provides the same
    # reserve/comfort. Never trade a higher tank target just for cheap PV.
    best_by_start: dict[float, tuple[float, Action]] = {}
    for a in actionable:
        missing = _reserve_replay(tank, now, a)
        incumbent = best_by_start.get(a.start)
        if incumbent is None or (missing, a.target_c or 0.0) < (incumbent[0], incumbent[1].target_c or 0.0):
            best_by_start[a.start] = missing, a
    water_choices = [a for _, a in best_by_start.values()] if not enough else []
    if not enough and native is not None:
        water_choices.append(native)
    if enough:
        # Keep the native schedule untouched even if extra heat is unnecessary.
        water_choices = [native] if native is not None else []
    space_pair = _space_options(space, by_start)
    if space_pair and any(a.end - a.start < min_run_s for a in space_pair):
        space_pair = None
    deferred = space_pair[1] if space_pair is not None else None
    early = space_pair[0] if space_pair is not None else None
    comfort_choices: list[Action | None] = list(water_choices) if water_choices else [None]
    baseline_water = native if native is not None else min(
        comfort_choices, key=lambda a: a.start if a is not None else math.inf)
    baseline_order = tuple(sorted((a for a in (baseline_water, deferred) if a is not None), key=lambda a: a.start))
    conflict = len(baseline_order) == 2 and baseline_order[0].end + rest_s > baseline_order[1].start
    # A conflicting reference can establish water urgency but cannot price a shift.
    baseline = None if conflict else _estimate(tank, now, baseline_order, by_start, None)
    reference_gap = _reserve_replay(tank, now, baseline_water)
    candidates: list[tuple[tuple[float, float, float, float], tuple[Action, ...], Estimate]] = []
    for water in comfort_choices:
        for room in (deferred, early) if early is not None else (None,):
            ordered = tuple(sorted((a for a in (water, room) if a is not None), key=lambda a: a.start))
            if len(ordered) == 2 and ordered[0].end + rest_s > ordered[1].start:
                continue
            if early is not None and room is early:
                if room_hold_until is not None and early.start < room_hold_until:
                    continue
                if water is not None and early.start < water.start and reference_gap > EPS:
                    continue
            est = _estimate(tank, now, ordered, by_start,
                            space.heat_displaced_kwh if room is early and early is not None and space is not None else None)
            if est.reserve_shortfall_kwh > reference_gap + EPS:
                continue
            safer = est.reserve_shortfall_kwh + EPS < reference_gap
            if not safer:
                if baseline is None or est.total_kwh > baseline.total_kwh + EPS:
                    continue
                cheaper = est.cost is not None and baseline.cost is not None and est.cost < baseline.cost - EPS
                if not cheaper and room is early and early is not None:
                    continue
                if not cheaper and water is not baseline_water and est.total_kwh >= baseline.total_kwh - EPS:
                    continue
            # Deficit pressure chooses earliest plausible completion rather
            # than waiting for a later shiny slot with the same current unmet demand.
            urgent_at = water.end if est.reserve_shortfall_kwh > EPS and water is not None else 0.0
            candidates.append(((est.reserve_shortfall_kwh, urgent_at,
                                est.cost if est.cost is not None else math.inf, est.total_kwh), ordered, est))
    if not candidates:
        return Advice("blocked_handoff_keep_native", baseline=baseline)
    _, ordered, estimate = min(candidates, key=lambda item: item[0])
    action = next((a for a in ordered if a.kind in {"dhw", "space"}), None)
    if action is None:
        return Advice("keep_native" if native_opts else "no_useful_action", ordered=ordered,
                      baseline=baseline, estimated=estimate)
    reason = "useful_room_preheat" if action.kind == "space" else (
        "urgent_reserve" if estimate.reserve_shortfall_kwh > EPS or reference_gap > EPS
        else "shift_reheat" if native is not None else "necessary_reheat")
    return Advice(reason, action, ordered, baseline, estimate)


def replay(*, now: float, tank: Tank, actual_draws: tuple[tuple[float, float], ...],
           windows: tuple[Window, ...], advice: Advice, native: tuple[Action, ...] = (),
           single: tuple[Action, ...] = ()) -> dict[str, Estimate]:
    """Score only explicit held-out draw trajectories. Energy/COP remain simulated."""
    held_out = Tank(tank.sample_ts, tank.reserve_kwh, tank.loss_kwh_per_hour, tank.kwh_per_k,
                    tank.minimum_use_c, tank.buffer_kwh, tank.through_ts, actual_draws, tank.verified)
    if (not _valid_tank(held_out, now) or len(windows) > MAX_ROWS
            or any(not _window_ok(w, now, tank.through_ts) for w in windows)):
        raise ValueError("unverified held-out replay inputs")
    by_start = {w.start: w for w in windows}
    if any(windows[i].end > w.start for i, w in enumerate(windows[1:])):
        raise ValueError("overlapping or unordered replay windows")
    for actions in (advice.ordered, native, single):
        if (len(actions) > 2
                or any(a.start not in by_start or a.end != by_start[a.start].end for a in actions)
                or any(actions[i].end > a.start for i, a in enumerate(actions[1:]))
                or sum(a.kind in {"dhw", "native"} for a in actions) > 1
                or any(not _num(a.electrical_kwh) or not 0 <= a.electrical_kwh <= 100 for a in actions)
                or any(a.kind not in {"dhw", "native", "space", "deferred_space"} for a in actions)
                or any(a.kind in {"dhw", "native"} and (
                    a.tank_reserve_after_kwh is None or not _num(a.tank_reserve_after_kwh)
                    or not 0 <= a.tank_reserve_after_kwh <= 100
                    or a.tank_added_kwh is None or not _num(a.tank_added_kwh) or not 0 < a.tank_added_kwh <= 100
                ) for a in actions)):
            raise ValueError("unverified replay schedule")
    return {name: _estimate(held_out, now, actions, by_start,
                            advice.estimated.space_heat_displaced_kwh
                            if name == "joint" and advice.estimated is not None else None)
            for name, actions in (
                ("joint", advice.ordered),
                ("native", native),
                ("single_purpose", single),
            )}
