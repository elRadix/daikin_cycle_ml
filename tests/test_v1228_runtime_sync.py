"""v1.22.8: BUH/defrost/starts counters — source-honest attrs sync with entity."""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from custom_components.daikin_cycle_ml import sensor as S
from custom_components.daikin_cycle_ml.coordinator import DataSnapshot
from tests.test_1012_card_settings_persistence import real_reload  # noqa: F401


# "today" counters and samples at "now - x" fall on yesterday just after
# midnight (CI runs in UTC): run at today 12:00 local, clock running
pytestmark = pytest.mark.usefixtures("at_noon")


def _mk_coord(attrs=None, snap_over=None, cycles=None):
    c = MagicMock()
    c.store = MagicMock()
    c.store.cycles_today.return_value = cycles or []
    c.store.cycles_intersecting.return_value = []
    c.last_attrs = attrs or {}
    snap = {
        "buh_step1_s": 0.0, "buh_step2_s": 0.0, "buh_total_s": 0.0,
        "defrost_count": 0.0, "defrost_duration_s": 0.0,
        "last_defrost_ts": 0.0, "defrost_start_ts": None,
        "prev_defrost": False, "defrost_prior_s": None,
    }
    if snap_over:
        snap.update(snap_over)
    c.runtime_snapshot = snap
    c.entry = None
    return c


def _mk_snap(**over):
    s = DataSnapshot()
    s.state = over.get("state", "idle")
    s.cycle_start_ts = over.get("cycle_start_ts", 0.0)
    s.attrs = over.get("attrs", {})
    return s


# ─── BUH attrs ───

def test_buh_attrs_native_total_s_matches_entity():
    c = _mk_coord(
        attrs={"Stats: Backup heater today (min)": 50.0},
        snap_over={"buh_step1_s": 1000.0, "buh_step2_s": 500.0,
                   "buh_total_s": 1000.0},
    )
    s = _mk_snap()
    a = S._attrs_runtime_buh_today_s(s, c)
    v = S._value_runtime_buh_today_s(s, c)
    assert a["source"] == "native"
    assert a["total_s"] == v == 3000
    assert a["computed_total_s"] == 1000
    assert a["step_split_source"] == "computed"


def test_buh_attrs_computed_total_s_matches_entity():
    c = _mk_coord(
        snap_over={"buh_step1_s": 600.0, "buh_step2_s": 200.0,
                   "buh_total_s": 600.0},
    )
    s = _mk_snap()
    a = S._attrs_runtime_buh_today_s(s, c)
    v = S._value_runtime_buh_today_s(s, c)
    assert a["source"] == "computed"
    assert a["total_s"] == v == 600
    assert a["computed_total_s"] == 600
    assert a["native_min"] is None


def test_buh_attrs_energy_source_is_computed():
    c = _mk_coord(
        attrs={"Stats: Backup heater today (min)": 50.0},
        snap_over={"buh_step1_s": 1000.0, "buh_step2_s": 500.0,
                   "buh_total_s": 1000.0},
    )
    s = _mk_snap()
    a = S._attrs_runtime_buh_today_s(s, c)
    assert a["buh_energy_source"] == "computed"


# ─── Starts attrs ───

def test_starts_attrs_native_source():
    c = _mk_coord(
        attrs={"Stats: Compressor starts today": 12},
        cycles=[{"mode": "heating"}, {"mode": "heating"}, {"mode": "dhw"}],
    )
    s = _mk_snap()
    a = S._attrs_compressor_starts_today(s, c)
    assert a["source"] == "native"
    assert a["native_count"] == 12
    assert a["computed_count"] == 3
    assert a["per_mode_source"] == "computed"


def test_starts_attrs_computed_source():
    c = _mk_coord(cycles=[{"mode": "heating"}, {"mode": "dhw"}])
    s = _mk_snap()
    a = S._attrs_compressor_starts_today(s, c)
    assert a["source"] == "computed"
    assert a["native_count"] is None
    assert a["computed_count"] == 2


