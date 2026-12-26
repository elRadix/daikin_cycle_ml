"""Prospective next-day DHW demand evidence. Never a dispatch or reserve input."""

from __future__ import annotations

import datetime as dt
import hashlib
import math
from collections.abc import Mapping
from typing import Any

from . import dhw_balance as balance
from . import dhw_learning as learning
from . import dhw_profile as profile

KEY = "dhw_prospective_forecasts_v1"
KEEP_DAYS = 56
VERSION = 1


def fingerprint(entity: str | None, litres: float | None, zone: dt.tzinfo, mode: str) -> str | None:
    """Keep the source identity local and exclude unknown tank configurations."""
    if not entity or litres is None or not math.isfinite(litres) or litres <= 0:
        return None
    return hashlib.sha256(f"{VERSION}\0{entity}\0{litres}\0{zone}\0{mode}".encode()).hexdigest()


def restore(raw: Any) -> dict[str, Any]:
    """A corrupted journal is not evidence; do not score partially decoded data."""
    empty: dict[str, Any] = dict(version=VERSION, source=None, generation=0, rows=[])
    if not isinstance(raw, Mapping) or raw.get("version") != VERSION:
        return empty
    try:
        source, generation, rows = raw["source"], raw["generation"], raw["rows"]
        if source is not None and (not isinstance(source, str) or len(source) != 64):
            return empty
        if type(generation) is not int or generation < 0 or not isinstance(rows, list) or len(rows) > KEEP_DAYS + 2:
            return empty
        days = set()
        for row in rows:
            day = dt.date.fromisoformat(row["day"])
            if day in days or not row["issued"] < row["start"] < row["end"]:
                return empty
            days.add(day)
            if not 0 <= row["generation"] <= generation or row["status"] not in ("draft", "pending", "scored", "missing", "source_changed", "unpersisted"):
                return empty
            if row["status"] in ("draft", "pending"):
                if not all(0 <= m < 1440 and math.isfinite(k) and k >= 0 and 0 <= p <= 1 for m, k, p in row["forecast"]):
                    return empty
            if row["status"] == "scored":
                n, m, hit, error = row["score"]
                if not (0 <= hit <= min(n, m) and math.isfinite(error)):
                    return empty
        return dict(version=VERSION, source=source, generation=generation, rows=[dict(row) for row in rows])
    except (KeyError, TypeError, ValueError, OverflowError):
        return empty


def observe(state: Mapping[str, Any], source: str | None) -> dict[str, Any]:
    """Invalidate pending forecasts on an observed source/configuration transition."""
    out = dict(state)
    if state["source"] != source:
        out["source"] = source
        out["generation"] = state["generation"] + 1
        out["rows"] = [
            {**row, "status": "source_changed", "forecast": []} if row["status"] in ("draft", "pending") else row
            for row in state["rows"]
        ]
    return out


def expire_drafts(state: Mapping[str, Any], now: float) -> dict[str, Any]:
    """An unconfirmed write that crossed its horizon is not prospective evidence."""
    return {**state, "rows": [
        {**row, "status": "unpersisted", "forecast": []}
        if row["status"] == "draft" and now >= row["start"] else row for row in state["rows"]]}


def confirm_drafts(state: Mapping[str, Any], now: float) -> dict[str, Any]:
    """Called only after durable draft write completion was observed."""
    out = expire_drafts(state, now)
    return {**out, "rows": [{**row, "status": "pending"} if row["status"] == "draft" else row for row in out["rows"]]}


def update(
    state: Mapping[str, Any], *, now: float, zone: dt.tzinfo, source: str | None,
    report: Mapping[str, Any], observations: learning.History,
) -> dict[str, Any]:
    """Freeze tomorrow once, then score only matured complete days at actual evaluation time."""
    out = observe(state, source)
    today = dt.datetime.fromtimestamp(now, zone).date()
    cutoff = (today - dt.timedelta(days=KEEP_DAYS)).isoformat()
    rows = [dict(row) for row in out["rows"] if row["day"] >= cutoff]
    for row in rows:
        if row["status"] != "pending" or now < row["end"] + balance.MAX_PERIOD_S:
            continue
        actual = observations.get(dt.date.fromisoformat(row["day"]))
        if actual is None:
            row["status"] = "missing"
        else:
            row["score"] = list(learning.match([tuple(r) for r in row["forecast"]], actual)[0])
            row["status"] = "scored"
        row["forecast"] = []  # Mature evidence needs only the aggregate score.
    tomorrow = today + learning.ONE
    week = report.get("week") or []
    if (source is not None and report.get("date") == today.isoformat()
            and report.get("days", 0) >= profile.MIN_DAYS and len(week) > 1
            and all(row["day"] != tomorrow.isoformat() for row in rows)):
        start, end = profile._day_bounds(tomorrow, zone)
        rows.append(dict(
            day=tomorrow.isoformat(), issued=now, start=start, end=end,
            generation=out["generation"], adaptive=bool(report.get("adaptive")),
            reserve_kwh=report.get("reserve_kwh"), status="pending",
            forecast=[list(row) for row in learning.civil_forecast(week[1], tomorrow, zone)],
        ))
    out["rows"] = rows
    return out


def summarize(state: Mapping[str, Any]) -> dict[str, Any]:
    """Expose aggregate score and counts only; never export source/forecast timestamps."""
    rows = state["rows"]
    current = [r for r in rows if r["generation"] == state["generation"]]
    scores = [tuple(r["score"]) for r in current if r["status"] == "scored"]
    return dict(
        basis="prospective_inferred_draws", retention_days=KEEP_DAYS,
        maturation_days=balance.MAX_PERIOD_S // 86400,
        current_epoch=learning.metrics(scores),
        pending=sum(r["status"] == "pending" for r in current),
        missing=sum(r["status"] == "missing" for r in current),
        unpersisted=sum(r["status"] == "unpersisted" for r in current),
        source_changed=sum(r["status"] == "source_changed" for r in rows),
    )
