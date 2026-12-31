"""#1453. Retrospective DHW forecasting simulations and live feedback."""

from __future__ import annotations

import datetime as dt
import math
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from statistics import median
from typing import Any, NamedTuple, cast

from . import dhw_comfort as comfort
from . import dhw_profile as profile
from . import dhw_stock
from . import dhw_tank as tank

Day = dt.date
Event = tuple[int, float]  # local minute, estimated thermal kWh
Forecast = list[tuple[int, float, float]]  # minute, kWh on hit, frequency
History = dict[Day, list[Event]]
Score = tuple[int, int, int, float]  # predictions, draws, matches, signed shortage
ONE = dt.timedelta(days=1)
# Bound the extra DP shadow evaluation; leave the production predictor intact.
SHADOW_MAX_DAY_EVENTS = 32
SHADOW_MAX_INPUT_EVENTS = 512


def facts(
    samples: Sequence[tank.Sample], draws: Sequence[Mapping[str, Any]], today: Day, zone: dt.tzinfo
) -> History:
    """Do not count interpolated, holiday or poorly observed days as misses."""
    observed: dict[Day, list[float]] = defaultdict(list)
    holidays: set[Day] = set()
    for stamp, _, flags in samples:
        day = dt.datetime.fromtimestamp(stamp, zone).date()
        if flags & tank.HOLIDAY:
            holidays.add(day)
        if tank.observed(flags) and day < today:
            observed[day].append(stamp)
    out: History = {}
    for day, times in observed.items():
        first, end = profile._day_bounds(day, zone)
        if (
            day not in holidays
            and len(times) * tank.STEP_S >= profile.MIN_COVER * (end - first)
            and max(b - a for a, b in zip([first, *times], [*times, end])) <= tank.GAP_S
        ):
            out[day] = []
    for row in draws:
        at = dt.datetime.fromtimestamp(row["onset_ts"], zone)
        end_day = dt.datetime.fromtimestamp(row["end_ts"], zone).date()
        if end_day != at.date():
            # A draw straddling midnight has no complete same-day outcome;
            # neither its onset day nor its continuation is a negative label.
            for day in list(out):
                if at.date() <= day <= end_day:
                    del out[day]
        elif at.date() in out:
            out[at.date()].append((at.hour * 60 + at.minute, row["kwh"]))
    for events in out.values():
        events.sort()
    return out


def coverage_diagnostics(
    samples: Sequence[tank.Sample], draws: Sequence[Mapping[str, Any]], observations: History,
    today: Day, zone: dt.tzinfo,
) -> dict[str, Any]:
    """Aggregate the same closed-day evidence and exclusions, never make a control label."""
    counts: dict[Day, list[int]] = defaultdict(lambda: [0, 0])
    observed: dict[Day, list[float]] = defaultdict(list)
    holiday: set[Day] = set()
    oldest = today - dt.timedelta(weeks=profile.WEEKS)
    for stamp, _, flags in samples:
        day = dt.datetime.fromtimestamp(stamp, zone).date()
        if not oldest <= day < today:
            continue
        counts[day][0] += 1
        counts[day][1] += bool(flags & tank.HOURLY)
        if flags & tank.HOLIDAY:
            holiday.add(day)
        if tank.observed(flags):
            observed[day].append(stamp)
    crossing: set[Day] = set()
    for draw in draws:
        first = dt.datetime.fromtimestamp(draw["onset_ts"], zone).date()
        last = dt.datetime.fromtimestamp(draw["end_ts"], zone).date()
        if first != last:
            crossing.update(day for day in counts if first <= day <= last)
    excluded = dict(missing=0, holiday=0, retrospective_only=0, insufficient=0, gaps=0, midnight=0, other=0)
    full_days = 0
    for i in range(profile.WEEKS * 7):
        day = oldest + dt.timedelta(days=i)
        first_ts, end_ts = profile._day_bounds(day, zone)
        total, reconstructed = counts.get(day, [0, 0])
        times = observed.get(day, [])
        full_days += total * tank.STEP_S >= profile.MIN_COVER * (end_ts - first_ts)
        if day in observations:
            continue
        if not total:
            excluded["missing"] += 1
        elif day in holiday:
            excluded["holiday"] += 1
        elif not times and reconstructed:
            excluded["retrospective_only"] += 1
        elif len(times) * tank.STEP_S < profile.MIN_COVER * (end_ts - first_ts):
            excluded["insufficient"] += 1
        elif max(b - a for a, b in zip([first_ts, *times], [*times, end_ts])) > tank.GAP_S:
            excluded["gaps"] += 1
        elif day in crossing:
            excluded["midnight"] += 1
        else:
            excluded["other"] += 1
    qualified = [events for day, events in observations.items() if oldest <= day < today]
    return {"window_days": profile.WEEKS * 7, "span_days": (max(counts) - min(counts)).days + 1 if counts else 0,
            "covered_days": full_days, "hourly_days": sum(bool(v[1]) for v in counts.values()),
            "observed_event_days": sum(bool(v) for v in qualified),
            "observed_no_event_days": sum(not v for v in qualified), "excluded": excluded}


