"""#1730 B: comparable, observed tank cooling, independent of control."""
from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml import dhw_standing_loss as monitor
from custom_components.daikin_cycle_ml.engine import dhw_standing_loss as loss
from homeassistant.helpers import entity_registry as er

NOW = 1_800_000_000.0
DAY = 86400.0


def points(rate: float = .2) -> list[loss.Point]:
    return [(NOW + i * 60, 48.0 - rate * i / 60) for i in range(181)]


def window(day: int, rate: float = .2, band: int = 45) -> dict[str, float]:
    return {"start": NOW + DAY * day - loss.WINDOW_S, "end": NOW + DAY * day,
            "band": float(band), "mean_c": float(band + 2), "k_per_h": rate}


def trained() -> dict:
    state = loss.blank("x")
    for day in range(loss.MIN_DAYS):
        state = loss.record(state, window(day))
    return state


def elevated() -> dict:
    state = trained()
    for day in range(7, 10):
        state = loss.record(state, window(day, .5))
    return state


def test_window_estimates_only_qualified_continuous_cooling() -> None:
    assert loss.estimate(points())["k_per_h"] == pytest.approx(.2)
    assert loss.estimate(points(0))["k_per_h"] == 0
    stepped = [(t, round(v * 2) / 2) for t, v in points(.2)]
    assert loss.estimate(stepped) is not None
    assert loss.estimate(points()[:10]) is None
    assert loss.estimate(points()[:-1]) is None
    assert loss.estimate([*points()[:90], *points()[94:]]) is None
    bad = points()
    bad[90] = bad[89]
    assert loss.estimate(bad) is None
    bad[90] = (bad[89][0] + 60, float("nan"))
    assert loss.estimate(bad) is None
    bad[90] = (bad[89][0] + 60, 44.0)
    assert loss.estimate(bad) is None
    assert loss.estimate(points(-.2)) is None
    curved = [(t, 49 - max(0.0, (t - NOW) / 3600 - 1.5) * 2) for t, _ in points()]
    assert loss.estimate(curved) is None
    assert loss.estimate([(t, 51.8 - .9 * i / 60) for i, (t, _) in enumerate(points())]) is None


def test_qualified_buffer_rejects_repeated_report_and_settles_after_busy_or_gap() -> None:
    q = loss.QuietWindow()
    out = None
    for i in range(215):
        t = NOW + i * 60
        found = q.observe(t, t, 48 - .2 * i / 60, True)
        if found:
            out = found
    assert out and out["k_per_h"] == pytest.approx(.2)
    assert q.observe(NOW + 215 * 60, NOW + 214 * 60, 47.3, True) is None
    assert q.observe(NOW + 216 * 60, None, 47.3, True) is None
    assert q.observe(NOW + 217 * 60, NOW + 217 * 60, 47.3, False) is None
    assert q.points == []
    assert q.observe(NOW + 218 * 60, NOW + 218 * 60, None, True) is None
    assert q.observe(NOW + 220 * 60, NOW + 215 * 60, 47.0, True) is None
    assert q.observe(NOW + 221 * 60, NOW + 221 * 60, 47.0, True) is None
    assert q.observe(NOW + 220 * 60, NOW + 220 * 60, 47.0, True) is None
    assert q.observe(NOW + 300 * 60, NOW + 300 * 60, 47.0, True) is None


