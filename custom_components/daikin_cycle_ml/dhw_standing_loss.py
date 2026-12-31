"""Entry-local, best-effort standing-loss learning and optional health message."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import sqlite3
from collections.abc import Mapping
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .engine import dhw_standing_loss as loss
from .engine.alert_texts import resolve_language
from .engine.notification_engine import AlertSpec, passes_filters
from .storage.db import DatabaseClosed

_LOGGER = logging.getLogger(__name__)
OPT = "standing_loss_alerts_enabled"
# No causal claim; a warmer/colder tank room or different consumption
# pattern can explain the same probe trend. The notification is an opt-in
# health observation with next steps, not an instruction to alter the tank.
MESSAGES = {
    "en": "Hot-water tank: repeated faster cooling ({current} vs {baseline} K/h, {lo}-{hi} °C tank band). "
          "Check unintended hot-water use, circulation, pipe insulation and tank-room temperature. "
          "This is a probe-based comparison, not proof of a fault; no settings changed.",
    "nl": "Warmwatervat: herhaaldelijk snellere afkoeling ({current} tegenover {baseline} K/h, vatband {lo}-{hi} °C). "
          "Controleer onbedoeld warmwaterverbruik, circulatie, leidingisolatie en de temperatuur rond het vat. "
          "Dit is een vergelijking van de sensor, geen bewijs van een defect; niets aangepast.",
    "fr": "Ballon d'eau chaude : refroidissement répété plus rapide ({current} contre {baseline} K/h, plage {lo}-{hi} °C). "
          "Vérifiez les puisages imprévus, la circulation, l'isolation des tuyaux et la température autour du ballon. "
          "Cette comparaison de la sonde ne prouve pas une panne ; aucun réglage modifié.",
    "it": "Serbatoio ACS: raffreddamento ripetutamente più rapido ({current} contro {baseline} K/h, fascia {lo}-{hi} °C). "
          "Controlla prelievi imprevisti, circolazione, isolamento dei tubi e temperatura del locale. "
          "Confronto della sonda, non prova di un guasto; nessuna impostazione modificata.",
    "de": "Warmwasserspeicher: wiederholt schnelleres Abkühlen ({current} statt {baseline} K/h, Bereich {lo}-{hi} °C). "
          "Unbeabsichtigte Entnahme, Zirkulation, Rohrisolierung und Temperatur am Speicher prüfen. "
          "Der Fühlervergleich beweist keinen Defekt; keine Einstellungen geändert.",
    "pl": "Zasobnik CWU: powtarzające się szybsze stygnięcie ({current} wobec {baseline} K/h, zakres {lo}-{hi} °C). "
          "Sprawdź nieplanowane pobory, cyrkulację, izolację rur i temperaturę pomieszczenia. "
          "To porównanie czujnika, nie dowód usterki; ustawienia bez zmian.",
}


def identity(hass: Any, coordinator: Any, entity: str | None, litres: float | None) -> str | None:
    """Bind the primary probe and entry's source route to registry identity and volume."""
    if not isinstance(hass, HomeAssistant) or not entity or litres is None or not 30 <= litres <= 1000:
        return None
    item = er.async_get(hass).async_get(entity)
    if item is None or item.disabled_by is not None or not item.id or not item.unique_id:
        return None
    chosen = (getattr(coordinator, "_source_resolution", None) or {}).get("chosen")
    # Entity id can be renamed; registry id, unique id, provider and physical
    # device/config-entry association cannot silently inherit another baseline.
    receipt = [item.id, item.unique_id, item.platform, item.config_entry_id, item.device_id,
               chosen, getattr(getattr(coordinator, "entry", None), "entry_id", None), litres, "primary"]
    return hashlib.sha256(json.dumps(receipt, sort_keys=True).encode()).hexdigest()


class StandingLoss:
    def __init__(self, hass: Any, coordinator: Any) -> None:
        self.hass = hass
        self.coordinator = coordinator
        self.state: dict[str, Any] | None = None
        self.info: dict[str, Any] = {"status": "learning", "days": 0, "need_days": loss.MIN_DAYS}
        self.window = loss.QuietWindow()
        self.lock = asyncio.Lock()

    def public(self) -> dict[str, Any]:
        return self.info

    async def observe(self, *, source: str | None, litres: float | None, now: float,
                      report: float | None, temp: float | None, quiet: bool) -> None:
        if source is None or litres is None:
            self.window.reset(now)
            self.info = {"status": "unavailable"}
            return
        db = getattr(self.coordinator, "db", None)
        get = getattr(db, "async_get_model_state", None)
        put = getattr(db, "async_set_model_state", None)
        if not callable(get) or not callable(put):
            self.info = {"status": "storage_unavailable"}
            self.window.reset(now)
            return
        async with self.lock:
            try:
                if self.state is None:
                    raw = await get(loss.KEY)
                    state = loss.restore(raw, source)
                    if state != raw:
                        await put(loss.KEY, state)
                    self.state = state
                    self.window.reset(now)
                elif self.state["source"] != source:
                    self.window.reset(now)
                    # Persist the change before any new observation. The same
                    # probe, route and volume get their own reference back.
                    state = loss.restore(self.state, source)
                    await put(loss.KEY, state)
                    self.state = state
                state = self.state
                window = self.window.observe(now, report, temp, quiet)
                if window is not None:
                    updated = loss.record(state, window)
                    if updated != state:
                        await put(loss.KEY, updated)
                        self.state = state = updated
                    else:
                        self.window.reason = "already_counted"
                self.info = {**loss.summary(state, now, litres), "window_reason": self.window.reason,
                             "training_by_band": {key: len(band["training"]) for key, band in state["bands"].items()}}
                await self._notify(state, now, put)
            except (DatabaseClosed, OSError, sqlite3.Error, ValueError, TypeError, KeyError) as err:
                self.window.reset(now)
                self.info = {"status": "storage_unavailable"}
                _LOGGER.debug("Standing-loss evidence not retained: %s", type(err).__name__)

    async def _notify(self, state: dict[str, Any], now: float, put: Any) -> None:
        options = getattr(self.coordinator, "options", None) or {}
        if options.get(OPT) is not True:
            return
        ident = loss.episode(state, self.info)
        if ident is None or not passes_filters("dhw_standing_loss", "warning", options, now,
                                               zone=dt_util.get_default_time_zone()):
            return
        target = options.get("notify_service")
        persistent = options.get("persistent_enabled", True) is True
        notify = getattr(self.coordinator, "_emit_alert", None)
        if not callable(notify) or not (persistent or (isinstance(target, str) and "." in target)):
            return
        # Claim before handoff: a restart or process failure cannot duplicate
        # an episode. Like other notifications, delivery isn't proof of receipt.
        state = loss.claimed(state, ident)
        await put(loss.KEY, state)
        self.state = state
        lang = resolve_language(options, getattr(self.hass.config, "language", None))
        info: Mapping[str, Any] = self.info
        msg = MESSAGES.get(lang, MESSAGES["en"]).format(current=round(info["current_k_per_h"], 3),
            baseline=round(info["baseline_k_per_h"], 3), lo=info["band_low_c"], hi=info["band_high_c"])
        await notify(AlertSpec("dhw_standing_loss", "warning", "Daikin Cycle ML — " + msg,
                               "daikin_cycle_ml_dhw_standing_loss", "dhw_standing_loss", persistent))
