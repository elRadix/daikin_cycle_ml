"""Existing EMHASS schedules retain control of all optimizations."""

from copy import deepcopy
from unittest.mock import AsyncMock
from types import SimpleNamespace
import pytest

from custom_components.daikin_cycle_ml import (
    emhass_setup as ui,
    emhass_validation as check,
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
    planner="custom", mode="enrich", dhw=True, nco=True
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
        r.update(
            predicted_temp_heater3=20,
            predicted_temp_heater4=49,
            P_Load=500,
            P_PV=0,
            unit_load_cost=0.30,
            unit_prod_price=0.04,
            P_grid_pos=1700,
            P_grid_neg=0,
        )
        r["P_deferrable4"] = 500
        r["P_deferrable3"] = r["P_deferrable0"]
    wire = AsyncMock(side_effect=[TimeoutError(), CONFIG, run, packet, CONFIG])
    monkeypatch.setattr(api, "request", wire)
    monkeypatch.setattr(ui, "model", AsyncMock(return_value=MODEL))
    flow = hass.config_entries.options
    first = await start(hass, entry, "emhass_existing")
    def submit(data):
        return flow.async_configure(first["flow_id"], user_input=data)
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

    dry = run | dict(dry_run=True, errors=[], plan=packet["plan"])

    async def get(action="dayahead-optim", eid=entry.entry_id, rollback=False, compare=False):
        return await hass.services.async_call(
            "daikin_cycle_ml",
            "emhass_runtime",
            dict(entry_id=eid, action=action, payload=payload, rollback=rollback, compare=compare),
            blocking=True,
            return_response=True,
        )

    payload["freq"] = 30
    assert (await get())["status"] == "conflict"
    del payload["freq"]
    import asyncio

    wire.side_effect = asyncio.CancelledError
    with pytest.raises(asyncio.CancelledError):
        await ui.handle_runtime(
            hass,
            SimpleNamespace(
                data=dict(
                    entry_id=entry.entry_id, payload=payload, action=sh.ACTIONS[0], rollback=False
                )
            ),
        )
    assert hass.data[check.STATE][entry.entry_id] == "review"
    async def revoke(*args):
        await check.revoke(hass,entry.entry_id)
        return CONFIG
    with monkeypatch.context() as m:
        m.setattr(ui,"unchanged",revoke)
        wire.side_effect=[{},dry]
        assert (await get())["status"]=="inactive"
    for action in sh.ACTIONS:
        wire.side_effect = [CONFIG, {}, dry | dict(action=action), CONFIG]
        reply = await get(action)
        assert reply["status"] == "ready"
        assert reply["payload"] == payload | {
            "heat_topology": sh.overlay(CONFIG["heat_topology"], cfg["shared"]["mapping"], MODEL)[0]
        }
    assert (await get(rollback=True))["payload"] == payload
    assert (await get(eid="missing"))["status"] == "inactive"
    hass.data[check.STATE][entry.entry_id] = "checking"
    assert (await get())["status"] == "busy"
    hass.data[check.STATE].clear()
    wire.side_effect = None
    wire.return_value = CONFIG | {"solar": False}
    assert (await get())["status"] == "review"
    with pytest.raises(ValueError):
        await ui.save(hass, entry, cfg)
    obj = api.Bridge(hass, entry.entry_id, cfg)
    assert (await obj.update(None))["shared_status"] == "changed"
    assert not sh.permits(hass, entry.entry_id, 1)
    wire.side_effect = [CONFIG, {}, dry, {}]
    assert (await get(compare=True))["status"] == "review"
    wire.side_effect = [CONFIG, {}, dry, dry, CONFIG]
    assert (await get(compare=True))["forecast_cost"] == dict(original=12.24, proposed=12.24)
    wire.side_effect = [CONFIG, run, packet, run, CONFIG]
    coord.emhass_active_bridge = obj
    coord.emhass_report = await obj.update(None)
    clock(freezer, T + 1)
    assert sh.permits(hass, entry.entry_id, 1)
    assert not sh.permits(hass, entry.entry_id, -1)
    assert coord.emhass_report["action"] == "dayahead-optim"
    assert coord.emhass_report["setup"] == dict(
        restricted=True, tank=True, profile=False, other_loads=[4]
    )
    assert coord.emhass_report["plan"][0]["watts"] == 1700
    coord.emhass_report["plan"][0]["heating_watts"] = 0
    assert sh.permits(hass, entry.entry_id, -1)
    clock(freezer, T + 121)
    assert not sh.permits(hass, entry.entry_id, 1)
    assert all(
        (len(c.args) == 4 and c.args[2].startswith(check.DRY))
        or (len(c.args) == 3 and c.args[2] in (api.RUN, api.PLAN, sh.CONFIG))
        for c in wire.await_args_list
    )
    changed = deepcopy(packet)
    changed["plan"][0]["P_deferrable3"] = 5
    wire.side_effect = [CONFIG, run, changed, run, CONFIG]
    assert (await obj.update(None))["status"] == "unavailable"
    wire.side_effect = [CONFIG, {}, dry, CONFIG]
    hass.states.async_remove("sensor.hp")
    assert (await get())["status"] == "inactive"
    await hass.config_entries.async_remove(entry.entry_id)


async def test_review_modes(hass, monkeypatch):
    coord = await _with_history(hass)
    meter(hass)
    assert await ui.model(coord.entry)
    from custom_components.daikin_cycle_ml import emhass_export

    with monkeypatch.context() as m:
        m.setattr(emhass_export, "export", lambda *_: dict(draw_profile={"start_ts": 1}))
        m.setattr(emhass_export, "draw_profile", lambda *args: args[1])
        m.setattr(coord, "dhw_usage", dict(profile={}))
        assert (await ui.model(coord.entry))["draw_profile"] % 1800 == 0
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


def test_runtime_inputs_and_building_consumer():
    config = deepcopy(CONFIG)
    graph = config["heat_topology"]
    graph["consumers"] = [dict(type="building_demand", target="home", u_value=0.5)]
    mapping = sh.discover(config, True)
    _, diff = sh.overlay(graph, mapping, MODEL)
    assert "house.loss_coefficient" not in diff
    info = dict(mapping=mapping, original=diff, mode="enrich", digest=sh.fingerprint(config))
    for payload in [
        dict(freq=10),
        dict(def_load_config=[{"thermal_config": {}}, {}]),
        dict(number_of_deferrable_loads=3),
    ]:
        assert sh.runtime(config, info, MODEL, payload)["status"] == "conflict"
    keep = dict(def_load_config=[{}, {}], heat_topology=graph, optimization_time_step=30)
    assert sh.runtime(config, info, MODEL, keep)["status"] == "ready"
    model = MODEL | dict(draw_profile=dict(step_s=1800, profile=[0.2] * 48))
    out = sh.runtime(config, info | dict(profile=True), model, {})
    assert out["payload"]["heat_topology"]["consumers"][-1]["profile"] == [0.2] * 48
    with pytest.raises(ValueError):
        sh.attach_draw(out["payload"]["heat_topology"], mapping, model)


async def test_new_and_legacy(hass, monkeypatch):
    coord = await _with_history(hass)
    meter(hass)
    wire = AsyncMock()
    monkeypatch.setattr(api, "request", wire)
    config = CONFIG | dict(heat_topology=None)
    draft = deepcopy(CONFIG["heat_topology"])
    draft["storage"][0].update(min_temperatures=[18] * 48, max_temperatures=[21] * 48)
    model = MODEL | dict(
        heat_topology=draft, draw_profile=dict(step_s=1800, profile=[0.1] * 48, start_ts=T)
    )
    monkeypatch.setattr(ui, "model", AsyncMock(return_value=model))
    run, packet = packets()
    packet["status"] = "no-run"

    async def setup(mode, settings=config, **kw):
        wire.side_effect = [settings, run, packet]
        return (await ui.review(hass, coord.entry, DATA | dict(mode=mode, dhw=False) | kw))[0][
            "shared"
        ]

    for mode, c in (
        ("append", CONFIG),
        ("append", config | dict(optimization_time_step=10)),
        ("legacy", config),
    ):
        with pytest.raises(ValueError):
            await setup(mode, c)
    add = await setup("append")
    assert sh.runtime(config, add, model, {})["payload"]["heat_topology"]["extend_deferrable_loads"]
    assert sh.runtime(config, add, model, {"heat_topology": {}})["status"] == "conflict"
    legacy = await setup("legacy", legacy_index=1)
    assert sh.runtime(config, legacy, model, {})["status"] == "conflict"
    data = dict(def_load_config=[{}, dict(thermal_battery=dict(supply_temperature=35))])
    result = sh.runtime(config, legacy, model, data)
    assert result["payload"]["def_load_config"][1]["thermal_battery"]["carnot_efficiency"] == 0.41
    assert "carnot_efficiency" not in data["def_load_config"][1]["thermal_battery"]
    data["def_load_config"][1]["thermal_battery"]["efficiency"] = 0.95
    with pytest.raises(ValueError):
        sh.runtime(config, legacy, model, data)
    info = await setup("enrich", CONFIG, dhw=True, profile=True)
    assert info["profile"]
    entry = SimpleNamespace(entry_id="tmp", domain=ui.DOMAIN, options={})
    call = SimpleNamespace(
        data=dict(entry_id="tmp", payload={}, rollback=False, action=sh.ACTIONS[0])
    )
    with monkeypatch.context() as m:
        m.setattr(type(hass.config_entries), "async_get_entry", lambda self, e: entry)
        m.setattr(ui, "settings", AsyncMock(return_value=None))
        assert (await ui.handle_runtime(hass, call))["status"] == "inactive"
        m.setattr(ui, "settings", AsyncMock(return_value=dict(shared=info, revision="x")))
        m.setattr(check, "preview", lambda *_: {})
        wire.side_effect = [CONFIG, {}, {"plan": [{"timestamp": "2020-01-01T00:00:00Z"}]}]
        assert (await ui.handle_runtime(hass, call))["status"] == "review"
    await hass.config_entries.async_remove(coord.entry.entry_id)


async def test_passive_correlation(hass, monkeypatch):
    config = deepcopy(CONFIG)
    mapping = sh.discover(config, False)
    cfg = CFG | dict(
        sync=False,
        load_index=3,
        shared=dict(mode="monitor", mapping=mapping, digest=sh.fingerprint(config)),
    )
    run, packet = packets()
    for r in packet["plan"]:
        r.update(
            P_deferrable3=10,
            P_deferrable4=20,
            predicted_temp_heater3=20,
            predicted_temp_heater4=48,
            min_temp_heater3=18,
            max_temp_heater3=22,
            min_temp_heater4=42,
            max_temp_heater4=52,
        )
    for store, lo, hi in zip(config["heat_topology"]["storage"], (18, 42), (22, 52)):
        store.update(min_temperatures=[lo] * 48, max_temperatures=hi)
    cfg["shared"]["digest"] = sh.fingerprint(config)
    monkeypatch.setattr(api, "request", AsyncMock(side_effect=[run, packet, run, config] * 2))
    monkeypatch.setattr(api, "time", SimpleNamespace(time=lambda: T - 20))
    obj = api.Bridge(hass, "sample", cfg)
    await obj.capture(None, config)
    assert obj.validation == "monitored"
    packet["plan"][0]["min_temp_heater3"] = 42
    with pytest.raises(ValueError):
        await obj.capture(None, config)
    with pytest.raises(ValueError):
        check.preview({}, sh.ACTIONS[0], cfg)
    packet["plan"][0]["predicted_temp_heater3"] = None
    with pytest.raises(ValueError):
        check.signature(packet["plan"], mapping)
    with pytest.raises(ValueError):
        check.costs([dict(timestamp=1)], [dict(timestamp=2)], 1800)


async def test_recover_comparison_without_authority(hass):
    cfg = CFG | dict(sync=False)
    first = api.Bridge(hass, "one", cfg)
    first.history.plans = [
        [T, 1000, T - 90, T - 30],
        [T + 1800, 0, T - 90, T - 30],
        [T + 3600, 400, T - 90, T - 30],
    ]
    first.history.add(T, 0.4, True)
    await first.history.flush()
    obj = api.Bridge(hass, "one", cfg)
    await obj.history.load()
    obj.restore_history(T + 1900)
    assert obj.latest is None and not obj.verified and set(obj.frozen) == {T, T + 1800}
    assert obj.report(T + 1900)["paired_slots"] == 1
    assert not obj.report(T + 1900)["verified_slots"]
