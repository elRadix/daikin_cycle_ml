"""Fresh regression contracts for alert delivery, counter integrity and observed ML evidence."""
from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml.engine import notification_engine as ne
from custom_components.daikin_cycle_ml.engine import runtime_source as rs
from custom_components.daikin_cycle_ml.engine.defrost_evidence import DefrostEvidence, Observation
from custom_components.daikin_cycle_ml.ml.behaviour_baseline import (
    BEHAVIOUR_DIMS,
    READY_SAMPLES,
    BehaviourBaseline,
)
from tests.test_701_merge_and_defrost_measurements import _defrost_rollup
from tests.test_717_718_report_regressions import db as db
from tests.test_coordinator_alerts import _bare_coord

NOW = 1_798_500_000.0

# Each alert has its own opt-out, dedicated aggregation setting and severity.
# Exercise these jointly against a frozen clock, not the existing test corpus.
@pytest.mark.parametrize("kind", list(ne.BINARY_ALERT_MAP))
@pytest.mark.parametrize("scenario", ["rollback", "same-window", "expired-window", "opt-out", "quiet"])
def test_alert_clock_and_filter_contract(kind, scenario):
    alert_type, severity, _ = ne.BINARY_ALERT_MAP[kind]
    local_noon = datetime(2026, 12, 29, 12, tzinfo=UTC).timestamp()
    now = local_noon
    # Deliberately override the per-kind duration (includes the unusually
    # long-lived alert types), and preserve explicit filter priority.
    opts = {f"alert_agg_{alert_type}_min": 11.0, "alert_aggregation_minutes": 11.0}
    last, expected = {}, True
    if scenario == "rollback":
        last[alert_type] = now + 3600
    elif scenario == "same-window":
        last[alert_type] = now - 659
        expected = False
    elif scenario == "expired-window":
        last[alert_type] = now - 660
    elif scenario == "opt-out":
        opts[f"alert_enabled_{alert_type}"] = False
        expected = False
    else:
        opts.update(quiet_hours_enabled=True, quiet_hours_start="11:00", quiet_hours_end="13:00")
        expected = severity == ne.SEV_CRITICAL
    result = ne.evaluate_alerts({kind: True}, opts, now, last, zone=UTC)
    assert [a.alert_type for a in result] == ([alert_type] if expected else [])


STANDALONE = {
    "cop_low": ("_maybe_notify_cop_low", {"cop": 1.1, "samples_today": 50}),
    "stooklijn_advies": ("_maybe_notify_stooklijn", {"state": "lower_lwt", "step_c": 2,
        "betrouwbaarheid": 0.99, "besparing_cop_pct": 12, "comfort_impact": 0.0, "samples": 50}),
}


@pytest.mark.parametrize("kind", list(STANDALONE))
@pytest.mark.parametrize("scenario", ["persistent-fails", "notify-fails", "both-fail", "no-channels",
                                      "clock-rollback", "recent-success"])
async def test_standalone_handoff_and_recovery(kind, scenario):
    method, payload = STANDALONE[kind]
    c = _bare_coord({
        "persistent_enabled": scenario not in ("no-channels", "notify-fails"),
        "alert_agg_cop_low_min": 30,
        "alert_agg_stooklijn_advies_min": 180,
    })
    c._alert_store = None
    c._resolve_cop_sample_mode = lambda: "heating"
    if scenario in ("notify-fails", "both-fail"):
        c.options["notify_service"] = "notify.test"
    c._dispatch_notify = AsyncMock(return_value=False)
    if scenario in ("persistent-fails", "both-fail"):
        c.hass.services.async_call.side_effect = RuntimeError("HA notification channel unavailable")
    if scenario in ("clock-rollback", "recent-success"):
        c._last_alert_sent[kind] = NOW + 7200 if scenario == "clock-rollback" else NOW - 1
    await getattr(c, method)(NOW, payload)
    if scenario == "clock-rollback":
        assert c._last_alert_sent[kind] == NOW
        c.hass.services.async_call.assert_awaited_once()
    elif scenario == "recent-success":
        assert c._last_alert_sent[kind] == NOW - 1
        c.hass.services.async_call.assert_not_awaited()
    else:
        assert kind not in c._last_alert_sent
        # A later scheduled/manual analysis has newly working delivery.
        c.options["persistent_enabled"] = True
        c.hass.services.async_call.side_effect = None
        await getattr(c, method)(NOW + 90, payload)
        assert c._last_alert_sent[kind] == NOW + 90


COUNTERS = [
    ("Stats: Defrosts today", rs.read_native_defrost_count, rs.defrost_count_today),
    ("Stats: Compressor starts today", rs.read_native_compressor_starts, rs.compressor_starts_today),
]


@pytest.mark.parametrize(("key", "reader", "resolver"), COUNTERS, ids=["defrost", "starts"])
@pytest.mark.parametrize(("value", "expected"), [
    (0, 0), (1.0, 1), ("3", 3), ("7.0", 7),
    (2.5, None), ("2.5", None), (0.1, None), (-1, None), ("-0.5", None),
    (True, None), (None, None), ("unknown", None), (float("nan"), None),
    (2**53, None),
], ids=["zero", "float-integer", "text-integer", "text-decimal-integer", "fraction-number",
        "fraction-text", "fraction-below-one", "negative", "negative-fraction", "boolean",
        "missing", "unknown", "nan", "out-of-precision"])
