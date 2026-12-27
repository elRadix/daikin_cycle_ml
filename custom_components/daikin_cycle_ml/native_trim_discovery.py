"""Read-only inventory of installed Comfort Trim instances for the admin Planner.

HA's expanded automation config cannot distinguish omitted inputs from explicit
defaults. Read original configuration through HA and require agreement with the
loaded instance. No file edits, reloads, template evaluation or service calls.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import voluptuous as vol

from homeassistant.components.automation import DATA_COMPONENT, automations_with_blueprint
from homeassistant.components.automation.config import AUTOMATION_BLUEPRINT_SCHEMA
from homeassistant.components.automation.helpers import async_get_blueprints
from homeassistant.components.blueprint.errors import BlueprintException
from homeassistant.components.blueprint.models import BlueprintInputs
from homeassistant.config import async_hass_config_yaml, config_per_platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util.yaml import dump, parse_yaml

from .engine.native_trim_preferences import (
    TRIM_PATH,
    PreviewBlock,
    TrimInventory,
    TrimSource,
    inspect_trim,
)
from .loaded_blueprint import original_inputs


@dataclass(frozen=True, slots=True)
class InstalledTrim:
    """A read-time inventory, never a migration record or verified binding."""

    unique_id: str
    source: TrimSource = field(repr=False)
    inventory: TrimInventory
    original: dict[str, Any] = field(repr=False)


def _read(directory: Path) -> bytes:
    path = directory / TRIM_PATH
    if path.resolve() != directory.resolve() / TRIM_PATH or not path.is_file():
        return b""
    with path.open("rb") as stream:
        return stream.read(256 * 1024 + 1)


def _matches_cache(artifact: bytes, loaded: dict[str, Any]) -> bool:
    # Only called with the exact bytes accepted by inspect_trim. Compare HA's
    # parsed schema including actions, defaults and metadata, not version text.
    return dump(AUTOMATION_BLUEPRINT_SCHEMA(parse_yaml(artifact.decode()))) == dump(loaded)


def _inputs(use: Mapping[str, Any]) -> dict[str, Any] | None:
    raw = use.get("input", {})
    if not isinstance(raw, Mapping) or any(not isinstance(k, str) for k in raw):
        return None
    # HA's YAML loader annotates strings with line numbers. Never coerce
    # numbers, booleans or nulls, or treat a malformed block as omitted.
    return {str(k): str(v) if isinstance(v, str) else v for k, v in raw.items()}


def _select(
    config: dict[str, Any], uid: str, sensor: str, other_sensors: frozenset[str],
) -> dict[str, Any] | PreviewBlock:
    selected = None
    sibling_helpers: set[str] = set()
    for _, row in config_per_platform(config, "automation"):
        if not isinstance(row, Mapping):
            return PreviewBlock.SOURCE
        use = row.get("use_blueprint")
        same = row.get("id") == uid
        if not isinstance(use, Mapping) or use.get("path") != TRIM_PATH:
            if same:
                return PreviewBlock.IDENTITY
            if isinstance(use, Mapping) and Path(str(use.get("path"))).name == Path(TRIM_PATH).name:
                return PreviewBlock.CONFLICT
            continue
        inputs = _inputs(use)
        if inputs is None or use.keys() - {"path", "input"}:
            return PreviewBlock.INPUT
        owner = inputs.get("dcm_sensor", "")
        if not same and isinstance(owner, str) and owner in other_sensors:
            # Both supported versions write this cooldown helper. An explicit
            # sibling sensor isolates telemetry, not a shared writable helper.
            helper = inputs.get("last_step_helper")
            if isinstance(helper, str) and helper:
                sibling_helpers.add(helper)
            continue
        if not same or selected is not None:
            return PreviewBlock.CONFLICT
        if owner not in ("", sensor) or (not owner and other_sensors):
            return PreviewBlock.IDENTITY
        if row.keys() - {"id", "alias", "description", "use_blueprint"}:
            return PreviewBlock.SOURCE
        selected = inputs
    if selected is None:
        return PreviewBlock.NO_MATCH
    helper = selected.get("last_step_helper")
    if isinstance(helper, str) and helper in sibling_helpers:
        return PreviewBlock.DEPENDENCIES
    return selected


async def async_discover_trim(
    hass: HomeAssistant, automation: str, sensor: str, other_sensors: frozenset[str],
    loaded_inputs: Mapping[str, Any],
) -> InstalledTrim | PreviewBlock:
    """Read one selected instance and reject conflicting/unloaded snapshots."""
    state = hass.states.get(automation)
    registry = er.async_get(hass)
    if state is None or state.state not in ("on", "off"):
        return PreviewBlock.IDENTITY
    uid = state.attributes.get("id")
    if (not isinstance(uid, str) or not uid
            or registry.async_get_entity_id("automation", "automation", uid) != automation
            or automation not in automations_with_blueprint(hass, TRIM_PATH)):
        return PreviewBlock.IDENTITY
    component = hass.data[DATA_COMPONENT]
    entity = component.get_entity(automation)
    try:
        config = await async_hass_config_yaml(hass)
        inputs = _select(config, uid, sensor, other_sensors)
        if isinstance(inputs, PreviewBlock):
            return inputs
        # _select already verified a unique ID, allowed fields and exact path.
        original = next(dict(row) for _, row in config_per_platform(config, "automation") if row.get("id") == uid)
        manager = async_get_blueprints(hass)
        artifact = await hass.async_add_executor_job(_read, manager.blueprint_folder)
        source = TrimSource(automation, state.state == "on", TRIM_PATH, artifact, inputs)
        inventory = inspect_trim(source)
        if isinstance(inventory, PreviewBlock):
            return inventory
        actual = _inputs({"input": loaded_inputs})
        if (actual is None or actual.keys() != inputs.keys()
                or any(type(actual[k]) is not type(v) or actual[k] != v for k, v in inputs.items())):
            return PreviewBlock.INPUT
        loaded = await manager.async_get_blueprint(TRIM_PATH)
        if not await hass.async_add_executor_job(_matches_cache, artifact, loaded.data):
            return PreviewBlock.SOURCE
        # A refreshed blueprint cache need not reflect the automation still
        # running. Compare its pre-validation expansion as well as saved inputs.
        instance = BlueprintInputs(loaded, {"use_blueprint": {"path": TRIM_PATH, "input": inputs}})
        raw = getattr(entity, "raw_config", None)
        if not isinstance(raw, Mapping):
            return PreviewBlock.SOURCE
        for name in ("id", "alias", "description"):
            if ((name in original) != (name in raw)
                    or (name in original and (not isinstance(original[name], str)
                                              or len(original[name]) > 4096 or original[name] != raw.get(name)))):
                return PreviewBlock.SOURCE
        expanded = {k: v for k, v in raw.items() if k not in ("id", "alias", "description")}
        if expanded != instance.async_substitute():
            return PreviewBlock.SOURCE
        if await hass.async_add_executor_job(_read, manager.blueprint_folder) != artifact:
            return PreviewBlock.SOURCE
    except (OSError, ValueError, HomeAssistantError, vol.Invalid, BlueprintException):
        return PreviewBlock.SOURCE
    if (hass.states.get(automation) is not state
            or hass.data.get(DATA_COMPONENT) is not component or component.get_entity(automation) is not entity
            or registry.async_get_entity_id("automation", "automation", uid) != automation):
        return PreviewBlock.IDENTITY
    helper = inputs.get("last_step_helper")
    if helper:
        # A saved change does not replace a running sibling until HA reloads.
        # Check the currently loaded inputs after all async file operations.
        for other in automations_with_blueprint(hass, TRIM_PATH):
            if other == automation:
                continue
            live = original_inputs(component.get_entity(other), TRIM_PATH)
            if live is None or live.get("last_step_helper") == helper:
                return PreviewBlock.DEPENDENCIES
    return InstalledTrim(str(uid), source, inventory, original)


def device_owners(device: Any) -> set[str]:
    """Prefer HA's single owner. Only older registries expose a set without that field."""
    if hasattr(device, "config_entry_id"):
        return {device.config_entry_id} - {None}
    return set(device.config_entries)


def device_belongs_to(device: Any, entry_id: str | None) -> bool:
    return entry_id in device_owners(device)
