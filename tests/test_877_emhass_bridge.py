"""HA lifecycle, transport, paired intervals and independent study regressions."""

import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import voluptuous as vol

from custom_components.daikin_cycle_ml import CONFIG_SCHEMA, control_ledger
from custom_components.daikin_cycle_ml import emhass_bridge as b
from custom_components.daikin_cycle_ml.emhass_export import EMHASSExportSensor
from homeassistant.config_entries import ConfigEntries
from homeassistant.helpers import entity_registry as er
from tests.test_639_savings import _with_history

T = int(datetime(2026, 10, 25, 1, tzinfo=UTC).timestamp())
CFG = dict(
    origin="https://em.example:5000",
    token="x" * 32,
    meter="sensor.hp",
    revision="A",
    load_index=0,
    step_seconds=1800,
    dedicated_meter_confirmed=True,
    heating_only_meter=True,
)


def iso(t):
    return datetime.fromtimestamp(t, UTC).isoformat()


def packets(g=T - 60, n=48, power=1200, t=T):
    run = dict(
        status="ok",
        timestamp=iso(g),
        action="dayahead-optim",
        emhass_version="0.20.0",
        schema_version="1.1",
        infeasible=False,
        error_message=None,
    )
    plan = dict(
        status="ok",
        generated_at=iso(g),
        emhass_schema_version="1.1",
        plan=[dict(timestamp=iso(t + i * 1800), P_deferrable0=power) for i in range(n)],
    )
    return run, plan


def clock(freezer, t):
    freezer.move_to(iso(t))


def evidence(hass, t=T, role="hp", value=0.4, **changes):
    attrs = dict(
        start=iso(t),
        end=iso(t + 1800),
        entry_id="a",
        revision="A",
        meter="sensor.hp",
        load_index=0,
        unit_of_measurement="kWh",
        complete=True,
        reset=False,
        independent=True,
        study="winter",
        eur_per_kwh=0.25,
        generated_at=iso(T - 60),
        executed=True,
        exclusive=True,
        matched_conditions=True,
        comfort_met=True,
        tariff_verified=True,
    )
    hass.states.async_set("sensor." + role, str(value), attrs | changes)


def test_yaml():
    opts = {"daikin_cycle_ml": {"emhass": {"a": CFG}}}
    assert CONFIG_SCHEMA(opts)["daikin_cycle_ml"]["emhass"]["a"]["sync"] is False
    for changes in (
        dict(origin="http://emhass.example.org:5000"),
        dict(origin="ftp://homeassistant.local"),
        dict(origin="http://"),
        dict(origin="https://u@host/"),
        dict(origin="https://host/path"),
        dict(origin="https://host:99999"),
        dict(origin="https://host:0"),
        dict(origin="https://host:"),
        dict(origin="https://host?x"),
        dict(origin="https://host#fragment"),
        dict(origin="https://host\\foo"),
        dict(origin="https://host name"),
        dict(origin="https://host\n"),
        dict(dedicated_meter_confirmed=False),
        dict(load_index=True),
        dict(sync=True),
        dict(load_index=1, sync=True),
        dict(token="bad"),
        dict(baseline="sensor.base", witness="sensor.hp"),
        dict(witness="sensor.hp"),
    ):
        with pytest.raises(vol.Invalid):
            b.CONNECTION(CFG | changes)


@pytest.mark.parametrize("host", [
    "192.168.1.20:5000", "10.0.0.4", "127.0.0.1:5000", "100.101.102.103:5000", "[fd00::1]:5000", "localhost:5000",
    "homeassistant.local:5000", "5b918bf2-emhass:5000", "nas.home.arpa", "EMHASS.lan",
])
def test_plain_http_stays_at_home(host):
    """#1896: EMHASS answers on plain HTTP, so an address inside the home network is fine."""
    assert b._origin(f"http://{host}/") == f"http://{host}"


@pytest.mark.parametrize("host", [
    "8.8.8.8", "134744072", "0x08080808", "[2001:4860:4860::8888]", "[::ffff:8.8.8.8]", "224.0.0.251", "239.1.1.1",
    "8.8.2056", "fritz.box", "local.example.org", "example.org.",
])
def test_plain_http_never_leaves_home(host):
    with pytest.raises(vol.Invalid):
        b._origin(f"http://{host}")
    assert b._origin(f"https://{host}") == f"https://{host}"


