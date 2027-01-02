"""Private, revisioned advisory settings. Never an equipment or automation writer."""
from __future__ import annotations

import json
import math
from collections.abc import Callable, Iterable
from itertools import permutations
import sqlite3
import time
from contextlib import closing
from dataclasses import asdict, dataclass, field, replace
from typing import Any

from homeassistant.config import async_hass_config_yaml, config_per_platform
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er

from .engine.native_feature_inventory import FeatureCopy, _ARTIFACTS, validated
from .engine.native_trim_preferences import InputSpec
from .engine import room_day, room_night, room_plan
from .native_archive import preserve
from .native_journal import Journal, digest, encode
from .native_provider import require
from .native_quiet import QUIET, hours

KEY = "native.runtime.profiles.1"
# Only current, pinned schemas may create independent profiles.
CATALOG = {name: key for key, (_, name, version, _) in _ARTIFACTS.items()
           if version == max(data[2] for data in _ARTIFACTS.values() if data[1] == name)}
TRIM = "damped_lwt_comfort_trim"
GUARD = "learning_phase_guard"
CURVE = "p1p2_curve_sync"
ROOM = "room_temp_climate_start_stop"
MILD = "mild_weather_turnover_guard"
SCHEDULE = "quiet_hours"
# A native-only profile. Reuse the pinned selector schema, never an automation or a mandate.
CATALOG[SCHEDULE] = CATALOG[MILD]
HOT = "smart_hot_water"
SUN = "solar_boost"
PRICE = "cheap_hours_preheat"
BACKENDS = ("p1p2", "onecta", "espaltherma_v2")
# The default was saved with every profile without anybody choosing it. It means automatic:
# DCM ranks the controllers for what each function does (#1653). FIXED is the same order as a choice.
FIXED = "p1p2,onecta"
ORDER = InputSpec("backend_order", "select", ",".join(BACKENDS),
                  choices=(*(",".join(order) for order in permutations(BACKENDS)), FIXED))

ORDERED = (TRIM, HOT, SUN, PRICE, ROOM)
# Room start/stop may follow the room setpoint that is configured in DCM (#1535).
# The default is for a profile saved before this field existed: it keeps its own target.
FOLLOW = InputSpec("follow_room_setpoint", "boolean", False)
ROOM_EXTRA = (room_day.TARGETS, room_plan.FOLLOW, room_night.READY)     # #1912, #1923: only stored in a profile that uses them


def priority(values: dict[str, Any]) -> list[str]:
    value = values.get(ORDER.name, ORDER.default)
    require(value in ORDER.choices, "invalid_preferences")
    names = str(value).split(",")
    return [*names, *(name for name in BACKENDS if name not in names)]


def automatic(values: dict[str, Any]) -> bool:
    return bool(values.get(ORDER.name, ORDER.default) == ORDER.default)


def ranked(feature: str, values: dict[str, Any]) -> list[str]:
    """The controllers in the order this function tries them: the user's choice, or the best for its task.

    - Heating on/off: Onecta switches space heating only, whatever the unit does with hot water.
      The bridge switch is the fallback without a cloud.
    - The hot-water schedule exists only in Onecta.
    - A water offset: Onecta sends, so P1/P2 can read that same offset on the bus. What P1/P2 sends
      itself is only confirmed by the water setpoint. Comfort trim chooses its own route, see
      native_standalone.route.
    - A tank temperature: P1/P2 answers within seconds and needs no cloud.
    - A tank temperature without P1/P2: ESPAltherma sets one, Onecta can only boost."""
    if not automatic(values):
        return priority(values)
    if feature in (ROOM, TRIM, SUN, PRICE) or (feature == HOT and values.get("strategy") in ("move", "learned_timing")):
        return ["onecta", "p1p2", "espaltherma_v2"]
    if feature == HOT:
        return ["p1p2", "espaltherma_v2", "onecta"]
    return list(BACKENDS)


def offset_requested(rows: dict[str, Any]) -> bool:
    """Did the user set a function that changes the water offset to Ask or Automatic?"""
    return any((row := rows.get(name)) and row["source"] == "native" and row["mode"] in ("ask", "act")
               and not row.get("unsuitable") and row["values"].get("method", "auto") in ("auto", "offset")
               for name in (TRIM, SUN, PRICE))


