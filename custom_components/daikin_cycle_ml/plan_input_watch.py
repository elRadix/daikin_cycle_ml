"""Event hints to refresh the Planner sooner than its periodic provider pulls."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.event import async_track_state_change_event

from . import onecta_heating
from .const import DOMAIN
from .control_ledger import price_source
from .tariff_preview import Feed

_LOGGER = logging.getLogger(__name__)
COOLDOWN_S = 45.0
_PV_FORECAST_KEYS = frozenset(("energy_production_today", "energy_production_tomorrow", "forecast_today", "forecast_tomorrow"))
_PV_FORECAST_PLATFORMS = frozenset(("forecast_solar", "solcast_solar", "solcast_pv_forecast"))


def _tracked_entities(hass: HomeAssistant, coordinator: Any) -> set[str]:
    """Discover only event hints from the same sources the Planner reads."""
    lines = (getattr(coordinator, "energy_setup", None) or {}).get("lines") or {}
    tracked: set[str] = set()
    registry = er.async_get(hass)
    price = price_source(coordinator)
    if price is not None:
        if price["kind"] == "entity" and price["entity"].startswith("sensor."):
            # Do not listen to an accidentally configured output of this integration.
            info = registry.async_get(price["entity"])
            if info is None or (info.platform != DOMAIN and info.disabled_by is None):
                tracked.add(price["entity"])
    elif (lines.get("import_price") or {}).get("status") == "missing":
        feed = getattr(coordinator, "_auto_tariff_feed", None)
        if isinstance(feed, Feed) and feed.provider == "octopus_energy" and feed.key.endswith("_current_rate"):
            # Use the same entity registry identities as the preview, including renames.
            base = feed.key.removesuffix("_current_rate")
            for domain, uid in (("sensor", feed.key), ("event", base + "_current_day_rates"),
                                ("event", base + "_next_day_rates")):
                if entity_id := registry.async_get_entity_id(domain, feed.provider, uid):
                    info = registry.async_get(entity_id)
                    if info is not None and info.disabled_by is None:
                        tracked.add(entity_id)
    export = (lines.get("export_price") or {}).get("entity")
    if isinstance(export, str) and export.startswith("sensor."):
        info = registry.async_get(export)
        if info is None or (info.platform != DOMAIN and info.disabled_by is None):
            tracked.add(export)
    for entry_id in set((lines.get("solar") or {}).get("forecast_entries") or ()):
        for reg in er.async_entries_for_config_entry(registry, entry_id):
            if (reg.domain == "sensor" and reg.platform in _PV_FORECAST_PLATFORMS and reg.disabled_by is None
                    and (reg.translation_key in _PV_FORECAST_KEYS
                         or any(reg.unique_id.endswith("_" + key) for key in _PV_FORECAST_KEYS))):
                tracked.add(reg.entity_id)
    options = getattr(coordinator, "options", None) or {}
    if options.get("battery_reserve_soc") is not None and options.get("battery_charge_efficiency_pct") is not None:
        from .battery_advice_inputs import soc_entities  # pylint: disable=import-outside-toplevel

        battery = lines.get("battery") or {}
        if battery.get("status") != "not_used":
            for entity in soc_entities(battery):
                info = registry.async_get(entity)
                if info is None or (info.platform != DOMAIN and info.disabled_by is None):
                    tracked.add(entity)
    if zone := onecta_heating.zone(hass, coordinator):
        tracked.update((zone.climate, zone.selector))
    return tracked


class PlanInputWatch:
    """Coalesce provider state changes and serialize with periodic refresh."""

    def __init__(self, hass: HomeAssistant, coordinator: Any, refresh: Callable[[], Awaitable[Any]]) -> None:
        self.hass = hass
        self.coordinator = coordinator
        self._refresh = refresh
        self._stopped = False
        self._entities: set[str] = set()
        self._unsubscribe: Callable[[], None] | None = None
        self._active: asyncio.Task[Any] | None = None
        self._lock = asyncio.Lock()
        self._debouncer = Debouncer(hass, _LOGGER, cooldown=COOLDOWN_S, immediate=False,
                                    function=self.async_refresh)
        self.async_rebind()

    @callback
    def async_rebind(self) -> None:
        """Reconcile source or registry changes without reloading the entry."""
        if self._stopped:
            return
        entities = _tracked_entities(self.hass, self.coordinator)
        if self._entities == entities:
            return
        if self._unsubscribe is not None:
            self._unsubscribe()
        if entities:
            self._unsubscribe = async_track_state_change_event(self.hass, entities, self._async_changed)
        else:
            self._unsubscribe = None
        self._entities = entities

    @callback
    def _async_changed(self, event: Event[EventStateChangedData]) -> None:
        old, new = event.data["old_state"], event.data["new_state"]
        if old is None or new is None or old.state != new.state or old.attributes != new.attributes:
            self._debouncer.async_schedule_call()

    @callback
    def async_hint(self) -> None:
        """Something the plan is made of changed inside DCM."""
        if not self._stopped:
            self._debouncer.async_schedule_call()

    async def async_refresh(self) -> None:
        """Shared periodic/push entry point, including subscription reconciliation."""
        async with self._lock:
            if self._stopped:
                return
            self._active = asyncio.current_task()
            try:
                await self._refresh()
            finally:
                self._active = None
            self.async_rebind()

    @callback
    def async_stop(self) -> None:
        """Detach listeners and stop any scheduled/in-flight refresh."""
        self._stopped = True
        self._debouncer.async_shutdown()
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        if active := self._active:
            active.cancel()


@callback
def async_watch_inputs(hass: HomeAssistant, coordinator: Any, refresh: Callable[[], Awaitable[Any]]) -> PlanInputWatch:
    """Watch providers with known useful HA state notifications.

    Weather forecasts use a separate coordinator fetch; action-only HA price
    and forecast providers still refresh on the normal Planner interval.
    """
    return PlanInputWatch(hass, coordinator, refresh)
