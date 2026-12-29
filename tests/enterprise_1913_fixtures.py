"""Synthetic isolated Planner fixture for #1913 regressions (not a seasonal CI run)."""
from __future__ import annotations

import datetime as dt
import math
import random
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from pytest_homeassistant_custom_component.common import MockConfigEntry
from custom_components.daikin_cycle_ml import solar_tracker
from custom_components.daikin_cycle_ml.engine import day_plan as dp
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from homeassistant.helpers import entity_registry as er

UTC = dt.UTC
TZ = ZoneInfo("Europe/Brussels")
H = 3600.
STEP = 900
PRICE = "sensor.season_price"
EXPORT = "sensor.season_export"


def iso(t):
    return dt.datetime.fromtimestamp(t, UTC).isoformat()


def quarters(day):
    lo, hi = dp.day_bounds(day, TZ)
    return list(range(int(lo), int(hi), STEP))


def trajectory(day):
    """Deterministic physical reference observations and *independently issued* forecast."""
    rng = random.Random(20271229 + day.toordinal())
    doy = day.timetuple().tm_yday
    season = math.cos(2 * math.pi * (doy - 20) / 365)
    daily_mean = 11 - 9 * season + rng.gauss(0, 1.4)
    daylight = 12 - 4.1 * season
    sunrise = 12 - daylight / 2
    cloud = rng.uniform(.25, .95)
    forecast_cloud = max(.08, min(1., cloud + rng.gauss(0,.15)))
    forecast_bias = rng.gauss(0,.9)
    rows = []
    starts = quarters(day)
    for t in starts:
        loc = dt.datetime.fromtimestamp(t, TZ)
        hour = loc.hour + loc.minute / 60
        sun = max(0., math.sin(math.pi * (hour - sunrise) / daylight)) if sunrise < hour < sunrise + daylight else 0.
        temp = daily_mean + 3.2 * math.sin(2 * math.pi * (hour - 9) / 24)
        actual_t = temp + rng.gauss(0,.45)
        forecast_t = temp + forecast_bias
        pv_f = 5.2 * sun * forecast_cloud
        pv_a = max(0., 5.2 * sun * cloud * (1 + rng.gauss(0,.14)))
        # Published rates are deterministic, with occasional genuine negative import/export slots.
        rate = .14 + (.16 if 17 <= hour < 21 else 0) - (.08 if 11 <= hour < 15 else 0) + rng.uniform(-.02,.02)
        if doy % 11 == 0 and 11 <= hour < 15:
            rate = -.06 + rng.uniform(-.02,.02)
        export = .07 + (.04 if 17 <= hour < 21 else 0) - (.09 if 11 <= hour < 15 else 0)
        room = 20.5 + .18 * math.sin(2 * math.pi * (hour - 6) / 24)
        thermal = max(0., .19 * (room - actual_t) - .25) if actual_t < 15 else 0.
        cop = max(2.2, min(5.5, 3.5 + actual_t * .10))
        hp = thermal / cop
        water_reheat = 3.2 if 13 <= hour < 14 else 0.
        water = water_reheat / max(1.7, min(4.0, 2.6 + actual_t * .045))
        base = .35 + (.36 if 6.5 <= hour < 8.5 or 17 <= hour < 20.5 else 0.)
        rows.append(dict(ts=t, forecast_t=forecast_t, actual_t=actual_t, forecast_pv=pv_f, actual_pv=pv_a,
            import_rate=rate, export_rate=export, base=base, heat=hp, water=water, thermal=thermal,
            room=room, dhw_thermal=water_reheat, forecast_issue=starts[0]-60))
    return rows


def hourly(rows, field):
    parts={}
    for r in rows:
        h=r["ts"] // int(H) * int(H)
        parts.setdefault(h, []).append(r[field])
    return {h:sum(v)/len(v) for h,v in parts.items()}


def quote(rows, field, hourly_rate=False):
    if hourly_rate:
        return [{"start":iso(t),"end":iso(t+H),"value":v} for t,v in hourly(rows,field).items()]
    return [{"start":iso(r["ts"]),"end":iso(r["ts"]+STEP),"value":r[field]} for r in rows]


