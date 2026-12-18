"""A real HA Core instance and the EMHASS HTTP server share only loopback."""

import asyncio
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
from custom_components.daikin_cycle_ml import emhass_setup as ui, emhass_bridge as api
from custom_components.daikin_cycle_ml.config_flow import DaikinCycleMLOptionsFlow
from custom_components.daikin_cycle_ml.services import async_register_services

base = Path(os.environ["PAIR_DIR"])
token = (base / "token").read_text().strip()
ctx = ssl.create_default_context(cafile=str(base / "server.crt"))


async def run():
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
    reg.async_get_or_create("sensor", "hardware", "hp1", suggested_object_id="test_hp")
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
            origin="https://127.0.0.1:18443",
            token=token,
            meter="sensor.test_hp",
            dedicated_meter_confirmed=True,
            mode="enrich",
            dhw=True,
            nco=False,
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
        "house": {"thermal_mass": 6.0, "loss_coefficient": 0.16, "start_temperature": 20.0},
        "tank": {"volume": 0.20, "start_temperature": 48, "thermal_loss": 0.04},
        "heat_pump": {"carnot_efficiency": 0.4},
    }
    with patch.object(ui, "model", AsyncMock(return_value=model)):
        review = await flow.async_step_emhass_existing(inputs)
        assert review["step_id"] == "emhass_review", review.get("errors")
        entry.options = (await flow.async_step_emhass_review({}))["data"]
        cfg = await ui.settings(hass, entry)
        assert cfg["load_index"] == 2 and cfg["step_seconds"] == 1800 and not cfg["sync"]
        assert await api.request(hass, cfg, api.RUN) == prior
        payload = dict(
            pv_power_forecast=[0.0] * 48,
            load_power_forecast=[400.0] * 48,
            outdoor_temperature_forecast=[7.0] * 48,
            load_cost_forecast=[0.28] * 48,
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
                    dict(entry_id="demo", action=action, payload=payload, rollback=rollback),
                    blocking=True,
                    return_response=True,
                )

            out = await enrich("dayahead-optim")
            assert (
                out["status"] == "ready"
                and out["payload"]["heat_topology"]["storage"][0]["thermal_mass"] == 6
            )
            assert out["payload"]["heat_topology"]["storage"][1]["volume"] == 0.20
            assert (await enrich("naive-mpc-optim"))["payload"] == out["payload"]
            assert (await enrich("dayahead-optim", True))["payload"] == payload
        # The test owner, never DCM, starts the scheduled optimization.
        await api.request(hass, cfg, api.SOLVE, out["payload"])
        bridge = api.Bridge(hass, "demo", cfg)
        report = await bridge.update(None)
        assert report["status"] == "captured" and report["shared_status"] == "ready"
        assert len(report["plan"]) >= 47
        data = await api.request(hass, cfg, api.PLAN)
        assert all(f"P_deferrable{i}" in data["plan"][0] for i in range(4))
        assert await api.request(hass, cfg, "/get-config") == before
        await asyncio.sleep(1.1)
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
        print(
            "PASS: MPC + HA wizard + EMHASS 0.20 | 2 existing loads + HP 2 + DHW 3 | forecast and configuration preserved | scheduled solve, capture and rollback",
            flush=True,
        )


asyncio.run(run())
