"""Source-bound paired outcomes and frozen schedule comparisons for #1996."""
import copy
import json

import pytest

from scripts import dhw_policy_replay as policy
from tests.test_dhw_shadow_replay import recorded_day


def fixture(backend="onecta"):
    source = dict(backend=backend, model="test", primary="a", upper="b", epoch="1", route="tank",
                  mapping_verified=True, volume_verified=True, litres=230)
    day = {**recorded_day(), **source, "evidence": "synthetic", "initial_kwh": 4, "fresh": True}
    for row in day["intervals"]:
        row.update(allowed=True, pv_kwh=1.5, home_kwh=.25, battery_reserved_kwh=.25,
                   export_per_kwh=.03, battery_value_per_kwh=.05)
        if row["offset_s"] == 3600:
            row["pv_kwh"] = 0.
    cycles = []
    for i in range(24):
        start = (i + 1) * 86400
        cycles.append(dict(source, start=start, end=start + 3600, recorded=start + 3610,
                           compressor_only=True, auxiliary=False, defrost=False, independent_meter=True, full=True,
                           lower_c=40, upper_c=40 + 5 * (i % 2), final_c=50, planned_c=50,
                           outside_c=7, probe_age_s=20, heat_kwh=3, electric_kwh=1,
                           loss_kw=.1, delivered_kwh=2 + i % 2))
    return dict(source, cycles=cycles, issued=25 * 86400 - 60, start=25 * 86400, as_of=26 * 86400,
                limits_verified=True, native_safety_clear=True, reserve_floor_kwh=1.5,
                forecast=day, outcome=copy.deepcopy(day), schedules=[day["normal"], day["preview"]])


@pytest.mark.parametrize("backend", policy.BACKENDS)
def test_equal_service_on_four_source_identities(backend):
    data = fixture(backend)
    result = policy.compare(data, "economy")
    assert result["mode"] == "comparison_only" and result["selected_index"] == 1
    assert result["service_preserved"]
    assert result["held_out_selected"]["opportunity_cost"] == pytest.approx(.05)
    assert result["held_out_selected"]["grid_kwh"] == 0
    assert result["thermal"]["scored"] == 16
    assert result["thermal"]["models"]["paired"]["reserve_mae_kwh"] == 0
    assert result["thermal"]["models"]["primary"]["reserve_mae_kwh"] > 0
    # Export and reservation can reverse a seemingly cheap PV window.
    solar = data["forecast"]["intervals"][8]
    solar["export_per_kwh"] = .6
    assert policy.compare(data, "economy")["selected_index"] == 0
    solar["battery_reserved_kwh"] = 1.25
    assert policy.compare(data, "economy")["forecast"]["grid_kwh"] == 1


def test_decision_is_frozen_before_held_out_shortfall():
    data = fixture()
    data["outcome"]["intervals"][6]["draw_kwh"] = 5
    result = policy.compare(data, "balanced")
    assert result["selected_index"] == 1 and not result["service_preserved"]
    assert result["held_out_selected"]["unmet_draw_kwh"] > 0
    # An expected early demand is protected for all profiles.
    data["forecast"]["intervals"][6]["draw_kwh"] = 5
    for p in policy.PROFILES:
        assert policy.compare(data, p)["selected_index"] == 0


def test_opt_in_profile_and_retained_floor():
    data = fixture()
    data["forecast"]["intervals"][6]["draw_kwh"] = 1
    data["forecast"]["intervals"][12]["draw_kwh"] = 2
    assert policy.compare(data, "economy")["selected_index"] == 1
    assert policy.compare(data, "comfort")["selected_index"] == 0
    assert policy.compare(data, "balanced")["selected_index"] == 0
    data["reserve_floor_kwh"] = 3.5
    assert policy.compare(data, "economy")["selected_index"] == 0


@pytest.mark.parametrize("change", [
    lambda d: d.update(primary="b"), lambda d: d.update(issued=d["start"] + 1),
    lambda d: d["forecast"].update(epoch="new"), lambda d: d["outcome"].update(backend="missing"),
    lambda d: d["forecast"]["intervals"][8].update(allowed=False),
    lambda d: d["forecast"]["intervals"][8].update(tariff_per_kwh=None),
    lambda d: d["cycles"][0].update(recorded=d["as_of"] + 1),
    lambda d: d["cycles"][0].update(defrost=True), lambda d: d["cycles"][0].update(auxiliary=True),
    lambda d: d["cycles"][0].update(probe_age_s=121), lambda d: d["cycles"].reverse(),
    lambda d: d["cycles"].clear(), lambda d: d["schedules"].clear(),
    lambda d: d["cycles"][0].update(end=100), lambda d: d.update(native_safety_clear=False),
    lambda d: d.update(limits_verified=False), lambda d: d.update(mapping_verified=False),
])
def test_unqualified_evidence_is_withheld(change):
    data = fixture()
    change(data)
    assert policy.compare(data, "comfort")["status"] == "insufficient_evidence"


def test_late_meter_readings_cannot_train_earlier_predictions():
    data = fixture()
    data["cycles"][0]["planned_c"] = 44
    for row in data["cycles"][1:]:
        row["recorded"] = data["as_of"]
    assert policy.thermal(data)["models"] == {}
    assert policy.compare(data, "invalid")["status"] == "insufficient_evidence"


def test_command_requires_explicit_profile(tmp_path, monkeypatch, capsys):
    path = tmp_path / "input.json"
    path.write_text(json.dumps(fixture()))
    monkeypatch.setattr("sys.argv", ["replay", str(path), "--profile", "balanced"])
    assert policy.main() == 0
    assert json.loads(capsys.readouterr().out)["selected_index"] == 1
    path.write_text("{}")
    assert policy.main() == 2


def test_full_tank_cannot_hide_a_bad_price():
    data = fixture()
    data["forecast"]["initial_kwh"] = 10
    data["forecast"]["intervals"][8]["tariff_per_kwh"] = float("nan")
    assert policy.compare(data, "economy")["status"] == "insufficient_evidence"


def test_rejected_endpoints_never_become_training_peers():
    data = fixture()
    data["cycles"] = data["cycles"][:16]
    for cycle in data["cycles"][:8]:
        cycle["planned_c"] = 44
    assert policy.thermal(data)["scored"] == 0


def test_unexpected_minimum_dip_is_visible_on_held_out_day():
    data = fixture()
    data["outcome"]["intervals"][6]["draw_kwh"] = 1
    data["outcome"]["intervals"][12]["draw_kwh"] = 2
    for profile in policy.PROFILES:
        result = policy.compare(data, profile)
        assert result["selected_index"] == 1
        assert result["service_preserved"] == (profile == "economy")
