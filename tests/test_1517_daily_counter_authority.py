"""HA-local, source-honest daily meter transitions."""
from datetime import datetime
from unittest.mock import MagicMock

import pytest

from custom_components.daikin_cycle_ml import sensor as S
from custom_components.daikin_cycle_ml.coordinator import DataSnapshot

READINGS = {
    "compressor_starts_today": ("Stats: Compressor starts today", 3, 5, 6),
    "runtime_compressor_today": ("Stats: Compressor run today (min)", 3, 300, 360),
    "runtime_buh_today": ("Stats: Backup heater today (min)", 3, 300, 360),
    "defrost_count_today": ("Stats: Defrosts today", 3, 5, 6),
}


@pytest.mark.parametrize("role", READINGS)
async def test_daily_meters_do_not_switch_to_computed_on_complete_counterless_frame(
    hass, monkeypatch, role,
):
    now = datetime.fromisoformat("2026-03-28T22:59:30+00:00").timestamp()
    monkeypatch.setattr(S, "_now", lambda: now)
    hass.config.time_zone = "Europe/Brussels"
    c = MagicMock()
    c.hass = hass
    c.entry.entry_id = "same-report"
    c.entry.data = {}
    c.entry.runtime_data = c
    c.store.cycles_today.return_value = []
    c.store.cycles_intersecting.return_value = []
    c.runtime_snapshot = {"defrost_count": 1, "buh_total_s": 1}
    c.data = DataSnapshot()
    c.last_attrs = {}
    c.data.is_hybrid = False
    entities = []
    await S.async_setup_entry(hass, c.entry, entities.extend)
    entity = next(e for e in entities if e.translation_key == role)
    entity.hass = hass

    raw, _, today, recovered = READINGS[role]
    is_runtime = role.startswith("runtime")
    c.data.attrs = {raw: today / 60 if is_runtime else today}
    assert entity.native_value == today
    assert entity.extra_state_attributes["source"] == "native"

    c.data.attrs = {}
    c.data.report_hold = "missing_source"
    assert entity.native_value is None

    c.data.attrs = {"Operation Mode": "Heating", "INV frequency (rps)": 20}
    c.data.report_hold = None  # detector has enough inputs; daily counter still absent
    assert entity.native_value is None
    assert entity.extra_state_attributes["source"] == "native_missing"

    c.data.attrs = {raw: 3}
    assert entity.native_value is None  # lower same-day report is not a reset
    c.data.attrs = {raw: recovered / 60 if is_runtime else recovered}
    assert entity.native_value == recovered

    now += 60  # March 29 00:00:30 Brussels, still March 28 UTC
    c.data.attrs = {raw: 0}
    assert entity.native_value == 0
    assert entity.extra_state_attributes["source"] == "native"


from tests.test_588_card_setup import real_reload  # noqa: F401


