"""An authorized scheduled ESP hold belongs to one run, not to the house forever."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace as NS
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml import dhw_follow as df
from custom_components.daikin_cycle_ml import emhass_loop
from custom_components.daikin_cycle_ml.native_profiles import HOT
from custom_components.daikin_cycle_ml.engine.dhw_tank import HEATING, OBSERVED
from tests.test_1614_tank_target import OWN, TANK, heat_pump, simulated_installer_fields  # noqa: F401
from tests.test_1957_follow_advice import DAY, RUN, Tank

ENTITY = "number.espaltherma_hot_water_target"
READING = "sensor.espaltherma_dhw_setpoint"


@pytest.fixture
async def site(hass, freezer, heat_pump, monkeypatch):  # noqa: F811
    await hass.config.async_set_time_zone("UTC")
    monkeypatch.setattr("custom_components.daikin_cycle_ml.dhw_target.hygiene_fields", simulated_installer_fields)
    freezer.move_to(dt.datetime.fromtimestamp(RUN - 600, dt.UTC))
    tank = Tank(hass)
    tank.tank_entity = lambda: TANK
    tank.schedule_current = lambda: True
    tank.coordinator.dhw_schedule.update(source="schedule", current={"id": "1", "mode": "tank", "enabled": True, "days": {"monday": [
        {"time": "12:00", "action": "comfort"}, {"time": "15:00", "action": "turn_off"}]}})
    tank.target = lambda: tank.target_change.with_request(heat_pump.facts(float(hass.states.get(READING).state)), TANK)
    heat_pump.add("button", "espaltherma_hot_water_target_restore", "unknown")
    tank.source = heat_pump
    tank.clock = freezer

    def observe(held: float | None) -> None:
        attrs = {**OWN, "ram_only": True, "effective": 58. if held is None else held,
                 "held": -1 if held is None else held,
                 "curve_orig_hi": -1 if held is None else 58.,
                 "curve_orig_lo": -1 if held is None else 60.}
        heat_pump.add("number", "espaltherma_hot_water_target", str(58. if held is None else held), **attrs)
        heat_pump.add("sensor", "espaltherma_dhw_setpoint", str(58. if held is None else held), unit_of_measurement="°C")

    def clock(at: float, heating: bool | None, next_run: float | None = RUN) -> None:
        freezer.move_to(dt.datetime.fromtimestamp(at, dt.UTC))
        # The registry fixture creates R5T before the simulation clock is moved.
        # Publish a real same-source tank report at each synthetic live tick;
        # otherwise the original December report is future-dated in January.
        heat_pump.add("sensor", TANK.split(".")[1], "50")
        tank.next(next_run, heating=heating)
        tank.coordinator.dhw_schedule["ts"] = at
        tank.coordinator.dhw_usage["comfort_plan"].update(as_of=at, tank_sample_ts=at)
        tank.cache = [(at, 50., OBSERVED | (HEATING if heating else 0))]

    tank.observe, tank.advance = observe, clock
    tank.advance(RUN - 600, False)
    tank.observe(None)
    return tank


async def take(site: Any, original: float | None) -> tuple[Any, Any]:
    site.observe(original)
    settings = async_mock_service(site.hass, "number", "set_value")
    restore = async_mock_service(site.hass, "button", "press")
    assert await site.follow.turn(True, site.target())
    await site.follow.async_tick(RUN - 600)
    assert len(settings) == 1 and settings[0].data["value"] == 45.
    site.advance(RUN - 500, False)
    site.observe(45.)
    await site.follow.async_tick(RUN - 500)
    assert site.follow.state["override"]["goal"] == 45.
    assert site.follow.state["override"]["phase"] == "held"
    return settings, restore


@pytest.mark.parametrize("original", [None, 52.])
@pytest.mark.parametrize("reload", [False, True])
async def test_exact_original_returns_once_after_actual_run(site, original, reload):
    settings, restore = await take(site, original)
    site.advance(RUN + 60, True, RUN + DAY)
    site.observe(45.)
    await site.follow.async_tick(RUN + 60)
    assert len(settings) == 1 and not restore
    if reload:
        site.follow = df.Follow(site)
        await site.follow.async_load()
    site.advance(RUN + 180, False, RUN + DAY)
    site.observe(45.)
    await site.follow.async_tick(RUN + 180)
    assert [c.data["value"] for c in settings] == ([45.] if original is None else [45., original])
    assert len(restore) == (1 if original is None else 0)
    site.advance(RUN + 240, False, RUN + DAY)
    site.observe(original)
    await site.follow.async_tick(RUN + 240)
    assert site.follow.state.get("override") is None
    assert site.follow.policy_outcomes()["2026-01-12"] == "clean"
    rows = [{"first_ts": RUN + 60, "last_ts": RUN + 120, "auxiliary": False}]
    assert site.follow.label_reheats(rows) == [{**rows[0], "control_outcome": "confirmed_automatic"}]
    await site.follow.async_tick(RUN + 240)
    assert len(settings) + len(restore) == 2


@pytest.mark.parametrize("heating", [True, None])
@pytest.mark.parametrize("foreign", [False, True])
async def test_no_return_during_heating_unknown_or_foreign_ownership(site, heating, foreign):
    settings, restore = await take(site, None)
    await site.follow.turn(False, site.target())
    site.advance(RUN + 30, heating, None)
    site.observe(54. if foreign else 45.)
    await site.follow.async_tick(RUN + 30)
    assert len(settings) == 1 and not restore


@pytest.mark.parametrize("hygiene", ["unknown", "overlap"])
async def test_hygiene_has_priority_over_return(site, hygiene):
    settings, restore = await take(site, None)
    await site.follow.turn(False, site.target())
    if hygiene == "unknown":
        site.coordinator.dhw_schedule["legionella"]["scheduled"] = None
    else:
        site.coordinator.dhw_schedule["legionella"]["scheduled"] = {"enabled": 1, "interval": 1, "start_hour": 12, "duration_min": 60}
    site.advance(RUN + 30, False, None)
    site.observe(45.)
    await site.follow.async_tick(RUN + 30)
    assert len(settings) == 1 and not restore
    site.coordinator.dhw_schedule["legionella"] = {"status": "ok", "last_hot_ts": RUN,
        "scheduled": {"enabled": 1, "interval": 1, "start_hour": 3, "duration_min": 40}}
    site.advance(RUN + 4 * 3600, False, None)
    site.observe(45.)
    await site.follow.async_tick(RUN + 4 * 3600)
    assert len(settings) == 1 and len(restore) == 1


async def test_manual_choice_releases_authority_without_overwriting_user(site):
    settings, restore = await take(site, None)
    await site.follow.choose(52.)
    site.advance(RUN + 180, False, None)
    site.observe(52.)
    await site.follow.async_tick(RUN + 180)
    assert len(settings) == 1 and not restore and site.follow.state.get("override") is None


async def test_curve_reversion_only_recovers_existing_safe_plan(site):
    settings, restore = await take(site, None)
    site.advance(RUN + 120, True, RUN + DAY)
    site.observe(None)
    await site.follow.async_tick(RUN + 120)
    assert len(settings) == 1 and not restore
    site.advance(RUN + 240, False, RUN + DAY)
    await site.follow.async_tick(RUN + 240)
    assert len(settings) == 1 and not restore  # the observed run finished; original already back


async def test_cancelled_run_returns_when_safe(site):
    settings, restore = await take(site, None)
    await site.follow.turn(False, site.target())
    site.advance(RUN - 400, False, None)
    site.observe(45.)
    await site.follow.async_tick(RUN - 400)
    assert len(settings) == 1 and len(restore) == 1

async def test_unexpected_release_reestablishes_same_plan_only_while_safely_idle(site):
    settings, restore = await take(site, None)
    site.advance(RUN + 120, False, RUN + DAY)
    site.observe(None)
    await site.follow.async_tick(RUN + 120)
    assert [c.data["value"] for c in settings] == [45., 45.] and not restore
    site.advance(RUN + 180, False, RUN + DAY)
    site.observe(45.)
    await site.follow.async_tick(RUN + 180)
    assert len(settings) == 2 and not restore

@pytest.mark.parametrize("released", [False, True])
@pytest.mark.parametrize("reload", [False, True])
async def test_profile_change_preserves_exact_return_but_not_obsolete_reassertion(site, released, reload):
    settings, restore = await take(site, None)
    lease = site.follow.state["override"]
    assert await site.follow.choose_profile("saver")
    assert site.follow.state["override"] == lease
    epoch = site.follow.state["profile_epoch"]
    if reload:
        site.follow.close()
        site.follow = df.Follow(site)
        await site.follow.async_load()
        assert site.follow.state["profile_epoch"] == epoch and site.follow.state["override"] == lease
    if released:
        site.advance(RUN + 120, False, RUN + DAY)
        site.observe(None)
        await site.follow.async_tick(RUN + 120)
        assert [c.data["value"] for c in settings] == [45.] and not restore
    else:
        site.advance(RUN + 60, True, RUN + DAY)
        site.observe(45.)
        await site.follow.async_tick(RUN + 60)
        assert len(settings) == 1 and not restore
        site.advance(RUN + 180, False, RUN + DAY)
        site.observe(45.)
        await site.follow.async_tick(RUN + 180)
        assert [c.data["value"] for c in settings] == [45.] and len(restore) == 1


@pytest.mark.parametrize("kind", ["native", "extra", "emhass"])
async def test_competing_verified_plan_has_priority(site, monkeypatch, kind):
    settings, restore = await take(site, None)
    await site.follow.turn(False, site.target())
    site.advance(RUN + 60, False, None)
    site.observe(45.)
    if kind == "native":
        site.source.coordinator.control = NS(native=NS(notifications=NS(actions={
            HOT: {"via": "espaltherma_v2", "returning": False, "confirmed_at": None}})))
    elif kind == "extra":
        site.coordinator.dhw_usage["extra_boost"] = {"state": "active"}
    else:
        site.coordinator.entry = NS(entry_id="fixture", options={emhass_loop.DHW: "verified"})
        monkeypatch.setattr(emhass_loop, "tank_window", lambda *_: NS())
    await site.follow.async_tick(RUN + 60)
    assert len(settings) == 1 and not restore


async def test_external_same_value_service_relinquishes_ownership(site):
    settings, restore = await take(site, None)
    await site.hass.services.async_call("number", "set_value", {"entity_id": ENTITY, "value": 45.}, blocking=True)
    await site.hass.async_block_till_done()
    site.advance(RUN + 180, False, None)
    site.observe(45.)
    await site.follow.async_tick(RUN + 180)
    assert len(settings) == 2 and not restore
    assert not site.follow.state["on"] and site.follow.state["override"] is None
    assert site.follow.policy_outcomes()["2026-01-12"] == "confounded"


async def test_unknown_original_never_acquires_a_new_temporary_hold(site):
    settings = async_mock_service(site.hass, "number", "set_value")
    assert await site.follow.turn(True, site.target())
    state = site.hass.states.get(ENTITY)
    site.hass.states.async_set(ENTITY, state.state, {**state.attributes, "restored": True})
    await site.follow.async_tick(RUN - 600)
    assert not settings and site.follow.public(site.target(), RUN - 600)["temporary"] == "uncertain"


async def test_restarted_return_awaits_actual_independent_readback(site):
    settings, restore = await take(site, None)
    await site.follow.turn(False, site.target())
    site.advance(RUN + 180, False, None)
    site.observe(45.)
    await site.follow.async_tick(RUN + 180)
    assert len(restore) == 1
    site.follow.close()
    site.follow = df.Follow(site)
    await site.follow.async_load()
    site.advance(RUN + 240, False, None)
    site.observe(45.)
    await site.follow.async_tick(RUN + 240)
    assert len(restore) == 1
    site.advance(RUN + 300, False, None)
    site.observe(None)
    await site.follow.async_tick(RUN + 300)
    assert site.follow.state.get("override") is None and len(settings) + len(restore) == 2


async def test_uncertain_dispatch_never_restores_unowned_readback(site):
    settings = async_mock_service(site.hass, "number", "set_value")
    restore = async_mock_service(site.hass, "button", "press")
    assert await site.follow.turn(True, site.target())
    await site.follow.async_tick(RUN - 600)
    pending = site.follow.state["pending"]
    await site.follow._save(pending={**pending, "sent": False})
    site.advance(RUN - 500, False)
    site.observe(45.)
    site.follow.close()
    site.follow = df.Follow(site)
    await site.follow.async_load()
    await site.follow.async_tick(RUN - 500)
    await site.follow.turn(False, site.target())
    site.advance(RUN + 3600, False, None)
    site.observe(45.)
    await site.follow.async_tick(RUN + 3600)
    assert len(settings) == 1 and not restore
    assert site.follow.public(site.target(), RUN + 3600)["temporary"] == "uncertain"


async def test_solar_automatic_authorized_uplift_is_temporary(site, monkeypatch):
    site.coordinator.control = NS(native=NS(status={"requested_modes": {"solar_boost": "act"},
                                                 "function_modes": {"solar_boost": "act"}}))
    site.coordinator.dhw_usage.update(litres=230, hp_max_tank_c=55., hp_max_proven_tank_c=55.)
    monkeypatch.setattr(df, "spare_kwh", lambda *_: 3.)
    settings = async_mock_service(site.hass, "number", "set_value")
    restore = async_mock_service(site.hass, "button", "press")
    assert await site.follow.turn(True, site.target())
    await site.follow.async_tick(RUN - 600)
    goal = settings[0].data["value"]
    assert goal > 45.
    site.advance(RUN - 500, False)
    site.observe(goal)
    await site.follow.async_tick(RUN - 500)
    await site.follow.turn(False, site.target())
    site.advance(RUN - 400, False, None)
    site.observe(goal)
    await site.follow.async_tick(RUN - 400)
    assert len(restore) == 1

@pytest.mark.parametrize("hygiene", ["clear", "unknown", "overlap"])
async def test_firmware_reapplies_its_own_active_hold_without_second_dcm_command(site, hygiene):
    settings, restore = await take(site, None)
    if hygiene == "unknown":
        site.coordinator.dhw_schedule["legionella"]["scheduled"] = None
    elif hygiene == "overlap":
        site.coordinator.dhw_schedule["legionella"]["scheduled"] = {
            "enabled": 1, "interval": 1, "start_hour": 12, "duration_min": 60}
    site.advance(RUN - 100, False)
    # The ESP still holds45; only the hydroboard's effective/observed target fell back.
    attrs = {**OWN, "ram_only": True, "held": 45., "curve_orig_hi": 58., "curve_orig_lo": 60., "effective": 58.}
    site.source.add("number", "espaltherma_hot_water_target", "45", **attrs)
    site.source.add("sensor", "espaltherma_dhw_setpoint", "58", unit_of_measurement="°C")
    await site.follow.async_tick(RUN - 100)
    assert len(settings) == 1 and not restore
    site.advance(RUN - 30, False)
    site.observe(45.)  # the firmware, not DCM, reapplied its own active hold
    await site.follow.async_tick(RUN - 30)
    assert len(settings) == 1 and not restore


@pytest.mark.parametrize("hygiene", ["clear", "unknown", "overlap"])
async def test_expired_firmware_hold_returns_curve_without_redundant_restore(site, hygiene):
    settings, restore = await take(site, None)
    site.advance(RUN + 60, True, RUN + DAY)
    site.observe(45.)
    await site.follow.async_tick(RUN + 60)
    if hygiene == "unknown":
        site.coordinator.dhw_schedule["legionella"]["scheduled"] = None
    elif hygiene == "overlap":
        site.coordinator.dhw_schedule["legionella"]["scheduled"] = {
            "enabled": 1, "interval": 1, "start_hour": 12, "duration_min": 60}
    site.advance(RUN + 360, False, RUN + DAY)
    site.observe(None)  # firmware timeout already returned the original curve
    await site.follow.async_tick(RUN + 360)
    assert len(settings) == 1 and not restore and site.follow.state.get("override") is None


async def test_expired_hold_above_the_reheat_setpoint_does_not_wait_for_good(site):
    """#2035: the unit is back on its curve (58 to 60) while its thermostat reports the lower reheat setpoint."""
    settings, restore = await take(site, 52.)
    lease = {**site.follow.state["override"], "phase": "returning", "cancelled": True, "tries": 1, "at": RUN - 400}
    assert await site.follow._save(override=lease)
    site.advance(RUN + DAY - 600, False, RUN + DAY)
    site.observe(None)
    state = site.hass.states.get("number.espaltherma_hot_water_target")
    site.hass.states.async_set(state.entity_id, state.state, {**state.attributes, "effective": 53})
    site.hass.states.async_set("sensor.espaltherma_dhw_setpoint", "58.8", {"unit_of_measurement": "°C"})
    await site.follow.async_tick(RUN + DAY - 600)
    assert site.follow.state.get("override") is None and site.follow._override_status is None
    assert len(settings) == 1 and not restore


