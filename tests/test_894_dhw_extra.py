"""One-off Hot Water previews exercise the HA service without device writes."""
from __future__ import annotations

import time
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.const import ATTR_DEFROST_OPERATION, DOMAIN
from custom_components.daikin_cycle_ml.dhw_usage import DhwUsage
from custom_components.daikin_cycle_ml.engine import dhw_extra as extra
from custom_components.daikin_cycle_ml.services import async_register_services


def _preview(**over):
    base = dict(now=0.0, tank_c=42.0, litres=230.0, loss_kph=0.2, max_c=56.0,
                draws=[(5 * extra.HOUR, 0.1)], native_ts=None,
                cop_at=lambda at: 4.0 if at // extra.HOUR in (2, 3) else 2.0, spare_kw={})
    return extra.preview(**{**base, **over})


def test_solar_uses_one_fully_covered_slot_after_house_and_battery():
    res = _preview(spare_kw={extra.HOUR: 4.0})
    assert res["reason"] == "solar" and res["start_ts"] == extra.HOUR
    assert res["target_c"] <= 56.0 and res["ready_by_ts"] == 5 * extra.HOUR
    assert _preview(spare_kw={0: 0.1, 2 * extra.HOUR: 0.0})["reason"] == "cop"


def test_cop_winter_fallback_deadline_and_reserve():
    assert _preview()["reason"] == "cop"
    assert 1.5 * extra.HOUR <= _preview()["start_ts"] < 3.5 * extra.HOUR
    assert _preview(cop_at=lambda _: None)["reason"] == "first_safe"
    assert _preview(native_ts=3 * extra.HOUR)["reason"] == "native_reheat"
    assert _preview(draws=[(1200, 0.1)])["reason"] == "need_soon"
    assert _preview(tank_c=57)["reason"] == "enough_reserve"
    assert _preview(tank_c=57, draws=[(1200, 0.1)])["reason"] == "enough_reserve"
    assert _preview(tank_c=57, native_ts=3 * extra.HOUR)["reason"] == "enough_reserve"
    assert _preview(max_c=41.0)["reason"] == "target_limit"
    assert _preview(max_c=49.9, loss_kph=1.0)["reason"] == "target_limit"
    assert _preview(cop_at=lambda _: float("nan"))["reason"] == "first_safe"


def test_solar_requires_trusted_inputs_and_full_hour():
    plan = {"ts": 1800, "bias_used": True, "plan": {
        "base_src": "learned", "rows": [{"ts": 0, "spare": 5}, {"ts": 3600, "spare": 2}],
        "battery_short_kwh": 0,
    }}
    assert extra.surplus(plan, 2400, battery_configured=False) == {3600: 2}
    assert extra.surplus(plan, 2400, battery_configured=True) == {}
    assert extra.surplus({**plan, "battery": {"capacity_kwh": 4}, "soc": 100}, 2400,
                         battery_configured=True) == {3600: 2}
    assert extra.surplus(plan, 5600, battery_configured=False) == {}
    assert extra.surplus({**plan, "bias_used": False}, 2400, battery_configured=False) == {}


@pytest.mark.asyncio
async def test_real_ha_service_is_scoped_and_cannot_queue_or_dispatch(hass, hass_admin_user, hass_read_only_user):
    now = time.time()
    coord = SimpleNamespace(
        dhw_present=True, dhw_usage={"hp_max_tank_c": 54.0, "standing_loss_k_per_h": 0.15},
        options={"energy_tank": 230.0}, data=SimpleNamespace(attrs={}),
        _weather={"ok_ts": now, "rows": []}, dhw_schedule={},
    )
    coord.dhw_tank = DhwUsage(hass, coord)
    entry = MockConfigEntry(domain=DOMAIN, entry_id="correct")
    entry.add_to_hass(hass)
    entry.runtime_data = coord
    wrong = MockConfigEntry(domain="other", entry_id="wrong")
    wrong.add_to_hass(hass)
    wrong.runtime_data = coord
    await async_register_services(hass)

    async def request(entry_id, user_id=hass_admin_user.id):
        return await hass.services.async_call(DOMAIN, "request_dhw_boost", {"entry_id": entry_id},
                                             blocking=True, return_response=True, context=Context(user_id=user_id))

    with pytest.raises(Unauthorized):
        await request("correct", hass_read_only_user.id)
    with pytest.raises(Unauthorized):
        await request("correct", None)

    tracker = coord.dhw_tank
    with patch.object(tracker, "_tank_measurement", return_value=(43.0, now)), \
            patch.object(tracker, "setpoint", return_value=(53.0, "espaltherma")), \
            patch("custom_components.daikin_cycle_ml.engine.dhw_comfort._draws", return_value=([], 0)):
        result = await request("correct")
        assert result["state"] == "preview"
        assert result["act_blocked"] == "ownership_unavailable"
        assert result["can_preview"] is True and result["can_request"] is result["can_cancel"] is False
        assert (await request("correct"))["state"] == "preview"
        coord.data.attrs[ATTR_DEFROST_OPERATION] = "on"
        assert (await request("correct"))["reason"] == "defrost"

    assert (await request("correct"))["reason"] == "tank_stale"
    assert not hass.services.has_service(DOMAIN, "cancel_dhw_boost")
    assert coord.dhw_usage == {"hp_max_tank_c": 54.0, "standing_loss_k_per_h": 0.15}
    with pytest.raises(HomeAssistantError):
        await request("wrong")
    coord.dhw_present = False
    assert (await request("correct"))["reason"] == "no_tank"


def test_monitor_validates_measured_cop_history_and_live_guards(hass):
    import datetime as dt
    from homeassistant.util import dt as dt_util

    from custom_components.daikin_cycle_ml.const import ATTR_DHW_TANK_TEMP, MODE_DHW

    now = dt.datetime(2026, 12, 14, 8, tzinfo=dt.UTC).timestamp()
    H = extra.HOUR
    c = SimpleNamespace(
        dhw_present=True, dhw_usage={"hp_max_tank_c": 55.0, "standing_loss_k_per_h": 0.1},
        options={"energy_tank": 230.0}, data=SimpleNamespace(attrs={ATTR_DHW_TANK_TEMP: 44.0}),
        dhw_schedule={"ts": now, "source": "schedule",
                      "reheats": [{"weekday": "daily", "time_s": 18 * H}],
                      "cop_model": {"t_min": 2.0, "t_max": 8.0, "a": 2.0, "b": 0.25}},
        _weather={"ok_ts": now, "rows": [{"ts": now+i*H, "t": t}
                                             for i, t in enumerate([-3, 5, 7, 7, 6, 5, 4])]},
    )
    monitor = DhwUsage(hass, c)
    with patch.object(dt_util, "DEFAULT_TIME_ZONE", dt.UTC), \
            patch.object(monitor, "_tank_measurement", return_value=(44.0, now)), \
            patch.object(monitor, "setpoint", return_value=(53.0, "espaltherma")):
        assert monitor.extra_boost_preview(now)["reason"] == "learning_pattern"
        monitor.profile = {"ready": True, "quiet_weekdays": {"monday": 3}}
        assert monitor.extra_boost_preview(now)["reason"] == "cop"
        with patch.object(monitor, "setpoint", return_value=(53.0, "observed")):
            assert monitor.extra_boost_preview(now)["reason"] == "model_incomplete"
        c._weather["ok_ts"] = now - 4*H
        assert monitor.extra_boost_preview(now)["reason"] == "first_safe"
        c._weather["ok_ts"] = now
        c._weather["rows"] = []
        assert monitor.extra_boost_preview(now)["reason"] == "first_safe"
        c.data.state, c.data.mode = "running", MODE_DHW
        assert monitor.extra_boost_preview(now)["reason"] == "dhw_running"
        monitor.refresh(now)
        assert c.dhw_usage["extra_boost"]["can_preview"]
    with patch.object(monitor, "_tank_measurement", return_value=(100.0, now)):
        assert monitor.extra_boost_preview(now)["reason"] == "tank_stale"


def test_preview_handles_target_rounding_and_partial_solar_coverage():
    required_at_deadline = 40 + 2.1 / (extra.tank.kwh(1.0, 230.0) * extra.comfort.USABLE_SHARE)
    assert _preview(max_c=required_at_deadline + 0.04, loss_kph=1.0)["reason"] == "target_limit"
    # Earliest candidate with good COP straddles two hours; only one has solar.
    assert _preview(cop_at=lambda t: 4.0 if t == 2*extra.HOUR else None,
                    spare_kw={extra.HOUR: 4.0})["reason"] == "cop"
    assert _preview(cop_at=lambda t: 4.0 if t == 2*extra.HOUR else None,
                    spare_kw={extra.HOUR: 4.0, 2*extra.HOUR: 4.0})["reason"] == "solar"
