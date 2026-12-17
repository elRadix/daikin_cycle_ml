"""NC1 capture recovers from late P1/P2 connectivity without a user action."""

import asyncio
import json

import pytest
import yaml
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import native_trim_settings as ns
from custom_components.daikin_cycle_ml import planner_automation as pa
from homeassistant.components.automation import EVENT_AUTOMATION_RELOADED
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import CoreState, callback
from tests import test_574_blueprints as blueprint
from tests.test_1006_planner_automation import call
from tests.test_1086_nc1_trim_settings import form
from tests.test_1086_nc1_trim_shadow import AUTO, SETPOINT, TARGET, prepare, read_row


def capture_spy(monkeypatch, interceptor):
    original = pa._trim_status

    async def wrapped(*args, **kwargs):
        result = await original(*args, **kwargs)
        if kwargs.get("capture") is not None:
            await interceptor(result)
        return result

    monkeypatch.setattr(pa, "_trim_status", wrapped)


@blueprint.HASS
async def test_real_reload_then_late_mqtt_capture(hass, tmp_path, monkeypatch):
    (tmp_path / ".storage").mkdir()
    entry, cycle, row = await prepare(hass, tmp_path)
    db = entry.runtime_data.db.path
    cfg = {"automation": [{**row, "description": "Reload while MQTT still unavailable"}]}
    await hass.async_add_executor_job((tmp_path / "configuration.yaml").write_text, yaml.safe_dump(cfg))
    captures = []

    async def captured(result):
        captures.append(result.get("snapshot"))

    capture_spy(monkeypatch, captured)

    async def status():
        conn = await call(hass, entry.entry_id, cycle.entity_id, automation=AUTO)
        assert not conn.send_error.called
        return conn.send_result.call_args.args[1]["trim_preview"]["snapshot"]

    observed = []

    @callback
    def track(event):
        observed.append((event.data["domain"], event.data["service"]))

    unsub = hass.bus.async_listen(EVENT_CALL_SERVICE, track)
    try:
        # A normal unavailable state may be reported before the bridge boots.
        hass.states.async_set(TARGET, "unavailable")
        await hass.services.async_call("automation", "reload", blocking=True)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert await status() == "unverified"
        assert not await hass.async_add_executor_job(read_row, db)
        assert captures == ["unverified"]

        hass.states.async_set(TARGET, "unknown")
        hass.states.async_set("climate.other_bridge_lwt_deviation_heating", "heat")
        hass.states.async_set(SETPOINT, "32")
        await hass.async_block_till_done(wait_background_tasks=True)
        assert captures == ["unverified"]

        hass.states.async_set(TARGET, "heat", {"temperature": -1})
        await hass.async_block_till_done(wait_background_tasks=True)
        assert await status() == "saved"
        configured = await form(hass, entry)
        assert configured["description_placeholders"]["revision"] == "0"
        assert (await ns.async_settings(hass, entry)).revision == 0
        first = await hass.async_add_executor_job(read_row, db)
        assert len(first) == 1 and captures == ["unverified", "saved"]
        route = json.loads(first[0][0])["record"]["route"]
        assert route["entry"] == entry.entry_id and route["channels"]["offset"]["entity"] == TARGET
        assert observed == [("automation", "reload")]
        assert hass.states.get(AUTO).state == "on"

        hass.states.async_remove(TARGET)
        hass.states.async_set(TARGET, "heat", {"temperature": -1})
        await hass.async_block_till_done(wait_background_tasks=True)
        assert captures == ["unverified", "saved"]
        assert await hass.async_add_executor_job(read_row, db) == first
    finally:
        unsub()
        await hass.services.async_call("automation", "turn_off", {"entity_id": AUTO}, blocking=True)
        await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
