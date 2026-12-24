"""NC0 must leave HA's runtime catalogue and existing advice path unchanged."""

from __future__ import annotations

import pytest
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Event, HomeAssistant, callback

from custom_components.daikin_cycle_ml.const import DOMAIN
from tests.test_1012_card_settings_persistence import _install, real_reload  # noqa: F401
from tests.test_645_ask import TRIM_ADVICE

# This catalogue is the pre-NC0 baseline, not a derivation from services.yaml or
# the implementation. It also includes the intentionally internal legacy APIs.
_BASELINE = frozenset("""
    approve_advice archive_legacy_db assign_legacy_db cancel_dhw_boost dismiss_advice
    export_cop_hourly export_cycles export_legacy_db export_reports get_card_setup
    get_report import_datasheet label_cycle notify rebuild_reports recompute_baseline
    recompute_building recompute_kmeans release_control remove_user_datasheet report_action
    request_dhw_boost reset_counters reset_savings_baseline run_maintenance
    send_test_notification set_blueprint_active set_card_settings set_home_profile
    set_model_profile write_dhw_control
""".split())
# Separately account for the response-only action added by #656.
_EXPECTED = _BASELINE | {"emhass_runtime", "set_unit_curve"}      # #1572


@pytest.mark.usefixtures("real_reload")
async def test_nc0_offline_ha_reload_unload_preserves_legacy_catalogue(hass: HomeAssistant) -> None:
    equipment_calls: list[tuple[str, str]] = []

    @callback
    def collect(event: Event) -> None:
        domain = event.data["domain"]
        if domain in {"climate", "water_heater", "switch", "number", "input_number", "mqtt", "daikin_onecta"}:
            equipment_calls.append((domain, event.data["service"]))

    unsubscribe = hass.bus.async_listen(EVENT_CALL_SERVICE, collect)
    try:
        assert not hass.services.async_services().get(DOMAIN)
        entry = await _install(hass, "nc0_fixture")
        actual = frozenset(hass.services.async_services()[DOMAIN])
        assert actual == _EXPECTED, " ".join(sorted(actual))

        async def report_advice() -> None:
            result = await hass.services.async_call(
                DOMAIN, "report_action", {**TRIM_ADVICE, "entry_id": entry.entry_id, "ask": False},
                blocking=True, return_response=True,
            )
            assert result["recorded"] and result["kind"] == "advice"

        await report_advice()
        coordinator = entry.runtime_data
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.runtime_data is not coordinator
        assert frozenset(hass.services.async_services()[DOMAIN]) == _EXPECTED
        await report_advice()
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        assert frozenset(hass.services.async_services()[DOMAIN]) == _EXPECTED
        assert equipment_calls == []
    finally:
        unsubscribe()
