"""Read-only NC1 review. Neither discovery nor an imported default confers authority."""
from __future__ import annotations

import json
from dataclasses import dataclass
from hashlib import sha256

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .engine.native_trim_preferences import (
    PreviewBlock, TrimBound, TrimPreview, TrimSelection, TrimSource, preview_trim,
)
from .native_trim_settings import async_settings


@dataclass(frozen=True, slots=True)
class TrimEvidence:
    """Independent installation evidence pinned to an exact inert import and edit."""

    original_digest: str
    revision: int
    zone: str
    selection: TrimSelection


async def async_review_trim(
    hass: HomeAssistant, entry: ConfigEntry, zone: str, candidates: tuple[TrimEvidence, ...],
    *, bounds: tuple[TrimBound, ...] = (),
) -> TrimPreview | PreviewBlock:
    """Revalidate live registry, original bytes and settings before comparing evidence.

    A caller must supply independently verified associations. No fallback to
    inferred device names, blueprint defaults or the first available backend.
    """
    if len(candidates) != 1:
        return PreviewBlock.CONFLICT
    evidence = candidates[0]
    selected = evidence.selection
    current = await async_settings(hass, entry)
    if (current is None or evidence.zone != zone or selected.zone_id != zone
            or selected.entry_id != entry.entry_id or type(evidence.revision) is not int
            or evidence.revision != current.revision
            or evidence.original_digest != sha256(current.original.encode()).hexdigest()):
        return PreviewBlock.IDENTITY
    record = json.loads(current.original)["record"]
    route = record["route"]
    original = record["original"]["use_blueprint"]
    source = TrimSource(record["automation"], record["enabled"], original["path"],
                        record["artifact"].encode(), original["input"])
    checked = preview_trim((source,), selected)
    if isinstance(checked, PreviewBlock):
        return checked
    endpoint = selected.binding.endpoint
    offset = route["channels"]["offset"]
    if (selected.target != offset["entity"] or endpoint.backend != route["backend"]
            or endpoint.registry_id != offset["registry"] or endpoint.device_id != route["device"]
            or endpoint.config_entry_id != route["mqtt"] or endpoint.channel != offset["unique"]):
        return PreviewBlock.BINDING
    # Keep original provenance and user revisions separate. Never turn
    # omitted blueprint defaults into explicit inputs on an untouched copy.
    if current.saved is not None:
        source = TrimSource(source.automation_id, source.enabled, source.path, source.blueprint,
                            {**source.inputs, **current.values})
    return preview_trim((source,), selected, bounds=bounds)