def test_frozen_band_baseline_and_hysteresis() -> None:
    state = trained()
    assert loss.summary(state, NOW + 6 * DAY, 230)["status"] == "ready"
    assert loss.record(state, window(6, .9)) == state  # one day is not independent twice
    assert loss.summary(loss.record(state, window(7, .23)), NOW + 7 * DAY, 230)["status"] == "normal"
    watch = loss.record(state, window(7, .5))
    assert loss.summary(watch, NOW + 7 * DAY, 230)["status"] == "watch"
    assert loss.episode(watch, loss.summary(watch, NOW + 7 * DAY, 230)) is None
    state = elevated()
    info = loss.summary(state, NOW + 9 * DAY, 230)
    assert info["status"] == "elevated" and info["baseline_k_per_h"] == .2
    assert info["current_k_per_h"] == .5 and info["ambient_measured"] is False
    assert info["current_kwh_day"] == pytest.approx(3.21, abs=.01)
    ident = loss.episode(state, info)
    assert ident == "45:1"
    assert loss.episode(loss.claimed(state, ident), info) is None
    assert loss.summary(state, NOW + 13 * DAY, 230)["status"] == "stale"
    assert loss.summary(state, NOW + 8 * DAY, 230)["status"] == "stale"
    assert loss.summary(loss.record(state, window(10, .5, 50)), NOW + 10 * DAY, 230)["status"] == "learning"
    recovering = loss.record(state, window(10, .22))
    assert loss.summary(recovering, NOW + 10 * DAY, 230)["status"] == "recovering"
    recovered = loss.record(recovering, window(11, .23))
    assert loss.summary(recovered, NOW + 11 * DAY, 230)["status"] == "normal"
    # A neutral comparison breaks the streak; a long evidence gap also does.
    neutral = loss.record(watch, window(8, .31))
    assert loss.summary(neutral, NOW + 8 * DAY, 230)["status"] == "normal"
    gap = loss.record(watch, window(12, .5))
    assert loss.summary(gap, NOW + 12 * DAY, 230)["elevated_days"] == 1
    assert loss.summary(loss.blank("x"), NOW, 230)["days"] == 0


@pytest.mark.parametrize("value", [None, True, "4", float("inf"), float("nan")])
def test_number(value) -> None:
    assert loss.number(value) is None


@pytest.mark.parametrize("bad", [
    None, {}, {"version": 1, "source": "other"}, {"version": 1, "source": "x", "bands": []},
    {"version": 1, "source": "x", "bands": {}, "notified": [], "latest": []},
    {"version": 1, "source": "x", "bands": {"45": {}}, "notified": [], "latest": "45"},
])
def test_restore_fail_closed(bad) -> None:
    assert loss.restore(bad, "x") == loss.blank("x")


def test_restore_keeps_one_other_source() -> None:
    """#1738: a source that has learned nothing yet does not push out the learned one."""
    learned = elevated()
    other = loss.restore(learned, "y")
    assert other["bands"] == {} and other["previous"] == learned
    third = loss.restore(other, "z")
    assert third["source"] == "z" and third["previous"] == learned
    assert loss.restore(third, learned["source"]) == learned


class Store:
    def __init__(self) -> None:
        self.state = None
        self.fail = False

    async def async_get_model_state(self, key):
        assert key == loss.KEY
        return deepcopy(self.state)

    async def async_set_model_state(self, key, state):
        assert key == loss.KEY
        if self.fail:
            raise OSError("disk")
        self.state = deepcopy(state)


async def test_entry_persistence_opt_in_quiet_hours_and_restart(hass, monkeypatch) -> None:
    db = Store()
    emit = AsyncMock()
    c = SimpleNamespace(db=db, _emit_alert=emit, options={"notification_language": "nl"})
    track = monitor.StandingLoss(hass, c)
    for day in range(10):
        monkeypatch.setattr(track.window, "observe", lambda *_, d=day: window(d, .2 if d < 7 else .5))
        await track.observe(source="x", litres=230, now=NOW + day * DAY, report=NOW, temp=47, quiet=True)
    assert track.public()["status"] == "elevated" and emit.await_count == 0
    assert db.state["bands"]["45"]["training"] == [.2] * 7
    c.options[monitor.OPT] = True
    c.options["quiet_hours_enabled"] = True
    monkeypatch.setattr(monitor, "passes_filters", lambda *_, **kw: False)
    monkeypatch.setattr(track.window, "observe", lambda *_: None)
    await track.observe(source="x", litres=230, now=NOW + 9 * DAY + 60, report=NOW, temp=47, quiet=True)
    assert emit.await_count == 0
    monkeypatch.setattr(monitor, "passes_filters", lambda *_, **kw: True)
    await track.observe(source="x", litres=230, now=NOW + 9 * DAY + 120, report=NOW, temp=47, quiet=True)
    assert emit.await_count == 1
    alert = emit.await_args.args[0]
    assert "Warmwatervat" in alert.message and "geen bewijs" in alert.message
    restored = monitor.StandingLoss(hass, c)
    await restored.observe(source="x", litres=230, now=NOW + 9 * DAY + 180, report=NOW, temp=47, quiet=True)
    assert restored.public()["status"] == "elevated" and emit.await_count == 1
    await restored.observe(source="y", litres=230, now=NOW + 9 * DAY + 240, report=NOW, temp=47, quiet=True)
    assert db.state["source"] == "y" and restored.public()["days"] == 0
    await restored.observe(source="x", litres=230, now=NOW + 9 * DAY + 300, report=NOW, temp=47, quiet=True)
    assert restored.public()["days"] == 7       # a temporary route change keeps the learned days (#1738)
    assert "previous" not in db.state
    await restored.observe(source=None, litres=None, now=NOW, report=None, temp=None, quiet=False)
    assert restored.public()["status"] == "unavailable"
    db.fail = True
    await restored.observe(source="z", litres=230, now=NOW, report=None, temp=None, quiet=False)
    assert restored.public()["status"] == "storage_unavailable"
    assert db.state["source"] == "x"
    assert loss.restore(db.state, "x") == db.state