@pytest.mark.parametrize("stopping", [False, True])
async def test_inflight_reload_and_reconnect_coalesce(hass, tmp_path, monkeypatch, stopping):
    entry, _, _ = await prepare(hass, tmp_path)
    captures = []
    first = asyncio.Event()
    release = asyncio.Event()

    async def captured(result):
        captures.append(result.get("snapshot"))
        if len(captures) == 1:
            first.set()
            await release.wait()

    capture_spy(monkeypatch, captured)
    try:
        hass.states.async_remove(TARGET)
        hass.bus.async_fire(EVENT_AUTOMATION_RELOADED)
        await asyncio.wait_for(first.wait(), 5)
        assert captures == ["unverified"]

        # While the first scan is in flight, one recheck must survive any
        # number of concurrent requests. The second probe is qualifying.
        hass.states.async_set(TARGET, "heat", {"temperature": -1})
        for _ in range(4):
            hass.bus.async_fire(EVENT_AUTOMATION_RELOADED)
        await hass.async_block_till_done()
        if stopping:
            hass.set_state(CoreState.stopping)
        release.set()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert captures == (["unverified"] if stopping else ["unverified", "saved"])
        assert len(await hass.async_add_executor_job(read_row, entry.runtime_data.db.path)) == int(not stopping)
    finally:
        hass.set_state(CoreState.running)
        release.set()
        await hass.services.async_call("automation", "turn_off", {"entity_id": AUTO}, blocking=True)
        await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
async def test_reconnect_skips_nonrunning_ha_and_detaches_on_entry_unload(hass, tmp_path, monkeypatch):
    startup_callbacks = []
    real_at_started = pa.async_at_started

    def remember_startup(hass, action):
        startup_callbacks.append(action)
        return real_at_started(hass, action)

    monkeypatch.setattr(pa, "async_at_started", remember_startup)
    entry, _, _ = await prepare(hass, tmp_path)
    captures = []

    async def captured(result):
        captures.append(result)

    capture_spy(monkeypatch, captured)
    try:
        hass.set_state(CoreState.stopping)
        hass.states.async_remove(TARGET)
        hass.states.async_set(TARGET, "heat", {"temperature": -1})
        hass.bus.async_fire(EVENT_AUTOMATION_RELOADED)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert not captures
    finally:
        hass.set_state(CoreState.running)
        await hass.services.async_call("automation", "turn_off", {"entity_id": AUTO}, blocking=True)
        assert await hass.config_entries.async_unload(entry.entry_id)

    hass.states.async_remove(TARGET)
    hass.states.async_set(TARGET, "heat", {"temperature": -1})
    hass.bus.async_fire(EVENT_AUTOMATION_RELOADED)
    startup_callbacks[0](hass)  # Simulate a callback already dispatched before unsubscribe.
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not captures


async def test_wake_set_ignores_invalid_or_unrelated_mapping(hass):
    entry = MockConfigEntry(domain=pa.DOMAIN, data={pa.CONF_P1P2_MAP: {
        "lw_setpoint": "climate.wrong_domain",
        "room_temp": ["sensor.malformed"],
        "other_role": "sensor.not_a_trim_input",
    }})
    assert pa._trim_wake_entities(hass, entry) == set()


@blueprint.HASS
@pytest.mark.parametrize("stop", ["ha", "entry"])
async def test_capture_is_not_submitted_after_lifecycle_changes(hass, tmp_path, monkeypatch, stop):
    from homeassistant.config_entries import ConfigEntryState

    (tmp_path / ".storage").mkdir()
    entry, _, _ = await prepare(hass, tmp_path)
    assert entry.state is ConfigEntryState.LOADED
    original = pa.async_trim_inventory
    checked = asyncio.Event()
    release = asyncio.Event()
    captures = []

    async def inventory(*args, **kwargs):
        result = await original(*args, **kwargs)
        checked.set()
        await release.wait()
        return result

    async def captured(result):
        captures.append(result.get("snapshot"))

    monkeypatch.setattr(pa, "async_trim_inventory", inventory)
    capture_spy(monkeypatch, captured)
    try:
        hass.bus.async_fire(EVENT_AUTOMATION_RELOADED)
        await asyncio.wait_for(checked.wait(), 5)
        if stop == "ha":
            hass.state = CoreState.stopping
        else:
            entry._async_set_state(hass, ConfigEntryState.UNLOAD_IN_PROGRESS, None)
        release.set()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert captures == [None]
        assert not await hass.async_add_executor_job(read_row, entry.runtime_data.db.path)
    finally:
        release.set()
        hass.state = CoreState.running
        if stop == "entry":
            entry._async_set_state(hass, ConfigEntryState.LOADED, None)
        await hass.services.async_call("automation", "turn_off", {"entity_id": AUTO}, blocking=True)
        await hass.config_entries.async_unload(entry.entry_id)
