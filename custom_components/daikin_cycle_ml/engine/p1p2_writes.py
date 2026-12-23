"""Which P1/P2 bridge writes the unit's controller accepts.

With the stock changed-value output filter, an unchanged decoded value
may age indefinitely. A supported dashboard operation can produce a new
received bus value after a write, but service acceptance, target state,
or an unchanged value is not independent confirmation. Restricted field
settings and quiet mode can appear writable even when the equipment
ignores their commands, so the unit type decides before writing.

From the P1/P2 bridge developer:

- field settings (also the heating curve 1-00..1-03) and quiet mode
  (level and on / off) work on the hybrids, and not on most or all
  full-electric units (the EBLA08 ignores them). His README names all
  hybrid systems; about the EJHA04* monobloc he was less certain in #603;
- the leaving-water offset and the other dashboard controls work on
  every unit.

Pure module: no Home Assistant imports.
"""
from __future__ import annotations

import re
from typing import Any

KIND_SPLIT_HYBRID = "split_hybrid"
KIND_MONOBLOC_HYBRID = "monobloc_hybrid"
KIND_FULL_ELECTRIC = "full_electric"
KIND_UNKNOWN = "unknown"

# Outdoor, indoor and kit codes of the split hybrids (Altherma R Hybrid).
SPLIT_HYBRID_PREFIXES = ("evlq", "ehyhb", "ehykomb", "rhyhb", "chyhb", "ehyku", "ehyhp")
# Monobloc hybrids: the bridge developer expects these to work, unconfirmed.
MONOBLOC_HYBRID_PREFIXES = ("ejha",)
# Families of the integration's catalog that are full-electric.
FULL_ELECTRIC_FAMILIES = frozenset({
    "epra", "erla", "erga", "erra", "epga", "edla", "ebla", "eblq", "edlq",
    "epsk", "ekhbrd", "errq",
})
# Indoor units and hydroboxes of full-electric systems (Unit model codes).
FULL_ELECTRIC_INDOOR_PREFIXES = ("etv", "etb", "ehv", "ehb", "eav", "eab", "ekhb", "ehsx", "ehsh")

_CLEAN = re.compile(r"[^a-z0-9]")


def _code(text: Any) -> str:
    return _CLEAN.sub("", str(text or "").lower())


def classify(model: Any = None, unit_model: Any = None, family: Any = None) -> tuple[str, str]:
    """(kind, basis): the unit type and what it was decided from.

    ``unit_model`` (the code the unit reports) wins over the configured
    ``model``; ``family`` is the catalog family of the configured model.
    """
    for basis, code in (("unit_model", _code(unit_model)), ("model", _code(model))):
        if not code:
            continue
        if code.startswith(SPLIT_HYBRID_PREFIXES):
            return KIND_SPLIT_HYBRID, basis
        if code.startswith(MONOBLOC_HYBRID_PREFIXES):
            return KIND_MONOBLOC_HYBRID, basis
        if basis == "unit_model" and code.startswith(FULL_ELECTRIC_INDOOR_PREFIXES):
            return KIND_FULL_ELECTRIC, basis
        if any(code.startswith(f) for f in FULL_ELECTRIC_FAMILIES):
            return KIND_FULL_ELECTRIC, basis
    fam = _code(family)
    if fam == "evlq":
        return KIND_SPLIT_HYBRID, "family"
    if fam in FULL_ELECTRIC_FAMILIES:
        return KIND_FULL_ELECTRIC, "family"
    return KIND_UNKNOWN, "none"


def support(model: Any = None, unit_model: Any = None, family: Any = None) -> dict[str, Any]:
    """What the blueprints may write through the bridge on this unit.

    ``field_settings`` / ``quiet_mode``: "yes" (split hybrid), "maybe"
    (monobloc hybrid, unconfirmed), "no" (full-electric or unknown: a
    write would look done in Home Assistant while the unit ignores it).
    ``lwt_offset`` is "yes" on every unit.
    """
    kind, basis = classify(model, unit_model, family)
    level = {KIND_SPLIT_HYBRID: "yes", KIND_MONOBLOC_HYBRID: "maybe"}.get(kind, "no")
    return {
        "kind": kind,
        "basis": basis,
        "field_settings": level,
        "quiet_mode": level,
        "lwt_offset": "yes",
        # Static model capability is never physical, per-route confirmation.
        # Runtime device feedback must independently qualify each operation.
        "confirmed_by_unit": False,
    }


def supports_native(model: str | None, capability: str, *, unit_model: str | None = None) -> bool:
    """Allow restricted writes only for a catalogued hybrid installation (split or monobloc).

    The caller may supply a reported model only from the same verified bridge.
    A report can veto a conflict, but cannot promote an unsupported configured
    model. Availability and independent feedback are separate runtime gates.
    """
    from ..const import MODEL_CHOICES, family_for_model, resolve_model_key

    if capability not in ("field_settings", "quiet_mode"):
        return False
    key = resolve_model_key((model or "").strip().lower())
    if key not in MODEL_CHOICES or family_for_model(key) not in ("evlq", "ejha"):
        return False
    return unit_model is None or classify(unit_model=unit_model)[0] in (KIND_SPLIT_HYBRID, KIND_MONOBLOC_HYBRID)