def test_physical_counter_is_an_integer(key, reader, resolver, value, expected):
    attrs = {key: value}
    assert reader(attrs) == expected
    assert resolver(attrs, 9) == ((9, "computed") if expected is None else (expected, "native"))


@pytest.mark.parametrize(("raw", "expected"), [
    ({"buh_total_s": 180}, 3), ({"defrost_count": None}, 3),
    ({"defrost_count": True}, 3), ({"defrost_count": 1.5}, 3),
    ({"defrost_count": -1}, 3), ({"defrost_count": "2"}, 3),
    ({"defrost_count": 2**53}, 3), ({"defrost_count": 0}, 0),
    ({"defrost_count": 8}, 8), (None, 3),
], ids=["legacy-no-count", "explicit-null", "boolean", "fraction", "negative",
        "text", "out-of-precision", "observed-zero", "observed-count", "no-runtime-row"])
async def test_weekly_alert_preserves_unknown_counter_fallback(db, monkeypatch, raw, expected):
    day = datetime.fromtimestamp(NOW, UTC).date().isoformat()
    conn = db._require()
    await conn.execute(
        "INSERT INTO daily_summary(day,mode,cycles,total_duration_s,defrost_count,updated_ts) VALUES(?,?,?,?,?,?)",
        (day, "heating", 4, 3600, 3, NOW),
    )
    await conn.commit()
    if raw is not None:
        await db.async_set_model_state("runtime_acc." + day, raw)
    # Use the same actual SQLite + coordinator path as the measured-defrost tests.
    c = await _defrost_rollup(db, NOW - 7 * 86400, monkeypatch)
    assert c._defrost_7d_sum == expected
    assert c._defrost_7d["events_7d"] == expected


def sample(ts, source, op=None):
    return Observation(ts, source, True, "heating", op in ("defrost", "overlap"),
                       op in ("oil", "overlap"), False, -3, 1, 95, 800, -2 if op else 3, 0)


@pytest.mark.parametrize("operation", ["defrost", "oil", "overlap"])
@pytest.mark.parametrize("transition", ["same-start-different-source", "later-source", "restart"])
def test_reversal_history_has_source_bound_identity(operation, transition):
    e = DefrostEvidence()
    for ts, op in [(0, None), (60, operation), (120, None)]:
        e.observe(sample(NOW + ts, "pump-a", op))
    assert len(e.events) == 1
    if transition == "restart":
        restored = DefrostEvidence()
        restored.restore("pump-b", e.snapshot())
        e = restored
    offset = 240 if transition == "later-source" else 0
    for ts, op in [(0, None), (60, operation), (120, None)]:
        e.observe(sample(NOW + offset + ts, "pump-b", op))
    assert [row["source"] for row in e.events] == ["pump-a", "pump-b"]
    assert all(r["operation"] == operation for r in e.events)


NORMAL = dict(zip(BEHAVIOUR_DIMS, [3600, 5, 28, 4, 35, 3], strict=True))


@pytest.mark.parametrize("dim", BEHAVIOUR_DIMS)
@pytest.mark.parametrize("scenario", ["warming-up", "same-weather-band", "sparse-band-fallback",
                                      "unseen-mode", "missing-dimension", "persisted-mode-isolation"])
def test_ml_dimension_evidence_contract(dim, scenario):
    b = BehaviourBaseline()
    val = NORMAL[dim]
    for _ in range(READY_SAMPLES - (1 if scenario == "warming-up" else 0)):
        b.update("heating", {dim: val}, 5.0)
    if scenario == "same-weather-band":
        result = b.score("heating", {dim: val}, 5.0)
        assert result.groups_by_dim == {dim: "heating|4"}
        assert result.z[dim] == pytest.approx(0.0)
    elif scenario == "sparse-band-fallback":
        result = b.score("heating", {dim: val}, -1.0)
        assert result.groups_by_dim == {dim: "heating"}
    elif scenario == "persisted-mode-isolation":
        # DHW in same weather has a materially different baseline.
        for _ in range(READY_SAMPLES):
            b.update("dhw", {dim: val * 1.5}, 5.0)
        saved = BehaviourBaseline.from_dict(b.to_dict())
        assert saved.sample_count("dhw") == READY_SAMPLES
        assert saved.score("dhw", {dim: val * 1.5}, 5.0).z[dim] == pytest.approx(0.0, abs=1e-4)
        assert saved.score("heating", {dim: val}, 5.0).z[dim] == pytest.approx(0.0, abs=1e-4)
    elif scenario == "unseen-mode":
        assert not b.score("cooling", {dim: val}, 5.0).z
    elif scenario == "missing-dimension":
        scored, alert = b.observe("heating", {dim: None}, 5.0)
        assert not scored.z and not alert
        assert b.sample_count("heating") == READY_SAMPLES
    else:
        assert not b.score("heating", {dim: val}, 5.0).z