def trim_device(profile: dict[str, Any], selection: str) -> None:
    """Only show the target of an unchanged native profile in the admin editor."""
    if selection and profile["source"] == "native" and not profile["reason"]:
        anchor = json.loads(selection)
        if anchor["scope"] == profile["scope"]:
            profile["device"] = dict(backend=anchor["inputs"]["backend"], targets=[anchor["target"]])


def display_backends(rows: dict[str, Any], reviews: dict[str, Any], routes: dict[str, Any],
                     selection: str) -> dict[str, str]:
    """Expose adapter names only. An Onecta schedule can be blocked before binding."""
    result = {key: route.backend for key, route in routes.items() if key in reviews}
    if HOT in reviews and rows[HOT]["values"].get("strategy") in ("move", "learned_timing"):
        result[HOT] = "onecta"
    if selection:
        result[TRIM] = json.loads(selection)["inputs"]["backend"]
    return result


def fields(name: str) -> dict[str, Any]:
    """Actuator routing, notifications and physical approvals never come from the form."""
    return {f.name: f for f in _ARTIFACTS[CATALOG[name]][3]
            if not f.domains and f.name not in ("run_mode", "backend", "esp_working_memory",
                                                "reset_offset", "force_unit_type", "control_mode")
            and not f.name.startswith("notify")}


def identity(hass: HomeAssistant, entity: str) -> tuple[Any, ...] | None:
    row = er.async_get(hass).async_get(entity)
    if row and not row.disabled_by:
        return (entity, row.id, row.unique_id, row.platform, row.config_entry_id, row.device_id)
    return None


def references(hass: HomeAssistant, entry: ConfigEntry, cycle: State) -> dict[str, str]:
    """Only accept independently configured sensors. Never infer links from an input label."""
    bridge = (cycle.attributes.get("controls") or {}).get("p1p2") or {}
    indoor = getattr(entry.runtime_data, "indoor_temp_entity", None)
    mapped = entry.data.get("p1p2_map") or {}
    setpoint = entry.options.get("room_setpoint_entity")
    refs = {"room_sensor": indoor or mapped.get("room_temp"),
            "target_entity": setpoint, "setpoint_entity": setpoint,
            "write_budget_entity": bridge.get("write_budget")}
    refs.update({f"fs_1_0{i}": value for i, value in enumerate(curve_channels(cycle))})
    owners = (identity(hass, str(mapped.get("lw_setpoint") or "")), identity(hass, str(bridge.get("lwt_offset") or "")))
    verified = {}
    for key, entity in refs.items():
        channel = identity(hass, entity) if entity else None
        if not channel or not entity:
            continue
        if (key == "room_sensor" and entity == indoor) or key in ("target_entity", "setpoint_entity"):
            verified[key] = entity
        elif (channel[3] == "mqtt" and channel[4] and channel[5] and
              all(row and row[3:] == channel[3:] for row in owners)):
            verified[key] = entity
    return verified


@dataclass(frozen=True)
class Source:
    entry: str
    sensor: str
    scope: str
    copy: FeatureCopy | None = field(repr=False)
    reason: str = ""
    original: str = field(default="", repr=False)
    artifact: bytes = field(default=b"", repr=False)
    binding: str = field(default="", repr=False)


def competing(key: str, discovered: dict[str, dict[str, Any]]) -> bool:
    """Check all discovered instances before filtering by entry or explicitly selected sensor."""
    own = discovered[key]
    refs = {"last_step_helper", "paused_helper", "last_sync_helper", "temp_entity"}
    claimed = set(own["targets"]) | {own["inputs"][r] for r in refs if isinstance(own["inputs"].get(r), str) and own["inputs"][r]}
    for name, other in discovered.items():
        if key != name and (claimed.intersection(other["targets"]) or any(
                isinstance(other["inputs"].get(r), str) and other["inputs"][r] in claimed for r in refs)):
            return True
    return False


