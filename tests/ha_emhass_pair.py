"""A real HA Core instance and the EMHASS HTTP server share only loopback."""

import asyncio
import json
import time
import os
from pathlib import Path
import ssl
import tempfile
from types import SimpleNamespace
from unittest.mock import patch, AsyncMock
import aiohttp
from aiohttp import web
from homeassistant import config_entries, loader
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component
from custom_components.daikin_cycle_ml import emhass_loop as loop
from custom_components.daikin_cycle_ml import emhass_setup as ui, emhass_bridge as api
from custom_components.daikin_cycle_ml.config_flow import DaikinCycleMLOptionsFlow
from custom_components.daikin_cycle_ml.services import async_register_services

base = Path(os.environ["PAIR_DIR"])
token = (base / "token").read_text().strip()
ctx = ssl.create_default_context(cafile=str(base / "server.crt"))


async def run():
    await clear_of_the_grid()
    hass = HomeAssistant(tempfile.mkdtemp())
    hass.config.skip_pip = True
    loader.async_setup(hass)
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    await hass.config_entries.async_initialize()
    assert await async_setup_component(hass, "homeassistant", {})
    if hasattr(dr, "async_setup") and dr.DATA_REGISTRY not in hass.data:
        dr.async_setup(hass)
    await dr.async_get(hass).async_load()
    reg = er.async_get(hass)
    await reg.async_load()
    await hass.async_start()
    await async_register_services(hass)
    meter = "sensor.test_hp"
    old = hass.config_entries.async_get_entry
    hardware = SimpleNamespace(
        domain="hardware", entry_id="meter", title="Pump meter", disabled_by=None
    )
    with patch.object(
        type(hass.config_entries),
        "async_get_entry",
        lambda self, key: hardware if key == "meter" else old(key),
    ):
        device = dr.async_get(hass).async_get_or_create(
            config_entry_id="meter", name="Pump meter", identifiers={("hardware", "hp1")}
        )
        for name in ("test_hp", "test_watts"):
            reg.async_get_or_create(
                "sensor", "hardware", name, suggested_object_id=name, device_id=device.id
            )
    hass.states.async_set(
        "sensor.test_watts", "500", dict(device_class="power", unit_of_measurement="W")
    )
    hass.states.async_set(
        meter,
        "12",
        dict(device_class="energy", state_class="total_increasing", unit_of_measurement="kWh"),
    )

    async def ha_config(req):
        return web.json_response(
            {
                "time_zone": hass.config.time_zone,
                "latitude": hass.config.latitude,
                "longitude": hass.config.longitude,
                "elevation": hass.config.elevation,
                "currency": "EUR",
                "unit_system": {"temperature": "°C"},
            }
        )

    app = web.Application()
    app.router.add_get("/api/config", ha_config)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 18192).start()
    try:
        async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=ctx)) as session:
            with patch.object(api, "async_get_clientsession", return_value=session):
                await verify(hass)
    finally:
        await runner.cleanup()
        await hass.async_stop(force=True)


async def clear_of_the_grid(seconds=90):
    """EMHASS starts a plan at the nearest half hour, so at :15 and :45 a preview and the real plan differ (#1912).

    Wait before the setup: Home Assistant removes the simulated meter's device after a few seconds of waiting."""
    left = (900 - time.time()) % 1800
    if left < seconds:
        await asyncio.sleep(left + 1)