@pytest.mark.parametrize("retained", [False, True])
async def test_manual_same_value_without_dispatch_never_creates_ownership(site, retained):
    settings = async_mock_service(site.hass, "number", "set_value")
    restore = async_mock_service(site.hass, "button", "press")
    site.observe(45.)
    if retained:
        state = site.hass.states.get(ENTITY)
        site.hass.states.async_set(ENTITY, state.state, {**state.attributes, "retained": True})
    assert await site.follow.turn(True, site.target())
    await site.follow.async_tick(RUN - 600)
    assert not settings and not restore and site.follow.state.get("override") is None
    site.follow.close()
    site.follow = df.Follow(site)
    await site.follow.async_load()
    site.advance(RUN + 360, False, None)
    await site.follow.turn(False, site.target())
    await site.follow.async_tick(RUN + 360)
    assert not settings and not restore and site.follow.state.get("override") is None

async def test_failed_durable_return_intent_never_dispatches_until_reloaded(site):
    settings, restore = await take(site, None)
    await site.follow.turn(False, site.target())
    site.advance(RUN + 180, False, None)
    site.observe(45.)
    # Simulate ambiguous SQLite outcome: the durable intent reached disk but
    # the caller observed an error. No command may be sent from that memory.
    def persist(key, value):
        site.store[key] = value
        if (value.get("override") or {}).get("phase") == "returning":
            raise OSError("injected post-commit failure")
    site.coordinator.db.async_set_model_state.side_effect = persist
    with pytest.raises(OSError, match="injected post-commit failure"):
        await site.follow.async_tick(RUN + 180)
    assert site.store[df.KEY]["override"]["phase"] == "returning"
    assert site.store[df.KEY]["override"]["tries"] == 1
    assert len(settings) == 1 and not restore
    site.coordinator.db.async_set_model_state.side_effect = site.store.__setitem__
    site.advance(RUN + 240, False, None)
    site.observe(45.)
    await site.follow.async_tick(RUN + 240)
    assert len(settings) == 1 and not restore
    site.advance(RUN + 900, False, None)
    site.observe(45.)
    await site.follow.async_tick(RUN + 900)
    assert len(restore) == 1


