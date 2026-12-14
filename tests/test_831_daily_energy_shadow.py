"""Chronological offline tests for #831 daily heating electricity drift."""
import datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo

import aiosqlite
import pytest

from custom_components.daikin_cycle_ml.engine import daily_energy_shadow as model
from custom_components.daikin_cycle_ml.storage import daily_energy_shadow as adapter, reports
from tests.test_508_period_reports_coordinator import _mk_db
from tools.ingest_db import load

TZ = ZoneInfo("Europe/Brussels")
FIT = {"published": True, "ua_w_k": 160, "gains_w": 0, "t_out_range": [-2, 11]}
COP = {str(b): {"cop": 3 + b * .08} for b in range(-2, 12, 2)}


def sample_day(day, outdoor, *, fault=1, cofire=False, zone=TZ, **data_overrides):
    seconds = reports.day_length_s(day, zone)
    heat = .16 * (20 - outdoor) * seconds / 3600
    # Match the underlying band's exact linear weather curve.
    cop = 3 + (outdoor - 1) * .08
    return model.Day(day, seconds, {
        "all": {"finalised": True, "data": {
            "day_len_s": seconds, "indoor_mean": 20., "indoor_s": seconds,
            "outdoor_mean": outdoor, "outdoor_reference_s": seconds,
            "heat_sh_s": seconds, "heat_sh_signed_kwh": heat, **data_overrides}},
        "heating": {"finalised": True, "data": {
            "el_kwh": heat / cop * fault, "th_kwh": heat, "runtime_s": 20000,
            "outdoor_run_mean": outdoor}},
    }, cofire)


def test_same_comfort_no_weather_mix_artifact_and_consecutive_fault():
    start = dt.date(2026, 3, 10)
    dates = [(start + dt.timedelta(days=i)).isoformat() for i in range(24)]
    pre = [model.residual(sample_day(d, 1), FIT, COP) for d in dates[:10]]
    # Healthy cold -> warm weather causes actual kWh to move substantially.
    held = [model.residual(sample_day(d, 9), FIT, COP) for d in dates[10:15]]
    held += [model.residual(sample_day(d, 1, fault=1.35), FIT, COP) for d in dates[15:18]]
    held += [model.residual(sample_day(dates[18], 1, cofire=True), FIT, COP)]
    held += [model.residual(sample_day(d, 1, fault=1.35), FIT, COP) for d in dates[19:21]]
    held += [model.residual(sample_day(dates[22], 1, fault=1.35), FIT, COP)]
    out = model.judge(pre, held)
    assert [row["status"] for row in out["rows"]] == [
        *["normal"] * 5, "watch", "watch", "candidate", "unscored", "watch", "watch", "watch",
    ]
    assert [row["streak"] for row in out["rows"]][-4:] == [0, 1, 2, 1]
    # The unnormalized comparator fires on the same fault-free shift across regimes.
    assert sum(abs(r["observed_kwh"] / pre[0]["observed_kwh"] - 1) >= .18 for r in held[:5]) == 5
    assert sum(r["status"] == "candidate" for r in out["rows"][:5]) == 0


@pytest.mark.parametrize(("day", "hours"), [("2026-03-29", 23), ("2026-10-25", 25)])
def test_dst_hours_are_normalized_not_compared_as_24(day, hours):
    row = sample_day(day, 1)
    assert row.seconds == 3600 * hours
    assert model.residual(row, FIT, COP)["residual"] == pytest.approx(0)
    wrong = sample_day(day, 1, day_len_s=86400)
    assert model.residual(wrong, FIT, COP)["reason"] == "ambiguous_day_bounds"


def test_abstain_without_data_and_for_noisy_supported_weather():
    d = "2026-01-02"
    assert model.residual(model.Day(d, 86400, {}), FIT, COP)["reason"] == "missing_or_unfinalized"
    assert model.residual(sample_day(d, 1, indoor_s=30), FIT, COP)["reason"] == "incomplete_measurement"
    assert model.residual(sample_day(d, 1, outdoor_reference_s=0), FIT, COP)["reason"] == "incomplete_measurement"
    assert model.residual(sample_day(d, -8), FIT, COP)["reason"] == "outside_weather_support"
    assert model.residual(sample_day(d, 1), FIT, {"0": COP["0"], "8": COP["8"]})["reason"] == "outside_cop_support"
    assert model.residual(sample_day(d, 1), {**FIT, "solar_w": 100}, COP)["reason"] == "sun_missing"
    assert model.judge([], [])["reason"] == "not_enough_calibration"


