"""Chronological, source-scoped shadow evidence for the second probe."""

from custom_components.daikin_cycle_ml.engine import dhw_probe_validation as p


def test_chronological_shadow_comparison():
    state = {}
    t = 0.0
    # Alternating synthetic outcomes; use distinct slots and keep the ending
    # reading out of the training features of the forecast being evaluated.
    for i in range(18):
        gap = 8.0 if i % 2 else -8.0
        observed = 44.0 if gap > 0 else 40.0
        state = p.advance(state, now=t, source="tank-a", primary=42, secondary=42+gap, observed_at=t)
        assert (state["pending"]["predictions"] is not None) == (i >= 8)
        state = p.advance(state, now=t+1800, source="tank-a", primary=observed, secondary=None, observed_at=t+1800)
        t += 3600
    assert {row["group"] for row in state["rows"]} == {-1, 1}
    result = p.summarize(state)
    assert result["status"] == "comparison_available"
    assert result["scope"] == "future_r5t_temperature_only"
    assert result["probe_role"] == "unverified"
    assert result["scored_pairs"] == 10 and result["paired_mae_c"] == 0
    assert result["r5t_only_mae_c"] > 1


def test_stale_missing_new_source_and_expiry():
    assert p.advance({}, now=float("nan"), source="tank-a", primary=50, secondary=55, observed_at=0) == {}
    assert p.advance({}, now=0, source="", primary=50, secondary=55, observed_at=0) == {}
    state = p.advance({}, now=0, source="tank-a", primary=True, secondary="50", observed_at=0)
    assert "pending" not in state
    state = p.advance(state, now=0, source="tank-a", primary=-1, secondary=50, observed_at=0)
    assert "pending" not in state
    state = p.advance(state, now=0, source="tank-a", primary=50, secondary=49, observed_at=1)
    assert "pending" not in state
    state = p.advance(state, now=0, source="tank-a", primary=50, secondary=49, observed_at=None)
    assert "pending" not in state
    state = p.advance(state, now=0, source="tank-a", primary=50, secondary=49, observed_at=0)
    assert state["pending"]["group"] == 0
    repeat = p.advance(state, now=1799, source="tank-a", primary=49, secondary=50, observed_at=1799)
    assert repeat == state
    expired = p.advance(state, now=1921, source="tank-a", primary=49, secondary=50, observed_at=1799)
    assert "pending" not in expired
    unknown = p.advance(state, now=1800, source="tank-b", primary=40, secondary=None, observed_at=1800)
    assert unknown == {"source": "tank-b"}
    after_week = p.advance({"source": "tank-a", "rows": [{"at": 0, "group": 0, "delta": 1}]},
                           now=p.WINDOW_S+1, source="tank-a", primary=40, secondary=None, observed_at=None)
    result = p.summarize(after_week)
    assert result["status"] == "insufficient_evidence" and result["training_pairs"] == 0
    assert result["r5t_only_mae_c"] is None and result["paired_mae_c"] is None


async def test_combined_v2_reports_persist_and_only_export_counts(hass, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from custom_components.daikin_cycle_ml import dhw_usage

    DhwUsage = dhw_usage.DhwUsage

    db = SimpleNamespace(async_get_model_state=AsyncMock(return_value={}), async_set_model_state=AsyncMock())
    tracker = DhwUsage(hass, SimpleNamespace(db=db))
    src = "sensor.tank"
    other = "sensor.other_tank"
    model = {"Unit model": "ETVX12S23EJ6V"}
    label = "2nd Domestic hot water temperature"
    monkeypatch.setattr(tracker, "_tank_observation", lambda: (40.0, 0.0, src))
    assert "paired_probe" not in await tracker.validation_summary()
    hass.states.async_set(src, "online", {"Unit model": "EPRA12EAV3", label: 49})
    assert "paired_probe" not in await tracker.validation_summary()
    hass.states.async_set(src, "online", model)
    assert "paired_probe" not in await tracker.validation_summary()
    hass.states.async_set(src, "online", {**model, label: 49})
    assert (await tracker.validation_summary())["paired_probe"]["training_pairs"] == 0
    monkeypatch.setattr(dhw_usage, "latest_source_report", lambda *_: 0.0)
    await tracker._record_temperature_validation(0.0, 40.0, 0.0, src)
    monkeypatch.setattr(dhw_usage, "latest_source_report", lambda *_: 1800.0)
    await tracker._record_temperature_validation(1800.0, 43.0, 1800.0, src)
    saved = db.async_set_model_state.call_args.args[1]
    db.async_get_model_state.return_value = saved
    assert (await tracker.validation_summary())["paired_probe"]["training_pairs"] == 1
    hass.states.async_set(other, "online", {**model, label: 45})
    monkeypatch.setattr(tracker, "_tank_observation", lambda: (40.0, 0.0, other))
    assert (await tracker.validation_summary())["paired_probe"]["training_pairs"] == 0


def test_forecast_window_starts_at_probe_observation_not_sampler_tick():
    state = p.advance({}, now=60.0, source="tank-a", primary=40, secondary=50, observed_at=0.0)
    # The next minute tick sees the reading taken exactly 30 minutes later.
    state = p.advance(state, now=1860.0, source="tank-a", primary=35, secondary=None, observed_at=1800.0)
    assert p.summarize(state)["training_pairs"] == 1
    assert state["rows"][0]["delta"] == -5


def test_followup_uses_measurement_time_even_when_processed_after_window():
    state = p.advance({}, now=0.0, source="tank-a", primary=40, secondary=50, observed_at=0.0)
    # The outcome was taken before the deadline and is still fresh at processing.
    matched = p.advance(state, now=1940.0, source="tank-a", primary=35, secondary=None, observed_at=1910.0)
    assert p.summarize(matched)["training_pairs"] == 1
    # A fresh reading taken after the deadline must not become an outcome.
    expired = p.advance(state, now=1940.0, source="tank-a", primary=35, secondary=None, observed_at=1921.0)
    assert p.summarize(expired)["training_pairs"] == 0
    assert "pending" not in expired


def test_repeated_issue_clock_cannot_erase_training_or_expiry():
    state = p.advance({}, now=1800, source="tank", primary=45, secondary=43, observed_at=1800)
    assert p.advance(state, now=0, source="tank", primary=40, secondary=40, observed_at=0) == state
    out = p.advance(state, now=3900, source="tank", primary=40, secondary=None, observed_at=3400)
    assert p.summarize(out)["expired_total"] == 1
    assert p.summarize(out)["reserve_and_reheat"] == "withheld"
