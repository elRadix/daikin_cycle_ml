"""#653 step 6. Read only the selected Onecta room, then test actual plan and signals."""

import datetime as dt
import json
import shutil
import subprocess
from dataclasses import replace
from types import SimpleNamespace

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import blueprint_support as bp
from custom_components.daikin_cycle_ml import onecta_heating as oh
from custom_components.daikin_cycle_ml import plan_input_watch
from custom_components.daikin_cycle_ml.engine import heating_schedule as hs
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from tests.test_652_day_plan import DAY, HOURS, TZ, _inp, dp
from tests.test_652_plan_builder import NOON
from tests.test_652_planner_card import FILES, FRONT, _node, _states, _text
from tests.test_native_cards_responsive import _playwright

ROOM = "climate.living"
SELECT = "select.program"
LABEL = "User defined 1"
KEY = "scheduleHeatingRT1"
OPTIONS = {"room_setpoint_entity": ROOM}


def response(actions=None, *, label=LABEL, key=KEY):
    # Contract replay from daikin_onecta 6.2.4 at 3a54f66, test_climate.py
    # and tests/fixtures/nomodel_id.json. Only two public schedule facts
    # per day. HA ids are local test doubles, not an installed device.
    if actions is None:
        actions = {day: {"08:00:00": {"roomTemperature": 21}, "22:00:00": {"roomTemperature": 19}}
                   for day in hs.DAYS}
    table = {key: {"name": {"value": label}, "meta": {"isReadOnly": True}, "actions": actions}}
    return {ROOM: {"schedules": {"heating": table}}}


def parsed(raw, label=LABEL):
    return hs.parse(raw, ROOM, label, NOON, TZ)


def test_use_only_the_unique_heating_schedule():
    program = parsed(response())
    assert program.block(NOON) == {"block": "comfort", "target_c": 21, "until": NOON + 36000}
    assert program.block(NOON + 36000) == {"block": "eco", "target_c": 19, "until": NOON + 72000}
    assert program.block(NOON + 72000)["target_c"] == 21
    assert program.block(0) == program.block(NOON + 30 * 86400) == {"block": "unknown"}
    assert parsed(response(label="undefined"), KEY) == program
    assert parsed(response(), "off") is None
    assert parsed(response(key="scheduleHeatingMode1")) is None
    assert parsed({"climate.other": response()[ROOM]}) is None
    assert parsed({ROOM: {"schedules": {"cooling": response()[ROOM]["schedules"]["heating"]}}}) is None
    duplicate = response()
    heating = duplicate[ROOM]["schedules"]["heating"]
    heating["scheduleHeatingRT2"] = heating[KEY]
    assert parsed(duplicate) is None
    assert parsed({**response(), "climate.other": duplicate[ROOM]}) == program
    assert not program.permits("preheat", NOON + 71999, NOON + 73000)
    assert not program.permits("solar_boost", NOON, NOON + 36001)
    assert program.permits("solar_boost", NOON, NOON + 36000)
    assert program.permits("coast", NOON + 36000, NOON + 72000)


@pytest.mark.parametrize("bad", [
    {}, {"other": {}}, {"monday": []}, {"monday": {"25:00:00": {"roomTemperature": 20}}},
    {"monday": {"10:00:00": {"roomTemperature": 20, "onOffMode": "off"}}},
    *[{"monday": {"10:00:00": {"roomTemperature": value}}} for value in (True, "eco", None, 100, float("nan"))],
])
def test_bad_definition_is_not_a_comfort_block(bad):
    assert parsed(response(bad)) is None


@pytest.mark.parametrize("day", [dt.date(2026, 3, 29), dt.date(2026, 10, 25)])
def test_dst_gap_or_fold_abstains_until_next_clear_action(day):
    raw = response({"sunday": {"02:30:00": {"roomTemperature": 21}, "05:00:00": {"roomTemperature": 18}}})
    at_four = dt.datetime.combine(day, dt.time(4), TZ).timestamp()
    schedule = hs.parse(raw, ROOM, LABEL, at_four, TZ)
    assert schedule.block(at_four) == {"block": "unknown"}
    assert schedule.block(at_four + 3600)["block"] == "eco"


def register(hass, *, foreign=False):
    entry = MockConfigEntry(domain=oh.PLATFORM)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    for domain, uid, entity, key, state in (
        ("climate", "roomTemperature", ROOM, "room_temperature", "heat"),
        ("select", "schedule", SELECT, "schedule", LABEL),
        ("select", "tank", "select.tank", "schedule", "Hot water"),
    ):
        device = dr.async_get(hass).async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={(oh.PLATFORM, "second" if foreign and domain == "select" else "one")})
        unique = "fake_dhw_schedule" if uid == "tank" else "fake_climateControl_" + uid
        reg = registry.async_get_or_create(domain, oh.PLATFORM, unique, config_entry=entry,
                                           device_id=device.id, translation_key=key,
                                           suggested_object_id=entity.split(".")[1])
        assert reg.entity_id == entity
        hass.states.async_set(entity, state, {"temperature": 21})