async def test_transport(hass, monkeypatch):
    client = MagicMock()
    monkeypatch.setattr(b, "async_get_clientsession", lambda _: client)
    response = client.request.return_value.__aenter__.return_value
    response.status = 200

    async def stream(_):
        yield data[:4]
        yield data[4:]

    response.content = SimpleNamespace(iter_chunked=stream)
    data = b'{"ok":1}'
    assert await b.request(hass, CFG, b.PLAN) == {"ok": 1}
    args, kw = client.request.call_args
    assert args == ("GET", CFG["origin"] + b.PLAN)
    assert (
        kw["allow_redirects"] is False
        and kw["headers"]["Authorization"] == "Bearer " + CFG["token"]
    )
    data = b"ok"
    assert await b.request(hass, CFG, b.SOLVE, {"heat_topology": {}}) == {}
    for data, response.status in [
        (b"[]", 200),
        (b"x" * (b.LIMIT + 1), 200),
        (b"{}", 302),
        (b"", 401),
    ]:
        with pytest.raises(ValueError):
            await b.request(hass, CFG, b.RUN)


async def test_sync_and_revisions(hass, freezer, monkeypatch):
    clock(freezer, T - 60)
    bridge = b.Bridge(hass, "a", b.CONNECTION(CFG | dict(sync=True, isolated_optimizer=True)))
    run, plan = packets()
    previous = run | dict(timestamp=None, status="no-run")
    wire = AsyncMock()
    monkeypatch.setattr(b, "request", wire)
    topology = {"sources": [{"id": "hp"}]}
    wire.side_effect = [previous, {}, plan, run]
    out = await bridge.update(topology)
    assert len(out["plan"]) == 48 and out["plan"][0]["watts"] == 1200
    assert out["last_sync"] == T - 60 and out["status"] == "captured"
    assert [c.args[2] for c in wire.await_args_list] == [b.RUN, b.SOLVE, b.PLAN, b.RUN]
    assert wire.await_args_list[1].args[3]["heat_topology"] == topology
    assert CFG["token"] not in json.dumps(out)
    clock(freezer, T + 30)
    wire.side_effect = [run, plan, run]
    assert (await bridge.update(topology))["status"] == "captured"
    assert bridge.latest.captured_ts == T - 60
    new, other = packets(T + 30, power=500)
    wire.side_effect = [new, other, new]
    assert (await bridge.update(None))["status"] == "captured"
    assert bridge.frozen[T][1].power_w == 1200 and bridge.frozen[T + 1800][1].power_w == 500
    for seq in (
        [run, plan, run],
        [new, other | dict(plan=plan["plan"]), new],
        [run, other, new],
        [TimeoutError()],
        [new, other | dict(plan=other["plan"][:1]), new],
    ):
        wire.side_effect = seq
        assert (await bridge.update(None))["status"] == "unavailable"
    bridge.next_sync = 0
    wire.side_effect = [{}]
    assert (await bridge.update(topology))["status"] == "unavailable"
    wire.side_effect = [new, {}, other, new]
    assert (await bridge.update(topology))["status"] == "unavailable"
    bridge.closed = True
    wire.side_effect = [new]
    assert (await bridge.update(topology))["status"] == "unavailable"


async def prepare(hass, freezer, monkeypatch, **cfg):
    clock(freezer, T - 60)
    obj = b.Bridge(hass, "a", b.CONNECTION(CFG | cfg))
    run, plan = packets()
    monkeypatch.setattr(b, "request", AsyncMock(side_effect=[run, plan, run]))
    await obj.capture(None)
    return obj


