"""#588: the Setup tab of the native cards (get_card_setup, set_card_settings).

``get_card_setup`` returns, for one card: the versions, the settings the card
depends on (value, default, range and Configure's own label and help text in
the asked language, so the card and Configure always say the same), the data
status (each input the card needs, present or missing) and the rules and
counts it judges by. ``set_card_settings`` writes those settings, only the
card's own and only within Configure's ranges, for an administrator; a change
reloads the integration, as saving Configure does (#571).
"""
from __future__ import annotations

import math
import re
from functools import partial
from typing import Any

import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from homeassistant.helpers.translation import async_get_translations

from .config_flow import NEEDS_MANUAL_RELOAD
from .const import (
    ATTR_FLOW_SENSOR,
    ATTR_INLET_WATER_R4T,
    ATTR_LEAVING_WATER_AFTER_BUH,
    ATTR_OUTDOOR_AIR_R1T,
    DEFAULT_COMFORT_MAX_C,
    DEFAULT_COMFORT_MIN_C,
    DEFAULT_COMPRESSOR_RPS_THRESHOLD,
    DEFAULT_FALLBACK_POWER_THRESHOLD_W,
    DEFAULT_GOOD_DT_K,
    DEFAULT_GOOD_OFF_MIN,
    DEFAULT_GOOD_RUN_MIN,
    DEFAULT_NOTIFICATION_LANGUAGE,
    DEFAULT_PENDULUM_CPD,
    DEFAULT_QUIET_HOURS_ENABLED,
    DEFAULT_SHORT_OFF_MIN,
    DEFAULT_SHORT_RUN_MIN,
    DEFAULT_TARGET_CYCLES_PER_DAY,
    DOMAIN,
    NOTIFICATION_LANGUAGES,
    VERSION,
)
from .dhw_usage import litres_of
from .engine import be_price_sources, energy_detect, zonneplan
from .engine import dhw_tank as _dhw_tank
from .engine import heat_loss as _heat_loss
from .engine.period_reports import DD_SCHEMES
from .model_metadata import effective_supply_phases
from .native_notification_setup import MODES as NOTIFY_MODES
from .native_notification_setup import Settings as NotifySettings