def reader(hass, calls, *, change=False, error=None):
    async def read(call):
        calls.append(dict(call.data))
        if change:
            hass.states.async_set(SELECT, "Other")
        if error:
            raise error
        return response()

    hass.services.async_register(oh.PLATFORM, oh.READ, read, supports_response=SupportsResponse.ONLY)


async def test_no_inferred_zone_or_cross_device(hass):
    c = SimpleNamespace(hass=hass, options=OPTIONS)
    assert oh.zone(hass, c) is None
    assert await oh.async_read(hass, c, NOON) is None
    register(hass, foreign=True)
    assert oh.zone(hass, c) is None
    assert oh.live(c, NOON) is None
    assert oh.zone(hass, SimpleNamespace(options={})) is None


async def test_no_selection_or_wrong_role(hass):
    register(hass)
    c = SimpleNamespace(hass=hass, options=OPTIONS)
    assert {SELECT, ROOM} <= plan_input_watch._tracked_entities(hass, c)
    assert "select.tank" not in plan_input_watch._tracked_entities(hass, c)
    assert oh.live(c, NOON).block(NOON)["block"] == "unknown"
    hass.states.async_set(SELECT, "off")
    assert await oh.async_read(hass, c, NOON) is None and oh.live(c, NOON) is None
    hass.states.async_set(ROOM, "heat", {"hvac_modes": ["heat", "dry"]})
    assert oh.zone(hass, c) is None
    er.async_get(hass).async_remove(SELECT)
    assert oh.zone(hass, c) is None


async def test_read_expires_and_cannot_follow_a_changed_zone(hass):
    await hass.config.async_set_time_zone("Europe/Brussels")
    register(hass)
    c = SimpleNamespace(hass=hass, options=OPTIONS)
    calls = []
    assert (await oh.async_read(hass, c, NOON)).schedule is None
    reader(hass, calls)
    c._heating_schedule = await oh.async_read(hass, c, NOON)
    assert calls == [{"entity_id": ROOM}]
    assert oh.live(c, NOON).block(NOON)["target_c"] == 21
    for ts in (NOON - 1, NOON + oh.MAX_AGE + 1):
        assert oh.live(c, ts).block(ts) == {"block": "unknown"}
    hass.states.async_set(SELECT, "unavailable")
    assert oh.live(c, NOON).block(NOON) == {"block": "unknown"}
    assert (await oh.async_read(hass, c, NOON)).schedule is None
    assert len(calls) == 1
    hass.states.async_set(SELECT, LABEL)
    reader(hass, calls, change=True)
    assert (await oh.async_read(hass, c, NOON)).schedule is None
    reader(hass, calls, error=HomeAssistantError("private"))
    assert (await oh.async_read(hass, c, NOON)).schedule is None
    er.async_get(hass).async_remove(SELECT)
    assert (await oh.async_read(hass, c, NOON)).schedule is None


def solar(start, end):
    return {"ok": True, "start": start, "end": end, "extra_k": 1, "boost_kwh": 2,
            "heat_kwh": 6, "window_spare_kwh": 3}


def test_planner_withholds_conflicting_trajectory_and_preserves_dhw():
    start = HOURS[10]
    blocked = hs.Schedule((), 0)
    inp = _inp(solar_plan=solar(start, start + 3600))
    plan = dp.build(day=DAY, tz=TZ, now=start, inp=inp)
    guarded = dp.build(day=DAY, tz=TZ, now=start, inp={**inp, "heating_schedule": blocked})
    assert plan["house"]["ok"] and not guarded["house"]["ok"]
    assert guarded["house"]["reason"] == guarded["solar_plan_reason"] == "heating_schedule"
    assert not guarded["hp_plan"] and not guarded["room_plan"]
    assert not any(a["kind"] in ("preheat", "coast", "solar_boost") for a in guarded["actions"])
    assert guarded["next"]["kind"] == "dhw_reheat"
    assert guarded["saving_cost"] == guarded["next"]["saving_cost"]
    assert guarded["tank_plan"] == plan["tank_plan"]


