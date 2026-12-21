"""Receive independent gateway observations. The relay has no enrollment authority."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import voluptuous as vol
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from homeassistant.components.websocket_api.connection import ActiveConnection
from homeassistant.components.websocket_api.decorators import async_response, require_admin, websocket_command
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .native_execution import FEATURE
from .native_field import Authority, Report
from .native_journal import digest, encode
from .native_ownership import isolate
from .native_p1p2_receipts import SKEW
from .native_provider import Blocked, require
from .native_routes import Route, observe, raw_observation

COMMAND = f"{DOMAIN}/native_device"
SOURCES = {"p1p2": "bus_receive", "espaltherma_v2": "ram_readback", "onecta": "gateway_poll"}
FLAGS = {"exclusive", "permitted", "disinfection_clear", "settled", "release", "rollback"}


def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate_field")
    return obj


def policy(path: str) -> dict[str, Any]:
    try:
        with Path(path).open("rb") as stream:
            raw = stream.read(65537)
        data = json.loads(raw, object_pairs_hook=unique)
        require(len(raw) <= 65536 and isinstance(data, dict), "invalid_policy")
        encode(data)
        return dict(data)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError):
        return {"invalid": True}


async def refresh(runtime: Any) -> dict[str, Any]:
    """Invalidate live samples on local policy removal, replacement or read error."""
    field = runtime.live.field
    path = runtime.hass.config.path("daikin_cycle_ml_field.json")
    pins: dict[str, Any] = await runtime.hass.async_add_executor_job(policy, path)
    pins = isolate(pins, runtime.entry.entry_id)
    for name, (binding, fingerprint) in list(field.pins.items()):
        if digest(encode(pins.get(binding))) != fingerprint:
            field.detach(name)
    return pins


def context(runtime: Any, name: str, route: Route) -> dict[str, Any]:
    instance, mode = runtime.live.field.roles[name]
    require(runtime.current() and route.backend in SOURCES and mode in ("act", "ask")
            and name not in runtime.live.field.sources, "route_unavailable")
    return dict(version=1, entry=runtime.entry.entry_id, feature=name, binding=route.binding,
                instance=instance, mode=mode, backend=route.backend, role=route.role,
                targets=list(route.targets), sensors=list(route.sensors), source=SOURCES[route.backend])


def unpack(route: Route, rows: list[Any]) -> tuple[Any, ...]:
    values = []
    for target, row in zip(route.targets, rows, strict=True):
        unit, value = row
        if route.role in ("offset", "room", "target", "curve"):
            offset = route.role == "offset" or (route.role == "curve" and target.startswith("climate."))
            require(unit == ("K" if offset else "°C") and type(value) in (float, int), "invalid_measurement")
            value = float(value)
        else:
            require(unit == "state" and isinstance(value, (str, dict)), "invalid_state")
        values.append(value)
    return tuple(values)


def discover_trim(site: Any, binding: str) -> None:
    field = site.runtime.live.field
    role = "target" if site.backend == "espaltherma_v2" else "offset"
    from .native_provider import ReviewedRoute

    if isinstance(site.route, ReviewedRoute):
        assert site.route.budget
        field.trim = Route(site.backend, role, (site.target,), (site.route.feedback.entity,),
                           site.route.budget.entity, binding, True, site.route.review_binding)
    else:
        field.trim = Route(site.backend, role, (site.target,), (site.route.feedback.entity,), "", binding)
    field.roles[FEATURE] = site.selected.automation_id, site.mode.value


async def enroll_trim(site: Any, binding: str) -> bool:
    from .native_fleet import obligations
    from .native_profiles import HOT

    runtime = site.runtime
    phases = await runtime.hass.async_add_executor_job(obligations, runtime.journal)
    require(phases.get(HOT) not in ("readback_pending", "return_pending", "recovery"), "hot_water_pending")
    pins = await refresh(runtime)
    require("invalid" not in pins, "invalid_policy")
    site.verify()
    signed = binding in pins or FEATURE in runtime.live.field.measured
    from .native_provider import ReviewedRoute

    require(not isinstance(site.route, ReviewedRoute) or signed, "waiting_for_independent_report")
    if signed:
        discover_trim(site, binding)
        verify_trim(site)
    return signed


def verify_trim(site: Any, after: float = 0, *, confirmed_return: bool = False) -> Report:
    """A signed mandate also requires current, independent evidence at each effect."""
    field = site.runtime.live.field
    sample = field.samples.get(FEATURE)
    require(sample and sample.repeated and FEATURE in field.pins, "waiting_for_independent_report")
    report: Report = sample.report
    now = time.time()
    values, observed = observe(site.hass, field.trim, now)
    reserve = 0 if confirmed_return else 1 if after else 2
    require(report.authority.binding == field.trim.binding and report.authority.mode == site.mode.value
            and report.permitted and report.reserve >= reserve
            and (after or not (report.release or report.rollback))
            and now < report.authority.expires and 0 <= now-report.measured < 120
            and report.measured > after and observed == report.received and encode(values) == sample.values,
            "waiting_for_independent_report")
    return report


def ingest(runtime: Any, name: str, msg: dict[str, Any], pins: dict[str, Any]) -> dict[str, Any]:
    field = runtime.live.field
    route = field.trim if name == FEATURE else runtime.live.routes[name]
    scope = context(runtime, name, route)
    _, observed = observe(runtime.hass, route, time.time())
    channel = dict(scope=scope, generation=runtime.generation, observed=observed)
    if "packet" not in msg:
        return channel

    pin = pins.get(route.binding)
    require(isinstance(pin, dict) and encode(pin["scope"]) == encode(scope), "untrusted_route")
    assert isinstance(pin, dict)
    raw = msg["packet"].encode("utf-8")
    key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(pin["public_key"]))
    key.verify(bytes.fromhex(msg["signature"]), b"DCM-device-v1\0" + raw)
    packet = json.loads(raw, object_pairs_hook=unique)
    require(encode(packet["channel"]) == encode(channel), "wrong_channel")
    sequence = packet["sequence"]
    require(type(sequence) is int and sequence > field.high.get(name, 0), "replayed_report")
    # The gateway and HA's receiver see the same bus frames at slightly
    # different moments. A signed packet that names a different offset or
    # budget frame than HA's latest receipt is "not caught up yet", not a
    # contradiction: refuse it without invalidating the current sample, as
    # the gateway itself does (#1464).
    if (receipt := raw_observation(runtime.hass, route, time.time())) is not None:
        require(packet.get("measured") == receipt.offset.measured and observed == receipt.offset.measured
                and type(packet.get("reserve")) is int and packet["reserve"] == receipt.budget.value,
                "p1p2_signed_receipt_mismatch")
    # A newer authenticated contradiction must invalidate the previous authorization.
    try:
        # A mode command cannot encode a temperature. Only a fresh, signed
        # report of the device-enforced boost limit can bound such a request.
        limit = packet.pop("boost_limit_c", None)
        require(limit is None or (name == "smart_hot_water" and route.role in ("switch", "performance")
                                  and type(limit) in (float, int) and 0 < limit <= 90), "invalid_boost_limit")
        windows = packet.pop("meter_windows", [])
        require(isinstance(windows, list) and len(windows) <= 24 and all(isinstance(w, dict) for w in windows),
                "invalid_meter_windows")
        # Optional paired inventory. A partial upgrade or a signed discrepancy
        # invalidates the preceding observation, even if the entity IDs persist.
        if "equipment" in pin or "equipment" in packet:
            identity = packet.pop("equipment", None)
            require(isinstance(identity, dict) and set(identity) == {"model", "firmware", "zone"}
                    and identity["zone"] == "main" and identity == pin.get("equipment")
                    and all(isinstance(v, str) and 0 < len(v) <= 96 and v == v.strip() for v in identity.values()),
                    "equipment_changed")
        drills = packet.pop("drills", {})
        require(isinstance(drills, dict) and set(drills) <= {"override", "outage", "restart", "stop", "stale", "edit_refused"}
                and all(type(t) in (float, int) and 0 < t <= packet["measured"] for t in drills.values()),
                "invalid_drills")
        require(set(packet) == FLAGS | {"channel", "sequence", "measured", "rows", "reserve",
                                        "curve_request", "last_sync", "cached"}
                and packet["cached"] is False and all(type(packet[k]) is bool for k in FLAGS),
                "invalid_report")
        measured = packet["measured"]
        require(type(measured) in (float, int) and -SKEW <= time.time()-measured <= 120
                and measured > field.measured.get(name, 0), "stale_measurement")
        field.measured[name] = measured
        require(type(pin["expires"]) in (int, float) and type(pin["reserve"]) is int
                and type(packet["reserve"]) is int and type(packet["last_sync"]) in (int, float)
                and 0 <= packet["last_sync"] <= measured and isinstance(packet["curve_request"], str)
                and (route.backend != "espaltherma_v2" or pin.get("ram_only") is True), "invalid_limits")
        auth = Authority(scope["entry"], runtime.generation, route.binding, scope["instance"], scope["mode"],
                         pin["expires"], pin["continuity"], pin["independent"], pin["local_restore"],
                         pin["rollout"], ram_only=pin.get("ram_only") is True,
                         split_hybrid=pin.get("split_hybrid") is True, retirement=pin.get("retirement") is True)
        report = Report(auth, sequence, observed, route.sensors, unpack(route, packet["rows"]),
                        meter_windows=tuple(windows), boost_limit_c=limit, reserve=min(pin["reserve"], packet["reserve"]), measured=measured, drills=tuple(drills.items()),
                        curve_request=packet["curve_request"], last_sync=packet["last_sync"],
                        **{k: packet[k] for k in FLAGS})
        field.pins[name] = route.binding, digest(encode(pin))
        runtime.field_report(name, report, field.owners.get(route.binding))
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
        field.high[name] = sequence
        field.samples.pop(name, None)
        raise
    return {"received": sequence}


@websocket_command({
    vol.Required("type"): COMMAND,
    vol.Required("entry_id"): vol.All(str, vol.Length(min=1, max=128)),
    vol.Required("feature"): vol.All(str, vol.Length(min=1, max=128)),
    vol.Inclusive("packet", "signed"): vol.All(str, vol.Length(max=32768)),
    vol.Inclusive("signature", "signed"): vol.All(str, vol.Length(min=128, max=128)),
})
@require_admin
@async_response
async def device(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    try:
        entry = hass.config_entries.async_get_entry(msg["entry_id"])
        require(entry and entry.domain == DOMAIN and connection.user.is_active, "unknown_installation")
        assert entry
        runtime = entry.runtime_data.control.native
        async with runtime.lock:
            result = ingest(runtime, msg["feature"], msg, await refresh(runtime))
    except Blocked as exc:
        connection.send_error(msg["id"], "device_blocked", str(exc))
    except (InvalidSignature, ValueError, KeyError, AttributeError, TypeError, OverflowError, RecursionError):
        connection.send_error(msg["id"], "device_blocked", "invalid_device_report")
    else:
        connection.send_result(msg["id"], result)
