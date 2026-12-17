"""Pinned official blueprint inputs. Inventory only, with no executable YAML.

These selectors are compared with the checked-in installed versions by
test_1086_nc3_inventory. Any edit requires explicit review and a new digest.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from hashlib import sha256
from typing import Any

from .native_trim_preferences import InputSpec, _entity, _valid


_ARTIFACTS: dict[str, tuple[str, str, str, tuple[InputSpec, ...]]] = {
    "c772e63130f4c3b80902811364f5d763f4d3fd90d680077fd09d4ea70bfacb62": (
        "automation", "cheap_hours_preheat", "1.0.5", (
            InputSpec("dcm_sensor", "entity", "", domains=("sensor",)),
            InputSpec("run_mode", "select", "advise", choices=("act", "advise", "ask")),
            InputSpec("method", "select", "auto", choices=("auto", "offset", "room", "notify")),
            InputSpec("control_entity", "entity", "", domains=("number", "climate")),
            InputSpec("offset_up_k", "number", 2, grid=(1, 5, 1), unit="K"),
            InputSpec("offset_down_k", "number", 2, grid=(0, 5, 1), unit="K"),
            InputSpec("room_up_k", "number", 1, grid=(0.5, 2, 0.5), unit="°C"),
            InputSpec("room_down_k", "number", 0.5, grid=(0, 2, 0.5), unit="°C"),
            InputSpec("min_write_budget", "number", 10, grid=(0, 100, 1), unit=None),
            InputSpec("max_room_c", "number", 22.5, grid=(18, 26, 0.5), unit="°C"),
            InputSpec("min_room_c", "number", 19.5, grid=(15, 23, 0.5), unit="°C"),
            InputSpec("min_on_min", "number", 30, grid=(0, 120, 5), unit="min"),
            InputSpec("min_off_min", "number", 30, grid=(0, 240, 5), unit="min"),
            InputSpec("peak_sensor", "entity", "", domains=("sensor",)),
            InputSpec("peak_limit_kw", "number", 0, grid=(0, 20, 0.1), unit="kW"),
            InputSpec("notify_changes", "boolean", False),
        ),
    ),
    "6874f903fed2a0e5723b66a702faa83f5a7763d46f0ae16ff68c6cb3e11ff8a3": (
        "automation", "damped_lwt_comfort_trim", "1.9.3", (
            InputSpec("dcm_sensor", "entity", "", domains=("sensor",)),
            InputSpec("run_mode", "select", "act", choices=("act", "advise", "ask")),
            InputSpec("room_sensor", "entity", "", domains=("sensor",)),
            InputSpec("target_temp", "number", 21, grid=(15, 26, 0.5), unit="°C"),
            InputSpec("follow_room_setpoint", "boolean", True),
            InputSpec("target_entity", "entity", "", domains=("input_number", "climate")),
            InputSpec("deadband", "number", 0.3, grid=(0.1, 1.5, 0.1), unit="K"),
            InputSpec("backend", "select", "auto", choices=("auto", "p1p2", "onecta", "espaltherma_v2")),
            InputSpec("offset_entity", "entity", "", domains=("climate", "number")),
            InputSpec("write_budget_entity", "entity", "", domains=("number", "sensor")),
            InputSpec("min_write_budget", "number", 20, grid=(5, 90, 5), unit=None),
            InputSpec("house_settings", "boolean", True),
            InputSpec("min_offset", "number", -3, grid=(-10, 0, 1), unit="K"),
            InputSpec("max_offset", "number", 3, grid=(0, 10, 1), unit="K"),
            InputSpec("cooldown_hours", "number", 3, grid=(0.5, 12, 0.5), unit="h"),
            InputSpec("min_lwt", "number", 25, grid=(15, 45, 1), unit="°C"),
            InputSpec("max_lwt", "number", 50, grid=(25, 65, 1), unit="°C"),
            InputSpec("follow_advice", "boolean", True),
            InputSpec("pause_while_learning", "boolean", False),
            InputSpec("last_step_helper", "entity", "", domains=("input_datetime",)),
            InputSpec("esp_target_entity", "entity", "", domains=("number",)),
            InputSpec("esp_working_memory", "boolean", False),
            InputSpec("curve_low_amb", "number", -10, grid=(-25, 5, 1), unit="°C"),
            InputSpec("curve_high_amb", "number", 15, grid=(5, 25, 1), unit="°C"),
            InputSpec("curve_low_lwt", "number", 35, grid=(20, 65, 1), unit="°C"),
            InputSpec("curve_high_lwt", "number", 25, grid=(15, 50, 1), unit="°C"),
            InputSpec("notify_steps", "boolean", True),
            InputSpec("notify_problems", "boolean", True),
        ),
    ),
    "3d4472d16b9a74341499d97d4e628fa53edd232b4b3cb93460d296739ee52592": (
        "automation", "learning_phase_guard", "1.3.3", (
            InputSpec("dcm_sensor", "entity", "", domains=("sensor",)),
            InputSpec("run_mode", "select", "act", choices=("act", "advise", "ask")),
            InputSpec("automations", "multiple", "", domains=("automation",)),
            InputSpec("paused_helper", "entity", "", domains=("input_boolean",)),
            InputSpec("notify_changes", "boolean", True),
        ),
    ),
    "1dea22401ac7a8571c54403804eef19d88182f997459bf4f1a7a06d91b2c18ed": (
        "automation", "mild_weather_turnover_guard", "1.7.4", (
            InputSpec("dcm_sensor", "entity", "", domains=("sensor",)),
            InputSpec("run_mode", "select", "act", choices=("act", "advise", "ask")),
            InputSpec("room_sensor", "entity", "", domains=("sensor",)),
            InputSpec("target_temp", "number", 21, grid=(15, 26, 0.5), unit="°C"),
            InputSpec("house_settings", "boolean", True),
            InputSpec("hysteresis", "number", 0.4, grid=(0.1, 2, 0.1), unit="K"),
            InputSpec("turnover_fallback", "number", 6, grid=(-5, 15, 0.5), unit="°C"),
            InputSpec("min_hold_minutes", "number", 45, grid=(10, 240, 5), unit="min"),
            InputSpec("forecast_hold", "boolean", False),
            InputSpec("method", "select", "auto", choices=("auto", "notify", "quiet_mode", "power_limit", "switch", "climate")),
            InputSpec("control_entity", "entity", "", domains=("select", "number", "switch", "input_boolean", "climate")),
            InputSpec("quiet_on_option", "text", "Always on"),
            InputSpec("quiet_off_option", "text", "Always off"),
            InputSpec("min_write_budget", "number", 20, grid=(5, 90, 5), unit=None),
            InputSpec("esp_working_memory", "boolean", False),
            InputSpec("power_normal", "number", 10, grid=(0, 40, 0.5), unit=None),
            InputSpec("power_cutoff", "number", 0.5, grid=(0, 40, 0.5), unit=None),
            InputSpec("notify_changes", "boolean", True),
        ),
    ),
    "24af24a24d8a844c44c1b7e18c62131c27ce2886e5af01f429f48aa4d80d14a5": (
        "automation", "room_temp_climate_start_stop", "1.5.5", (
            InputSpec("dcm_sensor", "entity", "", domains=("sensor",)),
            InputSpec("run_mode", "select", "act", choices=("act", "advise", "ask")),
            InputSpec("room_sensor", "entity", "", domains=("sensor",)),
            InputSpec("setpoint", "number", 21, grid=(15, 26, 0.5), unit="°C"),
            InputSpec("setpoint_entity", "entity", "", domains=("input_number", "climate")),
            InputSpec("setpoint_unit", "select", "auto", choices=("auto", "celsius", "fahrenheit")),
            InputSpec("hysteresis", "number", 0.3, grid=(0.1, 2, 0.1), unit="K"),
            InputSpec("house_settings", "boolean", True),
            InputSpec("control_mode", "select", "climate", choices=("climate", "switch")),
            InputSpec("climate_entity", "entity", "", domains=("climate",)),
            InputSpec("switch_entity", "entity", "", domains=("switch", "input_boolean")),
            InputSpec("min_on_minutes", "number", 60, grid=(10, 360, 5), unit="min"),
            InputSpec("min_off_minutes", "number", 45, grid=(10, 360, 5), unit="min"),
            InputSpec("only_above_turnover", "boolean", True),
            InputSpec("turnover_fallback", "number", 6, grid=(-5, 15, 0.5), unit="°C"),
            InputSpec("frost_guard", "number", 2, grid=(-10, 10, 0.5), unit="°C"),
            InputSpec("notify_changes", "boolean", True),
        ),
    ),
    "e2b7d8dbcf4a3164f0c1d4147721638ad4d6647476b7e7221dbebc0c708f3935": (
        "automation", "smart_hot_water", "1.1.5", (
            InputSpec("dcm_sensor", "entity", "", domains=("sensor",)),
            InputSpec("strategy", "select", "move", choices=("move", "extra")),
            InputSpec("run_mode", "select", "advise", choices=("act", "advise", "ask")),
            InputSpec("method", "select", "auto", choices=("auto", "switch", "target", "performance", "notify")),
            InputSpec("control_entity", "entity", "", domains=("switch", "number", "water_heater")),
            InputSpec("boost_k", "number", 5, grid=(2, 10, 1), unit="K"),
            InputSpec("temp_entity", "entity", "", domains=("number", "water_heater")),
            InputSpec("min_write_budget", "number", 10, grid=(0, 100, 1), unit=None),
            InputSpec("peak_sensor", "entity", "", domains=("sensor",)),
            InputSpec("peak_limit_kw", "number", 0, grid=(0, 20, 0.1), unit="kW"),
            InputSpec("notify_changes", "boolean", True),
        ),
    ),
    "dc19be542372752af6a0e54e7f75b5ed1a3e63a766bcca4e6c72b7ee5d72686a": (
        "automation", "solar_boost", "1.0.4", (
            InputSpec("dcm_sensor", "entity", "", domains=("sensor",)),
            InputSpec("run_mode", "select", "advise", choices=("act", "advise", "ask")),
            InputSpec("method", "select", "auto", choices=("auto", "switch", "target", "performance", "offset", "room", "notify")),
            InputSpec("control_entity", "entity", "", domains=("switch", "number", "water_heater", "climate")),
            InputSpec("dhw_up_k", "number", 5, grid=(2, 10, 1), unit="K"),
            InputSpec("offset_up_k", "number", 2, grid=(1, 5, 1), unit="K"),
            InputSpec("room_up_k", "number", 1, grid=(0.5, 2, 0.5), unit="°C"),
            InputSpec("min_write_budget", "number", 10, grid=(0, 100, 1), unit=None),
            InputSpec("max_room_c", "number", 22.5, grid=(18, 26, 0.5), unit="°C"),
            InputSpec("min_on_min", "number", 30, grid=(0, 120, 5), unit="min"),
            InputSpec("min_off_min", "number", 60, grid=(0, 240, 5), unit="min"),
            InputSpec("grid_power_sensor", "entity", "", domains=("sensor",)),
            InputSpec("import_tolerance_kw", "number", 0.5, grid=(0, 5, 0.1), unit="kW"),
            InputSpec("stop_after_min", "number", 10, grid=(2, 60, 1), unit="min"),
            InputSpec("peak_sensor", "entity", "", domains=("sensor",)),
            InputSpec("month_peak_sensor", "entity", "", domains=("sensor",)),
            InputSpec("peak_limit_kw", "number", 0, grid=(0, 20, 0.1), unit="kW"),
            InputSpec("battery_first_soc", "number", 0, grid=(0, 100, 5), unit="%"),
            InputSpec("notify_changes", "boolean", True),
        ),
    ),
    "95ea59c3a0fae21e6dd87c0b7771e215a624ce5d13de953237904f4da72659e8": (
        "script", "p1p2_curve_sync", "1.3.2", (
            InputSpec("dcm_sensor", "entity", "", domains=("sensor",)),
            InputSpec("run_mode", "select", "act", choices=("act", "advise")),
            InputSpec("low_amb", "number", -10, grid=(-20, 5, 1), unit="°C"),
            InputSpec("high_amb", "number", 15, grid=(10, 20, 1), unit="°C"),
            InputSpec("low_amb_lwt", "number", 35, grid=(25, 60, 1), unit="°C"),
            InputSpec("high_amb_lwt", "number", 25, grid=(20, 50, 1), unit="°C"),
            InputSpec("reset_offset", "boolean", True),
            InputSpec("force_unit_type", "boolean", False),
            InputSpec("last_sync_helper", "entity", "", domains=("input_datetime",)),
            InputSpec("fs_1_00", "entity", "", domains=("number",)),
            InputSpec("fs_1_01", "entity", "", domains=("number",)),
            InputSpec("fs_1_02", "entity", "", domains=("number",)),
            InputSpec("fs_1_03", "entity", "", domains=("number",)),
        ),
    ),
    "dd63d443f824578d2096381af48ca7c7254594b7d268eaa9d82e1bec9581523c": (
        "automation", "damped_lwt_comfort_trim", "1.5.3", (
            InputSpec("dcm_sensor", "entity", "", domains=("sensor",)),
            InputSpec("room_sensor", "entity", "", domains=("sensor",)),
            InputSpec("target_temp", "number", 21, grid=(15, 26, 0.5), unit="°C"),
            InputSpec("follow_room_setpoint", "boolean", True),
            InputSpec("target_entity", "entity", "", domains=("input_number", "climate")),
            InputSpec("deadband", "number", 0.3, grid=(0.1, 1.5, 0.1), unit="K"),
            InputSpec("backend", "select", "auto", choices=("auto", "p1p2", "onecta", "espaltherma_v2")),
            InputSpec("offset_entity", "entity", "", domains=("climate", "number")),
            InputSpec("write_budget_entity", "entity", "", domains=("number", "sensor")),
            InputSpec("min_write_budget", "number", 20, grid=(5, 90, 5), unit=None),
            InputSpec("house_settings", "boolean", True),
            InputSpec("min_offset", "number", -3, grid=(-10, 0, 1), unit="K"),
            InputSpec("max_offset", "number", 3, grid=(0, 10, 1), unit="K"),
            InputSpec("cooldown_hours", "number", 3, grid=(0.5, 12, 0.5), unit="h"),
            InputSpec("min_lwt", "number", 25, grid=(15, 45, 1), unit="°C"),
            InputSpec("max_lwt", "number", 50, grid=(25, 65, 1), unit="°C"),
            InputSpec("follow_advice", "boolean", True),
            InputSpec("pause_while_learning", "boolean", False),
            InputSpec("last_step_helper", "entity", "", domains=("input_datetime",)),
            InputSpec("esp_target_entity", "entity", "", domains=("number",)),
            InputSpec("esp_working_memory", "boolean", False),
            InputSpec("curve_low_amb", "number", -10, grid=(-25, 5, 1), unit="°C"),
            InputSpec("curve_high_amb", "number", 15, grid=(5, 25, 1), unit="°C"),
            InputSpec("curve_low_lwt", "number", 35, grid=(20, 65, 1), unit="°C"),
            InputSpec("curve_high_lwt", "number", 25, grid=(15, 50, 1), unit="°C"),
            InputSpec("notify_steps", "boolean", True),
            InputSpec("notify_problems", "boolean", True),
        ),
    ),
    "f288c8930c13909ecfb5a22404ac1b230433e1311672da9d8a46654392f37b3c": (
        "automation", "mild_weather_turnover_guard", "1.4.1", (
            InputSpec("dcm_sensor", "entity", "", domains=("sensor",)),
            InputSpec("room_sensor", "entity", "", domains=("sensor",)),
            InputSpec("target_temp", "number", 21, grid=(15, 26, 0.5), unit="°C"),
            InputSpec("house_settings", "boolean", True),
            InputSpec("hysteresis", "number", 0.4, grid=(0.1, 2, 0.1), unit="K"),
            InputSpec("turnover_fallback", "number", 6, grid=(-5, 15, 0.5), unit="°C"),
            InputSpec("min_hold_minutes", "number", 45, grid=(10, 240, 5), unit="min"),
            InputSpec("forecast_hold", "boolean", False),
            InputSpec("method", "select", "auto", choices=("auto", "notify", "quiet_mode", "power_limit", "switch", "climate")),
            InputSpec("control_entity", "entity", "", domains=("select", "number", "switch", "input_boolean", "climate")),
            InputSpec("quiet_on_option", "text", "Always on"),
            InputSpec("quiet_off_option", "text", "Always off"),
            InputSpec("min_write_budget", "number", 20, grid=(5, 90, 5), unit=None),
            InputSpec("esp_working_memory", "boolean", False),
            InputSpec("power_normal", "number", 10, grid=(0, 40, 0.5), unit=None),
            InputSpec("power_cutoff", "number", 0.5, grid=(0, 40, 0.5), unit=None),
            InputSpec("notify_changes", "boolean", True),
        ),
    ),
    "11dcffdce5780b9a4359f7ed3f4472df1b74bf797f2eef54b7f89e7aadbd0779": (
        "automation", "room_temp_climate_start_stop", "1.2.2", (
            InputSpec("dcm_sensor", "entity", "", domains=("sensor",)),
            InputSpec("room_sensor", "entity", "", domains=("sensor",)),
            InputSpec("setpoint", "number", 21, grid=(15, 26, 0.5), unit="°C"),
            InputSpec("setpoint_entity", "entity", "", domains=("input_number", "climate")),
            InputSpec("hysteresis", "number", 0.3, grid=(0.1, 2, 0.1), unit="K"),
            InputSpec("house_settings", "boolean", True),
            InputSpec("control_mode", "select", "climate", choices=("climate", "switch")),
            InputSpec("climate_entity", "entity", "", domains=("climate",)),
            InputSpec("switch_entity", "entity", "", domains=("switch", "input_boolean")),
            InputSpec("min_on_minutes", "number", 60, grid=(10, 360, 5), unit="min"),
            InputSpec("min_off_minutes", "number", 45, grid=(10, 360, 5), unit="min"),
            InputSpec("only_above_turnover", "boolean", True),
            InputSpec("turnover_fallback", "number", 6, grid=(-5, 15, 0.5), unit="°C"),
            InputSpec("frost_guard", "number", 2, grid=(-10, 10, 0.5), unit="°C"),
            InputSpec("notify_changes", "boolean", True),
        ),
    ),
    "b972d2ee4b0a97f0b2379a9a2af0caf45a828cc29e62ee677c386100fc6a7c89": (
        "automation", "smart_hot_water", "1.1.2", (
            InputSpec("dcm_sensor", "entity", "", domains=("sensor",)),
            InputSpec("strategy", "select", "move", choices=("move", "extra")),
            InputSpec("run_mode", "select", "advise", choices=("act", "advise", "ask")),
            InputSpec("method", "select", "auto", choices=("auto", "switch", "target", "performance", "notify")),
            InputSpec("control_entity", "entity", "", domains=("switch", "number", "water_heater")),
            InputSpec("boost_k", "number", 5, grid=(2, 10, 1), unit="K"),
            InputSpec("temp_entity", "entity", "", domains=("number", "water_heater")),
            InputSpec("min_write_budget", "number", 10, grid=(0, 100, 1), unit=None),
            InputSpec("peak_sensor", "entity", "", domains=("sensor",)),
            InputSpec("peak_limit_kw", "number", 0, grid=(0, 20, 0.1), unit="kW"),
            InputSpec("notify_changes", "boolean", True),
        ),
    ),
    "c532d68ed8cd30f88d57e97895fc5d529a3070a6f152e974b4be0f10751ae37d": (
        "automation", "smart_hot_water", "1.1.4", (
            InputSpec("dcm_sensor", "entity", "", domains=("sensor",)),
            InputSpec("strategy", "select", "move", choices=("move", "extra")),
            InputSpec("run_mode", "select", "advise", choices=("act", "advise", "ask")),
            InputSpec("method", "select", "auto", choices=("auto", "switch", "target", "performance", "notify")),
            InputSpec("control_entity", "entity", "", domains=("switch", "number", "water_heater")),
            InputSpec("boost_k", "number", 5, grid=(2, 10, 1), unit="K"),
            InputSpec("temp_entity", "entity", "", domains=("number", "water_heater")),
            InputSpec("min_write_budget", "number", 10, grid=(0, 100, 1), unit=None),
            InputSpec("peak_sensor", "entity", "", domains=("sensor",)),
            InputSpec("peak_limit_kw", "number", 0, grid=(0, 20, 0.1), unit="kW"),
            InputSpec("notify_changes", "boolean", True),
        ),
    ),
}


@dataclass(frozen=True, slots=True)
class FeatureCopy:
    entry: str
    instance: str
    feature: str
    version: str
    digest: str
    enabled: bool
    explicit: frozenset[str]
    inputs: tuple[tuple[str, Any], ...] = field(repr=False)
    references: tuple[tuple[str, str], ...] = field(repr=False)
    effective: str = field(default="off", init=False)
    zone: str | None = None

    def associate(self, entry: str, zone: str, references: frozenset[tuple[str, str]]) -> FeatureCopy | None:
        """Attach independently selected local references for advisory comparisons only."""
        if (self.zone is not None or entry != self.entry or type(zone) is not str or not zone.strip()
                or type(references) is not frozenset or frozenset(self.references) != references):
            return None
        return replace(self, zone=zone)


def inventory(entry: str, instance: str, path: str, artifact: bytes,
              enabled: bool, inputs: dict[str, Any]) -> FeatureCopy | None:
    """Preserve exact installed preferences. References still require independent association."""
    if (type(artifact) is not bytes or type(inputs) is not dict or type(enabled) is not bool
            or type(entry) is not str or not entry.strip()):
        return None
    return validated(entry, instance, path, sha256(artifact).hexdigest(), enabled, inputs)


def validated(entry: str, instance: str, path: str, digest: str,
              enabled: bool, inputs: dict[str, Any]) -> FeatureCopy | None:
    """Apply the same selector validation to native advice. No authority is created."""
    item = _ARTIFACTS.get(digest)
    if item is None:
        return None
    domain, feature, version, fields = item
    if (path != f"daikin_cycle_ml/{feature}.yaml" or not _entity(instance, (domain,))
            or inputs.keys() - {f.name for f in fields}):
        return None
    values: dict[str, Any] = {}
    refs: list[tuple[str, str]] = []
    for spec in fields:
        name = spec.name
        value = inputs.get(name, spec.default)
        if spec.group == "multiple":
            members = inputs.get(name, [])
            if (type(members) is not list or any(not _entity(e, spec.domains) or e == instance for e in members)
                    or len(set(members)) != len(members)):
                return None
            value = tuple(members)
            refs.extend((name, e) for e in members)
        elif spec.group == "text":
            if type(value) is not str or not value.strip() or len(value) > 255 or "{" in value:
                return None
        elif not _valid(spec, value):
            return None
        elif spec.domains and value:
            refs.append((name, value))
        values[name] = value
    for low, high in (("min_lwt", "max_lwt"), ("min_room_c", "max_room_c"),
                      ("curve_low_amb", "curve_high_amb")):
        if low in values and values[low] > values[high]:
            return None
    if ("curve_low_amb" in values and values["curve_low_amb"] == values["curve_high_amb"]):
        return None
    return FeatureCopy(entry, instance, feature, version, digest, enabled, frozenset(inputs),
                       tuple(values.items()), tuple(refs))