async def test_identity_registry_and_volume_binding(hass) -> None:
    c = SimpleNamespace(entry=SimpleNamespace(entry_id="a"), _source_resolution={"chosen": "individual"})
    registry = er.async_get(hass)
    e = registry.async_get_or_create("sensor", "mqtt", "primary-probe")
    ident = monitor.identity(hass, c, e.entity_id, 230)
    assert ident is not None and ident != monitor.identity(hass, c, e.entity_id, 300)
    c._source_resolution["chosen"] = "monolithic"
    assert ident != monitor.identity(hass, c, e.entity_id, 230)
    assert monitor.identity(hass, c, "sensor.missing", 230) is None
    assert monitor.identity(hass, c, e.entity_id, None) is None
    registry.async_update_entity(e.entity_id, disabled_by=er.RegistryEntryDisabler.USER)
    assert monitor.identity(hass, c, e.entity_id, 230) is None


async def test_unavailable_store_and_disabled_destination(hass) -> None:
    c = SimpleNamespace(options={})
    track = monitor.StandingLoss(hass, c)
    await track.observe(source="x", litres=230, now=NOW, report=NOW, temp=48, quiet=True)
    assert track.public()["status"] == "storage_unavailable"
    c.db = Store()
    c.db.state = elevated()
    c.options = {monitor.OPT: True, "persistent_enabled": False}
    await track.observe(source="x", litres=230, now=NOW + 9 * DAY, report=NOW, temp=48, quiet=True)
    assert track.public()["status"] == "elevated"
    assert c.db.state["notified"] == []


async def test_actual_dhw_sample_feeds_only_observed_registered_quiet_probe(hass, monkeypatch) -> None:
    from custom_components.daikin_cycle_ml.const import ATTR_DHW_TANK_TEMP
    from tests.test_651_dhw_tank import _setup

    entry = await _setup(hass)
    c = entry.runtime_data
    usage = c.dhw_tank
    e = er.async_get(hass).async_get_or_create("sensor", "mqtt", "tank-live")
    c.options = {**c.options, "energy_tank": 230}
    c.data.attrs[ATTR_DHW_TANK_TEMP] = 48
    c.data.state = "idle"
    monkeypatch.setattr(usage, "_tank_observation", lambda: (48.0, NOW, e.entity_id))
    spy = AsyncMock(wraps=usage.standing_loss.observe)
    monkeypatch.setattr(usage.standing_loss, "observe", spy)
    assert await usage.async_sample(NOW)
    call = spy.await_args.kwargs
    assert call["source"] is not None and call["quiet"] is True
    assert c.dhw_usage["standing_loss_learning"]["status"] == "learning"
    c.data.state = "running"
    c.data.mode = "dhw"
    assert await usage.async_sample(NOW + 60)
    assert spy.await_args.kwargs["quiet"] is False
    assert c.dhw_usage["standing_loss_learning"]["status"] == "learning"



