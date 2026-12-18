"""Existing EMHASS schedules retain control of all optimizations."""

from copy import deepcopy
from unittest.mock import AsyncMock
from types import SimpleNamespace
import pytest

from custom_components.daikin_cycle_ml import (
    emhass_setup as ui,
    emhass_shared as sh,
    emhass_bridge as api,
)
from tests.test_emhass_wizard import start, meter, _with_history
from tests.test_877_emhass_bridge import CFG, T, clock, packets

CONFIG = {
    "optimization_time_step": 30,
    "number_of_deferrable_loads": 2,
    "solar": True,
    "battery": {"capacity": 12000},
    "heat_topology": {
        "extend_deferrable_loads": True,
        "sources": [
            {"id": "hp", "type": "heatpump", "nominal_power": 1800, "carnot_efficiency": 0.38},
            {"id": "booster", "type": "electric"},
        ],
        "storage": [
            {"id": "home", "thermal_mass": 4, "start_temperature": 20},
            {"id": "water", "volume": 0.19},
        ],
        "flows": [
            {"from": "booster", "to": "water"},
            {"from": "water", "to": "home"},
            {"from": "hp", "to": "home"},
            {"from": "hp", "to": "water"},
        ],
    },
}
MODEL = {
    "house": {"thermal_mass": 6, "loss_coefficient": 0.15},
    "heat_pump": {"carnot_efficiency": 0.41},
    "tank": {"volume": 0.2, "thermal_loss": 0.04, "start_temperature": 49},
}
DATA = {k: CFG[k] for k in ("origin", "meter", "token", "dedicated_meter_confirmed")} | dict(
    mode="enrich", dhw=True, nco=True
)


def test_isolated_copy_and_drift():
    mapping = sh.discover(CONFIG, True)
    assert (
        mapping["load_index"] == 3 and mapping["tank_load"] == 4 and mapping["step_seconds"] == 1800
    )
    assert "tank" not in sh.discover(CONFIG, False)
    graph = CONFIG["heat_topology"]
    before = deepcopy(CONFIG)
    new, diff = sh.overlay(graph, mapping, MODEL)
    assert new["storage"][0]["thermal_mass"] == 6 and new["storage"][1]["volume"] == 0.2
    assert new["sources"][1] == graph["sources"][1] and new["flows"] == graph["flows"]
    assert diff["house.thermal_mass"] == [4, 6] and CONFIG == before
    info = dict(mode="monitor", digest=sh.fingerprint(CONFIG), mapping=mapping, original={})
    assert sh.runtime(CONFIG, info, MODEL, {})["status"] == "monitor"
    info["mode"] = "enrich"
    assert sh.runtime(CONFIG, info, MODEL, {"heat_topology": {}})["status"] == "conflict"
    assert sh.runtime(CONFIG, info, MODEL, {})["status"] == "review"
    with pytest.raises(ValueError):
        sh.runtime(CONFIG | {"solar": False}, info, MODEL, {})
    for field, value in (("optimization_time_step", 7), ("number_of_deferrable_loads", -1)):
        with pytest.raises(ValueError):
            sh.discover(CONFIG | {field: value}, False)
    for field, value in (("id", "water"), ("electric", False), ("type", "gas")):
        bad = deepcopy(CONFIG)
        bad["heat_topology"]["sources"][0][field] = value
        with pytest.raises(ValueError):
            sh.discover(bad, True)
    with pytest.raises(ValueError):
        sh.overlay(graph, mapping, MODEL | {"heat_pump": {"carnot_efficiency": 2}})
    bad = deepcopy(graph)
    bad["storage"][0]["thermal_mass"] = "template"
    with pytest.raises(ValueError):
        sh.overlay(bad, mapping, MODEL)


