"""Entry-local, non-persistent EMHASS power feedback. Never grants authority."""

from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .engine.emhass_plan_compare import _finite

LOOP = "emhass_feedback_revision"
DHW = "emhass_dhw_revision"
ROOM = "emhass_room_revision"
IDLE_W = 50.0            # less than this is no planned heating
Json = dict[str, Any]


def reading(
    hass: HomeAssistant, meter: str, power: str, now: float
) -> tuple[list[str], float, float]:
    """Bind the W channel to the dedicated counter's registered device."""
    registry = er.async_get(hass)
    counter, sensor = registry.async_get(meter), registry.async_get(power)
    state = hass.states.get(power)
    if (
        not counter
        or not sensor
        or not state
        or not sensor.device_id
        or sensor.device_id != counter.device_id
        or sensor.platform != counter.platform
        or sensor.config_entry_id != counter.config_entry_id
        or not sensor.unique_id
        or sensor.disabled_by
        or counter.disabled_by
        or counter.id == sensor.id
        or state.context.user_id
        or state.context.parent_id
        or any(state.attributes.get(k) for k in ("restored", "assumed_state", "retained"))
        or state.attributes.get("device_class") != "power"
    ):
        raise ValueError("unverified pump power")
    device = dr.async_get(hass).async_get(sensor.device_id)
    watts = float(state.state) * {"W": 1, "kW": 1000}[state.attributes["unit_of_measurement"]]
    stamp = state.last_reported.timestamp()
    if not device or device.disabled_by or not 0 <= watts <= 100000 or not 0 <= now - stamp <= 90:
        raise ValueError("invalid pump power")
    return (
        [
            counter.id,
            counter.unique_id,
            sensor.id,
            sensor.unique_id,
            sensor.device_id,
            sensor.platform,
            sensor.config_entry_id or "",
        ],
        watts,
        stamp,
    )


@dataclass(frozen=True)
class Request:
    """A direction is valid only for this exact solve and interval."""

    step: int = 0
    revision: str = ""
    generated: float = 0
    start: float = 0
    target: float = 0
    peak_c: float | None = None
    ceiling_c: float | None = None


WAIT = Request()


def identity(request: Request | None) -> str | None:
    """Bind Ask consent to this plan even if the next one wants the same trim."""
    return repr(request) if request is not None else None


def demand(report: Json, now: float, watts: float, stamp: float) -> Request:
    if (
        report.get("status") != "captured"
        or report.get("shared_status") != "ready"
        or report.get("validation") != "matched"
        or not 0 <= now - report["as_of"] <= 120
    ):
        return WAIT
    active = [s for s in report["plan"] if s["start_utc"] <= now < s["end_utc"]]
    if len(active) != 1:
        return WAIT
    slot = active[0]
    target = slot["heating_watts"]
    # No attribution of mixed electrical demand to space heating. Preserve
    # the existing restriction: a positive heating slot never requests coast.
    if (
        slot["watts"] != target
        or stamp < max(slot["start_utc"], report["generated"])
        or slot["end_utc"] - now < 60
    ):
        return WAIT
    if target - watts > max(150, target * 0.15):
        step = 1
    elif target == 0 and watts > 150:
        step = -1
    else:
        return WAIT
    return Request(
        step,
        report["mapping"]["revision"],
        report["generated"],
        slot["start_utc"],
        target,
        slot.get("room_peak_c"),
        slot.get("room_ceiling_c"),
    )


class Feedback:
    """Require persistent error on two separate reports. Reset on any gap."""

    def __init__(self) -> None:
        self.previous = self.ready = WAIT
        self.stamp = 0.0

    def observe(self, hass: HomeAssistant, cfg: Json, report: Json, now: float) -> None:
        power = cfg["shared"]["power"]
        request, watts, stamp = WAIT, None, 0.0
        try:
            binding, value, stamp = reading(hass, cfg["meter"], power, now)
            if binding == cfg["shared"]["binding"]:
                watts = value
                request = demand(report, now, watts, stamp)
        except (KeyError, ValueError, TypeError, OverflowError):
            pass
        self.ready = WAIT
        if request == self.previous and 45 <= stamp - self.stamp <= 100:
            self.ready = request
        self.previous, self.stamp = request, stamp
        report["feedback"] = {"power": power, "watts": watts, "step": self.ready.step}


def current(hass: HomeAssistant, entry_id: str) -> Request | None:
    """None means disabled. WAIT means enabled but no safe action."""
    entry = hass.config_entries.async_get_entry(entry_id)
    if not entry or LOOP not in entry.options:
        return None
    coordinator = getattr(entry, "runtime_data", None)
    bridge = getattr(coordinator, "emhass_active_bridge", None)
    report = getattr(coordinator, "emhass_report", None)
    if not bridge or bridge.closed or not report:
        return WAIT
    cfg = bridge.cfg
    now = time.time()
    try:
        info = cfg["shared"]
        binding, watts, stamp = reading(hass, cfg["meter"], info["power"], now)
        request = demand(report, now, watts, stamp)
        if (
            request.step
            and request == bridge.feedback.ready
            and (request.peak_c is None or info["mapping"].get("proactive") is True)
            and stamp >= bridge.feedback.stamp
            and binding == info["binding"]
            and report["mapping"]["entry_id"] == entry_id
            and request.revision
            == cfg["revision"]
            == entry.options[LOOP]
            == entry.options["emhass_trim_revision"]
            == entry.options["emhass_link"]
        ):
            return request
    except (ValueError, KeyError, TypeError, OverflowError):
        pass
    return WAIT