async def test_public_fixture_read_only_abstains_without_enough_calibration(tmp_path):
    fixture = Path(__file__).parent / "fixtures/db/epra12eav3_20261206.sql.gz"
    db_path = tmp_path / "public_fixture.db"
    load(fixture, db_path).close()
    async with aiosqlite.connect(db_path.as_uri() + "?mode=ro", uri=True) as conn:
        conn.row_factory = aiosqlite.Row
        run = dict(calibration_start="2026-11-15", evaluation_start="2026-12-01",
                   through="2026-12-05", tz=TZ, gas_assisted=False, electricity_verified=True)
        out = await adapter.replay(conn, **run)
        assert len(out["rows"]) == 5
        assert out["calibration_days"] < model.MIN_CALIBRATION_DAYS
        assert all(r["status"] == "unscored" for r in out["rows"])
        assert await adapter.replay(conn, **run) == out
        assert (await adapter.replay(conn, **{**run, "gas_assisted": True}))["reason"] == "gas_assisted_or_unverified"
        assert (await adapter.replay(conn, **{**run, "electricity_verified": False}))["reason"] == "electricity_unverified"


async def test_adapter_freezes_prior_model_and_masks_raw_cofire(tmp_path):
    db = await _mk_db(tmp_path)
    try:
        conn = db._require()
        start = dt.date(2026, 1, 1)
        dates = [(start + dt.timedelta(days=i)).isoformat() for i in range(47)]
        for idx, d in enumerate(dates):
            outdoor = [-1.,1.,3.,5.,7.,9.][idx % 6]
            row = sample_day(d, outdoor, fault=1.4 if idx >= 42 else 1)
            await reports.upsert_days(conn, [(d, mode, dict(value["data"]), [], True) for mode, value in row.modes.items()])
        cofire_day = dates[45]
        h = reports.day_start_ts(cofire_day, TZ) + 3600
        await conn.execute("INSERT INTO cop_samples (ts, cop, boiler_active) VALUES (?,3,1)",(h,))
        await conn.commit()
        kwargs = dict(calibration_start=dates[30], evaluation_start=dates[42], through=dates[-1],
                      tz=TZ, gas_assisted=False, electricity_verified=True)
        out = await adapter.replay(conn, **kwargs)
        assert out["fit_published"] and out["trained_days"] == 30
        assert out["calibration_days"] == 12
        assert [r["status"] for r in out["rows"]] == ["watch", "watch", "candidate", "unscored", "watch"]
        assert out["rows"][3]["reason"] == "combined_heat"
        assert await adapter.replay(conn, **kwargs) == out
    finally:
        await db.async_close()


def test_gradual_drift_does_not_update_frozen_reference():
    start = dt.date(2026, 2, 1)
    dates = [(start + dt.timedelta(days=i)).isoformat() for i in range(18)]
    pre = [model.residual(sample_day(d, 1), FIT, COP) for d in dates[:10]]
    grows = [1.01, 1.06, 1.12, 1.17, 1.20, 1.24, 1.28, 1.34]
    held = [model.residual(sample_day(d, 1, fault=f), FIT, COP) for d, f in zip(dates[10:], grows, strict=True)]
    prefix = model.judge(pre, held[:-2])
    whole = model.judge(pre, held)
    assert whole["rows"][:-2] == prefix["rows"]  # no look-ahead
    assert whole["reference_residual"] == prefix["reference_residual"] == 0
    assert [r["status"] for r in whole["rows"]] == ["normal"] * 4 + ["watch"] * 2 + ["candidate"] * 2


def test_rejects_mixed_mode_missing_heating_power_and_insufficient_models():
    d = "2026-01-02"
    row = sample_day(d, 1)
    mixed = model.Day(d, row.seconds, {**row.modes, "cooling": {"data": {"runtime_s": 30}}})
    no_power = model.Day(d, row.seconds, {**row.modes, "heating": {
        "finalised": True, "data": {**row.modes["heating"]["data"], "el_kwh": None},
    }})
    assert model.residual(mixed, FIT, COP)["reason"] == "mixed_mode"
    assert model.residual(no_power, FIT, COP)["reason"] == "no_heating_electricity"
    assert model.residual(row, {"published": False}, COP)["reason"] == "no_frozen_heat_model"
    assert model.residual(row, FIT, {"0": COP["0"]})["reason"] == "outside_cop_support"
    assert model.residual(row, {**FIT, "gains_w": 3000}, COP)["reason"] == "low_expected_energy"


async def test_window_limit_and_reference_exclusions_do_not_remove_heldout_days(tmp_path):
    db = await _mk_db(tmp_path)
    try:
        conn = db._require()
        kwargs = dict(calibration_start="2026-01-01", evaluation_start="2026-01-03",
                      through="2026-01-04", tz=TZ, gas_assisted=False, electricity_verified=True)
        with pytest.raises(ValueError, match="within 90"):
            await adapter.replay(conn, **{**kwargs, "through": "2026-04-04"})
        out = await adapter.replay(conn, **kwargs,
                                   excluded_reference_days=frozenset({"2026-01-02", "2026-01-03"}))
        assert [r["day"] for r in out["rows"]] == ["2026-01-03", "2026-01-04"]
        assert out["calibration_days"] == 0
    finally:
        await db.async_close()
