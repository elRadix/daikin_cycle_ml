"""#646 §1: held values and the fail-safe release (pure engine)."""
from __future__ import annotations

from typing import Any

from custom_components.daikin_cycle_ml.engine import control_hold as ch
from custom_components.daikin_cycle_ml.engine import control_tracker as ct

T0 = 1_800_000_000.0


def _reg(state: dict[str, Any], kind: str, old: Any, new: Any, *, ent: str = "number.off",
         now: float = T0, auto: str = "automation.trim", **kw: Any) -> str:
    return ch.register(state, now=now, automation=auto, blueprint="damped_lwt_comfort_trim",
                       kind=kind, entity=ent, old=old, new=new, **kw)


def test_register_keeps_the_first_old_value_and_drops_on_return() -> None:
    s = ct.new_state()
    assert _reg(s, "step", 0, 1) == "held"
    assert _reg(s, "step", 1, 2, now=T0 + 60) == "held"
    row = s["held"]["number.off"]
    assert row["normal"] == 0 and row["value"] == 2 and row["since"] == T0 and row["ts"] == T0 + 60
    # back to the normal value: nothing is held any more
    assert _reg(s, "step", 2, "0.0") == "back" and s["held"] == {}


def test_register_ignores_what_is_not_a_hold() -> None:
    s = ct.new_state()
    assert _reg(s, "sync", 30, 35) == "ignored"            # a curve sync is permanent
    assert _reg(s, "notify", None, None) == "ignored"
    assert _reg(s, "step", 1, None) == "ignored"           # no value written
    assert _reg(s, "step", None, 1) == "ignored"           # no way back known
    assert _reg(s, "step", 1, 1) == "ignored"              # no change
    assert ch.register(s, now=T0, automation="a", blueprint="b", kind="step", entity=None,
                       old=0, new=1) == "ignored"
    assert _reg(s, "release", 1, 0) == "ignored"           # nothing held
    assert s["held"] == {}


def test_restore_and_max_hold() -> None:
    s = ct.new_state()
    assert _reg(s, "stop", "heat", "off", ent="climate.room", restore="heat/21", max_hold_h=2) == "held"
    row = s["held"]["climate.room"]
    assert row["normal"] == "heat/21" and row["max_until"] == T0 + 7200
    _reg(s, "stop", "off", "off", ent="climate.room", restore="heat/20")
    assert s["held"]["climate.room"]["normal"] == "heat/20"
    _reg(s, "hold", 0, 2, max_hold_h=0)                    # 0 = no limit
    assert "max_until" not in s["held"]["number.off"]
    assert _reg(s, "release", 2, 0) == "released" and "number.off" not in s["held"]


def test_take_over_and_select() -> None:
    s = ct.new_state()
    _reg(s, "step", 0, 1)
    _reg(s, "stop", "heat", "off", ent="climate.room", auto="automation.ss")
    assert ch.select(s) == ["climate.room", "number.off"]
    assert ch.select(s, automation="automation.ss") == ["climate.room"]
    assert ch.select(s, entity="number.off") == ["number.off"]
    assert ch.take_over(s, "number.off") is True and ch.take_over(s, "number.off") is False
    assert ch.select(s) == ["climate.room"]


def test_due_reasons() -> None:
    s = ct.new_state()
    for ent, auto in (("number.a", "automation.a"), ("number.b", "automation.b"),
                      ("number.c", "automation.c"), ("number.d", "automation.d"),
                      ("number.e", "automation.e")):
        _reg(s, "step", 0, 1, ent=ent, auto=auto, max_hold_h=1 if ent == "number.c" else None)
    s["controllers"] = {"automation.c": {"last_ts": T0}, "automation.d": {"last_ts": T0 - ch.SILENT_S - 10},
                        "automation.e": {"last_ts": T0}}
    got = dict(ch.due(s, T0 + 3600, disabled={"automation.a"}, removed={"automation.b"}))
    assert got == {"number.a": "disabled", "number.b": "removed", "number.c": "max_time",
                   "number.d": "silent"}
    assert ch.due(ct.new_state(), T0) == []


