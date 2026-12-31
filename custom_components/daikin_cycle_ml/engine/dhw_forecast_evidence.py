"""Prospective next-day DHW demand evidence. A comparison can veto adaptive reserve use, never authorize dispatch."""

from __future__ import annotations

import datetime as dt
import hashlib
import math
import time
from collections.abc import Mapping, Sequence
from typing import Any

from . import dhw_balance as balance
from . import dhw_learning as learning
from . import dhw_profile as profile
from . import dhw_risk

KEY = "dhw_prospective_forecasts_v1"
KEEP_DAYS = 56
VERSION = 1
PAIR_MODELS = ("incumbent", "candidate")
ADAPTIVE_MODELS = ("baseline", "adaptive")
MAX_PAIR_EVENTS = 256  # bounded shadow storage; never truncate a comparison


def fingerprint(entity: str | None, litres: float | None, zone: dt.tzinfo, mode: str) -> str | None:
    """Keep the source identity local and exclude unknown tank configurations."""
    if not entity or litres is None or not math.isfinite(litres) or litres <= 0:
        return None
    return hashlib.sha256(f"{VERSION}\0{entity}\0{litres}\0{zone}\0{mode}".encode()).hexdigest()


def probe_id(name: str) -> str:
    return hashlib.sha256(f"probe\0{name}".encode()).hexdigest()


def _valid_prediction(raw: Any) -> bool:
    if not isinstance(raw, (list, tuple)) or len(raw) > MAX_PAIR_EVENTS:
        return False
    try:
        return all(isinstance(row, (tuple, list)) and len(row) == 3 and type(row[0]) is int
                   and 0 <= row[0] < 1440 and type(row[1]) in (int, float) and math.isfinite(row[1]) and row[1] >= 0
                   and type(row[2]) in (int, float) and 0 <= row[2] <= 1 for row in raw)
    except (TypeError, ValueError, OverflowError):
        return False


def _valid_score(raw: Any) -> bool:
    n, m, hit, error = raw
    return 0 <= hit <= min(n, m) and math.isfinite(error)


def _valid_pair(raw: Any, validator: Any, keys: tuple[str, str] = PAIR_MODELS) -> bool:
    return isinstance(raw, Mapping) and set(raw) == set(keys) and all(validator(raw[k]) for k in keys)


def _valid_calibration(raw: Any, score: Any) -> bool:
    """Optional diagnostic bins must agree exactly with the existing paired score."""
    if not isinstance(raw, list) or len(raw) != 3:
        return False
    limits = ((0, 500), (500, 750), (750, 1000))
    for row, (lo, hi) in zip(raw, limits, strict=True):
        if not isinstance(row, list) or len(row) != 3 or any(type(v) is not int for v in row):
            return False
        count, hits, prob = row
        if not 0 <= hits <= count or not lo * count <= prob <= hi * count:
            return False
    return bool(sum(row[0] for row in raw) == score[0] and sum(row[1] for row in raw) == score[2])


def _paired_calibration(row: Mapping[str, Any]) -> bool:
    raw = row.get("pair_calibration")
    return (row.get("pair_status") == "scored" and isinstance(raw, Mapping)
            and set(raw) == set(PAIR_MODELS)
            and all(_valid_calibration(raw[key], row["pair_scores"][key]) for key in PAIR_MODELS))


def eligible_labels(observations: learning.History, draws: Sequence[Mapping[str, Any]],
                    cutoff: float, zone: dt.tzinfo) -> list[str]:
    """Paired shadow evaluation needs complete days and reconciled inferred draws.

    Complete no-detection days are eligible negative labels, not direct tap
    measurements. Missing, holiday and crossing-midnight days are absent from facts.
    """
    eligible = set(observations)
    for draw in draws:
        day = dt.datetime.fromtimestamp(draw["onset_ts"], zone).date()
        if day in eligible and (draw.get("measured") is not True or not isinstance(draw.get("reconciled_at"), (int, float))
                                or not draw["end_ts"] <= draw["reconciled_at"] <= cutoff):
            eligible.discard(day)
    return sorted(day.isoformat() for day in eligible)


