"""#1579: a Dutch card showed "High electricity use today" and "Short run".

A message is written in the notification language. It is now also kept in the
other languages, so the card can show title and details in its own.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml import sensor as sensor_mod
from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator as Coord
from custom_components.daikin_cycle_ml.coordinator import _alert_texts
from custom_components.daikin_cycle_ml.engine.notification_engine import evaluate_alerts
from custom_components.daikin_cycle_ml.engine.status_report import ALERT_TITLES
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tests.test_daily_summary_native_card import CARD, _fixture, _run, _text
from tests.test_v1198_alerts_today_sensor import _mid_day_now

LANGS = ("en", "nl", "fr", "it", "de", "pl")
CONTEXT = {"short_run": {"duration_min": 6.4, "threshold_min": 20.0, "mode": "heating"}}
NODE = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")


def _alert(language):
    (alert,) = evaluate_alerts({"short_run": True}, {}, 1_800_000_000.0, context=CONTEXT, language=language)
    return alert


def _node(body, data):
    script = f"""const D = JSON.parse(require("node:fs").readFileSync(0, "utf8")); globalThis.window = globalThis;
      globalThis.HTMLElement = class {{}}; globalThis.customElements = {{ define() {{}}, get() {{}} }};
      globalThis.document = {{}}; console.info = () => {{}}; require({json.dumps(str(CARD))}); const C = window.DaikinDailySummaryCard; process.stdout.write(JSON.stringify((() => {{ {body} }})()));"""
    done = subprocess.run(["node", "-e", script], input=json.dumps(data), text=True, capture_output=True, timeout=30)
    assert done.returncode == 0, done.stderr[-1500:]
    return json.loads(done.stdout)


def test_the_message_keeps_its_language_and_brings_the_others():
    alert = _alert("en")
    assert set(alert.texts) == set(LANGS) and alert.message == alert.texts["en"]
    for lang in LANGS:
        assert ALERT_TITLES[lang]["short_run"] in alert.texts[lang].split("\n")[0]
    assert len({text.split("\n", 2)[2] for text in alert.texts.values()}) == len(LANGS)
    assert _alert("nl").message == _alert("nl").texts["nl"]


async def _refresh(db, now):
    c = SimpleNamespace(db=db, _alerts_today_cache={}, _alerts_today_cache_ts=0.0, _alerts_today_dirty=True)
    await Coord._refresh_alerts_today(c, now)
    return c._alerts_today_cache


async def test_an_older_database_gets_the_column_and_keeps_its_rows(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.execute("""CREATE TABLE alerts (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, alert_type TEXT NOT NULL,
                   severity TEXT NOT NULL, message TEXT NOT NULL, aggregated_count INTEGER DEFAULT 1, UNIQUE(ts, alert_type))""")
    now = _mid_day_now()
    old.execute("INSERT INTO alerts (ts, alert_type, severity, message) VALUES (?, 'short_off', 'info', 'as it was')", (now - 1,))
    old.commit()
    old.close()
    db = CycleDB(path)
    await db.async_open()
    await db.async_initialize()
    try:
        alert = _alert("en")
        c = SimpleNamespace(db=db)
        await Coord._record_detected_alert(c, alert, now)
        cache = await _refresh(db, now)
        new, before = cache["alerts"]
        assert new["texts"] == alert.texts and new["message"] == alert.message
        assert (before["message"], before["texts"]) == ("as it was", {})
    finally:
        await db.async_close()
    again = CycleDB(path)                          # a second start changes nothing
    await again.async_open()
    await again.async_initialize()
    try:
        assert len(await again.async_fetch_alerts_since(now - 60)) == 2
    finally:
        await again.async_close()


@pytest.mark.parametrize(("raw", "expected"), [
    (None, {}), ("", {}), ("{broken", {}), ("[1]", {}), ('{"nl": "Korte run", "en": 3}', {"nl": "Korte run"}),
])
def test_unreadable_texts_are_left_out(raw, expected):
    assert _alert_texts(raw) == expected


def _attrs(alerts):
    data = {"since": "x", "total": len(alerts), "by_type": {}, "by_severity": {}, "alerts": alerts, "truncated": False}
    return sensor_mod._attrs_alerts_today(SimpleNamespace(alerts_today=data), None)


def test_the_texts_never_push_an_alert_out_of_the_list():
    def row(i, size, text):
        return {"time": f"t{i}", "type": "short_run", "severity": "info", "message": "m" * size, "count": 1,
                "texts": {lang: text for lang in LANGS} if text else {}}
    big = "x" * 1200
    rows = [row(0, 100, ""), *(row(i, 100, big) for i in range(1, 30))]
    out = _attrs(rows)
    assert out["alerts_shown"] == 30 and out["truncated"] is False
    kept = ["texts" in a for a in out["alerts"]]
    assert kept[0] is False and kept[1:7] == [True] * 6 and not any(kept[7:])        # the newest ones first (six languages)
    assert len(json.dumps(out)) < 64 * 1024
    assert all("texts" in a for a in rows)                                            # the cache itself stays whole
    capped = _attrs([row(i, 1100, f"own {i}") for i in range(20)])
    assert capped["truncated_reason"] == "attr_size_limit"
    assert all(a["texts"]["nl"] == "own " + a["time"][1:] for a in capped["alerts"])


@NODE
def test_the_card_shows_title_and_details_in_its_own_language():
    alert = _alert("en")
    rows = {"new": {"type": "short_run", "severity": "info", "message": alert.message, "texts": alert.texts},
            "old": {"type": "short_run", "severity": "info", "message": alert.message},
            "own": {"type": "something_else", "severity": "info", "message": "x — My title\nbody"}}
    out = _node("""return Object.fromEntries(D.langs.map((l) => [l, Object.fromEntries(Object.entries(D.rows).map(([k, a]) =>
        [k, [C.alertTitle(a, l), C.alertBody(a, l), C.alertOriginal(a, l)]]))]))""", {"rows": rows, "langs": LANGS})
    for lang in LANGS:
        title, body, original = out[lang]["new"]
        assert title == ALERT_TITLES[lang]["short_run"] and original is False
        for line in body.split("\n"):
            assert line in alert.texts[lang]
        title, body, original = out[lang]["old"]
        assert title == ALERT_TITLES[lang]["short_run"]                # the title is always known
        assert body == out["en"]["new"][1] and original is (lang != "en")   # the details as they were written
        assert out[lang]["own"] == ["My title", "body", True]


@NODE
def test_the_titles_in_the_card_are_the_titles_of_the_messages():
    rows = [{"type": key, "message": ""} for key in ALERT_TITLES["en"]]
    out = _node("return Object.fromEntries(D.langs.map((l) => [l, Object.fromEntries(D.rows.map((a) => [a.type, C.alertTitle(a, l)]))]))",
                {"rows": rows, "langs": LANGS})
    assert out == {lang: ALERT_TITLES[lang] for lang in LANGS}


@NODE
def test_a_dutch_card_with_english_messages():
    """The screen of the report: English messages, a Dutch card, first alert opened."""
    alert = _alert("en")
    rows = [{"time": "2026-11-19T15:49:00", "type": "energy_daily_anomaly", "severity": "warning", "count": 1,
             "message": "⚡ Daikin Cycle ML — High electricity use today\nEnglish details"},
            {"time": "2026-11-19T14:50:00", "type": "short_run", "severity": "info", "count": 1,
             "message": alert.message, "texts": alert.texts}]
    case = _fixture("nl")
    for eid, state in case["states"].items():
        if case["entities"].get(eid, {}).get("translation_key") == "alerts_today":
            state["attributes"] = {"alerts": rows}
    out = _run({str(i): {**case, "ui": {"alert": i}} for i in (0, 1)})["cases"]
    old, new = (_text(out[k]["html"]["today"]) for k in ("0", "1"))
    for shown in (old, new):
        assert "Hoog stroomverbruik vandaag" in shown and "Korte run" in shown
        assert "High electricity use" not in shown and "Short run" not in shown
    assert "English details" in old and "Oorspronkelijke tekst" in old      # stored before the update
    assert alert.texts["nl"].split("\n")[3].split(" ", 1)[1] in new and "Oorspronkelijke tekst" not in new
