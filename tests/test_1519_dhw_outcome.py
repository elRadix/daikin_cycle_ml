"""DHW savings evidence is not inferred from room temperature or tank drops."""
from custom_components.daikin_cycle_ml.native_savings import attribute
from scripts.dhw_outcome import compare
from tests.test_1355_attribution import windows


def evidence():
    event = dict(proposal="p", complete=True, returned=True, independent_readback=True,
                 route_binding="opaque", applied_at=110000, measured=115000)
    base = dict(start=1000, end=87400, installation="a", route_binding="opaque", electricity_boundary="e",
                comfort_boundary="t", stock_boundary="s", electricity_kwh=3.0, delivered_kwh=6.0,
                delivered_l=170.0, stock_start_kwh=4.5, stock_end_kwh=4.8, cold_inlet_c=12.0,
                ambient_c=18.0, min_outlet_c=40.0, comfort_target_c=39.0, requests=3, unmet_requests=0,
                complete=True, tap_metered=True, stock_metered=True, input_metered=True, includes_backup=True,
                includes_booster=True, whole_service_window=True, fresh_measurements=True, override=False, competing=False,
                disinfection=False, confounded=False, other_heat_source=False, input_scope="dhw_only", uncontrolled=True)
    actual = dict(base, start=100000, end=186400, uncontrolled=False, proposal="p", electricity_kwh=2.2)
    return dict(event=event, actual=actual, baseline=base)


def test_dhw_outcome_requires_independent_equivalent_service():
    data = evidence()
    result = compare(data)
    assert result == {"basis": "matched_dhw_service_observation", "causal": False,
                      "observed_electricity_difference_kwh": .8, "actual_electricity_kwh": 2.2,
                      "baseline_electricity_kwh": 3.0}
    assert compare(dict(data, actual=dict(data["actual"], electricity_kwh=3.5)))["observed_electricity_difference_kwh"] == -.5
    assert compare({})["excluded"] == "missing_window"
    for key, value in (("complete", False), ("returned", False), ("independent_readback", False),
                       ("proposal", "other"), ("route_binding", "wrong"), ("applied_at", None)):
        assert compare(dict(data, event=dict(data["event"], **{key: value})))["excluded"] == "readback"
    for key, value in (("tap_metered", False), ("stock_metered", False), ("includes_booster", False),
                       ("input_metered", False), ("input_scope", "whole_home"), ("competing", True),
                       ("disinfection", True), ("other_heat_source", True), ("whole_service_window", False), ("fresh_measurements", False), ("unmet_requests", 1),
                       ("min_outlet_c", 30), ("delivered_kwh", float("nan")), ("electricity_kwh", 0)):
        assert compare(dict(data, actual=dict(data["actual"], **{key: value})))["excluded"] == "measurement"
    for key, value in (("electricity_boundary", "other"), ("comfort_boundary", "other"), ("delivered_l", 120),
                       ("stock_end_kwh", 2.0), ("requests", 4), ("cold_inlet_c", 15), ("ambient_c", 21),
                       ("proposal", "other"), ("uncontrolled", False), ("end", 88000)):
        assert compare(dict(data, baseline=dict(data["baseline"], **{key: value})))["excluded"] == "unmatched"


def test_native_route_evidence_no_room_savings_for_hot_water_or_partial_return():
    a, b = windows(5000)
    e = dict(applied_at=5000, measured=5040, proposal="p", binding="b", mode="act", complete=True)
    assert attribute([e], [a, b], 10000, native_route=("b", "act"))["matched"] == 1
    for changes in (dict(complete=False), dict(binding="old"), dict(mode="ask")):
        assert attribute([dict(e, **changes)], [a, b], 10000, native_route=("b", "act"))["matched"] == 0
    assert attribute([e, dict(e, complete=False, applied_at=5001)], [a, b], 10000,
                     native_route=("b", "act"))["matched"] == 0
    assert attribute([e], [a, b], 10000, native_route=("b", "act"), hot_water=True) == {
        "basis": "dhw_comfort_evidence_required", "matched": 0, "comparisons": [], "estimated_cost_saved": None}


async def test_signed_field_report_cannot_compare_dhw_using_room_temperature(hass, tmp_path, freezer, monkeypatch):
    import time

    from custom_components.daikin_cycle_ml import native_acceptance
    from tests.test_1086_device_reports import reporter, tick
    from tests.test_1086_live_routes import HOT

    s = await reporter(hass, tmp_path, freezer, HOT)
    start = time.time() - 1500
    s.pin["field_since"] = start - 5000
    s.save()
    record = dict(applied_at=start, measured=start+40, proposal="p", binding=s.scope["binding"],
                  mode="act", complete=True)
    monkeypatch.setattr(native_acceptance, "saved_cycles", lambda *_: [record])
    await s.call(await s.packet(1, meter_windows=windows(start)))
    tick(s, freezer)
    await s.call(await s.packet(2, meter_windows=windows(start)))
    review = await native_acceptance.review(s.runtime)
    result = review["backends"][s.scope["backend"]]["attribution"][HOT]
    assert result["basis"] == "dhw_comfort_evidence_required"
    assert result["matched"] == 0 and result["estimated_cost_saved"] is None
    assert not s.calls