async def verify(hass):
    entry = SimpleNamespace(entry_id="demo", domain="daikin_cycle_ml", options={})

    class Flow(DaikinCycleMLOptionsFlow):
        @property
        def config_entry(self):
            return entry

    flow = Flow()
    flow.hass = hass
    flow.handler = entry.entry_id
    flow.flow_id = "demo"
    flow.context = {}
    form = await flow.async_step_emhass_existing()
    inputs = form["data_schema"](
        dict(
            origin="http://127.0.0.1:18444" if os.environ.get("EMHASS_PLAIN") else "https://127.0.0.1:18443",
            token=token,
            meter="sensor.test_hp",
            dedicated_meter_confirmed=True,
            planner="custom",
            mode="enrich",
            dhw=True,
            nco=True,
            follow_room=True,
            fewer_starts=True,
            use_inputs=True,
            closed_loop=True,
            proactive=True,
            execute_dhw=True,
            power="sensor.test_watts",
        )
    )
    for _ in range(90):
        try:
            before = await api.request(hass, inputs, "/get-config")
            break
        except aiohttp.ClientConnectorError:
            await asyncio.sleep(1)
    else:
        raise RuntimeError("EMHASS failed to start")
    prior = await api.request(hass, inputs, api.RUN)
    model = {
        "house": {"thermal_mass": 6.0, "loss_coefficient": 0.16, "start_temperature": 21.3},
        "tank": {"volume": 0.20, "start_temperature": 48, "thermal_loss": 0.0},
        "heat_pump": {"carnot_efficiency": 0.4, "observed_input_low_w": 450},
    }
    with patch.object(ui, "model", AsyncMock(return_value=model)):
        if os.getenv("EMHASS_PLAIN"):
            await verify_plain(hass, flow, inputs, entry, model, before)
            return
        # #1893: one answer, and DCM turns on what fits this server.
        auto, _ = await ui.review(hass, entry, inputs | dict(planner="emhass", mode="monitor"))
        assert auto["shared"]["mode"] == "enrich" and auto["shared"]["power"] == "sensor.test_watts"
        assert all(auto["shared"]["mapping"].get(k) for k in ("follow_room", "fewer_starts", "execute_dhw"))
        review = await flow.async_step_emhass_existing(inputs)
        assert review["step_id"] == "emhass_review", review.get("errors")
        entry.options = (await flow.async_step_emhass_review({}))["data"]
        cfg = await ui.settings(hass, entry)
        assert entry.options[loop.LOOP] == cfg["revision"]
        assert cfg["load_index"] == 2 and cfg["step_seconds"] == 1800 and not cfg["sync"]
        assert await api.request(hass, cfg, api.RUN) == prior
        payload = dict(
            pv_power_forecast=[0.0] * 12 + [3200.0] * 16 + [0.0] * 20,
            load_power_forecast=[400.0] * 48,
            outdoor_temperature_forecast=[7.0] * 48,
            load_cost_forecast=[0.30] * 12 + [0.13] * 16 + [0.39] * 20,
            prod_price_forecast=[0.04] * 48,
            continual_publish=False,
        )
        old = hass.config_entries.async_get_entry
        with patch.object(
            type(hass.config_entries),
            "async_get_entry",
            lambda self, key: entry if key == "demo" else old(key),
        ):

            async def enrich(action, rollback=False):
                return await hass.services.async_call(
                    entry.domain,
                    "emhass_runtime",
                    dict(
                        entry_id="demo",
                        action=action,
                        payload=payload,
                        rollback=rollback,
                        compare=True,
                    ),
                    blocking=True,
                    return_response=True,
                )

            assert (await enrich("dayahead-optim", True))["payload"] == payload
            out = await enrich("dayahead-optim")
            assert out["status"] == "ready", out["status"]
            assert all(out["payload"][k] == v for k, v in payload.items())
            assert "proposed" in out["forecast_cost"]
            assert await api.request(hass, cfg, api.RUN) == prior
            assert (
                out["status"] == "ready"
                and out["payload"]["heat_topology"]["storage"][0]["thermal_mass"] == 6
            )
            assert out["payload"]["heat_topology"]["storage"][1]["volume"] == 0.20
            assert "loss_coefficient" not in out["payload"]["heat_topology"]["storage"][0]
            source = out["payload"]["heat_topology"]["sources"][0]
            assert source["min_power"] == 450 and source["startup_penalty"] == 0.1
            await fewer_starts(hass, cfg, out["payload"])

        # The test owner, never DCM, starts the scheduled optimization.
        await api.request(hass, cfg, api.SOLVE, out["payload"])
        bridge = api.Bridge(hass, "demo", cfg)
        report = await bridge.update(None)
        assert report["status"] == "captured" and report["shared_status"] == "ready"
        assert len(report["plan"]) >= 47 and report["validation"] == "matched"
        assert len(bridge.energy) >= 47 and {row[0] for row in bridge.energy.values()} == {0.30, 0.13, 0.39}
        assert max(row[2] for row in bridge.energy.values()) == 3200
        assert report["feedback"] == dict(power="sensor.test_watts", watts=500, step=0)
        # Replay an unmixed slot of the actual solver output at its own time.
        # The physical meter is simulated. Never dispatch to a real device.
        slot = next(
            s
            for s in report["plan"]
            if s["watts"] == s["heating_watts"]
            and (s["watts"] == 0 or s["watts"] > 150)
            and s["start_utc"] > time.time()
        )
        at = slot["start_utc"] + 120
        tick = report | dict(as_of=at)
        target = slot["watts"]
        assert loop.demand(tick, at, 0 if target else 500, at).step == (1 if target else -1)
        assert loop.demand(tick, at, target, at) == loop.WAIT
        assert loop.demand(tick, at + 121, 500, at + 121) == loop.WAIT
        assert report["control"] == dict.fromkeys(api.CONTROLS, True)
        follow(entry, bridge, report)
        assert any(s["tank_watts"] > 0 and not s["heating_watts"] for s in report["plan"])
        assert any(
            s.get("room_peak_c", 99) <= 21.2 and s["heating_watts"] > 150 and s["tank_watts"] == 0
            for s in report["plan"]
        )
        if output := os.getenv("PUMP_REPLAY"):
            # Only times and pump watts from this isolated solve cross into
            # the NCO simulator. No credentials, entities or live authority.
            Path(output).write_text(json.dumps(report["plan"]))
        data = await api.request(hass, cfg, api.PLAN)
        assert all(f"P_deferrable{i}" in data["plan"][0] for i in range(4))
        assert await api.request(hass, cfg, "/get-config") == before
        await asyncio.sleep(1.1)
        payload.update(prediction_horizon=24, soc_init=0.5, soc_final=0.5)
        with patch.object(
            type(hass.config_entries),
            "async_get_entry",
            lambda self, key: entry if key == "demo" else old(key),
        ):
            out = await enrich("naive-mpc-optim")
        assert out["status"] == "ready", out["status"]
        await api.request(
            hass,
            cfg,
            "/action/naive-mpc-optim",
            out["payload"] | dict(prediction_horizon=24, soc_init=0.5, soc_final=0.5),
        )
        assert (await api.request(hass, cfg, api.RUN))["action"] == "naive-mpc-optim"
        report = await bridge.update(None)
        assert report["status"] == "captured" and len(report["plan"]) >= 23, report["status"]
        assert await api.request(hass, cfg, "/get-config") == before
        assert report["validation"] == "matched"
        await asyncio.sleep(1.1)
        out["payload"]["heat_topology"]["flows"].reverse()
        await api.request(hass, cfg, "/action/naive-mpc-optim", out["payload"])
        report = await bridge.update(None)
        assert (
            report["feedback"]["step"] == 0
            and not report["plan"]
            and report["status"] == "unavailable"
            and report["validation"] != "matched"
        )
        assert await api.request(hass, cfg, "/get-config") == before
        print(
            "PASS: PV, battery, dynamic prices, dry-run costs, rejected reversed flows + MPC + HA wizard + EMHASS | 2 existing loads + HP 2 + DHW 3 | forecast and configuration preserved | scheduled solve, capture and rollback",
            flush=True,
        )


