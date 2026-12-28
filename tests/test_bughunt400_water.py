"""Synthetic hot-water schedule evidence regressions."""
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from custom_components.daikin_cycle_ml.engine import dhw_comfort, dhw_schedule
from tests.test_dhw_comfort_advice import _inputs


def test_disabled_schedule_does_not_certify_reserve_until_nonexistent_reheat():
    args = _inputs()
    plan = dhw_comfort.plan(**{**args, "tank_c": 59,
                              "schedule": {**args["schedule"], "current": {"enabled": False}}})
    assert plan["status"] == "learning"
    assert plan["reason"] == "no_schedule" and plan["next"] is None


def test_repeated_reheat_on_one_day_does_not_prove_routine():
    first = datetime(2026, 12, 21, 5, tzinfo=UTC).timestamp()
    runs = [{"start_ts": first + seconds, "kwh": 2.0} for seconds in (0, 900)]
    assert dhw_schedule.pattern(runs, lambda t: datetime.fromtimestamp(t, UTC).weekday(),
                                lambda t: int(t % 86400)) == []


def test_repeated_clock_hour_does_not_prove_routine():
    zone = ZoneInfo("Europe/Brussels")
    runs = [{"start_ts": datetime(2026, 10, 25, 2, 5, tzinfo=zone, fold=fold).timestamp(), "kwh": 2.0}
            for fold in (0, 1)]
    assert dhw_schedule.pattern(runs, lambda t: datetime.fromtimestamp(t, zone).weekday(),
                                lambda t: datetime.fromtimestamp(t, zone).hour * 3600 + 300, zone=zone) == []


def test_back_to_back_reversal_does_not_borrow_preheat_from_previous_event():
    from custom_components.daikin_cycle_ml.engine.defrost_evidence import DefrostEvidence
    from tests.test_defrost_evidence import s

    evidence = DefrostEvidence()
    for t in (0, 60, 120, 180):
        evidence.observe(s(t))
    evidence.observe(s(240, defrost=True, thermal_kw=-2))
    evidence.observe(s(300, thermal_kw=0))
    evidence.observe(s(360, thermal_kw=1))
    evidence.observe(s(420, defrost=True, thermal_kw=-2))
    evidence.observe(s(480, thermal_kw=0))
    for t in (540, 600, 660):
        evidence.observe(s(t))
    first, second = evidence.events
    assert first["recovery_s"] is None
    assert second["recovery_s"] is None and second["recovery_electric_kwh"] is None
