"""Small per-entry store for conservative LWT tracking evidence (#660)."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .engine import curve_evidence as ce
from .engine.lwt_tracking import WINDOW_S

KEY = "curve_tracking_v1"
KEEP_HOURS = (ce.HISTORY_DAYS + 2) * 24


async def async_evidence(hass: HomeAssistant, coordinator: Any, now: float) -> dict[str, Any]:
    """Collect at most one window an hour and use only completed local days."""
    zone = dt_util.get_time_zone(hass.config.time_zone) or dt_util.UTC
    state = getattr(getattr(coordinator, "control", None), "state", None) or {}
    trim = ce.trim_summary(state, now, zone)

    reading = getattr(coordinator, "_lwt_motion_state", None)
    entry = getattr(coordinator, "entry", None)
    model = entry.data.get("model") if entry is not None else None
    profile = getattr(coordinator, "_model_profile", None) or {}
    manual = (profile.get("fields") or {}).get("rps_min") if model and profile.get("model") == model else None
    learned = (getattr(coordinator, "_rps_learned", None) or {}).get("rps_min")
    floor, seen = ce.number(manual) or ce.number(learned), ce.number(learned)
    if floor and seen and floor < seen / 2:     # #1568: far below any speed this unit runs at
        floor = seen
    source = getattr(coordinator, "source_entity", None)
    empty = {"days": 0, "gap_k": None}
    snap = getattr(coordinator, "data", None)
    if (not source or floor is None or floor <= 0 or snap is None or snap.source_entity_ids != (source,)
            or snap.is_hybrid or snap.is_bivalent):
        return {"tracking": empty, "trim": trim}

    signature = [source, model, round(floor, 1)]
    raw = await coordinator.db.async_get_model_state(KEY)
    stored = raw if isinstance(raw, Mapping) and raw.get("source") == signature else {}
    hour = int(now // WINDOW_S)
    old = stored.get("windows")
    windows: dict[str, float] = {}
    if isinstance(old, Mapping):
        windows = {key: gap for key, value in old.items()
                   if isinstance(key, str) and len(key) <= 8 and key.isascii() and key.isdigit()
                   and hour - KEEP_HOURS <= int(key) <= hour
                   and (gap := ce.number(value)) is not None and abs(gap) <= ce.MAX_WINDOW_GAP_K}
    if reading is not None and str(hour) not in windows:
        new = ce.low_load_gap(reading.rows, now, floor)
        if new is not None:
            windows[str(hour)] = new
    payload = {"source": signature, "windows": windows}
    if windows and payload != stored:
        await coordinator.db.async_set_model_state(KEY, payload)
    return {"tracking": ce.tracking_summary(windows, now, zone), "trim": trim}