# field -> kind, Configure's range or choices, default, where Configure keeps
# its label (options.step.<path>.data.<field>)
_SENS = "device.sections.sensors"
FIELDS: dict[str, dict[str, Any]] = {
    "short_run_threshold_min": {"num": (1, 240, 1), "unit": "min", "default": DEFAULT_SHORT_RUN_MIN, "t": "pendulum.sections.run_off"},
    "short_off_threshold_min": {"num": (1, 120, 1), "unit": "min", "default": DEFAULT_SHORT_OFF_MIN, "t": "pendulum.sections.run_off"},
    "pendulum_cycles_per_day": {"num": (1, 200, 1), "unit": "", "default": DEFAULT_PENDULUM_CPD, "t": "pendulum.sections.pendulum"},
    "good_run_threshold_min": {"num": (1, 240, 1), "unit": "min", "default": DEFAULT_GOOD_RUN_MIN, "t": "quality_ml.sections.quality"},
    "good_off_threshold_min": {"num": (1, 240, 1), "unit": "min", "default": DEFAULT_GOOD_OFF_MIN, "t": "quality_ml.sections.quality"},
    "good_dt_threshold_k": {"num": (0.0, 20.0, 0.5), "unit": "K", "default": DEFAULT_GOOD_DT_K, "t": "quality_ml.sections.quality"},
    "target_cycles_per_day": {"num": (1, 100, 1), "unit": "", "default": DEFAULT_TARGET_CYCLES_PER_DAY, "t": "quality_ml.sections.quality"},
    "comfort_min_c": {"num": (15.0, 22.0, 0.5), "unit": "°C", "default": DEFAULT_COMFORT_MIN_C, "t": "device.sections.comfort"},
    "comfort_max_c": {"num": (22.0, 28.0, 0.5), "unit": "°C", "default": DEFAULT_COMFORT_MAX_C, "t": "device.sections.comfort"},
    "compressor_rps_threshold": {"num": (0, 100, 1), "unit": "rps", "default": DEFAULT_COMPRESSOR_RPS_THRESHOLD, "t": "device.sections.detection"},
    "fallback_power_threshold_w": {"num": (0, 10000, 10), "unit": "W", "default": DEFAULT_FALLBACK_POWER_THRESHOLD_W, "t": "device.sections.detection"},
    "buh_step1_kw": {"num": (0.0, 20.0, 0.5), "unit": "kW", "default": 3.0, "t": "cop_calc.sections.electrical"},
    "buh_step2_kw": {"num": (0.0, 20.0, 0.5), "unit": "kW", "default": 3.0, "t": "cop_calc.sections.electrical"},
    "supply_phases": {"opts": ["1", "3"], "default": "1", "t": "cop_calc.sections.electrical"},
    "degree_day_scheme": {"opts": ["auto", *DD_SCHEMES], "default": "auto", "t": "advanced.sections.season", "sel": "degree_day_scheme"},
    "indoor_temp_sensor": {"entity": "sensor", "default": None, "t": _SENS},
    "power_sensor_entity": {"entity": "sensor", "default": None, "t": _SENS},
    "buh_power_sensor_entity": {"entity": "sensor", "default": None, "t": _SENS},
    "cop_sensor_entity": {"entity": "sensor", "default": None, "t": _SENS},
    "outdoor_sensor_entity": {"entity": "sensor", "default": None, "t": "home_profile"},
    "weather_entity": {"entity": "weather", "default": None, "t": "home_profile"},
    # #596: opt-in forecast trim advice (shadow mode)
    "lwt_trim_forecast": {"opts": ["off", "advise", "follow"], "default": "off", "t": "home_profile", "sel": "lwt_trim_forecast"},
    # #658: Configure -> Energy overrides (empty = found automatically)
    "energy_import_price": {"entity": "sensor", "default": None, "t": "energy"},
    "energy_export_price": {"entity": "sensor", "default": None, "t": "energy"},
    "energy_tank": {"num": (0, 1000, 10), "unit": "L", "default": 0, "t": "energy"},
    "solar_share": {"opts": ["proportional", "hp_first"], "default": "proportional", "t": "energy", "sel": "solar_share"},
    "price_factor": {"num": (0.5, 3, 0.001), "unit": "", "default": 1.0, "t": "energy"},   # #643 tariff formula
    "price_adder": {"num": (-0.5, 1, 0.001), "unit": "/kWh", "default": 0.0, "t": "energy"},
    "battery_target_soc": {"num": (10, 100, 5), "unit": "%", "default": 100, "t": "energy"},   # #641 solar plan
    "battery_target_hour": {"num": (0, 23, 1), "unit": "h", "default": None, "t": "energy"},
    "battery_reserve_soc": {"num": (0, 100, 1), "unit": "%", "default": None, "t": "energy"},
    "battery_charge_efficiency_pct": {"num": (1, 100, 1), "unit": "%", "default": None, "t": "energy"},
    "capacity_limit_kw": {"num": (1, 25, 0.1), "unit": "kW", "default": None, "t": "energy"},   # #643
    "plan_preheat_k": {"num": (0, 3, 0.5), "unit": "K", "default": 1.0, "t": "energy"},   # #672
    "plan_coast_k": {"num": (0, 2, 0.5), "unit": "K", "default": 0.5, "t": "energy"},     # #672
    # #1584: messages about what the DCM functions do
    "native_notifications_enabled": {"bool": True, "opts": ["off", "on"], "default": False, "t": "notifications_native"},
    "native_notify_target": {"entity": "notify", "default": None, "t": "notifications_native"},
    "native_notify_modes": {"many": list(NOTIFY_MODES), "default": list(NOTIFY_MODES), "t": "notifications_native"},
    "standing_loss_alerts_enabled": {"bool": True, "opts": ["off", "on"], "default": False, "t": "notifications_content"},
    "notification_language": {"opts": list(NOTIFICATION_LANGUAGES), "default": DEFAULT_NOTIFICATION_LANGUAGE,
                              "t": "notifications_content"},
    "quiet_hours_enabled": {"bool": True, "opts": ["off", "on"], "default": DEFAULT_QUIET_HOURS_ENABLED,
                            "t": "notifications_quiet_hours"},
}

