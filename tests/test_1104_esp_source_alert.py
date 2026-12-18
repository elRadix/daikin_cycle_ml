"""Replayed #1104 source reports and explicit Home Assistant outages."""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml.binary_sensor import _is_source_stale
from custom_components.daikin_cycle_ml.const import (
    SOURCE_TYPE_AUTO,
    SOURCE_TYPE_INDIVIDUAL,
    SOURCE_TYPE_MONOLITHIC,
)
from custom_components.daikin_cycle_ml.coordinator import DataSnapshot, _AlertDelivery
from custom_components.daikin_cycle_ml.engine.alert_texts import message_parts
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from tests.test_coordinator_alerts import _bare_coord

PRIMARY = "sensor.test_heat_source"
SECONDARY = "sensor.test_second_heat_source"
UNRELATED = "sensor.test_independent_packet_witness"


def _coord(hass, mode=SOURCE_TYPE_MONOLITHIC):
    c = _bare_coord()
    c.hass = hass
    c.source_type = mode
    c.source_entity = PRIMARY
    c.individual_prefix = "sensor.test"
    c._emit_alert = AsyncMock(return_value=_AlertDelivery(succeeded=True))
    c._record_detected_alert = AsyncMock()

    async def bounded_refresh(_label, task):
        await task

    c._bounded_refresh = bounded_refresh
    c._refresh_7d_rollups = AsyncMock(return_value=None)
    return c


def _snap(ids=None, *, missing=()):
    return DataSnapshot(
        source_entity_ids=ids, missing_attrs=list(missing),
        last_success_ts=datetime.now().timestamp(),
    )


def _sent(c):
    return [call.args[0] for call in c._emit_alert.await_args_list if call.args[0].alert_type == "source_stale"]


def _clock(t):
    return datetime.fromisoformat(f"2026-12-16T{t}+01:00")


@pytest.mark.parametrize("source_only", [False, True])
async def test_quiet_mqtt_trace_stays_measurement_stale_without_critical_alert(hass, freezer, source_only):
    """Project the observed HVAC-only changes; broker packets are not source writes."""
    c = _coord(hass)
    freezer.move_to(_clock("20:11:02.600"))  # First poll minus reported age.
    hass.states.async_set(PRIMARY, "Online", {"lwt_c": 22.7, "room_c": 20.8})
    await c._async_dispatch_alerts(_snap((PRIMARY,)), source_only=source_only)
    packets = (
        ("20:12:02.584", None),
        ("20:12:32.601", {"lwt_c": 22.6, "room_c": 20.8}),
        ("20:13:02.591", None), ("20:13:32.585", None),
        ("20:14:02.584", None), ("20:14:32.590", None),
        ("20:15:02.590", {"lwt_c": 22.6, "room_c": 20.7}),
    )
    polls = (
        ("20:12:01.690", 59.09), ("20:12:31.700", 89.09), ("20:13:01.710", 29.10),
        ("20:13:31.700", 59.10), ("20:14:01.720", 89.11), ("20:14:31.690", 119.09),
        ("20:15:01.700", 149.09), ("20:15:31.710", 29.11),
    )
    packet = iter(packets)
    event = next(packet, None)
    for clock, observed_age in polls:
        while event is not None and event[0] <= clock:
            ts, projection = event
            freezer.move_to(_clock(ts))
            hass.states.async_set(UNRELATED, ts)
            if projection is not None:
                hass.states.async_set(PRIMARY, "Online", projection)
            event = next(packet, None)
        freezer.move_to(_clock(clock))
        state = hass.states.get(PRIMARY)
        last = state.last_reported.timestamp()
        snap = DataSnapshot(source_entity_ids=(PRIMARY,), last_success_ts=last)
        assert _clock(clock).timestamp() - snap.last_success_ts == pytest.approx(observed_age, abs=0.011)
        assert _is_source_stale(snap, c) is (observed_age > 120)
        await c._async_dispatch_alerts(snap, source_only=source_only)
    assert not _sent(c)


