"""Shadow estimates never supply the published planning inputs."""
import datetime as dt

import pytest

from custom_components.daikin_cycle_ml.engine import room_shadow as rs
from custom_components.daikin_cycle_ml.engine.day_plan import _house_waiting

H = 3600


def scenario(step=H, ventilation=None):
    runs, rooms, outdoor = [], {}, {}
    for day in (0, 1, 2, 100, 200):
        start = (day * 24 + 21) * H
        runs.extend([(start - H, start, None), (start + 5 * H, start + 10 * H, 5)])
        for k in range(0, 10 * H, step):
            rooms[start + k] = 20 + abs(k / H - 5) * 0.1
            outdoor[start + k] = 5
    return rs.analyse(runs, rooms, outdoor, dt.UTC, 204 * 86400, 200, 500, step, ventilation)


@pytest.mark.parametrize("step", [300, 900, 3600])
def test_comparison_is_not_permission(step):
    result = scenario(step)
    periods = result["periods"]
    assert [r["nights"] for r in periods.values()] == [1, 2, 5]
    assert periods["365"]["difference_pct"] is not None
    assert result["validation"]["1"]["n"] == 2
    assert result["validation"]["12"]["mae_c"] is None
    assert "published" not in result
    assert _house_waiting(dict(room_c=20, target_c=21, fit=dict(published=True, ua_w_k=200),
                               cooldown=dict(published=False, comparison=result))) == "cooldown_learning"


def test_unconfirmed_ventilation():
    result = scenario(300, {})
    assert result["reasons"]["ventilation"] == 10
    assert not result["periods"]["365"]["nights"]


@pytest.mark.parametrize(("values", "reason"), [
    ([21, 20.9], "short"), ([21, 20.8, 21], "disturbed"),
    ([21, 21, 20.95], "small_change"), ([7, 6.8, 6.6], "small_delta")
])
def test_rejections(values, reason):
    assert rs.inspect_window(list(enumerate(values)), lambda _: 5) == (reason, None)


def test_missing():
    points = [(0, 21), (H, 20.8), (2 * H, 20.6)]
    assert rs.inspect_window(points, lambda _: None)[0] == "outdoor_missing"
    assert rs.inspect_window([*points, (4 * H, 20)], lambda _: 5)[0] == "gap"



async def test_real_db_and_recorder_binding(hass, monkeypatch):
    from custom_components.daikin_cycle_ml import room_comparison
    from homeassistant.components.recorder import statistics
    from homeassistant.helpers import recorder
    from tests.test_639_savings import _with_history

    c = await _with_history(hass)
    c.indoor_temp_entity = "sensor.study"
    c.options = {"outdoor_sensor_entity": "sensor.outdoor"}
    conn = c.db._require()
    monkeypatch.setattr(hass.config, "latitude", 51.0)
    monkeypatch.setattr(hass.config, "longitude", 4.5)
    now = dt.datetime(2026, 12, 10, tzinfo=dt.UTC).timestamp()
    night = now - 27 * H
    for start in [night - H, night + 6 * H]:
        await conn.execute("INSERT INTO cycles(start_ts,end_ts,duration_s,mode) VALUES(?,?,?,?)",
                           (start, start + H, H, "heating"))
    await conn.commit()

    def stats(hass, start, end, ids, period, units, types):
        assert ids == {"sensor.study", "sensor.outdoor"}
        step = H if period == "hour" else 300
        return {key: [{"start": night + k, "mean": 5 if key == "sensor.outdoor" else 21 - k / H * 0.1}
                      for k in range(0, 6 * H, step)] for key in ids}

    monkeypatch.setattr(statistics, "statistics_during_period", stats)
    monkeypatch.setattr(recorder, "get_instance", lambda _: hass)
    monkeypatch.setattr(hass.config, "components", hass.config.components | {"recorder"})
    data = await room_comparison.collect(hass, c, conn, now, dt.UTC, 200, 500)
    for period in ("hour", "5minute"):
        assert data[period]["periods"]["60"]["nights"] == 1, data[period]
        assert data[period]["window_contacts_bound"] is False
    c.options["indoor_temp_sensor"] = "sensor.other"
    assert await room_comparison.collect(hass, c, conn, now, dt.UTC, 200, 500) == {"status": "room_binding"}