async def test_manual_handoff_cannot_be_undone_by_late_command_receipt(site):
    restore = async_mock_service(site.hass, "button", "press")
    assert await site.follow.turn(True, site.target())

    async def manual_inside_setter(_call):
        await site.follow.choose(52.)
    site.hass.services.async_register("number", "set_value", manual_inside_setter)
    await site.follow.async_tick(RUN - 600)
    assert site.follow.state["pending"] is None and not site.follow.state["on"]
    site.advance(RUN - 500, False)
    site.observe(52.)
    await site.follow.async_tick(RUN - 500)
    assert not restore and site.follow.state.get("override") is None



async def test_manual_handoff_wins_before_durable_readback_promotion(site, monkeypatch):
    settings = async_mock_service(site.hass, "number", "set_value")
    restore = async_mock_service(site.hass, "button", "press")
    assert await site.follow.turn(True, site.target())
    await site.follow.async_tick(RUN - 600)
    assert len(settings) == 1 and site.follow.state.get("pending")
    site.advance(RUN - 500, False)
    site.observe(45.)
    # Readback has been independently validated, but the model-state write
    # can suspend behind a manual choice. The old receipt must not regain control.
    save_pending = site.follow._save_pending
    intervened = False

    async def manual_before_commit(expected, value, **changes):
        nonlocal intervened
        if changes.get("override") is not None:
            intervened = True
            await site.follow.choose(52.)
        return await save_pending(expected, value, **changes)

    monkeypatch.setattr(site.follow, "_save_pending", manual_before_commit)
    await site.follow.async_tick(RUN - 500)
    assert intervened and site.follow.state["mine"] == 52.
    assert site.follow.state.get("pending") is None and site.follow.state.get("override") is None
    site.advance(RUN + 180, False, None)
    site.observe(52.)
    await site.follow.async_tick(RUN + 180)
    assert len(settings) == 1 and not restore

