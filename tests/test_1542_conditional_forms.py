"""#1542: version-safe conditional metadata and lossless options."""
from __future__ import annotations

import pytest
import voluptuous as vol
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import conditional_fields as cf
from custom_components.daikin_cycle_ml import services_reports as sr
from custom_components.daikin_cycle_ml.const import DOMAIN
from homeassistant import data_entry_flow
from homeassistant.helpers.service import async_get_cached_service_description


class _Optional(vol.Optional):
    def __init__(self, schema, *, visible, **kwargs):
        super().__init__(schema, **kwargs)
        self.visible = visible


class _Required(vol.Required):
    def __init__(self, schema, *, visible, **kwargs):
        super().__init__(schema, **kwargs)
        self.visible = visible


@pytest.mark.parametrize("new", [False, True])
@pytest.mark.parametrize("required", [False, True])
def test_marker_compatibility(monkeypatch, new, required):
    monkeypatch.setattr(data_entry_flow, "Optional", _Optional if new else None, raising=False)
    monkeypatch.setattr(data_entry_flow, "Required", _Required)
    condition = {"field": "enabled", "value": True}
    marker = cf.conditional_field("field", required=required, visible=condition, default=3)
    assert isinstance(marker, vol.Required if required else vol.Optional)
    assert vol.Schema({marker: int})({}) == {"field": 3}
    assert getattr(marker, "visible", None) == (condition if new else None)


async def test_quiet_hours_and_status_form_preserves_settings(hass, monkeypatch):
    """Use HA's real OptionsFlow dispatcher, with a second unrelated entry."""
    monkeypatch.setattr(data_entry_flow, "Optional", _Optional, raising=False)
    monkeypatch.setattr(data_entry_flow, "Required", _Required)
    saved = {"quiet_hours_enabled": True, "quiet_hours_start": "21:30", "quiet_hours_end": "07:30",
             "status_update_enabled": True, "status_update_interval_hours": 4}
    entry = MockConfigEntry(domain=DOMAIN, options=saved, data={"source_sensor": "sensor.a", "model": "epra12eav3"})
    other = MockConfigEntry(domain=DOMAIN, options={"quiet_hours_start": "22:00"},
                            data={"source_sensor": "sensor.b", "model": "epra12eav3"})
    entry.add_to_hass(hass)
    other.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "notifications"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "notifications_quiet_hours"})
    fields = {m.schema: m for m in result["data_schema"].schema}
    assert fields["quiet_hours_start"].visible == {"field": "quiet_hours_enabled", "value": True}
    assert fields["quiet_hours_end"].visible == fields["quiet_hours_start"].visible
    assert fields["status_update_interval_hours"].visible == {"field": "status_update_enabled", "value": True}
    result = await hass.config_entries.options.async_configure(result["flow_id"],
        {"quiet_hours_enabled": False, "status_update_enabled": False})
    assert result["type"] == "create_entry"
    for key in ("quiet_hours_start", "quiet_hours_end", "status_update_interval_hours"):
        assert result["data"][key] == saved[key]
    assert result["data"]["quiet_hours_enabled"] is False
    assert other.options == {"quiet_hours_start": "22:00"}


@pytest.mark.parametrize("version", [(2026, 12), (2027, 1)])
async def test_report_description_registered_only_on_supported_ha(hass, monkeypatch, version):
    monkeypatch.setattr(sr, "MAJOR_VERSION", version[0])
    monkeypatch.setattr(sr, "MINOR_VERSION", version[1])
    sr.async_register_report_services(hass)
    await sr.async_register_conditional_report_description(hass)
    desc = async_get_cached_service_description(hass, DOMAIN, sr.SERVICE_GET_REPORT)
    if version < (2027, 1):
        assert desc is None
    else:
        assert desc["fields"]["start"]["visible"] == {"field": "period_type", "value": "range"}
        assert desc["fields"]["end"]["required"] is True
        assert desc["fields"]["period"]["visible"]["operator"] == "not_eq"
        assert desc["fields"]["history"]["visible"]["operator"] == "not_eq"
        assert desc["response"]["optional"] is False


