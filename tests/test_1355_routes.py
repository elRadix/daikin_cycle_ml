"""Exercise native and imported route contracts with isolated HA services and real journals."""
from contextlib import closing
from dataclasses import replace
from pathlib import Path
import sqlite3

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml.native_acceptance import route_cycles
from custom_components.daikin_cycle_ml.native_enrollment import build
from custom_components.daikin_cycle_ml.native_profiles import Source, defaults, transact
from custom_components.daikin_cycle_ml.native_actions import supported
from tests.test_1086_fleet import CURVE, HOT, MILD, PRICE, ROOM, SUN, Evidence, Installation, Journal, inventory, make, scenario

ROUTES = [
    *((ROOM, backend, role) for backend in ("onecta", "p1p2", "espaltherma_v2")
      for role in ("climate", "switch")),
    (MILD, "p1p2", "quiet_mode"),
    (CURVE, "p1p2", "curve"),
    (HOT, "onecta", "performance"),
    (HOT, "onecta", "schedule"),
    (HOT, "espaltherma_v2", "target"),
    (HOT, "p1p2", "switch"),
    *((name, backend, role) for name in (SUN, PRICE)
      for backend, role in (("onecta", "offset"), ("onecta", "room"), ("p1p2", "offset"))),
]


class Standalone(Installation):
    async def send(self, service, payload):
        assert self.live.legacy == "standalone"
        log = async_mock_service(self.hass, *service.split("."))
        await self.adapter.send(service, payload)
        assert len(log) == 1
        self.calls.append((service, payload))


async def standalone_site(hass, tmp_path, name, role, mode, *, existing=None, basis="dynamic", strategy="extra"):
    # The published curve script never supported Ask. Do not invent a YAML
    # input or promote it to Act. Build the separate native profile instead.
    _, conditions = scenario(name, mode, role == "schedule")
    journal = existing or Journal(hass, tmp_path / "standalone.db", "one")

    def initialize():
        if name == CURVE and mode == "ask":
            path = "daikin_cycle_ml/p1p2_curve_sync.yaml"
            raw = (Path("blueprints/script") / path).read_bytes()
            assert inventory("one", "script.original", path, raw, True, {"run_mode":"ask"}) is None
        if not existing:
            with closing(sqlite3.connect(journal.path)) as db:
                db.execute("CREATE TABLE model_state(key TEXT PRIMARY KEY,value_json TEXT,updated_ts REAL)")
        source = Source("one", "sensor.cycle", "scope", None)
        found = {name: source}
        values = defaults(name, source)["values"]
        if name == HOT:
            values["strategy"] = "move" if role == "schedule" and strategy == "extra" else strategy
        revision = transact(journal, {}, {})["revision"]
        transact(journal, found, dict(action="save_profile", revision=revision, feature=name, scope="scope",
                                      mode=mode, values=values))
        saved = transact(journal, found, dict(action="authorize_function", revision=revision+1, feature=name,
                                              scope="scope", _grant=dict(binding="hp", stopping=False, basis=basis)))
        return build("one", name, saved["profiles"][name])

    item = await hass.async_add_executor_job(initialize)
    live = Evidence("one", "scope", "hp", item.instance, mode, "standalone", conditions,
                    references=item.references, qualified=True, rollout=True, continuity=True, exclusive=True,
                    drained=True, independent=True, permitted=True, reserve=100, generation=1)
    site = Standalone(hass, journal, item, {}, live)
    site.profiles[name] = dict(source="native", reason="")
    return site


def route_conditions(s, name, backend, role):
    c = replace(s.live.conditions, backend=backend, role=role)
    if name == ROOM and role == "switch":
        c = replace(c, targets=("switch.hp",), readings=("on",))
    if name == HOT and role in ("switch", "performance"):
        target, initial = ("switch.tank", "off") if role == "switch" else ("water_heater.tank", "heat_pump")
        c = replace(c, targets=(target,), readings=(initial,), tank_request="tank:one:two:three",
                    boost_limit_c=60, slot=replace(c.slot, backend=backend, role=role, bridge_budget=100))
    if name in (SUN, PRICE) and (role == "room" or backend == "p1p2"):
        room = role == "room"
        c = replace(c, targets=("climate.hp",), readings=(20 if room else 0,),
                    slot=replace(c.slot, backend=backend, role=role, bridge_budget=100, current=20 if room else 0,
                                 minimum=15 if room else -10, maximum=26 if room else 10))
    return c


@pytest.mark.parametrize("timeout", [None, "sending", "returning", "native"], ids=["confirmed", "lost-command-readback", "lost-return-readback", "native-profile"])
@pytest.mark.parametrize("mode", ["ask", "act"])
@pytest.mark.parametrize("name,backend,role", ROUTES)
async def test_route(hass, tmp_path, name, backend, role, mode, timeout):
    settings = {"control_mode":role} if name == ROOM else {}
    standalone = timeout == "native" or (name == CURVE and mode == "ask")
    s = (await standalone_site(hass, tmp_path, name, role, mode) if standalone else
         await make(hass, tmp_path, name, mode=mode, settings=settings, move=role == "schedule"))
    c = route_conditions(s, name, backend, role)
    if standalone and name == ROOM and role == "switch":
        # A fresh climate profile cannot silently acquire a switch route.
        assert not supported(s.item, c)
        assert await s.run(conditions=c) == "unsupported_mapping"
        assert not s.calls and not s.history
        return
    assert supported(s.item, c)
    assert not supported(s.item, replace(c, backend="espaltherma_v1"))
    s.live = replace(s.live, conditions=c)
    assert await s.run(independent=False) == "unqualified"
    assert not s.history and not s.calls
    s.live = replace(s.live, independent=True, meter_pin="test-route")
    if not standalone:
        await s.start()
    steps = 4 if name == CURVE else 1
    for rollback in (False, True):
        for _ in range(steps):
            response = await s.run(rollback=rollback)
            if mode == "ask":
                assert response.startswith("ask:")
                assert await s.run(approved=response[4:], approved_at=s.now-31) == response
                response = await s.run(approved_at=s.now)
            assert response == ("returning" if rollback else "sending")
            assert await s.run() == "waiting_readback"
            if response == timeout:
                # The frame refreshes but the independent device generation
                # does not. Reopen SQLite on every scan, including late feedback.
                assert len(s.calls) == (steps + 1 if rollback else 1)
                sent, edits = list(s.calls), list(s.history)
                s.now += 120
                assert await s.run() == "waiting_readback"
                s.now += 1
                assert await s.run() == "unqualified"
                stale = s.live.conditions
                refreshed = replace(stale, frame=replace(stale.frame, observed=s.now))
                assert await s.run(conditions=refreshed) == "readback_timeout"
                s.observe()
                assert await s.run() == "recovery_required"
                assert await s.run(rollback=True, stopping=True) == "recovery_required"
                assert s.calls == sent and s.history == edits
                return
            s.observe()
            assert await s.run(meter_at=s.now) == "confirmed"
    assert await hass.async_add_executor_job(route_cycles, s.journal, name, s.live, 0) == 1
    assert s.live.conditions.readings == c.readings
    assert len(s.calls) == 2*steps
    if standalone:
        assert await s.run() == "stopped"
        assert not s.history
    else:
        assert await s.run() == "enabling"
        assert await s.run() == "restored"
