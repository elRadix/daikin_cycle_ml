"""Opt-in HA process replay. Only synthetic history and allowlisted sensor values."""

import hashlib
import json
import os
import time
from pathlib import Path

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import const as k
from custom_components.daikin_cycle_ml.diagnostics import _entities_registry, _source_full
from tests.test_v2_ha_lifecycle_e2e import _set_v2_entities
from tests.test_v2_flap_recovery_e2e import _full_attrs

AGES = {
    448: {
        **_full_attrs(),
        k.ATTR_INV_FREQUENCY_RPS: 25,
        k.ATTR_INDOOR_AMBIENT_R1T: 20,
        k.ATTR_LW_SETPOINT: 30.2,
        k.ATTR_BOILER_OPERATION_DEMAND: False,
        k.V2_STATS_KEY: 0.68,
    },
    388: {k.ATTR_INLET_WATER_R4T: 27.5},
    380: {k.ATTR_BOILER_DHW_DEMAND: False},
    208: {k.ATTR_FLOW_SENSOR: 17},
    88: {
        k.ATTR_LEAVING_WATER_BEFORE_BUH: 31.1,
        k.ATTR_LEAVING_WATER_AFTER_BUH: 31,
        k.V2_STATS_HEAT_KEY: 4.15,
    },
    28: {k.ATTR_OUTDOOR_AIR_R1T: 10.6, k.ATTR_DHW_TANK_TEMP: 15.2, k.ATTR_TARGET_COND_TEMP: 29.18},
    17: {k.ATTR_COP: 7.25},
}
FRAME = {key: value for group in AGES.values() for key, value in group.items()}
METER = "sensor.replay_meter"
START = 1797584934
ROOT = Path(os.environ["AUDIT_DIR"])
PHASE = os.environ["AUDIT_PHASE"]


async def fingerprint(db):
    assert await db.async_integrity_check()
    result = {}
    for table, columns, n in (
        ("cycles", "id,start_ts,end_ts,duration_s,mode,cop_avg", 417),
        ("cop_samples", "id,ts,cop,mode,is_transition_artifact,boiler_active", 16046),
    ):
        async with db._require().execute(
            f"SELECT {columns} FROM {table} WHERE id <= ? ORDER BY id", (n,)
        ) as cur:
            rows = [tuple(row) for row in await cur.fetchall()]
        assert len(rows) == n == len({row[1] for row in rows})
        result[table] = hashlib.sha256(json.dumps(rows).encode()).hexdigest()
    return result


async def populate(db):
    conn = db._require()
    await conn.executemany(
        "INSERT INTO cycles(start_ts,end_ts,duration_s,mode,cop_avg,quality_score) VALUES (?,?,3600,?,5.32,90)",
        [
            (START - 50000 - i * 14400, START - 46400 - i * 14400, "dhw" if i < 99 else "heating")
            for i in range(417)
        ],
    )
    await conn.executemany(
        "INSERT INTO cop_samples(ts,cop,mode) VALUES (?,5.32,'heating')",
        [(START - 300 * i - (14400 if i > 97 else 0),) for i in range(1, 16047)],
    )
    await conn.commit()
    await db.async_rollup_cop_hourly(window_hours=168)
    return await fingerprint(db)


# No cooling, building profile, weather, tariff or solar history in this fixture.
OPTIONAL = [
    "avoided_cost_total",
    "building_heat_balance",
    "building_heat_loss",
    "building_peak_load",
    "building_specific_load",
    "cop_cooling_day",
    "cop_cooling_month",
    "cop_cooling_week",
    "cop_degradation_status",
    "cop_degradation_week_pct",
    "cop_trend_30d",
    "dhw_usage",
    "green_energy_total",
    "heat_cost_total",
    "heat_forecast",
    "heat_per_degree_day",
    "last_month_report",
    "plan",
    "recommended_lwt_trim",
    "savings",
    "savings_total",
    "solar",
]
DURING_HOLD = [
    "cop_dhw_day",
    "cop_dhw_month",
    "cop_dhw_week",
    "cop_normalized_a7w35",
    "cop_vs_datasheet_pct",
    "degree_days_today",
    "heat_surplus",
    "heating_curve_advice",
    "quality_today",
    "thermal_power_live",
]


def audit(hass, entry, held=True):
    report = _entities_registry(hass, entry)
    counts = report["reporting_counts"]
    assert sum(counts.values()) == report["registered"] == report["listed"] == 86
    assert counts["missing"] == counts["unavailable"] == 0
    assert counts["disabled"] == 2, counts
    states = {}
    for row in report["entries"]:
        key = row["unique_id"].split(entry.entry_id + "_")[-1]
        if row["reporting_status"] == "unknown":
            assert row["reason_unknown"], key
            assert key in OPTIONAL or (held and key in DURING_HOLD), key
        states[key] = row["state"]
    assert len(states) == 86
    return states


