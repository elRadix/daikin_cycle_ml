"""Tweakers report: "heat loss needs a flow measurement" with a flow sensor present.

An ESPAltherma v2 install (separate entities, sensor.espaltherma_flow_sensor_lmin
at 7.1 l/min) got the no_flow_heat_loss repair right after the update. The
fit only reads finished days, and right after the update those are all
rebuilt from history: their heat comes from the COP samples, which need a
valid COP, so they had a room temperature but no heat. "No measured day"
was read as "no flow".

Replayed on a real v2 entity set (139 entities of an EPRA12 install): the
live path reads the flow and measures space heat; days rebuilt from history
never prove a missing flow; the repair waits while the source gives a flow
or today's live day has measured heat.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.const import ATTR_FLOW_SENSOR, DOMAIN
from custom_components.daikin_cycle_ml.engine import building_day as bd
from custom_components.daikin_cycle_ml.engine import heat_loss as hl
from custom_components.daikin_cycle_ml.engine.attribute_compat import build_compat_view
from custom_components.daikin_cycle_ml.engine.espaltherma_v2.resolver import resolve_attrs
from custom_components.daikin_cycle_ml.repairs import ISSUE_NO_FLOW_HEAT_LOSS, _check_no_flow_heat_loss
from tests.test_495_home_profile import _house
from tests.test_v2_epra12_full_coverage import EPRA12EAV3_ENTITIES

# the entity IDs of a real ESPAltherma v2 install (EPRA12, 2026-11-29)
V2_ENTITIES = [
    "sensor.espaltherma_2nd_domestic_hot_water_temperature",
    "binary_sensor.espaltherma_3way_valveondhwoffspace",
    "binary_sensor.espaltherma_4_way_valve",
    "binary_sensor.espaltherma_add_ext_rt_input_heat",
    "binary_sensor.espaltherma_benefit_kwh_rate_power_supply",
    "binary_sensor.espaltherma_boiler_dhw_demand",
    "binary_sensor.espaltherma_boiler_operation_demand",
    "binary_sensor.espaltherma_bsh",
    "binary_sensor.espaltherma_buh_step1",
    "binary_sensor.espaltherma_buh_step2",
    "binary_sensor.espaltherma_bypass_valve_output",
    "binary_sensor.espaltherma_circulation_pump_operation",
    "binary_sensor.espaltherma_comp_inv_current_drop",
    "sensor.espaltherma_comp_inv_current_protection_retry_qty",
    "sensor.espaltherma_compressor_outlet_temperature",
    "binary_sensor.espaltherma_defrost_operation",
    "binary_sensor.espaltherma_demand_signal",
    "sensor.espaltherma_dhw_setpoint",
    "sensor.espaltherma_dhw_tank_temp_r5t",
    "sensor.espaltherma_discharge_pipe_tempr2t",
    "sensor.espaltherma_discharge_temp_protection_retry_qty",
    "sensor.espaltherma_error_detailed_code",
    "sensor.espaltherma_expansion_valve_1_pls",
    "sensor.espaltherma_expansion_valve_2_pls",
    "sensor.espaltherma_expansion_valve_4_pls",
    "sensor.espaltherma_fan_1_step",
    "sensor.espaltherma_fan_2_step",
    "sensor.espaltherma_fan1_fin_temp",
    "sensor.espaltherma_fan2_fin_temp",
    "update.espaltherma_firmware",
    "sensor.espaltherma_flow_sensor_lmin",
    "sensor.espaltherma_freemem",
    "binary_sensor.espaltherma_freeze_protection",
    "binary_sensor.espaltherma_freeze_protection_for_water_piping",
    "sensor.espaltherma_heat_exchanger_midtempr5t",
    "sensor.espaltherma_high_pressure",
    "sensor.espaltherma_high_pressuret",
    "binary_sensor.espaltherma_hot_gas_bypass_valve_y3s",
    "number.espaltherma_hot_water_target",
    "sensor.espaltherma_iu_error_code",
    "sensor.espaltherma_iu_error_type",
    "sensor.espaltherma_iu_operation_mode",
    "sensor.espaltherma_iu_pressure",
    "binary_sensor.espaltherma_iu_thermostat_onoff",
    "sensor.espaltherma_indoor_ambient_temp_r1t",
    "sensor.espaltherma_injection_tube_temperature",
    "sensor.espaltherma_inlet_water_tempr4t",
    "sensor.espaltherma_inv_fin_temp",
    "sensor.espaltherma_inv_frequency_rps",
    "sensor.espaltherma_inv_primary_current_a",
    "sensor.espaltherma_inv_secondary_current_a",
    "sensor.espaltherma_ip",
    "sensor.espaltherma_leaving_water_temp_after_buh_r2t",
    "sensor.espaltherma_leaving_water_temp_before_buh_r1t",
    "sensor.espaltherma_liquid_pipe_temp",
    "sensor.espaltherma_liquid_pipe_tempr6t",
    "binary_sensor.espaltherma_low_noise_control",
    "sensor.espaltherma_low_pressure",
    "sensor.espaltherma_low_pressuret",
    "binary_sensor.espaltherma_lp_bypass_valve_y2s",
    "sensor.espaltherma_lw_setpoint_main",
    "sensor.espaltherma_m5batv",
    "sensor.espaltherma_m5vin",
    "binary_sensor.espaltherma_main_rt_cooling",
    "binary_sensor.espaltherma_main_rt_heating",
    "binary_sensor.espaltherma_ou_crank_case_heater",
    "binary_sensor.espaltherma_ou_discharge_temp_drop",
    "sensor.espaltherma_ou_error_code",
    "sensor.espaltherma_ou_error_type",
    "sensor.espaltherma_ou_expansion_valve_3_pls",
    "sensor.espaltherma_ou_heat_exch_tempr4t",
    "binary_sensor.espaltherma_ou_thermostat_onoff",
    "binary_sensor.espaltherma_oil_return_operation",
    "sensor.espaltherma_operation_mode",
    "sensor.espaltherma_outdoor_heat_exchanger_temp",
    "number.espaltherma_power_limit",
    "switch.espaltherma_power_limit",
    "binary_sensor.espaltherma_powerful_dhw_operation_onoff",
    "binary_sensor.espaltherma_pump_feedback_bit5",
    "binary_sensor.espaltherma_pump_feedback_bit6",
    "binary_sensor.espaltherma_pump_feedback_bit7",
    "sensor.espaltherma_pump_pwm_fdbk_0stby_1on_2warning_3elec_err_4blocked",
    "binary_sensor.espaltherma_pwr_consumption_limit_1",
    "binary_sensor.espaltherma_pwr_consumption_limit_2",
    "binary_sensor.espaltherma_pwr_consumption_limit_3",
    "binary_sensor.espaltherma_pwr_consumption_limit_4",
    "sensor.espaltherma_r1toutdoor_air_temp",
    "sensor.espaltherma_refrig_temp_liquid_side_r3t",
    "sensor.espaltherma_refrigerant_pressure_sensor",
    "sensor.espaltherma_rt_setpoint",
    "binary_sensor.espaltherma_silent_mode",
    "binary_sensor.espaltherma_space_heating_operation_onoff",
    "sensor.espaltherma_stats_backup_heater_today_min",
    "sensor.espaltherma_stats_compressor_run_today_min",
    "sensor.espaltherma_stats_compressor_starts_last_hour",
    "sensor.espaltherma_stats_compressor_starts_today",
    "sensor.espaltherma_stats_cop_estimated",
    "sensor.espaltherma_stats_cop_today_heating",
    "sensor.espaltherma_stats_cop_today_hot_water",
    "sensor.espaltherma_stats_defrosts_today",
    "sensor.espaltherma_stats_electrical_input_estimated_kw",
    "sensor.espaltherma_stats_electricity_today_cooling_kwh",
    "sensor.espaltherma_stats_electricity_today_heating_kwh",
    "sensor.espaltherma_stats_electricity_today_hot_water_kwh",
    "sensor.espaltherma_stats_heat_output_kw",
    "sensor.espaltherma_stats_heat_today_cooling_kwh",
    "sensor.espaltherma_stats_heat_today_heating_kwh",
    "sensor.espaltherma_stats_heat_today_hot_water_kwh",
    "sensor.espaltherma_stats_last_pause_min",
    "sensor.espaltherma_stats_last_run_min",
    "sensor.espaltherma_suction_pipe_tempr3t",
    "sensor.espaltherma_suction_temp",
    "binary_sensor.espaltherma_system_off_onsystem_off",
    "sensor.espaltherma_target_cond_temp",
    "sensor.espaltherma_target_delta_t_cooling",
    "sensor.espaltherma_target_delta_t_heating",
    "sensor.espaltherma_target_discharge_temp",
    "sensor.espaltherma_target_evap_temp",
    "sensor.espaltherma_target_port_temperature",
    "binary_sensor.espaltherma_thermal_protector_q1l_buh",
    "binary_sensor.espaltherma_thermal_protector_bsh",
    "sensor.espaltherma_unit_meter_compressor_hours_hot_water_h",
    "sensor.espaltherma_unit_meter_compressor_hours_space_cooling_h",
    "sensor.espaltherma_unit_meter_compressor_hours_space_heating_h",
    "sensor.espaltherma_unit_meter_compressor_starts",
    "sensor.espaltherma_unit_meter_electricity_used_kwh",
    "sensor.espaltherma_unit_meter_heat_produced_kwh",
    "sensor.espaltherma_unit_meter_heat_produced_cooling_kwh",
    "sensor.espaltherma_unit_meter_heat_produced_hot_water_kwh",
    "sensor.espaltherma_unit_meter_heat_produced_space_heating_kwh",
    "sensor.espaltherma_unit_meter_pump_hours_h",
    "sensor.espaltherma_unit_model",
    "sensor.espaltherma_uptime",
    "binary_sensor.espaltherma_water_flow_switch",
    "sensor.espaltherma_water_pressure",
    "binary_sensor.espaltherma_water_pump_operation",
    "sensor.espaltherma_water_pump_signal_0max100stop",
    "sensor.espaltherma_wifirssi",
]


def _v2_attrs(hass, flow: str = "7.1") -> dict:
    """The integration's own v2 resolution of that install, heating, with the
    reported flow. Values from the EPRA12 fixture where it has the entity."""
    for eid in V2_ENTITIES:
        hass.states.async_set(eid, EPRA12EAV3_ENTITIES.get(eid, "0"))
    hass.states.async_set("sensor.espaltherma_flow_sensor_lmin", flow)
    res = resolve_attrs(hass)
    assert res.missing_required == []
    return res.attrs


def _rebuilt_without_heat() -> list:
    """Days rebuilt from history: a room temperature, no heat (no COP samples)."""
    return [(a, {**d, "heat_sh_s": 0, "heat_sh_signed_kwh": None, "building_reconstructed": True})
            for a, d in _house(260.0, 220.0, 0.0)]


async def test_v2_install_measures_space_heat(hass):
    view = build_compat_view(_v2_attrs(hass))
    assert view[ATTR_FLOW_SENSOR] == pytest.approx(7.1)
    assert bd.space_heat_kw(view) == pytest.approx(2.477, abs=0.01)
    acc = bd.new_acc()
    bd.tick(acc, view, dt_s=30.0, indoor=21.0, indoor_src="sensor", sun_elevation=None)
    assert acc["heat_sh_s"] == 30.0


def test_rebuilt_days_never_say_no_flow():
    assert hl.fit(_rebuilt_without_heat())["reason"] == "too_few_days"
    # one live day without any heat measured among them: now it is named
    days = _rebuilt_without_heat()
    days[0] = (days[0][0], {**days[0][1], "building_reconstructed": False})
    assert hl.fit(days)["reason"] == "no_flow_measurement"


async def test_repair_waits_while_the_source_gives_a_flow(hass):
    MockConfigEntry(domain=DOMAIN, entry_id="e1").add_to_hass(hass)
    reg = ir.async_get(hass)
    iid = f"{ISSUE_NO_FLOW_HEAT_LOSS}_e1"
    coord = SimpleNamespace(_heat_loss={"reason": "no_flow_measurement"},
                            data=SimpleNamespace(attrs=_v2_attrs(hass)), _building_acc=bd.new_acc())
    _check_no_flow_heat_loss(hass, "e1", coord)
    assert reg.async_get_issue(DOMAIN, iid) is None            # 7.1 l/min now: no repair
    # pump stopped now, but today's live day already measured space heat
    coord.data = SimpleNamespace(attrs=_v2_attrs(hass, "0"))
    coord._building_acc = {**bd.new_acc(), "heat_sh_s": 600.0}
    _check_no_flow_heat_loss(hass, "e1", coord)
    assert reg.async_get_issue(DOMAIN, iid) is None
    # no flow now and nothing measured today: the repair is real
    coord._building_acc = bd.new_acc()
    _check_no_flow_heat_loss(hass, "e1", coord)
    assert reg.async_get_issue(DOMAIN, iid) is not None
