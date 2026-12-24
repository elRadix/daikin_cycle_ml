"""#1612: a low tank may wait for a better hour when the learned pattern expects no use before the later run is done."""
from __future__ import annotations

import datetime as dt
import time

import pytest

from custom_components.daikin_cycle_ml.engine import dhw_comfort as comfort
from tests.test_1086_live_provider import blueprint, real_reload  # noqa: F401
from tests.test_1086_profiles import decide, native
from custom_components.daikin_cycle_ml.native_profiles import HOT
from tests.test_1581_onecta_schedule import unit, until  # noqa: F401

THURSDAY = dt.datetime(2026, 12, 24, tzinfo=dt.UTC).timestamp()
# Measured in a home where the shower is before the usual 11:00 run.
SLOTS = [(13, .35, .44), (18, 1.53, .56), (20, .78, .56), (21, 3.64, .56), (35, 1.14, .44), (44, 8.18, .56)]


def _learned(slots=SLOTS, days=4, **extra):
    return {"ready": True, "weekdays": {"thursday": {"days": days, "slots": [
        {"slot": s, "kwh_draw": kwh, "p": p} for s, kwh, p in slots]}}, **extra}


@pytest.mark.parametrize(("start", "end", "learned", "quiet"), [
    (11, 14, _learned(), True),
    (10, 12, _learned(), False),                                     # the shower itself
    (11, 18.5, _learned(), False),                                   # use that happens on fewer than half of the days counts
    (11, 14, _learned([*SLOTS, (24, .4, .9)]), True),                # washing hands
    (11, 14, _learned([*SLOTS, (24, 2.0, .2)]), True),               # once in a long while
    (11, 14, _learned(days=2), False),                               # too few days, nothing to compare with
    (11, 14, {"ready": False}, False),
    (11, 14, {}, False),
])
def test_quiet_needs_a_known_pattern_without_use(start, end, learned, quiet):
    assert comfort.quiet(THURSDAY + start * 3600, THURSDAY + end * 3600, dt.UTC, learned) is quiet


def test_control_shows_the_move():
    move = dict(want="move", plan={"quiet": True})
    hot = native(HOT, strategy="move")

    def choice(signal, status="low"):
        return decide(hot, water={"status": status}, auto={"dhw_move": signal},
                      joint_reason="draw_profile_unverified")["decisions"][HOT]
    assert choice(move) == "review_schedule_move"
    assert choice({**move, "plan": {"quiet": False}}) == choice({**move, "plan": None}) == "preserve_reserve"


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize(("quiet", "status", "moves"), [
    (True, "low", True), (False, "low", False), (True, "draw_profile_unverified", False)])
async def test_smart_hot_water_postpones_only_a_quiet_run(unit, quiet, status, moves, monkeypatch):  # noqa: F811
    s = unit
    await s.allow()
    real, tank = s.runtime.live.review, s.coordinator.dhw_tank

    def review(*args):
        s.coordinator.dhw_usage = {"comfort_plan": dict(status=status, tank_c=40, tank_sample_ts=time.time())}
        s.coordinator.dhw_schedule["move_plan"]["quiet"] = quiet
        return real(*args)
    monkeypatch.setattr(s.runtime.live, "review", review)
    await tank.async_judge_schedule()
    if moves:
        await until(s, ("sending",))
    else:
        for _ in range(4):
            await s.scan(tick=20)
    assert bool(s.onecta.writes) is moves, s.runtime.status["functions"]
