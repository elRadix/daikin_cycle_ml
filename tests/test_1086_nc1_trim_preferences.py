"""NC1 input and provenance checks against both exact Comfort Trim artifacts."""

from dataclasses import FrozenInstanceError, replace
from pathlib import Path

import pytest
import yaml

from custom_components.daikin_cycle_ml.engine.native_control_admission_policy import ConfiguredMode
from custom_components.daikin_cycle_ml.engine.native_control_observation import BindingSnapshot
from custom_components.daikin_cycle_ml.engine.native_control_shapes import (
    EndpointRef,
    Fence,
    ResourceKey,
    Role,
)
from custom_components.daikin_cycle_ml.engine.native_trim_preferences import (
    TRIM_PATH,
    LimitSource,
    PreviewBlock,
    TrimBound,
    TrimPreview,
    TrimSelection,
    TrimSource,
    preview_trim,
)
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import callback
from tests import test_574_blueprints as blueprint
from tests.test_1087_nc0_legacy_trim_parity import _ARCHIVED_ROOT

ARCHIVE = (_ARCHIVED_ROOT / "automation" / TRIM_PATH).read_bytes()
CURRENT = (blueprint.BP_ROOT / "automation" / TRIM_PATH).read_bytes()
BINDING = BindingSnapshot(ResourceKey("installation", "pump", "lwt"),
                          EndpointRef("onecta", "registry", "bridge", "device", "offset", Role.LWT_OFFSET),
                          Fence("fixture", 1, 1), "b" * 64, 1)
SELECTED = TrimSelection("automation.bp", "E1", "main", blueprint.DCM, "number.hp_leaving_water_offset",
                         BINDING, frozenset())


def source(inputs=None, artifact=CURRENT):
    return TrimSource("automation.bp", True, TRIM_PATH, artifact, {} if inputs is None else inputs)


def preview(inputs, selected=SELECTED, artifact=CURRENT):
    return preview_trim((source(inputs, artifact),), selected)


@pytest.mark.parametrize(("artifact", "version", "count"), [(ARCHIVE, "1.5.3", 27), (CURRENT, "1.9.3", 28)])
def test_exact_installed_schema_and_defaults(artifact, version, count):
    # Parse metadata only. Never resolve tags or render arbitrary templates.
    header = yaml.safe_load(artifact.decode().split("\nmode:")[0])["blueprint"]
    fields = {k: v for group in header["input"].values() for k, v in group["input"].items()}
    assert f'  bp_version: "{version}"' in artifact.decode()
    result = preview({}, artifact=artifact)
    assert isinstance(result, TrimPreview) and result.version == version and result.schema_version == 1
    assert {p.spec.name for p in result.preferences} == set(fields)
    assert len(fields) == len(result.preferences) == count
    for preference in result.preferences:
        spec = preference.spec
        raw = fields[spec.name]
        assert spec.group and not preference.explicit
        assert type(preference.value) is type(raw["default"])
        assert preference.value == raw["default"] == spec.default
        selector = raw["selector"]
        if "number" in selector:
            number = selector["number"]
            assert spec.grid == (number["min"], number["max"], number["step"])
            assert spec.unit == number.get("unit_of_measurement")
        elif "entity" in selector:
            domain = selector["entity"]["filter"]["domain"]
            assert spec.domains == ((domain,) if isinstance(domain, str) else tuple(domain))
        elif "select" in selector:
            assert spec.choices == tuple(option["value"] for option in selector["select"]["options"])
        else:
            assert "boolean" in selector and type(spec.default) is bool
    assert result.requested_mode is (None if version == "1.5.3" else ConfiguredMode.ACT)
    assert result.effective_mode is ConfiguredMode.OFF


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("mode", ["act", "advise", "ask"])
def test_shadow_replay_retains_explicit_fields_without_permission(enabled, mode):
    inputs = {"run_mode": mode, "house_settings": False, "min_offset": 0, "max_offset": 0,
              "target_temp": 21, "target_entity": "climate.living", "room_sensor": "sensor.room",
              "cooldown_hours": 0.5, "notify_steps": False, "follow_room_setpoint": False,
              "write_budget_entity": "sensor.budget", "last_step_helper": "input_datetime.last"}
    keys = ("target_entity", "room_sensor", "write_budget_entity", "last_step_helper")
    selected = replace(SELECTED, verified_references=frozenset((k, inputs[k]) for k in keys))
    item = replace(source(inputs), enabled=enabled)
    result = preview_trim((item,), selected)
    assert result == preview_trim((item,), selected)
    assert result.previously_enabled is enabled and result.requested_mode is ConfiguredMode(mode)
    assert result.effective_mode is ConfiguredMode.OFF and result.selection == selected
    assert {p.spec.name: p.value for p in result.preferences if p.explicit} == inputs
    inputs["min_offset"] = -5
    assert next(p.value for p in result.preferences if p.spec.name == "min_offset") == 0
    assert result != preview_trim((item,), selected)
    with pytest.raises(FrozenInstanceError):
        result.effective_mode = ConfiguredMode.ACT


