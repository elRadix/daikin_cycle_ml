"""Read-only, bounded chronological replay adapter for #831 daily drift."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta, tzinfo
from typing import Any

from ..engine import daily_energy_shadow as shadow
from ..engine import day_expect as de
from . import report_builder, reports


async def replay(conn: Any, *, calibration_start: str, evaluation_start: str, through: str,
                 tz: tzinfo, gas_assisted: bool | None, electricity_verified: bool,
                 excluded_reference_days: frozenset[str] = frozenset()) -> dict[str, Any]:
    """Use one frozen prior-only weather fit and independent calibration.

    Caller must verify whether the installation uses gas/boiler heat. Older
    records cannot prove the absence of gas just because no flag survived.
    The report may contain inferred electricity: only replay it as measured
    if the caller verified independent meter provenance for the interval.
    Explicitly exclude known faults or changed configurations from the
    training and calibration dates, not the held-out results.
    """
    first, evaluation, last = map(date.fromisoformat, (calibration_start, evaluation_start, through))
    if not first < evaluation <= last or (last - first).days >= shadow.MAX_EVAL_DAYS:
        raise ValueError("use ordered calibration and evaluation windows within 90 local dates")
    if gas_assisted is not False:
        return {"reason": "gas_assisted_or_unverified", "calibration_days": 0, "rows": []}
    if electricity_verified is not True:
        return {"reason": "electricity_unverified", "calibration_days": 0, "rows": []}
    oldest = (first - timedelta(days=de.WINDOW_D)).isoformat()
    raw: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for row in await reports.fetch_days(conn, oldest, through):
        raw[row["day"]][row["mode"]] = row

    cofire: set[str] = set()
    start = reports.day_start_ts(oldest, tz)
    end = reports.day_start_ts((last + timedelta(days=1)).isoformat(), tz)
    async with conn.execute(
        "SELECT ts FROM cop_samples WHERE ts >= ? AND ts < ? AND COALESCE(boiler_active,0) != 0",
        (start, end),
    ) as cur:
        async for (ts,) in cur:
            cofire.add(reports.local_day(ts, tz))

    def item(day: str) -> shadow.Day:
        return shadow.Day(day, reports.day_length_s(day, tz), raw.get(day, {}), day in cofire)

    train = [d for d in sorted(raw) if d < calibration_start and d not in excluded_reference_days
             and shadow.measurements(item(d))[0] is not None]
    fit, cop, _ = report_builder.trailing_models(raw, train, calibration_start)
    pre: list[dict[str, Any]] = []
    held: list[dict[str, Any]] = []
    for off in range((last - first).days + 1):
        day = (first + timedelta(days=off)).isoformat()
        if day < evaluation_start and day in excluded_reference_days:
            continue
        row = shadow.residual(item(day), fit, cop)
        (pre if day < evaluation_start else held).append(row)
    result = shadow.judge(pre, held)
    return {**result, "trained_days": len(train), "fit_published": bool(fit.get("published")),
            "weather_support": fit.get("t_out_range"), "cop_bands": len(cop),
            "calibration_start": calibration_start, "evaluation_start": evaluation_start, "through": through}
