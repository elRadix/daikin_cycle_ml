"""ESPAltherma v2 attribute resolution — issue #281.

Joins discovered v2 entities (sensor.espaltherma_*) back into the canonical
attribute dict the coordinator consumes. Model-aware in two layers:

1. Discovery layer (this module): read whatever exists under the prefix,
   normalize state values, report what's missing for the user's install.
2. Model bridge (this module): helpers to translate between upstream .h
   filenames and canonical labels, so future work can narrow the required
   set per model instead of the blanket REQUIRED_ATTRIBUTES.

Model-awareness rationale: not every Daikin model publishes every label
(e.g. BUH Step1 only exists on units with a backup heater). Requiring
BUH Step1 on a non-BUH model would raise a permanent repair issue. The
coordinator-side fix for this shipped in #280 (tick runs during freeze),
so the resolver can safely surface per-label misses without blocking the
integration.

Future work (follow-up issue): wire ``labels_for_model`` into a
model→.h bridge backed by ``docs/MODEL_ATTRIBUTES.json`` and
``engine/model_datasheets.py``, so ``resolve_attrs`` accepts a ``model``
hint and reports ``not_applicable`` separately from ``missing``.

Attribute layers
----------------
``REQUIRED_ATTRIBUTES`` (12) is the strict subset used for the user-facing
"missing sensors" repair issue. ``CONSUMED_ATTRIBUTES`` (22) is the
runtime operational contract: every canonical label any downstream
consumer reads (cycle detection, COP, thermal power, stooklijn, hybrid
analytics, comfort analysis). A label missing from the consumed set is
surfaced via ``missing_consumed`` on the result, via
``CONSUMED_ATTRIBUTE_FEATURES`` in the coordinator's binary sensors and
diagnostics, and via an INFO log on transition — never hidden.
"""
from __future__ import annotations

import json
import math
import pathlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util.unit_conversion import VolumeFlowRateConverter

from ...const import ATTR_FLOW_SENSOR, CONSUMED_ATTRIBUTES, REQUIRED_ATTRIBUTES
from ..attribute_compat import (  # v1.20.0: alias-aware lookup
    ALIAS_GROUPS,
    side_names,
)
from ..attribute_reader import _normalize, possible  # reuse tested normalization
from .discovery import build_slug_index
from .slug import DEFAULT_PREFIX, make_json_key

_MODEL_ATTRIBUTES_PATH = pathlib.Path(__file__).resolve().parents[4] / (
    "docs/MODEL_ATTRIBUTES.json"
)


@dataclass(frozen=True)
class ResolveResult:
    """Outcome of resolve_attrs().

    attrs: canonical label -> normalized value for every resolved entity.
    missing_required: REQUIRED_ATTRIBUTES labels without a matching entity.
        Drives the user-facing "missing sensors" repair issue.
    missing_consumed: CONSUMED_ATTRIBUTES (22) labels that could not be
        resolved from any discovered entity. SUPERSET of missing_required:
        any label in missing_required is also in missing_consumed. Non-
        required consumed-missing labels are NOT reported as a repair
        issue (a non-DHW model has no R5T; a non-BUH model has no BUH
        Step1/2 — legitimately absent). Surfaced via coordinator INFO
        logs, binary_sensor.missing_attrs attributes, and diagnostics.
        Never hidden, never silently degraded.
    collisions: slugs matched by >1 entity_id (case-only typos in upstream;
        still resolvable, but surfaced for diagnostics).
    discovered_count: total v2 entities found under the prefix.
    """

    attrs: dict[str, Any] = field(default_factory=dict)
    missing_required: list[str] = field(default_factory=list)
    collisions: list[str] = field(default_factory=list)
    discovered_count: int = 0
    missing_consumed: list[str] = field(default_factory=list)
    entity_ids: dict[str, str] = field(default_factory=dict)


