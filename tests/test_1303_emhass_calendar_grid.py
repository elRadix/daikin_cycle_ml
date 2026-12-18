"""EMHASS calendar-day horizons and phase-safe meter evidence."""

from datetime import datetime
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml import emhass_bridge as b
from custom_components.daikin_cycle_ml.emhass_history import History
from homeassistant.helpers import entity_registry as er
from tests.test_877_emhass_bridge import CFG, T, clock, evidence, iso, packets

ENERGY = {
    "state_class": "total_increasing",
    "device_class": "energy",
    "unit_of_measurement": "kWh",
}


def stamp(text):
    return int(datetime.fromisoformat(text).timestamp())


async def capture(hass, freezer, monkeypatch, bridge, first, n, now, topology=None):
    clock(freezer, now)
    run, plan = packets(g=now, n=n, t=first)
    wire = (
        [run, plan, run]
        if topology is None
        else [run | {"status": "no-run", "timestamp": None}, {}, plan, run]
    )
    monkeypatch.setattr(b, "request", AsyncMock(side_effect=wire))
    await bridge.capture(topology)
    return run


@pytest.mark.parametrize(
    ("first", "slots"),
    [
        ("2026-03-28T15:00:00+00:00", 46),
        ("2026-10-24T15:00:00+00:00", 50),
        ("2026-06-05T15:00:00+00:00", 48),
    ],
)
async def test_sync_local_calendar_days(hass, freezer, monkeypatch, first, slots):
    hass.config.time_zone = "Europe/Brussels"
    bridge = b.Bridge(hass, "a", b.CONNECTION(CFG | {"sync": True, "isolated_optimizer": True}))
    t = stamp(first)
    await capture(hass, freezer, monkeypatch, bridge, t, slots, t, {})
    assert bridge.latest is not None and len(bridge.latest.slots) == slots


async def test_sync_still_denies_short_run_on_ordinary_day(hass, freezer, monkeypatch):
    hass.config.time_zone = "Europe/Brussels"
    bridge = b.Bridge(hass, "a", b.CONNECTION(CFG | {"sync": True, "isolated_optimizer": True}))
    t = stamp("2026-06-05T15:00:00+00:00")
    with pytest.raises(ValueError, match="unconfirmed runtime sync"):
        await capture(hass, freezer, monkeypatch, bridge, t, 46, t, {})


@pytest.mark.parametrize("exact", [False, True])
async def test_offset_exact_and_estimated_meter(hass, freezer, monkeypatch, exact):
    meter = er.async_get(hass).async_get_or_create(
        "sensor", "hardware", "phase_meter", suggested_object_id="hp"
    )
    assert meter.entity_id == "sensor.hp"
    bridge = b.Bridge(
        hass,
        "a",
        b.CONNECTION(
            CFG
            | {
                "counter_id": meter.unique_id,
                "baseline": "sensor.base",
                "witness": "sensor.proof",
            }
        ),
    )
    t = T + 900
    await capture(hass, freezer, monkeypatch, bridge, t, 48, t - 60)
    evidence(hass, t=t, role="base", value=0.8)
    bridge.report(t - 60)
    assert t in bridge.baselines
    for i in range(31):
        now = t + i * 60
        clock(freezer, now)
        if not exact or i in (0, 30):
            hass.states.async_set(
                "sensor.hp",
                str(10 + i * 0.01),
                ENERGY | ({"sample_utc": iso(now)} if exact else {}),
            )
        out = bridge.report(now)
    assert out["series"][0]["meter"] == pytest.approx(0.3)
    assert out["series"][0]["exact"] is exact
    assert out["paired_slots"] == int(exact)
    assert out["saved_kwh"] is None
    evidence(hass, t=t, role="proof", value=0.3, generated_at=iso(t - 60))
    out = bridge.report(t + 1800)
    assert out["verified_slots"] == int(exact)
    if exact:
        assert out["saved_kwh"] == pytest.approx(0.5)
    else:
        assert out["saved_kwh"] is None


