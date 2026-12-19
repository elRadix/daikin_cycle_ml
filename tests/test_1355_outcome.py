"""Offline paired evidence must never convert missing telemetry to a saving."""

from scripts.native_outcome import compare


def test_paired_outcome():
    event = dict(before=0, requested=1, restored=0, applied_at=5000, measured=8300, proposal="p")
    baseline = dict(start=1000, end=4600, heat_kwh=4, gas_kwh=0, electricity_kwh=1.2, solar_kwh=.1,
                    cost=.33, target_c=20, room_min_c=20, room_mean_c=20.1, room_end_c=20.1,
                    outdoor_c=4, electric_rate=.3, gas_rate=.1, export_rate=.05, complete=True,
                    override=False, confounded=False, metered=True, installation="a", uncontrolled=True)
    actual = dict(baseline, start=5000, end=8600, electricity_kwh=1, cost=.27, proposal="p", uncontrolled=False)
    pair = dict(event=event, actual=actual, baseline=baseline)
    assert compare(pair) == {"observed_difference": dict(heat_kwh=0, gas_kwh=0, solar_kwh=0,
                                                        electricity_kwh=-.2, cost=-.06, room_mean_c=0)}
    assert compare({})["excluded"] == "missing_window"
    for change in (dict(restored=2), dict(proposal="q"), dict(applied_at=None), dict(measured=5000)):
        assert compare(dict(pair, event={**event, **change}))["excluded"] == "readback"
    for change in (dict(cost=None), dict(room_min_c=19), dict(gas_kwh=False), dict(override=True),
                   dict(solar_kwh=2), dict(confounded=True), dict(heat_kwh=float("nan")), dict(complete=False)):
        assert compare(dict(pair, actual={**actual, **change}))["excluded"] == "measurement"
    for change in (dict(start=2000), dict(target_c=19), dict(installation="b"), dict(uncontrolled=False),
                   dict(heat_kwh=5), dict(outdoor_c=6), dict(room_mean_c=21), dict(electric_rate=.2)):
        assert compare(dict(pair, baseline={**baseline, **change}))["excluded"] == "unmatched"