async def fewer_starts(hass, cfg, payload):
    """The same day with a price that changes every half hour, without and with a cost per start."""
    from copy import deepcopy

    prices = [0.30, 0.24, 0.31, 0.22, 0.29, 0.25, 0.33, 0.21] * 6
    plain = deepcopy(payload) | dict(load_cost_forecast=prices, pv_power_forecast=[0.0] * 48)
    costly = deepcopy(plain)
    del plain["heat_topology"]["sources"][0]["startup_penalty"]
    seen = []
    for body in (plain, costly):
        plan = (await api.request(hass, cfg, "/api/v1/dry-run/dayahead-optim", body))["plan"]
        on = [row["P_deferrable2"] >= loop.IDLE_W for row in plan]
        seen.append(sum(b and not a for a, b in zip([False] + on, on)))
    print("TEST: room heating starts without and with a cost per start:", *seen, flush=True)
    assert seen[1] < seen[0]


def follow(entry, bridge, report):
    """What Room start/stop and Smart hot water read from this solve, at its own times."""
    coordinator = SimpleNamespace(entry=entry, emhass_active_bridge=bridge)
    seen = set()
    for slot in report["plan"]:
        at = slot["start_utc"] + 1
        if at < report["generated"]:
            continue
        coordinator.emhass_report = report | dict(as_of=at)
        want = "heat" if slot["heating_watts"] >= loop.IDLE_W else "rest"
        found = loop.room_plan(coordinator, at, 1500, 1500)
        assert found == want, (found, want)
        seen.add(found)
    now = report["as_of"]
    coordinator.emhass_report = report
    start = loop.tank_start(coordinator, now, now - 1800, now + 86400)      # it may heat the tank right away
    print("TEST: planned for the rooms:", sorted(seen), "| tank at", start, flush=True)
    assert "heat" in seen
    assert any(s["start_utc"] == start and s["tank_watts"] > 0 for s in report["plan"])


