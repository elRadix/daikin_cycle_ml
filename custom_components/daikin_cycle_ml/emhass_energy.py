"""Prices and solar power of the EMHASS plan, for a home that set them up only there (#1912)."""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any, NamedTuple

from .engine.day_plan import H, step_mean
from .engine.emhass_plan_compare import _finite

FIELDS = ("unit_load_cost", "unit_prod_price", "P_PV", "P_Load")
MAX_AGE_S = 900.0            # DCM reads the plan every minute
Json = dict[str, Any]
Steps = list[tuple[float, float | None]]


class Energy(NamedTuple):
    prices: Steps
    export: float | None     # only a price that stays the same: DCM plans with one export price
    solar_w: Steps
    spare: dict[float, float]
    step: int

    def solar_wh(self, hours: Sequence[float]) -> dict[float, float]:
        return {h: w for h in hours if (w := step_mean(self.solar_w, h, h + H, complete=True)) is not None}


def rows(plan: Sequence[Json], mapping: Json, starts: Sequence[float]) -> dict[float, tuple[float, ...]]:
    """Per slot, only when the user chose it and EMHASS gave every value."""
    if (not mapping.get("use_inputs")
            or not all(_finite(row.get(key)) for row in plan for key in FIELDS)
            or any(row["P_PV"] < 0 or row["P_Load"] < 0 for row in plan)):
        # Production and consumption are magnitudes. Signed tariffs remain
        # valid, but negative demand must never invent spare PV.
        return {}
    return {start: tuple(float(row[key]) for key in FIELDS) for start, row in zip(starts, plan, strict=True)}


def read(coordinator: Any, now: float) -> Energy | None:
    """The values of the plan that DCM last read and checked."""
    bridge, report = getattr(coordinator, "emhass_active_bridge", None), getattr(coordinator, "emhass_report", None)
    found = getattr(bridge, "energy", None)
    if (bridge is None or not found or bridge.closed or not isinstance(report, dict)
            or report.get("status") != "captured" or report.get("validation") not in ("matched", "monitored")
            or not _finite(report.get("as_of")) or not 0 <= now - report["as_of"] <= MAX_AGE_S
            or getattr(bridge, "energy_report", None) is not report):
        return None
    ends = {max(found) + bridge.step: None}
    prices: Steps = sorted(({start: row[0] for start, row in found.items()} | ends).items())
    solar: Steps = sorted(({start: max(0.0, row[2]) for start, row in found.items()} | ends).items())
    export = {row[1] for row in found.values()}
    return Energy(prices, export.pop() if len(export) == 1 else None, solar,
                  {start: max(0.0, row[2] - row[3]) / 1000.0 for start, row in found.items()}, bridge.step)
