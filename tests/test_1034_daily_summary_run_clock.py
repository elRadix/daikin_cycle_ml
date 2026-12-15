"""Native run clocks use the Home Assistant civil zone, not the browser zone."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from datetime import datetime

import pytest

from tests.test_995_daily_hybrid_activity_card import BROWSER, case, text
from tests.test_daily_summary_native_card import CARD, RUNNER, _playwright

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="Node required")


def _ts(iso: str) -> float:
    return datetime.fromisoformat(iso).timestamp()


def _hybrid(lang: str, now: str, day: str, start: str, end: str, phases: list[tuple[str, str, str]]) -> dict:
    item = case(lang, day=day, sessions=[{"start_ts": _ts(start), "end_ts": _ts(end), "active": False,
        "segments": [{"phase": phase, "start_ts": _ts(a), "end_ts": _ts(b)} for phase, a, b in phases]}])
    item["now"] = now
    return item


def _ongoing(now: str, start: str, *, enabled: bool = False) -> dict:
    item = case("en", enabled=enabled)
    item["now"] = now
    for eid, row in item["states"].items():
        if item["entities"].get(eid, {}).get("translation_key") == "current_cycle":
            row["attributes"]["started_at"] = _ts(start)
    return item


def _today(cases: dict, browser_zone: str) -> dict[str, str]:
    proc = subprocess.run(
        ["node", "-e", RUNNER], capture_output=True, text=True, timeout=30, check=False,
        env={**os.environ, "TZ": browser_zone},
        input=json.dumps({"card": str(CARD), "cases": cases}),
    )
    assert proc.returncode == 0, proc.stderr
    return {name: result["html"]["today"] for name, result in json.loads(proc.stdout)["cases"].items()}


def test_brussels_fold_offsets_describe_session_and_defrost_without_changing_elapsed() -> None:
    a, b = "2026-10-25T00:50:00+00:00", "2026-10-25T01:10:00+00:00"
    fixture = {
        lang: _hybrid(lang, "2026-10-25T01:30:00+00:00", "2026-10-25", a, b, [("defrost_s", a, b)])
        for lang in ("en", "fr")
    }
    out = _today(fixture, "America/Los_Angeles")
    for lang, html in out.items():
        session = re.search(r'<span class="session-line"><b>(.*?)</b><span>(.*?)</span>', html)
        assert session is not None, lang
        assert re.search(r"02:50 (?:GMT|UTC)\+2\s*–\s*02:10 (?:GMT|UTC)\+1", text(session.group(1))), lang
        assert "20 min" in text(session.group(2)), lang
        phase = re.search(r'<li data-session-phase="defrost_s">.*?</li>', html)
        assert phase and session.group(1) in phase.group(0) and "20 min" in phase.group(0), lang


def test_run_clock_uses_ha_date_and_keeps_cross_midnight_phase_dates_explicit() -> None:
    a, b = "2026-11-18T22:45:00+00:00", "2026-11-18T23:20:00+00:00"
    x, y = "2026-11-18T22:55:00+00:00", "2026-11-18T23:05:00+00:00"
    now = "2026-11-18T23:30:00+00:00"
    normal_start, normal_end = "2026-11-19T08:10:00+00:00", "2026-11-19T08:34:00+00:00"
    out = _today({
        "same_ha_day": _ongoing(now, "2026-11-18T23:15:00+00:00"),
        "earlier_ha_day": _ongoing(now, x),
        "hybrid_clock": _ongoing(now, "2026-11-18T23:15:00+00:00", enabled=True),
        "midnight": _hybrid("en", now, "2026-11-19", a, b, [("heat_pump_only_s", a, x), ("defrost_s", x, y),
            ("boiler_only_s", y, b)]),
        "normal": _hybrid("fr", "2026-11-19T10:00:00+00:00", "2026-11-19", normal_start, normal_end,
                          [("defrost_s", normal_start, normal_end)]),
    }, "America/Los_Angeles")
    assert "running for 15 min · since 00:15" in text(out["same_ha_day"])
    assert "running for 35 min · since Wed 23:55" in text(out["earlier_ha_day"])
    assert "15 min · since 00:15" in text(out["hybrid_clock"])
    midnight = text(out["midnight"])
    assert "Nov 18 23:45–Nov 19 00:20" in midnight and "Elapsed: 35 min" in midnight
    assert "Nov 18 23:45–23:55" in midnight
    assert "Nov 18 23:55–Nov 19 00:05" in midnight
    assert "<b>09:10–09:34</b>" in out["normal"] and "24 min" in text(out["normal"])


@pytest.mark.skipif(not _playwright(), reason="Playwright (node) not installed")
def test_offset_labels_fit_the_open_defrost_detail_on_a_narrow_card() -> None:
    a, b = "2026-10-25T00:50:00+00:00", "2026-10-25T01:10:00+00:00"
    fixture = _hybrid("en", "2026-10-25T01:30:00+00:00", "2026-10-25", a, b, [("defrost_s", a, b)])
    additions = r"""
    const session = p.locator(".hybrid-session");
    await session.locator("summary").click();
    const phase = session.locator('[data-session-phase="defrost_s"]');
    assert.match(await phase.innerText(), /02:50 GMT\+2–02:10 GMT\+1/);
    assert(await phase.evaluate(el=>el.scrollWidth <= el.clientWidth+1&&el.getBoundingClientRect().right <= innerWidth));
"""
    script = BROWSER.replace('timezoneId: "UTC"', 'timezoneId: "America/Los_Angeles"').replace(
        "    assert.deepEqual(errors, []);", additions + "    assert.deepEqual(errors, []);",
    )
    proc = subprocess.run(
        ["node", "-e", script], input=json.dumps({**fixture, "card": str(CARD)}),
        text=True, capture_output=True, timeout=30, check=False,
    )
    assert proc.returncode == 0, proc.stderr