async def test_meter_study(hass, freezer, monkeypatch):
    obj = await prepare(hass, freezer, monkeypatch, baseline="sensor.base", witness="sensor.proof")
    obj.report(T - 60)
    evidence(hass, role="base", value=0.8, independent=False)
    obj.report(T - 60)
    assert not obj.baselines
    evidence(hass, role="base", value=0.8)
    obj.report(T - 60)
    evidence(hass, role="base", value=10)
    obj.report(T - 60)
    evidence(hass)
    assert obj.report(T + 1800)["paired_slots"] == 0
    clock(freezer, T + 1800)
    evidence(hass, value=0.5)
    out = obj.report(T + 1800)
    assert out["observed_paired_kwh"] == 0.5 and out["planned_paired_kwh"] == 0.6
    assert out["energy_mae_kwh_per_slot"] == pytest.approx(0.1) and out["saved_kwh"] is None
    evidence(hass, role="proof", value=0.5, comfort_met=False)
    assert obj.report(T + 1800)["saved_eur"] is None
    evidence(hass, role="proof", value=0.5)
    out = obj.report(T + 1800)
    assert out["saved_kwh"] == pytest.approx(0.3) and out["saved_eur"] == pytest.approx(0.075)
    assert out["verified_slots"] == 1 and out["coverage"] == 1
    evidence(hass, role="proof", value=0.5, exclusive=False)
    assert obj.report(T + 1800)["saved_kwh"] is None
    clock(freezer, T + 3600)
    evidence(hass, role="proof", t=T + 1800)
    assert obj.report(T + 3600)["coverage"] == 0.5
    evidence(hass, value=0.8)
    assert obj.report(T + 3600)["paired_slots"] == 0
    assert obj.report(T + 200000)["planned_slots"] == 0
    assert not obj.baselines and not obj.readings


@pytest.mark.parametrize("retraction", [{"complete": False}, {"reset": True}])
async def test_same_interval_retraction_revokes_savings(hass, freezer, monkeypatch, retraction):
    obj = await prepare(hass, freezer, monkeypatch, baseline="sensor.base", witness="sensor.proof")
    evidence(hass, role="base", value=0.8)
    obj.report(T - 60)
    clock(freezer, T + 1800)
    evidence(hass, value=0.5)
    evidence(hass, role="proof", value=0.5)
    assert obj.report(T + 1800)["saved_kwh"] == pytest.approx(0.3)

    # Unavailable or unrelated reports are not retractions of the accepted interval.
    hass.states.async_set("sensor.proof", "unavailable")
    assert obj.report(T + 1800)["verified_slots"] == 1
    evidence(hass, role="proof", t=T + 1800, **retraction)
    assert obj.report(T + 1800)["verified_slots"] == 1
    evidence(hass, role="proof", study="unrelated", **retraction)
    assert obj.report(T + 1800)["verified_slots"] == 1
    evidence(hass, role="proof", generated_at=iso(T - 61), **retraction)
    assert obj.report(T + 1800)["verified_slots"] == 1

    clock(freezer, T + 1801)
    evidence(hass, role="proof", value=0.5, **retraction)
    result = obj.report(T + 1801)
    assert result["verified_slots"] == 0
    assert result["saved_kwh"] is None and result["saved_eur"] is None
    assert result["paired_slots"] == 1 and result["observed_paired_kwh"] == 0.5


async def test_meter_rejections(hass, freezer, monkeypatch):
    obj = await prepare(hass, freezer, monkeypatch)
    clock(freezer, T + 1800)
    for changes in (
        dict(end=iso(T + 1)),
        dict(unit_of_measurement="W"),
        dict(revision="B"),
        dict(complete=False),
        dict(reset=True),
        dict(entry_id="wrong"),
        dict(meter="sensor.grid"),
        dict(load_index=1),
        dict(value="nan"),
        dict(t=T - 1800),
    ):
        evidence(hass, **changes)
        assert obj.report(T + 1800)["paired_slots"] == 0
    evidence(hass, value=0)
    assert obj.report(T + 1800)["observed_paired_kwh"] == 0
    obj.frozen[T] = (obj.latest, b.Slot(T - 3600, T - 1800, 1))
    assert obj.report(T + 1800)["paired_slots"] == 0


