"""#1822: the built-in functions count as control, also when their connection is lost."""
from __future__ import annotations

import json
import math
import time

import pytest
from homeassistant.core import HomeAssistant

from custom_components.daikin_cycle_ml import native_profiles as np
from custom_components.daikin_cycle_ml import savings_tracker as st
from custom_components.daikin_cycle_ml import sensor
from custom_components.daikin_cycle_ml.native_journal import digest, encode
from custom_components.daikin_cycle_ml.storage import report_builder as rb
from tests.test_639_savings import _now, _with_history


def _saved(entry: str, mode: str, permit: bool) -> str:
    profile = {"current": {"mode": mode, "values": {}}, **({"permit": {"binding": "b"}} if permit else {})}
    payload = encode({"entry": entry, "revision": 1, "profiles": {np.ROOM: profile, np.SUN: {"current": {"mode": "off"}}}})
    return encode([digest(payload), payload])


def test_spans_need_automatic_and_a_permission() -> None:
    broken = encode(["wrong", json.loads(_saved("e", "act", True))[1]])
    rows = [(_saved("e", "act", False), 10), (broken, 15), (_saved("other", "act", True), 17),
            (_saved("e", "act", True), 20), (_saved("e", "act", True), 25), (_saved("e", "ask", True), 30),
            (_saved("e", "act", True), 40)]
    assert np.automatic_spans(rows, "e") == {np.ROOM: [(20, 30), (40, math.inf)]}
    assert np.automatic_spans(rows[:-1], "e") == {np.ROOM: [(20, 30)]}
    assert np.automatic_spans([], "e") == {}


async def test_past_days_with_a_function_are_not_without_control(hass: HomeAssistant) -> None:
    c = await _with_history(hass)
    conn = c.db._require()
    before = await st.async_refresh(hass, c, now=_now())   # the reference is made here and read back below
    start = time.mktime(time.strptime("2026-11-30 00", "%Y-%m-%d %H")) - 7200
    stop = time.mktime(time.strptime("2026-12-02 12", "%Y-%m-%d %H"))
    for n, (mode, ts) in enumerate((("act", start), ("off", stop)), 1):
        await conn.execute("INSERT INTO model_state(key,value_json,updated_ts) VALUES(?,?,?)",
                           (f"{np.KEY}.revision.{n}", _saved(c.entry.entry_id, mode, True), ts))
    after = await st.async_refresh(hass, c, now=_now())
    control = {d["day"]: d["control"] for d in after["days"]}
    assert (control["2026-12-01"], control["2026-12-02"], control["2026-12-03"]) == ("blueprint", "mixed", "manual")
    assert {d["control"] for d in before["days"] if d["control"]} == {"manual"}
    rows = {r["day"]: r["data"] for r in await rb.store.fetch_days(conn, "2026-12-01", "2026-12-02", "all")}
    assert rows["2026-12-01"]["savings"]["control"] == "blueprint"            # also in the stored report
    assert after["baseline"] == before["baseline"]
    # #1883: only the controlled days change, by the heat that was not needed
    changed = {a["day"]: a["saved_kwh"] - b["saved_kwh"] for a, b in zip(after["days"], before["days"], strict=True)
               if a["saved_kwh"] != b["saved_kwh"]}
    assert set(changed) == {"2026-11-29", "2026-11-30", "2026-12-01", "2026-12-02"}   # it starts at 22:00
    for day in ("2026-12-01", "2026-12-02"):
        assert changed[day] == pytest.approx(rows[day]["savings"]["less_heat_kwh"], abs=2e-3)
    # and the function has its own line, with what those days saved
    mine = after["controllers"][np.ROOM]
    assert mine["blueprint"] == np.ROOM and mine["total"]["days"] == 4
    assert mine["first_day"] == "2026-11-29" and mine["last_day"] == "2026-12-02"


@pytest.mark.parametrize("effective, requested, expected", [
    ("advise", "act", "native_blocked"), ("act", "act", "native_ready"), ("advise", "advise", "manual")])
def test_a_lost_connection_is_blocked_not_manual(monkeypatch, effective, requested, expected) -> None:
    native = {"functions": {np.ROOM: "target_offline"}, "function_modes": {np.ROOM: effective},
              "requested_modes": {np.ROOM: requested}}
    monkeypatch.setattr(sensor, "control_summary", lambda _: {"state": "manual", "native_control": native})
    assert sensor._value_control(None, None) == expected
