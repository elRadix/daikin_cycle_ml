"""#1584: one line in the logbook for every change a DCM function made, whether notifications are on or not."""
from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .engine import native_action_facts as action_facts
from .engine.native_action_words import CONTROLLERS, WORDS
from .engine.native_notification_format import feature_name
from .native_profiles import HOT, MILD, PRICE, ROOM, SCHEDULE, SUN

if TYPE_CHECKING:
    from .native_notification_center import Entry

STOPS = (ROOM, MILD, SCHEDULE)
_SWITCH = {"on": True, "off": False, "heat": True, "auto": True}


def actions(changes: Mapping[str, Any], feedback: Mapping[str, Any], backends: Mapping[str, str],
            auto: Mapping[str, Any] | None = None, coordinator: Any = None) -> dict[str, Any]:
    """What each function sent to the heat pump. The entity itself stays private."""
    result = {}
    for name, change in changes.items():
        step = change["steps"][0]
        said = feedback.get(name) or {}
        done = said.get("state") == "confirmed"
        code = code_of(name, step["wanted"], step["before"], change["returning"])
        old, new = (step["wanted"], step["before"]) if change["returning"] else (step["before"], step["wanted"])
        result[name] = {
            "action": code, "facts": facts_of(name, code, auto or {}, coordinator, old, new),
            "sent": change["sent"], "returning": change["returning"],
            "confirmed_at": change["confirmed_at"] if done else None,
            "via": backends.get(name), "by": said.get("by") or None, "seconds": said.get("seconds") if done else None,
        }
    return result


def facts_of(name: str, code: str, auto: Mapping[str, Any], coordinator: Any, old: Any, new: Any,
             trim: Mapping[str, Any] | None = None) -> dict[str, Any]:
    plan = ((getattr(coordinator, "dhw_schedule", None) or {}).get("move_plan") or {}).get("boost")
    comfort = (getattr(coordinator, "dhw_usage", None) or {}).get("comfort_plan") or {}
    plan_hint = auto.get("solar_boost" if name == SUN else "price_shift")
    slot = plan_hint.get("boost" if name == SUN else "window") if isinstance(plan_hint, Mapping) else {}
    window = None
    if name in (SUN, PRICE) and isinstance(slot, Mapping):
        from .native_decisions import finite

        start, end = slot.get("start"), slot.get("end")
        if start is not None and end is not None and finite(start, end) and start < end:
            try:
                window = " – ".join(dt_util.as_local(dt_util.utc_from_timestamp(at)).strftime("%H:%M")
                                    for at in (start, end))
            except (OverflowError, OSError, ValueError):
                pass
    return action_facts.collect(name, code, auto, before=old, after=new, tank_c=comfort.get("tank_c"), move=plan, window=window, trim=trim)


def held_minutes(log: list[dict[str, Any]], feature: str, now: float) -> float | None:
    """How long the change was in force: from its confirmation in the logbook until now."""
    row = next((row for row in reversed(log) if row.get("feature") == feature and row.get("command") == "confirmed"), None)
    if row is None or row.get("status") != "confirmed" or not 0 <= now - row["ts"] <= 14 * 86400:
        return None
    return float((now - row["ts"]) / 60)


def with_duration(entry: Entry, log: list[dict[str, Any]], now: float) -> dict[str, Any]:
    """The facts of a return also say how long the change lasted. Heating off is named as such."""
    minutes = held_minutes(log, entry.feature or "", now)
    if minutes is None or not entry.facts or "off_min" in entry.facts or "held_min" in entry.facts:
        return entry.facts
    return {**entry.facts, "off_min" if entry.action == "heating_on" else "held_min": round(minutes, 1)}


def code_of(name: str, wanted: Any, before: Any, returning: bool) -> str:
    if name in STOPS and wanted == "off":
        return "heating_on" if returning else "heating_off"
    if name == HOT and wanted is None:
        return "schedule_restored" if returning else "schedule_moved"
    if name == HOT and returning and not isinstance(before, (int, float)) and before not in _SWITCH:
        return "curve_restored"
    target = before if returning else wanted
    if target in _SWITCH and isinstance(target, str):
        return "switched_on" if _SWITCH[target] else "switched_off"
    return "setting_restored" if returning else "setting_changed"


def details(action: Mapping[str, Any] | None) -> dict[str, Any]:
    """The part of an action that a logbook line shows."""
    return {key: action[key] for key in ("action", "via", "by", "seconds", "facts") if action[key] not in (None, {})} if action else {}


def missed(raw: str, action: Mapping[str, Any] | None, feature: str, log: list[dict[str, Any]]) -> float | None:
    """A confirmed change still in force that the logbook never got, for example around a restart."""
    if raw != "holding" or not action or action["returning"] or action["confirmed_at"] is None:
        return None
    if any(row.get("feature") == feature and row.get("command") == "confirmed" and row["ts"] >= action["sent"] for row in log):
        return None
    return float(action["confirmed_at"])


def to_logbook(hass: HomeAssistant, entry_id: str, language: str, notice: Entry) -> None:
    """The same line in Home Assistant's own logbook, next to the control sensor."""
    words = WORDS.get(language, WORDS["en"])
    if notice.action not in words or "logbook" not in hass.config.components:
        return
    from homeassistant.components.logbook import async_log_entry  # pylint: disable=import-outside-toplevel

    entity = next((row.entity_id for row in er.async_entries_for_config_entry(er.async_get(hass), entry_id)
                   if row.translation_key == "control"), None)
    by = CONTROLLERS.get(notice.by or "")
    text = f"{feature_name(language, notice.feature)}: {words[notice.action]}"
    async_log_entry(hass, "Daikin Cycle ML", text + (f" · {words['by']} {by}" if by else ""), "daikin_cycle_ml", entity)