@pytest.mark.parametrize("data", [
    {"period_type": "range", "period": "2026-12", "start": "2026-12-01", "end": "2026-12-02"},
    {"period_type": "range", "start": "2026-12-01"},
    {"period_type": "range", "end": "2026-12-02"},
    {"period_type": "month", "start": "2026-12-01"},
    {"period_type": "week", "end": "2026-12-02"},
])
async def test_direct_service_rejects_fields_for_other_period(hass, data):
    sr.async_register_report_services(hass)
    with pytest.raises(vol.Invalid):
        await hass.services.async_call(DOMAIN, sr.SERVICE_GET_REPORT, data, blocking=True, return_response=True)
    assert sr.SCHEMA_GET_REPORT({"period_type": "range", "start": "2026-12-01", "end": "2026-12-02"})["start"] == "2026-12-01"
    assert sr.SCHEMA_GET_REPORT({"period": "2026-12"})["period"] == "2026-12"


async def test_native_notification_disabled_preserves_destinations(hass, monkeypatch):
    monkeypatch.setattr(data_entry_flow, "Optional", _Optional, raising=False)
    monkeypatch.setattr(data_entry_flow, "Required", _Required)
    saved = {"native_notifications_enabled": True, "native_notify_target": "notify.example",
             "native_notify_modes": ["ask"], "native_notify_path": "/lovelace/0"}
    entry = MockConfigEntry(domain=DOMAIN, options=saved, data={"source_sensor": "sensor.a", "model": "epra12eav3"})
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    flow = hass.config_entries.options._progress[result["flow_id"]]
    result = await flow.async_step_notifications_native()
    fields = {marker.schema: marker for marker in result["data_schema"].schema}
    assert fields["native_notify_modes"].visible == {"field": "native_notifications_enabled", "value": True}
    assert fields["native_notify_mobile_entry"].visible[-1] == {"field": "native_notify_mobile", "operator": "exists"}
    assert fields["native_notify_telegram_chat"].visible[-1] == {"field": "native_notify_telegram_event", "operator": "exists"}
    result = await flow.async_step_notifications_native({"native_notifications_enabled": False})
    assert result["data"] == {**saved, "native_notifications_enabled": False}
    bad = await flow.async_step_notifications_native({"native_notifications_enabled": True, "native_notify_path": "//example.org"})
    assert bad["errors"]["base"] == "nco_invalid_path"


async def test_emhass_conditional_metadata(hass, monkeypatch):
    from custom_components.daikin_cycle_ml import emhass_setup as em

    monkeypatch.setattr(data_entry_flow, "Optional", _Optional, raising=False)
    monkeypatch.setattr(data_entry_flow, "Required", _Required)
    entry = MockConfigEntry(domain=DOMAIN, data={"source_sensor": "sensor.a", "model": "epra12eav3"})
    entry.add_to_hass(hass)
    fields = {m.schema: m for m in em.shared_form(hass, entry, {}).schema}
    own = {"field": "planner", "value": "custom"}      # #1893: one question first
    assert fields["mode"].visible == own
    assert fields["legacy_index"].visible == [own, {"field": "mode", "value": "legacy"}]
    assert fields["dhw"].visible == [own, {"field": "mode", "value": "enrich"}]
    assert fields["power"].visible == [own, {"field": "closed_loop", "value": True}]
    assert fields["execute_dhw"].visible == [own, {"field": "dhw", "value": True}, {"field": "nco", "value": True}, {"field": "mode", "value": "enrich"}]
    # YAML/direct submissions are independently checked even when an editor hides them.
    with pytest.raises(ValueError, match="requires"):
        await em.review(hass, entry, {"mode": "monitor", "dhw": True})