def _slug_variants(label: str) -> list[str]:
    """Return slug variants for a canonical label, including aliases.

    ESPAltherma publishes the same concept under different labels across
    model families. E.g. `Outdoor air temp.(R1T)` is published as
    `R1T-Outdoor air temp.` on 34 models (EPRA12EAV3 included). The
    monolithic reader handles this via `build_compat_view` + ALIAS_GROUPS;
    v2 resolver must do the same to reach full parity.

    Order: canonical first, then aliases, then the v2 side names (#413).
    Callers use the first match.
    """
    slugs = [make_json_key(label)]
    names = (label, *ALIAS_GROUPS.get(label, ()))
    for alias in names[1:]:
        s = make_json_key(alias)
        if s and s not in slugs:
            slugs.append(s)
    # #413: v2 catalog side names ("I/U <name>" / "O/U <name>") last, so a
    # future side rename upstream keeps resolving.
    for name in names:
        for sided in side_names(name):
            s = make_json_key(sided)
            if s and s not in slugs:
                slugs.append(s)
    return slugs


def _read_entity_state(
    hass: HomeAssistant, entity_id: str, label: str | None = None,
) -> Any:
    """Return normalized value for one v2 entity, or None if absent.

    ``label`` (#423): the canonical label, so numeric values "0" / "1"
    are read as numbers, not ON / OFF.
    """
    state = hass.states.get(entity_id)
    if state is None:
        return None
    raw = state.state
    if raw is None:
        return None
    value = _normalize(raw, label, check=False)
    unit = (getattr(state, "attributes", None) or {}).get("unit_of_measurement")
    value = to_label_unit(value, unit, label)
    return possible(value, label) if isinstance(value, float) else value


# #510: Home Assistant lets a user show a sensor in another unit (kW as W,
# °C as °F); the entity's state is then in that unit. ESPAltherma's labels
# name the unit the integration expects, so the value is converted back.
_SCALE = {("kW", "W"): 0.001, ("kW", "MW"): 1000.0, ("kWh", "Wh"): 0.001, ("kWh", "MWh"): 1000.0}


def to_label_unit(value: Any, unit: Any, label: str | None) -> Any:
    """``value`` in the unit the label expects, given the entity's unit."""
    if isinstance(value, bool) or not isinstance(value, float) or not isinstance(unit, str):
        return value
    u = unit.strip()
    if label == ATTR_FLOW_SENSOR and u in VolumeFlowRateConverter.VALID_UNITS:
        converted_flow = VolumeFlowRateConverter.convert(value, u, "L/min")
        return converted_flow if math.isfinite(converted_flow) else None
    if u == "°F":
        return round((value - 32.0) * (5.0 / 9.0), 3)
    want = "kWh" if (label or "").endswith("(kWh)") else "kW" if (label or "").endswith("(kW)") else None
    factor = _SCALE.get((want, u)) if want else None
    converted = value * factor if factor else value
    return converted if math.isfinite(converted) else None