def paired(hass: HomeAssistant, entry: ConfigEntry, target: str) -> bool:
    """A matching entity label or integration alone cannot link split hardware."""
    mapped = entry.data.get("p1p2_map") or {}
    source = mapped.get("lw_setpoint") or entry.data.get("source_sensor")
    endpoint = identity(hass, target)
    origin = identity(hass, source) if source else None
    return bool(endpoint and origin and endpoint[4] and endpoint[5] and origin[3:] == endpoint[3:])


def installation(hass: HomeAssistant, entry: Any, cycle: State) -> list[Any]:
    """The heat pump and its main measurements, without any control choice."""
    facts = [entry.entry_id, entry.unique_id, entry.data.get("source_type"), entry.data.get("model"),
             entry.data.get("p1p2_prefix"), dict(entry.data.get("p1p2_map") or {}), identity(hass, cycle.entity_id),
             "main"]
    # A stable DCM cycle entity can outlive a replaced MQTT source or room sensor.
    mapping = entry.data.get("p1p2_map") or {}
    for ref in (entry.data.get("source_sensor"), mapping.get("lw_setpoint"), mapping.get("room_temp"),
                getattr(entry.runtime_data, "indoor_temp_entity", None)):
        if ref:
            facts.append((ref, identity(hass, ref)))
    return facts


def sources(hass: HomeAssistant, journal: Journal, cycle: State, items: tuple[FeatureCopy, ...],
            instances: dict[str, dict[str, Any]]) -> dict[str, Source]:
    """Pin the source and all relevant registry identities, including implicit targets."""
    entry = hass.config_entries.async_get_entry(journal.entry)
    sensor = identity(hass, cycle.entity_id)
    require(entry and sensor and sensor[4] == journal.entry, "cycle_unverified")
    assert entry is not None
    controls = cycle.attributes.get("controls") or {}
    facts = installation(hass, entry, cycle)
    out = {}
    for name in CATALOG:
        names = [key for key, info in instances.items() if info["blueprint"] == name]
        copy = next((i for i in items if i.feature == name), None)
        reason = ""
        if names and (len(names) != 1 or not copy or copy.digest != CATALOG[name]):
            reason = "ambiguous_or_unverified"
        refs: list[Any] = []
        if name in (PRICE, HOT, SUN, ROOM, MILD, SCHEDULE, TRIM):
            roles = ({"lwt_offset", "room_climate", "lwt_target", "write_budget", "heat_pump_switch",
                      "quiet_mode", "power_limit"} if name != HOT else {"write_budget"})
            if name in (HOT, SUN):
                roles.update(("dhw_target", "dhw_boost"))
            for backend in ("p1p2", "onecta", "espaltherma_v2"):
                for role, entity in sorted((controls.get(backend) or {}).items()):
                    if role in roles and entity:
                        refs.append((backend, role, identity(hass, entity)))
        if name == CURVE:
            refs.extend(identity(hass, ref) for ref in curve_channels(cycle) if ref)
        if copy:
            info = instances[copy.instance]
            target = info["target"]
            linked = {ref for _, ref in copy.references} | {copy.instance}
            if info.get("competing"):
                reason = "competing_reference"
            if target:
                linked.add(target)
                if not paired(hass, entry, target):
                    reason = "unverified_device_link"
                if info["target_unique_entry"] != journal.entry or any(
                    key != copy.instance and info["targets"].intersection(other["targets"]) for key, other in instances.items()
                ):
                    reason = "shared_target"
            refs.extend(identity(hass, ref) for ref in sorted(linked))
            if None in refs:
                reason = "missing_identity"
            refs.extend([copy.digest, sorted(copy.explicit), copy.inputs])
        binding = encode([facts, name, refs])
        out[name] = Source(journal.entry, cycle.entity_id, digest(binding), copy, reason, binding=binding)
    return out