@pytest.mark.parametrize("backend", ["onecta", "espaltherma_v2", "p1p2"])
async def test_upgrade(hass, freezer, backend, tmp_path, monkeypatch):
    from tests import loop_clock

    monkeypatch.setattr(hass.loop, "time", loop_clock.moving())
    await hass.config.async_set_time_zone("Europe/Brussels")
    freezer.move_to("2026-12-18 09:01:26+00:00")
    assert time.time() == START - 448
    directory = ROOT / backend
    hass.config.config_dir = str(directory)
    entry = MockConfigEntry(
        domain=k.DOMAIN,
        entry_id="replay",
        data={
            "model": "epra12eav3",
            "source_type": "auto",
            "source_sensor": "sensor.althermasensors",
        },
        options={"power_sensor_entity": METER, "retention_enabled": False},
    )
    path = directory / ".storage" / k.DB_FILENAME_TEMPLATE.format(entry_id=entry.entry_id)
    if PHASE == "seed":
        assert not path.exists()
    else:
        assert path.exists()
        before = json.loads((directory / "seed.json").read_text())["history"]
    entry.add_to_hass(hass)
    last = 448
    for age, values in AGES.items():
        freezer.tick(last - age)
        _set_v2_entities(hass, values)
        last = age
    freezer.tick(last)
    hass.states.async_set(METER, "645", {"unit_of_measurement": "W"})
    assert await hass.config_entries.async_setup(entry.entry_id)
    result = {}
    try:
        await hass.async_block_till_done()
        c = entry.runtime_data
        if PHASE == "seed":
            before = await populate(c.db)
        result["history"] = before
        assert await fingerprint(c.db) == before
        if PHASE != "seed":
            assert c.data.retained_individual and c.data.cop is None
            reports = _source_full(hass, c)["selected_entities"]
            assert len(reports) == 22 and all(r["available"] for r in reports)
            assert sum(r["age_s"] <= 120 for r in reports) == 7
            assert c.data.report_hold == "reports_out_of_window"
            assert await c.db.async_count_cop_samples() == 16046
            assert float(audit(hass, entry)["cop_today"]) == 5.32
            freezer.tick(30)
            await c.async_refresh()
            await hass.async_block_till_done()
            states = audit(hass, entry)
            for key in (
                "cop_today",
                "cop_combined_today",
                "spf_season",
                "spf_ytd",
                "scop_running_365d",
                "cop_mean_day",
            ):
                assert float(states[key]) == 5.32
            assert c.data.cop_combined_today["samples_today"] == 97
            assert float(states["electrical_power_estimated"]) == 645
            assert not c.data.cop and await c.db.async_count_cop_samples() == 16046
            assert not any(v["el"] for v in c.energy_snapshot.values())
            result.update(registered=len(states), recent=7, inputs=len(reports), daily_samples=97)
            result["handoffs"] = await handoffs(hass, backend, directory, tmp_path)
            if PHASE == "restart":
                result.update(await exercise(hass, entry, freezer, backend, tmp_path))
        assert await fingerprint(c.db) == before
    finally:
        assert await hass.config_entries.async_unload(entry.entry_id)
    (directory / (PHASE + ".json")).write_text(json.dumps(result))


