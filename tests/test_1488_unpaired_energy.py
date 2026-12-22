"""Regression: meter-only electricity is disjoint from paired COP."""
from datetime import datetime, UTC, timedelta
from types import SimpleNamespace
import pytest
from homeassistant.core import State
from custom_components.daikin_cycle_ml.engine.unpaired_energy import (
    Ledger, Endpoint, trusted, payload_for_day,
)
from custom_components.daikin_cycle_ml.const import (
    ATTR_FLOW_SENSOR, ATTR_INLET_WATER_R4T, ATTR_LEAVING_WATER_AFTER_BUH,
)
from tests.test_508_period_reports_coordinator import _coord, _mk_db

POWER = "sensor.wp_power"
BRIDGE = "sensor.wp_source"
AT = datetime(2026, 12, 22, 12, tzinfo=UTC)
ROLES = {ATTR_FLOW_SENSOR: 15, ATTR_INLET_WATER_R4T: 25, ATTR_LEAVING_WATER_AFTER_BUH: 29}
START = AT.replace(hour=0).timestamp()
DAY = "2026-12-22"


def point(offset, watts="1000", unit="W", mode="heating", receipt=None, source=BRIDGE):
    now = AT + timedelta(seconds=offset)
    state = State(POWER, watts, {"unit_of_measurement": unit, "device_class": "power"},
                  last_reported=now if receipt is None else receipt)
    read = trusted(state, POWER, now.timestamp())
    return Endpoint(now.timestamp(), read, source, mode, AT.timestamp()-1) if read else None


def ledger(existing=None):
    return Ledger(DAY, "UTC", START, START + 86400, existing)


@pytest.mark.parametrize("value,unit,expected", [
    ("1000", "W", 1000), ("1", "kW", 1000), ("0", "W", 0),
    ("nan", "W", None), ("inf", "W", None), ("-1", "W", None),
    ("unknown", "W", None), ("1", "kWh", None),
])
def test_read(value, unit, expected):
    p = point(0, watts=value, unit=unit)
    assert (p.read.watts if p else None) == expected


@pytest.mark.parametrize("kind", ["gap", "mode", "source", "replayed", "missing", "no_rejection", "rewind"])
def test_disjoint_intervals(kind):
    l = ledger()
    l.observe(point(0), False)
    p = point(30)
    if kind == "gap":
        p = point(60)
    if kind == "mode":
        p = point(30, mode="dhw")
    if kind == "source":
        p = point(30, source="sensor.other")
    if kind == "replayed":
        p = point(30, receipt=AT)
    if kind == "missing":
        p = None
    if kind == "rewind":
        p = point(-5)
    l.observe(p, kind != "no_rejection")
    assert l.payload["modes"] == {}


async def test_ledger_keeps_legacy_denominator_and_restores(tmp_path):
    db = await _mk_db(tmp_path)
    try:
        coord = _coord(db)
        coord.hass = SimpleNamespace(config=SimpleNamespace(time_zone="UTC"))
        coord.detector = SimpleNamespace(state="running")
        coord._maybe_reset_daily_accumulators(AT.timestamp())
        coord._last_energy_tick_ts = AT.timestamp()
        coord._unpaired_ledger = ledger()
        coord._unpaired_ledger.observe(point(0), False)
        for t, attrs, cop in [(30, ROLES, 4), (60, {}, None), (90, ROLES, 4)]:
            coord._tick_energy(attrs, AT.timestamp()+t, "heating", 1000, cop,
                               unpaired_point=point(t))
        assert coord._ensure_energy_acc()["heating"]["el"] == pytest.approx(1/60)
        await coord._persist_unpaired()
        raw = await db.async_get_model_state("unpaired_energy_acc." + DAY)
        assert payload_for_day(raw, DAY, "UTC") == raw
        assert raw["modes"]["heating"]["el"] == pytest.approx(1/120)
        assert raw["modes"]["heating"]["duration_s"] == 30
        l = ledger(raw)
        l.observe(point(60), True)
        l.observe(point(90), True)
        assert l.payload == raw  # no previous endpoint survived restart
        assert not await db.async_commit_unpaired_energy("unpaired_energy_acc." + DAY, None, {**raw, "through": raw["through"]+1})
        assert await db.async_commit_unpaired_energy("unpaired_energy_acc." + DAY, None, raw)
    finally:
        await db.async_close()


