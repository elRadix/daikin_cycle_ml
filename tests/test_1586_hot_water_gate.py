"""#1586: hot water does not need a heating run, and its own runs prove the plan."""
from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from custom_components.daikin_cycle_ml import native_decisions as nd
from custom_components.daikin_cycle_ml.engine import dhw_schedule as dsch
from custom_components.daikin_cycle_ml.engine.native_heat_plan import Frame
from custom_components.daikin_cycle_ml.native_profiles import HOT, ROOM
from tests.test_1086_live_provider import blueprint, real_reload  # noqa: F401
from tests.test_1581_onecta_schedule import unit, until  # noqa: F401

# Measured hot-water runs of a 12 kW all-electric unit: outdoor temperature, COP, heat
RUNS = [(10.2, 3.5, 7.6), (9.8, 3.71, 8.8), (11.5, 3.84, 14.9), (2.3, 4.07, 14.0), (3.4, 3.86, 13.8), (1.7, 3.53, 12.2),
        (-1.8, 4.37, 17.3), (-4.6, 3.72, 25.9), (3.6, 2.92, 8.8), (3.4, 3.24, 8.3), (3.8, 3.3, 10.0), (4.4, 3.52, 10.9),
        (6.4, 3.54, 11.1), (7.9, 3.86, 10.3), (7.5, 3.72, 8.8), (6.8, 4.01, 14.6), (4.2, 4.13, 16.6), (5.4, 2.88, 8.3)]
NOW = 1_798_000_000.0
FRAME = Frame("a", "main", 1, 1, NOW, 20.9, 8.0, False, 0.0, False, False, False, False)
WATER = {"status": "enough"}


def _runs(rows):
    return [{"outdoor": t, "cop": c, "kwh": k, "compressor_only": True} for t, c, k in rows]


def test_the_runs_prove_the_plan():
    good = dsch.cop_check(_runs(RUNS))
    assert good["ok"] is True and good["runs"] == len(RUNS) - dsch.MIN_RUNS and good["error_pct"] < 15
    assert dsch.cop_check(_runs(RUNS[:5])) is None                       # nothing to compare yet
    assert dsch.cop_check(_runs(RUNS[:8]))["ok"] is False                # three runs are too few
    heater = [{**r, "compressor_only": False} for r in _runs(RUNS)]
    assert dsch.cop_check(heater) is None
    wild = [(8.0, 2.0 + 3 * (i % 2), 8.0) for i in range(16)]
    assert dsch.cop_check(_runs(wild))["ok"] is False                    # the prediction does not hold


def _review(frame, auto=None, held=False, **water):
    copies = tuple(NS(feature=name, instance=name, inputs=(("strategy", "move"), ("peak_limit_kw", 0))) for name in (HOT, ROOM))
    auto = {"defrost": False, "dhw_move": {"want": "move"}, **(auto or {})}
    return nd.review(frame, NOW, copies, frozenset(), {}, auto, {}, {**WATER, **water}, {}, (), "joint_model_unverified", held)


def test_a_move_is_judged_while_heating_is_off():
    got = _review(FRAME)
    assert got["decisions"] == {HOT: "review_schedule_move", ROOM: "protected_or_stale"}
    assert _review(FRAME, status="low")["priority"] == HOT


@pytest.mark.parametrize("frame,auto,held", [
    (FRAME, {"defrost": True}, False), (FRAME, {}, True), (replace(FRAME, running=None), {}, False),
    (replace(FRAME, observed=NOW - 600), {}, False), (replace(FRAME, manual=True), {}, False)])
def test_the_other_guards_stay(frame, auto, held):
    assert _review(frame, auto, held)["decisions"][HOT] == "protected_or_stale"


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_the_schedule_moves_with_heating_off(hass, unit):  # noqa: F811
    s = unit
    s.auto.update(running=False, run_min=0, safe_to_adjust=False)
    await s.allow()
    await until(s, ("sending",))
    assert s.onecta.monday() == ["00:00:00", "13:00:00", "17:00:00"]