@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("restore_path", ["reload", "saved_restart", "next_day"])
async def test_daily_counter_authority_survives_real_ha_restore(
    hass, monkeypatch, at_noon, restore_path,
):
    import json
    from homeassistant.helpers import entity_registry as er, restore_state
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    from custom_components.daikin_cycle_ml.const import DOMAIN
    from tests.test_588_card_setup import FIX

    def now(when):
        stamp = datetime.fromisoformat(when)
        at_noon.move_to(stamp)
        return stamp.timestamp()

    current = now("2026-03-29T21:40:00+00:00")
    monkeypatch.setattr(S, "_now", lambda: current)
    hass.config.time_zone = "Europe/Brussels"
    eid = "sensor.local_day_test"
    seed = json.loads(FIX.read_text())["source"]["attributes"]
    seed = {k: v for k, v in seed.items() if k not in {row[0] for row in READINGS.values()}}
    hass.states.async_set(eid, "Online", seed)
    entry = MockConfigEntry(domain=DOMAIN, data={"source_sensor": eid, "model": "erga08evh7"},
                            options={"compressor_rps_threshold": 3})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    entity_ids = {
        role: er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{DOMAIN}_{entry.entry_id}_{role}")
        for role in READINGS
    }
    assert all(entity_ids.values())

    # If detector accounting already started from the fixture, it legitimately
    # owns that day. Choose the next local midnight for a clean native start.
    current = now("2026-03-29T22:00:30+00:00")
    async def report(attrs):
        c = entry.runtime_data
        c.data.attrs = attrs
        c.data.last_sample_ts = c.data.last_success_ts = current
        c.data.report_hold = None
        c.async_set_updated_data(c.data)
        await hass.async_block_till_done()

    def set_native(value):
        return {**seed, **{row[0]: value for row in READINGS.values()}}

    await report(set_native(0))
    current = now("2026-03-29T22:20:00+00:00")
    await report(set_native(5))
    for role, entity_id in entity_ids.items():
        state = hass.states.get(entity_id)
        assert state.state == ("300" if role.startswith("runtime") else "5")
        assert state.attributes["source"] == "native"

    await report(seed)
    assert all(hass.states.get(entity_id).state == "unknown" for entity_id in entity_ids.values())
    if restore_path == "reload":
        assert await hass.config_entries.async_reload(entry.entry_id)
    else:
        cache = restore_state.async_get(hass)
        await cache.async_dump_states()
        assert await hass.config_entries.async_unload(entry.entry_id)
        await cache.async_load()
        if restore_path == "next_day":
            current = now("2026-03-30T22:00:30+00:00")
            hass.states.async_set(eid, "Online", set_native(0))
        assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    if restore_path != "next_day":
        await report(set_native(4))
        for entity_id in entity_ids.values():
            assert hass.states.get(entity_id).state == "unknown"
            assert hass.states.get(entity_id).attributes["reason_unknown"].endswith("regressed")
        await report(set_native(6))
        for role, entity_id in entity_ids.items():
            assert hass.states.get(entity_id).state == ("360" if role.startswith("runtime") else "6")
    else:
        await report(set_native(0))
        assert all(hass.states.get(entity_id).state == "0" for entity_id in entity_ids.values())
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("role", READINGS)
async def test_v1_computed_first_positive_is_not_replaced_by_late_native(hass, monkeypatch, role):
    now = datetime.fromisoformat("2026-12-20T14:00:00+00:00").timestamp()
    monkeypatch.setattr(S, "_now", lambda: now)
    c = MagicMock()
    c.hass = hass
    c.entry.entry_id = "computed-first"
    c.entry.data = {}
    c.entry.runtime_data = c
    c.store.cycles_today.return_value = [{"start_ts": now - 60, "end_ts": now - 20, "mode": "heating"}]
    c.store.cycles.return_value = []
    c.store.cycles_intersecting.return_value = c.store.cycles_today.return_value
    c.runtime_snapshot = {
        "defrost_count": 1, "buh_total_s": 1, "buh_step1_s": 1, "buh_defrost_s": 1,
    }
    c.data = DataSnapshot(attrs={"Operation Mode": "Heating", "INV frequency (rps)": 20})
    c.last_attrs = {}
    entities = []
    await S.async_setup_entry(hass, c.entry, entities.extend)
    entity = next(e for e in entities if e.translation_key == role)
    entity.hass = hass

    expected = 40 if role == "runtime_compressor_today" else 1
    assert entity.native_value == expected
    assert entity.extra_state_attributes["source"] == "computed"
    c.data.attrs[READINGS[role][0]] = 5
    assert entity.native_value == expected
    attrs = entity.extra_state_attributes
    assert attrs["source"] == "computed"
    if role == "runtime_buh_today":
        assert attrs["total_s"] == attrs["defrost_s"] == expected
    if role == "runtime_compressor_today":
        assert attrs["heating_s"] == expected