# Append to tests/test_1488_unpaired_energy.py (standalone tests).
from custom_components.daikin_cycle_ml.coordinator import DataSnapshot
from custom_components.daikin_cycle_ml.const import (
    ATTR_OPERATION_MODE, ATTR_WATER_PUMP_OPERATION, ATTR_INV_FREQUENCY_RPS,
    ATTR_BUH_STEP1, ATTR_BUH_STEP2, ATTR_DEFROST_OPERATION,
)


@pytest.mark.parametrize("change,allowed", [
    ("valid_speed", True), ("fallback", True), ("no_ledger", False),
    ("split_meter", False), ("idle", False), ("dhw", False),
    ("hybrid", False), ("bivalent", False), ("mode_mismatch", False),
    ("no_cycle", False), ("other_source", False), ("zero_speed", False),
    ("pump_off", False), ("buh_on", False), ("defrost", False),
    ("buh_uncertain", False), ("boiler", False), ("stale_source", False),
    ("unknown_source", False), ("source_wrong_entity", False),
    ("meter_missing", False), ("meter_mismatch", False), ("threshold", False),
])
def test_refresh_endpoint_exact_source_and_meter(change, allowed):
    c = _coord()
    c.power_sensor, c.source_entity = POWER, BRIDGE
    c._unpaired_ledger = ledger()
    c.options = {}
    attrs = {ATTR_OPERATION_MODE: "Heating", ATTR_WATER_PUMP_OPERATION: True,
             ATTR_BUH_STEP1: False, ATTR_BUH_STEP2: False, ATTR_DEFROST_OPERATION: False}
    snap = DataSnapshot(attrs=attrs, state="running", mode="heating",
                        cycle_start_ts=AT.timestamp()-60, source_entity_ids=(BRIDGE,), power_w=1000)
    src = State(BRIDGE, "Online", last_reported=AT)
    meter = State(POWER, "1000", {"unit_of_measurement":"W", "device_class":"power"}, last_reported=AT)
    if change == "valid_speed": attrs[ATTR_INV_FREQUENCY_RPS] = 20
    if change == "no_ledger": c._unpaired_ledger = None
    if change == "split_meter": c.buh_power_sensor = "sensor.backup"
    if change == "idle": snap.state = "idle"
    if change == "dhw": snap.mode = "dhw"
    if change == "hybrid": snap.is_hybrid = True
    if change == "bivalent": snap.is_bivalent = True
    if change == "mode_mismatch": attrs[ATTR_OPERATION_MODE] = "Cooling"
    if change == "no_cycle": snap.cycle_start_ts = 0
    if change == "other_source": snap.source_entity_ids = ("sensor.other",)
    if change == "zero_speed": attrs[ATTR_INV_FREQUENCY_RPS] = 0
    if change == "pump_off": attrs[ATTR_WATER_PUMP_OPERATION] = False
    if change == "buh_on": attrs[ATTR_BUH_STEP1] = True
    if change == "defrost": attrs[ATTR_DEFROST_OPERATION] = True
    if change == "buh_uncertain": del attrs[ATTR_BUH_STEP2]
    if change == "boiler": snap.boiler_active = True
    if change == "stale_source": src = State(BRIDGE, "Online", last_reported=AT-timedelta(seconds=46))
    if change == "unknown_source": src = State(BRIDGE, "unavailable", last_reported=AT)
    if change == "source_wrong_entity": src = State("sensor.other", "Online", last_reported=AT)
    if change == "meter_missing": c.power_sensor = None
    if change == "meter_mismatch": snap.power_w = 1100
    if change == "threshold": c.options["fallback_power_threshold_w"] = 1000
    p = c._unpaired_endpoint(AT.timestamp(), snap, meter, src)
    assert (p is not None) == allowed