def baseline(day: Day, history: History, *, include_no_use: bool = False) -> Forecast:
    """Reconstruct the original half-hour rule on the same training observations."""
    slots: dict[int, list[tuple[float, float]]] = defaultdict(list)
    total = 0.0
    count = 0
    for date, events in history.items():
        if date.weekday() != day.weekday() or (not events and not include_no_use):
            continue
        count += 1
        weight = profile.WEEK_DECAY ** ((day - date).days // 7)
        total += weight
        seen: dict[int, float] = defaultdict(float)
        for minute, energy in events:
            seen[minute // 30] += energy
        for slot, energy in seen.items():
            slots[slot].append((weight, energy))
    result: Forecast = []
    for slot, values in sorted(slots.items()):
        hits = sum(w for w, _ in values)
        prob = round(hits / total, 2)
        if count >= comfort.MIN_PATTERN_DAYS and prob >= comfort.ROUTINE_PROBABILITY:
            result.append((slot * 30 + 15, sum(w * k for w, k in values) / hits, prob))
    return result


def _assign_draws(centers: Sequence[float], daily: Sequence[Event], *, tolerance: int = 60) -> dict[int, int]:
    """Maximise chronological one-to-one assignments, then minimise timing error.

    On days with an occasional additional draw (or one missing draw), a
    nearest-first assignment can give a delayed first draw to the second
    cluster and incorrectly create a new cluster for the second draw.
    Compare the entire day against the existing ordered cluster centers
    instead. Only established, nearby clusters are eligible; an unmatched
    day event can still establish a new cluster.
    """
    # Each cell stores the number matched, negative absolute timing error
    # and the ordered pairs. Lexicographic maximisation breaks exact ties
    # deterministically without changing the selected admission tolerance.
    Assignment = tuple[int, float, tuple[tuple[int, int], ...]]
    empty: Assignment = (0, 0.0, ())
    previous = [empty] * (len(daily) + 1)
    for i, center in enumerate(centers):
        current = [empty]
        for j, event in enumerate(daily):
            best = max(previous[j + 1], current[j])
            distance = abs(event[0] - center)
            if distance <= tolerance:
                count, cost, pairs = previous[j]
                best = max(best, (count + 1, cost - distance, (*pairs, (j, i))))
            current.append(best)
        previous = current
    return dict(previous[-1][2])


def _fresh_shift_context(day: Day, group: Sequence[Day]) -> bool:
    return len(group) >= 3 and day - group[-3] <= (7 if day.weekday() < 5 else 14) * ONE


def adaptive(day: Day, history: History, *, ordered_matching: bool = False,
             require_recent_context: bool = False) -> tuple[Forecast, bool]:
    """Separate weekday/weekend routines. Never combine two draws on the same day."""
    group = [d for d in sorted(history) if (d.weekday() < 5) == (day.weekday() < 5)]
    peers = [d for d in group if d.weekday() == day.weekday()]
    if len(group) < 3:
        return [], False
    # Research candidate only: three comparable observations must also be
    # recent in calendar time. Missing/holiday days never become no-use labels.
    allow_shift = not require_recent_context or _fresh_shift_context(day, group)
    clusters: list[dict[Day, Event]] = []
    for date in group:
        daily = history[date]
        # When counts agree, preserve order. A late first shower must not
        # steal the second shower's cluster just because it falls closer.
        ordered = sorted(clusters, key=lambda x: median(e[0] for e in x.values()))
        if (
            daily
            and len(ordered) == len(daily)
            and all(
                abs(event[0] - median(e[0] for e in cluster.values())) <= 75
                for event, cluster in zip(daily, ordered)
            )
        ):
            for event, cluster in zip(daily, ordered):
                cluster[date] = event
            continue
        # Ordered matching is an offline comparison only. The incumbent
        # remains the production candidate until independent past-only score
        # comparisons qualify a replacement without weakening reserves.
        if ordered_matching:
            centers = [median(e[0] for e in cluster.values()) for cluster in ordered]
            assignments = _assign_draws(centers, daily)
            for index, event in enumerate(daily):
                if index in assignments:
                    ordered[assignments[index]][date] = event
                else:
                    clusters.append({date: event})
            continue
        for event in daily:
            near = [
                (abs(event[0] - median(e[0] for e in cluster.values())), i)
                for i, cluster in enumerate(clusters)
                if date not in cluster
            ]
            distance, index = min(near, default=(math.inf, 0))
            if distance > 60:
                clusters.append({date: event})
            else:
                clusters[index][date] = event
    result: Forecast = []
    changed = False
    for cluster in clusters:
        # Require three recent comparable observations before switching routines.
        # Keep a confirmed change while it persists, even after it takes
        # more than a quarter of the training window. Drop it on reversal.
        cut = len(group)
        present = group[-1] in cluster
        while cut > 4 and (group[cut - 1] in cluster) == present:
            cut -= 1
        old = sum(d in cluster for d in group[:cut])
        shift = allow_shift and len(group) - cut >= 3 and (old <= 0.25 * cut if present else old >= 0.75 * cut)
        pool = group[cut:] if shift else peers if len(peers) >= 4 else group
        # A smaller change may still fall inside the original cluster.
        # Require a tight new time and a distinct earlier routine.
        recent = [cluster[d][0] for d in group[-3:] if d in cluster]
        earlier = [cluster[d][0] for d in group[:-3] if d in cluster]
        if (
            allow_shift and len(recent) == 3
            and len(earlier) >= 4
            and max(recent) - min(recent) <= 20
            and abs(median(recent) - median(earlier)) > 30
        ):
            shift = True
            pool = group[-3:]
        changed |= shift
        hits = [cluster[d] for d in pool if d in cluster]
        if len(hits) >= max(2, len(pool) * 0.5):
            minutes = [t for t, _ in hits]
            center = median(minutes)
            pooled = median(t for t, _ in cluster.values())
            # With a jittery weekday, pool timing from comparable days only
            # if they agree within the scoring tolerance. Preserve distinct
            # weekday routines and confirmed shifts, occurrence and energy.
            if not shift and max(minutes) - min(minutes) >= 20 and abs(center - pooled) <= 30:
                center = pooled
            result.append(
                (
                    int(center),
                    median(e for _, e in hits),
                    round(len(hits) / len(pool), 2),
                )
            )
    return sorted(result), changed


def match(predicted: Forecast, actual: list[Event]) -> tuple[Score, Forecast]:
    """Chronological one-to-one pairing with a 30-minute tolerance."""
    unmatched = []
    hits = 0
    i = 0
    for row in predicted:
        while i < len(actual) and actual[i][0] < row[0] - 30:
            i += 1
        if i < len(actual) and actual[i][0] <= row[0] + 30:
            i += 1
            hits += 1
        else:
            unmatched.append(row)
    diff = sum(k for _, k in actual) - sum(k for _, k, _ in predicted)
    return (len(predicted), len(actual), hits, round(diff, 3)), unmatched


def calibration_bins(predicted: Forecast, actual: list[Event]) -> list[list[int]]:
    """Three fixed confidence bins. Count one-to-one inferred hits, not tap truth."""
    _, unmatched = match(predicted, actual)
    missed = Counter(unmatched)
    result = [[0, 0, 0] for _ in range(3)]
    for event in predicted:
        probability = event[2]
        index = 0 if probability < .5 else 1 if probability < .75 else 2
        hit = not missed[event]
        if not hit:
            missed[event] -= 1
        result[index][0] += 1
        result[index][1] += int(hit)
        result[index][2] += round(probability * 1000)
    return result


def metrics(scores: list[Score]) -> dict[str, Any]:
    n, m, hits = (sum(row[i] for row in scores) for i in range(3))
    return dict(
        days=len(scores),
        predictions=n,
        draws=m,
        hits=hits,
        precision=round(hits / n, 3) if n else None,
        recall=round(hits / m, 3) if m else None,
        mae=round(sum(abs(row[3]) for row in scores) / len(scores), 2) if scores else None,
    )


def better(old: list[Score], new: list[Score]) -> bool:
    # Do not let display rounding hide regressions on small samples.
    a, b = metrics(old), metrics(new)
    before = sum(round(abs(row[3]) * 1000) for row in old)
    after = sum(round(abs(row[3]) * 1000) for row in new)
    return bool(
        len(old) == len(new) >= 7
        and b["draws"] >= 5
        and b["predictions"] >= 5
        and b["hits"] >= a["hits"]
        and after <= before
        and b["hits"] * a["predictions"] >= a["hits"] * b["predictions"]
        and (b["hits"] > a["hits"] or after < before)
    )


def civil_forecast(rows: Forecast, day: Day, zone: dt.tzinfo) -> Forecast:
    """Only score times that can actually be shown on this local day."""
    return [row for row in rows if comfort._civil(day, row[0] * 60, zone) is not None]


class Replay:
    """Reuse the chronological prefix only if every prior observation still agrees."""

    def __init__(self, zone: dt.tzinfo = dt.UTC) -> None:
        self.zone = zone
        self.prior: History = {}
        self.old: list[Score] = []
        self.new: list[Score] = []
        self.scores: dict[Day, Score] = {}
        self.ordered_pairs: list[tuple[Score, Score]] = []
        self.next_pair: dict[str, Forecast] | None = None
        self.next_adaptive_pair: dict[str, Forecast] | None = None

    def extend(self, history: History, today: Day) -> None:
        dates = sorted(d for d in history if d < today)
        if dates[: len(self.prior)] != list(self.prior) or any(
            history[d] != rows for d, rows in self.prior.items()
        ):
            self.prior.clear()
            self.old.clear()
            self.new.clear()
            self.scores.clear()
            self.ordered_pairs.clear()
        for date in dates[len(self.prior) :]:
            events = sorted(history[date])
            if sum(bool(rows) for rows in self.prior.values()) >= profile.MIN_DAYS:
                use = better(self.old[-14:], self.new[-14:])
                weekly = civil_forecast(baseline(date, self.prior), date, self.zone)
                self.old.append(match(weekly, events)[0])
                candidate = civil_forecast(adaptive(date, self.prior)[0], date, self.zone)
                self.new.append(match(candidate, events)[0])
                incumbent = self.new[-1] if use else self.old[-1]
                self.scores[date] = incumbent
                if (sum(map(len, self.prior.values())) <= SHADOW_MAX_INPUT_EVENTS
                        and len(events) <= SHADOW_MAX_DAY_EVENTS
                        and all(len(rows) <= SHADOW_MAX_DAY_EVENTS for rows in self.prior.values())):
                    ordered = civil_forecast(adaptive(date, self.prior, ordered_matching=True)[0], date, self.zone)
                    self.ordered_pairs.append((incumbent, match(ordered, events)[0]))
            self.prior[date] = events


def _center(times: list[int], anchor: int, low: int, high: int) -> tuple[int, int]:
    """Maximise covered dates, then minimise timing error and movement."""
    def utility(minute: int) -> tuple[int, int, int]:
        distances = [abs(m - minute) for m in times]
        return sum(d <= 30 for d in distances), -sum(min(d, 60) for d in distances), -abs(minute - anchor)

    best = max(range(low, high + 1), key=utility)
    return best, utility(best)[0]


def aligned(day: Day, history: History, ordered: Forecast) -> Forecast:
    """Refine the ordered comparison only, preserving order and distinct draws.

    Each prior day contributes at most one draw to each anchor. Quiet days
    count towards frequency. Missing days never enter the denominator.
    The existing reserve, probability thresholds and policy remain separate.
    """
    dates = sorted(d for d in history if day - 56 * ONE <= d < day)
    if (not dates or len(ordered) > SHADOW_MAX_DAY_EVENTS
            or sum(len(history[d]) for d in dates) > SHADOW_MAX_INPUT_EVENTS
            or any(len(history[d]) > SHADOW_MAX_DAY_EVENTS for d in dates)):
        return []
    peers = [d for d in dates if (d.weekday() < 5) == (day.weekday() < 5)]
    if not peers:
        return []
    dates = peers
    centers = [float(t) for t, _, _ in ordered]
    clusters: list[list[int]] = [[] for _ in centers]
    for date in dates:
        daily = sorted(history[date])
        for j, i in _assign_draws(centers, daily).items():
            clusters[i].append(daily[j][0])

    result: Forecast = []
    for index, (minute, energy, _) in enumerate(ordered):
        # Disjoint midpoint cells keep adjacent routines from swapping.
        low = max(0, minute - 30)
        high = min(1439, minute + 30)
        if index:
            low = max(low, (ordered[index - 1][0] + minute) // 2 + 1)
        if index + 1 < len(ordered):
            high = min(high, (ordered[index + 1][0] + minute) // 2)
        if low <= high:
            center, hits = _center(clusters[index], minute, low, high)
            if hits >= 2:
                result.append((center, energy, hits / len(dates)))

    # Splitting a use into separate events can bias the sum of per-event
    # medians. Keep relative size but anchor the total to a typical day.
    typical = median(sum(k for _, k in history[d]) for d in dates)
    mass = sum(k for _, k, _ in result)
    scale = typical / mass if typical > 0 and mass > 0 else 1.
    return [(t, k * scale, p) for t, k, p in result]


class Outlook(NamedTuple):
    """Probability of any draw, unconditional mean count and scheduled hypotheses."""

    probability: float
    expected: float
    events: Forecast


def occurrence(day: Day, history: History, zone: dt.tzinfo, anchors: Forecast) -> Outlook | None:
    """Estimate use first, then allocate a typical active day's draws to time blocks.

    Input is complete observed dates only. Empty dates count as negative
    observations. Absent dates supply neither exposure nor draws.
    """
    dates = sorted(d for d in history if 0 < (day - d).days <= 56)
    peers = [d for d in dates if (d.weekday() < 5) == (day.weekday() < 5)]
    same = [d for d in peers if d.weekday() == day.weekday()]
    pool = same if len(same) >= 4 else peers
    if (len(pool) < 3 or len(anchors) > SHADOW_MAX_DAY_EVENTS
            or any(len(history[d]) > SHADOW_MAX_DAY_EVENTS for d in pool)
            or sum(len(history[d]) for d in pool) > SHADOW_MAX_INPUT_EVENTS):
        return None
    active = [d for d in pool if history[d]]
    # Jeffreys smoothing keeps even an all-active sample below certainty.
    probability = (len(active) + .5) / (len(pool) + 1)
    # Conditional on use there must be at least one draw, even with no positive examples.
    conditional = sum(len(history[d]) for d in active) / len(active) if active else 1.
    expected = probability * conditional
    if probability < .5:
        return Outlook(probability, expected, [])

    # A typical count is a poor hard cap on busy days. Preserve supported
    # routines up to the empirical 90th percentile. Add residual slots only
    # up to the active-day median, in order of distinct supporting dates.
    totals = sorted(len(history[d]) for d in active)
    typical_count = int(median(totals) + .5)
    upper = totals[math.ceil(.9 * len(totals)) - 1]
    typical = median(sum(k for _, k in history[d]) for d in active)
    # Recheck support for each earlier timing hypothesis in the selected pool.
    # Only unmatched draws can supply additional hypotheses.
    centers = [float(t) for t, _, _ in anchors]
    supported: list[list[float]] = [[] for _ in centers]
    # Count the first, second, ... use of each time block on distinct days.
    # A busy morning can support a second draw but not two votes for the first.
    slots: dict[tuple[int, int], list[tuple[int, float]]] = defaultdict(list)
    for date in active:
        ranks: dict[int, int] = defaultdict(int)
        daily = sorted(history[date])
        matched = _assign_draws(centers, daily, tolerance=30)
        for j, (minute, energy) in enumerate(daily):
            if j in matched:
                supported[matched[j]].append(energy)
                continue
            block = minute // 120
            slots[block, ranks[block]].append((minute, energy))
            ranks[block] += 1
    candidates = [(1, len(values), 0, anchors[i][0], median(values))
                  for i, values in enumerate(supported) if len(values) >= 2]
    count = min(upper, max(typical_count, len(candidates)))
    candidates.extend((0, 1, 0, anchors[i][0], values[0]) for i, values in enumerate(supported) if len(values) == 1)
    candidates.extend((0, len(events), -rank, int(median(t for t, _ in events)), median(k for _, k in events))
                      for (_, rank), events in slots.items())
    result: Forecast = []
    used: set[int] = set()
    for _, votes, _, minute, energy in sorted(candidates, reverse=True):
        if minute in used or comfort._civil(day, minute * 60, zone) is None:
            continue
        used.add(minute)
        result.append((minute, energy, votes / len(pool)))
        if len(result) == count:
            break
    mass = sum(k for _, k, _ in result)
    scale = typical / mass if mass > 0 else 1.
    return Outlook(probability, expected, sorted((t, k * scale, p) for t, k, p in result))


def count_metrics(rows: list[tuple[float, float, Score]]) -> dict[str, Any]:
    """Score presence and totals separately from the one-to-one timing metric."""
    n = len(rows)
    return {
        "days": n,
        "active_days": sum(score[1] > 0 for _, _, score in rows),
        "predicted_active_days": sum(p >= .5 for p, _, _ in rows),
        "brier": round(sum((p - int(score[1] > 0)) ** 2 for p, _, score in rows) / n, 4) if n else None,
        "expected_count_mae": round(sum(abs(mean - score[1]) for _, mean, score in rows) / n, 3) if n else None,
        "scheduled_count_mae": round(sum(abs(s[0] - s[1]) for _, _, s in rows) / n, 3) if n else None,
    }


def window_shadow(history: History, today: Day, zone: dt.tzinfo) -> dict[str, Any]:
    """Bounded past-only research; never select a model or change dispatch reserves.

    No-use observations are genuine negatives; missing days are never filled.
    All candidates use the same held-out outcomes. Retrospectively reconciled
    draws are not prospective evidence, even for strictly chronological replay.
    """
    dates = sorted(d for d in history if today - 56 * ONE <= d < today)
    windows = (7, 14, 28, 56)
    result: dict[str, Any] = {
        "basis": "retrospective_held_out_inferred_draws", "mode": "comparison_only",
        "status": "insufficient_history", "scores": {},
    }
    if (sum(len(history[d]) for d in dates) > SHADOW_MAX_INPUT_EVENTS
            or any(len(history[d]) > SHADOW_MAX_DAY_EVENTS for d in dates)):
        result["status"] = "bounded_input"
        return result
    scores: dict[str, list[Score]] = {
        "baseline": [], "baseline_no_use": [], "ordered_fresh_context": [], "aligned": [],
        **{f"ordered_{days}d": [] for days in windows},
    }
    insufficient = {**{f"ordered_{days}d": 0 for days in windows}, "ordered_fresh_context": 0}
    available: dict[str, list[int]] = {f"ordered_{days}d": [] for days in windows}
    calendar: dict[str, list[int]] = {f"ordered_{days}d": [] for days in windows}
    counts: list[tuple[float, float, Score]] = []
    comparable_times: list[Score] = []
    for day in dates[-14:]:
        prefix = {d: history[d] for d in dates if d < day}
        if sum(bool(rows) for rows in prefix.values()) < profile.MIN_DAYS:
            continue
        actual = history[day]
        group = [d for d in prefix if (d.weekday() < 5) == (day.weekday() < 5)]
        if not _fresh_shift_context(day, group):
            insufficient["ordered_fresh_context"] += 1
        predictions = {
            "baseline": baseline(day, prefix),
            "baseline_no_use": baseline(day, prefix, include_no_use=True),
            "ordered_fresh_context": adaptive(day, prefix, ordered_matching=True, require_recent_context=True)[0],
        }
        for days in windows:
            recent = {d: rows for d, rows in prefix.items() if d >= day - days * ONE}
            name = f"ordered_{days}d"
            available[name].append(len(recent))
            calendar[name].append(min(days, (day - dates[0]).days))
            comparable = sum((d.weekday() < 5) == (day.weekday() < 5) for d in recent)
            if comparable < 3:
                insufficient[name] += 1
            predictions[name] = adaptive(day, recent, ordered_matching=True)[0]
        predictions["aligned"] = aligned(day, prefix, civil_forecast(predictions["ordered_56d"], day, zone))
        outlook = occurrence(day, prefix, zone, predictions["aligned"])
        if outlook is not None:
            comparable_times.append(match(civil_forecast(predictions["aligned"], day, zone), actual)[0])
            counts.append((outlook.probability, outlook.expected, match(outlook.events, actual)[0]))
        for name, predicted in predictions.items():
            scores[name].append(match(civil_forecast(predicted, day, zone), actual)[0])
    if scores["baseline"]:
        result["status"] = "evaluated"
        result["scores"] = {name: metrics(rows) for name, rows in scores.items()}
        result["occurrence"] = {
            **count_metrics(counts), "unavailable": len(scores["aligned"]) - len(counts),
            "events": metrics([score for _, _, score in counts]),
            "aligned": metrics(comparable_times),
        }
        result["insufficient_context_days"] = insufficient
        result["window_coverage"] = {
            name: {"observed_min": min(days), "observed_max": max(days),
                   "calendar_min": min(calendar[name]), "calendar_max": max(calendar[name])}
            for name, days in available.items()
        }
    return result


def midnight_shadow_facts(
    samples: Sequence[tank.Sample], draws: Sequence[Mapping[str, Any]],
    observations: History, today: Day, zone: dt.tzinfo, cutoff: float,
) -> tuple[History, dict[str, int]]:
    """Research only: assign a fully reconciled crossing draw to its onset day.

    Never convert the continuation day to a quiet outcome; missing coverage,
    duplicate drawings and uncertain reconciliation still exclude the day.
    The original observed/prospective label set is never mutated.
    """
    oldest = today - profile.WEEKS * 7 * ONE
    first = profile._day_bounds(oldest, zone)[0]
    scoped = [row for row in samples if first <= row[0] <= cutoff]
    dates = facts(scoped, [], today, zone)
    stamps = sorted({stamp for stamp, _, flags in scoped if tank.observed(flags)})
    ordinary: list[Mapping[str, Any]] = []
    crossing: dict[Day, list[Mapping[str, Any]]] = defaultdict(list)
    continuations: set[Day] = set()
    for draw in draws:
        start = dt.datetime.fromtimestamp(draw["onset_ts"], zone).date()
        end = dt.datetime.fromtimestamp(draw["end_ts"], zone).date()
        if end < oldest or start >= today:
            continue
        if start == end:
            ordinary.append(draw)
            continue
        if oldest <= start < today:
            crossing[start].append(draw)
        for offset in range(profile.WEEKS * 7):
            day = oldest + offset * ONE
            if start < day <= end:
                continuations.add(day)
    uninterrupted = facts(scoped, ordinary, today, zone)
    recovered = {day: list(events) for day, events in observations.items()}
    for day, events in crossing.items():
        # A day with multiple crossings or a continuation from another day
        # has an ambiguous daily outcome. Never add it as a negative.
        if len(events) != 1 or day in continuations:
            continue
        draw = events[0]
        if (day not in dates or day + ONE not in dates
                or dt.datetime.fromtimestamp(draw["end_ts"], zone).date() != day + ONE
                or draw.get("measured") is not True):
            continue
        # The exact runtime type checks below reject missing, boolean and
        # nonnumeric payloads before these values are used.
        reconciled = cast(float, draw.get("reconciled_at"))
        energy = cast(float, draw.get("kwh"))
        if (type(reconciled) not in (int, float) or not math.isfinite(reconciled)
                or not draw["onset_ts"] < draw["end_ts"] <= reconciled <= cutoff
                or type(energy) not in (int, float) or not math.isfinite(energy) or energy <= 0):
            continue
        # Reject overlapping ordinary draw intervals rather than duplicate
        # the same uncertain tank fall across two events.
        if any(other["onset_ts"] < draw["end_ts"] and other["end_ts"] > draw["onset_ts"]
               for other in ordinary):
            continue
        # Check actual observed continuity through midnight, not just
        # separate local-day coverage, including enclosing readings.
        lower = bisect_right(stamps, draw["onset_ts"]) - 1
        upper = bisect_left(stamps, draw["end_ts"])
        if lower < 0 or upper >= len(stamps):
            continue
        if any(b - a > tank.OBSERVED_GAP_S for a, b in zip(stamps[lower:upper], stamps[lower + 1:upper + 1])):
            continue
        daily = sorted((other["onset_ts"], other["end_ts"]) for other in ordinary
                       if dt.datetime.fromtimestamp(other["onset_ts"], zone).date() == day)
        if (any(start >= end for start, end in daily)
                or any(next_start <= end for (_, end), (next_start, _) in zip(daily, daily[1:]))):
            continue
        at = dt.datetime.fromtimestamp(draw["onset_ts"], zone)
        recovered[day] = sorted([*uninterrupted[day], (at.hour * 60 + at.minute, energy)])
    return recovered, {
        "crossing_onset_days": len(crossing),
        "recovered_onset_days": len(recovered.keys() - observations.keys()),
        "continuation_days_excluded": len(continuations),
    }


def midnight_shadow(
    samples: Sequence[tank.Sample], draws: Sequence[Mapping[str, Any]], observations: History,
    today: Day, zone: dt.tzinfo, cutoff: float,
) -> dict[str, Any]:
    """Separately score recovered outcomes; never compare unlike holdouts."""
    recovered, counts = midnight_shadow_facts(samples, draws, observations, today, zone, cutoff)
    return {"mode": "comparison_only", "basis": "reconciled_onset_day_research",
            "counts": counts, "outcomes_comparable_to_incumbent": False,
            "evaluation": window_shadow(recovered, today, zone)}


def learn(history: History, today: Day, replay: Replay | None = None) -> dict[str, Any]:
    """Replay earlier event dates, not the original as-of sensor snapshots.

    Callers can supply retrospectively reconciled draws: later refills may
    resize earlier inferred events. Scores describe a reconstructed policy,
    not actual forecasts persisted before the scored day.
    """
    state = replay or Replay()
    state.extend(history, today)
    prior, old, new, scores = state.prior, state.old, state.new, state.scores
    days = sum(bool(rows) for rows in prior.values())
    use = better(old[-14:], new[-14:])
    week = []
    changed = False
    state.next_pair = None
    state.next_adaptive_pair = None
    if days >= profile.MIN_DAYS:
        for i in range(7):
            day = today + ONE * i
            candidate, shift = adaptive(day, prior)
            if i == 0:
                changed = shift
            selected = civil_forecast(candidate if use else baseline(day, prior), day, state.zone)
            if (i == 1 and sum(map(len, prior.values())) <= SHADOW_MAX_INPUT_EVENTS
                    and all(len(rows) <= SHADOW_MAX_DAY_EVENTS for rows in prior.values())):
                # Freeze both predictors from the identical current prefix.
                shadow, _ = adaptive(day, prior, ordered_matching=True)
                state.next_adaptive_pair = {"baseline": civil_forecast(baseline(day, prior), day, state.zone),
                                            "adaptive": civil_forecast(candidate, day, state.zone)}
                state.next_pair = {"incumbent": selected, "candidate": civil_forecast(shadow, day, state.zone)}
            week.append(selected)
    last = [v for d, v in scores.items() if (today - d).days <= 30]
    # #1533: the reserve covers what the forecast in use missed. A day it had too
    # little history to predict says nothing about its error: all of that day's
    # use would count as missed. Nor do scores of the forecast it replaced.
    recent = zip(reversed(scores), reversed(new), strict=False)
    errors = sorted(max(0.0, s[3]) for d, s in recent if s[0] and (today - d).days <= 30)
    # Below 10 days the 90th percentile is the worst day. One exceptional
    # day may not set the reserve alone: leave it out until there are enough (#1533).
    rank = min(math.ceil(0.9 * len(errors)) - 1, len(errors) - 2)
    return dict(
        days=days,
        date=today.isoformat(),
        evaluation_basis="retrospective_inferred_draws",
        adaptive=use,
        changed=changed,
        week=week,
        reserve_kwh=max(comfort.BUFFER_KWH, errors[rank])
        if use and len(errors) >= 7
        else comfort.BUFFER_KWH,
        seven=metrics([v for d, v in scores.items() if (today - d).days <= 7]),
        thirty=metrics(last),
        baseline=metrics(old[-14:]),
        candidate=metrics(new[-14:]),
        ordered_shadow={"basis": "retrospective_held_out_inferred_draws",
                        "incumbent": metrics([pair[0] for pair in state.ordered_pairs[-14:]]),
                        "candidate": metrics([pair[1] for pair in state.ordered_pairs[-14:]])},
    )


class Learner:
    """Bounded, per-entry cache. Only reuse a replay for exactly the same completed days."""

    def __init__(self) -> None:
        self.replay = Replay()
        self.key: tuple[Any, ...] = ()
        self.report: dict[str, Any] = {}

    def update(
        self, history: History, today: Day, zone: dt.tzinfo, litres: float
    ) -> dict[str, Any]:
        key = (today, zone, litres, tuple((d, tuple(rows)) for d, rows in sorted(history.items())))
        if key != self.key:
            if self.key[1:3] != (zone, litres):
                self.replay = Replay(zone)
            self.report = learn(history, today, self.replay)
            self.key = key
        return self.report


def live(
    report: dict[str, Any],
    usage: Mapping[str, Any],
    plan: Mapping[str, Any],
    now: float,
    zone: dt.tzinfo,
    litres: float | None,
    kw: float | None,
) -> dict[str, Any]:
    """Update today's errors on every sample, without using them to fit today's forecast."""
    local = dt.datetime.fromtimestamp(now, zone)
    if not report or local.date().isoformat() != report["date"] or not litres:
        return {}
    week = report["week"]
    result = {k: v for k, v in report.items() if k != "week"}
    if (
        not week
        or usage.get("pause_reason")
        or plan.get("heating") is None
        or plan.get("tank_c") is None
    ):
        return result
    events = []
    for row in usage["draws"]:
        at = dt.datetime.fromtimestamp(row["onset_ts"], zone)
        events.append((at.hour * 60 + at.minute, row["kwh"]))
    score, remaining = match(week[0], sorted(events))
    expected = sum(e for _, e, _ in week[0])
    result.update(
        expected=round(expected, 2) if week[0] else None,
        observed=usage["kwh_drawn"],
        matched=score[2],
        unexpected=len(events) - score[2],
    )
    for offset, forecast in enumerate([remaining, *week[1:]]):
        for minute, energy, frequency in forecast:
            stamp = comfort._civil(local.date() + ONE * offset, minute * 60, zone)
            if stamp is not None and stamp >= now:
                result["next"] = dict(ts=stamp, frequency=frequency, kwh=round(energy, 2))
                break
        if "next" in result:
            break
    # A sensor at one height cannot measure stratification. Use the same
    # conservative usable share as the planner, never extrapolate from the top.
    temp = float(plan["tank_c"])
    probe = plan.get("second_probe_display") or {}
    upper = comfort._num(probe.get("temp_c"))
    stamp = comfort._num(probe.get("reported_ts"))
    trusted_upper = None
    if (
        plan.get("tank_layout_r8t_upper")
        and upper is not None
        and stamp is not None
        and 0 <= now - stamp <= 120
        and 0 <= upper <= 90
    ):
        result["gradient_k"] = round(upper - temp, 1)
        trusted_upper = upper
        # Bound usable volume by the colder reading. Display only.
        temp = min(temp, upper)
    capacity = tank.kwh(1, litres)
    # A learned stock already knows what a colder lower half leaves (#1614).
    stock = dhw_stock.of(litres, usage.get("stock"))
    usable = stock.usable(temp, trusted_upper)
    loss = usage.get("standing_loss_k_per_h")
    if loss is not None:
        usable = max(0.0, usable - capacity * loss)
    window = plan.get("learned_window") or {}
    result["reserve_kwh"] = max(report["reserve_kwh"], window.get("reserve_kwh") or 0.0)
    result["showers"] = round(tank.litres_40(max(0.0, usable - result["reserve_kwh"])) / 40, 1)
    target = window.get("target_c")
    if kw and kw > 0 and target and loss is not None and kw > capacity * loss:
        result["minutes"] = math.ceil(
            max(0.0, target - float(plan["tank_c"])) * capacity * 60 / (kw - capacity * loss)
        )
    return result