@pytest.mark.parametrize("inputs", [
    {"custom": 1}, {"target_temp": 21.1}, {"cooldown_hours": 0}, {"deadband": float("nan")},
    {"deadband": float("inf")}, {"deadband": 0.30000000000000004}, {"max_offset": True},
    {"min_offset": -1e-45}, {"esp_working_memory": 1}, {"run_mode": "auto"},
    {"run_mode": None}, {"target_temp": "21"}, {"notify_steps": 0}, {"min_write_budget": 4},
    {"room_sensor": "sensor.a.b"}, {"room_sensor": "sensor."}, {"offset_entity": ["number.a"]},
    {"target_entity": "number.a"}, {"target_entity": "climate." + "a" * 250},
    {"last_step_helper": "sensor.clock"}, {"dcm_sensor": None}, {"follow_advice": []},
    {1: "not-an-input"}, {"backend": "mqtt"}, {"curve_high_amb": 26},
])
def test_bad_fields_never_silently_acquire_defaults(inputs):
    assert preview(inputs) is PreviewBlock.INPUT


def test_source_and_selection_fail_closed():
    item = source()
    assert preview_trim((), SELECTED) is PreviewBlock.NO_MATCH
    assert preview_trim((item, replace(item, enabled=False)), SELECTED) is PreviewBlock.CONFLICT
    for bad in (replace(item, blueprint=CURRENT + b"\n"), replace(item, path="custom/" + TRIM_PATH),
                replace(item, blueprint=b""), replace(item, blueprint=b"a" * 262145), None):
        assert preview_trim((bad,), SELECTED) is PreviewBlock.SOURCE
    assert preview({"run_mode": "act"}, artifact=ARCHIVE) is PreviewBlock.INPUT
    assert preview_trim((replace(item, enabled=1),), SELECTED) is PreviewBlock.IDENTITY
    for bad in (None, replace(SELECTED, automation_id="automation.other"), replace(SELECTED, entry_id=""),
                replace(SELECTED, zone_id=""), replace(SELECTED, dcm_sensor="number.unit")):
        assert preview_trim((item,), bad) is PreviewBlock.IDENTITY
    assert preview({}, replace(SELECTED, verified_references=None)) is PreviewBlock.DEPENDENCIES
    assert preview({"room_sensor": "sensor.a"}) is PreviewBlock.DEPENDENCIES
    assert preview({"esp_target_entity": "number.unverified"}) is PreviewBlock.DEPENDENCIES
    other = replace(SELECTED, verified_references=frozenset({("room_sensor", "sensor.b")}))
    assert preview({"room_sensor": "sensor.a"}, other) is PreviewBlock.DEPENDENCIES
    assert preview({"min_lwt": 40, "max_lwt": 35}) is PreviewBlock.LIMITS
    assert preview({"curve_low_amb": 5, "curve_high_amb": 5}) is PreviewBlock.LIMITS


def test_exact_target_and_role_no_sibling_or_backend_fallback():
    assert preview({"dcm_sensor": "sensor.other"}) is PreviewBlock.BINDING
    assert preview({"offset_entity": "number.sibling"}) is PreviewBlock.BINDING
    assert preview({"backend": "p1p2"}) is PreviewBlock.BINDING
    assert preview({}, replace(SELECTED, binding=None)) is PreviewBlock.BINDING
    for backend in ("onecta", "p1p2", "espaltherma_v2"):
        esp = backend == "espaltherma_v2"
        role = Role.LWT_ABSOLUTE if esp else Role.LWT_OFFSET
        binding = replace(BINDING, endpoint=replace(BINDING.endpoint, backend=backend, role=role))
        selected = replace(SELECTED, binding=binding, target="number.water" if esp else "climate.offset")
        inputs = {"backend": backend, "dcm_sensor": selected.dcm_sensor,
                  "esp_target_entity" if esp else "offset_entity": selected.target, "esp_working_memory": esp}
        assert preview(inputs, selected).selection == selected
        wrong = replace(binding, endpoint=replace(binding.endpoint, role=Role.DHW_TARGET))
        assert preview(inputs, replace(selected, binding=wrong)) is PreviewBlock.BINDING
        if esp:
            assert preview({**inputs, "esp_working_memory": False}, selected) is PreviewBlock.BINDING
            assert preview({"esp_working_memory": True}, selected) is PreviewBlock.BINDING


