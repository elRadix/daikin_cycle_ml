"""HA options, automatic interval collection and Planner evidence."""

from unittest.mock import AsyncMock

import pytest
from homeassistant.config_entries import ConfigEntries
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import emhass_setup as ui
from custom_components.daikin_cycle_ml import emhass_bridge as api
from custom_components.daikin_cycle_ml.config_flow import DaikinCycleMLOptionsFlow
from custom_components.daikin_cycle_ml.emhass_history import History
from tests.test_639_savings import _with_history
from tests.test_877_emhass_bridge import CFG, T, clock, packets, prepare

ATTRS = dict(device_class="energy", state_class="total_increasing", unit_of_measurement="kWh")


def meter(hass):
    er.async_get(hass).async_get_or_create("sensor", "hardware", "hp1", suggested_object_id="hp")
    hass.states.async_set("sensor.hp", "4", ATTRS)


async def start(hass, entry, step="emhass_test"):
    flow = hass.config_entries.options
    result = await flow.async_init(entry.entry_id)
    assert "emhass" in result["menu_options"]
    await flow.async_configure(result["flow_id"], user_input={"next_step_id": "emhass"})
    return await flow.async_configure(result["flow_id"], user_input={"next_step_id": step})


async def test_ui(hass, monkeypatch):
    c = await _with_history(hass)
    entry = c.entry
    old = dict(entry.options)
    meter(hass)
    reg = dr.async_get(hass)
    for i, url in enumerate([CFG["origin"], None, "http://emhass.example.org"]):
        reg.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={("demo", str(i))},
            name="EMHASS",
            configuration_url=url,
        )
    assert ui.origins(hass) == [CFG["origin"]]
    app = reg.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("hassio", "5b918bf2_emhass")}, name="EMHASS",
        configuration_url="homeassistant://app/5b918bf2_emhass",
    )
    assert ui.origins(hass) == ["http://5b918bf2-emhass:5000", CFG["origin"]]      # the installed app (#1896)
    reg.async_remove_device(app.id)
    with monkeypatch.context() as patch:
        from types import SimpleNamespace

        devices = [
            SimpleNamespace(
                name="EMHASS", model=None, manufacturer=None, configuration_url=CFG["origin"],
                identifiers=set(),
            )
        ]
        patch.setattr(dr, "async_get", lambda _: SimpleNamespace(devices=devices))
        assert ui.origins(hass) == [CFG["origin"]]
    assert ui.meters(hass, entry) == {"sensor.hp": "hp1"}
    first = await start(hass, entry)
    flow = hass.config_entries.options
    values = {k: v for k, v in CFG.items() if k != "revision"}
    values["step_seconds"] = "1800"
    wire = AsyncMock(side_effect=TimeoutError())
    monkeypatch.setattr(api, "request", wire)
    failed = await flow.async_configure(first["flow_id"], user_input=values)
    assert failed["errors"]["base"] == "emhass_failed"
    assert not entry.options.get(ui.LINK)
    run, plan = packets()
    wire.side_effect = [run, plan]
    ok = await flow.async_configure(first["flow_id"], user_input=values)
    assert ok["step_id"] == "emhass_confirm" and CFG["token"] not in str(ok)
    assert ok["description_placeholders"]["notice"] == ""
    assert [c.args[2] for c in wire.await_args_list] == [api.RUN, api.RUN, api.PLAN]
    wire.side_effect = TimeoutError()
    done = await flow.async_configure(first["flow_id"], user_input={})
    assert done["type"] == "create_entry" and CFG["token"] not in str(done)
    assert await ConfigEntries.async_reload(hass.config_entries, entry.entry_id)
    await hass.async_block_till_done()
    assert dict(entry.options) == {**old, ui.LINK: entry.options[ui.LINK]}
    assert (await ui.settings(hass, entry))["origin"] == CFG["origin"]
    eid = er.async_get(hass).async_get_entity_id(
        "sensor", "daikin_cycle_ml", f"daikin_cycle_ml_{entry.entry_id}_emhass"
    )
    connected = hass.states.get(eid)
    assert connected.attributes["bridge"]["status"] == "unavailable"
    assert connected.attributes["bridge_configured"] is True
    assert connected.state == connected.attributes["status"]
    stop = await start(hass, entry, "emhass_disconnect")
    await flow.async_configure(stop["flow_id"], user_input={})
    assert await ConfigEntries.async_reload(hass.config_entries, entry.entry_id)
    await hass.async_block_till_done()
    assert await ui.settings(hass, entry) is None
    disconnected = hass.states.get(eid)
    assert "bridge" not in disconnected.attributes
    assert disconnected.attributes["bridge_configured"] is False
    assert disconnected.state == "not_configured"
    assert disconnected.attributes["status"] == "partial"
    await hass.config_entries.async_remove(entry.entry_id)