async def test_probe_rebound_during_persistence_cannot_seed_standing_loss(hass, monkeypatch) -> None:
    from custom_components.daikin_cycle_ml.const import ATTR_DHW_TANK_TEMP
    from tests.test_651_dhw_tank import _setup

    entry = await _setup(hass)
    c = entry.runtime_data
    usage = c.dhw_tank
    registry = er.async_get(hass)
    original = registry.async_get_or_create("sensor", "mqtt", "tank-before-rebind")
    replacement = registry.async_get_or_create("sensor", "mqtt", "tank-after-rebind")
    c.options = {**c.options, "energy_tank": 230}
    c.data.attrs[ATTR_DHW_TANK_TEMP] = 48
    c.data.state = "idle"
    monkeypatch.setattr(usage, "_tank_observation", lambda: (48.0, NOW, original.entity_id))
    current = original.entity_id
    monkeypatch.setattr(usage, "tank_entity", lambda: current)
    record = usage._record_temperature_validation

    async def rebind_after_record(*args):
        nonlocal current
        await record(*args)
        current = replacement.entity_id

    monkeypatch.setattr(usage, "_record_temperature_validation", rebind_after_record)
    spy = AsyncMock(wraps=usage.standing_loss.observe)
    monkeypatch.setattr(usage.standing_loss, "observe", spy)
    assert monitor.identity(hass, c, original.entity_id, 230) is not None
    assert monitor.identity(hass, c, original.entity_id, 230) != monitor.identity(hass, c, replacement.entity_id, 230)
    assert await usage.async_sample(NOW)
    assert current == replacement.entity_id
    assert spy.await_args.kwargs["source"] is None
    assert c.dhw_usage["standing_loss_learning"]["status"] == "unavailable"
    assert not usage.standing_loss.window.points

def test_window_break_after_two_duplicate_minutes_and_invalid_fit() -> None:
    q = loss.QuietWindow()
    for i in range(32):
        t = NOW + i * 60
        q.observe(t, t, 48, True)
    last = NOW + 31 * 60
    assert q.points
    q.observe(last + 60, last, 48, True)
    q.observe(last + 120, last, 48, True)
    q.observe(last + 180, last + 180, 48, True)
    assert q.points == []
    r = loss.QuietWindow()
    for i in range(211):
        t = NOW + i * 60
        assert r.observe(t, t, 48 if i < 80 else 45, True) is None
    assert r.points == []


async def test_duplicate_day_and_corrupt_band(hass, monkeypatch) -> None:
    db = Store()
    state = trained()
    db.state = state
    track = monitor.StandingLoss(hass, SimpleNamespace(db=db, options={}))
    monkeypatch.setattr(track.window, "observe", lambda *_: window(6, .9))
    await track.observe(source="x", litres=230, now=NOW + 6 * DAY, report=NOW, temp=48, quiet=True)
    assert db.state == state
    state["bands"]["99"] = {}
    assert loss.restore(state, "x") == loss.blank("x")


async def test_planner_six_locales_and_stale_comparison(hass, monkeypatch) -> None:
    from tests.test_652_planner_card import LANGS, NOON, _node, _states

    base = await _states(hass, monkeypatch)
    eid = next(k for k, v in base["entities"].items() if v["translation_key"] == "dhw_usage")
    base["states"][eid].update(state="0")
    attrs = base["states"][eid]["attributes"]
    attrs["standing_loss_learning"] = {
        "status": "elevated", "observed_at": NOON - 60, "days": 7, "need_days": 7,
        "band_low_c": 45, "band_high_c": 50, "baseline_k_per_h": .2, "current_k_per_h": .5,
        "baseline_kwh_day": 1.28, "current_kwh_day": 3.21, "baseline_hours": 21.0, "window_hours": 3.0,
        "difference_pct": 150.0, "difference_k_per_h": .3,
    }
    cases = {lang: {**base, "lang": lang, "clock": NOON} for lang in LANGS}
    stale = deepcopy(base)
    stale["states"][eid]["attributes"]["standing_loss_learning"]["observed_at"] = NOON - 4 * DAY
    cases["stale"] = {**stale, "lang": "en", "clock": NOON}
    result = _node(cases)["cases"]
    for lang in LANGS:
        html = result[lang]["html"]["water"]
        section = html.split('<section class="hw-standing-loss" data-standing-loss="elevated"')[1].split("</section>")[0]
        assert "K/h" in section and "kWh/24 h" in section and "+150" in section and "21" in section
        assert "current_k_per_h" not in section and "undefined" not in section
    assert "not proof of a fault" in result["en"]["html"]["water"]
    assert "geen defect" in result["nl"]["html"]["water"]
    stale_section = result["stale"]["html"]["water"].split('<section class="hw-standing-loss" data-standing-loss="stale"')[1].split("</section>")[0]
    assert "No recent comparable" in stale_section and "K/h" not in stale_section


