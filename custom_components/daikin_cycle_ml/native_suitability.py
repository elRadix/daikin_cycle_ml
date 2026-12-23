"""Which functions this heat pump cannot run, and why (#1561).

The bridge reports a quiet mode or field setting write as done while an
all-electric unit ignores it. Such a function stays off instead of learning
and asking for permission it can never use. A changed model or tank setting
makes it available again; the saved settings are kept.
"""
from __future__ import annotations

from typing import Any

from .const import family_for_model
from .engine.p1p2_writes import KIND_FULL_ELECTRIC, classify, supports_native

FIELD = {"p1p2_curve_sync": "field_settings", "quiet_hours": "quiet_mode"}
TANK = ("dhw", "dhw_boost", "dhw_target")


def _model(entry: Any) -> Any:
    return {**entry.data, **(getattr(entry, "options", None) or {})}.get("model")


def quiet(entry: Any) -> bool:
    """Quiet mode is one method of the mild-weather guard. Without it, the guard stops space heating instead."""
    return supports_native(_model(entry), "quiet_mode")


def unsuitable(entry: Any, controls: dict[str, Any] | None = None) -> dict[str, str]:
    """Function -> reason: all_electric, model_unconfirmed or no_tank."""
    model = _model(entry)
    out = {}
    if any(not supports_native(model, need) for need in FIELD.values()):
        kind = classify(model=model, family=family_for_model(model) if model else None)[0]
        out = dict.fromkeys(FIELD, "all_electric" if kind == KIND_FULL_ELECTRIC else "model_unconfirmed")
    # A tank control counts as a tank, also when no reading has shown one yet.
    tank = any(isinstance(row, dict) and any(row.get(key) for key in TANK) for row in (controls or {}).values())
    if getattr(getattr(entry, "runtime_data", None), "dhw_present", None) is False and not tank:
        out["smart_hot_water"] = "no_tank"
    return out


def apply(reasons: dict[str, str], view: dict[str, Any], enabled: tuple[Any, ...]) -> tuple[dict[str, Any], tuple[Any, ...]]:
    """Keep these functions off. One that still has a mandate must return its value first."""
    off = set()
    for name, reason in reasons.items():
        row = view["profiles"].get(name)
        if row and row["source"] == "native" and not row["enrolled"]:
            row.update(effective="off", unsuitable=reason)
            off.add(name)
    return view, tuple(item for item in enabled if item.feature not in off)