@pytest.mark.parametrize(
    ("load", "step", "field"),
    [(7, "1800", "load_index"), (0, "900", "step_seconds")],
)
async def test_ui_rejects_mapping_that_current_plan_cannot_supply(hass, monkeypatch, load, step, field):
    c = await _with_history(hass)
    meter(hass)
    run, plan = packets()
    wire = AsyncMock(side_effect=[run, plan])
    monkeypatch.setattr(api, "request", wire)
    result = await start(hass, c.entry)
    values = {k: v for k, v in CFG.items() if k != "revision"}
    values.update(load_index=load, step_seconds=step, origin="http://homeassistant.local:5000")
    flow = hass.config_entries.options
    mismatch = await flow.async_configure(result["flow_id"], user_input=values)
    assert mismatch["step_id"] == "emhass_test"
    assert mismatch["errors"] == {field: "emhass_mapping"}
    assert CFG["token"] not in str(mismatch)
    assert not c.entry.options.get(ui.LINK)

    # A fresh server with no plan can still be connected in read-only mode.
    wire.side_effect = [{**run, "status": "no-run"}, {**plan, "status": "no-run"}]
    ok = await flow.async_configure(result["flow_id"], user_input=values)
    assert ok["step_id"] == "emhass_confirm"
    assert ok["description_placeholders"]["notice"].startswith("This connection is not encrypted")      # #1896
    assert [call.args[2] for call in wire.await_args_list] == [api.RUN, api.PLAN] * 2
    await hass.config_entries.async_remove(c.entry.entry_id)


async def test_ui_single_slot_cannot_validate_a_time_grid(hass, monkeypatch):
    entry = MockConfigEntry(domain="daikin_cycle_ml", data={})
    meter(hass)
    run, plan = packets(n=1)
    monkeypatch.setattr(api, "request", AsyncMock(side_effect=[run, plan]))
    with pytest.raises(ValueError, match="not enough slots"):
        await ui.test_connection(hass, entry, CFG)


async def test_ui_changed(hass, monkeypatch):
    entry = MockConfigEntry(domain="daikin_cycle_ml", data={})
    entry.add_to_hass(hass)
    flow = DaikinCycleMLOptionsFlow()
    flow.hass = hass
    flow.handler = entry.entry_id
    assert (await flow.async_step_emhass_confirm({}))["type"] == "abort"
    assert (await flow.async_step_emhass_test())["type"] == "form"
    meter(hass)
    wire = AsyncMock(side_effect=[{}, {}])
    monkeypatch.setattr(api, "request", wire)
    with pytest.raises(ValueError):
        await ui.test_connection(hass, entry, CFG)
    cfg = api.CONNECTION(CFG | dict(counter_id="hp1"))
    await ui.save(hass, entry, cfg)
    hass.states.async_remove("sensor.hp")
    flow._pending_emhass = cfg
    assert (await flow.async_step_emhass_confirm({}))["reason"] == "emhass_changed"
    assert (await ui.save(hass, entry, None))[ui.LINK] == "disabled"
    assert await ui.store(hass, entry.entry_id).async_load() is None


