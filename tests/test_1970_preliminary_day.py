"""#1970: yesterday shows the next morning, as a preliminary bar outside every total."""
from __future__ import annotations

import json
import subprocess
from datetime import timedelta
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import savings_tracker as st
from custom_components.daikin_cycle_ml.engine import period_reports as pr
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from tests import test_652_planner_card as card
from tests.test_639_savings import _now, _with_history
from tests.test_1889_savings_chart import SCRIPT

ROOM, DAY = "room_temp_climate_start_stop", "2026-12-05"


async def test_a_complete_day_is_preliminary_until_it_is_final(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    c = await _with_history(hass)
    conn, now = c.db._require(), _now()
    monkeypatch.setattr(st.native_profiles, "automatic_spans", lambda *_: {ROOM: [(now - 6 * 86400, now)]})

    async def refresh(**row: Any) -> dict[str, Any]:
        for key, value in row.items():
            await conn.execute(f"UPDATE daily_stats SET {key} = ? WHERE day = ?", (value, DAY))
        return await st.async_refresh(hass, c, now=now)

    assert (before := await refresh())["provisional"] == {}      # last built while the day still ran
    early = await refresh(updated_ts=now)
    assert list(early["provisional"]) == [DAY] and list(early["provisional"][DAY]) == [ROOM]
    assert early["periods"] == before["periods"] and early["controllers"] == before["controllers"]
    rows = await st.rp.fetch_days(conn, DAY, DAY, pr.ALL)
    assert "savings" not in rows[0]["data"]
    assert not await conn.execute_fetchall("SELECT 1 FROM control_savings WHERE day = ?", (DAY,))
    final = await refresh(finalised=1)
    assert final["provisional"] == {}
    assert final["controllers"][ROOM]["daily"][DAY] == early["provisional"][DAY][ROOM]     # the same sum, now counted
    assert (await refresh(finalised=0, checks="cop_out_of_range"))["provisional"] == {}    # a day that cannot be judged


async def test_the_savings_follow_the_nightly_reports(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
                                                      freezer: Any) -> None:
    c = await _with_history(hass)
    ticks: list[Any] = []
    runs: list[Any] = []

    async def refresh(*_: Any) -> None:
        runs.append(dt_util.now().strftime("%d %H:%M"))

    monkeypatch.setattr(st, "async_track_time_interval", lambda _h, fn, *_a, **_kw: ticks.append(fn) or (lambda: None))
    monkeypatch.setattr(st, "async_refresh", refresh)
    monkeypatch.setattr(st, "_price_ready", lambda *_: True)
    midnight = dt_util.start_of_local_day()
    freezer.move_to(midnight + timedelta(hours=22))
    stop = await st.async_setup_savings(hass, c)
    assert stop is not None
    try:
        for hours in (25, 27, 27.2, 27.3, 40, 51.3):
            freezer.move_to(midnight + timedelta(hours=hours))
            await ticks[1]()
        assert [r[3:] for r in runs] == ["22:00", "03:12", "03:18"]        # once a night, after the reports of 03:00
    finally:
        stop()
        await hass.config_entries.async_unload(c.entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)


CARD = r"""
const attributes = { controllers: { smart_hot_water: { blueprint: "smart_hot_water", daily: { "2026-12-21": 0.5 }, monthly: { "2026-12": 0.5 }, total: { kwh_delta: 0.5 }, week: { kwh_delta: 0.5 } } },
  provisional: { "2026-12-22": { smart_hot_water: 0.4, room_temp_climate_start_stop: 1.2 } }, baseline: { freeze_day: "2026-12-05" },
  periods: { week: { key: "2026-W52", days: 1, saved_kwh: 0.5 }, month: { key: "2026-12", days: 1, saved_kwh: 0.5 }, since_freeze: { days: 1, saved_kwh: 0.5 } } };
const show = (sp, lang = "en", now = "2026-12-23T09:00:00Z") => {
  const hass = { config: { currency: "EUR", time_zone: "Europe/Brussels" }, states: { "sensor.s": { attributes } } };
  const m = { lang, T: P.i18n[lang], hass, ids: { savings: "sensor.s" }, cash: (v) => "€" + v, planned: [], today: {}, waterClock: Date.parse(now) / 1000, savings: M.savingsRows(attributes, hass).map((r) => ({ ...r, fmt: () => "" })) };
  m.sv = P.views.savingsModel(m, {}, { sp });
  return P.pages.savings(m);
};
const now = show("week");
assert.equal((now.match(/fill-opacity="\.35"/g) || []).length, 2);              // yesterday only, also a function without a final day
assert.match(now, /<title>[^<]*22[^<]*: 1\.6 kWh[^<]*\. preliminary</);
assert.match(now, /Preliminary: [^<]*22[^<]* 1\.6 kWh\. Not in the totals yet/);
assert.equal((now.match(/data-running/g) || []).length, 1); assert.match(now, />running</);
assert.ok(!/data-running/.test(show("month"))); assert.match(show("month"), /data-savings-early/);
assert.ok(!/data-savings-early|fill-opacity/.test(show("year")));
assert.match(show("week", "nl"), /Voorlopig: [^<]*22[^<]* 1,6 kWh/); assert.match(show("week", "nl"), /loopt nog/);
attributes.provisional = {}; assert.ok(!/data-savings-early|fill-opacity/.test(show("week")));
"""


def test_the_card_marks_the_preliminary_day_and_today() -> None:
    files = [str(card.FRONT / name) for name in card.FILES if name.startswith("dcm-planner-")]
    script = SCRIPT.split("const old =")[0] + CARD
    done = subprocess.run(["node", "-e", script], input=json.dumps(files), text=True, capture_output=True, timeout=60, check=False)
    assert done.returncode == 0, done.stderr[-1800:]
