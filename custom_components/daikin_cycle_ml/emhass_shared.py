"""One heat pump on an existing EMHASS server. Never save or launch a job."""

from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json
import re
import time
from typing import Any

from homeassistant.core import HomeAssistant
from . import emhass_loop
from .engine.emhass_plan_compare import _finite

CONFIG = "/get-config"
GUARD = "emhass_trim_revision"
ACTIONS = ("dayahead-optim", "naive-mpc-optim")
START_COST_S = 180      # one start costs as much as 3 minutes at full power
Json = dict[str, Any]


def fingerprint(value: Any) -> str:
    """Compare the complete configuration without retaining credentials."""
    return sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def discover(config: Json, dhw: bool) -> Json:
    """Mirror EMHASS source-flow ordering. Never infer identity from watts."""
    minutes = config["optimization_time_step"]
    if type(minutes) is not int or minutes not in (5, 10, 15, 30, 60):
        raise ValueError("unsupported grid")
    graph = config["heat_topology"]
    sources = graph["sources"]
    stores = graph["storage"]
    ids = [row["id"] for row in sources + stores]
    if len(set(ids)) != len(ids) or not all(
        re.fullmatch(r"[a-zA-Z0-9_.-]{1,80}", key) for key in ids
    ):
        raise ValueError("ambiguous identifiers")
    (hp,) = [s for s in sources if s["type"].lower() in ("heatpump", "heat_pump")]
    if hp.get("cooling_curve") or hp.get("electric", True) is not True:
        raise ValueError("not a heating load")
    offset = (
        config["number_of_deferrable_loads"] if graph.get("extend_deferrable_loads") is True else 0
    )
    if type(offset) is not int or not 0 <= offset <= 1023:
        raise ValueError("invalid load count")
    source_ids = {s["id"] for s in sources}
    flows = [f for f in graph["flows"] if f["from"] in source_ids]
    targets = {s["id"]: s for s in stores}
    matches = [(offset + i, targets[f["to"]]) for i, f in enumerate(flows) if f["from"] == hp["id"]]
    load, house = next_house(matches)
    selected = {
        "source": hp["id"],
        "house": house["id"],
        "load_index": load,
        "other_hp_loads": [i for i, _ in matches if i != load],
        "step_seconds": minutes * 60,
    }
    if dhw:
        ((tank_load, tank),) = [
            (i, s)
            for i, s in matches
            if s.get("volume")
            and not s.get("thermal_mass")
            and s.get("comfort_sense", "heat") == "heat"
        ]
        selected.update(tank=tank["id"], tank_load=tank_load)
    return selected


def next_house(matches: list[tuple[int, Json]]) -> tuple[int, Json]:
    (item,) = [
        (i, s)
        for i, s in matches
        if s.get("thermal_mass") and s.get("comfort_sense", "heat") == "heat"
    ]
    return item


def overlay(graph: Json, mapping: Json, learned: Json) -> tuple[Json, Json]:
    """Only numeric model fields. Never change bounds, demand or forecasts."""
    result = deepcopy(graph)
    diff: Json = {}
    groups = [
        ("house", "storage", ("loss_coefficient", "thermal_mass", "start_temperature")),
        ("source", "sources", ("carnot_efficiency",)),
    ]
    if "tank" in mapping:
        groups.append(("tank", "storage", ("volume", "thermal_loss", "start_temperature")))
    for role, section, keys in groups:
        (dest,) = [s for s in result[section] if s["id"] == mapping[role]]
        data = learned["heat_pump" if role == "source" else role]
        for key in keys:
            # A building demand consumer already models outdoor losses.
            if key == "loss_coefficient" and any(
                c["target"] == dest["id"] and c["type"].lower() == "building_demand"
                for c in graph.get("consumers", [])
            ):
                continue
            value = data.get(key)
            if value is None:
                continue
            if (
                not _finite(value)
                or not 0 <= value <= 1000
                or (key == "carnot_efficiency" and value > 1)
            ):
                raise ValueError("invalid model")
            before = dest.get(key)
            if before is not None and not _finite(before):
                raise ValueError("unsupported model expression")
            diff[role + "." + key] = [before, value]
            dest[key] = value
    if mapping.get("fewer_starts"):
        (source,) = [s for s in result["sources"] if s["id"] == mapping["source"]]
        for key, value in start_cost(source, mapping, learned).items():
            diff["source." + key] = [None, value]
            source[key] = value
    return result, diff


def start_cost(source: Json, mapping: Json, learned: Json) -> Json:
    """A small cost per start (#1893). Limits the user chose in EMHASS stay as they are.

    EMHASS multiplies the penalty by nominal power, price and step length: every step length costs the same.
    A modulating pump also needs its lowest power, because EMHASS cannot count starts without it."""
    if any(source.get(key) is not None for key in ("startup_penalty", "max_startups")):
        return {}
    added: Json = {}
    if source.get("treat_as_semi_cont") is False and not source.get("min_power"):
        if source.get("min_power") == 0:
            return {}  # an explicit user choice, not a missing value
        low = learned["heat_pump"].get("observed_input_low_w")
        if not _finite(low) or not 0 < low < source["nominal_power"]:
            return {}
        added["min_power"] = low
    return {**added, "startup_penalty": START_COST_S / mapping["step_seconds"]}