def defaults(name: str, source: Source) -> dict[str, Any]:
    item = source.copy
    values = {k: spec.default for k, spec in fields(name).items()}
    if item:
        values.update({k: v for k, v in item.inputs if k in values})
    else:
        for key in ("house_settings", "follow_advice"):
            if key in values:
                values[key] = False
        if name == ROOM:
            values[FOLLOW.name] = True      # a new profile starts with the main room target (#1662)
    if name == SCHEDULE:
        values.update(quiet_hours="22:00-06:00", method="quiet_mode")
    return {"mode": "advise" if item and item.enabled and dict(item.inputs).get("run_mode") == "advise"
            else "off", "values": values}


def materialize(name: str, source: Source, settings: dict[str, Any]) -> FeatureCopy:
    values = settings["values"]
    order = ORDER.default
    follow = False
    night: tuple[tuple[str, Any], ...] = ()
    extra: tuple[tuple[str, Any], ...] = ()
    if not source.copy and name in ORDERED and isinstance(values, dict):
        priority(values)
        values = values.copy()
        order = values.pop(ORDER.name, ORDER.default)
        if name == ROOM:
            follow = values.pop(FOLLOW.name, FOLLOW.default)
            require(type(follow) is bool and room_night.valid(values) and room_day.valid(values), "invalid_preferences")
            require(all(type(values.get(spec.name, False)) is bool for spec in (room_plan.FOLLOW, room_night.READY)), "invalid_preferences")
            extra = tuple((spec.name, chosen) for spec in ROOM_EXTRA if (chosen := values.pop(spec.name, spec.default)) != spec.default)
            night = tuple((spec.name, values.pop(spec.name, spec.default)) for spec in room_night.FIELDS)
    schedule = "off"
    strategy = values.get("strategy") if name == HOT and not source.copy and type(values) is dict else None
    learned = strategy in ("learned", "learned_timing")
    if learned:
        # Validate all existing controls against the corresponding pinned schema.
        # The additional mandate exists only for a newly enrolled native profile.
        values = {**values, "strategy": "extra" if strategy == "learned" else "move"}
    if name in (MILD, SCHEDULE) and not source.copy and type(values) is dict:
        values = values.copy()
        schedule = values.pop(QUIET.name, "off")
        require(hours(schedule) is not None or (name == MILD and schedule == "off"), "invalid_preferences")
        if name == SCHEDULE:
            require(values.get("method") == "quiet_mode", "invalid_preferences")
    require((settings["mode"] in ("off", "advise") or
             (not source.copy and (settings["mode"] == "act" or
                                   (settings["mode"] == "ask" and name != GUARD))))
            and type(values) is dict
            and values.keys() == fields(name).keys(), "invalid_preferences")
    domain = _ARTIFACTS[CATALOG[name]][0]
    copy = source.copy
    inputs = json.loads(encode(dict(copy.inputs))) if copy else {"dcm_sensor": source.sensor}
    inputs.update(values, run_mode="advise")
    if name == CURVE and not copy:
        inputs["reset_offset"] = False
    result = validated(source.entry, copy.instance if copy else f"{domain}.native_{name}",
                       f"daikin_cycle_ml/{_ARTIFACTS[CATALOG[name]][1]}.yaml", CATALOG[name], settings["mode"] != "off", inputs)
    if result is None or (name == CURVE and values["low_amb_lwt"] < values["high_amb_lwt"]):
        raise ValueError("Invalid native settings")
    associated = result.associate(source.entry, "main", frozenset(result.references))
    assert associated is not None
    if order != ORDER.default:
        associated = replace(associated, inputs=(*associated.inputs, (ORDER.name, order)))
    if follow:
        associated = replace(associated, inputs=(*associated.inputs, (FOLLOW.name, True)))
    if dict(night).get(room_night.HOURS.name, "off") != "off":
        associated = replace(associated, inputs=(*associated.inputs, *night))
    if extra:
        associated = replace(associated, inputs=(*associated.inputs, *extra))
    if learned:
        flag = "learned_water" if strategy == "learned" else "learned_timing"
        return replace(associated, inputs=(*associated.inputs, (flag, True)))
    if schedule != "off":
        return replace(associated, feature=name, inputs=(*associated.inputs, (QUIET.name, schedule)))
    return associated