async def test_unknown_activity_in_owned_run_disqualifies_policy_but_not_physical_rows(site):
    settings, restore = await take(site, None)
    site.advance(RUN + 60, True, RUN + DAY)
    site.observe(45.)
    await site.follow.async_tick(RUN + 60)
    site.advance(RUN + 120, None, RUN + DAY)
    await site.follow.async_tick(RUN + 120)
    site.advance(RUN + 180, False, RUN + DAY)
    site.observe(45.)
    await site.follow.async_tick(RUN + 180)
    assert len(settings) == 1 and len(restore) == 1
    site.advance(RUN + 240, False, RUN + DAY)
    site.observe(None)
    await site.follow.async_tick(RUN + 240)
    assert site.follow.policy_outcomes()["2026-01-12"] == "confounded"
    rows = [{"first_ts": RUN + 60, "last_ts": RUN + 120, "auxiliary": False}]
    assert site.follow.label_reheats(rows) == [{**rows[0], "control_outcome": "manual_or_unowned"}]

async def test_malformed_persisted_original_disables_automatic(site):
    settings, restore = await take(site, None)
    lease = site.follow.state["override"]
    await site.follow._save(override={**lease, "original": {"entity": ENTITY}})
    site.follow.close()
    site.follow = df.Follow(site)
    await site.follow.async_load()
    site.advance(RUN + 60, False, None)
    site.observe(45.)
    await site.follow.async_tick(RUN + 60)
    assert len(settings) == 1 and not restore and not site.follow.state["on"]
    assert site.follow.public(site.target(), RUN + 60)["temporary"] == "uncertain"

async def test_authorized_native_owner_service_handoff_does_not_fight_or_disable_schedule(site):
    settings, restore = await take(site, None)
    site.source.coordinator.control = NS(native=NS(notifications=NS(actions={
        HOT: {"via": "espaltherma_v2", "returning": False, "confirmed_at": None}})))
    await site.hass.services.async_call("number", "set_value", {"entity_id": ENTITY, "value": 54.}, blocking=True)
    await site.hass.async_block_till_done()
    site.advance(RUN + 60, False, None)
    site.observe(54.)
    await site.follow.async_tick(RUN + 60)
    assert len(settings) == 2 and not restore
    assert site.follow.state["on"] and site.follow.state["override"] is None
    assert site.follow.policy_outcomes()["2026-01-12"] == "confounded"

async def test_manual_same_value_handoff_during_owned_activity_save(site, monkeypatch):
    settings, restore = await take(site, None)
    original_save = site.follow._save
    intervened = False

    async def manual_before_activity_commit(**changes):
        nonlocal intervened
        if not intervened and (changes.get("override") or {}).get("seen_heat"):
            intervened = True
            # The actual manual target pathway can acquire TargetChange.lock
            # before the later return path does. Same value is still a new owner.
            async with site.target_change.lock:
                await site.follow.choose(45.)
                site.observe(45.)
        return await original_save(**changes)

    monkeypatch.setattr(site.follow, "_save", manual_before_activity_commit)
    site.advance(RUN + 60, True, RUN + DAY)
    site.observe(45.)
    await site.follow.async_tick(RUN + 60)
    assert intervened and site.follow.state["mine"] == 45.
    assert site.follow.state.get("override") is None
    site.advance(RUN + 180, False, RUN + DAY)
    site.observe(45.)
    await site.follow.async_tick(RUN + 180)
    assert len(settings) == 1 and not restore


