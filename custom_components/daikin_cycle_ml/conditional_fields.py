"""Conditional UI metadata; preserve the older supported Home Assistant schemas."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant import data_entry_flow


def conditional_field(name: str, *, visible: dict[str, Any] | list[dict[str, Any]],
                      required: bool = False, **kwargs: Any) -> Any:
    """Use HA's conditional marker when available (2026.11+).

    Previous releases have no Optional marker and their Required symbol may be
    typing.Required. Keep the same legacy schema, validated in the usual way.
    """
    if getattr(data_entry_flow, "Optional", None) is not None:
        marker = getattr(data_entry_flow, "Required" if required else "Optional")
        return marker(name, visible=visible, **kwargs)
    marker = vol.Required if required else vol.Optional
    return marker(name, **kwargs)
