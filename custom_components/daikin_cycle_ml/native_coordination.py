"""Resource conflicts and serial main-zone heating/tank ownership."""
from __future__ import annotations

from typing import Any

from .native_profiles import CURVE, GUARD, HOT, MILD, PRICE, ROOM, SCHEDULE, SUN, TRIM


def coupled(left: str, right: str) -> bool:
    """Distinct entity IDs can still adjust the same main-zone heating demand."""
    return ((left != right and {left, right} <= {ROOM, MILD, SCHEDULE})
            or (left != right and {left, right} <= {CURVE, PRICE, SUN, TRIM}))


def water_pair(archive: dict[str, Any], controls: dict[str, Any]) -> str:
    """Serial turns only. Legacy permits without channel evidence stay exclusive."""
    owners = {key for key, data in archive.items() if key != GUARD and data.get("permit")}
    hot = archive.get(HOT) or {}
    permit = hot.get("permit") or {}
    if (owners == {HOT} and not hot["original"] and permit.get("tank_target") and permit.get("feedback")
            and (permit.get("tank_backend"), permit.get("tank_role")) in {
                ("p1p2", "target"), ("p1p2", "switch"), ("onecta", "performance"),
                ("onecta", "schedule"), ("espaltherma_v2", "target")}):
        return str(permit["binding"])
    mapping = controls.get("espaltherma_v2") or {}
    heat, tank = mapping.get("lwt_target"), mapping.get("dhw_target")
    return str(permit["binding"]) if (
        owners == {HOT} and not hot["original"] and hot["current"]["values"].get("strategy") == "extra"
        and isinstance(heat, str) and isinstance(tank, str) and heat != tank
        and heat.startswith("number.") and tank.startswith("number.")
        and permit.get("ram_target") == tank and permit.get("feedback")) else ""


def trim_available(runtime: Any, cycle: Any, data: dict[str, Any], sensor: str) -> bool:
    """Trim keeps its own target. A tank permit can coexist only on a distinct channel."""
    if runtime.water_binding and getattr(runtime, "water_target", ""):
        return bool(set(runtime.live.adapters) <= {HOT} and sensor
                    and {data["target"], sensor}.isdisjoint({runtime.water_target, runtime.water_sensor}))
    mapping = cycle.attributes["controls"].get("espaltherma_v2") or {}
    return bool((not runtime.reserved and not runtime.live.adapters) or (
        runtime.water_binding and data["inputs"]["backend"] == "espaltherma_v2"
        and set(runtime.live.adapters) <= {HOT} and data["target"] == mapping.get("lwt_target")
        and data["target"] != mapping.get("dhw_target") and sensor != runtime.water_sensor))


def water_turn(row: Any, binding: str, manual: dict[str, Any], ports: dict[str, Any]) -> bool:
    """The entry lock covers both journal scans. Do not interleave open effects."""
    return bool(binding and row and row.native and row.autonomy and not row.command
                and row.phase in ("active", "shadow") and not manual and set(ports) <= {HOT})


def water_priority(phase: str, auto: dict[str, Any], manual: dict[str, Any] | None = None) -> bool:
    """Give the tank priority until return confirmation. Only veto new Trim steps."""
    return phase in ("readback_pending", "return_pending", "recovery") or (
        (auto.get("dhw_boost") or {}).get("want") is True or (auto.get("dhw_move") or {}).get("active") is True
        or bool(manual and (manual.get("want") or manual.get("state") != "scheduled")))