def _valid_timing_forecast(rows: Any) -> bool:
    return (_valid_prediction(rows) and len(rows) <= learning.SHADOW_MAX_DAY_EVENTS
            and all(a[0] < b[0] for a, b in zip(rows, rows[1:], strict=False)))


def _timing_forecast(row: dict[str, Any], observations: learning.History, today: dt.date,
                     zone: dt.tzinfo, candidate: learning.Forecast) -> None:
    """Optional diagnostics must never prevent an incumbent journal write."""
    try:
        prior = {d: list(events) for d, events in observations.items() if d < today}
        if (not prior or len(candidate) > learning.SHADOW_MAX_DAY_EVENTS
                or sum(map(len, prior.values())) > learning.SHADOW_MAX_INPUT_EVENTS
                or any(len(events) > learning.SHADOW_MAX_DAY_EVENTS for events in prior.values())):
            return
        tomorrow = today + learning.ONE
        refined = learning.aligned(tomorrow, prior, learning.civil_forecast(candidate, tomorrow, zone))
        if _valid_timing_forecast(refined):
            row["aligned_forecast"] = [list(event) for event in learning.civil_forecast(refined, tomorrow, zone)]
    except Exception:  # pylint: disable=broad-exception-caught
        return


def _count_forecast(row: dict[str, Any], observations: learning.History, today: dt.date,
                    zone: dt.tzinfo, report: Mapping[str, Any]) -> None:
    """Freeze a separate count comparison, including explicit zero-use predictions."""
    labels = report.get("pair_labels")
    if "aligned_forecast" not in row or not isinstance(labels, list):
        return
    try:
        policy = report.get("policy_outcomes") or {}
        prior = {d: events for d, events in observations.items() if d < today and d.isoformat() in labels
                 and policy.get(d.isoformat()) != "confounded"}
        # Derive the seeds from eligible dates too. An excluded date must
        # not move a routine via the existing unfiltered timing comparison.
        tomorrow = today + learning.ONE
        ordered = learning.adaptive(tomorrow, prior, ordered_matching=True)[0]
        anchors = learning.aligned(tomorrow, prior, learning.civil_forecast(ordered, tomorrow, zone))
        prediction = learning.occurrence(tomorrow, prior, zone, anchors)
        if prediction is not None and _valid_timing_forecast(prediction.events):
            frozen = [prediction.probability, prediction.expected, [list(event) for event in prediction.events]]
            if _count_valid(frozen):
                row["count_forecast"] = frozen
    except Exception:  # pylint: disable=broad-exception-caught
        return


def _count_valid(raw: Any) -> bool:
    return bool(isinstance(raw, list) and len(raw) == 3 and dhw_risk.finite(raw[0])
                and 0 <= raw[0] <= 1 and dhw_risk.finite(raw[1]) and raw[0] <= raw[1] <= learning.SHADOW_MAX_DAY_EVENTS)


