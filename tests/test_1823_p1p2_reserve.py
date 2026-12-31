"""#1823: P1/P2 as an authorised reserve for heating on/off when Onecta is unavailable."""
from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from contextlib import closing

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml import native_pairing as np
from custom_components.daikin_cycle_ml import native_reserve as reserve
from custom_components.daikin_cycle_ml.native_fleet import PREFIX
from custom_components.daikin_cycle_ml.native_profiles import HOT, KEY
from tests.test_1086_live_provider import blueprint, real_reload  # noqa: F401
from tests.test_1538_self_confirmed_heating import unit  # noqa: F401

pytestmark = [blueprint.HASS, pytest.mark.usefixtures("real_reload")]


def rows(s, key):
    with closing(sqlite3.connect(s.runtime.journal.path)) as db:
        row = db.execute("SELECT value_json FROM model_state WHERE key=?", (key,)).fetchone()
    return json.loads(json.loads(row[0])[1]) if row else None


def permit(s):
    return rows(s, KEY)["profiles"][s.name].get("permit")


def state(s):
    return rows(s, PREFIX + s.name)


@pytest.fixture
async def spare(hass, unit, hass_admin_user, monkeypatch):  # noqa: F811
    """Heating was just switched off through Onecta. A connected P1/P2 bridge controls the same heat pump."""
    s, devices, registry = unit, dr.async_get(hass), er.async_get(hass)
    # A refresh in the background may not write the real reading over the one of this fixture.
    monkeypatch.setattr(s.coordinator, "async_update_listeners", lambda: None)
    mqtt = hass.config_entries.async_get_entry(registry.async_get(s.bit).config_entry_id)

    def role(group, domain, uid, name, value):
        device = devices.async_get_or_create(config_entry_id=mqtt.entry_id, model="P1P2MQTT_bridge",
                                             identifiers={("mqtt", f"fixture_{group}")})
        entity = registry.async_get_or_create(domain, "mqtt", f"P1P2MQTT_fixture_{uid}", config_entry=mqtt,
                                              device_id=device.id, suggested_object_id=name).entity_id
        hass.states.async_set(entity, value)
        return entity

    s.budget = role("Bridge", "number", "S8_Write_Budget_8", "spare_budget", "100")
    s.switch = role("Mode", "switch", "S0_Altherma_On_0", "altherma_on", "on")
    pick = dict(backend="p1p2", operation="space_heating", target=s.switch, feedback=s.bit)
    offered = await np.administer(hass, s.entry, hass_admin_user.id, {"action": "review", **pick})
    await np.administer(hass, s.entry, hass_admin_user.id, {"action": "confirm", **pick, "same_physical_pump": True,
                                                            "review_token": offered["review_token"]})
    s.on = async_mock_service(hass, "switch", "turn_on")
    s.off = async_mock_service(hass, "switch", "turn_off")

    async def both(cloud, pump, bridge=None, tick=2):
        for entity, value in ((s.switch, bridge or pump), (s.budget, "100")):
            hass.states.async_set(entity, value, force_update=True)
        return await s.scan(cloud, pump, tick)

    async def ask(action, **extra):
        view = await s.command("read_profiles")
        row = view["profiles"][s.name]
        return await s.command(action, feature=s.name, scope=row["scope"], revision=view["revision"], **extra)

    async def info():
        await s.scan(tick=0)                    # the fixture's own source reading, as after every refresh
        return (await s.command("read_profiles"))["profiles"][s.name]["function"].get("reserve")

    async def allow():
        await ask("authorize_reserve", ticket=(await info())["ticket"], same_physical_pump=True)
        await both(None, None, hass.states.get(s.switch).state)

    s.both, s.ask, s.info, s.allow = both, ask, info, allow
    assert await both("off", "off", tick=40) in ("confirmed", "holding")
    return s


async def outage(s, minutes=11):
    """Onecta stops answering. The bridge and the heat pump keep reporting."""
    for _ in range(minutes):
        outcome = await s.both("unavailable", "off", tick=60)
    return outcome


async def test_without_the_second_permission_nothing_changes(spare):
    s = spare
    assert (await s.info())["state"] == "off"
    assert await outage(s) == "target_offline"
    assert "reserve" not in permit(s) and state(s)["changes"][0]["entity"] == s.climate
    assert not s.on and not s.off and len(s.calls) == 1


