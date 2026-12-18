"""Entry-local, non-persistent EMHASS power feedback. Never grants authority."""

from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

LOOP = "emhass_feedback_revision"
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
        step, report["mapping"]["revision"], report["generated"], slot["start_utc"], target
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
