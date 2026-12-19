"""Counterfactual source choices with fresh observations, never a boiler command."""
from dataclasses import replace

from custom_components.daikin_cycle_ml.engine.native_heat_plan import SourceObservation, source_shadow
from tests.test_1086_nc4_plan import FRAME


def test_source_shadow():
    frame = replace(FRAME, observed=7200)
    sample = SourceObservation(frame, "boiler", 3000, .24, .1, .9, 3, 21, 7300, True, True, True)

    def evaluate(**fields):
        return source_shadow(replace(sample, **fields), 7200, dwell_min=60, margin=.1)

    assert evaluate() == "heat_pump"
    assert evaluate(active="heat_pump", electricity=.6) == "boiler"
    assert evaluate(electricity=.32) == evaluate(active="heat_pump") == "keep_source"
    assert evaluate(since=3601) == "minimum_dwell"
    assert evaluate(since=3600) == "heat_pump"
    for blocked in (dict(capacity_clear=False), dict(defrost_clear=False), dict(target=22)):
        assert evaluate(**blocked) == "manufacturer_priority"
    for missing in (dict(active="both"), dict(metered=False), dict(since=7300), dict(verified_until=7200),
                    dict(cop=0), dict(gas=0), dict(electricity=-1), dict(target=float("nan")),
                    dict(frame=replace(frame, defrost=True)), dict(frame=replace(frame, manual=True)),
                    dict(frame=replace(frame, observed=7000)), dict(frame=replace(frame, running=False))):
        assert evaluate(**missing) == "insufficient_evidence"