def resolve_attrs(
    hass: HomeAssistant,
    prefix: str = DEFAULT_PREFIX,
    custom_map: Mapping[str, str] | None = None,
) -> ResolveResult:
    """Resolve canonical attributes from ESPAltherma v2 individual entities.

    Parameters
    ----------
    hass : HomeAssistant
        Running HA instance.
    prefix : str
        Entity prefix including the domain (``sensor.espaltherma_``).
    custom_map : Mapping[str, str] | None
        Optional {canonical_label: actual_label_or_slug} override. When the
        user's ESPAltherma .h file uses a variant spelling, this forces
        that label to be resolved from the given target. Both canonical
        and target are matched through ``make_json_key`` so the caller can
        pass either raw labels or already-slugged values.
    """
    index = build_slug_index(hass, prefix=prefix)

    # Detect collisions among REQUIRED labels: a collision is a slug shared
    # by 2+ distinct required labels (case-only variants in upstream .h files).
    # At SHA 714ad016 no REQUIRED pair collides; the guard remains for future
    # upstream drift. Placeholder labels (makeJsonKey -> "") are excluded.
    slugs_by_label: dict[str, list[str]] = {}
    for label in REQUIRED_ATTRIBUTES:
        slug = make_json_key(label)
        if not slug:
            continue
        slugs_by_label.setdefault(slug, []).append(label)
    collisions: list[str] = sorted(
        s for s, ls in slugs_by_label.items() if len(ls) > 1
    )

    # Override map: user says canonical_X should come from slug Y
    overrides: dict[str, str] = {}
    if custom_map:
        for canonical, actual in custom_map.items():
            overrides[canonical] = make_json_key(actual)

    attrs: dict[str, Any] = {}
    entity_ids: dict[str, str] = {}
    missing: list[str] = []
    missing_consumed: list[str] = []
    _required_set = frozenset(REQUIRED_ATTRIBUTES)
    for label in CONSUMED_ATTRIBUTES:
        # Alias-aware: try canonical slug first, then every alias in
        # ALIAS_GROUPS. Custom_map override still wins over all variants.
        resolved = False
        _override_slug = overrides.get(label)
        if _override_slug:
            candidate_slugs = [_override_slug]
        else:
            candidate_slugs = _slug_variants(label)
        for slug in candidate_slugs:
            if not slug:
                continue
            entity_id = index.get(slug)
            if entity_id is not None:
                value = _read_entity_state(hass, entity_id, label)
                if value is not None:
                    attrs[label] = value
                    entity_ids[label] = entity_id
                    resolved = True
                    break
        if not resolved:
            # v1.20.0 #281 transparency: every unresolved consumed label
            # goes into missing_consumed (for logs / diagnostics / binary
            # sensor attributes). REQUIRED labels additionally go into
            # missing_required to trigger the user-facing repair issue.
            # Required-missing labels appear in BOTH lists — never hidden.
            if label in _required_set:
                missing.append(label)
            missing_consumed.append(label)
    # #2042: the electric heater inside the tank. Not every unit has one, so its absence is not reported.
    booster = index.get(make_json_key("BSH"))
    if booster is not None and (value := _read_entity_state(hass, booster, "BSH")) is not None:
        attrs["BSH"], entity_ids["BSH"] = value, booster

    return ResolveResult(
        attrs=attrs,
        missing_required=missing,
        collisions=collisions,
        discovered_count=len(index),
        missing_consumed=missing_consumed,
        entity_ids=entity_ids,
    )


# ---------- model bridge helpers (used by future follow-up) ----------


def load_model_attributes(
    path: pathlib.Path | None = None,
) -> dict[str, list[str]]:
    """Load {label: [model_h_filename, ...]} from docs/MODEL_ATTRIBUTES.json.

    Returns {} if the file is missing or malformed. The mapping is exactly
    the upstream structure under the ``labels`` key (label -> list of
    filenames); the top-level ``models`` list is intentionally ignored here.
    """
    p = path or _MODEL_ATTRIBUTES_PATH
    try:
        data = json.loads(p.read_text())
    except (FileNotFoundError, OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    labels_obj = data.get("labels")
    if not isinstance(labels_obj, dict):
        return {}
    out: dict[str, list[str]] = {}
    for label, models in labels_obj.items():
        if isinstance(label, str) and isinstance(models, list):
            out[label] = [m for m in models if isinstance(m, str)]
    return out


def labels_for_model(model_h: str, path: pathlib.Path | None = None) -> list[str]:
    """Return sorted labels that the given upstream .h file publishes."""
    mapping = load_model_attributes(path)
    return sorted(
        label for label, models in mapping.items() if model_h in models
    )


def models_for_label(label: str, path: pathlib.Path | None = None) -> list[str]:
    """Return sorted model .h filenames that publish the given label."""
    mapping = load_model_attributes(path)
    return sorted(mapping.get(label, []))
