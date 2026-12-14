"""#644 PR 1: gas per boiler run and the measured boiler efficiency.

Hybrid and bivalent installs only. Every minute the boiler state (trusted
boiler signal), the heat it delivers (flow x ΔT) and the gas meter are fed
to ``engine/boiler_gas.py``; runs live in the Store
``daikin_cycle_ml.boiler_<entry_id>``. The gas meter is the one the
energy auto-detect found (#658: Energy dashboard or the Configure override),
else the only total-increasing gas sensor. Gas in m³ becomes kWh with the
option ``gas_calorific_kwh_m3``. Read by the ``boiler_gas_efficiency``
sensor and the diagnostics section ``boiler_gas``.
"""
from __future__ import annotations

import math
import time
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .engine import boiler_gas as bg
from .engine.thermal import _flow_dt_kw, boiler_signals_trusted, dt_signed_from_attrs, flow_from_attrs

STORE_VERSION = 1
SAVE_DELAY_S = 30
STEP_S = 60
CONF_CV = "gas_calorific_kwh_m3"


def gas_entity(hass: HomeAssistant, coordinator: Any) -> str | None:
    line = ((getattr(coordinator, "energy_setup", None) or {}).get("lines") or {}).get("gas") or {}
    if line.get("status") == "not_used" and line.get("from") == "user":   # "no gas" in Configure → Energy
        return None
    ent = line.get("entity") or line.get("meter")
    if ent:
        return str(ent)
    found = [s.entity_id for s in hass.states.async_all("sensor")
             if s.attributes.get("device_class") == "gas" and s.attributes.get("state_class") == "total_increasing"
             and not s.entity_id.startswith(f"sensor.{DOMAIN}")]
    return found[0] if len(found) == 1 else None


def heat_kw(attrs: Any) -> float | None:
    flow, dt = flow_from_attrs(dict(attrs or {})), dt_signed_from_attrs(dict(attrs or {}))
    return None if flow is None or dt is None else _flow_dt_kw(flow, max(0.0, dt))


def _outdoor(coordinator: Any) -> float | None:
    fn = getattr(coordinator, "_outdoor_now", None)
    v = fn() if callable(fn) else None
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


class BoilerMeter:
    """One per config entry; set as coordinator.boiler_meter."""

    def __init__(self, hass: HomeAssistant, coordinator: Any, entry_id: str) -> None:
        self.hass = hass
        self.coordinator = coordinator
        self.state = bg.new_state()
        self.meter: str | None = None
        self._store: Store[dict[str, Any]] = Store(hass, STORE_VERSION, f"{DOMAIN}.boiler_{entry_id}")

    async def async_setup(self) -> None:
        try:
            self.state = bg.normalize(await self._store.async_load())
        except (OSError, ValueError):     # a broken store starts empty
            self.state = bg.new_state()
        self.refresh(time.time())

    def cv(self) -> float:
        v = (getattr(self.coordinator, "options", None) or {}).get(CONF_CV)
        return float(v) if isinstance(v, (int, float)) and v > 0 else bg.CV_DEFAULT

    def _reading(self) -> tuple[float | None, str | None]:
        self.meter = gas_entity(self.hass, self.coordinator)
        st = self.hass.states.get(self.meter) if self.meter else None
        if st is None:
            return None, None
        try:
            value = float(st.state)
            return (value if math.isfinite(value) and value >= 0 else None), st.attributes.get("unit_of_measurement")
        except ValueError:
            return None, st.attributes.get("unit_of_measurement")

    def sample(self, now: float | None = None) -> dict[str, Any] | None:
        now = time.time() if now is None else now
        snap = getattr(self.coordinator, "data", None)
        if not boiler_signals_trusted(snap):
            return None
        on = getattr(snap, "boiler_active", False) is True
        gas, unit = self._reading()
        done = bg.step(self.state, now=now, boiler_on=on, gas=gas, unit=unit, meter=self.meter,
                       heat_kw=heat_kw(getattr(snap, "attrs", None)) if on else None,
                       t_out=_outdoor(self.coordinator) if on else None)
        if on or done is not None or self.state["open"] is not None:
            self._store.async_delay_save(lambda: self.state, SAVE_DELAY_S)
        self.refresh(now)
        return done

    def refresh(self, now: float) -> None:
        cv = self.cv()
        eff = bg.efficiency(self.state["runs"], cv)
        day = dt_util.start_of_local_day(dt_util.utc_from_timestamp(now)).timestamp()
        self.coordinator.boiler_gas = {
            "state": round(eff["eta"] * 100, 1) if eff["eta"] is not None else None,
            **eff, "today": bg.since(self.state["runs"], day, cv), "meter": self.meter,
            "calorific_kwh_m3": cv, "open": self.state["open"] is not None,
            "last_runs": self.state["runs"][-10:]}
        from .hybrid_cost_tracker import live  # pylint: disable=import-outside-toplevel
        self.coordinator.hybrid_cost_now = live(self.hass, self.coordinator)   # #644 PR 2

    async def _on_interval(self, _now: Any = None) -> None:
        self.sample()


async def async_setup_boiler_meter(hass: HomeAssistant, coordinator: Any, entry_id: str) -> Callable[[], None]:
    meter = BoilerMeter(hass, coordinator, entry_id)
    await meter.async_setup()
    coordinator.boiler_meter = meter
    return async_track_time_interval(hass, meter._on_interval, timedelta(seconds=STEP_S), cancel_on_shutdown=True)


def diagnostics(coordinator: Any) -> dict[str, Any] | None:
    m = getattr(coordinator, "boiler_meter", None)
    if not isinstance(m, BoilerMeter):
        return None
    return {"store_runs": len(m.state["runs"]), "open": m.state["open"],
            "summary": {k: v for k, v in (getattr(coordinator, "boiler_gas", None) or {}).items() if k != "last_runs"}}