def initial(name: str, src: Source) -> dict[str, Any]:
    item = src.copy
    original = None if not item else {
        "version": item.version, "digest": item.digest, "enabled": item.enabled, "config": src.original,
        "instance": item.instance, "explicit": sorted(item.explicit), "inputs": dict(item.inputs)}
    return {"scope": src.scope, "binding": src.binding, "original": original, "current": defaults(name, src), "previous": None}


def split_schedule(records: dict[str, Any], found: dict[str, Source]) -> bool:
    """Move an old standalone schedule only after its original owner has stopped.

    Preserve the audited revision. A new profile always needs its own review,
    observation period and explicit authorization, even on the same selector.
    """
    prior = records.get(MILD)
    if (not prior or prior["original"] or prior.get("permit") or SCHEDULE in records
            or SCHEDULE not in found or MILD not in found or found[MILD].reason
            or prior["scope"] != found[MILD].scope):
        return False
    old = prior["current"]
    values = old["values"]
    if not hours(values.get(QUIET.name)):
        return False
    src = found[SCHEDULE]
    setting = {"values": dict(values, method="quiet_mode"), "mode": "off" if old["mode"] == "off" else "advise"}
    materialize(SCHEDULE, src, setting)
    records[SCHEDULE] = dict(initial(SCHEDULE, src), current=setting, sensor=src.sensor)
    prior["current"] = {"values": {k: v for k, v in values.items() if k != QUIET.name}, "mode": "off"}
    prior["previous"] = None
    return True


def _profile_snapshot(db: sqlite3.Connection, entry: str) -> dict[str, Any]:
    row = db.execute("SELECT value_json FROM model_state WHERE key=?", (KEY,)).fetchone()
    if not row:
        return {"entry": entry, "profiles": {}, "revision": 0}
    checksum, payload = json.loads(row[0])
    data: dict[str, Any] = json.loads(payload)
    require(digest(payload) == checksum and data["entry"] == entry, "profile_recovery")
    return data


def automatic_spans(rows: Iterable[Iterable[Any]], entry: str) -> dict[str, list[tuple[float, float]]]:
    """#1822: when each authorised function was on Automatic, from the saved revisions
    (value, time) in order of time. A span that still runs has no end."""
    out: dict[str, list[tuple[float, float]]] = {}
    since: dict[str, float] = {}
    for raw, ts in rows:
        checksum, payload = json.loads(raw)
        data = json.loads(payload)
        if digest(payload) != checksum or data["entry"] != entry:
            continue
        on = {name for name, p in data["profiles"].items() if p.get("permit") and p["current"]["mode"] == "act"}
        for name in [*since]:
            if name not in on:
                out.setdefault(name, []).append((since.pop(name), float(ts)))
        for name in on:
            since.setdefault(name, float(ts))
    for name, start in since.items():
        out.setdefault(name, []).append((start, math.inf))
    return out


def _passive(records: dict[str, Any]) -> bool:
    # Permits, binding backfills and schedule migrations need a serialized read.
    if any(item.get("permit") or "binding" not in item for item in records.values()):
        return False
    values = records.get(MILD, {}).get("current", {}).get("values", {})
    return not hours(values.get(QUIET.name))


def store_profiles(db: sqlite3.Connection, data: dict[str, Any]) -> None:
    """Save a new revision and keep the ones before it, inside the caller's transaction."""
    data["revision"] += 1
    payload = encode(data)
    value = encode([digest(payload), payload])
    now = time.time()
    db.execute("INSERT INTO model_state(key,value_json,updated_ts) VALUES(?,?,?)",
               (KEY+".revision."+str(data["revision"]), value, now))
    db.execute("INSERT OR REPLACE INTO model_state(key,value_json,updated_ts) VALUES(?,?,?)",
               (KEY, value, now))