async def test_blueprint_signals_recheck_the_block_at_use_time(hass, monkeypatch):
    register(hass)
    now = NOON
    monkeypatch.setattr(bp, "time", SimpleNamespace(time=lambda: now))
    current = oh.Snapshot(oh.zone(hass, SimpleNamespace(options=OPTIONS)), now, parsed(response()))
    c = SimpleNamespace(hass=hass, options=OPTIONS, _heating_schedule=current)
    s = SimpleNamespace(state="running", mode="heating", cycle_start_ts=now - 3600, attrs={})
    c.solar_plan = {"plan": solar(now, now + 300)}
    assert bp.live_flags(s, c)["solar_boost"]["want"] is True
    assert bp.live_flags(s, c)["safe_to_adjust"] is True
    now += 36000
    c._heating_schedule = replace(current, fetched=now)
    c.solar_plan = {"plan": solar(now, now + 300)}
    live = bp.live_flags(s, c)
    assert live["heating_schedule"]["block"] == "eco"
    assert not live["safe_to_adjust"] and not live["solar_boost"]["want"]
    assert live["solar_boost"]["reason"] == "heating_schedule"
    c.solar_plan = {}
    c.day_plan = {"house": {"ok": True}, "actions": [{"kind": "preheat", "start": now, "end": now + 300}]}
    assert bp.live_flags(s, c)["price_shift"]["want"] is None
    c.day_plan["actions"][0]["kind"] = "coast"
    assert bp.live_flags(s, c)["price_shift"]["want"] == "coast"
    shift = {"window": c.day_plan["actions"][0], "reason": "solar"}
    oh.protect(hs.Schedule((), 0), {"boost": None}, shift)
    assert shift["reason"] == "solar" and shift["window"] is None


def test_unconfigured_has_no_effect():
    assert oh.live(SimpleNamespace(options={}), NOON) is None


async def setup_card(hass, monkeypatch):
    register(hass)
    calls = []
    reader(hass, calls)

    async def configure(coordinator):
        coordinator.options.update(OPTIONS)

    base = await _states(hass, monkeypatch, savings=False, hook=configure)
    assert calls == [{"entity_id": ROOM}]
    pid = next(k for k, v in base["entities"].items() if v["translation_key"] == "plan")
    zone = base["states"][pid]["attributes"]["heating_schedule"]
    assert zone == {"block": "comfort", "target_c": 21, "until": NOON + 36000, "expires": NOON + 1200}
    assert base["states"][pid]["attributes"]["house"]["reason"] == "heating_schedule"
    assert LABEL not in json.dumps(zone) and ROOM not in json.dumps(zone)
    return base


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
async def test_planner_sensor_and_card(hass, monkeypatch):
    base = await setup_card(hass, monkeypatch)
    cases = {lang: {**base, "lang": lang, "clock": NOON} for lang in ("en", "nl", "fr", "it")}
    cases["expired"] = {**base, "lang": "en", "clock": NOON + 1201}
    out = _node(cases)["cases"]
    for lang in cases:
        for tab in ("today", "plan"):
            html = out[lang]["html"][tab]
            assert html.count("data-heating-schedule") == 1
            assert "cannot keep the room" not in html and "ne peut pas maintenir" not in html
            text = _text(html.split("data-heating-schedule")[1].split("</div>")[0])
            assert "Onecta" in text
            if lang == "expired":
                assert "unavailable" in text and "21" not in text
            else:
                assert "21 °C" in text and "22:00" in text


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
async def test_mobile_heating_note_in_both_tabs(hass, monkeypatch, tmp_path):
    base = await setup_card(hass, monkeypatch)
    code = r"""
const {chromium} = require("playwright"), fs = require("node:fs"), assert = require("node:assert/strict");
const d = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch();
  try {
    const p = await b.newPage({viewport: {width: 340, height: 900}, timezoneId: "UTC"});
    await p.clock.setFixedTime(new Date(d.now * 1000));
    await p.setContent("<style>ha-card{display:block} body{margin:0;font-family:sans-serif}</style>");
    for (const f of d.files) await p.addScriptTag({content:fs.readFileSync(f,"utf8")});
    await p.evaluate(d => {
      const card = document.createElement("daikin-planner-card");
      document.body.appendChild(card);
      card.setConfig({});
      card.hass = { ...d, locale:{language:"fr"}, user:{is_admin:false}, callWS:async()=>({}) };
    }, d);
    const note = p.locator("[data-heating-schedule]");
    await p.locator('.dp-more[data-tab="plan"]').click();       // #1828: with the details of Today
    await p.locator("daikin-planner-card").evaluate(el => el.shadowRoot.querySelectorAll("details").forEach(d => { d.open = true; }));
    await note.waitFor({timeout:5000});
    assert.match(await note.innerText(), /Confort.*21 °C.*22:00/);
    assert(await note.evaluate(el => el.scrollWidth <= el.clientWidth && el.getBoundingClientRect().right <= innerWidth));
    await p.screenshot({path:d.screenshot});
    assert.equal(await note.count(), 1);
    assert(await note.isVisible());
  } finally { await b.close(); }
})().catch(err=>{console.error(err);process.exit(1)});
"""
    proc = subprocess.run(["node", "-e", code], input=json.dumps({
        **base, "files": [str(FRONT / f) for f in FILES], "now": NOON, "screenshot": str(tmp_path / "heating.png"),
    }), capture_output=True, text=True, timeout=60, check=False)
    assert proc.returncode == 0, proc.stderr
