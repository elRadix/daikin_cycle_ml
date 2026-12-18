"""Embedded in both official HA Docker boots. Local HTTPS fixture, no equipment."""

from __future__ import annotations

import ipaddress
import secrets
import ssl
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import aiohttp
from aiohttp import web
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from custom_components.daikin_cycle_ml import emhass_bridge as api
from custom_components.daikin_cycle_ml import emhass_setup as ui
from custom_components.daikin_cycle_ml.config_flow import DaikinCycleMLOptionsFlow
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er


def contexts(folder):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(hours=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), False
        )
        .sign(key, hashes.SHA256())
    )
    path = Path(folder) / "emhass-ephemeral.pem"
    pem = cert.public_bytes(serialization.Encoding.PEM)
    path.write_bytes(
        pem
        + key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(path)
    path.unlink()
    return server, ssl.create_default_context(cadata=pem.decode())


async def exercise(hass, folder, phase):
    server, client = await hass.async_add_executor_job(contexts, folder)
    entry = SimpleNamespace(entry_id="emhass_docker", options={})
    meter = "sensor.docker_hp"
    reg = er.async_get(hass)
    if not hasattr(reg, "entities"):
        if hasattr(dr, "async_setup") and dr.DATA_REGISTRY not in hass.data:
            dr.async_setup(hass)
        await dr.async_get(hass).async_load()
        await reg.async_load()
    reg.async_get_or_create("sensor", "hardware", "docker_hp", suggested_object_id="docker_hp")
    stamp = int(time.time() // 1800) * 1800

    def iso(t):
        return datetime.fromtimestamp(t, UTC).isoformat()

    def sample(t, kwh):
        hass.states.async_set(
            meter,
            str(kwh),
            dict(
                device_class="energy",
                state_class="total_increasing",
                unit_of_measurement="kWh",
                sample_utc=iso(t),
            ),
            timestamp=t,
        )

    sample(stamp - 1800, 10)
    calls = []
    vault = ui.store(hass, entry.entry_id)
    previous = await vault.async_load()
    if phase == 1:
        assert previous is None
        token = secrets.token_hex(24)
    else:
        assert previous
        entry.options = {ui.LINK: previous["revision"]}
        token = previous["token"]
    run = dict(status="no-run", schema_version="1.1", emhass_version="0.20.0")
    packet = dict(status="no-run", emhass_schema_version="1.1")

    async def endpoint(req):
        if req.headers.get("Authorization") != "Bearer " + token:
            raise web.HTTPUnauthorized()
        calls.append(req.path)
        if req.path == api.SOLVE:
            assert (await req.json())["heat_topology"]["sources"][0]["id"] == "hp"
            run.update(
                status="ok",
                timestamp=iso(stamp - 1900),
                action="dayahead-optim",
                infeasible=False,
                error_message=None,
            )
            packet.update(
                status="ok",
                generated_at=run["timestamp"],
                plan=[
                    dict(timestamp=iso(stamp + (i - 1) * 1800), P_deferrable0=1200)
                    for i in range(48)
                ],
            )
            return web.Response(text="OK")
        return web.json_response(run if req.path == api.RUN else packet)

    app = web.Application()
    app.router.add_get(api.RUN, endpoint)
    app.router.add_get(api.PLAN, endpoint)
    app.router.add_post(api.SOLVE, endpoint)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", 18444, ssl_context=server).start()
        async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=client)) as session:
            with patch.object(api, "async_get_clientsession", return_value=session):
                if phase == 1:

                    class Flow(DaikinCycleMLOptionsFlow):
                        @property
                        def config_entry(self):
                            return entry

                    flow = Flow()
                    flow.hass = hass
                    flow.flow_id = "docker"
                    flow.handler = entry.entry_id
                    flow.context = {}
                    form = await flow.async_step_emhass_test()
                    data = form["data_schema"](
                        dict(
                            origin="https://127.0.0.1:18444",
                            token=token,
                            meter=meter,
                            dedicated_meter_confirmed=True,
                            heating_only_meter=True,
                            load_index=0,
                            step_seconds="1800",
                            sync=True,
                            isolated_optimizer=True,
                        )
                    )
                    assert (await flow.async_step_emhass_test(data))["step_id"] == "emhass_confirm"
                    entry.options = (await flow.async_step_emhass_confirm({}))["data"]
                    assert token not in str(entry.options)
                cfg = await ui.settings(hass, entry)
                assert cfg and cfg["counter_id"] == "docker_hp"
                bridge = api.Bridge(hass, entry.entry_id, cfg)
                await bridge.history.load()
                if phase == 2:
                    assert bridge.history.rows and not bridge.frozen
                with patch.object(api, "time", SimpleNamespace(time=lambda: stamp - 1900)):
                    result = await bridge.update({"sources": [{"id": "hp"}]})
                assert result["status"] == "captured" and len(result["plan"]) == 48
                bridge.report(stamp - 1800)
                sample(stamp, 10.4)
                result = bridge.report(stamp + 1)
                assert result["paired_slots"] == 1 and result["saved_kwh"] is None
                assert abs(result["observed_paired_kwh"] - 0.4) < 1e-8
                assert result["planned_paired_kwh"] == 0.6 and calls.count(api.SOLVE) == 1
                await bridge.history.flush()
                if phase == 2:
                    await ui.save(hass, entry, None)
                return dict(
                    phase=phase,
                    intervals=48,
                    paired=1,
                    actual=0.4,
                    planned=0.6,
                    wizard=phase == 1,
                    connection_restored=phase == 2,
                    synthetic_api=True,
                )
    finally:
        await runner.cleanup()
