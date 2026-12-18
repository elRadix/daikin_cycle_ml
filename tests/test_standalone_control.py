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
    try:
        assert not hass.states.async_entity_ids("automation")
        view = await call(hass, entry, "read_profiles")
        assert len(view["profiles"]) == 8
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