@pytest.mark.parametrize("key,val", [
    ("version", 0), ("day", "2026-12-21"), ("zone", "Europe/Brussels"),
    ("start", -1), ("end", -1), ("through", True), ("through", float("nan")),
    ("modes", []), ("modes", {"unknown": {"el": 1, "duration_s": 1}}),
    ("modes", {"heating": {"el": -1, "duration_s": 30}}),
    ("modes", {"heating": {"el": 1, "duration_s": 0}}),
    ("modes", {"heating": {"el": 1, "duration_s": 1000000}}),
    ("modes", {"heating": {"el": "1", "duration_s": 30}}),
    ("modes", {"heating": {"duration_s": 30}}),
])
def test_invalid_checkpoint(key, val):
    l = ledger()
    l.observe(point(0),False); l.observe(point(30),True)
    assert payload_for_day({**l.payload, key:val}, DAY, "UTC") is None


@pytest.mark.parametrize("date,length", [("2026-03-29",23),("2026-10-25",25)])
def test_dst_checkpoint(date, length):
    from zoneinfo import ZoneInfo
    day = datetime.fromisoformat(date).replace(tzinfo=ZoneInfo("Europe/Brussels"))
    start, end = day.timestamp(), (day + timedelta(days=1)).timestamp()
    assert end-start == length*3600
    l = Ledger(date, "Europe/Brussels", start,end,None)
    assert payload_for_day(l.payload,date,"Europe/Brussels")==l.payload
    assert payload_for_day(l.payload,date,"UTC") is None

from unittest.mock import AsyncMock, MagicMock
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from custom_components.daikin_cycle_ml.const import SOURCE_TYPE_MONOLITHIC
from custom_components.daikin_cycle_ml.coordinator import DataSnapshot


def test_checkpoint_day_text_and_missing_state():
    assert payload_for_day({}, "2026-12-22T00:00:00", "UTC") is None
    assert trusted(None, POWER, AT.timestamp()) is None
    assert trusted(State(BRIDGE,"1000",{"unit_of_measurement":"W"},last_reported=AT),POWER,AT.timestamp()) is None


async def test_prepare_unpaired_rollover_and_failed_restore(freezer):
    freezer.move_to(AT)
    c = _coord()
    c.hass = SimpleNamespace(config=SimpleNamespace(time_zone="UTC"))
    c.power_sensor = POWER
    c._unpaired_ledger = ledger()
    c._unpaired_ledger.observe(point(0),False)
    assert c._unpaired_ledger.previous is not None
    await c._prepare_unpaired(AT.timestamp())  # no database => continuity break
    assert c._unpaired_ledger.previous is None
    c._unpaired_ledger = None
    assert c.unpaired_energy_snapshot == {}
    c._break_unpaired()
    c.db = SimpleNamespace(async_get_model_state=AsyncMock(return_value=None),
                           async_commit_unpaired_energy=AsyncMock(return_value=True))
    await c._prepare_unpaired(AT.timestamp())
    assert c._unpaired_ledger is not None
    c._unpaired_ledger.observe(point(0),False)
    c._unpaired_ledger.observe(point(30),True)
    await c._persist_unpaired()
    assert c.unpaired_energy_snapshot["heating"]["el"] > 0
    tomorrow = AT + timedelta(days=1)
    freezer.move_to(tomorrow)
    assert c.unpaired_energy_snapshot == {}
    c.db.async_get_model_state.side_effect = OSError("transient read failure")
    await c._prepare_unpaired(tomorrow.timestamp())
    assert c._unpaired_ledger is None
    c.db.async_get_model_state.side_effect = None
    c.db.async_get_model_state.return_value = {"version":1}
    await c._prepare_unpaired(tomorrow.timestamp())
    assert c._unpaired_ledger is None
    c.db.async_get_model_state.return_value = None
    await c._prepare_unpaired(tomorrow.timestamp())
    assert c._unpaired_ledger is not None
    assert c._unpaired_ledger.day == tomorrow.date().isoformat()
    c.power_sensor = None
    await c._prepare_unpaired(tomorrow.timestamp())
    assert c._unpaired_ledger.previous is None


