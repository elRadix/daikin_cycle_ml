"""Stable EMHASS API packets enter the read-only comparison boundary."""
from datetime import datetime

import pytest

from custom_components.daikin_cycle_ml.engine.emhass_plan_compare import Outcome, Scope, compare
from custom_components.daikin_cycle_ml.engine.emhass_plan_packet import plan_from_packets

SCOPE = Scope("unit-a", 1, "verified-mapping")
GEN = "2026-10-25T00:10:00Z"
START = "2026-10-25T00:15:00Z"
NEXT = "2026-10-25T00:30:00Z"
PLAN = {"status": "ok", "generated_at": GEN, "emhass_schema_version": "1.1", "plan": [
    {"timestamp": START, "P_deferrable1": 2000, "temp_predicted1": 25},
    {"timestamp": NEXT, "P_deferrable1": 0},
]}
RUN = {"status": "ok", "timestamp": GEN, "action": "naive-mpc-optim", "emhass_version": "0.20.0",
       "schema_version": "1.1", "infeasible": False, "error_message": None}


def _parse(plan=PLAN, run=RUN, *, scope=SCOPE, capture=None, step=900):
    return plan_from_packets(plan, run, scope=scope,
                             capture_ts=datetime.fromisoformat(GEN).timestamp() if capture is None else capture,
                             step_seconds=step)


def test_api_packets_compare_with_measured_interval():
    plan = _parse()
    first, second = plan.slots
    assert second.end - second.start == 900
    assert first.predicted_end_c is None  # upstream row does not certify end semantics
    result = compare(plan, [Outcome(SCOPE, first.start, first.end, 0.4, True, True)], as_of=second.end)
    assert (result.paired_slots, result.planned_slots, result.planned_paired_kwh) == (1, 2, 0.5)


@pytest.mark.parametrize(("version", "schema"), [("0.21.0", "1.2"), ("0.20.1", "1.1"), ("1.4.0", "1.12")])
def test_a_newer_release_is_read_by_its_plan_format(version, schema):
    plan = _parse({**PLAN, "emhass_schema_version": schema}, {**RUN, "emhass_version": version, "schema_version": schema})
    assert plan == _parse()


def test_a_shortened_first_step_is_refused():
    rows = [{**row, "step_duration_seconds": s} for row, s in zip(PLAN["plan"], (900, 900), strict=True)]
    assert _parse({**PLAN, "plan": rows}) == _parse()
    rows[0]["step_duration_seconds"] = 400
    with pytest.raises(ValueError, match="shortened"):
        _parse({**PLAN, "plan": rows})


@pytest.mark.parametrize(("plan", "run", "message"), [
    ({**PLAN, "status": "no-run"}, RUN, "no successful"),
    (PLAN, {**RUN, "status": "infeasible"}, "no successful"),
    (PLAN, {**RUN, "status": "error"}, "no successful"),
    ({**PLAN, "emhass_schema_version": "2.0"}, RUN, "unsupported"),
    (PLAN, {**RUN, "schema_version": "1.0"}, "unsupported"),
    (PLAN, {**RUN, "schema_version": "1.2"}, "unsupported"),
    (PLAN, {**RUN, "schema_version": None}, "unsupported"),
    ({**PLAN, "emhass_schema_version": "2.0"}, {**RUN, "schema_version": "2.0"}, "unsupported"),
    ({**PLAN, "emhass_schema_version": "1.2"}, RUN, "unsupported"),
    (PLAN, {**RUN, "timestamp": START}, "retry"),
    (PLAN, {**RUN, "action": "perfect-optim"}, "prospective"),
    (PLAN, {**RUN, "infeasible": None}, "prospective"),
    (PLAN, {**RUN, "error_message": "message"}, "prospective"),
    ({**PLAN, "generated_at": None}, RUN, "missing UTC"),
    ({**PLAN, "generated_at": GEN[:-1]}, RUN, "specify UTC"),
    ({**PLAN, "generated_at": "2026-10-25T01:10:00+01:00"}, RUN, "specify UTC"),
    ({**PLAN, "plan": 1500}, RUN, "unbounded"),
    ({**PLAN, "plan": []}, RUN, "unbounded"),
    ({**PLAN, "plan": PLAN["plan"] * 400}, RUN, "unbounded"),
    ({**PLAN, "plan": [None]}, RUN, "invalid plan row"),
    ({**PLAN, "plan": [{f"field{n}": n for n in range(1025)}]}, RUN, "invalid plan row"),
    ({**PLAN, "plan": PLAN["plan"][::-1]}, RUN, "explicit timestep"),
    ({**PLAN, "plan": [{"timestamp": START, "P_deferrable0": 2000}]}, RUN, "configured load power"),
    ({**PLAN, "plan": [{"timestamp": START, "P_deferrable1": float("inf")}]}, RUN, "configured load power"),
    ({**PLAN, "plan": [{"timestamp": START, "P_deferrable1": True}]}, RUN, "configured load power"),
    ({**PLAN, "plan": [{"timestamp": START, "P_deferrable1": -1}]}, RUN, "configured load power"),
    ({**PLAN, "plan": [{"timestamp": START, "P_deferrable1": 1_000_001}]}, RUN, "configured load power"),
    ({**PLAN, "plan": [{"timestamp": "2026-10-30T00:15:00Z", "P_deferrable1": 0}]}, RUN, "bounded prospective"),
])
def test_bad_plan_envelopes_fail_closed(plan, run, message):
    with pytest.raises(ValueError, match=message):
        _parse(plan, run)


@pytest.mark.parametrize("scope", [
    Scope("", 1, "map"), Scope("unit", 1, ""), Scope("unit", True, "map"), Scope("unit", 1024, "map"),
])
def test_invalid_scope(scope):
    with pytest.raises(ValueError, match="load mapping"):
        _parse(scope=scope)


@pytest.mark.parametrize(("kwargs", "message"), [
    ({"step": True}, "invalid explicit"),
    ({"step": 0}, "invalid explicit"),
    ({"step": 3601}, "invalid explicit"),
    ({"step": 1800}, "differs from explicit"),
    ({"capture": float("nan")}, "capture precedes"),
    ({"capture": 10}, "capture precedes"),
    ({"capture": datetime.fromisoformat(NEXT).timestamp() + 1}, "bounded prospective"),
])
def test_invalid_capture_or_grid(kwargs, message):
    with pytest.raises(ValueError, match=message):
        _parse(**kwargs)
