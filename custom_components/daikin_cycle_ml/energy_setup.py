"""#658: the Home Assistant side of the energy auto-detect.

Reads the Energy dashboard preferences, a light copy of the entity
registry and Home Assistant's own location,
time zone and currency, and runs ``engine/energy_detect``. The result is
kept on the coordinator (``energy_setup``) and re-scanned at start-up and
whenever the Energy dashboard changes.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Mapping
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from . import fixed_tariff
from .engine import be_price_sources
from .engine import energy_detect as ed
from .native_trim_discovery import device_belongs_to

_LOGGER = logging.getLogger(__name__)
SOLAR_PROVIDER_TIMEOUT_S = 10.0


def _entities(hass: HomeAssistant) -> list[dict[str, Any]]:
    devices = dr.async_get(hass)
    rows: list[dict[str, Any]] = []
    for e in er.async_get(hass).entities.values():
        if e.disabled_by is not None:
            continue
        row: dict[str, Any] = {"entity_id": e.entity_id, "platform": e.platform, "device_id": e.device_id,
               "device_class": e.device_class or e.original_device_class,
               "translation_key": e.translation_key}
        if e.platform == be_price_sources.DOMAIN:
            dev = devices.async_get(e.device_id) if e.device_id else None
            row.update(config_entry_id=e.config_entry_id, unique_id=e.unique_id,
                       contract_device=bool(dev and (be_price_sources.DOMAIN, e.config_entry_id) in dev.identifiers
                                            and device_belongs_to(dev, e.config_entry_id)),
                       device_name=(dev.name_by_user or dev.name) if dev else None,
                       supplier=getattr(dev, "manufacturer", None))
        rows.append(row)
    return rows


async def async_preferences(hass: HomeAssistant) -> dict[str, Any] | None:
    """The Energy dashboard preferences, or None when it is not set up."""
    from homeassistant.components.energy.data import async_get_manager  # noqa: PLC0415
    manager = await async_get_manager(hass)
    return dict(manager.data) if manager.data else None


def _faces(hass: HomeAssistant, prefs: Mapping[str, Any] | None) -> ed.Faces:
    """The roof faces of each linked forecast: Home Assistant keeps them in the options or, newer, as planes."""
    out = {}
    for eid in ed.from_preferences(prefs)["forecast_entries"]:
        entry = hass.config_entries.async_get_entry(eid)
        if entry is None:
            continue
        rows = [entry.options, *(sub.data for sub in entry.subentries.values())]
        out[eid] = (entry.domain, frozenset(
            (float(row["azimuth"]) % 360, float(row["declination"])) for row in rows
            if all(isinstance(row.get(key), (int, float)) for key in ("azimuth", "declination"))))
    return out


async def async_detect(hass: HomeAssistant, coordinator: Any) -> dict[str, Any]:
    """Run the detection for one config entry."""
    entry = getattr(coordinator, "entry", None)
    prefs = await async_preferences(hass)
    # Read options after the asynchronous preference lookup.
    opts = {**dict(getattr(entry, "data", None) or {}), **dict(getattr(entry, "options", None) or {})}
    ents = _entities(hass)
    own = [v for k, v in opts.items() if isinstance(v, str) and v.startswith("sensor.")
           and ("power" in k or "energy" in k)]
    res = ed.detect(prefs, ents, model=" ".join(str(opts.get(k) or "") for k in ("model_code", "model")), overrides=opts,
                    heat_pump_entities=own, faces=_faces(hass, prefs))
    records = fixed_tariff.confirmed_records(opts.get(fixed_tariff.OPTION))
    for direction in fixed_tariff.DIRECTIONS:
        line = res["lines"][f"{direction}_price"]
        selected = fixed_tariff.source(prefs, direction, line)
        if "number" in line:
            line["fixed_source"] = selected
            line["price_evidence"] = fixed_tariff.evidence(selected, records.get(direction), hass.config.currency)
        elif direction in records:
            # An entity override or removed fixed rate invalidates prior confirmation.
            line["price_evidence"] = {"status": "source_changed"}
    solar = res["lines"]["solar"]
    doms = []
    for eid in solar.get("forecast_entries") or []:
        ce = hass.config_entries.async_get_entry(eid)
        if ce is not None:
            doms.append(ce.domain)
    if doms:
        solar["forecast"] = sorted(set(doms))
    res["home"] = {"latitude": hass.config.latitude, "longitude": hass.config.longitude,
                   "time_zone": hass.config.time_zone, "currency": hass.config.currency}
    res["energy_dashboard"] = prefs is not None
    return res


async def async_solar_forecast(hass: HomeAssistant, entry_ids: list[str]) -> dict[str, float]:
    """Wh per hour (ISO start -> Wh) summed over the forecast entries, read
    through Home Assistant's solar forecast platform (no API key of ours)."""
    by_entry = await async_solar_forecast_by_entry(hass, entry_ids)
    out: dict[str, float] = {}
    for hours in by_entry.values():
        for ts, wh in hours.items():
            out[ts] = out.get(ts, 0.0) + float(wh)
    return dict(sorted(out.items()))


async def async_solar_forecast_by_entry(hass: HomeAssistant, entry_ids: list[str]) -> dict[str, Mapping[str, Any]]:
    """Read each provider entry separately before combining multiple arrays."""
    from homeassistant.components.energy.websocket_api import async_get_energy_platforms  # noqa: PLC0415
    platforms = await async_get_energy_platforms(hass)
    out: dict[str, Mapping[str, Any]] = {}
    for eid in dict.fromkeys(entry_ids):
        ce = hass.config_entries.async_get_entry(eid)
        fn = platforms.get(ce.domain) if ce is not None and ce.disabled_by is None else None
        if fn is None:
            continue
        try:
            async with asyncio.timeout(SOLAR_PROVIDER_TIMEOUT_S):
                fc = await fn(hass, eid)
        except (HomeAssistantError, TimeoutError, OSError) as err:
            _LOGGER.debug("solar forecast of %s failed: %s", eid, err)
            continue
        hours = fc.get("wh_hours") if isinstance(fc, Mapping) else None
        if isinstance(hours, Mapping):
            out[eid] = hours
    return out


async def async_refresh(hass: HomeAssistant, coordinator: Any) -> dict[str, Any]:
    """Re-scan and keep the result on the coordinator."""
    res = await async_detect(hass, coordinator)
    coordinator.energy_setup = res
    entry = getattr(coordinator, "entry", None)
    options = dict(getattr(entry, "options", None) or {})
    records = fixed_tariff.confirmed_records(options.get(fixed_tariff.OPTION))
    remaining = {
        direction: record for direction, record in records.items()
        if res["lines"][f"{direction}_price"].get("price_evidence", {}).get("status") != "source_changed"
    }
    # Reappearance after a known source change must not revive the old rate.
    if entry is not None and remaining != records:
        hass.config_entries.async_update_entry(entry, options={**options, fixed_tariff.OPTION: remaining})
    return res


async def async_setup_energy(hass: HomeAssistant, coordinator: Any) -> Callable[[], None]:
    """First scan plus a re-scan whenever the Energy dashboard changes (an
    options change reloads the entry, which scans again).

    The Energy manager has no way to stop listening: the returned function
    switches this entry's listener off (on unload / reload)."""
    from homeassistant.components.energy.data import async_get_manager  # noqa: PLC0415
    await async_refresh(hass, coordinator)
    manager = await async_get_manager(hass)
    active = [True]

    async def _changed() -> None:
        if active[0]:
            await async_refresh(hass, coordinator)

    manager.async_listen_updates(_changed)

    def _stop() -> None:
        active[0] = False

    return _stop
