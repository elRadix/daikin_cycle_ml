"""Duration states are unit-aware; unknown events are not measured zero."""
from tests.test_daily_summary_native_card import _fixture, _run as run_daily
from tests.test_efficiency_native_card import _case, _run as run_eff, _set


def test_entity_duration_units_do_not_change_today_or_efficiency_verdict():
    daily, efficiency = {}, {}
    for unit, scale in (("s", 1), ("min", 60), ("h", 3600)):
        daily[unit], efficiency[unit] = _fixture("en"), _case()
        for role, seconds in (("runtime_compressor_today", 7200), ("runtime_buh_today", 900),
                              ("defrost_duration_today", 1080)):
            for case in (daily[unit], efficiency[unit]):
                attrs = {"unit_of_measurement": unit}
                if role == "runtime_buh_today":
                    attrs.update(outside_defrost_s=0, defrost_s=180)
                _set(case, role, str(seconds / scale), **attrs)
        _set(efficiency[unit], "defrost_count_today", "2")
    d, e = run_daily(daily)["cases"], run_eff(efficiency)["cases"]
    for unit in ("s", "min", "h"):
        assert d[unit]["html"]["today"] == d["s"]["html"]["today"]
        assert e[unit]["v"]["events"] == ["watch", "ev_defrost_watch"]
        assert e[unit]["html"]["today"] == e["s"]["html"]["today"]


def test_events_partial_and_unknown_never_claim_no_events():
    cases = {}
    for name, count, duration, backup in (
        ("none", "unknown", "unavailable", "unknown"),
        ("defrost_missing", "unknown", "unknown", "0"),
        ("backup_missing", "0", "0", "unknown"),
        ("zero", "0", "0", "0"),
        ("backup_positive", "unknown", "unknown", "15"),
        ("defrost_positive", "2", "18", "unknown"),
    ):
        case = _case()
        _set(case, "runtime_compressor_today", "2", unit_of_measurement="h")
        _set(case, "defrost_count_today", count)
        _set(case, "defrost_duration_today", duration, unit_of_measurement="min")
        _set(case, "runtime_buh_today", backup, unit_of_measurement="min", defrost_s=None, outside_defrost_s=None)
        cases[name] = case
    e = run_eff(cases)["cases"]
    expected = {"none": ["info", "ev_none"], "defrost_missing": ["info", "ev_partial"],
                "backup_missing": ["info", "ev_partial"], "zero": ["good", "ev_ok"],
                "backup_positive": ["watch", "ev_buh"], "defrost_positive": ["watch", "ev_defrost_watch"]}
    for name, verdict in expected.items():
        assert e[name]["v"]["events"] == verdict
        assert ("Good: no defrost and no backup heater today." in e[name]["html"]["today"]) == (name == "zero")
    for name in ("defrost_missing", "backup_positive"):
        assert "Defrost data is unavailable." in e[name]["html"]["advice"]
    for name in ("backup_missing", "defrost_positive"):
        assert "Backup-heater data is unavailable." in e[name]["html"]["advice"]


def test_daily_duration_unknown_zero_and_unsupported_units():
    cases = {}
    for key, state, unit in (("zero", "0", "h"), ("bad_unit", "4", "°C"), ("missing", "unknown", "s")):
        case = _fixture("en")
        for role in ("runtime_compressor_today", "runtime_buh_today"):
            _set(case, role, state, unit_of_measurement=unit)
        cases[key] = case
    rendered = run_daily(cases)["cases"]
    h = {key: result["html"]["today"] for key, result in rendered.items()}
    assert h["missing"] == h["bad_unit"]
    assert h["zero"].count(">0 min<") == h["missing"].count(">0 min<") + 2