async def test_automatic_history(hass, freezer, monkeypatch):
    meter(hass)
    obj = await prepare(hass, freezer, monkeypatch, counter_id="hp1")
    h = obj.history
    for d in (3, 2, 1):
        h.add(T - d * 86400, 0.8, False)
    assert h.reference(T) == 0.8
    for i in range(31):
        now = T + i * 60 + 4
        clock(freezer, now)
        hass.states.async_set("sensor.hp", str(10 + i * 0.01), ATTRS)
        out = obj.report(now)
    assert out["reference_delta_kwh"] == pytest.approx(0.5)
    assert out["paired_slots"] == 0 and out["saved_kwh"] is None
    assert out["series"][0]["meter"] == pytest.approx(0.3)
    assert not out["series"][0]["exact"]
    await h.flush()
    other = History(hass, "a", "A", 1800)
    await other.load()
    assert other.rows == h.rows and other.boundary is None
    for offset, value in [(3600, 15), (3660, 1), (3900, 2)]:
        other.sample(T + offset, value, None, T + offset)
    other.sample(T, 2, None, T + 4000)
    assert other.last is None and len(other.rows) == 4


async def test_emhass_planner(hass, monkeypatch):
    from tests import test_652_planner_card as card

    base = await card._states(hass, monkeypatch)
    eid = next(i for i, e in base["entities"].items() if e["translation_key"] == "emhass")
    upcoming = card._clock(base) or T
    state = {
        "state": "partial",
        "attributes": {
            "status": "partial",
            "bridge_configured": True,
            "bridge": {
                "status": "captured",
                "paired_slots": 1,
                "planned_slots": 2,
                "verified_slots": 1,
                "saved_kwh": -0.03,
                "saved_eur": -0.0075,
                "series": [
                    {"start": T, "plan": 0.5, "meter": 0.4, "reference": 0.6, "exact": True},
                    {"start": T + 1800, "plan": 0.6, "meter": None, "exact": False},
                ],
                "plan": [{"start_utc": upcoming, "end_utc": upcoming + 1800, "watts": 900}],
            }
        },
    }
    base["states"][eid] = state
    monkeypatch.setattr(card, "TABS", ["emhass"])
    out = card._node({lang: {**base, "lang": lang} for lang in card.LANGS})
    for lang in card.LANGS:
        case = out["cases"][lang]
        assert "emhass" in case["model"]["tabs"]
        assert "data-em-effect" in case["html"]["emhass"]
        assert 'class="em-bars"' in case["html"]["emhass"] and "900 W" in case["html"]["emhass"]
    state["state"] = "unavailable"
    stale = card._node({"en": base})["cases"]["en"]["html"]["emhass"]
    assert "900 W" not in stale and "Connection broken" in stale and "⛓️‍💥" in stale
    state.update(state="not_configured", attributes={"bridge_configured": False, "status": "partial"})
    monkeypatch.setattr(card, "TABS", ["settings"])
    export = card._node({"en": base})["cases"]["en"]
    assert "emhass" not in export["model"]["tabs"]
    assert "Export only" in export["html"]["settings"] and "900 W" not in export["html"]["settings"]
    state["attributes"]["restored"] = True
    assert "Export only" not in card._node({"en": base})["cases"]["en"]["html"]["settings"]



async def test_conflicting_interval_stays_excluded(hass, freezer, monkeypatch):
    from tests.test_877_emhass_bridge import evidence

    obj = await prepare(hass, freezer, monkeypatch)
    clock(freezer, T + 1800)
    evidence(hass, value=0.3)
    obj.report(T + 1800)
    obj.history.add(T, 0.3, True)
    evidence(hass, value=0.35)
    obj.report(T + 1800)
    assert obj.report(T + 1800)["paired_slots"] == 0 and not obj.history.rows

