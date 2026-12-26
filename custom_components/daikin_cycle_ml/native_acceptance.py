"""Read-only field decisions. No decision here grants a runtime capability."""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing
from typing import Any

from .native_autonomy import Mandate, scope
from .native_device import SOURCES, refresh, verify_trim
from .native_execution import FEATURE
from .native_fleet import PREFIX, Evidence, record
from .native_journal import Journal, Record, digest, encode
from .native_managed import Managed
from .native_profiles import HOT
from .native_provider import Provider, require
from .native_savings import attribute
from .native_savings import cycles as saved_cycles

HISTORY = "native.field.cycles.1"
DRILLS = ("override", "outage", "restart", "stop", "stale")
PHASES = ["disabling", "native", "deleting", "removed", "recreating", "handback_pending", "enabling", "restored"]


def history(journal: Journal, pin: str, event: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """One bounded private record per installation. A changed pin starts a new series."""
    mode = "rw" if event else "ro"
    with closing(sqlite3.connect(journal.path.as_uri()+"?mode="+mode, uri=True, timeout=5)) as db, db:
        if event:
            db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT value_json FROM model_state WHERE key=?", (HISTORY,)).fetchone()
        events: list[dict[str, Any]] = []
        if row:
            checksum, raw = json.loads(row[0])
            entry, key, saved = json.loads(raw)
            require(digest(raw) == checksum and entry == journal.entry, "invalid_history")
            if key == pin:
                events = saved
        if event and all(e["revision"] != event["revision"] for e in events):
            events = [*events[-9:], event]
            raw = encode([journal.entry, pin, events])
            db.execute("INSERT OR REPLACE INTO model_state(key,value_json,updated_ts) VALUES(?,?,?)",
                       (HISTORY, encode([digest(raw), raw]), time.time()))
        return events


async def completed(runtime: Any, previous: Record) -> None:
    """Only a confirmed signed return can contribute a completed cycle."""
    field = runtime.live.field
    site = runtime.provider
    mandate = Mandate.load(previous) if previous.autonomy else None
    if not (mandate.signed if mandate else getattr(site, "signed_trial", False)):
        return
    command = json.loads(previous.command)
    current = field.samples.get(FEATURE)
    if current is None:
        # A rejected report removed the sample. Record the gap, keep reconciling.
        field.audit_failed = True
        return
    sample = current.report
    event = dict(revision=previous.revision, measured=sample.measured, before=command["before"],
                 applied_at=command.get("applied_at"), proposal=command.get("id"),
                 requested=command["wanted"], restored=sample.readings[0], unit=command["unit"],
                 unattended=bool(mandate and mandate.ask is None))
    # Field reporting must never prevent equipment reconciliation or handback.
    try:
        await runtime.hass.async_add_executor_job(history, runtime.journal, field.pins[FEATURE][1], event)
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error):
        field.audit_failed = True


def recovery(journal: Journal, name: str, live: Evidence) -> dict[str, Any]:
    """Cross-check the archive and the ordered, route-bound fleet audit."""
    _, archive, state = record(journal, name, live)
    require(state.phase == "restored" and not state.pending and not state.changes, "pending")
    with closing(sqlite3.connect(journal.path.as_uri()+"?mode=ro", uri=True, timeout=5)) as db:
        rows = db.execute("SELECT value_json,updated_ts FROM model_state WHERE key GLOB ? ORDER BY rowid",
                          (PREFIX+name+".audit.*",))
        phases = []
        stamps = []
        revision = 0
        for raw, stamp in rows:
            checksum, data = json.loads(raw)
            # Legacy rows still support recovery. Without the policy fingerprint
            # they cannot qualify an installation for future removal.
            binding, phase, seq, policy = json.loads(data)
            require(digest(data) == checksum and state.binding == binding and revision < seq
                    and policy and policy == live.meter_pin, "invalid_audit")
            phases.append(phase)
            stamps.append(stamp)
            revision = seq
        require(phases == PHASES and stamps == sorted(stamps) and revision == state.revision, "missing_recreation")
    return dict(archive=archive, started=stamps[0], restored=stamps[-1])