# card -> its settings, the inputs it needs and the rules it shows
CARDS: dict[str, dict[str, list[str]]] = {
    "daily_summary": {
        "fields": ["short_run_threshold_min", "short_off_threshold_min", "good_run_threshold_min",
                   "good_off_threshold_min", "good_dt_threshold_k", "target_cycles_per_day", "pendulum_cycles_per_day"],
        "checks": ["source", "water", "flow", "outdoor", "power", "model"],
    },
    "efficiency": {
        "fields": ["good_dt_threshold_k", "comfort_min_c", "comfort_max_c", "indoor_temp_sensor",
                   "power_sensor_entity", "buh_power_sensor_entity", "cop_sensor_entity", "weather_entity",
                   "lwt_trim_forecast"],
        "checks": ["source", "water", "flow", "outdoor", "power", "buh_power", "room", "weather", "model"],
    },
    "performance": {
        "fields": ["compressor_rps_threshold", "fallback_power_threshold_w", "buh_step1_kw", "buh_step2_kw", "supply_phases"],
        "checks": ["source", "water", "flow", "outdoor", "power", "buh_power", "model"],
    },
    "reports": {
        "fields": ["degree_day_scheme", "weather_entity", "outdoor_sensor_entity"],
        "checks": ["source", "outdoor", "power", "room", "weather", "history"],
    },
    "building": {
        "fields": ["indoor_temp_sensor", "outdoor_sensor_entity", "weather_entity"],
        "checks": ["source", "water", "flow", "outdoor", "room", "weather", "floor_area", "heat_loss_days"],
    },
    "planner": {                                     # #652: today's timeline
        "fields": ["energy_import_price", "energy_export_price", "energy_tank", "price_factor", "price_adder", "solar_share",
                   "battery_target_soc",
                   "battery_target_hour", "battery_reserve_soc", "battery_charge_efficiency_pct", "capacity_limit_kw", "plan_preheat_k", "plan_coast_k", "weather_entity",
                   "indoor_temp_sensor", "outdoor_sensor_entity", "native_notifications_enabled", "native_notify_target",
                   "native_notify_modes", "notification_language", "quiet_hours_enabled", "standing_loss_alerts_enabled"],
        "checks": ["source", "import_price", "export_price", "solar", "tank", "outdoor", "room", "weather",
                   "heat_loss_days"],
    },
}
_ENTITY_RE = {"sensor": re.compile(r"^sensor\.[a-z0-9_]+\Z"), "weather": re.compile(r"^weather\.[a-z0-9_]+\Z"),
              "notify": re.compile(r"^notify\.[a-z0-9_]+\Z")}


def _num(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError, OverflowError):
        return None
    return x if math.isfinite(x) else None      # #1637: "nan" / "inf" is no reading


def _state_ok(hass: HomeAssistant, entity_id: Any) -> bool | None:
    """None: not set; True: a reading; False: set but no reading."""
    if not entity_id:
        return None
    st = hass.states.get(str(entity_id))
    return st is not None and st.state not in ("unknown", "unavailable", "", None)


def field_value(coord: Any, key: str) -> Any:
    """The value in use: the entry's option, else the model default, else ours."""
    explicit = dict(getattr(coord.entry, "options", None) or {})
    if key == "native_notify_target":
        return NotifySettings.read(explicit).notify or None       # also the one it takes over from the alerts
    if key in explicit:
        return explicit[key]
    effective = getattr(coord, "options", None) or {}
    if key == "supply_phases":
        return str(effective_supply_phases(effective, (getattr(coord.entry, "data", None) or {}).get("model")))
    return effective.get(key, FIELDS[key]["default"])


# #658: the energy inputs, from the auto-detect (status, where found, what)
ENERGY_CHECKS = ("import_price", "export_price", "solar", "tank")