async def test_connection_is_distinct_from_plan_availability(hass, freezer, monkeypatch):
    clock(freezer, T - 60)
    bridge = api.Bridge(hass, "a", api.CONNECTION(CFG))
    run, plan = packets()
    empty = dict(run, status="no-run")
    wire = AsyncMock(side_effect=[
        empty, dict(plan, status="no-run"), empty,
        run, plan, run,
        TimeoutError(),
        run, plan, run,
    ])
    monkeypatch.setattr(api, "request", wire)
    for connected, planned in [(True, False), (True, True), (False, False), (True, True)]:
        out = await bridge.update(None)
        assert out["api_connected"] is connected
        assert bool(out["plan"]) is planned


async def test_disconnect_cannot_recreate_history_after_an_in_flight_refresh(hass, monkeypatch):
    import asyncio

    from custom_components.daikin_cycle_ml.emhass_export import EMHASSExportSensor
    from custom_components.daikin_cycle_ml.emhass_history import history_store

    entry = (await _with_history(hass)).entry
    hass.data[api.KEY] = {entry.entry_id: api.CONNECTION(CFG)}
    entities = []
    original = EMHASSExportSensor.async_added_to_hass

    async def attach(entity):
        entities.append(entity)
        await original(entity)

    monkeypatch.setattr(EMHASSExportSensor, "async_added_to_hass", attach)
    monkeypatch.setattr(api, "request", AsyncMock(side_effect=TimeoutError()))
    registry = er.async_get(hass)
    eid = registry.async_get_entity_id(
        "sensor", "daikin_cycle_ml", f"daikin_cycle_ml_{entry.entry_id}_emhass"
    )
    registry.async_update_entity(eid, disabled_by=None)
    assert await ConfigEntries.async_reload(hass.config_entries, entry.entry_id)
    await hass.async_block_till_done()
    bridge = entities[-1]._bridge
    assert bridge is not None
    bridge.history.add(T, 0.4, True)
    await bridge.history.flush()
    assert await history_store(hass, entry.entry_id).async_load() is not None
    bridge.history.add(T, 0.5, True)

    request_entered = asyncio.Event()
    release_request = asyncio.Event()

    async def delayed_request(*args):
        request_entered.set()
        await release_request.wait()
        raise TimeoutError

    monkeypatch.setattr(api, "request", delayed_request)
    sensor = entities[-1]
    refresh = asyncio.create_task(sensor.async_update())
    try:
        await asyncio.wait_for(request_entered.wait(), 2)
        stop = await start(hass, entry, "emhass_disconnect")
        result = await hass.config_entries.options.async_configure(stop["flow_id"], user_input={})
        assert result["type"] == "create_entry"
        assert await history_store(hass, entry.entry_id).async_load() is None
    finally:
        release_request.set()
        await refresh
    assert sensor.native_value == "not_configured"
    assert sensor.extra_state_attributes["bridge_configured"] is False
    assert "bridge" not in sensor.extra_state_attributes
    assert sensor.coordinator.emhass_report is None
    await sensor.async_update()  # closed bridges must never resume API calls
    assert sensor.native_value == "not_configured"
    assert await history_store(hass, entry.entry_id).async_load() is None
    await hass.config_entries.async_remove(entry.entry_id)


async def test_history_retirement_drains_an_active_store_write(hass, monkeypatch):
    import asyncio

    from custom_components.daikin_cycle_ml.emhass_history import history_store

    history = History(hass, "retiring", "A", 1800)
    history.add(T, 0.4, True)
    write_started = asyncio.Event()
    release_write = asyncio.Event()
    original = history.store.async_save

    async def delayed_save(data):
        write_started.set()
        await release_write.wait()
        await original(data)

    monkeypatch.setattr(history.store, "async_save", delayed_save)
    writing = asyncio.create_task(history.flush())
    await asyncio.wait_for(write_started.wait(), 2)
    retiring = asyncio.create_task(history.retire())
    try:
        await asyncio.sleep(0)
        assert not retiring.done()
    finally:
        release_write.set()
        await asyncio.gather(writing, retiring)
    store = history_store(hass, "retiring")
    await store.async_remove()
    history.add(T, 0.5, True)
    await history.flush()
    assert await store.async_load() is None