def decision(missing: list[str], **facts: Any) -> dict[str, Any]:
    return dict(status="NO-GO" if missing else "GO", missing=missing, **facts)


def current(runtime: Any, name: str, binding: str, pins: dict[str, Any]) -> tuple[Any, float, float]:
    field = runtime.live.field
    sample = field.samples.get(name)
    require(sample and sample.repeated and field.pins.get(name, (None,))[0] == binding, "reports")
    pin = pins[binding]
    report = sample.report
    auth = report.authority
    since = pin.get("field_since")
    expires = min(auth.expires, report.measured+120, report.received+120)
    require(type(since) in (int, float) and 0 < since <= report.measured <= time.time() < expires
            and report.received >= since and auth.binding == binding and auth.generation == runtime.generation
            and auth.entry == runtime.entry.entry_id and report.permitted and not report.rollback
            and not report.release, "invalid_window")
    return sample, since, expires


def route_cycles(journal: Journal, name: str, live: Evidence, since: float) -> int:
    """Count complete non-overlapping cycles for one exact route and mode."""
    _, _, state = record(journal, name, live)
    expected = {"standalone": "standalone", "disabled": "native", "absent": "removed", "enabled": "restored"}
    require(state.phase == expected.get(live.legacy) and not state.pending and not state.changes
            and not state.count and live.permitted and live.drained and not live.stopping, "pending")
    proposals = set()
    for event in saved_cycles(journal, name, live.meter_pin):
        if (event.get("complete") is True and event.get("mode") == live.mode
                and event["binding"] == state.binding and event["measured"]
                and since <= event["applied_at"] < event["measured"] <= live.meter_at):
            proposals.add(event["proposal"])
            since = event["measured"]
    return len(proposals)