def transact(journal: Journal, found: dict[str, Source], request: dict[str, Any]) -> dict[str, Any]:
    """One per-entry transaction. Keep the initial source and each administrator revision."""
    with closing(sqlite3.connect(journal.path.as_uri()+"?mode=rw", uri=True, timeout=5)) as db, db:
        # Pure native reviews can use a single committed snapshot. Never
        # promote that snapshot to a writer or use it for an enrolled profile.
        data = None
        if request.get("action") in (None, "read_profiles") and not any(src.copy for src in found.values()):
            data = _profile_snapshot(db, journal.entry)
        if data is None or not _passive(data["profiles"]):
            db.execute("BEGIN IMMEDIATE")
            data = _profile_snapshot(db, journal.entry)
        records = data["profiles"]
        changed = False
        for name, src in found.items():
            if src.copy and not src.reason:
                preserve(db, journal.entry, src.scope, src.copy.instance, json.loads(src.original),
                         src.artifact, src.copy.enabled)
                if name not in records:
                    records[name] = initial(name, src)
                    changed = True
            saved = records.get(name)
            if saved and saved["scope"] == src.scope and not src.reason:
                # Earlier beta records only held the digest. Backfill solely on exact agreement.
                if "binding" not in saved:
                    saved["binding"] = src.binding
                    changed = True
                require(saved["binding"] == src.binding, "binding_changed")
        changed = split_schedule(records, found) or changed
        action = request.get("action")
        if action in ("authorize_function", "stop_function"):
            key = request["feature"]
            require(key in records and request["revision"] == data["revision"] and not changed,
                    "stale_preferences")
            record = records[key]
            require(not record["original"] and key != TRIM and record["current"]["mode"] in ("act", "ask"),
                    "native_request_required")
            if action == "authorize_function":
                from .native_fleet import clear_restored
                require(not record.get("permit") and not found[key].reason
                        and found[key].scope == record["scope"] == request["scope"], "binding_changed")
                require(clear_restored(db, key), "legacy_handoff_open")
                record["permit"] = request["_grant"]
            else:
                require(record.get("permit"), "not_enrolled")
                record["permit"]["stopping"] = True
            changed = True
        if action in ("authorize_reserve", "stop_reserve"):
            from .native_reserve import change
            key = request["feature"]
            require(key in records and request["revision"] == data["revision"] and not changed, "stale_preferences")
            change(db, journal.entry, key, records[key], request["_grant"] if action == "authorize_reserve" else None)
            changed = True
        from .native_fleet import finish_stop
        for key, record in records.items():
            if (record.get("permit") or {}).get("stopping") and finish_stop(db, key):
                del record["permit"]
                record["current"]["mode"] = "advise"
                changed = True
        if action == "stop_function":
            changed = split_schedule(records, found) or changed
        if action in ("save_profile", "undo_profile", "reset_profile"):
            key = request.get("feature", "")
            require(key in found and request.get("revision") == data["revision"] and not changed,
                    "stale_preferences")
            src = found[key]
            require(not src.reason and (not src.copy or src.copy.enabled)
                    and src.scope == request.get("scope"), "binding_changed")
            record = records.setdefault(key, initial(key, src))
            if action == "reset_profile":
                require(not record.get("permit"), "stop_unattended_first")
                require(src.scope != record["scope"], "unchanged_binding")
                records[key] = initial(key, src)
                records[key]["current"]["mode"] = "off"
            else:
                require(src.scope == record["scope"], "binding_changed")
                setting = (record["previous"] if action == "undo_profile" else
                           {"mode": request.get("mode"), "values": request.get("values")})
                require(setting is not None, "no_previous_settings")
                require(key != MILD or not isinstance(setting["values"], dict)
                        or setting["values"].get(QUIET.name, "off") == "off", "invalid_preferences")
                if record.get("permit"):
                    from .native_live_settings import admit
                    admit(db, journal.entry, key, record, setting)
                validated_setting = materialize(key, src, setting)
                from .native_live_settings import peak_configured
                # A nonzero per-function limit (or peak sensor) has no native
                # command-specific power proof. Store it for Off/Advice only;
                # saving cannot imply that Ask/Act will enforce it.
                require(src.copy or setting["mode"] in ("off", "advise")
                        or not peak_configured(dict(validated_setting.inputs)), "peak_limit_advice_only")
                record["previous"], record["current"] = record["current"], setting
                record["sensor"] = src.sensor
            changed = True
        if changed:
            store_profiles(db, data)
    return data