async def test_manual_handoff_during_uncertain_receipt_cannot_resurrect_lease(site, monkeypatch):
    settings = async_mock_service(site.hass, "number", "set_value")
    restore = async_mock_service(site.hass, "button", "press")
    assert await site.follow.turn(True, site.target())
    await site.follow.async_tick(RUN - 600)
    assert len(settings) == 1 and site.follow.state["pending"]
    await site.follow._save(pending={**site.follow.state["pending"], "sent": False})
    original_save = site.follow._save
    intervened = False

    async def manual_before_uncertain_commit(**changes):
        nonlocal intervened
        if not intervened and (changes.get("override") or {}).get("phase") == "uncertain":
            intervened = True
            async with site.target_change.lock:
                await site.follow.choose(45.)
        return await original_save(**changes)

    monkeypatch.setattr(site.follow, "_save", manual_before_uncertain_commit)
    site.advance(RUN - 500, False)
    site.observe(45.)
    await site.follow.async_tick(RUN - 500)
    assert intervened and site.follow.state["mine"] == 45.
    assert site.follow.state.get("pending") is None and site.follow.state.get("override") is None
    assert len(settings) == 1 and not restore

@pytest.mark.parametrize("route", ["onecta", "p1p2", "espaltherma_v1"])
@pytest.mark.parametrize("guarded", [False, True])
async def test_other_backend_follow_authority_is_unchanged(hass, freezer, heat_pump, monkeypatch, route, guarded):  # noqa: F811
    """Actual HA registry routes: neither P1/P2 nor Onecta gets an ESP restore lease."""
    from homeassistant.helpers import device_registry as dr, entity_registry as er
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    from custom_components.daikin_cycle_ml import dhw_target, native_p1p2
    from tests.test_1614_tank_target import simulated_installer_fields

    await hass.config.async_set_time_zone("UTC")
    freezer.move_to(dt.datetime.fromtimestamp(RUN - 600, dt.UTC))
    monkeypatch.setattr(dhw_target, "hygiene_fields", simulated_installer_fields)
    tank = Tank(hass)
    registry = er.async_get(hass)
    linked = []
    monkeypatch.setattr(dhw_target, "paired_targets", lambda *_: linked)
    if route == "onecta":
        entry = MockConfigEntry(domain="daikin_onecta")
        entry.add_to_hass(hass)
        device = dr.async_get(hass).async_get_or_create(
            config_entry_id=entry.entry_id, identifiers={("daikin_onecta", "cloud")}).id
        entity = registry.async_get_or_create("water_heater", "daikin_onecta", "tank",
                    suggested_object_id="altherma", device_id=device, config_entry=entry).entity_id
        attrs = {"min_temp": 30, "max_temp": 60, "temperature": 51}
        hass.states.async_set(entity, "heat_pump", attrs)
        linked.append(entity)
        def target():
            return heat_pump.facts(None, None)
        domain, service = "water_heater", "set_temperature"
    elif route == "p1p2":
        owner = registry.async_get(TANK).config_entry_id
        def device(name):
            return dr.async_get(hass).async_get_or_create(
                config_entry_id=owner, identifiers={("mqtt", name)}, model="P1P2MQTT_bridge").id
        hw, heating = device("bridge0_house_DHW"), device("bridge0_house_LWT")
        entity = heat_pump.add("climate", "P1P2MQTT_bridge0_house_S0_DHW_Setpoint_0", "heat", hw,
                               min_temp=30, max_temp=60, temperature=51)
        linked.append(heat_pump.add("climate", "P1P2MQTT_bridge0_house_LWT_Heating", "heat", heating))
        monkeypatch.setattr(native_p1p2, "tank_on_curve", lambda *_: False)
        attrs = {"min_temp": 30, "max_temp": 60, "temperature": 51}
        def target():
            return heat_pump.facts()
        domain, service = "climate", "set_temperature"
    else:
        # Legacy sensor-only ESPAltherma cannot establish the reversible write path.
        def target():
            return heat_pump.facts()
        domain, service = "number", "set_value"
        entity, attrs = None, {}
    tank.target = target
    controls = async_mock_service(hass, domain, service)
    returns = async_mock_service(hass, "button", "press")
    found = tank.target()
    if route == "espaltherma_v1":
        assert not await tank.follow.turn(True, found)
        await tank.follow.async_tick(RUN - 600)
        assert not controls and not returns
        return
    assert found["route"] == route and found["entity"] == entity
    if guarded:
        tank.coordinator.dhw_schedule["legionella"]["scheduled"] = {
            "enabled": 1, "interval": 1, "start_hour": 12, "duration_min": 60}
    assert await tank.follow.turn(True, found)
    await tank.follow.async_tick(RUN - 600)
    assert len(controls) == (0 if guarded else 1)
    if not guarded:
        assert controls[0].data == {"entity_id": entity, "temperature": 45.}
    assert tank.follow.state.get("override") is None and not returns
    freezer.move_to(dt.datetime.fromtimestamp(RUN + 60, dt.UTC))
    hass.states.async_set(entity, "heat_pump" if route == "onecta" else "heat",
                          {**attrs, "temperature": 45 if not guarded else 51})
    tank.next(None, heating=False)
    await tank.follow.async_tick(RUN + 60)
    await tank.follow.turn(False, tank.target())
    assert tank.follow.state.get("override") is None and not returns
    assert len(controls) == (0 if guarded else 1)