def test_long_winter_holdout():
    runs, rooms, outdoor = [], {}, {}
    for day in range(4):
        start = (day * 24 + 17) * H
        runs.extend([(start - H, start, None), (start + 15 * H, start + 16 * H, None)])
        for k in range(15):
            rooms[start + k * H] = 22 - k * 0.1
            outdoor[start + k * H] = 5
    for light, count in [(set(), 1), ({(3 * 24 + 19) * H}, 0)]:
        result = rs.analyse(runs, rooms, outdoor, dt.UTC, 5 * 86400, 200, 500, sun=light)
        assert result["validation"]["12"]["n"] == count
        assert result["periods"]["60"]["nights"] == 4


def test_rejected_intervals():
    start = H * 21
    outside = dict.fromkeys(range(start, start + 6 * H, H), 5)
    room = {t: 20 + (t - start) / H * 0.2 for t in outside}
    room[start] = float("nan")
    runs = [(start, start + 6 * H, 1)]

    def reason(values, ua=200, sun=None):
        return rs.analyse(runs, values, outside, dt.UTC, 30 * H, ua, 0, sun=sun)["reasons"]

    assert reason(room) == {"energy_balance": 1}
    assert reason(room, None) == {"heat_loss_missing": 1}
    assert reason(room, sun={start + H}) == {"sunlight": 1}
    del room[start + 3 * H]
    assert reason(room) == {"gap": 1}
    runs[0] = (start, start + H, 1)
    assert reason(room) == {"short_span": 1}
    assert rs.inspect_window([(0, 30), (H, 20), (2 * H, 10)], lambda _: 5)[0] == "implausible"


async def test_window_area_and_contact_intervals(hass, monkeypatch):
    from custom_components.daikin_cycle_ml.room_context import contacts, exclusions
    from homeassistant.components.recorder import history
    from homeassistant.core import State
    from homeassistant.helpers import area_registry as ar
    from homeassistant.helpers import entity_registry as er

    area = ar.async_get(hass).async_create("Office")
    registry = er.async_get(hass)
    for name in ("room", "office", "other", "motion"):
        domain = "sensor" if name == "room" else "binary_sensor"
        entity = registry.async_get_or_create(domain, "test", name, suggested_object_id=name)
        if name != "other":
            registry.async_update_entity(entity.entity_id, area_id=area.id)
        hass.states.async_set(entity.entity_id, "off", {"device_class": "motion" if name == "motion" else "window"})
    ids = contacts(hass, "sensor.room")
    assert ids == ["binary_sensor.office"]
    start = dt.datetime(2026, 12, 12, tzinfo=dt.UTC)
    t = start.timestamp()
    states = [State(ids[0], "off", last_updated=start),
              State(ids[0], "on", last_updated=start + dt.timedelta(minutes=75))]
    monkeypatch.setattr(history, "get_significant_states", lambda *a, **k: {ids[0]: states})
    points = dict.fromkeys([t - H, t, t + H, t + 2 * H], 20)
    _, mask = exclusions(hass, ids, start, start + dt.timedelta(hours=3), points, H)
    assert mask == {t - H: 1, t: 0, t + H: 1, t + 2 * H: 1}


async def test_missing_history_never_reuses_previous_nights(hass, monkeypatch):
    from custom_components.daikin_cycle_ml import cooldown_learner as cl
    from custom_components.daikin_cycle_ml import room_comparison
    from homeassistant.components.recorder import statistics
    from homeassistant.helpers import recorder
    from tests.test_639_savings import _now, _with_history

    c = await _with_history(hass)
    conn = c.db._require()
    await c.db.async_set_model_state(cl.STATE_KEY, {"nights": 6, "published": True})
    c.indoor_temp_entity = None
    for _ in range(2):
        result = await cl.async_update(hass, c, conn, by_day={}, tz=dt.UTC, now=_now())
        assert not result["published"] and result["previous_nights"] == 6 and result["nights"] == 0
    c.indoor_temp_entity = "sensor.office"
    c.options = {"outdoor_sensor_entity": "sensor.outdoor"}
    monkeypatch.setattr(statistics, "statistics_during_period", lambda *a: {})
    monkeypatch.setattr(recorder, "get_instance", lambda _: hass)
    monkeypatch.setattr(hass.config, "components", hass.config.components | {"recorder"})
    data = await room_comparison.collect(hass, c, conn, _now(), dt.UTC, 200, 500)
    assert data["hour"]["status"] == data["5minute"]["status"] == "missing"


async def test_optional_comparison_failure_is_contained(monkeypatch, caplog):
    from custom_components.daikin_cycle_ml import room_comparison

    async def unavailable(*args):
        raise RuntimeError("recorder offline")

    monkeypatch.setattr(room_comparison, "collect", unavailable)
    assert await room_comparison.diagnostic() == {"status": "unavailable"}
    assert "Optional room comparison unavailable" in caplog.text