def present(found: dict[str, Source], data: dict[str, Any]) -> tuple[dict[str, Any], tuple[FeatureCopy, ...]]:
    from .native_live_settings import live_fields, possible
    rows: dict[str, Any] = {}
    enabled = []
    for name, source in found.items():
        saved = data["profiles"].get(name)
        reason = source.reason
        if saved and not reason and saved["scope"] != source.scope:
            reason = "binding_changed"
        current = saved["current"] if saved else defaults(name, source)
        if source.copy and not source.copy.enabled and not source.reason:
            reason = "original_disabled"
        if saved and not reason and current["mode"] in ("advise", "act", "ask"):
            enabled.append(materialize(name, source, current))
        rows[name] = {"enrolled": bool(saved and saved.get("permit")),
                      "stopping": bool(saved and (saved.get("permit") or {}).get("stopping")),
                      "eligibility": reason or ("verified_settings" if saved else "available"),
                      **current, "scope": source.scope, "reason": reason, "undo": bool(saved and saved["previous"] and (
                          not saved.get("permit") or possible(name, saved, saved["previous"]))),
                      "live": sorted(live_fields(name)) if saved and saved.get("permit") else [],
                      "source": "imported" if saved and saved["original"] else "native",
                      "effective": "off" if reason or not saved else "advise" if current["mode"] in ("act", "ask") else current["mode"],
                      "fields": {k: asdict(v) for k, v in fields(name).items()}}
        if name in ORDERED and not source.copy:
            rows[name]["fields"][ORDER.name] = asdict(ORDER)
            rows[name]["values"] = {ORDER.name: ORDER.default, **current["values"]}
            if name == ROOM:
                for extra in (FOLLOW, *room_night.FIELDS, *ROOM_EXTRA):
                    rows[name]["fields"][extra.name] = asdict(extra)
                    rows[name]["values"].setdefault(extra.name, extra.default)
        if name == HOT and not source.copy:
            spec = rows[name]["fields"]["strategy"]
            spec["choices"] = (*spec["choices"], "learned", "learned_timing")
        if name == SCHEDULE or (name == MILD and hours(current["values"].get(QUIET.name))):
            rows[name]["fields"][QUIET.name] = asdict(QUIET)
            rows[name]["values"] = {QUIET.name: current["values"][QUIET.name], **current["values"]}
    return {"revision": data["revision"], "profiles": rows}, tuple(enabled)


def curve_channels(cycle: State) -> tuple[str, ...]:
    bridge = (cycle.attributes.get("controls") or {}).get("p1p2") or {}
    return tuple(bridge.get(f"curve_1_0{i}", "") for i in range(4))


def curve_values(hass: HomeAssistant, cycle: State, cycles: dict[str, State], now: float) -> tuple[float, ...]:
    """Accept only four fresh measurements from a single mapped main-zone bridge."""
    from .blueprint_support import _num
    from .native_liveness import is_current

    ids = curve_channels(cycle)
    if (not all(ids) or len(set(ids)) != 4 or any(
            set(ids).intersection(curve_channels(other)) for other in cycles.values() if other is not cycle)):
        return ()
    bridge = cycle.attributes["controls"]["p1p2"]
    owner = identity(hass, bridge.get("lwt_offset", ""))
    if not owner or not owner[5] or owner[3] != "mqtt":
        return ()
    readings = []
    for entity in ids:
        state, bound = hass.states.get(entity), identity(hass, entity)
        if (not bound or bound[3:] != owner[3:] or not state or state.attributes.get("unit_of_measurement") != "°C"
                or state.attributes.get("assumed_state") or state.attributes.get("restored")
                or not is_current(hass, state, now) or (v := _num(state.state)) is None):
            return ()
        readings.append(v)
    return tuple(readings)


def notice(hass: HomeAssistant, entry: str, previous: str | None, state: str) -> None:
    from homeassistant.components import persistent_notification

    if previous != state and (state != "ready" or previous in ("deferred", "recovery")):
        messages = {
            "deferred": "Some native settings are deferred. Check source identities and duplicate controls.",
            "recovery": "Native settings could not be verified. Check storage and the installation before editing.",
            "imported": "Advisory settings copied. Original automations retain their existing permissions.",
            "ready": "Native advice settings are available again.",
        }
        persistent_notification.async_create(hass, messages[state], title="Daikin Cycle ML · Native preferences",
                                             notification_id=f"dcm_preferences_{entry}")