@pytest.mark.parametrize("reason", ["probe", "stale", "heating", "plan", "manual", "button"])
async def test_return_and_recovery_races(site, monkeypatch, reason):
    settings, restore = await take(site, None)
    if reason == "heating":
        site.advance(RUN - 150, True)
        site.observe(45.)
        await site.follow.async_tick(RUN - 150)
        assert not site.follow.state["override"]["seen_heat"]
        site.advance(RUN + 60, False, RUN + DAY)
        site.observe(45.)
    elif reason == "plan":
        site.advance(RUN + 60, False, RUN + DAY)
        site.observe(None)
        site.coordinator.dhw_schedule["current"]["days"]["monday"][0]["action"] = "eco"
    else:
        await site.follow.turn(False, site.target())
        site.advance(RUN + 60, False, None)
        if reason != "stale":
            site.observe(45.)
        if reason == "probe":
            site.tank_entity = lambda: "sensor.unverified"
        if reason in ("manual", "button"):
            save = site.follow._save

            async def handoff(**changes):
                ok = await save(**changes)
                if (changes.get("override") or {}).get("phase") == "returning":
                    if reason == "manual":
                        site.follow._external = True
                    else:
                        site.hass.states.async_remove("button.espaltherma_hot_water_target_restore")
                return ok

            monkeypatch.setattr(site.follow, "_save", handoff)
    if reason == "stale":       # the whole controller is silent, not just these two values
        site.clock.move_to(dt.datetime.fromtimestamp(RUN + 200, dt.UTC))
    await site.follow.async_tick(RUN + (200 if reason == "stale" else 60))
    assert len(settings) == 1 and not restore


async def test_an_unchanged_value_from_a_live_controller_is_current(site):
    """#1545: MQTT reports a value only when it changes. Hours later it still holds while the controller reports other readings."""
    settings, _ = await take(site, 52.)
    site.advance(RUN + 60, True, RUN + DAY)
    await site.follow.async_tick(RUN + 60)
    site.advance(RUN + 1800, False, RUN + DAY)          # the held 45 was last reported 38 minutes ago
    await site.follow.async_tick(RUN + 1800)
    assert [c.data["value"] for c in settings] == [45., 52.]
    site.advance(RUN + 1860, False, RUN + DAY)
    site.observe(52.)
    for at in range(3600, int(DAY), 7200):              # confirmed hours later, and the next run is free again
        site.advance(RUN + at, False, RUN + DAY)
        await site.follow.async_tick(RUN + at)
    assert site.follow.state["override"] is None
    days = site.coordinator.dhw_schedule["current"]["days"]
    days["tuesday"] = days["monday"]
    site.follow.learn([{"reheat_ts": RUN + DAY, "target_c": 53.}], RUN + DAY - 3600)
    site.advance(RUN + DAY - 600, False, RUN + DAY)
    await site.follow.async_tick(RUN + DAY - 600)
    assert [c.data["value"] for c in settings] == [45., 52., 53.]


@pytest.mark.parametrize("reason", ["missing", "stale", "ambiguous", "invalid", "changed_curve", "no_time", "missing_id"])
async def test_unsafe_plan_or_original_acquires_nothing(site, reason):
    schedule = site.coordinator.dhw_schedule
    actions = schedule["current"]["days"]["monday"]
    if reason == "missing":
        schedule["current"]["enabled"] = False
    elif reason == "stale":
        schedule["ts"] -= 86400
    elif reason == "ambiguous":
        actions.append(dict(actions[0]))
    elif reason == "invalid":
        actions[0]["time"] = "24:00"
    elif reason == "no_time":
        actions[0].pop("time")
    elif reason == "missing_id":
        schedule["current"].pop("id")
    else:
        state = site.hass.states.get(ENTITY)
        site.hass.states.async_set(ENTITY, state.state, {**state.attributes, "curve_orig_hi": 46., "curve_orig_lo": 50.})
    calls = async_mock_service(site.hass, "number", "set_value")
    assert await site.follow.turn(True, site.target())
    await site.follow.async_tick(RUN - 600)
    assert not calls and not site.follow.state.get("override")


def test_installer_limits_are_checked_again_at_dispatch():
    control = {"min": 45., "max": 55., "step": 1.}
    assert df.override.allowed(control, 55.)
    for bad in ({"min": 56.}, {"max": 54.}, {"step": 0.}, {"step": 3.}, {"min": None}):
        assert not df.override.allowed({**control, **bad}, 55.)


async def test_clock_rollback_never_reuses_future_target(site):
    site.follow.learn([{"reheat_ts": RUN, "target_c": 48.}], RUN - 10)
    assert site.follow._next(RUN - 600) == (RUN, None)
    site.follow.learn([], RUN - 600)
    assert not site.follow.days


@pytest.mark.parametrize("stage", ["first", "pending", "cancel", "recover", "retry", "return", "heater", "heater_pending"])
async def test_stale_write_intent_cannot_dispatch(site, monkeypatch, stage):
    """Simulate another actor replacing the state between decision and persistence."""
    if stage in ("first", "pending"):
        settings = async_mock_service(site.hass, "number", "set_value")
        restore = async_mock_service(site.hass, "button", "press")
        assert await site.follow.turn(True, site.target())
        at = RUN - 600
    else:
        settings, restore = await take(site, None)
        at = RUN + 120
        if stage in ("cancel", "return"):
            await site.follow.turn(False, site.target())
            if stage == "return":
                await site.follow._save(override={**site.follow.state["override"], "cancelled": True})
        heating = stage.startswith("heater")
        site.advance(at, heating, RUN + DAY)
        site.observe(None if stage in ("recover", "retry") else 45.)
        if heating:
            from custom_components.daikin_cycle_ml.engine.dhw_tank import HEATER
            site.cache = [(at, 50., HEATING | OBSERVED | HEATER)]
            await site.follow._save(safe=44.)

    prior = len(settings)
    save = site.follow._save
    collisions = []

    async def race(**changes):
        hold = changes.get("override") or {}
        match = {"first": "run" in changes, "pending": bool(changes.get("pending")),
                 "cancel": hold.get("cancelled"), "return": hold.get("phase") == "returning",
                 "recover": hold.get("recoveries"), "retry": bool(changes.get("pending")),
                 "heater": "heater" in changes, "heater_pending": bool(changes.get("pending"))}
        if match[stage]:
            collisions.append(stage)
            return False
        return await save(**changes)

    monkeypatch.setattr(site.follow, "_save", race)
    await site.follow.async_tick(at)
    assert collisions == [stage]
    assert len(settings) == prior and not restore


