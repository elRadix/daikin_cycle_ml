"""Read the unexpanded inputs of a loaded Home Assistant blueprint."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def original_inputs(entity: Any, path: str, *, allow_missing_raw_path: bool = False) -> dict[str, Any] | None:
    """Match the loaded path before returning explicit inputs, even if empty."""
    raw = getattr(entity, "raw_config", None)
    use = raw.get("use_blueprint") if isinstance(raw, Mapping) else None
    if use is None:
        # Newer HA keeps the original inputs in raw_blueprint_inputs after
        # expanding raw_config for automations and scripts. Older HA uses
        # _blueprint_inputs. A malformed newer record must not resurrect an
        # older snapshot that might select a different installation.
        original = getattr(entity, "raw_blueprint_inputs", None)
        if original is None:
            original = getattr(entity, "_blueprint_inputs", None)
        use = original.get("use_blueprint") if isinstance(original, Mapping) else None
        allow_missing_raw_path = False
    if not isinstance(use, Mapping) or use.get("path", path if allow_missing_raw_path else None) != path:
        return None
    inputs = use.get("input", {})
    if not isinstance(inputs, Mapping) or not isinstance(inputs.get("dcm_sensor", ""), str):
        return None
    return dict(inputs)