def test_starts_attrs_native_entity_matches_value_fn():
    c = _mk_coord(
        attrs={"Stats: Compressor starts today": 7},
        cycles=[{"mode": "heating"}] * 3,
    )
    s = _mk_snap()
    v = S._value_compressor_starts_today(s, c)
    a = S._attrs_compressor_starts_today(s, c)
    assert v == 7
    assert a["source"] == "native"
    assert a["native_count"] == 7


def test_starts_attrs_empty_cycles_no_exception():
    c = _mk_coord()
    s = _mk_snap()
    a = S._attrs_compressor_starts_today(s, c)
    assert a["source"] == "computed"
    assert a["computed_count"] == 0
    assert a["per_mode"] == {"heating": 0, "dhw": 0, "cooling": 0}


# ─── Defrost count attrs ───

def test_defrost_count_attrs_native():
    c = _mk_coord(
        attrs={"Stats: Defrosts today": 6},
        snap_over={"defrost_count": 4.0, "defrost_duration_s": 1800.0},
    )
    s = _mk_snap()
    a = S._attrs_defrost_count_today(s, c)
    assert a["source"] == "native"
    assert a["native_count"] == 6
    assert a["computed_count"] == 4
    assert a["avg_duration_source"] == "computed"


def test_defrost_count_attrs_computed():
    c = _mk_coord(snap_over={"defrost_count": 2.0, "defrost_duration_s": 600.0})
    s = _mk_snap()
    a = S._attrs_defrost_count_today(s, c)
    assert a["source"] == "computed"
    assert a["native_count"] is None
    assert a["computed_count"] == 2
    assert a["avg_duration_s"] == 300.0


def test_defrost_count_zero_no_division_error():
    c = _mk_coord()
    s = _mk_snap()
    a = S._attrs_defrost_count_today(s, c)
    assert a["avg_duration_s"] is None
    assert a["computed_count"] == 0


# ─── Defrost duration attrs ───

def test_defrost_duration_attrs_computed_only():
    c = _mk_coord(
        attrs={"Stats: Defrosts today": 6},
        snap_over={"defrost_count": 4.0, "defrost_duration_s": 1800.0},
    )
    s = _mk_snap()
    a = S._attrs_defrost_duration_today_s(s, c)
    assert a["source"] == "computed"
    assert a["native_available"] is False
    assert a["computed_count"] == 4
    assert a["native_count"] == 6


# ─── MagicMock guards ───

def test_all_counters_reject_magicmock_attrs():
    c = _mk_coord()
    s = _mk_snap()
    s.attrs = MagicMock()
    for fn in (
        S._value_runtime_buh_today_s,
        S._value_compressor_starts_today,
        S._value_defrost_count_today,
    ):
        v = fn(s, c)
        assert isinstance(v, int)
    for afn in (
        S._attrs_runtime_buh_today_s,
        S._attrs_compressor_starts_today,
        S._attrs_defrost_count_today,
        S._attrs_defrost_duration_today_s,
    ):
        a = afn(s, c)
        assert "source" in a


# ─── Empty-attrs + populated-last_attrs (the _resolve_attrs guarantee) ───

def test_resolve_attrs_picks_populated_side():
    c = _mk_coord(
        attrs={
            "Stats: Backup heater today (min)": 10.0,
            "Stats: Compressor starts today": 3,
            "Stats: Defrosts today": 2,
        },
    )
    s = _mk_snap()
    assert S._value_runtime_buh_today_s(s, c) == 600
    assert S._value_compressor_starts_today(s, c) == 3
    assert S._value_defrost_count_today(s, c) == 2


def test_starts_attrs_survives_store_exception():
    """Covers sensor.py:1020-1021 except-branch: store.cycles_today raises."""
    c = _mk_coord()
    c.store.cycles_today.side_effect = Exception("DB down")
    s = _mk_snap()
    a = S._attrs_compressor_starts_today(s, c)
    assert a["computed_count"] == 0
    assert a["per_mode"] == {"heating": 0, "dhw": 0, "cooling": 0}
    assert a["source"] == "computed"