@blueprint.HASS
@pytest.mark.parametrize("archived", [True, False])
async def test_offline_installed_automation_remains_unchanged(hass, tmp_path, monkeypatch, archived):
    if archived:
        monkeypatch.setattr(blueprint, "BP_ROOT", _ARCHIVED_ROOT)
    inputs = {"dcm_sensor": blueprint.DCM, "offset_entity": SELECTED.target,
              "house_settings": False, "notify_steps": False, "min_offset": 0}
    calls = await blueprint._setup(hass, tmp_path, blueprint.TRIM, dict(inputs), blueprint._automation_attrs())
    installed = Path(hass.config.config_dir) / "blueprints" / "automation" / TRIM_PATH
    artifact = await hass.async_add_executor_job(installed.read_bytes)
    state = hass.states.get("automation.bp")
    events = []

    @callback
    def track(event):
        events.append(event.data)

    unsubscribe = hass.bus.async_listen(EVENT_CALL_SERVICE, track)
    try:
        assert state.state == "on"
        result = preview(inputs, artifact=artifact)
        assert result.effective_mode is ConfiguredMode.OFF
        assert result.version == ("1.5.3" if archived else "1.9.3")
        assert await hass.async_add_executor_job(installed.read_bytes) == artifact
        assert hass.states.get("automation.bp") is state
        assert not events and not any(calls.values())
    finally:
        unsubscribe()
        await blueprint._stop(hass)


def bound(name="max_lwt", value=43, unit="°C", origin=LimitSource.HARDWARE):
    return TrimBound("E1", "main", BINDING, name, value, unit, origin)


@pytest.mark.parametrize("adaptive", [False, True])
def test_limits_only_narrow_and_cannot_overwrite_saved_preferences(adaptive):
    inputs = {"house_settings": adaptive, "min_offset": -1, "max_offset": 0, "max_lwt": 48,
              "deadband": 0.4, "cooldown_hours": 4}
    learned = LimitSource.LEARNED
    constraints = (
        bound(), bound("max_lwt", 43, "°C", learned),
        bound("min_offset", -4, "K", learned), bound("max_offset", 5, "K"),
        bound("cooldown_hours", 2, "h"), bound("cooldown_hours", 6, "h", learned),
        bound("deadband", 0.5, "K", learned), bound("min_lwt", 28),
    )
    result = preview_trim((source(inputs),), SELECTED, bounds=constraints)
    assert result == preview_trim((source(inputs),), SELECTED, bounds=constraints[::-1])
    assert {p.spec.name: p.value for p in result.preferences if p.explicit} == inputs
    limits = {item.name: (item.value, item.source) for item in result.limits}
    assert limits == {
        "min_lwt": (28, LimitSource.HARDWARE), "max_lwt": (43, LimitSource.HARDWARE),
        "min_offset": (-1, LimitSource.CONFIGURED), "max_offset": (0, LimitSource.CONFIGURED),
        "deadband": (0.5, learned) if adaptive else (0.4, LimitSource.CONFIGURED),
        "cooldown_hours": (6, learned) if adaptive else (4, LimitSource.CONFIGURED),
    }
    assert result.effective_mode is ConfiguredMode.OFF


@pytest.mark.parametrize("constraints", [
    (bound(), bound()), (bound(),) * 13, (None,), (bound("target_temp", 20),),
    (bound(value=42.5),), (bound(unit="K"),), (bound(origin=LimitSource.CONFIGURED),),
    (replace(bound(), entry_id="other"),), (replace(bound(), zone_id="second"),),
    (replace(bound(), binding=replace(BINDING, source_revision=2)),),
    (bound("min_lwt", 44), bound("max_lwt", 43)),
])
def test_wrong_or_incompatible_limit_evidence_blocks_preview(constraints):
    assert preview_trim((source(),), SELECTED, bounds=constraints) is PreviewBlock.LIMITS


def test_native_rejects_unknown_preferences():
    from custom_components.daikin_cycle_ml.engine.native_trim_preferences import native_preview
    assert native_preview({"unknown": True}, SELECTED, "native.main_trim", "a" * 64) is PreviewBlock.INPUT