async def new_coord(hass, tmp_path, monkeypatch):
    await hass.config.async_set_time_zone(str(TZ))
    hass.config.currency="EUR"
    hass.config.latitude=50.85
    hass.config.longitude=4.35
    e=MockConfigEntry(domain="daikin_cycle_ml")
    e.add_to_hass(hass)
    db=CycleDB(str(tmp_path/"season.db"))
    await db.async_open()
    await db.async_initialize()
    from custom_components.daikin_cycle_ml.storage import dhw_samples
    await dhw_samples.migrate_v36(db._conn)
    reg=er.async_get(hass)
    reg.async_get_or_create("sensor","nordpool","season-price",suggested_object_id="season_price")
    reg.async_get_or_create("sensor","mqtt","season-export",suggested_object_id="season_export")
    MockConfigEntry(domain="forecast_solar",entry_id="season-pv").add_to_hass(hass)
    be=MockConfigEntry(domain="be_electricity_prices", entry_id="season-be")
    be.add_to_hass(hass)
    be_imp=reg.async_get_or_create("sensor","be_electricity_prices","season-be_current_price",
        config_entry=be,translation_key="current_price",suggested_object_id="season_be_import").entity_id
    be_exp=reg.async_get_or_create("sensor","be_electricity_prices","season-be_injection_price",
        config_entry=be,translation_key="injection_price",suggested_object_id="season_be_export").entity_id
    c=SimpleNamespace(hass=hass, db=db, entry=e, config_entry=e, options={
        "ref_indoor_c":20.5,"battery_reserve_soc":10.,"battery_charge_efficiency_pct":90.,
        "battery_target_soc":60.,"capacity_limit_kw":5.}, indoor_temp_entity="sensor.season_room",
        _heat_loss={"published":True,"ua_w_k":190.,"gains_w":250.,"turnover_c":15.},
        house_cooldown={"published":True,"capacity_kwh_k":9.},
        _expect_models={"cop":{str(t):{"cop":max(2.2,min(5.5,3.5+t*.10))} for t in range(-20,32,2)}},
        dhw_present=True, dhw_usage={"litres":230.,"standing_loss_k_per_h":.15,"tank_c":47.,"hp_max_tank_c":52.},
        solar_plan={}, data=None, weather={})
    c.be_imp,c.be_exp=be_imp,be_exp
    c.room_state=20.5
    c._weather_aligned=lambda now, **_: c.weather
    battery={"status":"found","soc":"sensor.season_soc","capacity_kwh":10.,"ins":["sensor.season_in"],"outs":["sensor.season_out"]}
    c.energy_setup={"lines":{"import_price":{"entity":PRICE}, "export_price":{"entity":EXPORT},
        "solar":{"forecast_entries":["season-pv"]},"battery":battery}}
    from homeassistant.components.energy import websocket_api
    async def fs(hass,eid):
        return {"wh_hours":c.pv}
    async def platforms(hass):
        return {"forecast_solar":fs}
    monkeypatch.setattr(websocket_api,"async_get_energy_platforms",platforms)
    # The forecast transport is synthetic, actual parser/cache/optimizer unmodified.
    monkeypatch.setattr(solar_tracker,"meters",lambda *_: {"hp":["sensor.season_hp"]})
    import copy
    c._charge_advice_sources=solar_tracker.charge_source_receipt(hass,{"hp":["sensor.season_hp"]},copy.deepcopy(battery))
    # No controller configured / zero HA writes. Use only sensor state publication.
    return c


def publish(hass,c,day,current,next_rows,now,fault, *, be=False):
    use_hour=(day.toordinal()%2==0)
    today=quote(current,"import_rate",use_hour)
    tomorrow=quote(next_rows,"import_rate",use_hour)
    current_quote=next((x["value"] for x in today if dt.datetime.fromisoformat(x["start"]).timestamp()<=now<dt.datetime.fromisoformat(x["end"]).timestamp()),None)
    if fault=="missing":
        today.pop(len(today)//2)
    if fault=="duplicate":
        item=today[len(today)//2].copy()
        item["value"] += .22
        today.append(item)
    if fault=="unavailable":
        current_quote="unavailable"
    if be:
        c.energy_setup["lines"]["import_price"]={"entity":c.be_imp,"provider_domain":"be_electricity_prices","all_in":True}
        c.energy_setup["lines"]["export_price"]={"entity":c.be_exp,"provider_domain":"be_electricity_prices"}
        def convert(rows,key):
            return [{"start":dt.datetime.fromisoformat(r["start"]).astimezone(TZ).isoformat(),key:r["value"]} for r in rows]
        attrs={"unit_of_measurement":"EUR/kWh","snapshot_stale":fault=="stale",
               "today":convert(today,"all_in"),"tomorrow":convert(tomorrow,"all_in")}
        hass.states.async_set(c.be_imp,str(current_quote),attrs)
        exp_today=quote(current,"export_rate",use_hour); exp_next=quote(next_rows,"export_rate",use_hour)
        exp=next(r["value"] for r in exp_today if dt.datetime.fromisoformat(r["start"]).timestamp()<=now<dt.datetime.fromisoformat(r["end"]).timestamp())
        hass.states.async_set(c.be_exp,str(exp),{"unit_of_measurement":"EUR/kWh",
             "today":convert(exp_today,"injection"),"tomorrow":convert(exp_next,"injection")})
    else:
        c.energy_setup["lines"]["import_price"]={"entity":PRICE}
        c.energy_setup["lines"]["export_price"]={"entity":EXPORT}
        hass.states.async_set(PRICE,str(current_quote),{"unit_of_measurement":"EUR/kWh","raw_today":today,"raw_tomorrow":tomorrow})
        hass.states.async_set(EXPORT,str(.05),{"unit_of_measurement":"EUR/kWh"})

    hass.states.async_set("sensor.season_room",str(c.room_state),{"unit_of_measurement":"°C"})
    hass.states.async_set("sensor.season_soc","20",{"unit_of_measurement":"%"})
    c.pv={iso(t):p*1000 for t,p in hourly(current+next_rows,"forecast_pv").items()}
    if fault=="missing_pv":
        c.pv={}
    wrows=[{"ts":t,"t":v,"cloud":50.,"received_ts":now} for t,v in hourly(current+next_rows,"forecast_t").items()]
    if fault=="missing_weather":
        wrows=[x for x in wrows if x["ts"]<now+5*H]
    c.weather={"entity":"weather.season","ts":now,"ok_ts":now,"rows":wrows,"cache_status":{"status":"fresh"}}
    c.dhw_schedule={"ts":now,"reheats":[{"weekday":"daily","time_s":13*3600}],"source":"schedule",
        "current":{"enabled":True},"legionella":{"status":"off"},"heat_kwh":3.2,"learned_kw":3.2,
        "learned_cop":{"a":2.6,"b":.045,"t_min":-10.,"t_max":30.},
        "cop_model":{"a":2.6,"b":.045,"t_min":-10.,"t_max":30.},"next_day":[{"kwh":3.2}]}
    c.solar_plan={"ts":now,"battery":{"max_charge_kw":2.0},"charge_base_load":{"workday":[.4]*24,"weekend":[.4]*24}}
    return today,tomorrow