def test_stale_episode_and_recovery_cannot_send_delayed_alert() -> None:
    state = elevated()
    recovering = loss.record(state, window(10, .1))
    info = loss.summary(recovering, NOW + 10 * DAY, 230)
    assert info["status"] == "recovering" and loss.episode(recovering, info) is None
    gap = loss.record(state, window(14, .5))
    info = loss.summary(gap, NOW + 14 * DAY, 230)
    assert info["status"] == "watch" and loss.episode(gap, info) is None
    gap = loss.record(loss.record(gap, window(15, .5)), window(16, .5))
    assert loss.episode(gap, loss.summary(gap, NOW + 16 * DAY, 230)) == "45:2"
    assert "current_k_per_h" not in loss.summary(state, NOW + 20 * DAY, 230)
    state["notified"] = ["x"] * 9
    assert loss.restore(state, "x") == loss.blank("x")


async def test_health_group_off_suppresses_opted_in_message(hass) -> None:
    db = Store()
    db.state = elevated()
    c = SimpleNamespace(db=db, _emit_alert=AsyncMock(),
                        options={monitor.OPT: True, "alert_group_component_health": False})
    track = monitor.StandingLoss(hass, c)
    await track.observe(source="x", litres=230, now=NOW + 9 * DAY, report=NOW, temp=47, quiet=True)
    assert track.public()["status"] == "elevated"
    assert c._emit_alert.await_count == 0 and db.state["notified"] == []


@pytest.mark.asyncio
async def test_standing_loss_actual_mobile_browser(hass, monkeypatch, tmp_path) -> None:
    import json
    import subprocess

    from tests.test_652_planner_card import FILES, FRONT, NOON, _states
    from tests.test_native_cards_responsive import _playwright
    if not _playwright():
        pytest.skip("Playwright unavailable")
    base = await _states(hass, monkeypatch)
    eid = next(k for k, v in base["entities"].items() if v["translation_key"] == "dhw_usage")
    base["states"][eid].update(state="0")
    base["states"][eid]["attributes"]["standing_loss_learning"] = {
        "status": "elevated", "observed_at": NOON - 60, "days": 7, "need_days": 7,
        "band_low_c": 45, "band_high_c": 50, "baseline_k_per_h": .2, "current_k_per_h": .5,
        "baseline_kwh_day": 1.28, "current_kwh_day": 3.21, "baseline_hours": 21.0, "window_hours": 3.0,
        "difference_pct": 150.0, "difference_k_per_h": .3,
    }
    script = r"""
const {chromium} = require("playwright"), fs = require("node:fs");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch();
  const errors = [], cases = [];
  for (const width of [360,430,960]) for (const lang of ["nl","de","pl"]) {
    const p = await b.newPage({viewport:{width,height:900}});
    p.on("pageerror", e => errors.push(e.message));
    await p.clock.setFixedTime(new Date(D.now * 1000));
    await p.setContent('<html><body style="font-family:Arial,sans-serif;margin:0;--card-background-color:#fff;--primary-background-color:#fff;--secondary-background-color:#f0f5f8;--divider-color:#d9e3eb;--primary-text-color:#172839;--secondary-text-color:#526777"></body></html>');
    for (const f of D.files) await p.addScriptTag({content:fs.readFileSync(f,"utf8")});
    const result = await p.evaluate(({base,lang}) => {
      const el = document.createElement("daikin-planner-card"); el.setConfig({default_tab:"water"});
      document.body.append(el);
      el.hass = {...base, language:lang, callWS:() => { throw Error("Must stay read-only"); }};
      el.shadowRoot.querySelector('[data-dp-page="details"]').click();
      for (const fold of el.shadowRoot.querySelectorAll("details")) fold.open = true;
      const panel = el.shadowRoot.querySelector('[data-standing-loss="elevated"]');
      const root = el.shadowRoot.querySelector("#root"), box = panel.getBoundingClientRect(), boundary = root.getBoundingClientRect();
      const bounds = [...panel.querySelectorAll("*")].every(e => {
        const r = e.getBoundingClientRect();
        return r.left >= box.left - 1 && r.right <= box.right + 1 && r.top >= box.top - 1 && r.bottom <= box.bottom + 1;
      });
      const heading = panel.querySelector("h3").getBoundingClientRect();
      const status = panel.querySelector("p").getBoundingClientRect();
      return {visible:panel.textContent.includes("K/h") && panel.textContent.includes("kWh/24 h") && panel.textContent.includes("+150"),
        fits:document.documentElement.scrollWidth <= innerWidth+1,
        panelFits:panel.scrollWidth <= panel.clientWidth+1 && box.left >= boundary.left-1 && box.right <= boundary.right+1,
        descendantsFit:bounds, verticallyStacked:heading.bottom <= status.top+1, actionCount:panel.querySelectorAll("button").length};
    }, {base:D.base,lang});
    cases.push({width,lang,...result});
    if (width === 430 && lang === "nl") await p.locator('[data-standing-loss="elevated"]').screenshot({path:D.shot});
    await p.close();
  }
  await b.close(); process.stdout.write(JSON.stringify({cases,errors}));
})().catch(err => { console.error(err); process.exit(1); });
"""
    result = subprocess.run(["node", "-e", script],
        input=json.dumps({"files": [str(FRONT / f) for f in FILES], "base": base, "now": NOON,
            "shot": str(tmp_path / "standing-loss-nl-synthetic.png")}),
        capture_output=True, text=True, timeout=30, check=False)
    assert result.returncode == 0, result.stderr
    output = json.loads(result.stdout)
    assert output["errors"] == []
    assert len(output["cases"]) == 9
    for case in output["cases"]:
        assert all(case[k] is True for k in ("visible", "fits", "panelFits", "descendantsFit", "verticallyStacked")), case
        assert case["actionCount"] == 0


