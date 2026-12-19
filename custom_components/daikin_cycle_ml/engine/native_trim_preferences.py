"""NC1 read-only Comfort Trim preferences for independently selected HA instances.

The caller supplies the installed bytes, original use_blueprint inputs and
complete candidate set for one resource. A preview never qualifies hardware,
changes an automation or transfers an approval.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from fractions import Fraction
from hashlib import sha256

from .native_control_admission_policy import ConfiguredMode
from .native_control_observation import BindingSnapshot, binding_matches
from .native_control_shapes import Role, _bounded_scalar, _identifier

TRIM_PATH = "daikin_cycle_ml/damped_lwt_comfort_trim.yaml"
_VERSIONS = {
    "dd63d443f824578d2096381af48ca7c7254594b7d268eaa9d82e1bec9581523c": "1.5.3",
    "6874f903fed2a0e5723b66a702faa83f5a7763d46f0ae16ff68c6cb3e11ff8a3": "1.9.3",
}
type Value = bool | int | float | str


class PreviewBlock(Enum):
    NO_MATCH = "no_match"
    CONFLICT = "conflicting_instances"
    SOURCE = "unrecognized_source"
    IDENTITY = "unverified_identity"
    INPUT = "unsupported_input"
    LIMITS = "inconsistent_limits"
    BINDING = "binding_mismatch"
    DEPENDENCIES = "unverified_dependencies"


@dataclass(frozen=True, slots=True)
class InputSpec:
    """Installed selector constraints and destination within the shadow record."""

    name: str
    group: str
    default: Value
    domains: tuple[str, ...] = ()
    choices: tuple[str, ...] = ()
    grid: tuple[float, float, float] | None = None
    unit: str | None = None


# Identical shared selectors in both verified sources. The archive has no mode input.
_COMMON = (
    InputSpec("dcm_sensor", "binding", "", domains=("sensor",)),
    InputSpec("room_sensor", "room", "", domains=("sensor",)),
    InputSpec("target_temp", "room", 21, grid=(15, 26, 0.5), unit="°C"),
    InputSpec("follow_room_setpoint", "room", True),
    InputSpec("target_entity", "room", "", domains=("input_number", "climate")),
    InputSpec("deadband", "room", 0.3, grid=(0.1, 1.5, 0.1), unit="K"),
    InputSpec("backend", "binding", "auto", choices=("auto", "p1p2", "onecta", "espaltherma_v2")),
    InputSpec("offset_entity", "binding", "", domains=("climate", "number")),
    InputSpec("write_budget_entity", "safeguard", "", domains=("number", "sensor")),
    InputSpec("min_write_budget", "safeguard", 20, grid=(5, 90, 5)),
    InputSpec("house_settings", "adaptation", True),
    InputSpec("min_offset", "limits", -3, grid=(-10, 0, 1), unit="K"),
    InputSpec("max_offset", "limits", 3, grid=(0, 10, 1), unit="K"),
    InputSpec("cooldown_hours", "safeguard", 3, grid=(0.5, 12, 0.5), unit="h"),
    InputSpec("min_lwt", "limits", 25, grid=(15, 45, 1), unit="°C"),
    InputSpec("max_lwt", "limits", 50, grid=(25, 65, 1), unit="°C"),
    InputSpec("follow_advice", "adaptation", True),
    InputSpec("pause_while_learning", "safeguard", False),
    InputSpec("last_step_helper", "binding", "", domains=("input_datetime",)),
    InputSpec("esp_target_entity", "binding", "", domains=("number",)),
    InputSpec("esp_working_memory", "safeguard", False),
    InputSpec("curve_low_amb", "curve", -10, grid=(-25, 5, 1), unit="°C"),
    InputSpec("curve_high_amb", "curve", 15, grid=(5, 25, 1), unit="°C"),
    InputSpec("curve_low_lwt", "curve", 35, grid=(20, 65, 1), unit="°C"),
    InputSpec("curve_high_lwt", "curve", 25, grid=(15, 50, 1), unit="°C"),
    InputSpec("notify_steps", "notifications", True),
    InputSpec("notify_problems", "notifications", True),
)
_SCHEMAS = {
    "1.5.3": _COMMON,
    "1.9.3": (*_COMMON, InputSpec("run_mode", "mode", "act", choices=("act", "advise", "ask"))),
}


@dataclass(frozen=True, slots=True)
class TrimSource:
    """Original automation inputs, before HA templates or defaults have expanded."""

    automation_id: str
    enabled: bool
    path: str
    blueprint: bytes = field(repr=False)
    inputs: dict[str, Value] = field(repr=False)


@dataclass(frozen=True, slots=True)
class TrimSelection:
    """Independent installation/zone identity and verified role, never inferred by name."""

    automation_id: str
    entry_id: str
    zone_id: str
    dcm_sensor: str
    target: str
    binding: BindingSnapshot
    verified_references: frozenset[tuple[str, str]] | None = None


@dataclass(frozen=True, slots=True)
class TrimPreference:
    spec: InputSpec
    value: Value
    explicit: bool


class LimitSource(Enum):
    CONFIGURED = "configured"
    LEARNED = "learned"
    HARDWARE = "hardware"


@dataclass(frozen=True, slots=True)
class TrimBound:
    """One selected limit, in the same unit and on the same grid as its input."""

    entry_id: str
    zone_id: str
    binding: BindingSnapshot
    name: str
    value: int | float
    unit: str
    source: LimitSource


@dataclass(frozen=True, slots=True)
class EffectiveLimit:
    name: str
    value: int | float
    source: LimitSource


@dataclass(frozen=True, slots=True)
class TrimPreview:
    selection: TrimSelection
    version: str
    source_sha256: str
    previously_enabled: bool
    requested_mode: ConfiguredMode | None
    preferences: tuple[TrimPreference, ...] = field(repr=False)
    limits: tuple[EffectiveLimit, ...]
    schema_version: int = field(default=1, init=False)
    effective_mode: ConfiguredMode = field(default=ConfiguredMode.OFF, init=False)


def _entity(value: object, domains: tuple[str, ...]) -> bool:
    if type(value) is not str or len(value) > 255:
        return False
    domain, _, name = value.partition(".")
    return domain in domains and re.fullmatch(r"[a-z0-9]+(?:_[a-z0-9]+)*", name) is not None


def _valid(spec: InputSpec, value: Value) -> bool:
    if spec.domains:
        return type(value) is str and (value == "" or _entity(value, spec.domains))
    if spec.choices:
        return type(value) is str and value in spec.choices
    if spec.grid is None:
        return type(value) is bool
    if not _bounded_scalar(value):
        return False
    lo, hi, step = (Fraction(str(n)) for n in spec.grid)
    number = Fraction(str(value))
    return lo <= number <= hi and (number - lo) % step == 0


def _matches(selection: TrimSelection, values: dict[str, Value]) -> bool:
    if not binding_matches(selection.binding, selection.binding):
        return False
    endpoint = selection.binding.endpoint
    backend = endpoint.backend
    if (values["dcm_sensor"] not in ("", selection.dcm_sensor)
            or values["backend"] not in ("auto", backend)):
        return False
    if backend == "espaltherma_v2":
        return (
            endpoint.role is Role.LWT_ABSOLUTE and _entity(selection.target, ("number",))
            and values["esp_target_entity"] == selection.target
            and values["esp_working_memory"] is True
        )
    return (
        backend in ("p1p2", "onecta") and endpoint.role is Role.LWT_OFFSET
        and _entity(selection.target, ("climate", "number"))
        and values["offset_entity"] in ("", selection.target)
    )


_FLOORS = ("min_lwt", "min_offset", "cooldown_hours", "deadband")
_CEILINGS = ("max_lwt", "max_offset")
_LIMITS = {spec.name: spec for spec in _COMMON if spec.name in (*_FLOORS, *_CEILINGS)}


def _narrows(name: str, candidate: float, current: float) -> bool:
    return candidate > current if name in _FLOORS else candidate < current


_PROFILE = {"min_offset": "min_offset_k", "max_offset": "max_offset_k",
            "min_lwt": "min_lwt_c", "max_lwt": "max_lwt_c",
            "deadband": "deadband_k", "cooldown_hours": "cooldown_h"}


def profile_preview(values: dict[str, Value], profile: object) -> dict[str, str]:
    """Display configured → constrained values only. Never supply an execution binding."""
    configured = {key: float(values[key]) for key in _PROFILE}
    effective = dict(configured)
    if values["house_settings"]:
        for name, key in _PROFILE.items():
            value = profile.get(key) if isinstance(profile, Mapping) else None
            if value is None or not _valid(_LIMITS[name], value):
                effective.pop(name)
            elif _narrows(name, value, configured[name]):
                effective[name] = value
        if effective.get("min_lwt", configured["min_lwt"]) > effective.get("max_lwt", configured["max_lwt"]):
            effective.pop("min_lwt", None)
            effective.pop("max_lwt", None)
    return {f"preview_{key}": f"{number:g} → " + (f"{effective[key]:g}" if key in effective else "—")
            for key, number in configured.items()}


def _limits(
    selection: TrimSelection, values: dict[str, Value], bounds: tuple[TrimBound, ...],
) -> tuple[EffectiveLimit, ...] | None:
    if type(bounds) is not tuple or len(bounds) > 2 * len(_LIMITS):
        return None
    effective = {k: EffectiveLimit(k, float(values[k]), LimitSource.CONFIGURED) for k in _LIMITS}
    seen: set[tuple[str, LimitSource]] = set()
    for bound in bounds:
        if (
            type(bound) is not TrimBound or type(bound.name) is not str or bound.name not in _LIMITS
            or type(bound.entry_id) is not str or bound.entry_id != selection.entry_id
            or type(bound.zone_id) is not str or bound.zone_id != selection.zone_id
            or not binding_matches(selection.binding, bound.binding)
            or type(bound.source) is not LimitSource or bound.source is LimitSource.CONFIGURED
            or type(bound.unit) is not str or bound.unit != _LIMITS[bound.name].unit
            or not _valid(_LIMITS[bound.name], bound.value)
            or (bound.name, bound.source) in seen
        ):
            return None
        seen.add((bound.name, bound.source))
    # Resolve ties deterministically. Manual settings still respect hardware.
    for source in (LimitSource.HARDWARE, LimitSource.LEARNED):
        if source is LimitSource.LEARNED and not values["house_settings"]:
            break
        for bound in bounds:
            if bound.source is not source:
                continue
            current = effective[bound.name].value
            if _narrows(bound.name, bound.value, current):
                effective[bound.name] = EffectiveLimit(bound.name, bound.value, source)
    if effective["min_lwt"].value > effective["max_lwt"].value:
        return None
    return tuple(effective.values())


@dataclass(frozen=True, slots=True)
class TrimInventory:
    """Versioned input facts only. No device association or authorization."""

    version: str
    source_sha256: str
    requested_mode: ConfiguredMode | None
    preferences: tuple[TrimPreference, ...] = field(repr=False)


def inspect_trim(source: TrimSource) -> TrimInventory | PreviewBlock:
    """Resolve the installed schema even when no physical binding is available."""
    if (
        type(source) is not TrimSource or type(source.path) is not str or source.path != TRIM_PATH
        or type(source.blueprint) is not bytes or not 0 < len(source.blueprint) <= 256 * 1024
    ):
        return PreviewBlock.SOURCE
    digest = sha256(source.blueprint).hexdigest()
    version = _VERSIONS.get(digest)
    if version is None:
        return PreviewBlock.SOURCE
    if type(source.enabled) is not bool or not _entity(source.automation_id, ("automation",)):
        return PreviewBlock.IDENTITY
    return _inspect(version, digest, source.inputs)


def _inspect(version: str, digest: str, inputs: dict[str, Value]) -> TrimInventory | PreviewBlock:
    fields = _SCHEMAS[version]
    if (type(inputs) is not dict or len(inputs) > len(fields)
            or any(type(key) is not str for key in inputs)
            or not inputs.keys() <= {spec.name for spec in fields}):
        return PreviewBlock.INPUT
    values: dict[str, Value] = {}
    for spec in fields:
        value = inputs.get(spec.name, spec.default)
        if not _valid(spec, value):
            return PreviewBlock.INPUT
        values[spec.name] = value
    if (float(values["curve_low_amb"]) >= float(values["curve_high_amb"])
            or float(values["min_lwt"]) > float(values["max_lwt"])):
        return PreviewBlock.LIMITS
    requested = ConfiguredMode(values["run_mode"]) if "run_mode" in values else None
    preferences = tuple(TrimPreference(spec, values[spec.name], spec.name in inputs) for spec in fields)
    return TrimInventory(version, digest, requested, preferences)


def preview_trim(
    instances: tuple[TrimSource, ...], selection: TrimSelection | None,
    *, bounds: tuple[TrimBound, ...] = (),
) -> TrimPreview | PreviewBlock:
    """Resolve a single known instance, retaining both explicit and default provenance."""
    if type(instances) is not tuple or not instances:
        return PreviewBlock.NO_MATCH
    if len(instances) != 1:
        return PreviewBlock.CONFLICT
    source = instances[0]
    inventory = inspect_trim(source)
    if isinstance(inventory, PreviewBlock):
        return inventory
    return _preview(inventory, selection, source.automation_id, source.enabled, bounds)


def native_preview(inputs: dict[str, Value], selection: TrimSelection, owner: str,
                   fingerprint: str) -> TrimPreview | PreviewBlock:
    """The native profile owns the preferences. No artifact or HA automation exists."""
    return _preview(_inspect("1.9.3", fingerprint, inputs), selection, owner, inputs.get("run_mode") in ("ask", "act"), ())


def _preview(inventory: TrimInventory | PreviewBlock, selection: TrimSelection | None,
             owner: str, enabled: bool, bounds: tuple[TrimBound, ...]) -> TrimPreview | PreviewBlock:
    if isinstance(inventory, PreviewBlock):
        return inventory
    if (
        type(selection) is not TrimSelection
        or type(selection.automation_id) is not str or owner != selection.automation_id
        or not _identifier(selection.entry_id, 128) or not _identifier(selection.zone_id, 128)
        or not _entity(selection.dcm_sensor, ("sensor",))
    ):
        return PreviewBlock.IDENTITY
    fields = _SCHEMAS[inventory.version]
    values = {p.spec.name: p.value for p in inventory.preferences}
    if not _matches(selection, values):
        return PreviewBlock.BINDING
    # Each non-empty helper/sensor was resolved by the caller in this entry.
    # An empty set explicitly attests no additional references. None is unknown.
    verified = selection.verified_references
    primary = "esp_target_entity" if selection.binding.endpoint.backend == "espaltherma_v2" else "offset_entity"
    references = frozenset(
        (spec.name, values[spec.name]) for spec in fields
        if spec.domains and spec.name not in ("dcm_sensor", primary)
        and values[spec.name]
    )
    if (type(verified) is not frozenset or len(verified) != len(references)
            or any(type(pair) is not tuple or len(pair) != 2 or any(type(v) is not str for v in pair)
                   for pair in verified)
            or verified != references):
        return PreviewBlock.DEPENDENCIES
    limits = _limits(selection, values, bounds)
    if limits is None:
        return PreviewBlock.LIMITS
    return TrimPreview(selection, inventory.version, inventory.source_sha256, enabled,
                       inventory.requested_mode, inventory.preferences, limits)
