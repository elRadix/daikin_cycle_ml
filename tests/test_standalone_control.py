"""Native profiles on a new installation with no HA automations or scripts."""
import pytest

from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import callback

from custom_components.daikin_cycle_ml import native_profiles as profiles
from tests.test_1086_live_provider import call
from tests.test_1086_nc1_trim_shadow import prepare, blueprint, real_reload  # noqa: F401
from tests.test_1086_profiles import edit


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_fresh_native_profiles(hass, tmp_path):
    writes = []

    @callback
    def track(event):
        if event.data["domain"] in {"automation", "script", "number", "climate", "switch", "water_heater", "select"}:
            writes.append(event.data)

    unsub = hass.bus.async_listen(EVENT_CALL_SERVICE, track)
    entry, _, _ = await prepare(hass, tmp_path, standalone=True)
    # A hybrid can use all nine. Other models leave out what they ignore (#1561).
    hass.config_entries.async_update_entry(entry, data={**entry.data, "model": "evlq08cv3"})
    try:
        assert not hass.states.async_entity_ids("automation")
        view = await call(hass, entry, "read_profiles")
        assert len(view["profiles"]) == 9
        for name in profiles.CATALOG:
            row = view["profiles"][name]
            assert row["source"] == "native" and row["effective"] == "off"
            view = await call(hass, entry, "save_profile", **edit(view, name))
            assert view["profiles"][name]["effective"] == "advise"
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        again = await call(hass, entry, "read_profiles")
        assert again["profiles"] == view["profiles"]
        runtime = entry.runtime_data.control.native
        status = await runtime.scan()
        assert status["preferences"]["imported"] == 0 and status["native_advice"]
        assert not runtime.live.offers
        assert not writes
    finally:
        unsub()
        await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_existing_registered_control_is_disabled(hass, tmp_path):
    from homeassistant.helpers import entity_registry as er

    entry, _, original = await prepare(hass, tmp_path, run_mode="act")
    try:
        assert hass.states.is_state("automation.nc1", "on")
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        registry = er.async_get(hass)
        row = registry.async_get("automation.nc1")
        assert row.disabled_by == er.RegistryEntryDisabler.INTEGRATION
        assert hass.states.get(row.entity_id) is None
        assert hass.data["automation"].get_entity(row.entity_id) is None
        assert original["id"] == row.unique_id
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert not hass.states.get(row.entity_id)
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
async def test_public_legacy_permissions_are_denied(hass, tmp_path):
    from homeassistant.exceptions import ServiceValidationError
    from custom_components.daikin_cycle_ml import control, blueprint_support

    entry, _, _ = await prepare(hass, tmp_path, run_mode="ask")
    try:
        tracker = entry.runtime_data.control
        auto = "automation.nc1"
        with pytest.raises(ServiceValidationError) as rejected:
            await tracker.async_set_active(auto, True, False)
        assert rejected.value.translation_key == "native_only"
        assert not tracker._advice_bound({"automation": auto})
        gate = control.control_summary(entry.runtime_data)["act_gate"][auto]
        assert gate["allowed"] is False and gate["reasons"] == ["native_only"]
        assert auto in blueprint_support.automation_attrs(
            entry.runtime_data.data, entry.runtime_data)["automation"]["blocked"]
        data = {"automation": auto, "blueprint": "damped_lwt_comfort_trim", "operation": "start"}
        assert not control._dhw_authorized(hass, tracker, data)
        assert control._dhw_authorized(hass, tracker, dict(data, operation="release"))
        assert (await tracker.async_set_active(auto, False, False))["changed"] == [auto]
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
async def test_retirement_rechecks_after_storage_read(hass, tmp_path, monkeypatch):
    from homeassistant.components.automation import EVENT_AUTOMATION_RELOADED
    from homeassistant.helpers import entity_registry as er
    from custom_components.daikin_cycle_ml import native_retirement as retirement

    entry, _, original = await prepare(hass, tmp_path, run_mode="act")
    registry = er.async_get(hass)
    name = "automation.nc1"
    feature = "damped_lwt_comfort_trim"
    entity = hass.data["automation"].get_entity(name)
    path = original["use_blueprint"]["path"]

    async def verify_untouched():
        hass.bus.async_fire(EVENT_AUTOMATION_RELOADED)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert not registry.async_get(name).disabled_by
        assert hass.states.is_state(name, "on")

    try:
        with monkeypatch.context() as patch:
            patch.setattr(retirement, "obligations", lambda journal: {feature: "return_pending"})
            await verify_untouched()
        with monkeypatch.context() as patch:
            from custom_components.daikin_cycle_ml import control
            discover = control.discover_instances
            patch.setattr(control, "discover_instances", lambda h: {name: dict(discover(h)[name], blueprint="other")})
            await verify_untouched()
        with monkeypatch.context() as patch:
            patch.setattr(type(entity), "unique_id", property(lambda _: "different"))
            await verify_untouched()
        with monkeypatch.context() as patch:
            patch.setattr(retirement, "original_inputs", lambda item, loaded: {"run_mode": "act", "rev": object()})
            await verify_untouched()
        with monkeypatch.context() as patch:
            patch.setattr(control, "discover_instances", lambda h: {name: dict(discover(h)[name], source_entry_id="other")})
            await verify_untouched()
        assert entity.referenced_blueprint == path
        with monkeypatch.context() as patch:
            patch.setattr(retirement, "original_inputs", lambda item, loaded: {"backend": "p1p2"})
            patch.setattr(retirement, "CATALOG", {})
            hass.bus.async_fire(EVENT_AUTOMATION_RELOADED)
            await hass.async_block_till_done(wait_background_tasks=True)
            assert registry.async_get(name).disabled_by == er.RegistryEntryDisabler.INTEGRATION
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
