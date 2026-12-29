"""HA config-flow chooses the actual source before deciding automatic source mode."""

from unittest.mock import patch

from custom_components.daikin_cycle_ml.const import (
    DOMAIN,
    REQUIRED_ATTRIBUTES,
    SOURCE_SENSOR_ENTITY,
)
from tests.test_392_config_flow_all_models_e2e import STEP_INPUT


async def test_auto_source_does_not_ignore_custom_monolithic_selection(hass):
    custom = "sensor.renamed_altherma"
    attrs = dict.fromkeys(REQUIRED_ATTRIBUTES, 0)
    attrs.update({"INV frequency (rps)": 30, "3way valve(On:DHW_Off:Space)": "Off:Space"})
    hass.states.async_set(custom, "Online", attrs)
    assert hass.states.get(SOURCE_SENSOR_ENTITY) is None
    with patch("custom_components.daikin_cycle_ml.async_setup_entry", return_value=True):
        flow = hass.config_entries.flow
        r = await flow.async_init(DOMAIN, context={"source": "user"})
        r = await flow.async_configure(r["flow_id"], {"family": "epra", "source_type": "auto"})
        assert r["step_id"] == "model"
        r = await flow.async_configure(
            r["flow_id"], {"source_sensor": custom, "model": "epra12eav3", "attribute_mode": "auto"}
        )
        assert r["step_id"] == "attributes"
        reviewed = r["description_placeholders"]
        while r["type"] == "form":
            r = await flow.async_configure(r["flow_id"], STEP_INPUT[r["step_id"]])
        assert r["type"] == "create_entry"
        assert r["data"]["source_type"] == "auto"
        assert r["data"]["source_sensor"] == custom
        assert reviewed["missing_list"] == "—"


async def test_auto_missing_selected_source_can_still_fall_back_to_individual(hass):
    with patch("custom_components.daikin_cycle_ml.async_setup_entry", return_value=True):
        flow = hass.config_entries.flow
        r = await flow.async_init(DOMAIN, context={"source": "user"})
        r = await flow.async_configure(r["flow_id"], {"family": "epra", "source_type": "auto"})
        r = await flow.async_configure(
            r["flow_id"],
            {
                "source_sensor": SOURCE_SENSOR_ENTITY,
                "model": "epra12eav3",
                "attribute_mode": "auto",
            },
        )
        assert r["step_id"] == "attributes"
        while r["type"] == "form":
            r = await flow.async_configure(r["flow_id"], STEP_INPUT[r["step_id"]])
        assert r["type"] == "create_entry"
        assert r["data"]["source_type"] == "individual"