async def _defrost_sensor(c, monkeypatch):
    from types import SimpleNamespace

    c.entry = SimpleNamespace(entry_id="defrost", data={}, runtime_data=c)
    c.hass = SimpleNamespace(config=SimpleNamespace(time_zone="Europe/Brussels", currency="EUR"))
    c.data = _mk_snap()
    c.data.is_hybrid = False
    monkeypatch.setattr(S, "_migrate_entity_ids", lambda *_args: None)
    monkeypatch.setattr(S, "async_remove_stale_entities", lambda *_args: None)
    entities = []
    await S.async_setup_entry(c.hass, c.entry, entities.extend)
    return next(e for e in entities if e.translation_key == "defrost_count_today")


async def test_native_defrost_outage_does_not_publish_conflicting_computed_counter(monkeypatch):
    from datetime import UTC, datetime

    now = datetime(2026, 12, 20, 22, 40, tzinfo=UTC).timestamp()
    monkeypatch.setattr(S, "_now", lambda: now)
    c = _mk_coord(snap_over={"defrost_count": 4.0})
    sensor = await _defrost_sensor(c, monkeypatch)
    c.data.attrs = {"Stats: Defrosts today": 3}
    assert sensor.native_value == 3
    assert sensor.extra_state_attributes["source"] == "native"

    c.data.attrs = {"Stats: Defrosts today": "unavailable"}
    assert sensor.native_value is None
    attrs = sensor.extra_state_attributes
    assert attrs["source"] == "native_missing"
    assert attrs["native_count"] is None
    assert attrs["computed_count"] == 4

    c.data.attrs = {"Stats: Defrosts today": 3}
    assert sensor.native_value == 3
    c.data.attrs = {"Stats: Defrosts today": 4}
    assert sensor.native_value == 4

    # A legitimate native midnight reset is a numeric zero, not unknown.
    now += 60 * 25
    c.data.attrs = {"Stats: Defrosts today": 0}
    assert sensor.native_value == 0
    assert sensor.extra_state_attributes["source"] == "native"


async def test_defrost_counter_uses_computed_when_no_native_daily_observation(monkeypatch):
    from datetime import UTC, datetime

    now = datetime(2026, 12, 20, 22, 58, tzinfo=UTC).timestamp()
    monkeypatch.setattr(S, "_now", lambda: now)
    c = _mk_coord(snap_over={"defrost_count": 4.0})
    sensor = await _defrost_sensor(c, monkeypatch)
    assert sensor.native_value == 4
    assert sensor.extra_state_attributes["source"] == "computed"
    c.data.attrs = {"Stats: Defrosts today": 3}
    assert sensor.native_value == 4  # The first published source owns this day.
    attrs = sensor.extra_state_attributes
    assert attrs["source"] == "computed"
    assert attrs["native_count"] == 3
    assert attrs["computed_count"] == 4
    c.runtime_snapshot["defrost_count"] = 3.0
    assert sensor.native_value is None
    assert sensor.extra_state_attributes["reason_unknown"] == "defrost_counter_regressed"
    c.runtime_snapshot["defrost_count"] = 5.0
    assert sensor.native_value == 5
    now += 60 * 5
    c.data.attrs = {"Stats: Defrosts today": 4, "Stats: Compressor run today (min)": 200}
    c.runtime_snapshot["defrost_count"] = 0.0
    assert sensor.native_value == 0
    assert sensor.extra_state_attributes["source"] == "computed"

    c.runtime_snapshot["defrost_count"] = "invalid"
    assert sensor.native_value == 0

    c.data = None
    assert sensor.native_value is None
    assert sensor.extra_state_attributes is None


