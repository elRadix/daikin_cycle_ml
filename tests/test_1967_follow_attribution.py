"""Tank-follow counts only a fresh observed setpoint, not an attempted write."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace as NS
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml import dhw_follow as df
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from tests.test_1614_tank_target import heat_pump  # noqa: F401
from tests.test_1957_follow_advice import DAY, NUMBER, RUN, Tank

READING = "sensor.follow_dhw_setpoint"


async def _tick(tank: Tank, follow: Any, now: float) -> None:
    # Preserve the individual deliberately wrong/stale readback reports;
    # only the observed tank activity and test clock advance here.
    tank.live(now)
    await follow.async_tick(now)


def _setup(tank: Tank) -> None:
    c = tank.coordinator
    c.dhw_usage |= {"litres": 230, "hp_max_tank_c": 55.4, "hp_max_proven_tank_c": 55.4, "standing_loss_k_per_h": 0.2, "standing_loss_tank_c": 40}
    c.control = NS(native=NS(status={"requested_modes": {"solar_boost": "act"}, "function_modes": {"solar_boost": "act"}}))
    c.solar_plan = {"ts": RUN - 660, "plan": {"base_src": "learned", "rows": [{"ts": RUN, "spare": 3.0}, {"ts": RUN + 3600, "spare": 3.0}]}}
    tank.cache = []


@pytest.mark.parametrize("metric", ["solar", "loss"])
@pytest.mark.parametrize("kind", ["rejected", "unconfirmed", "confirmed", "equal", "equal_retained", "equal_no_source", "equal_contradictory", "equal_missing", "equal_unavailable", "equal_future", "equal_future_control", "retained", "wrong_route", "late", "rollback", "not_sent", "optimistic", "contradictory", "missing", "future", "no_source", "pre_command", "pre_control", "future_control", "missing_receipt", "rebound"])
async def test_attempt_is_not_a_solar_or_standing_loss_receipt(hass: Any, freezer: Any, heat_pump: Any, kind: str, metric: str) -> None:  # noqa: F811
    await hass.config.async_set_time_zone("UTC")
    freezer.move_to(dt.datetime.fromtimestamp(RUN - 600, dt.UTC))
    tank = Tank(hass)
    tank.bind_v2(heat_pump, freezer)
    _setup(tank)
    if kind.startswith("equal"):
        tank.hold(55, **({"retained": True} if kind == "equal_retained" else {}))
        if kind == "equal":
            tank.readback(55)
            tank.tank_attrs = {"DHW setpoint": 55}
        elif kind == "equal_no_source":
            hass.states.async_remove(READING)
        elif kind == "equal_missing":
            hass.states.async_remove(READING)
        elif kind == "equal_unavailable":
            hass.states.async_set(READING, "unavailable")
        elif kind == "equal_future":
            hass.states.async_set(READING, "55", {"unit_of_measurement": "°C"}, timestamp=RUN - 570)
        elif kind == "equal_future_control":
            hass.states.async_set(NUMBER, "55", timestamp=RUN - 570)
    calls = async_mock_service(hass, "number", "set_value", raise_exception=HomeAssistantError("denied") if kind == "rejected" else None)
    f = tank.follow
    assert await f.turn(True, tank.found)
    await _tick(tank, f, RUN - 600)
    assert len(calls) == (0 if kind.startswith("equal") else 1)
    if kind == "missing_receipt":
        await f._save(pending={k: v for k, v in (f.state.get("pending") or {}).items() if k != "receipt"})
    if kind == "not_sent":
        # Crash after durable intent but before a successful setter receipt.
        await f._save(pending={**(f.state.get("pending") or {}), "sent": False})
    if not kind.startswith("equal") and kind not in ("rejected", "unconfirmed", "late"):
        moment = RUN - 700 if kind == "rollback" else RUN - 300
        freezer.move_to(dt.datetime.fromtimestamp(moment, dt.UTC))
        tank.hold(55, **({"retained": True} if kind == "retained" else {}))
        if kind == "pre_control":
            hass.states.async_set(NUMBER, "55", timestamp=RUN - 600)
        elif kind == "future_control":
            hass.states.async_set(NUMBER, "55", timestamp=moment + 30)
        if kind == "wrong_route":
            assert tank.found
            tank.found["route"] = "onecta"
            hass.states.async_set(NUMBER, "55", {"temperature": 55})
        if kind == "contradictory":
            tank.readback(48)
        elif kind == "missing":
            hass.states.async_remove(READING)
        elif kind == "rebound":
            er.async_get(hass).async_update_entity(READING, new_entity_id="sensor.renamed_dhw_setpoint")
            hass.states.async_set("sensor.renamed_dhw_setpoint", "55", {"unit_of_measurement": "°C"})
        elif kind == "future":
            hass.states.async_set(READING, "55", {"unit_of_measurement": "°C"}, timestamp=moment + 30)
        elif kind == "pre_command":
            hass.states.async_set(READING, "55", {"unit_of_measurement": "°C"}, timestamp=RUN - 601)
        elif kind == "no_source":
            hass.states.async_remove(READING)
        elif kind != "optimistic":
            tank.readback(55)
        # Fresh report after restart must be accepted only for the same source.
        f = tank.follow = df.Follow(tank)
        await f.async_load()
        await _tick(tank, f, moment)
    freezer.move_to(dt.datetime.fromtimestamp(RUN + 60, dt.UTC))
    if kind in ("future", "future_control"):
        # Catching up to the impossible future timestamp cannot revive attribution.
        await _tick(tank, f, RUN + 60)
        assert f.state["pending"] is None
    if kind == "late":
        # Still the original reading until after midnight.
        await _tick(tank, f, RUN + 60)
    if metric == "solar":
        assert f.public(tank.found, RUN + 60)["sun"] == (
            {"runs": 1, "solar_kwh": 1.3} if kind in ("confirmed", "equal") else {"runs": 0, "solar_kwh": 0}
        )
    tank.next(None)
    _setup(tank)
    freezer.move_to(dt.datetime.fromtimestamp(RUN + DAY, dt.UTC))
    if kind == "late":
        tank.hold(55)
    await _tick(tank, f, RUN + DAY)
    # #2032: the confirmed hold is given back, although its unchanged value was last reported a day ago.
    assert [c.data["value"] for c in calls] == ([] if kind.startswith("equal") else [55., 51.] if kind == "confirmed" else [55.])
    loss = f.state["days"]["2026-01-12"]
    if metric == "loss":
        assert loss == pytest.approx(-0.128 if kind in ("confirmed", "equal") else 0.0, abs=0.001)

async def test_late_same_day_observation_starts_model_at_readback(hass: Any, freezer: Any, heat_pump: Any) -> None:  # noqa: F811
    await hass.config.async_set_time_zone("UTC")
    freezer.move_to(dt.datetime.fromtimestamp(RUN - 600, dt.UTC))
    tank = Tank(hass)
    tank.bind_v2(heat_pump, freezer)
    _setup(tank)
    f = tank.follow
    calls = async_mock_service(hass, "number", "set_value")
    assert await f.turn(True, tank.found)
    await _tick(tank, f, RUN - 600)
    # A returned service without fresh held state is not confirmation.
    freezer.move_to(dt.datetime.fromtimestamp(RUN + 60, dt.UTC))
    await _tick(tank, f, RUN + 60)
    assert f.public(tank.found, RUN + 60)["sun"] == {"runs": 0, "solar_kwh": 0}
    late = RUN + 3600
    freezer.move_to(dt.datetime.fromtimestamp(late, dt.UTC))
    tank.hold(55)
    tank.readback(55)
    await _tick(tank, f, late)
    assert f.state["log"][-1]["ts"] == late
    assert f.public(tank.found, late)["sun"] == {"runs": 1, "solar_kwh": 1.3}
    tank.next(None)
    _setup(tank)
    freezer.move_to(dt.datetime.fromtimestamp(RUN + DAY, dt.UTC))
    await _tick(tank, f, RUN + DAY)
    assert f.state["days"]["2026-01-12"] == pytest.approx(-0.117, abs=0.001)
    assert [c.data["value"] for c in calls] == [55., 51.]       # #2032: and the hold is given back


async def test_pending_user_override_does_not_change_frozen_history(hass: Any, freezer: Any, heat_pump: Any) -> None:  # noqa: F811
    await hass.config.async_set_time_zone("UTC")
    freezer.move_to(dt.datetime.fromtimestamp(RUN - 600, dt.UTC))
    tank = Tank(hass)
    tank.bind_v2(heat_pump, freezer)
    _setup(tank)
    f = tank.follow
    calls = async_mock_service(hass, "number", "set_value")
    assert await f.turn(True, tank.found)
    await f._save(log=[{"ts": RUN - DAY, "c": 50.0, "base": 51.0, "sun_kwh": 0.0}, *f.state["log"]],
                  days={"2026-01-11": 0.321})
    await _tick(tank, f, RUN - 600)
    await f.choose(55)
    freezer.move_to(dt.datetime.fromtimestamp(RUN - 300, dt.UTC))
    tank.hold(55)
    f = tank.follow = df.Follow(tank)
    await f.async_load()
    await _tick(tank, f, RUN - 300)
    assert f.state["pending"] is None
    assert f.public(tank.found, RUN + 60)["sun"] == {"runs": 0, "solar_kwh": 0}
    assert f.state["days"]["2026-01-11"] == 0.321 and len(calls) == 1

async def test_user_toggle_during_setter_preserves_only_owned_return(hass: Any, freezer: Any, heat_pump: Any) -> None:  # noqa: F811
    await hass.config.async_set_time_zone("UTC")
    freezer.move_to(dt.datetime.fromtimestamp(RUN - 600, dt.UTC))
    tank = Tank(hass)
    tank.bind_v2(heat_pump, freezer)
    _setup(tank)
    f = tank.follow
    assert await f.turn(True, tank.found)

    async def disable(_call: Any) -> None:
        await f.turn(False, tank.found)

    hass.services.async_register("number", "set_value", disable)
    await _tick(tank, f, RUN - 600)
    assert f.state["pending"] and f.state["on"] is False and f.state["cancelled"]
    assert f.state.get("override") is None
    # A toggle is not a new manual temperature. Only a genuinely accepted
    # command may retain enough ownership to return the prior manual target.
    freezer.move_to(dt.datetime.fromtimestamp(RUN - 300, dt.UTC))
    tank.hold(55)
    tank.readback(55)
    returned = async_mock_service(hass, "number", "set_value")
    await _tick(tank, f, RUN - 300)
    assert [call.data["value"] for call in returned] == [51.0]
    assert f.state["on"] is False


@pytest.fixture(autouse=True)
def _fresh_installer_fields(monkeypatch):
    from tests.test_1614_tank_target import simulated_installer_fields
    monkeypatch.setattr("custom_components.daikin_cycle_ml.dhw_target.hygiene_fields", simulated_installer_fields)