def energy_check(coord: Any, name: str) -> dict[str, Any]:
    """One energy input: ``ok`` found (or set by the user), ``missing`` the
    import price, ``optional`` not used, ``warn`` solar without a forecast or
    a tank size assumed; ``from`` where it was found, ``value`` what."""
    ln = dict((((getattr(coord, "energy_setup", None) or {}).get("lines") or {}).get(name)) or {})
    status, src = str(ln.get("status") or "missing"), ln.get("from")
    value = (ln.get("entity") or ln.get("number") or ln.get("litres")
             or next(iter(ln.get("entities") or []), None))
    if status in ("found", "override"):
        if name == "solar" and not ln.get("forecast_entries") and status == "found":
            return {"key": name, "status": "warn", "value": value, "from": src, "why": "no_forecast"}
        if name == "import_price" and ln.get("provider"):
            value = f"{value} ({ln['provider']})" if value else ln["provider"]
        return {"key": name, "status": "ok", "value": value, "from": src}
    if status == "not_used":
        return {"key": name, "status": "optional", "value": None, "from": src}
    if name == "tank":                       # dhw_usage.litres_of falls back to a default size
        return {"key": name, "status": "warn", "value": int(_dhw_tank.DEFAULT_LITRES), "from": None, "why": "assumed"}
    return {"key": name, "status": "missing" if name == "import_price" else "optional", "value": None, "from": None}