def directives(
    rows: list[Json], mapping: Json, starts: list[float]
) -> dict[float, dict[str, float]]:
    """Only fields covered by the preview signature. Never infer tank power by subtraction."""
    result: dict[float, dict[str, float]] = {}
    if mapping.get("proactive"):
        index = mapping["load_index"]
        # The solver reports temperatures at slot boundaries. No extrapolation
        # past the last known boundary.
        for start, left, right in zip(starts[:-1], rows[:-1], rows[1:], strict=True):
            result[start] = dict(
                room_peak_c=max(
                    left[f"predicted_temp_heater{index}"], right[f"predicted_temp_heater{index}"]
                ),
                room_ceiling_c=min(
                    left[f"max_temp_heater{index}"], right[f"max_temp_heater{index}"]
                ),
            )
    if mapping.get("execute_dhw"):
        index = mapping["tank_load"]
        for start, row in zip(starts, rows, strict=True):
            result.setdefault(start, {}).update(
                tank_watts=row[f"P_deferrable{index}"],
                tank_limit_c=min(
                    row[f"target_temp_heater{index}"], row[f"max_temp_heater{index}"], 60.0
                ),
            )
    return result


@dataclass(frozen=True)
class TankWindow:
    start: float
    end: float
    limit: float
    key: str


def _checked(coordinator: Any, entry_id: str, revision: str, now: float) -> tuple[Json, Json] | None:
    """The fresh plan of exactly this connection, which matches the checked request, and its mapping."""
    bridge = getattr(coordinator, "emhass_active_bridge", None)
    report = getattr(coordinator, "emhass_report", None)
    if not bridge or bridge.closed or not report:
        return None
    try:
        info, generated = bridge.cfg["shared"], report["generated"]
        if (
            not revision
            or revision != bridge.cfg["revision"]
            or report["mapping"]["entry_id"] != entry_id
            or report["mapping"]["revision"] != revision
            or not info["nco"]
            or report["status"] != "captured"
            or report["shared_status"] != "ready"
            or report["validation"] != "matched"
            or not _finite(generated)
            or not generated <= report["as_of"] <= now <= report["as_of"] + 120
        ):
            return None
        return report, info["mapping"]
    except (KeyError, TypeError, ValueError):
        return None


def _enabled(coordinator: Any, option: str, now: float) -> tuple[Json, Json] | None:
    """The checked plan when the user lets this function follow it."""
    entry = getattr(coordinator, "entry", None)
    options = getattr(entry, "options", None) or {}
    revision = options.get(option)
    if entry is None or not revision or not revision == options.get("emhass_link") == options.get("emhass_trim_revision"):
        return None
    return _checked(coordinator, entry.entry_id, revision, now)


def room_plan(coordinator: Any, now: float, run_s: float, rest_s: float) -> str | None:
    """What EMHASS plans for the rooms now: "heat" or "rest" (#1893).

    None without a usable plan, or when what is left of the block is shorter than the shortest run or rest."""
    found = _enabled(coordinator, ROOM, now)
    if found is None:
        return None
    report, mapping = found
    try:
        if not mapping.get("follow_room"):
            return None
        ahead = sorted((s for s in report["plan"] if s["end_utc"] > now), key=lambda s: s["start_utc"])
        if not ahead or ahead[0]["start_utc"] > now:
            return None
        heats, end = ahead[0]["heating_watts"] >= IDLE_W, now
        for slot in ahead:
            if slot["start_utc"] > max(end, now) or (slot["heating_watts"] >= IDLE_W) != heats:
                break
            end = slot["end_utc"]
        return ("heat" if heats else "rest") if end - now >= (run_s if heats else rest_s) else None
    except (KeyError, TypeError, ValueError):
        return None


def tank_start(coordinator: Any, now: float, first: float, last: float) -> float | None:
    """When EMHASS plans the most tank heating between two moments (#1893)."""
    found = _enabled(coordinator, DHW, now)
    if found is None:
        return None
    report, mapping = found
    best, blocks = None, 0.0
    try:
        if not mapping.get("execute_dhw"):
            return None
        start = end = energy = 0.0
        for slot in sorted(report["plan"], key=lambda s: s["start_utc"]):
            if slot["tank_watts"] < IDLE_W:
                continue
            if slot["start_utc"] != end:
                start, energy = slot["start_utc"], 0.0
            end = slot["end_utc"]
            energy += slot["tank_watts"] * (end - slot["start_utc"])
            if first <= start < last and energy > blocks:
                best, blocks = start, energy
        return best
    except (KeyError, TypeError, ValueError):
        return None


def tank_window(coordinator: Any, entry_id: str, revision: str, now: float) -> TankWindow | None:
    """Only an unambiguous tank-only slot may drive the native Extra profile."""
    found = _checked(coordinator, entry_id, revision, now)
    if found is None:
        return None
    report, mapping = found
    try:
        if (
            coordinator.emhass_active_bridge.cfg["shared"]["mode"] != "enrich"
            or not mapping.get("execute_dhw")
            or mapping["other_hp_loads"] != [mapping["tank_load"]]
        ):
            return None
        (slot,) = [s for s in report["plan"] if s["start_utc"] <= now < s["end_utc"]]
        start, end = slot["start_utc"], slot["end_utc"]
        watts, limit = slot["tank_watts"], slot["tank_limit_c"]
        if (
            not all(_finite(v) for v in (start, end, watts, limit))
            or not 0 < limit <= 60
            or end - start != mapping["step_seconds"]
            or slot["heating_watts"] != 0
            or watts != slot["watts"]
            or watts * (end - start) < 360000
            or end - now < 60
        ):
            return None
        return TankWindow(start, end, limit, f"tank:{revision}:{start}:{report['generated']}:{limit}:{watts}")
    except (KeyError, TypeError, ValueError):
        return None