def _comparison_valid(row: Mapping[str, Any], score: Any) -> bool:
    return bool(row.get("pair_status") == "scored" and row.get("status") == "scored"
                and isinstance(score, list) and len(score) == 4
                and all(type(n) is int for n in score[:3]) and score[0] <= learning.SHADOW_MAX_DAY_EVENTS
                and dhw_risk.finite(score[3]) and _valid_score(score)
                and score[1] == row["pair_scores"]["candidate"][1]
                and dhw_risk.cutoff_valid(row) and dhw_risk.finite(row.get("pair_scored_cutoff"))
                and dhw_risk.finite(row.get("pair_scored_at"))
                and row["end"] + balance.MAX_PERIOD_S <= row["pair_scored_cutoff"] <= row["pair_scored_at"])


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
            if row["status"] == "scored" and not _valid_score(row["score"]):
                return empty
            if "observation_cutoff" in row and not (math.isfinite(row["observation_cutoff"]) and row["observation_cutoff"] <= row["issued"]):
                return empty
            if "pair_forecasts" in row and not (row["status"] in ("pending", "draft")
                    and "observation_cutoff" in row and _valid_pair(row["pair_forecasts"], _valid_prediction)):
                return empty
            if "adaptive_forecasts" in row and not (row["status"] in ("pending", "draft") and
                    "observation_cutoff" in row and _valid_pair(row["adaptive_forecasts"], _valid_prediction, ADAPTIVE_MODELS)):
                return empty
            if "policy_outcome" in row and row["policy_outcome"] not in ("clean", "confounded", "unattributed"):
                return empty
            if "adaptive_scores" in row and not (row["status"] == "scored" and row.get("policy_outcome") == "clean"
                    and _valid_pair(row["adaptive_scores"], _valid_score, ADAPTIVE_MODELS)
                    and row["adaptive_scores"]["baseline"][1] == row["adaptive_scores"]["adaptive"][1] == row["score"][1]):
                return empty
            if ("pair_scores" in row) != (row.get("pair_status") == "scored"):
                return empty
            if "pair_scores" in row and not (row["status"] == "scored"
                    and _valid_pair(row["pair_scores"], _valid_score)
                    and row["pair_scores"]["incumbent"][1] == row["pair_scores"]["candidate"][1] == row["score"][1]):
                return empty
        # Legacy scores remain valid; malformed optional diagnostics cannot
        # qualify a score, nor discard an otherwise valid old journal.
        result: dict[str, Any] = dict(version=VERSION, source=source, generation=generation, rows=[
            dict(row) if _paired_calibration(row) else {k: v for k, v in row.items() if k != "pair_calibration"}
            for row in rows])
        for row in result["rows"]:
            if "aligned_forecast" in row and not ("pair_forecasts" in row
                    and _valid_timing_forecast(row["aligned_forecast"])):
                row.pop("aligned_forecast")
            if "aligned_score" in row and not _comparison_valid(row, row["aligned_score"]):
                row.pop("aligned_score")
            if "count_forecast" in row and not ("aligned_forecast" in row and _count_valid(row["count_forecast"])
                    and _valid_timing_forecast(row["count_forecast"][2])):
                row.pop("count_forecast")
            if "count_result" in row and not ("aligned_score" in row and _count_valid(row["count_result"])
                    and _comparison_valid(row, row["count_result"][2])):
                row.pop("count_result")
            if dhw_risk.KEY in row and not dhw_risk.valid(row):
                row.pop(dhw_risk.KEY)
        if "source_since" in raw:
            since = raw["source_since"]
            if type(since) not in (int, float) or not math.isfinite(since) or since < 0:
                return empty
            result["source_since"] = since
        if "training_source" in raw:
            training_source = raw["training_source"]
            if not isinstance(training_source, str) or len(training_source) != 64:
                return empty
            result["training_source"] = training_source
        return result
    except (KeyError, TypeError, ValueError, OverflowError):
        return empty


def observe(
    state: Mapping[str, Any], source: str | None, now: float | None = None,
    *, establish_training: bool = False, probe: str | None = None,
) -> dict[str, Any]:
    """Invalidate pending forecasts and fence training from a replaced probe.

    ``source`` is the route of the forecast proof. ``probe`` is who measured the tank: the same probe
    keeps its history when the route, the tank volume or the time zone changes (#1910)."""
    out = dict(state)
    probe, known = probe or source, state.get("training_source")
    if source is not None and (establish_training or known is not None):
        if known is not None and probe != known and now is not None:
            out["source_since"] = max(now, state.get("source_since", 0))
        out["training_source"] = probe
    if state["source"] != source:
        out["source"] = source
        out["generation"] = state["generation"] + 1
        out["rows"] = [
            {k: v for k, v in {**row, "status": "source_changed", "forecast": []}.items() if k not in ("pair_forecasts", "adaptive_forecasts", "aligned_forecast", "count_forecast", dhw_risk.KEY)}
            if row["status"] in ("draft", "pending") else row
            for row in state["rows"]
        ]
    return out