@pytest.mark.parametrize("role", READINGS)
async def test_last_nights_snapshot_cannot_select_the_new_local_days_authority(hass, monkeypatch, role):
    now = datetime.fromisoformat("2026-03-28T22:59:30+00:00").timestamp()
    monkeypatch.setattr(S, "_now", lambda: now)
    hass.config.time_zone = "Europe/Brussels"
    c = MagicMock()
    c.hass = hass
    c.entry.entry_id = "old-day-snapshot"
    c.entry.data = {}
    c.entry.runtime_data = c
    c.runtime_snapshot = {"defrost_count": 1, "buh_total_s": 1}
    raw = READINGS[role][0]
    c.last_attrs = {}
    c.data = DataSnapshot(attrs={raw: 3}, last_sample_ts=now, last_success_ts=now)
    entities = []
    await S.async_setup_entry(hass, c.entry, entities.extend)
    entity = next(e for e in entities if e.translation_key == role)
    entity.hass = hass
    assert entity.native_value == (180 if role.startswith("runtime") else 3)
    now += 60
    assert entity.native_value is None
    c.data.last_sample_ts = c.data.last_success_ts = now
    c.data.attrs = {raw: 0}
    assert entity.native_value == 0


@pytest.mark.parametrize(("saved", "prior_value", "prior_source", "restored"), [
    ({"source": "native", "floor": 5}, None, None, 5),
    ({"source": "native", "floor": -1}, "3", "native", 3),
    ({"source": "computed", "floor": True}, "0", "computed", None),
    ({"source": "computed", "floor": None}, "4", "computed", 4),
    ({"source": "computed", "floor": None}, "unknown", "computed", None),
    ({"source": "computed", "floor": None}, "8", "native", None),
    ({"source": "native", "floor": None}, None, None, None),
    ({"source": None, "native_day": "2026-03-29"}, "2", "native", 2),
    ({"source": "native", "floor": 99, "unique_id": "unrelated"}, "99", "native", None),
])
async def test_daily_counter_saved_authority_is_bound_to_matching_identity_and_day(
    hass, monkeypatch, saved, prior_value, prior_source, restored,
):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    stamp = datetime.fromisoformat("2026-03-29T13:00:00+02:00")
    monkeypatch.setattr(S, "_now", stamp.timestamp)
    hass.config.time_zone = "Europe/Brussels"
    c = MagicMock()
    c.hass = hass
    c.entry.entry_id = "restore-identity"
    c.entry.data = {}
    c.entry.runtime_data = c
    c.data = DataSnapshot()
    entities = []
    await S.async_setup_entry(hass, c.entry, entities.extend)
    entity = next(e for e in entities if e.translation_key == "defrost_count_today")
    entity.hass = hass
    assert entity.extra_restore_state_data is None
    data = {"unique_id": entity.unique_id, "day": "2026-03-29", **saved}
    monkeypatch.setattr(entity, "async_get_last_extra_data", AsyncMock(
        return_value=SimpleNamespace(as_dict=lambda: data),
    ))
    monkeypatch.setattr(entity, "async_get_last_state", AsyncMock(
        return_value=SimpleNamespace(
            last_updated=stamp, attributes={"source": prior_source}, state=prior_value,
        ) if prior_value is not None else None,
    ))
    monkeypatch.setattr(S.DaikinCycleMLSensor, "async_added_to_hass", AsyncMock())
    await entity.async_added_to_hass()
    state = entity.extra_restore_state_data
    if data["unique_id"] != entity.unique_id:
        assert state is None
    else:
        assert state.as_dict()["floor"] == restored

    c.data = None
    assert entity.native_value is None
    assert entity.extra_state_attributes is None


async def test_nondefrost_meter_has_no_computed_authority_in_initial_partial_report(hass, monkeypatch):
    stamp = datetime.fromisoformat("2026-03-29T13:00:00+02:00")
    monkeypatch.setattr(S, "_now", stamp.timestamp)
    c = MagicMock()
    c.hass = hass
    c.entry.entry_id = "partial-counter-frame"
    c.entry.data = {}
    c.entry.runtime_data = c
    c.data = DataSnapshot(report_hold="partial_source")
    c.runtime_snapshot = {"buh_total_s": 1}
    entities = []
    await S.async_setup_entry(hass, c.entry, entities.extend)
    entity = next(e for e in entities if e.translation_key == "runtime_buh_today")
    entity.hass = hass
    assert entity.native_value is None
    assert entity.extra_state_attributes["reason_unknown"] == "daily_meter_source_incomplete"
    assert entity.extra_restore_state_data is None
    c.data.attrs = {"Stats: Backup heater today (min)": 0}
    assert entity.native_value == 0