@pytest.mark.parametrize("reason", ["manual", "cancelled", "clock", "schedule", "moved", "limit", "activity", "recovery", "heater"])
async def test_send_rechecks_locked_snapshot(site, monkeypatch, reason):
    f = site.follow
    assert await f.turn(True, site.target())
    at = RUN - 600
    expected = df.override.snapshot(site, ENTITY, at)
    assert expected
    plan = df.override.plan(site, RUN, at, dt.UTC)
    await f._save(pending={"plan": plan, "run": RUN, "goal": 45.})
    found = site.target()
    settings = async_mock_service(site.hass, "number", "set_value")
    if reason == "manual":
        f._external = True
    elif reason == "cancelled":
        await f._save(cancelled=True)
    elif reason == "clock":
        at -= 600
    elif reason == "schedule":
        site.coordinator.dhw_schedule["current"]["id"] = "other"
    elif reason == "moved":
        site.next(None)
    elif reason == "limit":
        monkeypatch.setattr(site, "target", lambda: {**found, "min": 50.})
    elif reason == "activity":
        site.cache.clear()
    assert not await f._send(found, 45., run=RUN, now=at, expected=expected, recovery=reason == "recovery",
                             fallback={} if reason == "heater" else None)
    assert not settings


@pytest.mark.parametrize("reason", ["before", "after", "time", "limits", "rejected", "owner", "pair", "changed"])
async def test_restore_refuses_unverified_destination(site, monkeypatch, reason):
    settings, restore = await take(site, 52. if reason == "limits" else None)
    f = site.follow
    await f.turn(False, site.target())
    assert not await f.turn(True, site.target())
    at = RUN + 60
    site.advance(at, False, None)
    site.observe(45.)
    if reason == "before":
        site.hass.states.async_remove("button.espaltherma_hot_water_target_restore")
    if reason == "limits":
        target = site.target()
        monkeypatch.setattr(site, "target", lambda: {**target, "max": 50.})
    if reason == "after":
        original = df.native_tank_curve.restore_call
        def swapped(hass, entity):
            if f.state["override"]["phase"] == "returning":
                return {"entity_id": "button.other"}
            return original(hass, entity)
        monkeypatch.setattr(df.native_tank_curve, "restore_call", swapped)
    if reason == "time":
        monkeypatch.setattr(df.time, "time", lambda: at + 360)
    if reason == "rejected":
        async def reject(_call):
            raise OSError("test failure")
        site.hass.services.async_register("button", "press", reject)
    if reason == "owner":
        site.coordinator.dhw_usage["extra_boost"] = {"state": "active"}
    if reason == "pair":
        lease = f.state["override"]
        await f._save(override={**lease, "original": {**lease["original"], "curve": [48., 52.]}})
    if reason == "changed":
        monkeypatch.setattr(site, "target", lambda: None)
    found = site.source.facts(45.)
    assert await f._return_or_recover(found, at, f.state["override"])
    assert len(settings) == 1 and not restore


async def test_stale_or_incomplete_tank_activity_blocks_acquisition(site, monkeypatch):
    f, at = site.follow, RUN - 600
    assert await f.turn(True, site.target())
    settings = async_mock_service(site.hass, "number", "set_value")
    site.cache = [(at - 601, 50., OBSERVED)]
    await f.async_tick(at)
    assert not settings and f.public(site.target(), at)["temporary"] == "waiting"
    assert df.override.snapshot(site, "number.missing", at) is None
    monkeypatch.setattr(df.native_tank_curve, "reading", lambda *_: ["sensor.missing"])
    assert df.override.snapshot(site, ENTITY, at) is None
    monkeypatch.setattr(df.override.dhw_schedule, "civil_stamp", lambda *_: None)
    assert df.override.plan(site, RUN, at, dt.UTC) is None


async def test_ownership_listener_ignores_unrelated_calls_and_reloads_after_io(site):
    settings, restore = await take(site, None)
    f = site.follow
    for data in ({"domain": "light", "service": "turn_on"},
                 {"domain": "number", "service": "set_value", "service_data": {"entity_id": 45}},
                 {"domain": "number", "service": "set_value", "service_data": {"entity_id": "number.other"}}):
        site.hass.bus.async_fire(df.EVENT_CALL_SERVICE, data)
    await site.hass.async_block_till_done()
    assert not f._external and len(settings) == 1 and not restore
    f._state_uncertain = True
    await f._save(ended=None)
    assert f.state["override"]["phase"] == "held"
    assert await f.turn(True, site.target())
    await f._clear_override(RUN, expect={"on": False})
    assert f.state["override"]
    f.close()
    f.close()
    f.state["policy_marks"] = "invalid"
    assert f.policy_outcomes() == {}


async def test_uncertain_original_and_pending_resolve_without_writing(site):
    settings, restore = await take(site, None)
    f = site.follow
    at = RUN + 60
    site.advance(at, False, RUN + DAY)
    lease = f.state["override"]
    pending = {"original": lease["original"], "run": RUN, "goal": 50., "sent": True}
    await f._save(pending=pending)
    site.observe(50.)
    assert await f._return_or_recover(site.target(), at, lease)
    site.observe(45.)
    await f._unconfirmed(site.target(), pending, at)
    assert f.state["pending"] is None and f.state["override"] == lease
    site.observe(None)
    await f._save(pending=pending)
    await f._unconfirmed(site.target(), pending, at)
    assert not f.state["override"]
    uncertain = {**lease, "phase": "uncertain"}
    await f._save(override=uncertain)
    assert await f._return_or_recover(site.target(), at, uncertain)
    assert not f.state["override"] and len(settings) == 1 and not restore


async def test_curve_readback_must_postdate_return_and_bad_curve_is_rejected(site):
    settings, restore = await take(site, None)
    f = site.follow
    site.advance(RUN, False, None)
    site.observe(None)
    lease = {**f.state["override"], "at": RUN, "phase": "returning"}
    await f._save(override=lease)
    assert await f._return_or_recover(site.target(), RUN, lease)
    assert f.state["override"] and not restore and len(settings) == 1
    state = site.hass.states.get(ENTITY)
    site.hass.states.async_set(ENTITY, state.state, {**state.attributes, "curve_low": 99.})
    assert df.override.snapshot(site, ENTITY, RUN) is None