def checks(hass: HomeAssistant, coord: Any, names: list[str],
           report_state: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Each input: ``ok`` (present), ``optional`` (not set, not needed),
    ``warn`` (set but not usable) or ``missing``, with the value found."""
    snap = getattr(coord, "data", None)
    attrs = dict(getattr(snap, "attrs", None) or {})
    opts = dict(getattr(coord.entry, "options", None) or {})
    out: list[dict[str, Any]] = []

    def add(key: str, status: str, value: Any = None) -> None:
        out.append({"key": key, "status": status, "value": value})

    for name in names:
        if name in ENERGY_CHECKS:
            out.append(energy_check(coord, name))
        elif name == "source":
            missing = list(getattr(snap, "missing_attrs", None) or [])
            fresh = float(getattr(snap, "last_success_ts", 0.0) or 0.0) > 0
            add(name, "warn" if missing or not fresh else "ok", missing or getattr(coord, "source_entity", None))
        elif name == "water":
            have = [a for a in (ATTR_LEAVING_WATER_AFTER_BUH, ATTR_INLET_WATER_R4T) if _num(attrs.get(a)) is not None]
            add(name, "ok" if len(have) == 2 else "missing", len(have))
        elif name == "flow":
            add(name, "ok" if _num(attrs.get(ATTR_FLOW_SENSOR)) is not None else "missing", _num(attrs.get(ATTR_FLOW_SENSOR)))
        elif name == "outdoor":
            own = _state_ok(hass, opts.get("outdoor_sensor_entity"))
            unit = _num(attrs.get(ATTR_OUTDOOR_AIR_R1T))
            add(name, "ok" if own or unit is not None else ("warn" if own is False else "missing"),
                opts.get("outdoor_sensor_entity") or unit)
        elif name == "power":
            pm = dict(getattr(coord, "power_meter_status", None) or {})
            add(name, "ok" if pm.get("used") else ("warn" if opts.get("power_sensor_entity") else "optional"),
                pm.get("reason"))
        elif name in ("buh_power", "room", "weather"):
            key = {"buh_power": "buh_power_sensor_entity", "room": "indoor_temp_sensor", "weather": "weather_entity"}[name]
            ok = _state_ok(hass, opts.get(key))
            if name == "weather" and ok:
                ok = not (getattr(coord, "_weather", None) or {}).get("error")
            need = "optional" if name == "buh_power" else "missing"
            add(name, need if ok is None else ("ok" if ok else "warn"), opts.get(key))
        elif name == "model":
            model = str(coord.entry.data.get("model") or "")
            add(name, "ok" if model not in ("", "basisprofiel", "custom") else "missing", model or None)
        elif name == "floor_area":
            area = _num(opts.get("floor_area_m2"))
            add(name, "ok" if area else "missing", area)
        elif name == "heat_loss_days":
            days = int((getattr(coord, "heat_loss", None) or {}).get("valid_days") or 0)
            add(name, "ok" if days >= _heat_loss.MIN_DAYS else "warn", [days, _heat_loss.MIN_DAYS])
        elif name == "history":
            days = int((report_state or {}).get("days") or 0)
            add(name, "ok" if days else "warn", days)
    return out


def rules(coord: Any, card: str, report_state: dict[str, Any] | None = None) -> dict[str, Any]:
    """The thresholds and counts a card judges by (raw values; the card words them)."""

    def v(key: str) -> Any:
        return field_value(coord, key)

    store = getattr(coord, "store", None)
    cycles = store.count() if store is not None and hasattr(store, "count") else None
    if card == "daily_summary":
        return {"short_run_min": v("short_run_threshold_min"), "short_off_min": v("short_off_threshold_min"),
                "good_run_min": v("good_run_threshold_min"), "good_dt_k": v("good_dt_threshold_k"),
                "good_off_min": v("good_off_threshold_min"), "target_cycles": v("target_cycles_per_day"),
                "pendulum_day": v("pendulum_cycles_per_day"), "cycles_stored": cycles}
    if card == "efficiency":
        snap = getattr(coord, "data", None)
        return {"good_dt_k": v("good_dt_threshold_k"), "comfort": [v("comfort_min_c"), v("comfort_max_c")],
                "cop_source": getattr(snap, "cop_source", None), "datasheet": getattr(snap, "datasheet_model", None),
                "cycles_stored": cycles}
    if card == "performance":
        rl = dict(getattr(coord, "_rps_learned", None) or {})
        return {"rps_threshold": v("compressor_rps_threshold"), "rps_learned": [rl.get("rps_min"), rl.get("rps_max")],
                "phases": v("supply_phases"), "buh_kw": [v("buh_step1_kw"), v("buh_step2_kw")]}
    if card == "reports":
        st = dict(report_state or {})
        return {"scheme": getattr(coord, "degree_day_scheme", None), "days": st.get("days"),
                "first_day": st.get("first_day"), "last_final_day": st.get("last_final_day")}
    if card == "planner":
        plan = dict(getattr(coord, "day_plan", None) or {})
        lines = dict((getattr(coord, "energy_setup", None) or {}).get("lines") or {})
        return {"price_kind": plan.get("price_kind"),
                "price_hours": sum(1 for p in plan.get("price") or [] if p.get("v") is not None),
                "solar_hours": sum(1 for p in plan.get("solar") or [] if p.get("kw") is not None),
                "export_price": (lines.get("export_price") or {}).get("number") or (lines.get("export_price") or {}).get("entity"),
                "tank_litres": int(litres_of(coord)),
                "house_plan": bool((plan.get("house") or {}).get("ok"))}
    hl = dict(getattr(coord, "heat_loss", None) or {})
    return {"heat_loss_days": [hl.get("valid_days"), _heat_loss.MIN_DAYS], "published": bool(hl.get("published")),
            "method": hl.get("method"),
            "room_source": (getattr(coord.entry, "options", None) or {}).get("room_source") or "auto"}


async def labels(hass: HomeAssistant, language: str, keys: list[str]) -> dict[str, dict[str, Any]]:
    """Configure's own label and help text of each field, in ``language``."""
    tr = await async_get_translations(hass, language, "options", [DOMAIN])
    sel = await async_get_translations(hass, language, "selector", [DOMAIN])
    base = f"component.{DOMAIN}.options.step."
    out: dict[str, dict[str, Any]] = {}
    for k in keys:
        path = FIELDS[k]["t"]
        out[k] = {"label": tr.get(f"{base}{path}.data.{k}") or k,
                  "help": tr.get(f"{base}{path}.data_description.{k}")}
        if FIELDS[k].get("sel"):
            out[k]["choices"] = {o: sel.get(f"component.{DOMAIN}.selector.{FIELDS[k]['sel']}.options.{o}") or o
                                 for o in FIELDS[k]["opts"]}
    return out


async def get_setup(hass: HomeAssistant, coord: Any, card: str, language: str) -> dict[str, Any]:
    spec = CARDS[card]
    names = await labels(hass, language, spec["fields"])
    report_state = await _report_state(coord)
    fields = []
    for k in spec["fields"]:
        f = FIELDS[k]
        item: dict[str, Any] = {"key": k, "value": field_value(coord, k), "default": f["default"],
                                "set": k in (getattr(coord.entry, "options", None) or {}), **names[k]}
        if "bool" in f:
            item.update(kind="switch", options=list(f["opts"]), value="on" if item["value"] else "off",
                        default="on" if f["default"] else "off")
        elif "many" in f:
            item.update(kind="many", options=list(f["many"]), value=",".join(item["value"]), default=",".join(f["default"]))
        elif "num" in f:
            item.update(kind="number", min=f["num"][0], max=f["num"][1], step=f["num"][2], unit=f["unit"])
        elif "opts" in f:
            item.update(kind="select", options=list(f["opts"]))
        else:
            item.update(kind="entity", domain=f["entity"])
        if card == "planner" and not item["value"]:
            lines = (getattr(coord, "energy_setup", None) or {}).get("lines") or {}
            key = {"energy_import_price": "import_price", "energy_export_price": "export_price",
                   "weather_entity": "weather"}.get(k, "")
            line = lines.get(key) or {}
            # A detected weather source is not necessarily configured for forecasting.
            # The coordinator's current weather options are the actual selection.
            selected = ((getattr(coord, "options", None) or {}).get(k) if k == "weather_entity"
                        else line.get("entity") if line.get("status") == "found" else None)
            if isinstance(selected, str) and selected:
                item["selected_source"] = selected
            elif k == "weather_entity" and line.get("status") == "found" and isinstance(line.get("entity"), str):
                item["detected_source"] = line["entity"]
        fields.append(item)
    rule_data = rules(coord, card, report_state)
    if card == "planner":
        from .energy_setup import _entities, async_preferences  # pylint: disable=import-outside-toplevel
        entities = _entities(hass)
        belgian = be_price_sources.contracts(entities)
        if belgian:
            rule_data["be_price_contracts"] = belgian
            # A previous Belgian export can have been disabled or be unmatched.
            # Recognize its identity so switching contracts does not leave it selected.
            from homeassistant.helpers import entity_registry as er  # pylint: disable=import-outside-toplevel
            export_field = next(f for f in fields if f["key"] == "energy_export_price")
            export_id = export_field.get("value") or export_field.get("selected_source")
            old = er.async_get(hass).async_get(export_id) if export_id else None
            if old and old.platform == be_price_sources.DOMAIN:
                rule_data["be_price_previous_export"] = export_id
        if zonneplan.candidates(entities):
            choices = energy_detect.from_preferences(await async_preferences(hass))
            lines = (getattr(coord, "energy_setup", None) or {}).get("lines") or {}
            selected = zonneplan.selected_ids(lines, choices["devices"])
            rule_data["zonneplan_sources"] = zonneplan.scoped_candidates(entities, selected)
    return {"card": card, "entry_id": coord.entry.entry_id, "version": VERSION,
            "model": coord.entry.data.get("model"), "title": coord.entry.title,
            "fields": fields, "checks": checks(hass, coord, spec["checks"], report_state),
            "rules": rule_data}


async def _report_state(coord: Any) -> dict[str, Any]:
    """#508: the period-report state (days kept, first and last final day)."""
    from .storage.report_builder import REPORTS_STATE_KEY  # pylint: disable=import-outside-toplevel
    db = getattr(coord, "db", None)
    if db is None or not getattr(db, "is_open", False):
        return {}
    state = await db.async_get_model_state(REPORTS_STATE_KEY)
    return dict(state) if isinstance(state, dict) else {}


def clean(hass: HomeAssistant, card: str, changes: dict[str, Any]) -> dict[str, Any]:
    """The card's changes, checked against Configure's ranges (None clears)."""
    out: dict[str, Any] = {}
    for k, raw in changes.items():
        if k not in CARDS[card]["fields"]:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="setting_not_allowed",
                                         translation_placeholders={"key": str(k), "card": card})
        f, val = FIELDS[k], raw
        if raw is None or raw == "":
            out[k] = None
            continue
        if "num" in f:
            x = _num(raw)
            lo, hi, step = f["num"]
            if x is None or not lo <= x <= hi:
                raise ServiceValidationError(translation_domain=DOMAIN, translation_key="setting_invalid",
                                             translation_placeholders={"key": k, "value": str(raw)})
            val = int(x) if float(step).is_integer() and float(x).is_integer() else x
        elif "many" in f:
            asked = str(raw).split(",")
            if not set(asked) <= {*f["many"], "none"}:
                raise ServiceValidationError(translation_domain=DOMAIN, translation_key="setting_invalid",
                                             translation_placeholders={"key": k, "value": str(raw)})
            val = [choice for choice in f["many"] if choice in asked]
        elif "opts" in f:
            val = str(raw)
            if val not in f["opts"]:
                raise ServiceValidationError(translation_domain=DOMAIN, translation_key="setting_invalid",
                                             translation_placeholders={"key": k, "value": val})
        else:
            val = str(raw).strip()
            known = hass.states.get(val) is not None or (
                f["entity"] == "notify" and hass.services.has_service("notify", val.removeprefix("notify.")))
            if not _ENTITY_RE[f["entity"]].match(val) or not known:
                raise ServiceValidationError(translation_domain=DOMAIN, translation_key="setting_invalid",
                                             translation_placeholders={"key": k, "value": val})
        out[k] = val == "on" if "bool" in f else val
    return out


