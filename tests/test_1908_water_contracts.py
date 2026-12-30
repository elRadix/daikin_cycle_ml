"""Adversarial hot-water behaviour contracts. Each parameter is a different evidence boundary."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from custom_components.daikin_cycle_ml.engine import dhw_comfort as comfort
from custom_components.daikin_cycle_ml.engine import dhw_extra as extra
from custom_components.daikin_cycle_ml.engine import dhw_forecast_evidence as forecast
from custom_components.daikin_cycle_ml.engine import dhw_probe_validation as pair
from custom_components.daikin_cycle_ml.engine import dhw_standing_loss as loss
from custom_components.daikin_cycle_ml.engine import dhw_validation as validation

NOW = datetime(2026, 12, 21, 12, tzinfo=UTC).timestamp()
DAY = 86400
H = 3600


def _case(name: str, *args: Any) -> Any:
    return pytest.param(*args, id=name)


# Actual local-hygiene windows, independent recent heat evidence, or explicit abstention.
HYGIENE = [
    _case("ok-no-recurring", {"status": "ok"}, 0, H, False),
    _case("no-history", {"status": "no_data"}, 0, H, False),
    _case("overdue", {"status": "overdue"}, 0, H, False),
    _case("unknown", {}, 0, H, False),
    _case(
        "disabled-independent-heat",
        {"status": "off", "scheduled": {"enabled": 0}, "last_hot_ts": NOW - DAY},
        0,
        H,
        True,
    ),
    _case("disabled-missing-heat", {"status": "off", "scheduled": {"enabled": 0}}, 0, H, False),
    _case(
        "disabled-future-heat",
        {"status": "off", "scheduled": {"enabled": 0}, "last_hot_ts": NOW + 1},
        0,
        H,
        False,
    ),
    _case(
        "disabled-exact-age",
        {"status": "off", "scheduled": {"enabled": 0}, "last_hot_ts": NOW - 8 * DAY + H},
        0,
        H,
        True,
    ),
    _case(
        "disabled-age-exceeded-during-run",
        {"status": "off", "scheduled": {"enabled": 0}, "last_hot_ts": NOW - 8 * DAY + H - 1},
        0,
        H,
        False,
    ),
    _case(
        "disabled-nonfinite-evidence",
        {"status": "off", "scheduled": {"enabled": 0}, "last_hot_ts": float("inf")},
        0,
        H,
        False,
    ),
    _case(
        "disabled-inconsistent-timer",
        {"status": "off", "scheduled": {"enabled": 1}, "last_hot_ts": NOW - DAY},
        0,
        H,
        False,
    ),
    _case("disabled-no-explicit-timer", {"status": "off", "last_hot_ts": NOW - DAY}, 0, H, False),
]


def _timer(**kw: Any) -> dict[str, Any]:
    return {
        "status": "ok",
        "scheduled": {"enabled": 1, "start_hour": 12, "duration_min": 60, "interval": 1, **kw},
    }


HYGIENE += [
    _case("weekly-day-exact-start", _timer(), 0, H, False),
    _case("weekly-different-day", _timer(interval=2), 0, H, True),
    _case("hour-before-inclusive", _timer(), -2 * H, -H, False),
    _case("hour-before-clear", _timer(), -2 * H, -H - 1, True),
    _case("recovery-boundary-inclusive", _timer(), 3 * H, 4 * H, False),
    _case("after-recovery-clear", _timer(), 3 * H + 1, 4 * H, True),
    _case("unknown-weekday-conservative", _timer(interval=None), 0, H, False),
    _case("daily-interval", _timer(interval=0), 0, H, False),
    _case("fractional-weekday-conservative", _timer(interval=2.5), 0, H, False),
    _case("timer-off-contradiction", _timer(enabled=0), 4 * H, 5 * H, False),
    _case("timer-absent-enabled", _timer(enabled=None), 4 * H, 5 * H, False),
    _case("invalid-negative-hour", _timer(start_hour=-1), 4 * H, 5 * H, False),
    _case("invalid-24hour", _timer(start_hour=24), 4 * H, 5 * H, False),
    _case("invalid-temperature-like-hour", _timer(start_hour="12"), 4 * H, 5 * H, False),
    _case("nonfinite-hour", _timer(start_hour=float("nan")), 4 * H, 5 * H, False),
    _case("zero-duration", _timer(duration_min=0), 4 * H, 5 * H, False),
    _case("excess-duration", _timer(duration_min=361), 4 * H, 5 * H, False),
    _case("maximum-duration-holds-window", _timer(duration_min=360), 7 * H, 8 * H, False),
    _case("fractional-start-overlap", _timer(start_hour=12.5), -H, -H / 2, False),
    _case(
        "prior-night-carries-over",
        _timer(start_hour=23, interval=7, duration_min=360),
        -12 * H,
        -11 * H,
        False,
    ),
    _case("prior-night-ended", _timer(start_hour=23, interval=7, duration_min=60), 0, H, True),
    _case("following-day-window", _timer(interval=2, start_hour=0), 11 * H, 12 * H, False),
    _case("following-day-outside", _timer(interval=2, start_hour=0), 9 * H, 11 * H - 1, True),
    _case("timer-string-on-supported", _timer(enabled="on"), 0, H, False),
    _case("timer-string-off-invalid", _timer(enabled="off"), 4 * H, 5 * H, False),
]


# 37 cases
@pytest.mark.parametrize(("hygiene", "a", "b", "expected"), HYGIENE)
def test_hygiene_window(hygiene: dict[str, Any], a: float, b: float, expected: bool) -> None:
    assert comfort.hygiene_clear({"legionella": hygiene}, NOW + a, NOW + b, UTC) is expected


# Forecast scoring: actual endpoint and delivery freshness are distinct clocks.
VALIDATION = [
    _case("initial-zero-temperature", {"temp": 0.0}, True),
    _case("initial-upper-range", {"temp": 90.0}, True),
    _case("initial-negative", {"temp": -0.1}, False),
    _case("initial-too-hot", {"temp": 90.1}, False),
    _case("initial-nan", {"temp": float("nan")}, False),
    _case("initial-positive-infinity", {"temp": float("inf")}, False),
    _case("initial-missing-temp", {"temp": None}, False),
    _case("initial-loss-zero", {"loss_kph": 0}, True),
    _case("initial-loss-max", {"loss_kph": 2}, True),
    _case("initial-loss-over-max", {"loss_kph": 2.00001}, False),
    _case("initial-loss-negative", {"loss_kph": -0.00001}, False),
    _case("initial-loss-nonfinite", {"loss_kph": float("nan")}, False),
    _case("initial-source-absent", {"source": ""}, False),
    _case("initial-reading-at-freshness-limit", {"observed_at": NOW - 120}, True),
    _case("initial-reading-expired", {"observed_at": NOW - 121}, False),
    _case("initial-future-report", {"observed_at": NOW + 1}, False),
]


@pytest.mark.parametrize(("kw", "expected"), VALIDATION)
def test_temperature_initial_contract(kw: dict[str, Any], expected: bool) -> None:
    params = dict(now=NOW, temp=50.0, observed_at=NOW, source="sensor-a", loss_kph=0.5)
    params.update(kw)
    got = validation.advance({}, **params)
    assert ("pending" in got) is expected


ENDPOINTS = [
    _case("one-second-before-due", -1, 0, "same", 50.0, False),
    _case("due-actual-current", 0, 0, "same", 48.0, True),
    _case("due-actual-delayed", 0, 119, "same", 49.0, True),
    _case("due-at-delivery-limit", 0, 120, "same", 47.0, True),
    _case("due-delivery-expired", 0, 121, "same", 47.0, False),
    _case("due-offset-middle", 60, 20, "same", 46.0, True),
    _case("observation-window-last-second", 120, 0, "same", 46.0, True),
    _case("observation-window-last-delayed", 120, 120, "same", 46.0, True),
    _case("actual-outside-window", 121, 0, "same", 46.0, False),
    _case("future-endpoint", 0, -1, "same", 47.0, False),
    _case("source-changed-exact-time", 0, 0, "different", 47.0, False),
    _case("empty-source", 0, 0, "", 47.0, False),
    _case("invalid-endpoint-unknown", 0, 0, "same", None, False),
    _case("invalid-endpoint-range", 0, 0, "same", 100.0, False),
    _case("invalid-endpoint-infinity", 0, 0, "same", float("inf"), False),
    _case("valid-cold-endpoint", 60, 0, "same", 0.0, True),
]


@pytest.mark.parametrize(("offset", "lag", "source", "temp", "expected"), ENDPOINTS)
def test_temperature_outcome_contract(
    offset: int, lag: int, source: str, temp: float | None, expected: bool
) -> None:
    initial = validation.advance(
        {}, now=NOW, temp=50.0, observed_at=NOW, source="same", loss_kph=0.5
    )
    report = NOW + validation.HORIZON_S + offset
    result = validation.advance(
        initial, now=report + lag, temp=temp, observed_at=report, source=source, loss_kph=None
    )
    assert bool(result.get("rows")) is expected


# A paired temperature shadow model must not certify a bad secondary reading.
PAIR_INITIAL = [
    _case("lower-warmer-than-secondary", 50, 40, 0, "same", True),
    _case("equal-probes", 45, 45, 0, "same", True),
    _case("higher-secondary", 40, 50, 0, "same", True),
    _case("negative-primary", -1, 50, 0, "same", False),
    _case("negative-secondary", 40, -1, 0, "same", False),
    _case("high-primary", 91, 50, 0, "same", False),
    _case("high-secondary", 40, 91, 0, "same", False),
    _case("missing-secondary", 40, None, 0, "same", False),
    _case("missing-primary", None, 50, 0, "same", False),
    _case("secondary-bool", 40, True, 0, "same", False),
    _case("primary-bool", False, 50, 0, "same", False),
    _case("secondary-nan", 40, float("nan"), 0, "same", False),
    _case("primary-infinity", float("inf"), 50, 0, "same", False),
    _case("future-pair", 40, 50, 1, "same", False),
    _case("expired-pair", 40, 50, -121, "same", False),
    _case("no-source", 40, 50, 0, "", False),
]


@pytest.mark.parametrize(("a", "b", "offset", "source", "expected"), PAIR_INITIAL)
def test_paired_initial_contract(
    a: float | None, b: float | None, offset: int, source: str, expected: bool
) -> None:
    got = pair.advance({}, now=NOW, source=source, primary=a, secondary=b, observed_at=NOW + offset)
    assert bool(got.get("pending")) is expected


PAIR_END = [
    _case("outcome-without-secondary", 0, 0, 45, None, "same", True),
    _case("outcome-secondary-nan", 0, 0, 45, float("nan"), "same", True),
    _case("outcome-before-due", -1, 1, 45, 50, "same", False),
    _case("outcome-after-due", 1, 0, 45, 50, "same", True),
    _case("outcome-source-switch", 0, 0, 45, 50, "other", False),
    _case("outcome-missing-primary", 0, 0, None, 50, "same", False),
    _case("outcome-boolean-primary", 0, 0, True, 50, "same", False),
    _case("outcome-closed-window", 120, 120, 45, 50, "same", True),
    _case("outcome-expired-delivery", 0, 121, 45, 50, "same", False),
    _case("outcome-past-window", 121, 0, 45, 50, "same", False),
]


@pytest.mark.parametrize(("offset", "lag", "a", "b", "source", "expected"), PAIR_END)
def test_paired_outcome_contract(
    offset: int, lag: int, a: float | None, b: float | None, source: str, expected: bool
) -> None:
    start = pair.advance({}, now=NOW, source="same", primary=48, secondary=53, observed_at=NOW)
    at = NOW + pair.HORIZON_S + offset
    got = pair.advance(start, now=at + lag, source=source, primary=a, secondary=b, observed_at=at)
    assert bool(got.get("rows")) is expected


# Solar residual is a measured, fresh, bias-qualified forecast, not gross PV.
def solar() -> dict[str, Any]:
    return {
        "ts": NOW,
        "bias_used": True,
        "soc": 80,
        "battery": {"capacity_kwh": 10},
        "plan": {
            "base_src": "learned",
            "battery_short_kwh": 0,
            "rows": [{"ts": NOW, "spare": 1.5}, {"ts": NOW + H, "spare": 2.5}],
        },
    }


SOLAR = [
    _case("valid-no-battery", {}, {}, False, 0, None, {NOW: 1.5, NOW + H: 2.5}),
    _case("valid-battery-with-surplus", {}, {}, True, 0, None, {NOW: 1.5, NOW + H: 2.5}),
    _case("forecast-future", {"ts": NOW + 1}, {}, False, 0, None, {}),
    _case("forecast-stale", {"ts": NOW - H - 1}, {}, False, 0, None, {}),
    _case("forecast-age-boundary", {"ts": NOW - H}, {}, False, 0, None, {NOW: 1.5, NOW + H: 2.5}),
    _case("no-forecast-time", {"ts": None}, {}, False, 0, None, {}),
    _case("nonfinite-forecast-time", {"ts": float("nan")}, {}, False, 0, None, {}),
    _case("bias-correction-off", {"bias_used": False}, {}, False, 0, None, {}),
    _case("bias-correction-missing", {"bias_used": None}, {}, False, 0, None, {}),
    _case("unlearned-baseline", {}, {"base_src": "default"}, False, 0, None, {}),
    _case("battery-needs-charge", {}, {"battery_short_kwh": 0.001}, True, 0, None, {}),
    _case("battery-unknown-shortfall", {}, {"battery_short_kwh": None}, True, 0, None, {}),
    _case("battery-soc-missing", {"soc": None}, {}, True, 0, None, {}),
    _case("battery-capacity-missing", {"battery": {}}, {}, True, 0, None, {}),
    _case("battery-capacity-zero", {"battery": {"capacity_kwh": 0}}, {}, True, 0, None, {}),
    _case(
        "battery-unconfigured-no-capacity-needed",
        {"battery": {}, "soc": None},
        {},
        False,
        0,
        None,
        {NOW: 1.5, NOW + H: 2.5},
    ),
    _case("past-row-excluded", {}, {}, False, 1, None, {NOW + H: 2.5}),
    _case(
        "previous-accepted-hour-discount",
        {},
        {},
        False,
        60,
        NOW,
        {NOW: 1.5 * (1 - 60 / H), NOW + H: 2.5},
    ),
    _case(
        "previous-hour-discount-boundary",
        {},
        {},
        False,
        120,
        NOW,
        {NOW: 1.5 * (1 - 120 / H), NOW + H: 2.5},
    ),
    _case("previous-hour-expired", {}, {}, False, 121, NOW, {NOW + H: 2.5}),
    _case("unknown-row-time", {}, {"rows": [{"ts": None, "spare": 3}]}, False, 0, None, {}),
    _case("unknown-residual", {}, {"rows": [{"ts": NOW, "spare": None}]}, False, 0, None, {}),
    _case(
        "nonfinite-residual", {}, {"rows": [{"ts": NOW, "spare": float("inf")}]}, False, 0, None, {}
    ),
    _case(
        "negative-residual-zero",
        {},
        {"rows": [{"ts": NOW, "spare": -1}]},
        False,
        0,
        None,
        {NOW: 0.0},
    ),
    _case(
        "zero-residual-valid", {}, {"rows": [{"ts": NOW, "spare": 0}]}, False, 0, None, {NOW: 0.0}
    ),
    _case(
        "boolean-residual-invalid", {}, {"rows": [{"ts": NOW, "spare": True}]}, False, 0, None, {}
    ),
    _case(
        "partial-hour-before-issue",
        {"ts": NOW + 60},
        {"rows": [{"ts": NOW, "spare": 2.5}]},
        False,
        60,
        NOW,
        {},
    ),
    _case(
        "next-hour-after-issue",
        {"ts": NOW + 60},
        {"rows": [{"ts": NOW + H, "spare": 2.5}]},
        False,
        60,
        NOW,
        {NOW + H: 2.5},
    ),
    _case("empty-rows", {}, {"rows": []}, False, 0, None, {}),
    _case("null-rows", {}, {"rows": None}, False, 0, None, {}),
]


@pytest.mark.parametrize(("outer", "plan", "battery", "elapsed", "pending", "expected"), SOLAR)
def test_solar_residual_contract(
    outer: dict[str, Any],
    plan: dict[str, Any],
    battery: bool,
    elapsed: int,
    pending: float | None,
    expected: dict[float, float],
) -> None:
    row = solar()
    row.update(outer)
    row["plan"].update(plan)
    assert extra.surplus(
        row, NOW + elapsed, battery_configured=battery, pending_start=pending
    ) == pytest.approx(expected)


# Restored prospective journals cannot acquire new observations by corruption.
def journal() -> dict[str, Any]:
    return forecast.update(
        forecast.restore(None),
        now=NOW,
        zone=UTC,
        source="a" * 64,
        report={
            "date": datetime.fromtimestamp(NOW, UTC).date().isoformat(),
            "days": 12,
            "week": [[], [(420, 2.0, 0.8)]],
            "observation_cutoff": NOW,
        },
        observations={},
    )


RESTORE = [
    _case("schema-wrong-type", {"version": "1"}, {}),
    _case("invalid-epoch-type", {"generation": "1"}, {}),
    _case("boolean-epoch", {"generation": True}, {}),
    _case("nonlist-records", {"rows": {}}, {}),
    _case("invalid-source-id-length", {"source": "x" * 63}, {}),
    _case("invalid-source-id-type", {"source": 1}, {}),
    _case("empty-row-date", {}, {"day": ""}),
    _case("row-generation-negative", {}, {"generation": -1}),
    _case("row-generation-future", {}, {"generation": 2}),
    _case("row-end-before-start", {}, {"end": NOW}),
    _case("row-cutoff-future", {}, {"observation_cutoff": NOW + 1}),
    _case("row-cutoff-nan", {}, {"observation_cutoff": float("nan")}),
    _case("forecast-negative-minute", {}, {"forecast": [[-1, 1, 0.8]]}),
    _case("forecast-invalid-minute", {}, {"forecast": [[1440, 1, 0.8]]}),
    _case("forecast-negative-energy", {}, {"forecast": [[420, -1, 0.8]]}),
    _case("forecast-infinite-energy", {}, {"forecast": [[420, float("inf"), 0.8]]}),
    _case("forecast-negative-probability", {}, {"forecast": [[420, 1, -0.01]]}),
    _case("forecast-probability-over-one", {}, {"forecast": [[420, 1, 1.01]]}),
    _case("forecast-incomplete-event", {}, {"forecast": [[420, 1]]}),
    _case("pair-label-without-score", {}, {"pair_status": "scored"}),
    _case("scored-no-payload", {}, {"status": "scored"}),
    _case("score-impossible-hit", {}, {"status": "scored", "score": [1, 1, 2, 0.0]}),
    _case("score-nonfinite-error", {}, {"status": "scored", "score": [1, 1, 1, float("nan")]}),
    _case("score-malformed-length", {}, {"status": "scored", "score": [1, 1, 1]}),
]


@pytest.mark.parametrize(("outer", "entry"), RESTORE)
def test_prospective_restore_contract(outer: dict[str, Any], entry: dict[str, Any]) -> None:
    row = journal()
    row["rows"][0].update(entry)
    row.update(outer)
    assert forecast.restore(row) == forecast.restore(None)


# Quiet cooling must be observed over one whole continuous window.
LOSS = [
    _case("slow-cooling", 0.25, None, True),
    _case("absolutely-flat", 0.0, None, True),
    _case("coarse-thermometer-tiny-rise", -0.05, None, True),
    _case("genuine-warming", -0.2, None, False),
    _case("large-gradual-drop", 2.0, None, False),
    _case("missing-one-minute", 0.2, "1_gap", True),
    _case("missing-two-minutes", 0.2, "2_gap", False),
    _case("duplicate-reading-time", 0.2, "duplicate", False),
    _case("reverse-reading-time", 0.2, "reverse", False),
    _case("tap-event", 0.2, "draw", False),
    _case("warm-water-mixing", 0.2, "mix", False),
    _case("nonfinite-temperature", 0.2, "nan", False),
    _case("unqualified-low-temp", 0.2, "low", False),
    _case("unqualified-high-temp", 0.2, "high", False),
    _case("window-too-short", 0.2, "short", False),
    _case("window-far-too-long", 0.2, "long", False),
    _case("unexpected-grade-change", 0.2, "curve", False),
    _case("minor-sensor-step", 0.2, "step", True),
]


@pytest.mark.parametrize(("rate", "mutation", "expected"), LOSS)
def test_standing_loss_window_contract(rate: float, mutation: str | None, expected: bool) -> None:
    points = [(NOW + i * 60, 52.0 - rate * i / 60) for i in range(181)]
    if mutation == "1_gap":
        points.pop(50)
    elif mutation == "2_gap":
        del points[50:52]
    elif mutation == "duplicate":
        points[50] = (points[49][0], points[50][1])
    elif mutation == "reverse":
        points[50] = (points[48][0], points[50][1])
    elif mutation == "draw":
        points = [(t, v - (2 if i >= 90 else 0)) for i, (t, v) in enumerate(points)]
    elif mutation == "mix":
        points = [(t, v + (2 if i >= 90 else 0)) for i, (t, v) in enumerate(points)]
    elif mutation == "nan":
        points[50] = (points[50][0], float("nan"))
    elif mutation == "low":
        points[50] = (points[50][0], 29.9)
    elif mutation == "high":
        points[50] = (points[50][0], 65.1)
    elif mutation == "short":
        points.pop()
    elif mutation == "long":
        points.extend((NOW + i * 60, 52.0 - rate * i / 60) for i in range(181, 185))
    elif mutation == "curve":
        points = [
            (t, v + (0.02 * i if i <= 90 else 0.02 * (180 - i))) for i, (t, v) in enumerate(points)
        ]
    elif mutation == "step":
        points = [(t, v - (0.2 if i >= 90 else 0)) for i, (t, v) in enumerate(points)]
    assert (loss.estimate(points) is not None) is expected