def saved_config(config: dict[str, Any], item: FeatureCopy, uid: str) -> str:
    """Accept an exact, uniquely identified HA original with no extra behavior."""
    path = f"daikin_cycle_ml/{item.feature}.yaml"
    if item.feature == CURVE:
        original = (config.get("script") or {}).get(uid)
    else:
        matches = [row for _, row in config_per_platform(config, "automation")
                   if isinstance(row, dict) and row.get("id") == uid]
        original = matches[0] if len(matches) == 1 else None
    if not isinstance(original, dict) or original.keys() - {"id", "alias", "description", "use_blueprint"}:
        return ""
    expected = {"path": path, "input": {k: v for k, v in item.inputs if k in item.explicit}}
    if encode(original.get("use_blueprint")) != encode(expected):
        return ""
    return encode(original)


async def update(journal: Journal, cycle: State, items: tuple[FeatureCopy, ...], instances: dict[str, Any],
                 request: dict[str, Any], *, archive: dict[str, Any] | None = None,
                 active: Callable[[], bool] | None = None
                 ) -> tuple[dict[str, Any], tuple[FeatureCopy, ...]]:
    from . import native_suitability

    entry = journal.hass.config_entries.async_get_entry(journal.entry)
    blocked = native_suitability.unsuitable(entry, cycle.attributes.get("controls")) if entry else {}
    require(request.get("action") != "authorize_function" or request.get("feature") not in blocked, "unsupported_operation")
    found = sources(journal.hass, journal, cycle, items, instances)
    before = found.copy()
    if items:
        config = await async_hass_config_yaml(journal.hass)
        for key, src in before.items():
            if src.copy and not src.reason:
                row = er.async_get(journal.hass).async_get(src.copy.instance)
                original = saved_config(config, src.copy, row.unique_id) if row else ""
                found[key] = replace(src, original=original, artifact=instances[src.copy.instance]["pinned_artifact"],
                                     scope=digest(src.scope + original),
                                     reason="" if original else "saved_source_mismatch")
        # Disk/config reads yielded to HA. Never persist a snapshot that
        # lost its binding before the write transaction even started.
        require(sources(journal.hass, journal, cycle, items, instances) == before, "binding_changed")
    require(active is None or active(), "no_verified_source")
    stored = await journal.hass.async_add_executor_job(transact, journal, found, request)
    require(active is None or active(), "no_verified_source")
    require(sources(journal.hass, journal, cycle, items, instances) == before, "binding_changed")
    if archive is not None:
        archive.update(stored["profiles"])
    return native_suitability.apply(blocked, *present(found, stored))


def score(journal: Journal, scope: str, now: float, observed: float, room: float,
          interval: dict[str, Any] | None, clear: bool) -> dict[str, Any]:
    from .native_decisions import match_interval

    key = KEY + ".forecast"
    with closing(sqlite3.connect(journal.path.as_uri()+"?mode=rw", uri=True, timeout=5)) as db, db:
        db.execute("PRAGMA synchronous = NORMAL")  # #1557: learned data; no disk flush under the write lock
        def prediction() -> tuple[dict[str, Any], bool]:
            row = db.execute("SELECT value_json FROM model_state WHERE key=?", (key,)).fetchone()
            prior = json.loads(row[0]) if row else {}
            result = match_interval(prior, scope, now, observed, room, interval, clear)
            return result, result != prior

        record, changed = prediction()
        if changed:
            db.execute("BEGIN IMMEDIATE")
            record, changed = prediction()
        if changed:
            db.execute("INSERT OR REPLACE INTO model_state(key,value_json,updated_ts) VALUES(?,?,?)",
                       (key, encode(record), now))
    count = record["matched"]
    return {"matched": count, "inside": record["inside"], "missed": record["missed"],
            "midpoint_mae_c": round(record["absolute_error"] / count, 3) if count else None}
