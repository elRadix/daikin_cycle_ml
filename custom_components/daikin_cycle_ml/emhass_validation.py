"""Correlate a caller-owned optimization with its non-publishing EMHASS preview."""

from __future__ import annotations

import asyncio
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN
from .emhass_shared import discover, fingerprint
from .engine.emhass_plan_compare import _finite
from .engine.emhass_plan_packet import _utc_epoch, plan_slots, supported

Json = dict[str, Any]
DRY = "/api/v1/dry-run/"
STATE = DOMAIN + "_emhass_previews"


def store(hass: HomeAssistant, entry_id: str) -> Store[Json]:
    return Store(hass, 1, f"{DOMAIN}.emhass_preview_{entry_id}", private=True)


def lock(hass:HomeAssistant,key:str)->asyncio.Lock:
    locks:dict[str,asyncio.Lock]=hass.data.setdefault(STATE+"_locks",{})
    return locks.setdefault(key,asyncio.Lock())


async def revoke(hass: HomeAssistant,key:str)->None:
    hass.data.setdefault(STATE,{})[key]="inactive"
    async with lock(hass,key):
        await store(hass,key).async_remove()


def signature(rows: list[Json], mapping: Json) -> str:
    """Bind the time grid and every pump flow, including its thermal trajectory."""
    loads = [mapping["load_index"], *mapping["other_hp_loads"]]
    result: list[Any] = []
    # Bind the extra limits consumed by active control to the reviewed solve.
    for enabled, key, fields in (
        ("proactive", "load_index", ("max",)),
        ("execute_dhw", "tank_load", ("target", "max")),
    ):
        if mapping.get(enabled):
            bounds = [[r[f"{field}_temp_heater{mapping[key]}"] for field in fields] for r in rows]
            if not all(_finite(value) for row in bounds for value in row):
                raise ValueError("invalid control temperature")
            result.append(bounds)
    for index in loads:
        slots = plan_slots({"plan": rows}, load_index=index, step_seconds=mapping["step_seconds"])
        temperatures = [row[f"predicted_temp_heater{index}"] for row in rows]
        if len(slots) < 2 or not all(_finite(v) for v in temperatures):
            raise ValueError("unidentifiable thermal load")
        result.append([(s.start, s.power_w, t) for s, t in zip(slots, temperatures, strict=True)])
    return fingerprint(result)


def require_successful_preview(data: Json, action: str) -> None:
    if (
        data.get("dry_run") is not True
        or data.get("action") != action
        or data.get("status") != "ok"
        or data.get("infeasible") is not False
        or data.get("errors") != []
        or data.get("error_message") is not None
        or not supported(data)
    ):
        raise ValueError("unsuccessful preview")


def preview(data: Json, action: str, cfg: Json) -> Json:
    require_successful_preview(data, action)
    return dict(
        revision=cfg["revision"],
        action=action,
        issued=_utc_epoch(data["timestamp"]),
        signature=signature(data["plan"], cfg["shared"]["mapping"]),
    )


def matches(proof: Json, cfg: Json, run: Json, rows: list[Json]) -> bool:
    return bool(
        proof.get("revision") == cfg["revision"]
        and proof["action"] == run["action"]
        and 0 <= _utc_epoch(run["timestamp"]) - proof["issued"] <= 180
        and run["timestamp"] != proof["previous"]
        and proof["signature"] == signature(rows, cfg["shared"]["mapping"])
    )


def require_shared_compressor_capacity(config: Json, info: Json, rows: list[Json]) -> None:
    """A signed matching plan is not proof that one physical pump can meet it.

    Passive monitoring keeps mixed-load accounting. Native control must not
    follow a reviewed shared-source plan whose total electric load exceeds
    the configured source power, even if the solver modeled separate flows.
    """
    if info["mode"] != "enrich" or not info.get("nco"):
        return
    mapping = info["mapping"]
    if not mapping["other_hp_loads"]:
        return
    bound = discover(config, dhw=False)
    if any(bound[key] != mapping[key] for key in ("source", "house", "load_index", "other_hp_loads", "step_seconds")):
        raise ValueError("unverified shared compressor mapping")
    (source,) = [
        item for item in config["heat_topology"]["sources"]
        if item["id"] == mapping["source"]
    ]
    capacity = source.get("nominal_power")
    if not _finite(capacity) or capacity <= 0:
        raise ValueError("unverified shared compressor capacity")
    columns = [f"P_deferrable{index}" for index in [mapping["load_index"], *mapping["other_hp_loads"]]]
    # Signature already validates each column and grid. The small absolute
    # tolerance covers solver numerical roundoff, not concurrent full loads.
    if any(sum(row[column] for column in columns) > capacity + 0.01 for row in rows):
        raise ValueError("shared compressor exceeds configured nominal power")


def monitor(config: Json, mapping: Json, rows: list[Json]) -> bool:
    """Passive monitoring requires a unique agreement with each saved comfort band."""
    graph = config["heat_topology"]
    stores = {s["id"]: s for s in graph["storage"]}
    sources = {s["id"] for s in graph["sources"]}
    offset = config["number_of_deferrable_loads"] if graph.get("extend_deferrable_loads") else 0
    flows = [f for f in graph["flows"] if f["from"] in sources]
    for index in [mapping["load_index"], *mapping["other_hp_loads"]]:
        tank = stores[flows[index - offset]["to"]]
        candidates = {
            key.removeprefix("predicted_temp_heater")
            for key in rows[0]
            if key.startswith("predicted_temp_heater")
        }
        for bound in ("min", "max"):
            values = tank[bound + "_temperatures"]
            for i, row in enumerate(rows):
                expected = values[i] if isinstance(values, list) else values
                candidates = {
                    k
                    for k in candidates
                    if _finite(expected) and row.get(f"{bound}_temp_heater{k}") == expected
                }
        if candidates != {str(index)}:
            return False
    return True


def costs(original: list[Json], proposed: list[Json], step: int) -> Json:
    """Meter-side import cost less export revenue on identical forecast grids."""
    if not original or not proposed:
        raise ValueError("missing cost forecast")
    for a, b in zip(original, proposed, strict=True):
        if not all(
            _finite(row.get(k))
            for row in (a, b)
            for k in ("unit_load_cost", "unit_prod_price", "P_Load", "P_PV", "P_grid_pos", "P_grid_neg")
        ):
            raise ValueError("invalid cost forecast")
        for row in (a, b):
            if (
                row["P_grid_pos"] < -1e-6
                or row["P_grid_neg"] > 1e-6
                or row.get("step_duration_seconds", step) != step
                or (
                    "step_effective_start" in row
                    and _utc_epoch(row["step_effective_start"]) != _utc_epoch(row["timestamp"])
                )
            ):
                raise ValueError("invalid cost grid or flow")
        if any(
            a[k] != b[k]
            for k in ("timestamp", "unit_load_cost", "unit_prod_price", "P_Load", "P_PV")
        ):
            raise ValueError("unmatched inputs")

    def net(rows: list[Json]) -> float:
        result = round(
            sum(
                r["P_grid_pos"] * r["unit_load_cost"] + r["P_grid_neg"] * r["unit_prod_price"]
                for r in rows
            )
            * step
            / 3600000,
            6,
        )
        if not _finite(result):
            raise ValueError("nonfinite cost forecast")
        return result

    return {"original": net(original), "proposed": net(proposed)}