def expire_drafts(state: Mapping[str, Any], now: float) -> dict[str, Any]:
    """An unconfirmed write that crossed its horizon is not prospective evidence."""
    return {**state, "rows": [
        {k: v for k, v in {**row, "status": "unpersisted", "forecast": []}.items() if k not in ("pair_forecasts", "adaptive_forecasts", "aligned_forecast", "count_forecast", dhw_risk.KEY)}
        if row["status"] == "draft" and now >= row["start"] else row for row in state["rows"]]}


def confirm_drafts(state: Mapping[str, Any], now: float) -> dict[str, Any]:
    """Called only after durable draft write completion was observed."""
    out = expire_drafts(state, now)
    return {**out, "rows": [{**row, "status": "pending"} if row["status"] == "draft" else row for row in out["rows"]]}


def update(
    state: Mapping[str, Any], *, now: float, zone: dt.tzinfo, source: str | None,
    report: Mapping[str, Any], observations: learning.History, probe: str | None = None,
) -> dict[str, Any]:
    """Freeze tomorrow once, then score only matured complete days at actual evaluation time."""
    out = observe(state, source, now, probe=probe)
    today = dt.datetime.fromtimestamp(now, zone).date()
    observed_until = report.get("observation_cutoff", now)
    try:
        if type(observed_until) not in (int, float) or not math.isfinite(observed_until) or observed_until > now:
            return out
        observed_day = dt.datetime.fromtimestamp(observed_until, zone).date()
    except (OverflowError, OSError, ValueError):
        return out
    cutoff = (today - dt.timedelta(days=KEEP_DAYS)).isoformat()
    rows = [dict(row) for row in out["rows"] if row["day"] >= cutoff]
    for row in rows:
        if row["status"] != "pending" or observed_until < row["end"] + balance.MAX_PERIOD_S:
            continue
        actual = observations.get(dt.date.fromisoformat(row["day"]))
        if actual is None:
            row["status"] = "missing"
        else:
            row["score"] = list(learning.match([tuple(r) for r in row["forecast"]], actual)[0])
            row["status"] = "scored"
        count = row.pop("count_forecast", None)
        aligned = row.pop("aligned_forecast", None)
        if (pair := row.pop("pair_forecasts", None)) is not None:
            if actual is None:
                row["pair_status"] = "missing"
            elif not isinstance(report.get("pair_labels"), list) or row["day"] not in report["pair_labels"]:
                row["pair_status"] = "unreconciled"
            else:
                row["pair_scores"] = {key: list(learning.match([tuple(r) for r in pair[key]], actual)[0]) for key in PAIR_MODELS}
                row["pair_status"] = "scored"
                if aligned is not None:
                    row["aligned_score"] = list(learning.match([tuple(r) for r in aligned], actual)[0])
                    if count is not None:
                        matched = learning.match([tuple(r) for r in count[2]], actual)[0]
                        row["count_result"] = [count[0], count[1], list(matched)]
                row["pair_scored_at"] = now
                row["pair_scored_cutoff"] = observed_until
                row["pair_calibration"] = {key: learning.calibration_bins([tuple(r) for r in pair[key]], actual)
                                           for key in PAIR_MODELS}
        # Draw forecasts are physical evidence. Only a prospectively issued
        # baseline/adaptive comparison from a separately attributed clean run
        # can qualify adaptive steering.
        policy = report.get("policy_outcomes") or {}
        outcome = policy.get(row["day"]) if isinstance(policy, Mapping) else None
        row["policy_outcome"] = outcome if outcome in ("clean", "confounded") else "unattributed"
        if (pair := row.pop("adaptive_forecasts", None)) is not None and actual is not None and row["policy_outcome"] == "clean" and (
                isinstance(report.get("pair_labels"), list) and row["day"] in report["pair_labels"]):
            row["adaptive_scored_at"] = now
            row["adaptive_cutoff"] = observed_until
            row["adaptive_scores"] = {key: list(learning.match([tuple(r) for r in pair[key]], actual)[0])
                                      for key in ADAPTIVE_MODELS}
        row["forecast"] = []  # Mature evidence needs only the aggregate score.
        if dhw_risk.KEY in row and not dhw_risk.valid(row):
            row.pop(dhw_risk.KEY)
    tomorrow = today + learning.ONE
    week = report.get("week") or []
    if (source is not None and observed_day == today and report.get("date") == today.isoformat()
            and report.get("days", 0) >= profile.MIN_DAYS and len(week) > 1
            and all(row["day"] != tomorrow.isoformat() for row in rows)):
        start, end = profile._day_bounds(tomorrow, zone)
        row = dict(
            day=tomorrow.isoformat(), issued=now, start=start, end=end, observation_cutoff=observed_until,
            generation=out["generation"], adaptive=bool(report.get("adaptive")),
            reserve_kwh=report.get("reserve_kwh"), status="pending",
            forecast=[list(row) for row in learning.civil_forecast(week[1], tomorrow, zone)],
        )
        if "observation_cutoff" in report and (pair := report.get("prospective_pair")) is not None and _valid_pair(pair, _valid_prediction):
            bounded = {key: [list(event) for event in learning.civil_forecast(pair[key], tomorrow, zone)] for key in PAIR_MODELS}
            if _valid_pair(bounded, _valid_prediction) and bounded["incumbent"] == row["forecast"]:
                row["pair_forecasts"] = bounded
                # A separate, non-promotable forecast on the same issue date.
                # Never backfill old pairs or replace the ordered comparator.
                _timing_forecast(row, observations, today, zone, pair["candidate"])
                _count_forecast(row, observations, today, zone, report)
                # The candidate is frozen with the exact incumbent forecast,
                # and uses only prior already-mature reconciled labels.
                # A restored journal can include outcomes scored after a
                # clock rollback. Keep the journal intact, but never train on
                # future or undated results, including delayed reconciliation.
                known = [r for r in rows if dhw_risk.finite(r.get("pair_scored_at"))
                         and dhw_risk.finite(r.get("pair_scored_cutoff")) and r["pair_scored_at"] <= now
                         and r["end"] + balance.MAX_PERIOD_S <= r["pair_scored_cutoff"] <= min(observed_until, r["pair_scored_at"])]
                risk = dhw_risk.candidate(known, out["generation"], row["reserve_kwh"], out.get("source_since"))
                if risk is not None:
                    row[dhw_risk.KEY] = risk
        if "observation_cutoff" in report and (pair := report.get("prospective_adaptive_pair")) is not None and _valid_pair(pair, _valid_prediction, ADAPTIVE_MODELS):
            adaptive_pair = {key: [list(event) for event in learning.civil_forecast(pair[key], tomorrow, zone)]
                             for key in ADAPTIVE_MODELS}
            incumbent = "adaptive" if row["adaptive"] else "baseline"
            if _valid_pair(adaptive_pair, _valid_prediction, ADAPTIVE_MODELS) and adaptive_pair[incumbent] == row["forecast"]:
                row["adaptive_forecasts"] = adaptive_pair
        rows.append(row)
        out["training_source"] = probe or source      # a forecast proves which probe it learned from
    out["rows"] = rows
    return out


