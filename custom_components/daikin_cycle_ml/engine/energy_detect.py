"""#658: find solar, grid, prices, battery, gas and the P1 peak on their own.

Pure: no Home Assistant import. The Home Assistant layer
(``energy_setup.py``) hands over the Energy dashboard preferences, a light
copy of the entity registry and price preferences; this module maps them to one
line per input with where it came from. Nothing is typed by the user
unless a line is missing or they override it (options ``energy_*``).

Order of the sources (#658): the Energy dashboard, then known
integrations by registry platform, then Home Assistant itself, then the
heat pump's model code (tank volume).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from ..model_metadata import cylinder_litres
from . import be_electricity_prices as be_prices
from . import be_price_sources, zonneplan

# dynamic price integrations (registry platform -> provider name)
PRICE_PLATFORMS: dict[str, str] = {
    "nordpool": "Nord Pool", "tibber": "Tibber", "entsoe": "ENTSO-e",
    "easyenergy": "EasyEnergy", "frank_energie": "Frank Energie",
    "zonneplan_one": "Zonneplan", "energyzero": "EnergyZero",
    be_prices.DOMAIN: "BE Electricity Prices",
}
# the price-list attribute of each provider: (attribute names, time key, value key, scale)
# TE VERIFIEREN per provider against a real install (#658): shapes from their docs.
PRICE_ADAPTERS: dict[str, tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...], float]] = {
    "nordpool": (("raw_today", "raw_tomorrow"), ("start",), ("value",), 1.0),
    "entsoe": (("prices_today", "prices_tomorrow", "prices"), ("time",), ("price",), 1.0),
    "frank_energie": (("prices", "prices_today", "prices_tomorrow"), ("from", "start"), ("price", "total"), 1.0),
    "zonneplan_one": (("forecast",), ("datetime",), ("electricity_price",), 1e-7),
    "tibber": (("today", "tomorrow", "prices"), ("startsAt", "start"), ("total", "price"), 1.0),
    "easyenergy": (("prices",), ("timestamp", "start"), ("price",), 1.0),
    "energyzero": (("prices",), ("timestamp", "start"), ("price",), 1.0),
    # Metadata also used by quote_currency; parsed only by the strict adapter.
    be_prices.DOMAIN: (("today", "tomorrow"), ("start",), ("all_in",), 1.0),
}
# Providers whose documented list is back to back: a row ends where the next starts.
BACK_TO_BACK = frozenset({"be_electricity_prices", "zonneplan_one"})
GENERIC_TIME = ("start", "from", "time", "datetime", "startsAt", "start_time", "timestamp")
GENERIC_VALUE = ("value", "price", "total", "electricity_price")
# P1 quarter-hour peak (Belgian capacity tariff), by platform and object id ending
PEAK_KEYS: dict[str, tuple[str, ...]] = {
    "dsmr": ("current_average_demand", "maximum_demand_current_month"),
    "dsmr_reader": ("current_average_demand", "maximum_demand_current_month"),
    "homewizard": ("active_power_average_w", "monthly_power_peak_w"),
}
MONTH_PEAK_KEYS = ("maximum_demand_current_month", "monthly_power_peak_w")
CONF_NOT_USED = "energy_not_used"   # lines the user says are not used
CONF_WEATHER = "weather_entity"      # const.CONF_WEATHER_ENTITY (#547)
# user overrides: option "energy_<line>" (an entity; litres for the tank)
OVERRIDABLE = ("solar", "import_price", "export_price", "battery", "gas", "p1_peak", "weather", "tank")
LINES = ("solar", "grid", "import_price", "export_price", "battery", "gas", "p1_peak",
         "weather", "tank", "heat_pump_meter")
# Conventional tank code parsing is shared with the model catalogue.


def _get(m: Any, key: str) -> Any:
    return m.get(key) if isinstance(m, Mapping) else None


def tank_litres(model: Any) -> int | None:
    """Nominal conventional cylinder volume; not ECH2O store volume."""
    return cylinder_litres(model)


def _grid(src: Mapping[str, Any]) -> dict[str, Any]:
    """Import / export meters and prices of a grid source, legacy
    (``flow_from`` / ``flow_to``) or flat (HA 2026.9+)."""
    imp, exp, ip, ep = [], [], None, None
    for f in src.get("flow_from") or []:
        imp.append(f.get("stat_energy_from"))
        ip = ip or _price(f.get("entity_energy_price"), f.get("number_energy_price"))
    for f in src.get("flow_to") or []:
        exp.append(f.get("stat_energy_to"))
        ep = ep or _price(f.get("entity_energy_price"), f.get("number_energy_price"))
    if src.get("stat_energy_from"):
        imp.append(src["stat_energy_from"])
        ip = ip or _price(src.get("entity_energy_price"), src.get("number_energy_price"))
    if src.get("stat_energy_to"):
        exp.append(src["stat_energy_to"])
        ep = ep or _price(src.get("entity_energy_price_export"), src.get("number_energy_price_export"))
    return {"import": [x for x in imp if x], "export": [x for x in exp if x],
            "import_price": ip, "export_price": ep}


def _price(entity: Any, number: Any) -> dict[str, Any] | None:
    if isinstance(entity, str) and entity:
        return {"entity": entity}
    if not isinstance(number, bool) and isinstance(number, (int, float)):
        value = _num(number)
        if value is not None:
            return {"number": value}
    return None


# What a forecast covers: its integration, and each roof face as (azimuth, declination).
Faces = Mapping[str, tuple[str, frozenset[tuple[float, float]]]]


def _separate(entries: set[str], faces: Faces) -> bool:
    """Do the forecasts of one meter each cover their own roof face (#1655)?

    Two providers can both describe the same panels (#1472), so adding them needs
    one provider that states a different direction or tilt for every forecast."""
    known = [faces.get(entry, ("", frozenset())) for entry in entries]
    planes = [plane for _, own in known for plane in own]
    return (len({provider for provider, _ in known}) == 1 and all(own for _, own in known)
            and len(planes) == len(set(planes)))


def from_preferences(prefs: Mapping[str, Any] | None, faces: Faces | None = None) -> dict[str, Any]:
    """What the Energy dashboard names (empty dict per missing source)."""
    out: dict[str, Any] = {"solar": [], "forecast_entries": [], "battery": [], "gas": [],
                           "grid": {"import": [], "export": [], "import_price": None,
                                    "export_price": None}, "devices": []}
    by_meter: dict[str, set[str]] = {}
    for src in (prefs or {}).get("energy_sources") or []:
        kind = _get(src, "type")
        if kind == "solar" and src.get("stat_energy_from"):
            out["solar"].append(src["stat_energy_from"])
            entries = [e for e in src.get("config_entry_solar_forecast") or [] if e]
            out["forecast_entries"] += entries
            by_meter.setdefault(src["stat_energy_from"], set()).update(entries)
        elif kind == "grid":
            g = _grid(src)
            out["grid"]["import"] += g["import"]
            out["grid"]["export"] += g["export"]
            for k in ("import_price", "export_price"):
                out["grid"][k] = out["grid"][k] or g[k]
        elif kind == "battery":
            out["battery"].append({"in": src.get("stat_energy_to"), "out": src.get("stat_energy_from"),
                                   "soc": src.get("stat_soc"), "capacity_kwh": src.get("capacity")})
        elif kind == "gas" and src.get("stat_energy_from"):
            out["gas"].append({"meter": src["stat_energy_from"],
                               "price": _price(src.get("entity_energy_price"), src.get("number_energy_price"))})
    out["devices"] = [{"entity": d.get("stat_consumption"), "name": d.get("name")}
                      for d in (prefs or {}).get("device_consumption") or [] if _get(d, "stat_consumption")]
    out["forecast_entries"] = list(dict.fromkeys(out["forecast_entries"]))
    # Energy preferences describe meter links, not which panels are forecast.
    # Every production meter needs its own forecast, or one per roof face, before
    # adding the entries. A provider can otherwise cover any subset of meters.
    count = len(out["forecast_entries"])
    out["forecast_scope_ambiguous"] = bool(count) and (
        count != sum(map(len, by_meter.values()))       # one forecast for two meters
        or any(not entries or (len(entries) > 1 and not _separate(entries, faces or {}))
               for entries in by_meter.values())
    )
    return out


def _by_platform(entities: Sequence[Mapping[str, Any]], platforms: Mapping[str, Any],
                 domain: str = "sensor") -> list[Mapping[str, Any]]:
    return [e for e in entities if e.get("platform") in platforms
            and str(e.get("entity_id", "")).startswith(f"{domain}.")]


def _ts(v: Any) -> float | None:
    try:
        if isinstance(v, str):
            v = datetime.fromisoformat(v.replace("Z", "+00:00"))
        if isinstance(v, datetime):
            return v.timestamp()
        if isinstance(v, (int, float)):
            x = float(v) / 1000.0 if v > 1e11 else float(v)
            return x if math.isfinite(x) else None
    except (ValueError, OverflowError):
        pass                                # no date, or one that no clock can hold (#1639)
    return None


def _num(v: Any) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError, OverflowError):
        return None
    return x if math.isfinite(x) else None


def hourly_prices(platform: str, attrs: Mapping[str, Any]) -> list[tuple[float, float]]:
    """(start ts, price per kWh) from a provider's price-list attribute,
    sorted, one row per start; [] when the shape is not known."""
    return [(start, price) for start, _, price in _price_quotes(platform, attrs)]


def _price_quotes(platform: str, attrs: Mapping[str, Any]) -> list[tuple[float, float | None, float]]:
    if platform == be_prices.DOMAIN:
        return [(start, end, value) for start, end, value in be_prices.import_quotes(attrs)]
    if platform == zonneplan.DOMAIN and (modern := zonneplan.modern_quotes(attrs)) is not None:
        return [(start, end, value) for start, end, value in modern]
    keys, tkeys, vkeys, scale = PRICE_ADAPTERS.get(platform, ((), GENERIC_TIME, GENERIC_VALUE, 1.0))
    keys = keys or tuple(k for k, v in attrs.items() if isinstance(v, list))
    rows: dict[float, tuple[float | None, float]] = {}
    for key in keys:
        period = attrs.get(key)
        if not isinstance(period, Sequence) or isinstance(period, (str, bytes, bytearray)):
            continue
        for item in period:
            if not isinstance(item, Mapping):
                continue
            t = next((_ts(item[k]) for k in tkeys if k in item), None)
            v = next((_num(item[k]) for k in vkeys if k in item), None)
            if t is not None and v is not None:
                end = next((_ts(item[k]) for k in ("end", "to", "endsAt", "end_time") if k in item), None)
                rows[t] = (end, round(v * scale, 6))
    return [(start, end, price) for start, (end, price) in sorted(rows.items())]


def price_intervals(platform: str, attrs: Mapping[str, Any], *, export: bool = False) -> list[tuple[float, float, float]]:
    """Bound each quote; never stretch a quote across missing provider rows."""
    if platform == be_prices.DOMAIN and export:
        return be_prices.export_quotes(attrs)
    quotes = _price_quotes(platform, attrs)
    # Explicit quarter-hour bounds are evidence even when neighbouring
    # starts are half an hour apart because every other quote is missing.
    gaps = [b[0] - a[0] for a, b in zip(quotes, quotes[1:])
            if b[0] - a[0] in (900, 1800, 3600)]
    widths = [end - start for start, end, _ in quotes
              if end is not None and end - start in (900, 1800, 3600)]
    cadence = min(gaps + widths, default=900.0)
    out = []
    for i, (start, end, price) in enumerate(quotes):
        until = start + cadence if end is None else end
        if i + 1 < len(quotes):
            until = min(until, quotes[i + 1][0])
        if until > start:
            out.append((start, until, price))
    return out


def battery_soc(entities: Sequence[Mapping[str, Any]], battery_meters: Sequence[str]) -> str | None:
    """The battery-class sensor on the same device as a battery meter."""
    devs = {e.get("device_id") for e in entities if e.get("entity_id") in battery_meters and e.get("device_id")}
    for e in entities:
        if e.get("device_id") in devs and e.get("device_class") == "battery" \
                and str(e.get("entity_id", "")).startswith("sensor."):
            return str(e["entity_id"])
    return None


def _battery_capacity(value: Any) -> float | None:
    """Energy dashboard capacities are numeric kWh, never an assumed other unit."""
    number = _num(value) if type(value) in (float, int) else None
    return number if number is not None and number > 0 else None


def _battery_devices(entities: Sequence[Mapping[str, Any]], meters: Sequence[str]) -> set[str]:
    return {str(e["device_id"]) for e in entities if e.get("entity_id") in meters and e.get("device_id")}


def _multi_battery(batteries: Sequence[Mapping[str, Any]], entities: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Pair every source separately. Never borrow another battery's state of charge."""
    units: list[dict[str, Any]] = []
    for battery in batteries:
        charge, discharge = (m if isinstance(m, str) and m else None for m in (battery.get("in"), battery.get("out")))
        meters = [m for m in (charge, discharge) if m]
        devices = _battery_devices(entities, meters)
        candidates = {str(e["entity_id"]) for e in entities
                      if e.get("device_id") in devices and e.get("device_class") == "battery"
                      and str(e.get("entity_id", "")).startswith("sensor.")}
        explicit = battery.get("soc")
        soc = (explicit if isinstance(explicit, str) and explicit.startswith("sensor.")
               else next(iter(candidates)) if explicit is None and len(devices) == len(candidates) == 1 else None)
        units.append({"in": charge, "out": discharge, "soc": soc, "capacity_kwh": _battery_capacity(battery.get("capacity_kwh"))})
    ins = [u["in"] for u in units if u["in"]]
    outs = [u["out"] for u in units if u["out"]]
    meters = ins + outs
    valid_meters = len(meters) == 2 * len(units) and len(set(meters)) == len(meters)
    capacity = sum(u["capacity_kwh"] or 0.0 for u in units)
    total = capacity if valid_meters and all(u["capacity_kwh"] is not None for u in units) and math.isfinite(capacity) else None
    socs = [u["soc"] for u in units]
    weighted = total is not None and all(socs) and len(set(socs)) == len(units)
    return _line("found", "energy_dashboard", meters=list(dict.fromkeys(meters)),
                 ins=list(dict.fromkeys(ins)), outs=list(dict.fromkeys(outs)),
                 units=units, capacity_kwh=total, entities=socs if weighted else None,
                 soc_aggregation="capacity_weighted" if weighted else "unverified")


def p1_peak(entities: Sequence[Mapping[str, Any]]) -> str | None:
    """The P1 meter's quarter-hour average demand (DSMR, HomeWizard)."""
    fallback = None
    for e in _by_platform(entities, PEAK_KEYS):
        eid = str(e["entity_id"])
        keys = PEAK_KEYS[str(e["platform"])]
        if any(k in MONTH_PEAK_KEYS and (eid.endswith(k) or e.get("translation_key") == k) for k in keys):
            return eid
        if fallback is None and any(eid.endswith(k) or e.get("translation_key") == k for k in keys):
            fallback = eid
    return fallback


def _line(status: str, source: str | None = None, **data: Any) -> dict[str, Any]:
    return {"status": status, "from": source, **{k: v for k, v in data.items() if v not in (None, [], {})}}


def detect(prefs: Mapping[str, Any] | None, entities: Sequence[Mapping[str, Any]],
           *, model: Any = None,
           overrides: Mapping[str, Any] | None = None,
           heat_pump_entities: Sequence[str] = (), faces: Faces | None = None) -> dict[str, Any]:
    """One line per input: status found / missing / not_used / override,
    where it came from and the entities. ``overrides`` (the ``energy_*``
    options) win; lines in ``energy_not_used`` are switched off by the user."""
    ov = overrides or {}
    p = from_preferences(prefs, faces)
    lines: dict[str, dict[str, Any]] = {}
    ed = "energy_dashboard"
    lines["solar"] = (_line("found", ed, entities=p["solar"], forecast_entries=p["forecast_entries"],
                           forecast_scope_ambiguous=p["forecast_scope_ambiguous"] or None)
                      if p["solar"] else _line("missing"))
    g = p["grid"]
    lines["grid"] = (_line("found", ed, imports=g["import"], exports=g["export"])
                     if g["import"] or g["export"] else _line("missing"))
    ip = g["import_price"]
    if ip and "entity" in ip:
        prov = next((e["platform"] for e in entities if e.get("entity_id") == ip["entity"]
                     and e.get("platform") in PRICE_PLATFORMS), None)
        lines["import_price"] = _line("found", ed, entity=ip["entity"], kind="dynamic" if prov else "entity",
                                      provider=PRICE_PLATFORMS.get(str(prov)) if prov else None)
    elif ip:
        lines["import_price"] = _line("found", ed, number=ip["number"], kind="fixed")
    else:
        lines["import_price"] = _line("missing")
    ep = g["export_price"]
    lines["export_price"] = (_line("found", ed, kind="fixed" if "number" in ep else "entity", **ep)
                             if ep else _line("missing" if g["export"] or p["solar"] else "not_used"))
    if len(p["battery"]) > 1:
        lines["battery"] = _multi_battery(p["battery"], entities)
    elif p["battery"]:
        b = p["battery"][0]
        meters = [m for x in p["battery"] for m in (x["in"], x["out"]) if m]
        soc = b.get("soc") or battery_soc(entities, meters)
        lines["battery"] = _line("found", ed, meters=meters, soc=soc, capacity_kwh=b.get("capacity_kwh"),
                                 ins=[x["in"] for x in p["battery"] if x["in"]],      # #641: charge meters
                                 outs=[x["out"] for x in p["battery"] if x["out"]],   # #641: discharge meters
                                 soc_from=("energy_dashboard" if b.get("soc") else "device") if soc else None)
    else:
        lines["battery"] = _line("not_used")
    lines["gas"] = (_line("found", ed, meter=p["gas"][0]["meter"], price=p["gas"][0]["price"])
                    if p["gas"] else _line("not_used"))
    peak = p1_peak(entities)
    lines["p1_peak"] = _line("found", "integration", entity=peak) if peak else _line("not_used")
    chosen = str(ov.get(CONF_WEATHER) or "")   # the forecast every engine reads (Configure -> Home profile)
    weather = chosen or next((str(e["entity_id"]) for e in entities
                              if str(e.get("entity_id", "")).startswith("weather.")), None)
    lines["weather"] = (_line("found", "home_profile" if chosen else "home_assistant", entity=weather)
                        if weather else _line("missing"))
    litres = tank_litres(model)
    lines["tank"] = (_line("found", "model_code", litres=litres, estimated=True)
                     if litres else _line("missing"))
    hp = [d for d in p["devices"] if d["entity"] in heat_pump_entities]
    lines["heat_pump_meter"] = _line("found", ed, entity=hp[0]["entity"]) if hp else _line("not_used")
    off = set(ov.get(CONF_NOT_USED) or [])
    for key in LINES:
        val = ov.get(f"energy_{key}")
        if key in off:
            lines[key] = _line("not_used", "user")
        elif key == "solar" and isinstance(val, str) and val:
            # The override replaces the meter, not the forecast linkage.
            lines[key] = _line("override", "user", entities=[val], **{
                k: lines[key].get(k) for k in ("forecast_entries", "forecast_scope_ambiguous", "forecast")
            })
        elif key == "battery" and isinstance(val, str) and val:
            # Override the charge-level sensor, not the dashboard's energy meters.
            lines[key] = {**lines[key], "status": "override", "from": "user",
                          "entity": val, "soc": val, "soc_from": "user"}
            if "units" in lines[key]:
                # A known member's sensor cannot describe the whole bank.
                members = {u["soc"] for u in lines[key]["units"]}
                override_devices = _battery_devices(entities, [val])
                matched = sum(bool(override_devices & _battery_devices(entities, [u["in"], u["out"]]))
                              for u in lines[key]["units"])
                lines[key]["soc_aggregation"] = (
                    "user" if lines[key].get("capacity_kwh") is not None and val not in members
                    and matched != 1 else "unverified")
        elif val not in (None, "", 0):
            lines[key] = _line("override", "user", **({"litres": val} if key == "tank" else {"entity": val}))
    be_price_sources.resolve(lines, entities)
    missing = [k for k in LINES if lines[k]["status"] == "missing"]
    return {"lines": lines, "missing": missing,
            "found": sum(1 for v in lines.values() if v["status"] in ("found", "override"))}


MARKS = {"found": "✓", "override": "✓", "not_used": "–", "missing": "!"}


def summary(res: Mapping[str, Any] | None) -> str:
    """One line per input for the Configure step (language-neutral marks)."""
    rows = []
    for key, ln in ((res or {}).get("lines") or {}).items():
        detail = (ln.get("entity") or ", ".join(ln.get("entities") or ln.get("imports") or ())      # all of them (#1655)
                  or ln.get("meter") or ln.get("provider") or ln.get("number") or ln.get("litres") or "")
        extra = f" ({ln['provider']})" if ln.get("provider") and detail != ln.get("provider") else ""
        rows.append(f"{MARKS.get(ln.get('status', ''), '?')} {key}: {detail}{extra}".rstrip(": "))
    return "\n".join(rows) or "-"
