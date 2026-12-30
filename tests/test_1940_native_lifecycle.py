"""Multi-event native lifecycle probes on exact beta; trusted ports + inert HA services."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import replace

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml.native_actions import ORDER, plan
from custom_components.daikin_cycle_ml.native_enrollment import build
from custom_components.daikin_cycle_ml.native_fleet import (
    Evidence,
    Services,
    holding,
    obligations,
    sweep,
)
from custom_components.daikin_cycle_ml.native_journal import Journal
from custom_components.daikin_cycle_ml.native_profiles import (
    CURVE,
    HOT,
    MILD,
    PRICE,
    ROOM,
    SCHEDULE,
    SUN,
    Source,
    defaults,
    transact,
)
from tests.test_1086_fleet import NOW, scenario

CASES_NEW = [
    ("room-cloud", ROOM),
    ("room-esp-switch", ROOM),
    ("mild-hybrid", MILD),
    ("quiet-hybrid", SCHEDULE),
    ("tank-esp", HOT),
    ("tank-p1p2", HOT),
    ("tank-cloud-powerful", HOT),
    ("tank-cloud-schedule", HOT),
    ("solar-cloud", SUN),
    ("solar-p1p2", SUN),
    ("price-cloud", PRICE),
    ("curve-hybrid", CURVE),
]


def conditions(route, name, mode):
    old = MILD if name == SCHEDULE else name
    settings, c = scenario(old, mode, route == "tank-cloud-schedule")
    if name == ROOM:
        settings["follow_main_room_target"] = False
    if route == "room-esp-switch":
        c = replace(
            c,
            backend="espaltherma_v2",
            role="switch",
            targets=("switch.room",),
            readings=("on",),
            stop_only=True,
        )
    if name == SCHEDULE:
        settings.update(method="quiet_mode", quiet_hours="00:00-23:59")
    if route in ("tank-p1p2", "tank-cloud-powerful"):
        backend, role, target, state = (
            ("p1p2", "switch", "switch.water", "off")
            if route == "tank-p1p2"
            else ("onecta", "performance", "water_heater.water", "heat_pump")
        )
        c = replace(
            c,
            backend=backend,
            role=role,
            targets=(target,),
            readings=(state,),
            slot=replace(c.slot, backend=backend, role=role, maximum=56),
            boost_limit_c=56,
            tank_request="tank:extra:one:100:3600",
        )
    if route == "solar-p1p2":
        c = replace(
            c,
            backend="p1p2",
            targets=("climate.offset",),
            slot=replace(c.slot, backend="p1p2", bridge_budget=100),
        )
    return settings, c


class Port:
    def __init__(self, hass, database, route, feature, mode="act"):
        self.hass = hass
        self.feature = feature
        self.now = NOW
        self.calls = []
        self.offers = []
        self.journal = Journal(hass, database, "one")
        self.source = Source("one", "sensor.cycle", "scope", None)
        self.sources = {feature: self.source}
        p, c = conditions(route, feature, mode)
        value = defaults(feature, self.source)["values"] | {
            k: v for k, v in p.items() if k in defaults(feature, self.source)["values"]
        }
        # Fresh native setting and exact transactional internal authorization
        # stand in for the already-qualified administrator/field adapter. No
        # assertion here claims this fixture qualifies a real installation.
        if feature == ROOM:
            from custom_components.daikin_cycle_ml.native_profiles import FOLLOW

            value[FOLLOW.name] = False
        with closing(sqlite3.connect(database)) as db, db:
            db.execute(
                "CREATE TABLE model_state(key TEXT PRIMARY KEY,value_json TEXT,updated_ts REAL)"
            )
        profile = transact(
            self.journal,
            self.sources,
            {
                "action": "save_profile",
                "feature": feature,
                "scope": "scope",
                "revision": 0,
                "mode": mode,
                "values": value,
            },
        )
        profile = transact(
            self.journal,
            self.sources,
            {
                "action": "authorize_function",
                "feature": feature,
                "scope": "scope",
                "revision": profile["revision"],
                "_grant": {"binding": "unit-a", "user": "mock-admin", "stopping": False},
            },
        )
        item = build("one", feature, profile["profiles"][feature])
        self.item = replace(item, zone="main")
        self.initial = c.readings
        self.profile_rows = {name: {"source": "native", "reason": ""} for name in ORDER}
        self.profile_rows[feature]["scope"] = "scope"
        self.live = Evidence(
            "one",
            "scope",
            "unit-a",
            item.instance,
            mode,
            "standalone",
            c,
            references=item.references,
            qualified=True,
            rollout=True,
            continuity=True,
            exclusive=True,
            drained=True,
            independent=True,
            permitted=True,
            reserve=100,
            generation=1,
        )
        self.transport = Services(hass, self.read, self.no_edit, self.offer)
        self.expected = plan(self.item, c, self.now)
        assert self.expected, (route, dict(item.inputs), c)

    def read(self):
        return self.live

    async def no_edit(self, *args):
        raise AssertionError("no legacy writer in native fixture")

    async def legacy(self, *args):
        raise AssertionError("no legacy writes")

    def offer(self, ticket, change, returning):
        self.offers.append((ticket, change, returning))

    async def send(self, service, payload):
        domain, action = service.split(".")
        recorder = async_mock_service(self.hass, domain, action)
        await self.transport.send(service, payload)
        assert len(recorder) == 1
        self.calls.append((service, payload))

    async def run(self, **changes):
        self.live = replace(self.live, **changes)
        # Each scan reopens a journal handle from the same real SQLite file.
        return (
            await sweep(replace(self.journal), self.profile_rows, {self.feature: self}, self.now)
        )[self.feature]

    def report(self, values=None, *, dt=1, advance=True, stamp=None):
        self.now += dt
        c = self.live.conditions
        self.live = replace(
            self.live,
            generation=self.live.generation + int(advance),
            conditions=replace(
                c,
                frame=replace(c.frame, observed=self.now if stamp is None else stamp),
                readings=c.readings if values is None else tuple(values),
            ),
        )

    def values_after(self, change):
        vs = list(self.live.conditions.readings)
        vs[self.live.conditions.targets.index(change.entity)] = change.after
        return vs

    def profile(self, action=None):
        current = transact(self.journal, self.sources, {})
        return (
            current
            if action is None
            else transact(
                self.journal,
                self.sources,
                {"action": action, "feature": self.feature, "revision": current["revision"]},
            )
        )

    def own(self):
        return holding(self.journal).get(self.feature, False)


@pytest.mark.parametrize("route,feature", CASES_NEW, ids=[x[0] for x in CASES_NEW])
async def test_native_bound_lifecycle_rejects_stale_then_restores_exactly(
    hass, tmp_path, route, feature
):
    site = await hass.async_add_executor_job(Port, hass, tmp_path / "native.db", route, feature)
    step = site.expected[0]
    # The field adapter is initially fresh but permission/evidence/original
    # ownership may each disappear before dispatch.
    for gate in ("qualified", "rollout", "continuity", "exclusive", "independent"):
        assert await site.run(**{gate: False}) == "unqualified"
        site.live = replace(site.live, **{gate: True})
    assert await site.run(permitted=False) == "protected"
    assert not site.calls and not await hass.async_add_executor_job(site.own)
    assert await site.run(permitted=True) == "sending"
    assert site.calls == [step.service(False)]
    assert await hass.async_add_executor_job(site.own)
    sent = site.now
    # A cached baseline or equal-valued sample predating dispatch must not
    # promote; no duplicate command when scans/reopens happen.
    site.report(site.values_after(step), advance=False)
    assert await site.run() == "waiting_readback"
    site.report(site.values_after(step), stamp=sent)
    assert await site.run() == "waiting_readback"
    assert len(site.calls) == 1
    site.report(site.values_after(step))
    assert await site.run() == "confirmed"
    # The old ownership cannot be transferred to a different device or a
    # fallback backend during a partially confirmed command sequence.
    assert await site.run(device="foreign-unit") == "authority_changed"
    assert len(site.calls) == 1 and await hass.async_add_executor_job(site.own)
    site.live = replace(site.live, device="unit-a")
    # Admin Stop is durably pending; no permit removal ahead of actual restore.
    profile = await hass.async_add_executor_job(site.profile, "stop_function")
    assert profile["profiles"][feature]["permit"]["stopping"]
    assert (
        await site.run(rollback=True, stopping=True, reserve=0, permitted=False) == "return_reserve"
    )
    assert len(site.calls) == 1 and await hass.async_add_executor_job(site.own)
    assert await site.run(reserve=100) == "returning"
    assert site.calls == [step.service(False), step.service(True)]
    sent = site.now
    # Even physical value equality after a lost response isn't sufficient if
    # it comes from the same qualified report or an old observation.
    site.report(site.initial, advance=False)
    assert await site.run() == "waiting_readback"
    site.report(site.initial, stamp=sent)
    assert await site.run() == "waiting_readback"
    assert await hass.async_add_executor_job(site.own)
    site.report(site.initial)
    assert await site.run() == "confirmed"
    assert len(site.calls) == 2
    assert not await hass.async_add_executor_job(site.own)
    closed = await hass.async_add_executor_job(site.profile)
    assert "permit" not in closed["profiles"][feature]
    assert closed["profiles"][feature]["current"]["mode"] == "advise"
    assert await hass.async_add_executor_job(obligations, site.journal) == {}


@pytest.mark.parametrize(
    "route,feature",
    [
        ("room-cloud", ROOM),
        ("tank-esp", HOT),
        ("tank-cloud-schedule", HOT),
        ("solar-p1p2", SUN),
        ("quiet-hybrid", SCHEDULE),
    ],
)
async def test_manual_takeover_during_hold_never_auto_restores_foreign_value(
    hass, tmp_path, route, feature
):
    site = await hass.async_add_executor_job(Port, hass, tmp_path / "native.db", route, feature)
    step = site.expected[0]
    assert await site.run() == "sending"
    site.report(site.values_after(step))
    assert await site.run() == "confirmed"
    # The user physically selects a new value (or modifies the cloud schedule).
    # It is neither the old original nor the commanded value.
    edited = list(site.live.conditions.readings)
    edited[site.live.conditions.targets.index(step.entity)] = (
        "manual-value"
        if isinstance(step.after, str)
        else 42
        if isinstance(step.after, (float, int))
        else {"operator": "changed"}
    )
    site.report(edited)
    assert await site.run() == "manual_takeover"
    assert await hass.async_add_executor_job(site.own)
    assert len(site.calls) == 1
    saved = await hass.async_add_executor_job(site.profile, "stop_function")
    assert saved["profiles"][feature]["permit"]["stopping"]
    site.report(edited)
    assert await site.run(rollback=True, stopping=True) == "recovery_required"
    # An unavailable connection and then rebound target never writes the old original.
    assert await site.run(independent=False) == "unqualified"
    assert await site.run(independent=True, device="foreign-unit") == "authority_changed"
    assert len(site.calls) == 1
    # A local user restores the original; a new qualified observation permits
    # reconciliation, not a DCM device write. It must keep the original until then.
    site.report(site.initial)
    assert await site.run(device="unit-a") == "stopped"
    assert len(site.calls) == 1
    closed = await hass.async_add_executor_job(site.profile)
    assert "permit" not in closed["profiles"][feature]
    assert closed["profiles"][feature]["current"]["mode"] == "advise"