def test_restore_call_per_domain() -> None:
    rc = ch.restore_call
    assert rc("number.x", "-1") == ("number", "set_value", {"entity_id": "number.x", "value": -1.0})
    assert rc("input_number.x", 2) == ("input_number", "set_value", {"entity_id": "input_number.x", "value": 2.0})
    assert rc("number.x", "abc") is None
    assert rc("climate.x", 21) == ("climate", "set_temperature", {"entity_id": "climate.x", "temperature": 21.0})
    assert rc("climate.x", "heat/21") == ("climate", "set_temperature",
                                          {"entity_id": "climate.x", "temperature": 21.0, "hvac_mode": "heat"})
    assert rc("climate.x", "Heat") == ("climate", "set_hvac_mode", {"entity_id": "climate.x", "hvac_mode": "heat"})
    assert rc("climate.x", "boost") is None
    assert rc("water_heater.x", 48) == ("water_heater", "set_temperature",
                                        {"entity_id": "water_heater.x", "temperature": 48.0})
    assert rc("water_heater.x", "eco") == ("water_heater", "set_operation_mode",
                                           {"entity_id": "water_heater.x", "operation_mode": "eco"})
    assert rc("water_heater.x", " ") is None
    assert rc("select.x", "quiet") == ("select", "select_option", {"entity_id": "select.x", "option": "quiet"})
    assert rc("input_select.x", "") is None
    assert rc("switch.x", "on") == ("switch", "turn_on", {"entity_id": "switch.x"})
    assert rc("input_boolean.x", False) == ("input_boolean", "turn_off", {"entity_id": "input_boolean.x"})
    assert rc("switch.x", "maybe") is None
    assert rc("light.x", "on") is None


def test_release_log_view_and_normalize() -> None:
    s = ct.new_state()
    _reg(s, "step", 0, 2, max_hold_h=4)
    _reg(s, "stop", "heat", "off", ent="climate.room")
    assert ch.release(s, "number.none", now=T0, reason="service", ok=True) is None
    rec = ch.release(s, "number.off", now=T0 + 10, reason="service", ok=False, error="x" * 300)
    assert rec["ok"] is False and len(rec["error"]) == 120 and "number.off" in s["held"]   # retried later
    rec = ch.release(s, "climate.room", now=T0 + 20, reason="shutdown", ok=False, keep=False)
    assert "climate.room" not in s["held"] and "error" not in rec
    ch.release(s, "number.off", now=T0 + 30, reason="service", ok=True)
    assert s["held"] == {}
    for i in range(ch.RELEASE_LOG + 5):
        _reg(s, "step", 0, 1, ent=f"number.n{i}")
        ch.release(s, f"number.n{i}", now=T0 + 40 + i, reason="service", ok=True)
    assert len(s["released"]) == ch.RELEASE_LOG
    _reg(s, "step", 0, 3, now=T0, max_hold_h=1)
    v = ch.view(s, T0 + 5400)
    assert v["held"] == [{"entity": "number.off", "automation": "automation.trim",
                          "blueprint": "damped_lwt_comfort_trim", "value": 3, "kind": "step", "normal": 0,
                          "since": T0, "held_h": 1.5, "max_until": T0 + 3600}]
    assert len(v["released"]) == 10 and v["released"][0]["entity"] == f"number.n{ch.RELEASE_LOG + 4}"
    assert ch.normalize(None) == {}
    assert ch.normalize({"number.a": {"normal": 0}, "bad": {"normal": 1}, "number.b": {"normal": None},
                         "number.c": "x"}) == {"number.a": {"normal": 0}}
    # the tracker state keeps the registry and the log over a reload
    again = ct.normalize(s)
    assert again["held"]["number.off"]["value"] == 3 and len(again["released"]) == ch.RELEASE_LOG
    out = ct.summary(again, T0 + 60)
    assert out["held"][0]["entity"] == "number.off" and out["released"]
