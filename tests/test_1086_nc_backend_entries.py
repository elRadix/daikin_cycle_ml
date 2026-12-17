"""Real HA configuration and registry lifecycle with recorded sources and fake targets."""
from dataclasses import replace
from itertools import permutations

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import blueprint_support as bs
from custom_components.daikin_cycle_ml.const import ATTR_LW_SETPOINT, DOMAIN
from custom_components.daikin_cycle_ml.engine import p1p2
from custom_components.daikin_cycle_ml.engine.native_trim_preferences import PreviewBlock, preview_trim
from custom_components.daikin_cycle_ml.native_trim_settings import async_settings
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from tests.native_backend_replay import P12, TARGET, V1, V2, capture, channel
from tests.native_trim_replay import replay
from tests.test_512_p1p2_e2e import _load
from tests.test_588_card_setup import real_reload  # noqa: F401
from tests.test_1086_nc_hardware_replay import silent_bus  # noqa: F401

SOURCES = {V1: "sensor.althermasensors", V2: "sensor.espaltherma_e2e_source",
           P12: "sensor.bridge0_lwt_lwt_setpoint"}


def register(hass, mqtt, device, entity):
    domain, obj = entity.split(".")
    row = er.async_get(hass).async_get_or_create(domain, "mqtt", obj, config_entry=mqtt,
                                                 device_id=device.id, suggested_object_id=obj)
    assert row.entity_id == entity
    return row


async def setup_source(hass, backend, mqtt, device):
    sensor = SOURCES[backend]
    register(hass, mqtt, device, sensor)
    if backend in TARGET:
        register(hass, mqtt, device, TARGET[backend])
    if backend == P12:
        raw = _load(hass, "epra12eav3_bridge0")
        mapping = p1p2.detect(raw, "bridge0_").mapping
        data = dict(model="epra12eav3", source_type=P12, p1p2_prefix="bridge0_", p1p2_map=mapping)
        assert mapping["lw_setpoint"] == sensor
    else:
        raw = capture(backend)
        hass.states.async_set(sensor, raw["state"], raw["attributes"])
        data = dict(model="etvx12s23" if backend == V2 else "epra12eav3",
                    source_type="monolithic", source_sensor=sensor)
    if backend == V2:
        hass.states.async_set(TARGET[V2], "28.4", {"ram_only": True})
    entry = MockConfigEntry(domain=DOMAIN, entry_id=backend+"-entry", data=data)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


def selected(hass, entry, backend, device):
    """Independent synthetic installation manifest plus re-read of live discovery."""
    if backend not in TARGET or entry.entry_id != backend+"-entry":
        return None
    target = TARGET[backend]
    controls = bs.controls_cached(hass, entry)
    if controls[backend].get("lwt_target" if backend == V2 else "lwt_offset") != target:
        return None
    for entity in (SOURCES[backend], target):
        row = er.async_get(hass).async_get(entity)
        state = hass.states.get(entity)
        if (row is None or row.disabled_by or row.device_id != device.id or not state
                or state.state in ("unknown", "unavailable")):
            return None
    return row


@pytest.mark.parametrize("order", list(permutations((V1, V2, P12))))
@pytest.mark.usefixtures("real_reload", "silent_bus")
async def test_mixed_entry_lifecycle(hass, tmp_path, order):
    hass.config.config_dir = str(tmp_path)
    (tmp_path / ".storage").mkdir(exist_ok=True)
    mqtt = MockConfigEntry(domain="mqtt")
    mqtt.add_to_hass(hass)
    devices = {k: dr.async_get(hass).async_get_or_create(config_entry_id=mqtt.entry_id,
               identifiers={("mqtt", k)}) for k in order}
    entries = {}
    try:
        for key in order:
            entries[key] = await setup_source(hass, key, mqtt, devices[key])
        assert len({e.runtime_data.db.path for e in entries.values()}) == 3
        assert selected(hass, entries[P12], P12, devices[P12]) is None
        # The recorded climate is unavailable. Only the test replacement is controllable.
        hass.states.async_set(TARGET[P12], "heat", {"temperature": -1})
        for key in order:
            entry = entries[key]
            db = entry.runtime_data.db.path
            for _ in range(3):
                snap = await entry.runtime_data._async_update_data()
            assert snap.errors_total == 0 and SOURCES[key] in snap.source_entity_ids
            assert snap.attrs[ATTR_LW_SETPOINT] == pytest.approx({V1: 29, V2: 31.4, P12: 33}[key])
            assert not set(snap.source_entity_ids).intersection(set(SOURCES.values()) - {SOURCES[key]})
            assert await hass.config_entries.async_reload(entry.entry_id)
            await hass.async_block_till_done(wait_background_tasks=True)
            assert entry.runtime_data.db.path == db
            if key == V1:
                assert not bs.paired_esp_controls(hass, entry)
                assert await async_settings(hass, entry) is None
                assert channel(V1, "act") is None
                for mode in ("ask", "act"):
                    installed, selection, _ = channel(V2, mode)
                    fake = replace(selection.binding.endpoint, backend=V1)
                    denied = replace(selection, binding=replace(selection.binding, endpoint=fake))
                    assert preview_trim((installed,), denied) is PreviewBlock.BINDING
                original = hass.states.get(SOURCES[key])
                hass.states.async_remove(SOURCES[key])
                missing = await entry.runtime_data._async_update_data()
                assert not missing.attrs and missing.source_entity_ids == (SOURCES[key],)
                hass.states.async_set(SOURCES[key], original.state, original.attributes)
                recovered = await entry.runtime_data._async_update_data()
                assert recovered.attrs[ATTR_LW_SETPOINT] == 29 and not recovered.errors
                continue
            assert all(selected(hass, entries[k], key, devices[key]) is None for k in order if k != key)
            row = selected(hass, entry, key, devices[key])
            assert row is not None
            registry = er.async_get(hass)
            registry.async_update_entity(TARGET[key], device_id=devices[V1].id)
            assert selected(hass, entry, key, devices[key]) is None
            registry.async_update_entity(TARGET[key], device_id=devices[key].id)
            mode = "ask" if order.index(key) == 0 else "act"
            installed, selection, sample = channel(key, mode)
            endpoint = replace(sample.binding.endpoint, registry_id=row.id, device_id=row.device_id,
                               config_entry_id=row.config_entry_id)
            binding = replace(sample.binding, endpoint=endpoint)
            data = installed, replace(selection, binding=binding), replace(sample, binding=binding)
            # Even a correct initial selection is insufficient if identity changes before MARK.
            for cut in ("rebind", "exact"):
                def current():
                    actual = selected(hass, entry, key, devices[key])
                    return actual is not None and (actual.id, actual.unique_id, actual.device_id, actual.config_entry_id) == (
                        row.id, row.unique_id, row.device_id, row.config_entry_id)

                def recheck():
                    if recheck.called and cut == "rebind":
                        registry.async_update_entity(TARGET[key], device_id=devices[V1].id)
                    recheck.called = True
                    return current()

                recheck.called = False
                folder = tmp_path / (key + cut)
                folder.mkdir()
                assert current()
                calls, state = await replay(hass, folder, mode, cut, installation_data=data, recheck=recheck)
                assert calls == (0 if cut == "rebind" else 2)
                if cut == "rebind":
                    assert not current()
                    registry.async_update_entity(TARGET[key], device_id=devices[key].id)
                else:
                    assert not state.in_flight
    finally:
        for entry in entries.values():
            assert await hass.config_entries.async_unload(entry.entry_id)