async def test_p1p2_turns_heating_on_again_that_onecta_turned_off(spare):
    s = spare
    ticket = (await s.info())["ticket"]
    assert (await s.info())["ticket"] == ticket                                     # a refresh keeps the question
    for refused, wrong in (("review_required", dict(ticket=ticket)),
                           ("stale_proposal", dict(ticket="0" * 32, same_physical_pump=True))):
        with pytest.raises(AssertionError, match=refused):
            await s.ask("authorize_reserve", **wrong)
    await s.allow()
    assert (await s.info())["state"] == "on"
    before = state(s)
    assert await outage(s, 9) == "target_offline"                                   # a short silence is no reason
    assert state(s) == before
    assert await outage(s, 3) == "holding"
    after = state(s)
    # One change, now on the bridge, with the times it already had.
    assert after["changes"] == [dict(entity=s.switch, before="on", after="off", operation="switch", attribute="", undo="")]
    assert {k: after[k] for k in ("held_since", "sent", "until", "count")} == {
        k: before[k] for k in ("held_since", "sent", "until", "count")}
    assert (await s.info())["state"] == "active" and s.runtime.status["function_backends"][s.name] == "p1p2"
    line = next(row for row in s.runtime.notifications.view() if row.get("action") == "reserve_on")
    assert (line["feature"], line["via"], line["command"]) == (s.name, "p1p2", "not_sent")
    assert not s.on and not s.off
    # Onecta answers again while heating is still off: the change stays where it is.
    for _ in range(35):
        await s.both("off", "off", tick=60)
    assert permit(s)["binding"] == permit(s)["reserve"]["spare"]["binding"]
    s.auto.update(outdoor_c=1, running=False, safe_to_adjust=False)
    await s.both("off", "off")
    assert len(s.on) == 1 and len(s.calls) == 1                                     # through P1/P2 only
    await s.both("heat", "on", tick=30)
    s.auto.update(outdoor_c=12, room_c=19)
    for _ in range(35):
        await s.both("heat", "on", tick=60)
    assert permit(s)["binding"] == permit(s)["reserve"]["main"]["binding"]
    assert [row["action"] for row in s.runtime.notifications.view() if row.get("action", "").startswith("reserve")] == [
        "reserve_off", "reserve_on"]
    assert not state(s)["changes"] and len(s.on) == 1 and len(s.calls) == 1 and not s.off


async def test_withdrawing_goes_back_at_once(spare):
    s = spare
    await s.allow()
    await outage(s, 12)
    await s.ask("stop_reserve")
    assert "reserve" not in permit(s) and state(s)["changes"][0]["entity"] == s.climate
    assert await s.both("off", "off") == "holding"
    with pytest.raises(AssertionError, match="not_enrolled"):
        await s.ask("stop_reserve")
    await s.allow()
    await s.ask("stop_reserve")                                                     # not in use: nothing to move
    assert "reserve" not in permit(s) and not s.on and not s.off


async def test_stop_brings_heating_back_while_onecta_is_gone(spare):
    s = spare
    await s.allow()
    await outage(s, 3)
    await s.ask("stop_function")
    await outage(s, 10)
    assert len(s.on) == 1 and len(s.calls) == 1
    for _ in range(4):
        await s.both("unavailable", "on", tick=30)
    assert permit(s) is None and rows(s, KEY)["profiles"][s.name]["current"]["mode"] == "advise"


async def test_an_interrupted_takeover_moves_nothing(spare, monkeypatch):
    s = spare
    await s.allow()
    before = permit(s), state(s)

    def broken(*_):
        raise ValueError("power cut")

    with monkeypatch.context() as patch:
        patch.setattr(reserve, "store_profiles", broken)
        await outage(s, 12)
        assert (permit(s), state(s)) == before
    await outage(s, 1)
    assert state(s)["changes"][0]["entity"] == s.switch and not s.on and not s.off


async def test_a_removed_p1p2_connection_takes_nothing_over(hass, spare):
    s = spare
    await s.allow()
    er.async_get(hass).async_remove(s.switch)
    await outage(s, 12)
    assert state(s)["changes"][0]["entity"] == s.climate


def test_a_function_without_a_change_yet():
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE model_state (key TEXT PRIMARY KEY, value_json TEXT, updated_ts REAL)")
        record = {"scope": "s", "permit": {"binding": "a"}}
        reserve.move(db, "one", HOT, record, dict(binding="b", backend="p1p2", role="switch", target="switch.x"))
        assert record["permit"]["binding"] == "b"


async def test_no_takeover_without_a_heat_pump_that_confirms(spare):
    s = spare
    await s.allow()
    for _ in range(12):
        await s.both("unavailable", "off", "on", tick=60)                            # the bridge says something else
    assert state(s)["changes"][0]["entity"] == s.climate and not s.on and not s.off


async def test_the_reserve_fails_as_well(spare):
    s = spare
    await s.allow()
    await outage(s, 12)
    for _ in range(12):                                                             # now the bridge is gone, Onecta is back
        await s.both("off", "off", "unavailable", tick=60)
    assert state(s)["changes"][0]["entity"] == s.climate and not s.on and not s.off


