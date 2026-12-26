"""Modern held points are not new tank or small-draw observations."""

from custom_components.daikin_cycle_ml.engine import dhw_balance as balance
from custom_components.daikin_cycle_ml.engine import dhw_stock as stock
from custom_components.daikin_cycle_ml.engine import dhw_tank as tank
from tests.test_1668_shower_after_reheat import _site


def test_held_reheat_end_cannot_reconcile_detected_draws():
    series, runs = _site(20., 9.)
    # The modern capture has real reports, but no genuine end in the last
    # five minutes. Repeated state rows look fresh to the old balance.
    cutoff = series[-1][0] - 300
    held = [(ts, temp, f | tank.OBSERVED if ts <= cutoff else f) for ts, temp, f in series]
    raw = tank.draws(held, 230.)
    assert len(raw) == 2
    assert balance.reconcile(raw, held, runs, 230., 0.) == raw
    assert balance.reconcile(raw, held, runs, 230., None) == raw
    actual = [(ts, temp, f | tank.OBSERVED) for ts, temp, f in series]
    assert all(d["measured"] for d in balance.reconcile(tank.draws(actual, 230.), actual, runs, 230., 0.))


def test_held_or_hourly_end_does_not_calibrate_modern_stock():
    samples = []
    runs = []
    for i in range(5):
        start = i * 7200.
        runs.append(dict(start_ts=start, end_ts=start + 3600, kwh=8., compressor_only=True))
        samples.extend([(start, 39., tank.OBSERVED), (start + 3600, 54., tank.OBSERVED if i < 4 else 0)])
    learned = stock.learn(samples, runs, 230.)
    assert learned and learned["runs"] == 4
    samples[-1] = (samples[-1][0], 54., tank.OBSERVED | tank.HOURLY)
    assert stock.learn(samples, runs, 230.) == learned


def test_small_use_recovery_requires_contiguous_modern_reports():
    start = 1_800_000_000.
    a = start + 31 * 60
    first = (start, 54., tank.OBSERVED)
    observed = [first, (a, 54., tank.OBSERVED), (a + 60, 53.5, tank.OBSERVED)]
    assert len(balance._small(observed, start, a + 300, [], 0., 230.)) == 1
    # A held point cannot bridge the drop to the next genuine observation.
    held = [first, (a, 54., tank.OBSERVED), (a + 60, 53.5, 0), (a + 120, 53.5, tank.OBSERVED)]
    assert balance._small(held, start, a + 300, [], 0., 230.) == []
    hourly = [first, (a, 54., tank.OBSERVED), (a + 60, 53.5, tank.HOURLY | tank.OBSERVED),
              (a + 120, 53.5, tank.OBSERVED)]
    assert balance._small(hourly, start, a + 300, [], 0., 230.) == []
    missing = [first, (a, 54., tank.OBSERVED), (a + 180, 53.5, tank.OBSERVED)]
    assert balance._small(missing, start, a + 300, [], 0., 230.) == []
    legacy = [(ts, c, 0) for ts, c, _ in missing]
    assert len(balance._small(legacy, start, a + 300, [], 0., 230.)) == 1


def test_legacy_observation_boundary_preserves_estimate_but_not_new_holds():
    legacy = (0., 54., tank.HOURLY)
    held_before = (60., 54., 0)
    observed = (120., 54., tank.OBSERVED)
    held_after = (180., 54., 0)
    rebuilt_after = (240., 54., tank.OBSERVED | tank.HOURLY)
    assert balance.calibration_samples([legacy, held_before, observed, held_after, rebuilt_after]) == [legacy, held_before, observed]
    assert balance.calibration_samples([legacy, held_before]) == [legacy, held_before]