async def test_counter(hass, freezer, monkeypatch):
    obj = await prepare(hass, freezer, monkeypatch, counter_id="dedicated")
    assert obj.report(T - 60)["paired_slots"] == 0
    er.async_get(hass).async_get_or_create(
        "sensor", "hardware", "dedicated", suggested_object_id="hp"
    )
    for ts, v in [
        (T - 1, 900),
        (T, 1000),
        (T, 1000),
        (T + 1800, 1400),
        (T + 3600, 20),
        (T + 7200, 600),
    ]:
        clock(freezer, ts)
        hass.states.async_set(
            "sensor.hp",
            str(v),
            dict(
                state_class="total_increasing",
                device_class="energy",
                sample_utc=iso(ts),
                unit_of_measurement="Wh",
            ),
        )
        out = obj.report(ts)
    assert out["paired_slots"] == 1 and out["observed_paired_kwh"] == pytest.approx(0.4)


async def test_ha_wiring_and_ledger(hass, monkeypatch):
    c = await _with_history(hass)
    hass.data[b.KEY] = {c.entry.entry_id: b.CONNECTION(CFG)}
    monkeypatch.setattr(b, "request", AsyncMock(side_effect=TimeoutError()))
    reg = er.async_get(hass)
    entry = c.entry
    eid = reg.async_get_entity_id(
        "sensor", "daikin_cycle_ml", f"daikin_cycle_ml_{entry.entry_id}_emhass"
    )
    entities = []
    original = EMHASSExportSensor.async_added_to_hass

    async def attach(entity):
        entities.append(entity)
        await original(entity)

    monkeypatch.setattr(EMHASSExportSensor, "async_added_to_hass", attach)
    reg.async_update_entity(eid, disabled_by=None)
    assert await ConfigEntries.async_reload(hass.config_entries, entry.entry_id)
    await hass.async_block_till_done()
    c = entry.runtime_data
    sensor = entities[-1]
    assert sensor.extra_state_attributes["bridge"]["status"] == "unavailable"
    await sensor._refresh_export(datetime.now(UTC))
    ledger = await control_ledger.async_update(
        hass,
        c,
        c.db._require(),
        final=[],
        by_day={},
        blocks={},
        controllers={},
        today="2026-12-18",
        now=T,
        tz=UTC,
        ssm=1,
    )
    assert ledger["external"]["emhass"]["saved_kwh"] is None and not ledger["controllers"]
    assert hass.states.get(eid).attributes["bridge"]["status"] == "unavailable"

    async def unload(*args):
        sensor._detach()
        return {}

    monkeypatch.setattr(b.Bridge, "update", unload)
    sensor.hass = None
    await sensor._refresh_export(datetime.now(UTC))
    assert c.emhass_report is None
    sensor.hass = hass
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_loss_tariff_and_clock_rollback(hass, freezer, monkeypatch):
    obj = await prepare(hass, freezer, monkeypatch, baseline="sensor.base", witness="sensor.proof")
    evidence(hass, role="base", value=0.25)
    obj.report(T - 60)
    clock(freezer, T + 1800)
    evidence(hass, value=0.5)
    evidence(hass, role="proof", value=0.5, eur_per_kwh=0.45)
    assert obj.report(T + 1800)["saved_eur"] is None
    evidence(hass, role="proof", value=0.5)
    result = obj.report(T + 1800)
    assert result["saved_eur"] == -0.0625 and result["saved_kwh"] == -0.25
    assert obj.report(T - 60)["saved_kwh"] is None
    assert not obj.frozen and not obj.readings and not obj.baselines


async def test_repeated_counter_boundary_rejects_conflict(hass, freezer, monkeypatch):
    obj = await prepare(hass, freezer, monkeypatch, counter_id="dedicated")
    er.async_get(hass).async_get_or_create(
        "sensor", "hardware", "dedicated", suggested_object_id="hp"
    )
    for ts, v in [(T, 1), (T + 1800, 2), (T + 1800, 3)]:
        clock(freezer, ts)
        hass.states.async_set(
            "sensor.hp",
            str(v),
            dict(
                state_class="total_increasing",
                device_class="energy",
                sample_utc=iso(ts),
                unit_of_measurement="kWh",
            ),
        )
        out = obj.report(ts)
    assert out["observed_paired_kwh"] is None
