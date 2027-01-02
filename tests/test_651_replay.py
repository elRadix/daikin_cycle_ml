"""Four weeks of simulated R5T readings through HA, SQLite, planning and reversible RAM control."""

from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml import native_actions, native_routes
from custom_components.daikin_cycle_ml.const import ATTR_DEFROST_OPERATION, ATTR_DHW_TANK_TEMP
from custom_components.daikin_cycle_ml.engine.dhw_tank import HEATER, HEATER_OFF_PROVEN, HEATING, OBSERVED
from custom_components.daikin_cycle_ml.storage import dhw_samples
from homeassistant.core import State
from homeassistant.helpers import entity_registry as er
from tests.test_574_blueprint_support import SRC, _setup
from tests.test_642_dhw_schedule import ONECTA, _with_onecta
from tests.test_651_dhw_profile import MON, _weeks
from tests.test_1355_routes import HOT, standalone_site

H = 3600


@pytest.mark.parametrize("old", [52, 55, 57])
async def test_real_learning_path(hass, tmp_path, old, monkeypatch):
    await hass.config.async_set_time_zone("UTC")
    e = await _setup(hass, options={"compressor_rps_threshold": 3, "energy_tank": 230})
    c = e.runtime_data
    tank = c.dhw_tank
    start = MON + 28 * 86400
    now = start + 5 * H
    samples = [(ts, temp + 8, flags | OBSERVED | (HEATER_OFF_PROVEN if flags & HEATING else 0)) for ts, temp, flags in _weeks(4)]
    conn = tank._conn()
    await dhw_samples.insert(conn, samples)
    # Synthetic independent live 60°C reading during auxiliary heat, not a held/legacy row.
    await dhw_samples.insert(conn, [(now - 2 * 86400, 60, HEATING | HEATER | OBSERVED)])
    # #1530: 3.6 kWh a reheat is what this tank gains (draws 2.4 + loss 1.1); draws are sized by it.
    for i in range(25):
        t = start - (i + 1) * 86400 + H
        await conn.execute(
            "INSERT INTO cycles (start_ts,end_ts,duration_s,mode,thermal_kw_avg,cop_avg,outdoor_temp,buh_used) VALUES (?,?,3600,'dhw',3.6,3.2,5.0,0)",
            (t, t + H),
        )
    await conn.commit()
    raw = deepcopy(ONECTA)
    heater = er.async_get(hass).async_get_or_create(
        "water_heater", "daikin_onecta", "test", suggested_object_id="altherma"
    )
    hass.states.async_set(heater.entity_id, "auto")
    for day in raw[heater.entity_id]["schedule"]["value"]["modes"]["heating"]["schedules"][
        "scheduleWaterTank1"
    ]["actions"].values():
        day["12:00:00"] = {"domesticHotWaterTemperature": "comfort"}
    await _with_onecta(hass, raw)
    # Positive dispatch fixture explicitly establishes a disabled native timer.
    monkeypatch.setattr("custom_components.daikin_cycle_ml.dhw_usage.dhw_target.hygiene_fields",
                        lambda *_: {"2-01": {"value": 0}})
    c._weather = {"ok_ts": now, "rows": [{"ts": start + h * H, "t": 5} for h in range(48)]}
    c.day_plan = {"ts": now, "price": [{"ts": start + h * H, "v": 0.30} for h in range(24)]}
    c.data = SimpleNamespace(
        attrs={ATTR_DHW_TANK_TEMP: 48.0, "DHW setpoint": old},
        source_entity_ids=(SRC,),
        last_success_ts=now,
        last_sample_ts=now,
        state="idle",
        mode="heating",
    )
    hass.states.async_set(SRC, "Online", c.data.attrs, timestamp=now)
    tank.cache = await dhw_samples.fetch(conn, now - 7 * 86400)
    await tank.async_sample(now)
    await tank.async_learn(now)
    await tank.async_judge_schedule(now)
    tank.refresh(now)
    u = c.dhw_usage
    slot = u["comfort_plan"]["learned_window"]
    assert u["profile"]["days"] == 28
    assert slot and slot["target_c"] == 55
    site = await standalone_site(hass, tmp_path, HOT, "target", "act", strategy="learned")
    site.now = now
    base = site.live.conditions
    cnd = replace(base, frame=replace(base.frame, observed=now), readings=(old,), slot=None)
    target = State(cnd.targets[0], str(old), {"min": 30, "max": 60, "step": 1})

    def scan():
        return native_routes.window(site.item, cnd, {}, target, site.now, 100, c)

    if old == slot["target_c"]:
        assert await site.run(conditions=scan()) == "idle" and not site.calls
        return
    assert await site.run(conditions=scan()) == "sending"
    site.observe()
    assert await site.run() == "confirmed"
    cnd = site.live.conditions
    site.now = now + 60
    c.data.last_success_ts = site.now
    c.data.last_sample_ts = site.now
    c.data.attrs[ATTR_DHW_TANK_TEMP] = 48.1
    c.data.state = "running"
    c.data.mode = "dhw"
    hass.states.async_set(SRC, "Online", c.data.attrs, timestamp=site.now)
    await tank.async_sample(site.now)
    assert c.dhw_usage["comfort_plan"]["status"] == "low"
    active = scan()
    assert active.slot and not active.reserve_clear
    assert native_actions.plan(site.item, active, site.now) == ()
    assert await site.run(conditions=active) == "holding"
    c.dhw_usage["comfort_plan"]["until_ts"] = site.now + 10
    assert not scan().slot
    c.data.attrs[ATTR_DEFROST_OPERATION] = True
    tank.refresh(site.now)
    cnd = site.live.conditions
    assert scan().slot is None
    assert await site.run(conditions=scan(), return_due=True) == "returning"
    site.observe()
    assert await site.run() == "confirmed"
    assert site.live.conditions.readings == (old,)