async def test_phase_change_never_stitches_or_double_counts(hass, freezer, monkeypatch):
    meter = er.async_get(hass).async_get_or_create(
        "sensor", "hardware", "phase_meter", suggested_object_id="hp"
    )
    bridge = b.Bridge(hass, "a", b.CONNECTION(CFG | {"counter_id": meter.unique_id}))
    await capture(hass, freezer, monkeypatch, bridge, T, 48, T - 60)

    def observe(t, kwh):
        clock(freezer, t)
        hass.states.async_set("sensor.hp", str(kwh), ENERGY | {"sample_utc": iso(t)})
        return bridge.report(t)

    observe(T, 10)
    await capture(hass, freezer, monkeypatch, bridge, T + 900, 48, T + 60)
    assert T in bridge.frozen
    assert T + 900 not in bridge.frozen  # previous plan physically occupies this interval
    assert T + 2700 in bridge.frozen
    observe(T + 900, 10.1)
    out = observe(T + 1800, 10.3)
    assert out["paired_slots"] == 1
    assert out["observed_paired_kwh"] == pytest.approx(0.3)
    observe(T + 2700, 10.4)
    out = observe(T + 4500, 10.7)
    assert out["paired_slots"] == 2
    assert out["observed_paired_kwh"] == pytest.approx(0.6)


async def test_reference_preserves_local_minutes_around_half_hour_dst_gap(hass):
    hass.config.time_zone = "Australia/Lord_Howe"
    zone = ZoneInfo(hass.config.time_zone)
    h = History(hass, "a", "A", 1800)

    def ts(day, minute):
        return datetime(2026, 10, day, 2, minute, tzinfo=zone).timestamp()

    h.add(ts(2, 15), 0.3, True)
    h.add(ts(3, 15), 0.5, True)
    h.add(ts(4, 45), 9, True)  # 02:15 does not exist on October 4
    assert h.reference(ts(5, 15)) is None
    h.add(ts(1, 15), 0.4, True)
    assert h.reference(ts(5, 15)) == 0.4


@pytest.mark.parametrize(
    ("invalid", "error"),
    [
        ({"sample_utc": "bad"}, "Invalid isoformat string"),
        ({"sample_utc": iso(T + 3600)}, "invalid boundary"),
        ({"sample_utc": iso(T + 900)}, "outside active plan boundaries"),
    ],
)
async def test_invalid_boundary_invalidates_prior_counter(hass, freezer, invalid, error):
    meter = er.async_get(hass).async_get_or_create(
        "sensor", "hardware", "phase_meter", suggested_object_id="hp"
    )
    bridge = b.Bridge(hass, "a", b.CONNECTION(CFG | {"counter_id": meter.unique_id}))
    clock(freezer, T)
    hass.states.async_set("sensor.hp", "10", ENERGY | {"sample_utc": iso(T)})
    with pytest.raises(ValueError, match="waiting for next boundary"):
        bridge.meter(T)
    assert bridge.counter is not None
    clock(freezer, T + 900)
    hass.states.async_set("sensor.hp", "10.1", ENERGY | invalid)
    with pytest.raises(ValueError, match=error):
        bridge.meter(T + 900)
    assert bridge.counter is None


async def test_reset_inside_transition_is_not_stitched(hass, freezer, monkeypatch):
    meter = er.async_get(hass).async_get_or_create(
        "sensor", "hardware", "phase_meter", suggested_object_id="hp"
    )
    bridge = b.Bridge(hass, "a", b.CONNECTION(CFG | {"counter_id": meter.unique_id}))
    await capture(hass, freezer, monkeypatch, bridge, T, 48, T - 60)
    clock(freezer, T)
    hass.states.async_set("sensor.hp", "10", ENERGY | {"sample_utc": iso(T)})
    bridge.report(T)
    await capture(hass, freezer, monkeypatch, bridge, T + 900, 48, T + 60)
    clock(freezer, T + 900)
    hass.states.async_set("sensor.hp", "1", ENERGY | {"sample_utc": iso(T + 900)})
    bridge.report(T + 900)
    clock(freezer, T + 1800)
    hass.states.async_set("sensor.hp", "11", ENERGY | {"sample_utc": iso(T + 1800)})
    assert bridge.report(T + 1800)["paired_slots"] == 0