@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("restore_path", ["reload", "saved_restart", "next_day", "legacy_numeric"])
async def test_defrost_counter_ha_reload_through_native_gap(hass, monkeypatch, restore_path, at_noon):
    from datetime import UTC, datetime

    from homeassistant.helpers import entity_registry as er, restore_state

    from tests.test_1012_card_settings_persistence import _install

    now = datetime(2026, 12, 20, 22, 40, tzinfo=UTC).timestamp()
    at_noon.move_to(datetime.fromtimestamp(now, UTC))
    monkeypatch.setattr(S, "_now", lambda: now)
    hass.config.time_zone = "Europe/Brussels"
    entry = await _install(hass, "defrost_reload")
    entity_id = er.async_get(hass).async_get_entity_id(
        "sensor", "daikin_cycle_ml", f"daikin_cycle_ml_{entry.entry_id}_defrost_count_today"
    )
    assert entity_id

    async def report(count):
        c = entry.runtime_data
        c.data.attrs = {"Stats: Defrosts today": count}
        c.async_set_updated_data(c.data)
        await hass.async_block_till_done()

    old = entry.runtime_data
    old._defrost_count_today = 4
    await old._persist_runtime_acc()
    await report(3)
    assert hass.states.get(entity_id).state == "3"
    if restore_path != "legacy_numeric":
        await report("unavailable")
        assert hass.states.get(entity_id).state == "unknown"

    if restore_path == "reload":
        assert await hass.config_entries.async_reload(entry.entry_id)
    else:
        # Use the same HA store dump/load used on stop/start. The unload
        # records a separate in-memory state, which async_load replaces.
        cache = restore_state.async_get(hass)
        await cache.async_dump_states()
        assert await hass.config_entries.async_unload(entry.entry_id)
        await cache.async_load()
        if restore_path == "legacy_numeric":
            cached = cache.last_states[entity_id]
            cached.extra_data = restore_state.RestoredExtraData({
                "unique_id": f"daikin_cycle_ml_{entry.entry_id}_defrost_count_today",
                "native_day": "2026-12-20",
            })
        if restore_path == "next_day":
            now += 60 * 25
            at_noon.move_to(datetime.fromtimestamp(now, UTC))
        assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data is not old

    state = hass.states.get(entity_id)
    if restore_path == "next_day":
        assert state.attributes["source"] == "computed"
        await report(0)
        assert hass.states.get(entity_id).state == "0"
    else:
        assert state.state == "unknown"
        assert state.attributes["source"] == "native_missing"
        assert state.attributes["computed_count"] == 4
        await report(2)
        state = hass.states.get(entity_id)
        assert state.state == "unknown"
        assert state.attributes["source"] == "native"
        assert state.attributes["reason_unknown"] == "defrost_counter_regressed"
        assert state.attributes["native_count"] == 2
        await report(3)
        assert hass.states.get(entity_id).state == "3"
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize(
    ("stored_data", "last_source", "last_value", "expected"),
    [
        ({"unique_id": "unrelated", "source": "native", "floor": 99}, "native", "99", None),
        ({"source": "native", "floor": True}, "native", "3", 3),
        ({"source": "computed", "floor": None}, "computed", "0", None),
        ({"source": "computed", "floor": -1}, "computed", "unavailable", None),
        ({"source": "computed", "floor": -1}, None, None, None),
    ],
)
async def test_defrost_restore_rejects_bad_authority_evidence(
    monkeypatch, stored_data, last_source, last_value, expected,
):
    from datetime import UTC, datetime
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    now = datetime(2026, 12, 20, 22, 40, tzinfo=UTC)
    monkeypatch.setattr(S, "_now", now.timestamp)
    sensor = await _defrost_sensor(_mk_coord(), monkeypatch)
    sensor.hass = sensor.coordinator.hass
    data = {"unique_id": sensor.unique_id, "day": "2026-12-20", **stored_data}
    monkeypatch.setattr(sensor, "async_get_last_extra_data", AsyncMock(
        return_value=SimpleNamespace(as_dict=lambda: data),
    ))
    monkeypatch.setattr(sensor, "async_get_last_state", AsyncMock(
        return_value=SimpleNamespace(
            last_updated=now, attributes={"source": last_source}, state=last_value,
        ) if last_source is not None else None,
    ))
    monkeypatch.setattr(S.DaikinCycleMLSensor, "async_added_to_hass", AsyncMock())
    await sensor.async_added_to_hass()
    state = sensor.extra_restore_state_data
    if stored_data.get("unique_id") == "unrelated":
        assert state is None
        sensor.coordinator.data.attrs = {"Stats: Defrosts today": 2}
        assert sensor.native_value == 2
    else:
        assert state.as_dict()["floor"] == expected
