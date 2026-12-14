"""#698 on beta: an outdoor mean of the running hours only counts when the
compressor ran long enough to observe the day (prod-1 replay)."""
from __future__ import annotations

from collections import Counter

from custom_components.daikin_cycle_ml.engine import day_expect as de
from custom_components.daikin_cycle_ml.engine import heat_loss as hl
from custom_components.daikin_cycle_ml.engine import period_reports as pr
from tests.test_639_savings import BY_DAY, DAYS

DAY = {"indoor_mean": 21.0, "indoor_s": 86400, "outdoor_mean": 4.0, "outdoor_source": "running_hours",
       "heat_sh_signed_kwh": 40.0, "heat_sh_s": 86400, "heat_off_s": 0, "day_len_s": 86400}


def test_running_hours_mean_needs_the_day_observed() -> None:
    full, why = hl.day_point({**DAY, "runtime_s": 85000})
    assert why is None and full is not None and full["t_out"] == 4.0
    assert hl.day_point({**DAY, "runtime_s": 20000})[1] == "no_temperature"      # a part-time day: biased
    assert hl.day_point(DAY)[1] == "no_temperature"                               # runtime unknown
    edge = hl.MIN_TEMP_COVERAGE * 86400
    assert hl.day_point({**DAY, "runtime_s": edge})[1] is None
    # an all-day mean keeps its own coverage, whatever the runtime
    assert hl.day_point({**DAY, "outdoor_source": "all_day", "outdoor_reference_s": 1000, "runtime_s": 86400})[1] \
        == "no_temperature"


def test_prod1_heating_days_count_shoulder_days_do_not() -> None:
    """prod-1 (6 Dec snapshot): 63 of 72 days carry a running-hours outdoor mean.
    November ran at ~99 % duty: those days enter the fit; September and most
    of October (4-70 % duty) do not."""
    reasons: Counter[str | None] = Counter()
    kept: list[str] = []
    for d in DAYS:
        if pr.ALL not in BY_DAY[d]:
            continue
        row = de.fit_row(d, BY_DAY[d][pr.ALL]["data"], BY_DAY[d])
        point, why = hl.day_point(row)
        if row.get("outdoor_source") == "running_hours":
            reasons[why] += 1
            if point is not None:
                kept.append(d)
    assert reasons["no_temperature"] > 20 and kept and min(kept) >= "2026-10-18"
    assert all(BY_DAY[d][pr.ALL]["data"]["duty_pct"] >= 75 for d in kept)