async def test_persistence_conflict_preserves_committed_view(freezer):
    freezer.move_to(AT)
    c = _coord(SimpleNamespace(async_commit_unpaired_energy=AsyncMock(return_value=False)))
    c._unpaired_ledger=ledger()
    c.hass=SimpleNamespace(config=SimpleNamespace(time_zone="UTC"))
    c._unpaired_ledger.observe(point(0),False)
    c._unpaired_ledger.observe(point(30),True)
    await c._persist_unpaired()
    assert c.unpaired_energy_snapshot == {}
    assert c._unpaired_ledger.payload["modes"]["heating"]["el"] > 0


def test_break_individual_invalidates_unpaired_endpoint():
    c = _coord()
    c.detector = MagicMock()
    c._unpaired_ledger=ledger()
    c._unpaired_ledger.observe(point(0),False)
    c._break_individual_interval(AT.timestamp())
    assert c._unpaired_ledger.previous is None
    c.detector.interrupt_interval.assert_called_once()


@pytest.mark.parametrize("kind", ["nonhyd", "no_meter", "no_state", "wrong_mode", "subcadence"])
async def test_partial_hold_keeps_only_qualified_exact_frame(kind):
    c = _coord()
    c.source_type = SOURCE_TYPE_MONOLITHIC
    c.source_entity, c.power_sensor = BRIDGE, POWER
    c._last_energy_tick_ts = AT.timestamp()
    c._unpaired_ledger=ledger()
    c._unpaired_ledger.observe(point(0),False)
    now = AT+timedelta(seconds=30)
    attrs = {ATTR_OPERATION_MODE:"Heating", ATTR_WATER_PUMP_OPERATION:True,
             ATTR_BUH_STEP1:False, ATTR_BUH_STEP2:False, ATTR_DEFROST_OPERATION:False}
    snap = DataSnapshot(attrs=attrs, missing_attrs=[ATTR_INLET_WATER_R4T],
                        source_entity_ids=(BRIDGE,), last_sample_ts=now.timestamp())
    source=State(BRIDGE,"Online",last_reported=now)
    meter=State(POWER,"1000",{"unit_of_measurement":"W","device_class":"power"},last_reported=now)
    c.hass=SimpleNamespace(states=SimpleNamespace(get=lambda entity: meter if entity == POWER else None))
    c.detector=SimpleNamespace(state="running",snapshot=lambda:{"mode":"heating","start_ts":AT.timestamp()-1})
    c._persist_unpaired=AsyncMock()
    async def hold(value):
        c._break_unpaired()
        return value
    c._frozen_with_history=hold
    if kind=="nonhyd": snap.missing_attrs=[ATTR_OPERATION_MODE]
    if kind=="no_meter": c.power_sensor=None
    if kind=="no_state": c.hass.states.get=lambda entity:None
    if kind=="wrong_mode": attrs[ATTR_OPERATION_MODE]="Cooling"
    if kind=="subcadence":
        c._last_unpaired_hold_persist_ts=now.timestamp()-1
    assert await c._freeze_with_unpaired_meter(snap,source) is snap
    if kind=="subcadence":
        assert c._unpaired_ledger.payload["modes"]["heating"]["duration_s"]==30
        assert c._last_energy_tick_ts==now.timestamp()
    else:
        assert c._unpaired_ledger.payload["modes"]=={}
        assert c._last_energy_tick_ts==AT.timestamp()
    c._persist_unpaired.assert_not_awaited()


async def test_isolated_checkpoint_exception_and_memory_db(tmp_path):
    memory = CycleDB(":memory:")
    assert not await memory.async_commit_unpaired_energy("unpaired_energy_acc.x", None, {})
    db=await _mk_db(tmp_path)
    try:
        # Failure after BEGIN cannot leak any row into an unrelated later commit.
        with pytest.raises(ValueError):
            await db.async_commit_unpaired_energy("unpaired_energy_acc.bad",None,{"bad":float("nan")})
        await db.async_set_model_state("unrelated", {"ok":True})
        assert await db.async_get_model_state("unpaired_energy_acc.bad") is None
        assert await db.async_get_model_state("unrelated") == {"ok":True}
        await db.async_set_model_state("unpaired_energy_acc.null", None)
        assert not await db.async_commit_unpaired_energy("unpaired_energy_acc.null", None, {"new":1})
    finally:
        await db.async_close()