def _eligible(row: Mapping[str, Any], now: float) -> bool:
    """Only paired scores actually known at the decision cutoff may qualify."""
    cutoff, scored = row.get("adaptive_cutoff"), row.get("adaptive_scored_at")
    key = "adaptive" if row.get("adaptive") else "baseline"
    return bool(row.get("policy_outcome") == "clean" and "adaptive_scores" in row
                and row["adaptive_scores"][key] == row["score"] and dhw_risk.cutoff_valid(row)
                and dhw_risk.finite(cutoff) and dhw_risk.finite(scored)
                and row["end"] + balance.MAX_PERIOD_S <= cutoff <= scored <= now
                and now - row["end"] <= KEEP_DAYS * 86400)


def summarize(state: Mapping[str, Any], *, as_of: float | None = None) -> dict[str, Any]:
    """Expose aggregate score and counts only; never export source/forecast timestamps."""
    rows = state["rows"]
    current = [r for r in rows if r["generation"] == state["generation"]]
    scores = [tuple(r["score"]) for r in current if r["status"] == "scored"]
    paired = [r["pair_scores"] for r in current if r.get("pair_status") == "scored"]
    calibrated = [r["pair_calibration"] for r in current if _paired_calibration(r)]
    calibration = {}
    for key in PAIR_MODELS:
        bins = []
        for i in range(3):
            n, hits, prob = (sum(row[key][i][j] for row in calibrated) for j in range(3))
            bins.append({"predictions": n, "hits": hits,
                         "expected": round(prob / (1000 * n), 3) if n else None,
                         "observed": round(hits / n, 3) if n else None})
        calibration[key] = bins
    cutoff = time.time() if as_of is None else as_of
    adaptive = [r["adaptive_scores"] for r in sorted(current, key=lambda row: row["day"])
                if _eligible(r, cutoff) and r["observation_cutoff"] >= state.get("source_since", 0)][-14:]
    timing = [r for r in current if _comparison_valid(r, r.get("aligned_score")) and r["pair_scored_at"] <= cutoff
              and r["observation_cutoff"] >= state.get("source_since", 0) and r.get("policy_outcome") != "confounded"]
    counted = [r for r in timing if "count_result" in r]
    next_use = next((r["count_forecast"] for r in current if r["status"] == "pending" and "count_forecast" in r
                     and r["issued"] <= cutoff < r["start"] and r["observation_cutoff"] >= state.get("source_since", 0)), None)
    ready = learning.better([tuple(row["baseline"]) for row in adaptive], [tuple(row["adaptive"]) for row in adaptive])
    return dict(
        adaptive_promotion_ready=ready,
        occurrence_shadow={
            "mode": "comparison_only", "basis": "prospective_reconciled_inferred_draws",
            "next_day": {"probability": round(next_use[0], 4), "expected": round(next_use[1], 3),
                         "scheduled": len(next_use[2])} if next_use else None,
            **learning.count_metrics([(p, mean, tuple(s)) for p, mean, s in (r["count_result"] for r in counted)]),
            "events": learning.metrics([tuple(r["count_result"][2]) for r in counted]),
            "aligned": learning.metrics([tuple(r["aligned_score"]) for r in counted]),
        },
        timing_shadow={"mode": "comparison_only", "basis": "prospective_reconciled_inferred_draws",
                       "days": len(timing),
                       "ordered": learning.metrics([tuple(r["pair_scores"]["candidate"]) for r in timing]),
                       "aligned": learning.metrics([tuple(r["aligned_score"]) for r in timing])},
        adaptive_days=len(adaptive),
        policy_confounded=sum(r.get("policy_outcome") == "confounded" for r in current),
        policy_unattributed=sum(r.get("policy_outcome") == "unattributed" for r in current),
        paired={"basis": "prospective_reconciled_inferred_draws", "days": len(paired),
                "calibration": {"days": len(calibrated), **calibration},
                **{key: learning.metrics([tuple(row[key]) for row in paired]) for key in PAIR_MODELS},
                "pending": sum("pair_forecasts" in r for r in current if r["status"] == "pending"),
                "unreconciled": sum(r.get("pair_status") == "unreconciled" for r in current),
                "missing": sum(r.get("pair_status") == "missing" for r in current),
                "unpaired": sum(r["status"] == "scored" and "pair_status" not in r for r in current)},
        risk_shadow=dhw_risk.summarize(current, state["generation"], state.get("source_since")),
        basis="prospective_inferred_draws", retention_days=KEEP_DAYS,
        maturation_days=balance.MAX_PERIOD_S // 86400,
        current_epoch=learning.metrics(scores),
        pending=sum(r["status"] == "pending" for r in current),
        missing=sum(r["status"] == "missing" for r in current),
        unpersisted=sum(r["status"] == "unpersisted" for r in current),
        source_changed=sum(r["status"] == "source_changed" for r in rows),
    )
