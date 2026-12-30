"""Registered HA signed transport, cache/clock chronology and actual entry reload."""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing
from types import SimpleNamespace as NS

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml.native_fleet import PREFIX, holding
from custom_components.daikin_cycle_ml.native_observation import observe, source
from custom_components.daikin_cycle_ml.native_profiles import SUN
from homeassistant.helpers import entity_registry as er
from tests import loop_clock
from tests.test_1086_device_reports import wire
from tests.test_1086_live_provider import blueprint, call, pilot, real_reload  # noqa:F401
from tests.test_1086_profiles import edit


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("clock_rollback", [False, True])
async def test_solar_signed_recovery_requires_post_effect_observation(
    hass, tmp_path, monkeypatch, freezer, hass_admin_user, clock_rollback
):
    monkeypatch.setattr(hass.loop, "time", loop_clock.moving())
    entry, runtime, sensor, _, trim, _ = await pilot(
        hass, tmp_path, monkeypatch, freezer, "onecta", "act", standalone=True
    )
    user = hass_admin_user.id
    registry = er.async_get(hass)
    origin = registry.async_get(sensor)
    bridge = hass.config_entries.async_get_entry(origin.config_entry_id)
    target = registry.async_get_or_create(
        "number",
        bridge.domain,
        "hp",
        suggested_object_id="hp",
        device_id=origin.device_id,
        config_entry=bridge,
    ).entity_id
    feedback = registry.async_get_or_create(
        "sensor",
        bridge.domain,
        "hp_feedback",
        suggested_object_id="hp_feedback",
        device_id=origin.device_id,
        config_entry=bridge,
    ).entity_id
    cfg = dict(entry.data)
    cfg.pop("p1p2_map", None)
    hass.config_entries.async_update_entry(entry, data=cfg)
    now = time.time()
    cycleid = registry.async_get_entity_id(
        "sensor", "daikin_cycle_ml", f"daikin_cycle_ml_{entry.entry_id}_cycle_state"
    )
    cycle = hass.states.get(cycleid)
    auto = dict(
        cycle.attributes["automation"],
        room_c=20,
        outdoor_c=12,
        running=True,
        run_min=90,
        defrost=False,
        curve_learning=False,
        safe_to_adjust=True,
        solar_boost={
            "want": True,
            "boost": dict(
                start=now - 20,
                end=now + 7200,
                extra_k=0.6,
                heat_kwh=6,
                boost_kwh=1.5,
                window_spare_kwh=4.2,
            ),
        },
    )

    def ready():
        c = entry.runtime_data
        c._heat_loss = {"published": True}
        c.indoor_temp_entity = "sensor.indoor"
        c.backtest = {"history_days": 15, "blueprints": {SUN: {"days": 15}}}
        c.solar_plan = {"learning": {"skill": 0.8}}
        c.energy_setup = {
            "lines": {"solar": {"forecast_entries": ["pv"]}, "import_price": {"status": "found"}}
        }
        c.day_plan = {"now": now, "house": {"ok": True, "cop": "measured"}, "price_kind": "dynamic"}

    def publish(value):
        c = entry.runtime_data
        c.data.last_sample_ts = c.data.last_success_ts = time.time()
        hass.states.async_set(target, str(value), {"min": -10, "max": 10}, force_update=True)
        hass.states.async_set(feedback, str(value), {"unit_of_measurement": "K"}, force_update=True)
        hass.states.async_set(
            cycleid,
            cycle.state,
            dict(cycle.attributes, controls={"onecta": {"lwt_offset": target}}, automation=auto),
        )

    async def command(action, **kw):
        return await call(hass, entry, action, user=user, **kw)

    async def scan():
        runtime.schedule()
        await hass.async_block_till_done(wait_background_tasks=True)
        return runtime.status["functions"][SUN]

    try:
        ready()
        publish(0)
        await hass.async_block_till_done(wait_background_tasks=True)
        request = edit(await command("read_profiles"), SUN)
        await command("save_profile", **dict(request, mode="act"))
        await scan()
        s = await wire(hass, tmp_path, NS(), SUN, entry.entry_id)
        s.pin.update(expires=now + 3600)
        s.save()
        seq = 0

        async def report(value, **flags):
            nonlocal seq
            seq += 1
            freezer.tick(2)
            publish(value)
            await hass.async_block_till_done(wait_background_tasks=True)
            await s.call(await s.packet(seq, value, **flags))
            return await scan()

        await report(0)
        await report(0)
        for n in range(31):
            ts = now - 15 * 86400 + n * 43200
            for stamp in (ts - 1801, ts):
                await hass.async_add_executor_job(
                    observe,
                    runtime.journal,
                    source(runtime, cycle),
                    stamp,
                    stamp,
                    1,
                    0,
                    True,
                    "native.observation." + SUN,
                )
        assert await scan() == "awaiting_consent"
        view = await command("read_profiles")
        row = view["profiles"][SUN]
        writes = async_mock_service(hass, "number", "set_value")
        await command(
            "authorize_function",
            feature=SUN,
            scope=row["scope"],
            revision=view["revision"],
            ticket=row["function"]["ticket"],
        )
        assert await scan() == "waiting_readback" and len(writes) == 1

        def sent_marker():
            with closing(sqlite3.connect(runtime.journal.path)) as db:
                row = db.execute(
                    "SELECT value_json FROM model_state WHERE key=?", (PREFIX + SUN,)
                ).fetchone()
                return json.loads(json.loads(row[0])[1])["sent"]

        sent = await hass.async_add_executor_job(sent_marker)
        wanted = writes[0].data["value"]
        assert sent == time.time()
        await report(wanted)
        assert await hass.async_add_executor_job(holding, runtime.journal) == {SUN: True}
        assert await report(4.0) in ("manual_takeover", "recovery_required")
        view = await command("read_profiles")
        await command("stop_function", feature=SUN, revision=view["revision"])
        # Same-load signed transport explicitly rejects a prior measurement.
        seq += 1
        await s.call(await s.packet(seq, 0.0, measured=sent), error="stale_measurement")
        assert (
            len(writes) == 1 and (await hass.async_add_executor_job(holding, runtime.journal))[SUN]
        )
        # Reload the real HA integration while durable recovery is open. The
        # old registry/report authority cannot become a replacement writer.
        assert await hass.config_entries.async_reload(entry.entry_id)
        runtime = entry.runtime_data.control.native
        ready()
        publish(4.0)
        await scan()
        assert (
            len(writes) == 1 and (await hass.async_add_executor_job(holding, runtime.journal))[SUN]
        )
        # New signed gateway scope and two fresh local measurements. The
        # first still reports the external value, then the restored original.
        if clock_rollback:
            freezer.tick(sent - time.time() - 20)
            publish(4.0)
            await scan()
        s = await wire(hass, tmp_path, NS(), SUN, entry.entry_id)
        s.pin.update(expires=time.time() + 3600)
        s.save()
        seq = 0
        await report(4.0, rollback=True)
        assert (
            len(writes) == 1 and (await hass.async_add_executor_job(holding, runtime.journal))[SUN]
        )
        await report(0.0, rollback=True)
        await scan()
        if clock_rollback:
            assert time.time() < sent
            assert (await hass.async_add_executor_job(holding, runtime.journal)).get(SUN, False), (
                "pre-dispatch wall-clock sample unexpectedly closed recovery and its durable journal"
            )
            profile = (await command("read_profiles"))["profiles"][SUN]
            assert profile["enrolled"] and profile["stopping"] and len(writes) == 1
            freezer.tick(sent - time.time() + 10)
            await report(0.0, rollback=True)
            await scan()
        final = await command("read_profiles")
        assert not final["profiles"][SUN]["enrolled"] and final["profiles"][SUN]["mode"] == "advise"
        assert len(writes) == 1 and not trim
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
