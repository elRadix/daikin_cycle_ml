"""On-demand, opt-in Recorder report. Labels bind each channel to one installation."""
from __future__ import annotations

import datetime as dt
import math
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .engine.night_evidence import Report, Trace, analyse, reconcile

CHANNELS = {"unit", "compressor_running", "compressor_starts_today", "buh_w", "buh_kwh",
            "defrost_active", "dhw_active", "heating_active", "lwt", "rps", "trim", "offset"}
ROOMS = {f"r{i}" for i in range(12)}
FANS = {f"f{i}" for i in range(12)}


def trace(key: str, states: list[Any]) -> Trace:
    out: Trace = []
    for state in states:
        attrs = state.attributes
        raw = state.state
        if raw in ("unknown", "unavailable"):
            out.append((state.last_updated.timestamp(), *((math.nan,) * (2 if key in ROOMS else 1))))
            continue
        values = [raw]
        if key in ROOMS:
            if attrs.get("temperature_unit") != "°C":
                return []
            values = [attrs.get("current_temperature"), attrs.get("temperature")]
        elif key in FANS:
            values = [attrs.get("percentage")]
        elif key in ("compressor_running", "defrost_active", "dhw_active", "heating_active"):
            values = [{"on": 1, "off": 0}.get(raw)]
        elif key in ("buh_w", "buh_kwh") and attrs.get("unit_of_measurement") != {"buh_w": "W", "buh_kwh": "kWh"}[key]:
            return []
        try:
            point = tuple(float(v) for v in values)
        except (ValueError, TypeError):
            return []
        if not all(math.isfinite(v) for v in point):
            return []
        out.append((state.last_updated.timestamp(), *point))
    return out


async def report(hass: HomeAssistant, entry_id: str) -> Report:
    """Only labelled channels are read. Unlabelled sites incur no history query."""
    from homeassistant.components.recorder.history import get_significant_states
    from homeassistant.helpers.recorder import get_instance

    prefix = "dcm_" + entry_id.lower() + "_"
    sources: dict[str, str] = {}
    for entry in er.async_get(hass).entities.values():
        for label in entry.labels:
            key = label.removeprefix(prefix)
            if label.startswith(prefix) and key in CHANNELS | ROOMS | FANS:
                if key in sources or entry.entity_id in sources.values():
                    return {"status": "ambiguous_binding"}
                sources[key] = entry.entity_id
    if not sources or "recorder" not in hass.config.components:
        return {"status": "unbound_or_no_recorder"}

    def read() -> Report:
        end = dt_util.now()
        midnight = end.replace(hour=0, minute=0, second=0, microsecond=0)
        start = midnight - dt.timedelta(days=7)
        data = get_significant_states(hass, start, end, list(sources.values()), significant_changes_only=False)
        rows = {k: trace(k, list(data.get(entity, []))) for k, entity in sources.items()}
        today: dict[str, Trace] = {}
        for k, series in rows.items():
            previous = [p for p in series if p[0] <= midnight.timestamp()]
            today[k] = previous[-1:] + [p for p in series if p[0] > midnight.timestamp()]
        return {"week": analyse(rows, start.timestamp(), end.timestamp()),
                "today": analyse(today, midnight.timestamp(), end.timestamp()),
                "meters": reconcile(today, midnight.timestamp(), end.timestamp()),
                "missing": sorted(k for k, v in rows.items() if not v)}

    try:
        return await get_instance(hass).async_add_executor_job(read)
    except Exception:  # pylint: disable=broad-exception-caught
        return {"status": "history_unavailable"}
