"""Synthetic reference observations, independent of setpoint rounding."""
import pytest

from tools.assess_esp_offset import compare, evaluate


BASE = dict(cold_c=-5, cold_lwt_c=40, mild_c=15, mild_lwt_c=30, outdoor_c=5,
            setpoint_c=36, verified_k=1, reference="independent", mode="weather_dependent_heating",
            curve_revision=1, setpoint_revision=1, defrost=False, hot_water=False, override=False,
            limited=False, outdoor_age=0, setpoint_age=0, curve_age=0, reference_age=0)


def test_replay_rounding_changed_curve_and_limits():
    rows = [BASE,
            dict(BASE, outdoor_c=-8, setpoint_c=39, verified_k=-1),
            dict(BASE, outdoor_c=18, setpoint_c=30, verified_k=0),
            dict(BASE, outdoor_c=5.5),  # 35.75 displayed as 36
            dict(BASE, outdoor_c=6, setpoint_c=35),  # 35.5 displayed as 35
            dict(BASE, curve_revision=2), dict(BASE, defrost=True), dict(BASE, hot_water=True),
            dict(BASE, override=True), dict(BASE, reference_age=121), dict(BASE, limited=True)]
    assert compare(rows[3]) == .25 and compare(rows[4]) == -.5
    assert evaluate(rows) == {
        "use": "observation_only", "total": 11, "compared": 5, "exact": 3, "mae_k": .15, "worst_k": .5,
        "excluded": {"curve_changed": 1, "hot_water": 1, "defrost": 1, "override": 1, "stale": 1, "limited": 1},
    }


@pytest.mark.parametrize("key", ("curve_age", "outdoor_age", "reference_age", "setpoint_age"))
def test_age_boundary_and_bad_samples(key):
    assert compare(dict(BASE, **{key: 120})) == 0
    for value in (None, -1, 120.01, float("nan")):
        assert compare(dict(BASE, **{key: value})) == "stale"
    assert compare(dict(BASE, mild_c=-5)) == "invalid_curve"
    assert compare(dict(BASE, setpoint_c=float("inf"))) == "invalid"
    assert compare(dict(BASE, mode="cooling")) == "wrong_mode"
    study = evaluate([dict(BASE, reference=source) for source in ("template", "echo", "derived")])
    assert study["compared"] == 0 and study["mae_k"] is None and study["worst_k"] is None