async def test_flow_and_schedule(hass, monkeypatch, freezer):
    coord = await _with_history(hass)
    entry = coord.entry
    meter(hass)
    clock(freezer, T - 60)
    run, packet = packets()
    for r in packet["plan"]:
        r["P_deferrable4"] = 500
        r["P_deferrable3"] = r["P_deferrable0"]
    wire = AsyncMock(side_effect=[TimeoutError(), CONFIG, run, packet, CONFIG])
    monkeypatch.setattr(api, "request", wire)
    monkeypatch.setattr(ui, "model", AsyncMock(return_value=MODEL))
    flow = hass.config_entries.options
    first = await start(hass, entry, "emhass_existing")
    submit = lambda data: flow.async_configure(first["flow_id"], user_input=data)
    assert (await submit(DATA))["errors"]
    review = await submit(DATA)
    assert review["step_id"] == "emhass_review" and CFG["token"] not in str(review)
    assert "tank.volume" in review["description_placeholders"]["changes"]
    assert (await submit({}))["type"] == "create_entry"
    cfg = await ui.settings(hass, entry)
    assert cfg["load_index"] == 3 and cfg["shared"]["original"]["house.thermal_mass"] == 4
    assert entry.options[sh.GUARD] == cfg["revision"]
    wire.side_effect = None
    wire.return_value = CONFIG
    payload = {"load_cost_forecast": [0.21, 0.31], "pv_power_forecast": [100, 500], "soc_init": 0.6}

    async def get(action="dayahead-optim", eid=entry.entry_id, rollback=False):
        return await hass.services.async_call(
            "daikin_cycle_ml",
            "emhass_runtime",
            dict(entry_id=eid, action=action, payload=payload, rollback=rollback),
            blocking=True,
            return_response=True,
        )

    for action in sh.ACTIONS:
        reply = await get(action)
        assert reply["status"] == "ready"
        assert reply["payload"] == payload | {
            "heat_topology": sh.overlay(CONFIG["heat_topology"], cfg["shared"]["mapping"], MODEL)[0]
        }
    assert (await get(rollback=True))["payload"] == payload
    assert (await get(eid="missing"))["status"] == "inactive"
    wire.return_value = CONFIG | {"solar": False}
    assert (await get())["status"] == "review"
    with pytest.raises(ValueError):
        await ui.save(hass, entry, cfg)
    obj = api.Bridge(hass, entry.entry_id, cfg)
    assert (await obj.update(None))["shared_status"] == "changed"
    assert not sh.permits(hass, entry.entry_id, 1)
    wire.side_effect = [CONFIG, run, packet, run]
    coord.emhass_report = await obj.update(None)
    clock(freezer, T + 1)
    assert sh.permits(hass, entry.entry_id, 1)
    assert not sh.permits(hass, entry.entry_id, -1)
    assert coord.emhass_report["plan"][0]["watts"] == 1700
    coord.emhass_report["plan"][0]["heating_watts"] = 0
    assert sh.permits(hass, entry.entry_id, -1)
    clock(freezer, T + 121)
    assert not sh.permits(hass, entry.entry_id, 1)
    assert all(
        len(c.args) == 3 and c.args[2] in (api.RUN, api.PLAN, sh.CONFIG)
        for c in wire.await_args_list
    )
    hass.states.async_remove("sensor.hp")
    wire.side_effect = None
    wire.return_value = CONFIG
    assert (await get())["status"] == "inactive"
    await hass.config_entries.async_remove(entry.entry_id)


async def test_review_modes(hass, monkeypatch):
    coord = await _with_history(hass)
    meter(hass)
    assert await ui.model(coord.entry)
    with pytest.raises(ValueError):
        await ui.review(hass, coord.entry, DATA | {"mode": "monitor"})
    run, packet = packets()
    packet["status"] = "no-run"
    monkeypatch.setattr(api, "request", AsyncMock(side_effect=[CONFIG, run, packet] * 2))
    empty = {k: {} for k in MODEL}
    monkeypatch.setattr(ui, "model", AsyncMock(return_value=empty))
    with pytest.raises(ValueError):
        await ui.review(hass, coord.entry, DATA)
    cfg, _ = await ui.review(hass, coord.entry, DATA | dict(mode="monitor", dhw=False, nco=False))
    assert not cfg["sync"] and sh.permits(hass, coord.entry.entry_id, 1)
    monkeypatch.setattr(api, "request", AsyncMock(return_value=CONFIG))
    assert sh.GUARD not in await ui.save(hass, coord.entry, cfg)
    await hass.config_entries.async_remove(coord.entry.entry_id)


def test_house_only():
    graph = CONFIG["heat_topology"]
    updated, _ = sh.overlay(graph, sh.discover(CONFIG, False), MODEL)
    assert updated["storage"][1] == graph["storage"][1]