async def verify_plain(hass, flow, inputs, entry, model, before):
    from copy import deepcopy

    model["heat_topology"] = dict(
        sources=[
            dict(
                id="hp",
                type="heatpump",
                nominal_power=1800,
                treat_as_semi_cont=False,
                heating_curve=dict(slope=0.5, offset=38, min_supply=28, max_supply=45),
                carnot_efficiency=0.4,
            )
        ],
        storage=[
            dict(
                id="home",
                thermal_mass=6,
                loss_coefficient=0.16,
                thermal_loss=0,
                start_temperature=20,
                min_temperatures=[19.0] * 48,
                max_temperatures=[22.0] * 48,
                desired_temperatures=20.5,
            )
        ],
        flows=[{"from": "hp", "to": "home"}],
    )
    old = hass.config_entries.async_get_entry
    for mode in ("append", "legacy"):
        data = inputs | dict(mode=mode, dhw=False, execute_dhw=False, proactive=False)
        if mode == "legacy":
            data.update(legacy_index=1, fewer_starts=False)
        review = await flow.async_step_emhass_existing(data)
        assert review["step_id"] == "emhass_review", review.get("errors")
        entry.options = (await flow.async_step_emhass_review({}))["data"]
        cfg = await ui.settings(hass, entry)
        payload = dict(
            pv_power_forecast=[100.0] * 48,
            load_power_forecast=[400.0] * 48,
            outdoor_temperature_forecast=[7.0] * 48,
            load_cost_forecast=[0.28] * 48,
            prod_price_forecast=[0.04] * 48,
            continual_publish=False,
        )
        if mode == "legacy":
            payload["def_load_config"] = [
                {},
                {
                    "thermal_battery": dict(
                        volume=10.0,
                        supply_temperature=35,
                        start_temperature=20.0,
                        min_temperatures=[18.0] * 48,
                        max_temperatures=[23.0] * 48,
                        desired_temperatures=[20.0] * 48,
                        draw_off_demand=[0.05] * 48,
                        thermal_loss=0.02,
                        carnot_efficiency=0.33,
                    )
                },
            ]
        original = deepcopy(payload)
        with patch.object(
            type(hass.config_entries),
            "async_get_entry",
            lambda self, key: entry if key == "demo" else old(key),
        ):
            out = await hass.services.async_call(
                entry.domain,
                "emhass_runtime",
                dict(entry_id="demo", action="dayahead-optim", payload=payload),
                blocking=True,
                return_response=True,
            )
        assert payload == original and out["status"] == "ready", (mode, out["status"])
        await asyncio.sleep(1.05)
        await api.request(hass, cfg, api.SOLVE, out["payload"])
        report = await api.Bridge(hass, "demo", cfg).update(None)
        assert report["status"] == "captured" and report["validation"] == "matched", (
            mode,
            report["validation"],
        )
        assert await api.request(hass, cfg, "/get-config") == before
        print("PASS:", mode, "with existing loads and no saved topology", flush=True)


asyncio.run(run())