async def _require_admin(hass: HomeAssistant, call: ServiceCall) -> None:
    uid = getattr(call.context, "user_id", None)
    if not uid:
        return                                   # an automation or script: Home Assistant itself
    user = await hass.auth.async_get_user(uid)
    if user is None or not user.is_admin:
        raise Unauthorized(context=call.context)


async def set_settings(hass: HomeAssistant, call: ServiceCall, coord: Any) -> dict[str, Any]:
    await _require_admin(hass, call)
    card = str(call.data["card"])
    changes = clean(hass, card, dict(call.data.get("settings") or {}))
    entry = coord.entry
    old = dict(entry.options or {})
    new = dict(old)
    for k, v in changes.items():
        if v is None:
            new.pop(k, None)
        else:
            new[k] = v
    changed = sorted(k for k in changes if old.get(k) != new.get(k))
    if changed:
        hass.config_entries.async_update_entry(entry, options=new)
        if not NEEDS_MANUAL_RELOAD:  # pragma: no branch - True only before OptionsFlowWithReload
            hass.config_entries.async_schedule_reload(entry.entry_id)
    return {"card": card, "changed": changed, "reload": bool(changed)}


SERVICE_GET_CARD_SETUP = "get_card_setup"
SERVICE_SET_CARD_SETTINGS = "set_card_settings"
CARD_SETUP_SERVICES = (SERVICE_GET_CARD_SETUP, SERVICE_SET_CARD_SETTINGS)
SCHEMA_GET_CARD_SETUP = vol.Schema({
    vol.Optional("entry_id"): str,
    vol.Required("card"): vol.In(list(CARDS)),
    vol.Optional("language", default="en"): vol.All(str, vol.Length(min=2, max=10)),
    vol.Optional("rescan", default=False): bool,     # #658: search the energy inputs again first
})
SCHEMA_SET_CARD_SETTINGS = vol.Schema({
    vol.Optional("entry_id"): str,
    vol.Required("card"): vol.In(list(CARDS)),
    vol.Required("settings"): dict,
})