async def exercise(hass, entry, freezer, backend, tmp_path):
    c = entry.runtime_data
    device = None
    if os.getenv("NCO_UPSTREAM"):
        from tests.ha_native_matrix import DEVICES

        device = await hass.async_add_executor_job(DEVICES[backend], tmp_path)
        assert await device.read() == device.baseline
    freezer.move_to("2026-12-18 21:00:00+00:00")
    for i in range(301):
        freezer.tick(60)
        frame = dict(FRAME)
        if device:
            expected = device.baseline + ((i // 60) % 2)
            if i % 60 == 0:
                await device.write(hass, expected)
            observed = await device.read()
            assert observed == expected
            frame[k.ATTR_LW_SETPOINT] = observed if backend == "espaltherma_v2" else 30.2 + observed
        if 160 <= i < 166:
            frame[k.ATTR_DEFROST_OPERATION] = True
        if 190 <= i < 220:
            frame[k.ATTR_3WAY_VALVE] = "On:DHW"
            frame[k.ATTR_IU_OPERATION_MODE] = "DHW"
        _set_v2_entities(hass, frame)
        hass.states.async_set(METER, "645", {"unit_of_measurement": "W"})
        await c.async_refresh()
        await hass.async_block_till_done()
        assert c.last_update_success and not c.data.errors
        energy = c.energy_snapshot
        minutes = i if i < 119 else i - 118
        # Changing the active defrost signal breaks the two endpoint pairs.
        minutes -= int(i >= 160) + int(i >= 166)
        assert sum(v["el"] for v in energy.values()) == pytest.approx(minutes * 0.645 / 60)
        if i < 160:
            assert energy["heating"]["th"] == pytest.approx(minutes * 4.15 / 60)
        if 160 <= i < 166:
            assert c.data.cop is None
        elif i in (100, 205, 300):
            assert c.data.mode == ("dhw" if i == 205 else "heating")
            assert c.data.cop == pytest.approx(4.15 / 0.645, abs=0.001)
    assert energy["dhw"]["el"] == pytest.approx(0.3225)
    # First five minutes settle, six minutes of defrost and two mode changes.
    expected = [*range(6, 157, 5), *range(167, 188, 5), *range(197, 218, 5), *range(227, 298, 5)]
    async with c.db._require().execute(
        "SELECT ts,mode FROM cop_samples WHERE id>16046 ORDER BY ts"
    ) as cur:
        samples = [(int((ts - 1797627600) / 60), mode) for ts, mode in await cur.fetchall()]
    assert samples == [(m, "dhw" if 197 <= m <= 217 else "heating") for m in expected]
    audit(hass, entry, held=False)
    return dict(
        ticks=i + 1, upstream=device is not None, samples=len(samples), dhw_kwh=energy["dhw"]["el"]
    )


async def handoffs(hass, backend, directory, tmp_path):
    """Two independent HA processes share only SQLite and a simulated device snapshot."""
    from dataclasses import replace
    from uuid import uuid4

    from tests.test_1086_fleet import CASES, CURVE, GUARD, make

    generation = uuid4().hex
    results = {}
    for feature, (_, owner, _, _, initial, _) in CASES.items():
        if owner != backend and not (feature == GUARD and backend == "p1p2"):
            continue
        for return_pending in (False, True):
            label = feature + ("-return" if return_pending else "-apply")
            root = directory / label
            scratch = tmp_path / label
            scratch.mkdir()
            state = root / "device.json"
            if PHASE == "upgrade":
                root.mkdir()
                site = await make(hass, root, feature)
                await site.start()
                assert await site.run(cleanup=True) == "deleting"
                assert await site.run() == "removed"
                assert await site.run() == "sending"
                if return_pending:
                    site.observe()
                    assert await site.run() == "confirmed"
                    assert await site.run(rollback=True) == "returning"
                assert await site.run() == "waiting_readback"
                assert site.history == ["disable", "remove_disabled"]
                snapshot = dict(epoch=generation, now=site.now, counter=site.live.generation,
                                readings=site.live.conditions.readings, original=site.original)
                state.write_text(json.dumps(snapshot))
                results[label] = "pending"
                continue

            # Never initialize the existing journal on the new boot. Rebuild only
            # service doubles and profile inputs in the new HA instance.
            previous = json.loads(state.read_text())
            assert previous["epoch"] != generation and (root / "unit.db").is_file()
            site = await make(hass, scratch, feature)
            assert previous["original"] == site.original
            site.journal = replace(site.journal, path=root / "unit.db")
            site.now = previous["now"]
            c = site.live.conditions
            site.live = replace(site.live, legacy="absent", generation=previous["counter"],
                                cleanup=True, rollback=True, conditions=replace(
                                    c, readings=tuple(previous["readings"]),
                                    frame=replace(c.frame, observed=site.now)))
            assert await site.run(independent=False) == "unqualified"
            assert await site.run(independent=True) == "waiting_readback"
            assert not site.calls and not site.history

            # Only a newer observation may reconcile the pending step. The
            # curve changes just one point before this simulated shutdown.
            site.now += 1
            readings = list(initial)
            if not return_pending:
                if feature == CURVE:
                    readings[0] = CASES[feature][-1][0]
                else:
                    readings = list(CASES[feature][-1])
            site.live = replace(site.live, generation=site.live.generation+1, conditions=replace(
                c, readings=tuple(readings), frame=replace(c.frame, observed=site.now)))
            assert await site.run() == "confirmed", label
            if not return_pending:
                assert await site.run() == "returning"
                site.observe()
                assert await site.run() == "confirmed"
            assert len(site.calls) == int(not return_pending)
            assert site.live.conditions.readings == initial
            assert await site.run() == "recreating"
            assert await site.run() == "handback_pending"
            assert await site.run() == "enabling"
            assert await site.run() == "restored"
            assert await site.run() == "restored"
            assert site.history == ["recreate_disabled", "enable"]
            results[label] = "restored"
    return results
