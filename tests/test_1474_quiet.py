"""Independent native schedule, including upgrades with pending selector ownership."""
from dataclasses import replace
from types import SimpleNamespace
import sqlite3

import pytest

from custom_components.daikin_cycle_ml.native_actions import plan, supported
from custom_components.daikin_cycle_ml.native_coordination import coupled
from custom_components.daikin_cycle_ml.native_enrollment import grant
from custom_components.daikin_cycle_ml.native_journal import digest, encode
from custom_components.daikin_cycle_ml.native_profiles import (
    KEY, MILD, ROOM, SCHEDULE, Source, defaults, initial, materialize, present, split_schedule, transact,
)
from custom_components.daikin_cycle_ml.native_provider import Blocked
from custom_components.daikin_cycle_ml.native_routes import channels
from tests.test_1086_fleet import scenario
from tests.test_1086_profiles import decide, native


def test_native_schedule_is_separate_and_defaults_off():
    sources = {key: Source("one", "sensor.cycle", key, None) for key in (MILD, SCHEDULE)}
    view = present(sources, {"revision": 0, "profiles": {}})[0]["profiles"]
    assert view[SCHEDULE]["mode"] == "off"
    assert view[SCHEDULE]["values"]["quiet_hours"] == "22:00-06:00"
    assert "quiet_hours" not in view[MILD]["fields"]
    for bad in ({"quiet_hours": "off"}, {"quiet_hours": "12:00-12:00"}, {"method": "switch"}):
        with pytest.raises(Blocked, match="invalid_preferences"):
            native(SCHEDULE, **bad)
    item = native(SCHEDULE, quiet_hours="01:00-06:00")
    assert item.feature == SCHEDULE and item.instance != native(MILD).instance
    cycle = SimpleNamespace(attributes={"controls": {"p1p2": {"quiet_mode": "select.quiet"}}})
    assert channels(item, cycle, None) == ("p1p2", "quiet_mode", ("select.quiet",))
    for backend in ("onecta", "espaltherma_v2"):
        cycle.attributes["controls"] = {backend: {"quiet_mode": "select.quiet"}}
        with pytest.raises(Blocked):
            channels(item, cycle, None)
    _, state = scenario(MILD, "act", False)
    assert supported(item, state)
    assert not supported(item, replace(state, split_hybrid=False))
    assert not supported(item, replace(state, backend="onecta"))
    assert not plan(item, replace(state, frame=replace(state.frame, defrost=True)), 100)
    assert decide(item)["decisions"][SCHEDULE] in ("quiet_window", "keep_native")
    assert coupled(SCHEDULE, ROOM) and coupled(SCHEDULE, MILD) and not coupled(SCHEDULE, SCHEDULE)


@pytest.mark.parametrize("peer", [MILD, SCHEDULE])
def test_review_cannot_authorize_a_second_selector_owner(peer):
    name = SCHEDULE if peer == MILD else MILD
    runtime = SimpleNamespace(function_reviews={name: dict(ticket="t", revision=3, until=1e15, binding="binding")},
                              current=lambda: True, transfer=None, function_ports={}, enrolled={peer},
                              live=SimpleNamespace(adapters={}, routes={}))
    with pytest.raises(Blocked, match="resource_in_use"):
        grant(runtime, dict(feature=name, revision=3, ticket="t"), "user")


@pytest.mark.parametrize("mode", ["off", "advise", "act"])
def test_split_requires_fresh_consent_after_stop(tmp_path, mode):
    journal = SimpleNamespace(entry="one", path=tmp_path / "old.db")
    found = {name: Source("one", "sensor.cycle", name, None) for name in (MILD, SCHEDULE)}
    old = initial(MILD, found[MILD])
    old["current"]["values"]["quiet_hours"] = "21:30-05:45"
    old["current"]["mode"] = mode
    old["sensor"] = "sensor.cycle"
    if mode == "act":
        old["permit"] = {"user": "admin", "stopping": False}
    payload = encode(dict(entry="one", revision=5, profiles={MILD: old}))
    db = sqlite3.connect(journal.path)
    with db:
        db.execute("CREATE TABLE model_state (key TEXT PRIMARY KEY,value_json TEXT,updated_ts REAL)")
        db.execute("INSERT INTO model_state VALUES(?,?,0)", (KEY, encode([digest(payload), payload])))
    db.close()
    current = transact(journal, found, {})
    if mode == "act":
        assert SCHEDULE not in current["profiles"] and current["revision"] == 5
        assert present(found, current)[0]["profiles"][MILD]["values"]["quiet_hours"] == "21:30-05:45"
        current = transact(journal, found, dict(feature=MILD, action="stop_function", revision=5))
    assert current["revision"] == 6 and transact(journal, found, {}) == current
    rows = current["profiles"]
    assert rows[MILD]["current"]["mode"] == "off" and "permit" not in rows[MILD]
    assert "quiet_hours" not in rows[MILD]["current"]["values"]
    assert rows[SCHEDULE]["current"]["mode"] == ("off" if mode == "off" else "advise")
    assert rows[SCHEDULE]["current"]["values"]["quiet_hours"] == "21:30-05:45"
    assert "permit" not in rows[SCHEDULE] and rows[SCHEDULE]["scope"] == SCHEDULE
    assert not split_schedule(rows, found)
    with pytest.raises(Blocked, match="invalid_preferences"):
        transact(journal, found, dict(action="save_profile", feature=MILD, scope=MILD, revision=6,
                 values=dict(defaults(MILD, found[MILD])["values"], quiet_hours="21:30-05:45"), mode="act"))