def _coordinator(hass: HomeAssistant, call: ServiceCall) -> Any:
    from .services import _resolve_coordinator, _resolve_optional_coordinator  # pylint: disable=import-outside-toplevel
    if (entry_id := call.data.get("entry_id")) is not None:
        return _resolve_coordinator(hass, entry_id)
    return _resolve_optional_coordinator(hass, None)


async def _handle_get(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    coord = _coordinator(hass, call)
    if call.data["rescan"]:
        from .energy_setup import async_refresh  # pylint: disable=import-outside-toplevel
        await async_refresh(hass, coord)
    return await get_setup(hass, coord, str(call.data["card"]), str(call.data["language"]))


async def _handle_set(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    return await set_settings(hass, call, _coordinator(hass, call))


def async_register_card_setup_services(hass: HomeAssistant) -> None:
    hass.services.async_register(DOMAIN, SERVICE_GET_CARD_SETUP, partial(_handle_get, hass),
                                 schema=SCHEMA_GET_CARD_SETUP, supports_response=SupportsResponse.ONLY)
    hass.services.async_register(DOMAIN, SERVICE_SET_CARD_SETTINGS, partial(_handle_set, hass),
                                 schema=SCHEMA_SET_CARD_SETTINGS, supports_response=SupportsResponse.OPTIONAL)