def runtime(config: Json, shared: Json, learned: Json, payload: Json) -> Json:
    """Produce a separate payload for one caller-owned action. No mutation."""
    if fingerprint(config) != shared["digest"]:
        raise ValueError("configuration changed")
    if shared["mode"] == "monitor":
        return {"status": "monitor", "payload": payload}
    mapping = shared["mapping"]
    if (
        "freq" in payload
        or "shared_thermal_tanks" in payload
        or payload.get("optimization_time_step", config["optimization_time_step"])
        != config["optimization_time_step"]
        or payload.get("number_of_deferrable_loads", config["number_of_deferrable_loads"])
        != config["number_of_deferrable_loads"]
    ):
        return {"status": "conflict", "payload": payload}
    if shared["mode"] == "legacy":
        return legacy(mapping, learned, payload)
    if shared["mode"] == "append":
        graph = addition(learned)
        if "heat_topology" in payload or structure(graph) != shared["structure"]:
            return {"status": "conflict", "payload": payload}
    else:
        graph = config["heat_topology"]
    if "heat_topology" in payload and graph != payload["heat_topology"]:
        return {"status": "conflict", "payload": payload}
    if "def_load_config" in payload and (
        not graph.get("extend_deferrable_loads")
        or len(payload["def_load_config"]) != config["number_of_deferrable_loads"]
        or any(
            "thermal_battery" in load or "thermal_config" in load
            for load in payload["def_load_config"]
        )
    ):
        return {"status": "conflict", "payload": payload}
    graph, diff = overlay(graph, mapping, learned)
    if shared.get("profile"):
        attach_draw(graph, mapping, learned)
    # Never start supplying a field the user did not see during review.
    if not diff or not diff.keys() <= shared["original"].keys():
        return {"status": "review", "payload": payload}
    return {"status": "ready", "payload": {**payload, "heat_topology": graph}, "changes": diff}


def addition(learned: Json) -> Json:
    """Append a reviewed draft after the user's existing electrical loads."""
    return {**learned["heat_topology"], "extend_deferrable_loads": True}


def structure(graph: Json) -> str:
    copy = deepcopy(graph)
    for k in ("loss_coefficient", "thermal_mass", "start_temperature"):
        copy["storage"][0].pop(k, None)
    copy["sources"][0].pop("carnot_efficiency", None)
    return fingerprint(copy)


def legacy(mapping: Json, learned: Json, payload: Json) -> Json:
    """Explicitly selected runtime thermal battery. Preserve the user's thermal physics."""
    loads = deepcopy(payload.get("def_load_config", []))
    index = mapping["load_index"]
    if (
        "heat_topology" in payload
        or len(loads) != mapping["count"]
        or [i for i, v in enumerate(loads) if "thermal_battery" in v] != [index]
    ):
        return {"status": "conflict", "payload": payload}
    hp = loads[index]["thermal_battery"]
    eta = learned["heat_pump"]["carnot_efficiency"]
    if (
        "efficiency" in hp
        or hp.get("sense", "heat") != "heat"
        or not ("supply_temperature" in hp or "heating_curve" in hp)
        or not _finite(eta)
        or not 0 < eta <= 1
    ):
        raise ValueError("unverified legacy pump")
    changes = {"source.carnot_efficiency": [hp.get("carnot_efficiency"), eta]}
    hp["carnot_efficiency"] = eta
    return {"status": "ready", "payload": {**payload, "def_load_config": loads}, "changes": changes}


def attach_draw(graph: Json, mapping: Json, learned: Json) -> None:
    draw = learned["draw_profile"]
    tank = mapping["tank"]
    if (
        mapping["step_seconds"] != 1800
        or draw["step_s"] != 1800
        or len(draw["profile"]) != 48
        or any(c["target"] == tank or c.get("id") == "dcm_dhw" for c in graph.get("consumers", []))
    ):
        raise ValueError("unsupported tank demand")
    graph.setdefault("consumers", []).append(
        dict(id="dcm_dhw", type="profile", target=tank, profile=draw["profile"])
    )


def permits(hass: HomeAssistant, entry_id: str, change: float) -> bool:
    """Optional veto only. Never creates authority or interferes with restoration."""
    entry = hass.config_entries.async_get_entry(entry_id)
    request = emhass_loop.current(hass, entry_id)
    if request is not None and (not request.step or request.step != change):
        return False
    if entry is None or GUARD not in entry.options:
        return True
    coordinator = getattr(entry, "runtime_data", None)
    bridge = getattr(coordinator, "emhass_active_bridge", None)
    report = getattr(coordinator, "emhass_report", None) or {}
    now = time.time()
    try:
        if (
            not bridge
            or bridge.closed
            or report.get("status") != "captured"
            or report.get("shared_status") != "ready"
            or report.get("validation") != "matched"
            or report["mapping"]["entry_id"] != entry_id
            or not report["mapping"]["revision"] == entry.options[GUARD]
            == entry.options["emhass_link"] == bridge.cfg["revision"]
            or not 0 <= now - report["as_of"] <= 120
        ):
            return False
        (slot,) = [s for s in report["plan"] if s["start_utc"] <= now < s["end_utc"]]
        return bool(
            (change > 0 and slot["heating_watts"] > 0)
            or (change < 0 and slot["heating_watts"] == 0)
        )
    except (KeyError, TypeError, ValueError, AttributeError):
        return False
