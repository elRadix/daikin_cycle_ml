"""#670: select and use the exact Altherma 3 M EBLA14D3W1 model."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.config_flow import entry_title
from custom_components.daikin_cycle_ml.const import (
    DOMAIN,
    MODEL_EDLA14D3V3,
    REQUIRED_ATTRIBUTES,
    SOURCE_SENSOR_ENTITY,
    models_in_family,
    resolve_model_key,
)
from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
from custom_components.daikin_cycle_ml.engine.model_catalog import resolve_model_text
from custom_components.daikin_cycle_ml.engine.model_datasheets import get_datasheet, load_bundled
from custom_components.daikin_cycle_ml.engine.model_profiles import MODEL_PROFILES

MODEL = "ebla14d3w1"


@pytest.mark.parametrize(("code", "kind"), [
    ("EBLA14D3W1", "exact"),
    ("Daikin Altherma 3 M ebla14da3w1", "alias"),
])
def test_exact_variant_and_official_catalogue_alias(code, kind):
    match = resolve_model_text(code)
    assert (match.kind, match.key, match.candidates) == (kind, MODEL, [MODEL])
    assert resolve_model_key("ebla14da3w1") == MODEL
    assert MODEL in models_in_family("ebla")
    assert MODEL in MODEL_PROFILES
    assert resolve_model_text("EDLA14D3V3").key == MODEL_EDLA14D3V3


@pytest.mark.parametrize("code", ["EBLA14D3V3", "EBLA14DW1", "EBLA14D3"])
def test_other_ebla14_variants_are_not_treated_as_exact_w1_unit(code):
    assert resolve_model_text(code).key is None


def test_datasheet_separates_nominal_ratings_maximum_output_and_average_scop():
    bundled = load_bundled()
    spec = get_datasheet(bundled, MODEL)
    assert spec == get_datasheet(bundled, "ebla14da3w1")
    assert spec is not None and spec["verified"] is True
    assert (spec["kw"], spec["nom_cop"], spec["hc_max_a7"]) == (12.0, 4.87, 13.69)
    assert (spec["scop_w35"], spec["scop_w55"]) == (4.70, 3.42)
    assert (spec["lwt_min"], spec["lwt_max"], spec["refrigerant"]) == (15, 60, "R32")
    assert [(p["label"], p["hc"], p["cop"]) for p in spec["points"]] == [
        ("A7/W35", 12.0, 4.87),
        ("A7/W45", 12.5, 3.64),
        ("A7/W55", 11.87, 2.89),
    ]
    assert "part_load_curves" not in spec
    assert bundled[MODEL_EDLA14D3V3]["scop_w35"] == 4.62


async def test_catalogue_alias_preselects_the_exact_model_on_setup(hass):
    hass.states.async_set(SOURCE_SENSOR_ENTITY, "Online", dict.fromkeys(REQUIRED_ATTRIBUTES, 0))
    flows = hass.config_entries.flow
    result = await flows.async_init(DOMAIN, context={"source": "user"})
    result = await flows.async_configure(
        result["flow_id"], {"family": "EBLA14DA3W1", "source_type": "monolithic"},
    )
    assert result["step_id"] == "model"
    schema = result["data_schema"].schema
    key = next(k for k in schema if str(k) == "model")
    assert key.default() == MODEL
    assert [option["value"] for option in schema[key].config["options"]] == [MODEL]
    flows.async_abort(result["flow_id"])


async def test_reconfigure_from_edla_preserves_source_and_uses_ebla_reference(hass):
    attrs = dict.fromkeys(REQUIRED_ATTRIBUTES, 0)
    attrs["R1T-Outdoor air temp."] = attrs.pop("Outdoor air temp.(R1T)")
    hass.states.async_set(SOURCE_SENSOR_ENTITY, "Online", attrs)
    attribute_map = {"Outdoor air temp.(R1T)": "R1T-Outdoor air temp."}
    opts = {"power_sensor_entity": "sensor.pump_power", "good_dt_threshold_k": 5}
    data = {"source_sensor": SOURCE_SENSOR_ENTITY, "model": MODEL_EDLA14D3V3, "attribute_map": attribute_map}
    entry = MockConfigEntry(domain=DOMAIN, data=data, options=opts, title=entry_title(data))
    entry.add_to_hass(hass)
    flows = hass.config_entries.flow
    with patch("custom_components.daikin_cycle_ml._async_setup_database", new=AsyncMock()):
        result = await flows.async_init(DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id})
        result = await flows.async_configure(result["flow_id"], {"next_step_id": "reconfigure_basic"})
        schema = result["data_schema"].schema
        selector = next(v for k, v in schema.items() if str(k) == "model")
        assert any(o["value"] == MODEL and "EBLA14D3W1" in o["label"] for o in selector.config["options"])
        result = await flows.async_configure(result["flow_id"], {"source_sensor": SOURCE_SENSOR_ENTITY, "model": MODEL})
        await hass.async_block_till_done()
    assert result["type"] == "abort" and result["reason"] == "reconfigure_successful"
    assert entry.data == {**data, "model": MODEL}
    assert entry.options == opts
    assert "Altherma 3 M - EBLA14D3W1" in entry.title

    coordinator = DaikinCycleMLCoordinator(hass, entry)
    await coordinator._refresh_datasheet_state(now=1.0, lwt_now=35.0, t_out=7.0, cop_meas=4.87)
    cached = coordinator._datasheet_cache
    assert cached["datasheet"]["model"] == MODEL
    assert cached["datasheet"]["hmax_anchor"] == 13.69
    assert cached["cop_normalized_a7w35"] == pytest.approx(4.87)
    assert cached["cop_vs_datasheet_pct"] == pytest.approx(0.0)

    await coordinator._refresh_datasheet_state(now=2.0, lwt_now=55.0, t_out=7.0, cop_meas=2.89)
    assert coordinator._datasheet_cache["cop_vs_datasheet_pct"] == pytest.approx(0.0)