def _weak_trace(*, temperature: float = 54., fall: float = .6) -> list[tank.Sample]:
    start = 1_800_000_000.
    rows = [(start, temperature, tank.HEATING | tank.OBSERVED)]
    for i in range(1, 100):
        c = temperature - (fall / 3) * min(3, max(0, (i - 35) // 5))
        rows.append((start + i * 60, c, tank.OBSERVED))
    return rows


def test_weak_high_temperature_decline_is_diagnostic_not_a_draw():
    trace = _weak_trace()
    start = trace[0][0]
    actual = tank.draws(trace, 230.)
    assert actual == []
    candidates = balance.weak_use_candidates(trace, actual, .2, start)
    assert len(candidates) == 1
    assert candidates[0]["fall_k"] == .6
    assert set(candidates[0]) == {"start_ts", "end_ts", "fall_k"}
    assert candidates[0]["start_ts"] >= start + tank.SETTLE_S
    assert tank.usage(trace, 230., start, week_start=start)["draws_today"] == 0
    assert balance.weak_use_candidates(trace, actual, None, start) == []


def test_weak_diagnostic_excludes_standing_loss_cold_tank_and_known_draws():
    trace = _weak_trace()
    start = trace[0][0]
    cooling = [(ts, 54. - (ts - start) / 3600 * .2, f) for ts, _, f in trace]
    assert balance.weak_use_candidates(cooling, [], .2, start) == []
    assert balance.weak_use_candidates(_weak_trace(temperature=41.), [], .2, start) == []
    assert balance.weak_use_candidates(trace[1:], [], .2, start) == []
    known = [dict(ts=start + 30 * 60, end_ts=start + 80 * 60)]
    assert balance.weak_use_candidates(trace, known, .2, start) == []
    one_step = [(ts, 54. if ts < start + 40 * 60 else 53.5, f) for ts, _, f in trace]
    assert balance.weak_use_candidates(one_step, [], .2, start) == []
    assert balance.weak_use_candidates(trace, [], .2, start + 90 * 60) == []


def test_weak_diagnostic_requires_continuous_direct_reports():
    trace = _weak_trace()
    start = trace[0][0]
    for flags in (0, tank.OBSERVED | tank.HOURLY, tank.OBSERVED | tank.DEFROSTING):
        lost = [(ts, c, flags if 39 <= (ts - start) / 60 <= 52 else f) for ts, c, f in trace]
        assert balance.weak_use_candidates(lost, [], .2, start) == []
    missing = [(ts, c, f) for ts, c, f in trace if not 39 <= (ts - start) / 60 <= 52]
    assert balance.weak_use_candidates(missing, [], .2, start) == []
    old = [(start, 54., tank.OBSERVED | tank.HEATING)] + [(ts + 86400, c, f) for ts, c, f in trace[1:]]
    assert balance.weak_use_candidates(old, [], .2, start) == []


def test_later_reheat_records_when_resized_and_recovered_events_became_available():
    original, runs = _site(20., 9.)
    raw = tank.draws(original, 230.)
    midnight = raw[-1]["end_ts"] + 300  # last draw before the later reheat
    assert runs[-1]["end_ts"] > midnight
    sized = balance.reconcile(raw, original, runs, 230., 0.)
    assert len(sized) == 2
    for before, after in zip(raw, sized, strict=True):
        assert before["onset_ts"] < midnight < after["reconciled_at"]
        assert after["reconciled_at"] == runs[-1]["end_ts"]
        assert after["inferred_kwh"] == before["kwh"]

    # A slow weak fall only becomes an inferred use when a later full
    # measured reheat provides a balance. It had no provisional detection.
    start = 1_800_000_000.
    temperatures = [50 - max(0, m - 200) * .012 if m < 400 else 47.6 - (m - 400) * .001 for m in range(700)]
    rows = [(start + m * 60, t, tank.OBSERVED) for m, t in enumerate(temperatures)]
    rows += [(start + (700 + m) * 60, 50., tank.HEATING | tank.OBSERVED) for m in range(60)]
    first = dict(start_ts=start - 3600, end_ts=start + 60, kwh=5., compressor_only=True)
    last = dict(start_ts=start + 700 * 60, end_ts=start + 759 * 60, kwh=1.5, compressor_only=True)
    assert tank.draws(rows, 230.) == []
    recovered = balance.reconcile([], rows, [first, last], 230., .5)
    assert recovered and all(d["small"] and d["inferred_kwh"] is None and d["reconciled_at"] == last["end_ts"] for d in recovered)