async def review(runtime: Any) -> dict[str, Any]:
    """Report each configured route separately. Absence, ambiguity and errors fail closed."""
    require(runtime.current(), "runtime_offline")
    field = runtime.live.field
    pins = await refresh(runtime)
    snapshots = field.samples.copy()
    owners = field.owners.copy()
    result: dict[str, Any] = {backend: dict(supervised=decision(["route"]), autonomous=decision(["route"]),
                                           removal=decision(["owner"]), originals={}) for backend in SOURCES}
    run = runtime.hass.async_add_executor_job
    route = field.trim
    if route:
        group = result[route.backend]
        try:
            row = await runtime.journal.read()
            require(not field.audit_failed and row and row.phase in ("active", "shadow", "restored") and not row.command
                    and not runtime.status.get("recovery_pending") and not runtime.inhibit, "pending")
            _, since, expires = current(runtime, FEATURE, route.binding, pins)
            site = Provider(runtime, row, "", route.sensors[0], standby=True)
            require(scope(site) == route.binding and (row.native or runtime.hass.states.is_state(
                site.selected.automation_id, "off" if row.phase == "active" else "on")), "changed")
            site.measure()
            report = verify_trim(site)
            events = await run(history, runtime.journal, field.pins[FEATURE][1])
            events = [e for e in events if e.get("proposal") and e.get("applied_at")
                      and since <= e["applied_at"] < e["measured"] <= report.measured
                      and e["before"] == e["restored"] and e["before"] != e["requested"]]
            if getattr(report, "meter_windows", ()):
                group["attribution"] = {FEATURE: attribute(events, list(report.meter_windows), report.measured)}
            cycles = len({e["proposal"] for e in events if e["unattended"]})
            missing = [k for k in DRILLS if dict(report.drills).get(k, 0) < since]
            if site.mode.value != "act":
                missing.append("act")
            if cycles < 2:
                missing.append("cycles")
            group.update(supervised=decision([], measured=report.measured, expires=expires, reserve=report.reserve,
                                             equipment="equipment" in pins[route.binding],
                                             reading=report.readings[0], unit=site.route.limits.unit.value),
                         autonomous=decision(missing, cycles=cycles, events=events, expires=expires,
                                             drills=dict(report.drills)))
        except (ValueError, KeyError, TypeError, AttributeError, OSError, sqlite3.Error) as exc:
            reason = str(exc) if str(exc) in ("pending", "reports", "invalid_window", "readiness_or_override",
                                               "heating_protection", "write_budget", "waiting_for_independent_report") else "changed"
            group.update(supervised=decision([reason]), autonomous=decision([reason]))
    # Keep attribution independent from all qualification decisions.
    for name, route in list(runtime.live.routes.items()):
        if route.backend in result and name in field.pins:
            # Evidence is deliberately separate from write authorization and
            # Comfort Trim readiness. Never export instance IDs or policy data.
            trials = result[route.backend].setdefault("trials", {})
            try:
                sample, since, expires = current(runtime, name, route.binding, pins)
                live = runtime.live.adapters[name].read()
                require(live.device == route.binding and live.meter_pin == field.pins[name][1]
                        and live.meter_at == sample.report.measured, "changed")
                count = await run(route_cycles, runtime.journal, name, live, since)
                drills = dict(sample.report.drills)
                gaps = [k for k in DRILLS if drills.get(k, 0) < since]
                trials[name] = dict(mode=live.mode, cycles=count, missing=gaps, expires=expires,
                                    equipment="equipment" in pins[route.binding])
            except (ValueError, KeyError, TypeError, AttributeError, OSError, sqlite3.Error):
                trials[name] = dict(missing=["pending"])
        if getattr(getattr(field.samples.get(name), "report", None), "meter_windows", ()):
            try:
                sample, since, _ = current(runtime, name, route.binding, pins)
                records = await run(saved_cycles, runtime.journal, name, field.pins[name][1])
                result[route.backend].setdefault("attribution", {})[name] = attribute(
                    [e for e in records if e["applied_at"] >= since],
                    list(sample.report.meter_windows), sample.report.measured,
                    native_route=(route.binding, sample.report.authority.mode), hot_water=name == HOT)
            except (ValueError, KeyError, TypeError, OSError, sqlite3.Error):
                pass
        if route.backend not in result or (field.roles.get(name) or ("",))[0].startswith("native."):
            continue
        originals = result[route.backend]["originals"]
        try:
            sample, since, expires = current(runtime, name, route.binding, pins)
            owner = sample.owner
            require(owner and owner is field.owners.get(route.binding) and sample.report.authority.retirement,
                    "owner")
            live = runtime.live.adapters[name].read()
            require(live.device == route.binding and live.legacy == "enabled" and live.permitted
                    and not live.rollback and live.drained, "pending")
            proof = await run(recovery, runtime.journal, name, live)
            archive = proof["archive"]
            editor = Managed(owner, live.entry, live.instance, live.scope, encode(archive["original"]), archive["digest"])
            require(not editor.pending() and editor.snapshot().state == "enabled"
                    and since <= proof["started"] <= proof["restored"] <= sample.report.measured and owner is field.owners.get(route.binding), "owner")
            missing = [] if dict(sample.report.drills).get("edit_refused", 0) >= proof["restored"] else ["edit_refused"]
            originals[name] = decision(missing, restored=proof["restored"], expires=expires)
        except (ValueError, KeyError, TypeError, AttributeError, OSError, sqlite3.Error) as exc:
            originals[name] = decision([str(exc) if str(exc) in ("reports", "owner", "invalid_window") else "recovery"])
    # Disk reads can outlive a policy change. Discard the whole snapshot
    # rather than reporting results under a different inventory or sample.
    require(await refresh(runtime) == pins and snapshots == field.samples
            and owners == field.owners, "field_changed")
    checked = time.time()
    for group in result.values():
        originals = group["originals"]
        for trial in group.get("trials", {}).values():
            if trial.get("expires", checked+1) <= checked:
                trial.clear()
                trial["missing"] = ["invalid_window"]
        # Journal reads for this or another route may outlive the sample.
        for item in (group["supervised"], group["autonomous"], *originals.values()):
            if "expires" in item and item["expires"] <= checked:
                item.update(decision(["invalid_window"]))
        if originals:
            reasons = sorted({reason for item in originals.values() for reason in item["missing"]})
            group["removal"] = decision(reasons, expires=min(item.get("expires", 0) for item in originals.values()))
    require(runtime.current(), "runtime_offline")
    return dict(entry=runtime.entry.entry_id, checked=checked, backends=result)
