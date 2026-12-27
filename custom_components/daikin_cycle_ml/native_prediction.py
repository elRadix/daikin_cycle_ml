"""Conservative forecast vetoes for an otherwise admitted Comfort Trim step."""
from __future__ import annotations

from typing import Any

from .native_decisions import finite, forecast


def defer(day: dict[str, Any], water: dict[str, Any], now: float, target: float, deadband: float,
          duration: float, direction: float) -> str | None:
    """A forecast may avoid a new step. It cannot authorize one or postpone a return."""
    until = now + duration
    sample: Any = water.get("tank_sample_ts")
    if finite(sample) and 0 <= now - sample <= 120:
        step = water.get("next") or {}
        # A full tank cannot be heated further. Only the reheat after the next use needs the heat pump.
        full = step.get("reason") == "after_use" and finite(step.get("start_ts")) and step["start_ts"] >= until
        if water.get("status") == "low" and not full:
            return "protect_tank_reserve"
        recharge = water.get("scheduled_reheat") or {}
        start: Any = recharge.get("start_ts")
        if finite(start) and now <= start < until:
            return "scheduled_reheat_overlap"
    if not day:
        return None
    if (day.get("house") or {}).get("cap"):
        return None             # a limited plan says nothing about how fast an unplanned run warms the room
    if not finite(day.get("now")) or not 0 <= now - day["now"] <= 1800:
        return None
    for action in day.get("actions") or []:
        start, end = action.get("start"), action.get("end")
        if (action.get("kind") == "dhw_reheat" and finite(start, end)
                and start < end and start < until and end > now):
            return "scheduled_reheat_overlap"
    # Preserve the measured-only fallback when the thermal model is unavailable.
    interval = forecast(day, now, {"min_room_c": 5, "max_room_c": 40})
    if not interval:
        return None
    model = day["delayed_heat_advice"]
    for end, low, high in zip(model["ends"], model["room_low_c"], model["room_high_c"], strict=True):
        if now < end <= until:
            # Even the less optimistic end of the band must reach the deadband.
            if (direction > 0 and low >= target - deadband) or (direction < 0 and high <= target + deadband):
                return "predicted_comfort_recovery"
    return None