@pytest.mark.parametrize("reason", ["disabled", "removed", "off", "missing", "stale", "failed"])
async def test_cancel_only_on_authoritative_schedule_evidence(site, reason):
    settings, restore = await take(site, None)
    site.advance(RUN - 180, False, None)
    site.observe(45.)
    schedule = site.coordinator.dhw_schedule
    active = schedule["current"]
    if reason == "disabled":
        active["enabled"] = False
    elif reason == "removed":
        active["days"]["monday"].pop(0)
    elif reason == "off":
        active["days"]["monday"][0]["action"] = "turn_off"
    elif reason == "missing":
        schedule["current"] = None
    elif reason == "stale":
        active["enabled"] = False
        schedule["ts"] -= 86400
    else:
        active["enabled"] = False
        schedule["error"] = "unavailable"
    await site.follow.async_tick(RUN - 180)
    await site.follow.async_tick(RUN - 150)
    assert len(settings) == 1
    assert len(restore) == int(reason in ("disabled", "removed", "off"))


@pytest.mark.parametrize("expired", [False, True])
async def test_unverified_or_late_heat_is_physical_only(site, expired):
    settings, restore = await take(site, None)
    at = RUN + (4 * 3600 if expired else 120)
    site.advance(at, True, None)
    site.observe(45.)
    if not expired:
        site.coordinator.dhw_schedule["ts"] -= 86400
    await site.follow.async_tick(at)
    assert len(settings) == 1 and not restore
    assert not site.follow.state["override"]["seen_heat"]
    assert site.follow.policy_outcomes()["2026-01-12"] == "confounded"


async def test_an_unowned_esp_heater_never_overwrites_or_claims_a_target(site):
    from custom_components.daikin_cycle_ml.engine.dhw_tank import HEATER
    settings = async_mock_service(site.hass, "number", "set_value")
    assert await site.follow.turn(True, site.target())
    await site.follow._save(safe=48.)
    site.coordinator.dhw_usage["extra_boost"] = {"state": "scheduled"}
    site.cache = [(RUN - 600, 50., HEATING | OBSERVED | HEATER)]
    await site.follow.async_tick(RUN - 600)
    site.coordinator.dhw_usage.pop("extra_boost")
    await site.follow.async_tick(RUN - 600)
    assert not settings and not site.follow.state.get("override")


async def test_pending_confirmation_requires_the_original_registry_identity(site, monkeypatch):
    f = site.follow
    async_mock_service(site.hass, "number", "set_value")
    assert await f.turn(True, site.target())
    await f.async_tick(RUN - 600)
    site.advance(RUN - 490, False)
    site.observe(45.)
    monkeypatch.setattr(df.override, "snapshot", lambda *_: None)
    await f._confirm_pending(site.target(), 45., RUN - 490)
    assert f.state.get("pending") and not f.state.get("override")
    before_removal = site.target()
    site.hass.states.async_remove(ENTITY)
    assert not f._equal_observed(before_removal, 45., RUN - 490)


async def test_non_esp_confirmation_does_not_create_esp_ownership(site):
    # A legacy pending command can have a valid receipt without a temporary lease.
    f = site.follow
    async_mock_service(site.hass, "number", "set_value")
    assert await f.turn(True, site.target())
    await f.async_tick(RUN - 600)
    await f._save(pending={k: v for k, v in f.state["pending"].items() if k != "original"})
    site.advance(RUN - 490, False)
    site.observe(45.)
    await f._confirm_pending(site.target(), 45., RUN - 490)
    assert f.state["pending"] is None and not f.state.get("override")


@pytest.mark.parametrize("reason", ["multiple", "unknown", "conflict", "disabled"])
async def test_real_selector_ambiguity_is_not_an_authorized_cancellation(site, reason):
    from custom_components.daikin_cycle_ml.dhw_usage import DhwUsage
    settings, restore = await take(site, None)
    day = {"monday": [(43200, {"operation": "comfort"}), (54000, {"operation": "turn_off"})]}
    row = {"id": "1", "name": "Hot", "days": day, "read_only": False}
    mode = {"current": "missing" if reason == "unknown" else "1",
            "enabled": reason != "disabled", "schedules": [row]}
    parsed = {"tank": mode}
    if reason == "multiple":
        parsed["second"] = dict(mode)
    if reason == "disabled":
        mode["current"] = None
    site._selected_schedule = lambda: {"conflict": "Cold", "disabled": "Hot"}.get(reason)
    site._active_schedule = lambda data: DhwUsage._active_schedule(site, data)
    site.advance(RUN - 180, False, None)
    site.observe(45.)
    active = DhwUsage._current_schedule(site, parsed)
    assert active["enabled"] is False
    assert bool(active.get("selection_unverified")) == (reason != "disabled")
    site.coordinator.dhw_schedule["current"] = active
    await site.follow.async_tick(RUN - 180)
    assert len(settings) == 1 and len(restore) == int(reason == "disabled")


@pytest.mark.parametrize("reason", ["disabled_unknown", "no_end"])
async def test_unknown_boundaries_do_not_allow_a_week_long_hold(site, reason):
    active = site.coordinator.dhw_schedule["current"]
    if reason == "disabled_unknown":
        active["enabled"] = None
    else:
        active["days"]["monday"].pop()
    assert df.override.plan(site, RUN, RUN - 600, dt.UTC) is None


async def test_non_esp_heater_fallback_still_uses_normal_authority(site):
    from custom_components.daikin_cycle_ml.engine.dhw_tank import HEATER
    cloud = {"entity": "water_heater.test", "route": "onecta", "reason": None, "by": "set",
             "target_c": 51., "min": 45., "max": 60., "step": 1.}
    site.target = lambda: cloud
    site.hass.states.async_set(cloud["entity"], "heat_pump", {"temperature": 51.})
    calls = async_mock_service(site.hass, "water_heater", "set_temperature")
    assert await site.follow.turn(True, cloud)
    await site.follow._save(safe=48.)
    site.cache = [(RUN - 600, 50., HEATING | OBSERVED | HEATER)]
    await site.follow.async_tick(RUN - 600)
    assert [call.data["temperature"] for call in calls] == [48.]
    assert not site.follow.state.get("override")