@pytest.mark.parametrize("source_only", [False, True])
@pytest.mark.parametrize(("mode", "seen", "after"), [
    (SOURCE_TYPE_MONOLITHIC, (PRIMARY,), (PRIMARY,)),
    (SOURCE_TYPE_INDIVIDUAL, (PRIMARY, SECONDARY), ()),
    (SOURCE_TYPE_AUTO, (PRIMARY, SECONDARY), ()),
])
async def test_selected_explicit_outage_debounces_and_recovers(hass, freezer, mode, seen, after, source_only):
    c = _coord(hass, mode)
    for entity_id in seen:
        hass.states.async_set(entity_id, "20")
    await c._async_dispatch_alerts(_snap(seen), source_only=source_only)
    hass.states.async_set(PRIMARY, STATE_UNAVAILABLE)
    freezer.tick(121)
    if len(seen) > 1:
        assert not c._source_stale_alert(_snap((SECONDARY,), missing=("flow",)))
        hass.states.async_set(SECONDARY, STATE_UNAVAILABLE)
        freezer.tick(120)
        assert not c._source_stale_alert(_snap(after))
        freezer.tick(1)
    hass.states.async_set(UNRELATED, "22")
    for entity_id in seen:
        hass.states.async_set(entity_id, STATE_UNAVAILABLE)
    await c._async_dispatch_alerts(_snap(after), source_only=source_only)
    [alert] = _sent(c)
    assert alert.severity == "critical"
    assert "ESPAltherma source unavailable in Home Assistant" in alert.message
    hass.states.async_set(PRIMARY, STATE_UNKNOWN)
    assert not c._source_stale_alert(_snap(after))
    hass.states.async_set(PRIMARY, "20")
    assert not c._source_stale_alert(_snap((PRIMARY,)))


def test_esp_outage_excludes_cold_start_and_rebinding(hass, freezer):
    c = _coord(hass, SOURCE_TYPE_AUTO)
    hass.states.async_set(PRIMARY, STATE_UNAVAILABLE)
    freezer.tick(121)
    assert not c._source_stale_alert(_snap())
    hass.states.async_set(PRIMARY, "20")
    assert not c._source_stale_alert(_snap((PRIMARY,)))
    hass.states.async_remove(PRIMARY)
    assert not c._source_stale_alert(_snap(()))
    hass.states.async_set(SECONDARY, "21")
    assert not c._source_stale_alert(_snap((SECONDARY,), missing=("flow",)))
    hass.states.async_set(PRIMARY, STATE_UNAVAILABLE)
    freezer.tick(121)
    assert not c._source_stale_alert(_snap(()))
    assert not c._source_stale_alert(_snap((SECONDARY,)))
    c.individual_prefix = "sensor.changed"
    hass.states.async_set(SECONDARY, STATE_UNAVAILABLE)
    freezer.tick(121)
    assert not c._source_stale_alert(_snap(()))


@pytest.mark.parametrize("source_only", [False, True])
async def test_brief_sensor_removal_does_not_log_a_critical_outage(hass, freezer, source_only):
    c = _coord(hass)
    hass.states.async_set(PRIMARY, "Online")
    snap = _snap((PRIMARY,))
    assert not c._source_stale_alert(snap)
    freezer.tick(126.2)
    assert _is_source_stale(snap, c)
    hass.states.async_remove(PRIMARY)
    await c._async_dispatch_alerts(snap, source_only=source_only)
    freezer.tick(30)
    hass.states.async_set(UNRELATED, "22")
    await c._async_dispatch_alerts(snap, source_only=source_only)
    hass.states.async_set(PRIMARY, "Online")
    assert not c._source_stale_alert(_snap((PRIMARY,)))
    assert not _sent(c)
    assert not c._record_detected_alert.await_count


def test_sustained_sensor_removal_uses_first_missing_observation(hass, freezer):
    c = _coord(hass, SOURCE_TYPE_INDIVIDUAL)
    for entity_id in (PRIMARY, SECONDARY):
        hass.states.async_set(entity_id, "20")
    assert not c._source_stale_alert(_snap((PRIMARY, SECONDARY)))
    freezer.tick(300)
    hass.states.async_remove(PRIMARY)
    hass.states.async_set(SECONDARY, STATE_UNAVAILABLE)
    assert not c._source_stale_alert(_snap(()))
    freezer.tick(120)
    assert not c._source_stale_alert(_snap(()))
    freezer.tick(1)
    assert c._source_stale_alert(_snap(()))

    # Unknown isn't proof of an outage, and it breaks the absence timer.
    hass.states.async_set(PRIMARY, STATE_UNKNOWN)
    assert not c._source_stale_alert(_snap(()))
    hass.states.async_remove(PRIMARY)
    assert not c._source_stale_alert(_snap(()))

    # An explicitly unavailable state replaces the missing observation.
    hass.states.async_set(PRIMARY, STATE_UNAVAILABLE)
    assert not c._source_stale_alert(_snap(()))
    freezer.tick(121)
    assert c._source_stale_alert(_snap(()))


@pytest.mark.parametrize("lang", ["en", "nl", "fr", "it"])
def test_explicit_esp_outage_has_qualified_localized_copy(lang):
    parts = message_parts("source_stale", {"source_type": "espaltherma_unavailable"}, lang)
    assert all("ESPAltherma" in parts[key] and "P1/P2" not in parts[key] for key in ("title", "what"))


