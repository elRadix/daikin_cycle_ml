"""Regression #1965: missing observations and delayed state transitions."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from homeassistant.config_entries import ConfigEntryState
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import const
from tests.test_v2_ha_lifecycle_e2e import _set_mono_state
from tests.test_v161_energy_guard import SEED_TS, _acc, _bare_runtime

AT = datetime(2026, 12, 1, 12, tzinfo=UTC)
ENTITY = "sensor.althermasensors"
METER = "sensor.test_heat_pump_power"


def _meter(hass):
    hass.states.async_set(METER, "1000", {
        "unit_of_measurement": "W", "device_class": "power", "state_class": "measurement",
    })


def _electrical(c):
    return sum(value["el"] for value in _acc(c).values())


@pytest.mark.parametrize("kind", ["removed", "unavailable", "unknown", "partial", "transition", "steady", "cap"])
async def test_real_entry_tick_continuity(hass, freezer, kind, caplog):
    freezer.move_to(AT)
    _set_mono_state(hass)
    running = {**hass.states.get(ENTITY).attributes,
               const.ATTR_INV_FREQUENCY_RPS: "30", const.ATTR_BUH_STEP1: "OFF"}
    buh = {**running, const.ATTR_BUH_STEP1: "ON", const.ATTR_DEFROST_OPERATION: "ON"}
    _set_mono_state(hass, running)
    _meter(hass)
    entry = MockConfigEntry(
        domain=const.DOMAIN,
        data={"model": "epra12eav3", const.CONF_SOURCE_TYPE: "monolithic", "source_sensor": ENTITY},
        options={"power_sensor_entity": METER},
        version=1,
    )
    entry.add_to_hass(hass)
    try:
        assert await hass.config_entries.async_setup(entry.entry_id)
        c = entry.runtime_data
        # First fully observed regular interval establishes a live heating run.
        freezer.tick(timedelta(seconds=30))
        _meter(hass)
        _set_mono_state(hass, running)
        await c.async_refresh()
        assert c.detector.state == "running"
        initial_el, initial_buh = _electrical(c), c._buh_total_s
        if kind in {"removed", "unavailable", "unknown", "partial"}:
            freezer.tick(timedelta(seconds=30))
            if kind == "removed":
                hass.states.async_remove(ENTITY)
            elif kind in {"unavailable", "unknown"}:
                hass.states.async_set(ENTITY, kind, running)
            else:
                _set_mono_state(hass, {const.ATTR_BUH_STEP1: "OFF"})
            await c.async_refresh()
            assert _electrical(c) == pytest.approx(initial_el)
            assert c._buh_total_s == pytest.approx(initial_buh)
            freezer.tick(timedelta(seconds=51.1))
        else:
            freezer.tick(timedelta(seconds=400 if kind == "cap" else 81.1))
        _meter(hass)
        _set_mono_state(hass, buh if kind == "transition" else running)
        await c.async_refresh()
        expected = 81.1 / 3600 if kind == "steady" else 300 / 3600 if kind == "cap" else 0
        assert _electrical(c) - initial_el == pytest.approx(expected)
        assert c._buh_total_s == pytest.approx(initial_buh)
        if kind == "transition":
            assert any("energy tick gap" in r.getMessage() and "applied 0.0s" in r.getMessage()
                       for r in caplog.records)
        previous_el = _electrical(c)
        freezer.tick(timedelta(seconds=30))
        _meter(hass)
        _set_mono_state(hass, running)
        await c.async_refresh()
        assert _electrical(c) - previous_el == pytest.approx(30 / 3600)
    finally:
        if entry.state is ConfigEntryState.LOADED:
            assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize(("prior", "current", "expected"), [
    ((False, False), (True, False), (0, 0, 0)),
    ((True, False), (True, True), (81.1, 0, 81.1)),
    ((False, True), (True, True), (0, 81.1, 81.1)),
    ((True, True), (True, True), (81.1, 81.1, 81.1)),
])
def test_long_gap_buh_only_books_previously_observed_steps(prior, current, expected):
    c = _bare_runtime()
    def attrs(steps):
        return {const.ATTR_BUH_STEP1: steps[0], const.ATTR_BUH_STEP2: steps[1]}
    c._tick_buh_and_defrost(attrs(prior), SEED_TS)
    c._tick_buh_and_defrost(attrs(current), SEED_TS + 81.1)
    assert (c._buh_step1_s, c._buh_step2_s, c._buh_total_s) == pytest.approx(expected)


@pytest.mark.parametrize("still_on", [True, False])
@pytest.mark.parametrize("missing_first", [False, True])
def test_interrupted_defrost_never_adds_unobserved_duration(still_on, missing_first):
    c = _bare_runtime()
    c._tick_buh_and_defrost({const.ATTR_DEFROST_OPERATION: True}, SEED_TS + 30)
    c._tick_buh_and_defrost({const.ATTR_DEFROST_OPERATION: True}, SEED_TS + 60)
    c._runtime_interval_missing = True
    if missing_first:
        c._tick_buh_and_defrost({const.ATTR_BUH_STEP1: False}, SEED_TS + 75)
    c._tick_buh_and_defrost({const.ATTR_DEFROST_OPERATION: still_on}, SEED_TS + 90)
    assert c._defrost_count_today == 1
    assert c._defrost_duration_s == pytest.approx(30)
    assert c._prev_defrost is still_on


async def test_failure_after_acquisition_does_not_discard_the_next_interval(hass, freezer, monkeypatch):
    freezer.move_to(AT)
    _set_mono_state(hass)
    running = {**hass.states.get(ENTITY).attributes, const.ATTR_INV_FREQUENCY_RPS: "30"}
    _set_mono_state(hass, running)
    _meter(hass)
    entry = MockConfigEntry(
        domain=const.DOMAIN,
        data={"model": "epra12eav3", const.CONF_SOURCE_TYPE: "monolithic", "source_sensor": ENTITY},
        options={"power_sensor_entity": METER},
        version=1,
    )
    entry.add_to_hass(hass)
    try:
        assert await hass.config_entries.async_setup(entry.entry_id)
        c = entry.runtime_data
        async def sample():
            freezer.tick(timedelta(seconds=30))
            _meter(hass)
            _set_mono_state(hass, running)
            await c.async_refresh()

        await sample()
        initial = _electrical(c)

        async def fails_after_acquisition(_now):
            raise RuntimeError("artificial reporting failure after both ticks")

        with monkeypatch.context() as patch:
            patch.setattr(c, "_persist_accumulators_bounded", fails_after_acquisition)
            await sample()
            assert c.data.errors == 1
            assert _electrical(c) - initial == pytest.approx(30 / 3600)
            assert not c._energy_interval_missing
            assert not c._runtime_interval_missing
        await sample()
        assert _electrical(c) - initial == pytest.approx(60 / 3600)
    finally:
        if entry.state is ConfigEntryState.LOADED:
            assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("still_on", [True, False])
async def test_real_defrost_recovery_can_lack_the_defrost_bit(hass, freezer, still_on):
    freezer.move_to(AT)
    _set_mono_state(hass)
    running = {**hass.states.get(ENTITY).attributes, const.ATTR_INV_FREQUENCY_RPS: "30"}
    active = {**running, const.ATTR_DEFROST_OPERATION: "ON"}
    _set_mono_state(hass, running)
    _meter(hass)
    entry = MockConfigEntry(
        domain=const.DOMAIN,
        data={"model": "epra12eav3", const.CONF_SOURCE_TYPE: "monolithic", "source_sensor": ENTITY},
        options={"power_sensor_entity": METER},
        version=1,
    )
    entry.add_to_hass(hass)
    try:
        assert await hass.config_entries.async_setup(entry.entry_id)
        c = entry.runtime_data

        async def sample(frame):
            freezer.tick(timedelta(seconds=30))
            _meter(hass)
            if frame is None:
                hass.states.async_remove(ENTITY)
            else:
                _set_mono_state(hass, frame)
            await c.async_refresh()

        await sample(active)
        await sample(active)
        count = c._defrost_count_today
        duration = c._defrost_duration_s
        assert count == 1 and duration == pytest.approx(30)
        await sample(None)
        partial = dict(active)
        partial.pop(const.ATTR_DEFROST_OPERATION)
        await sample(partial)
        recovered = active if still_on else running
        await sample(recovered)
        assert c._defrost_count_today == count
        assert c._defrost_duration_s == pytest.approx(duration)
        await sample(recovered)
        assert c._defrost_duration_s == pytest.approx(duration + (30 if still_on else 0))
    finally:
        if entry.state is ConfigEntryState.LOADED:
            assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("buh_on", [False, True])
def test_missing_detector_does_not_infer_compressor_heat(buh_on):
    """Without a detector, only independently observed BUH power may accrue."""
    from tests.test_v161_energy_guard import _bare

    c = _bare()
    del c.detector
    c._tick_energy(
        {const.ATTR_BUH_STEP1: buh_on}, SEED_TS + 30,
        "heating", 1000.0, 4.0,
    )
    assert _acc(c)["heating"]["th"] == 0.0
    assert _acc(c)["heating"]["el"] == pytest.approx(30 / 3600 if buh_on else 0)
    assert c._last_energy_tick_ts == SEED_TS + 30