async def test_a_stop_that_was_lost_with_onecta(hass, spare):
    s = spare
    await s.allow()
    raw = state(s)
    raw.update(count=0, pending=1, held_since=0)
    with closing(sqlite3.connect(s.runtime.journal.path)) as db, db:
        text = reserve.encode(raw)
        db.execute("UPDATE model_state SET value_json=? WHERE key=?",
                   (reserve.encode([reserve.digest(text), text]), PREFIX + s.name))
    s.auto["room_c"] = 19
    for _ in range(12):
        await s.both("unavailable", "on", tick=60)
    assert permit(s)["binding"] == permit(s)["reserve"]["spare"]["binding"]
    assert not state(s)["changes"] and not state(s)["pending"] and not s.on and not s.off


async def test_the_card_says_why_it_cannot_be_allowed(hass, spare):
    s = spare
    await s.both("off", "off", "unavailable")
    assert await s.info() == {"state": "off", "reason": "target_offline"}
    er.async_get(hass).async_remove(s.switch)
    await s.scan("off", "off")
    assert await s.info() is None


def test_only_heating_off_moves():
    with pytest.raises(reserve.Blocked):
        reserve._step({"role": "switch", "target": "switch.x"}, {"after": 45})


async def test_stop_change_and_authorize_keep_everything_learned(spare):
    """Stop, other values, save and permission again: no measurement, model or observation day is lost."""
    s, moment = spare, int(time.time())
    def seed():
        with closing(sqlite3.connect(s.runtime.journal.path)) as db:
            # Reserve the write transaction before reading schema; do not
            # block the event loop while a scheduled WAL writer finishes.
            db.execute("BEGIN IMMEDIATE")
            tables = [t for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
            for table in tables:                    # one learned row in every table of the real database
                if table == "model_state":
                    continue
                columns = db.execute(f"PRAGMA table_info({table})").fetchall()
                # A recent moment: the normal clean-up removes tank samples by age.
                values = [moment if name == "ts" else 1 if any(k in (kind or "").upper() for k in ("INT", "REAL")) else f"kept-{name}"
                          for _, name, kind, *_ in columns]
                db.execute("PRAGMA ignore_check_constraints=ON")
                db.execute(f"INSERT OR REPLACE INTO {table} VALUES ({','.join('?' * len(columns))})", values)
            # The last two say that the one training after an old migration is done: it does not run in between.
            for key in ("baseline_state", "kmeans_state", "adaptive_thresholds", "post_v1124_retrain_v1125", "post_v1124_baseline_v1125"):
                db.execute("INSERT OR REPLACE INTO model_state(key,value_json,updated_ts) VALUES(?,?,?)", (key, json.dumps({"n": 30, "last_ok_ts": moment}), 1))
            db.commit()
        return tables

    tables = await asyncio.to_thread(seed)

    def content():
        with closing(sqlite3.connect(s.runtime.journal.path)) as db:
            found = {t: set(db.execute(f"SELECT * FROM {t}").fetchall()) for t in tables if t != "model_state"}
            found["model_state"] = set(db.execute("SELECT key FROM model_state").fetchall())
            found["models"] = set(db.execute("SELECT key,value_json FROM model_state WHERE updated_ts=1").fetchall())
        return found

    learned, days = content(), s.runtime.status["function_progress"][s.name]
    assert len(tables) > 10 and all(learned.values()) and days["advise_days"] == 14
    await s.ask("stop_function")
    for _ in range(4):
        await s.both("heat", "on", tick=30)
    assert permit(s) is None
    await s.scan(tick=0)
    view = await s.command("read_profiles")
    row = view["profiles"][s.name]
    assert row["mode"] == "advise"                                  # choose Automatic again when saving
    await s.command("save_profile", feature=s.name, scope=row["scope"], revision=view["revision"], mode="act",
                    values={**row["values"], "hysteresis": 0.7})
    for _ in range(4):
        await s.both("heat", "on", tick=30)
    await s.scan(tick=0)
    view = await s.command("read_profiles")         # one reading: a scan after it may renew the ticket
    row = view["profiles"][s.name]
    await s.command("authorize_function", feature=s.name, scope=row["scope"], revision=view["revision"], ticket=row["function"]["ticket"])
    await s.both("heat", "on", tick=30)
    assert permit(s) and rows(s, KEY)["profiles"][s.name]["current"]["values"]["hysteresis"] == 0.7
    after, now = content(), s.runtime.status["function_progress"][s.name]
    assert not {k: v - after[k] for k, v in learned.items() if v - after[k]}
    assert now["advise_days"] >= days["advise_days"] and now["progress"]["since"] == days["progress"]["since"]