def test_legacy_paired_energy_without_meter_only_ledger():
    c = _coord()
    c.hass = SimpleNamespace(config=SimpleNamespace(time_zone="UTC"))
    c.detector = SimpleNamespace(state="running")
    c._maybe_reset_daily_accumulators(AT.timestamp())
    c._last_energy_tick_ts = AT.timestamp()
    c._unpaired_ledger = None
    c._tick_energy(ROLES, AT.timestamp() + 30, "heating", 1000, 4)
    assert c._ensure_energy_acc()["heating"]["el"] == pytest.approx(1/120)
    assert c.unpaired_energy_snapshot == {}

@pytest.mark.parametrize("recorded_zone,valid", [
    ("UTC",True), ("Etc/UTC",True), ("Etc/GMT",True),
    ("Europe/Brussels",False), ("Bad/Zone",False), (None,False),
])
def test_exact_civil_bound_alias_keeps_original_provenance(recorded_zone,valid):
    l=ledger()
    l.observe(point(0),False); l.observe(point(30),True)
    payload={**l.payload,"zone":recorded_zone}
    result=payload_for_day(payload, DAY, "Etc/UTC")
    assert (result is not None)==valid
    if valid:
        assert result==payload and result["zone"]==recorded_zone


async def test_same_civil_scope_alias_and_real_shift_do_not_relabel(tmp_path,freezer):
    freezer.move_to(AT)
    db=await _mk_db(tmp_path)
    try:
        c=_coord(db); c.hass=SimpleNamespace(config=SimpleNamespace(time_zone="UTC"))
        c.power_sensor=POWER
        await c._prepare_unpaired(AT.timestamp())
        c._unpaired_ledger.observe(point(0),False); c._unpaired_ledger.observe(point(30),True)
        await c._persist_unpaired()
        expected=c.unpaired_energy_snapshot
        original=await db.async_get_model_state("unpaired_energy_acc."+DAY)
        assert expected["heating"]["el"]==pytest.approx(1/120)
        c.hass.config.time_zone="Etc/UTC"
        assert c.unpaired_energy_snapshot==expected
        l=c._unpaired_ledger
        await c._prepare_unpaired(AT.timestamp()+31)
        assert c._unpaired_ledger is l
        c._unpaired_ledger.observe(point(60),True)
        await c._persist_unpaired()
        assert c.unpaired_energy_snapshot["heating"]["el"]==pytest.approx(1/60)
        saved=await db.async_get_model_state("unpaired_energy_acc."+DAY)
        assert saved["zone"]==original["zone"]=="UTC"
        # Reload under the equivalent alias uses the original committed data.
        fresh=_coord(db); fresh.hass=c.hass; fresh.power_sensor=POWER
        await fresh._prepare_unpaired(AT.timestamp()+61)
        assert fresh.unpaired_energy_snapshot==c.unpaired_energy_snapshot
        fresh.hass.config.time_zone="Europe/Brussels"
        assert fresh.unpaired_energy_snapshot=={}
        await fresh._prepare_unpaired(AT.timestamp()+62)
        assert fresh._unpaired_ledger is None
        assert await db.async_get_model_state("unpaired_energy_acc."+DAY)==saved
        # Switching back restores the original amount, not a new sample.
        fresh.hass.config.time_zone="UTC"
        await fresh._prepare_unpaired(AT.timestamp()+63)
        assert fresh.unpaired_energy_snapshot["heating"]["el"]==pytest.approx(1/60)
        fresh._unpaired_ledger.observe(point(90),True)
        assert fresh._unpaired_ledger.payload==saved
        # Actual next midnight starts a new day, while the old row survives.
        midnight=AT.replace(hour=0)+timedelta(days=1)
        freezer.move_to(midnight)
        assert fresh.unpaired_energy_snapshot=={}
        await fresh._prepare_unpaired(midnight.timestamp())
        assert fresh._unpaired_ledger.day=="2026-12-23"
        assert fresh.unpaired_energy_snapshot=={}
        assert await db.async_get_model_state("unpaired_energy_acc."+DAY)==saved
    finally:
        await db.async_close()