def test_qualified_hours_and_change_percentage_zero_reference() -> None:
    state = loss.blank("x")
    for day in range(loss.MIN_DAYS):
        state = loss.record(state, window(day, 0.0))
    ready = loss.summary(state, NOW + 6 * DAY, 230)
    assert ready["baseline_hours"] == 21 and ready["window_hours"] == 3
    assert ready["difference_pct"] is None and ready["difference_k_per_h"] is None
    state = loss.record(state, window(7, .3))
    info = loss.summary(state, NOW + 7 * DAY, 230)
    assert info["difference_pct"] is None and info["difference_k_per_h"] == .3
    assert loss.summary(elevated(), NOW + 9 * DAY, 230)["difference_pct"] == 150


def test_quiet_window_rejects_source_report_gap_hidden_by_regular_polling() -> None:
    q = loss.QuietWindow()
    results = []
    for i in range(215):
        now = NOW + i * 60
        # All coordinator polls are 60 seconds apart. The source jumps from
        # a 90-second delayed report to a current report: 150 seconds unknown.
        report = now - (90 if i < 100 else 0)
        value = 48 - .2 * (report - NOW) / 3600
        result = q.observe(now, report, value, True)
        if result is not None:
            results.append(result)
    assert not results


def test_quiet_window_uses_actual_report_start_after_settling() -> None:
    q = loss.QuietWindow()
    results = []
    for i in range(215):
        now = NOW + i * 60
        report = now - 90
        result = q.observe(now, report, 48 - .2 * (report - NOW) / 3600, True)
        if result is not None:
            results.append(result)
    assert len(results) == 1
    assert results[0]["start"] == NOW + loss.SETTLE_S + 30
    assert results[0]["end"] - results[0]["start"] == loss.WINDOW_S
    assert results[0]["k_per_h"] == pytest.approx(.2)


def test_faster_polling_does_not_inflate_unique_report_density() -> None:
    q = loss.QuietWindow()
    for i in range(430):
        now = NOW + i * 30
        report = NOW + i // 3 * 90
        temp = 48 - .2 * (report - NOW) / 3600
        # 30-second polls do not turn a 90-second probe into a sufficiently
        # dense 3-hour reference (121 genuine observations, not 361 polls).
        assert q.observe(now, report, temp, True) is None