def test_unrecognized_source_keeps_generic_alert_context(hass):
    c = _coord(hass, "unrecognized")
    assert c._source_outage_context() is None


async def test_individual_entities_quiet_then_unavailable_and_recovered(hass, freezer):
    """Simulate the 17 selected readings in the v2 report with synthetic values."""
    from custom_components.daikin_cycle_ml.const import (
        ATTR_3WAY_VALVE, ATTR_COP, ATTR_DHW_TANK_TEMP, ATTR_INDOOR_AMBIENT_R1T,
        ATTR_INV_FREQUENCY_RPS, ATTR_LEAVING_WATER_BEFORE_BUH, ATTR_OUTDOOR_AIR_R1T,
        DEFAULT_INDIVIDUAL_PREFIX, V2_STATS_KEY,
    )
    from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
    from custom_components.daikin_cycle_ml.engine.espaltherma_v2.slug import make_json_key
    from tests.test_v2_flap_recovery_e2e import _full_attrs
    from tests.test_v2_ha_lifecycle_e2e import _make_entry, _patch_platforms, _teardown

    _patch_platforms(hass)
    entry = _make_entry(hass, "quiet_v2", SOURCE_TYPE_INDIVIDUAL)
    c = DaikinCycleMLCoordinator(hass, entry)
    c._emit_alert = AsyncMock(return_value=_AlertDelivery(succeeded=True))
    readings = {
        **_full_attrs(), ATTR_INV_FREQUENCY_RPS: 25, ATTR_DHW_TANK_TEMP: 43.0,
        ATTR_INDOOR_AMBIENT_R1T: 21.0, ATTR_LEAVING_WATER_BEFORE_BUH: 35.0, V2_STATS_KEY: 1.2,
    }
    del readings[ATTR_COP]
    for label, value in readings.items():
        slug = make_json_key("R1T-Outdoor air temp." if label == ATTR_OUTDOOR_AIR_R1T else label)
        binary = isinstance(value, bool) or label == ATTR_3WAY_VALVE
        prefix = ("binary_" if binary else "") + DEFAULT_INDIVIDUAL_PREFIX
        state = ("on" if value is True else "off") if binary else str(value)
        hass.states.async_set(prefix + slug, state)

    async def poll():
        c.data = await c._async_update_data()
        assert c.data.errors == 0
        return _is_source_stale(c.data, c)

    try:
        assert not await poll()
        ids = c.data.source_entity_ids
        assert len(ids) == 17 and not c.data.missing_attrs
        freezer.tick(142)
        assert await poll()
        assert not _sent(c)
        # One new report recovers the freshness sensor after a single poll.
        freezer.tick(30)
        hass.states.async_set(ids[0], hass.states.get(ids[0]).state)
        assert not await poll()
        assert not _sent(c)
        for eid in ids:
            hass.states.async_set(eid, STATE_UNAVAILABLE)
        freezer.tick(120)
        await poll()
        assert not _sent(c)
        freezer.tick(1)
        await poll()
        [alert] = _sent(c)
        assert alert.severity == "critical"
        hass.states.async_set(ids[0], "25")
        assert not await poll()
        assert len(_sent(c)) == 1
    finally:
        await _teardown(hass, entry)


@pytest.mark.parametrize("observed_before_step", [True, False])
async def test_wall_step_cannot_instantly_age_explicit_outage(hass, monkeypatch, observed_before_step):
    """A forward wall-clock correction must not turn a short disconnect into an alert."""
    from custom_components.daikin_cycle_ml import coordinator as co

    c = _coord(hass)
    wall = 1797610000.0
    clock = [wall, 1000.0]
    monkeypatch.setattr(co, "time", SimpleNamespace(time=lambda: clock[0], monotonic=lambda: clock[1]))
    hass.states.async_set(PRIMARY, "on", timestamp=wall)
    snap = _snap((PRIMARY,))
    assert not c._esp_outage_alert(snap, 60)
    hass.states.async_set(PRIMARY, STATE_UNAVAILABLE, timestamp=wall + 1)
    if observed_before_step:
        clock[:] = [wall + 2, 1002.0]
        assert not c._esp_outage_alert(snap, 60)
    clock[:] = [wall + 122, 1020.0]
    assert not c._esp_outage_alert(snap, 60)
    threshold_mono = 1061.0 if observed_before_step else 1080.0
    clock[:] = [wall + 180, threshold_mono]
    assert not c._esp_outage_alert(snap, 60)
    clock[:] = [wall + 181, threshold_mono + 1]
    assert c._esp_outage_alert(snap, 60)
