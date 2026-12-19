"""Trend metrics. Missing baselines are unavailable (None), never invented."""
from __future__ import annotations

import datetime as dt
import itertools
from typing import Any

from .versions import channel, from_tag, sort_key

MILESTONES = (50, 100, 250, 500, 1000)
UPTAKE_THRESHOLDS = (10, 25, 50)
WINDOWS = {"1d": 1, "7d": 7, "30d": 30, "90d": 90, "365d": 365, "all": None}


def day(date: str) -> dt.date:
    return dt.date.fromisoformat(date)


def ha_series(snaps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One point per day with a trusted DCM entry."""
    out = []
    for snap in snaps:
        ha = snap.get("ha") or {}
        dom = ha.get("domain")
        if ha.get("status") != "ok" or not dom:
            continue
        split = {"stable": 0, "prerelease": 0, "unknown": 0}
        for version, count in dom["versions"].items():
            split[channel(version)] += count
        out.append({"date": snap["date"], "total": dom["total"], **split,
                    "versions": dom["versions"], "provenance": snap.get("provenance", "automated")})
    return out


def at_or_before(series: list[dict[str, Any]], date: dt.date) -> dict[str, Any] | None:
    best = None
    for point in series:
        if day(point["date"]) <= date:
            best = point
    return best


def pct(part: float, whole: float) -> float | None:
    return None if not whole else round(100.0 * part / whole, 1)


def change(series: list[dict[str, Any]], days: int | None, key: str = "total") -> dict[str, Any] | None:
    """Net change over a window; None when no observation is old enough."""
    if not series:
        return None
    last = series[-1]
    base: dict[str, Any] | None
    if days is None:
        base = series[0]
    else:
        target = day(last["date"]) - dt.timedelta(days=days)
        base = at_or_before(series, target)
        # A gap in history must not stretch the window: 1d from a 4-day-old base is unavailable.
        if base is not None and (target - day(base["date"])).days > max(1, days // 10):
            base = None
    if base is None or base is last:
        return None
    delta = last[key] - base[key]
    return {"from": base["date"], "to": last["date"], "base": base[key], "delta": delta,
            "pct": pct(delta, base[key])}


def rolling_mean(series: list[dict[str, Any]], days: int = 7, key: str = "total") -> float | None:
    if not series:
        return None
    end = day(series[-1]["date"])
    window = [p[key] for p in series if (end - day(p["date"])).days < days]
    return round(sum(window) / len(window), 1)


def milestones(series: list[dict[str, Any]]) -> dict[str, Any]:
    reached: dict[str, str] = {}
    for point in series:
        for mark in MILESTONES:
            if point["total"] >= mark and str(mark) not in reached:
                reached[str(mark)] = point["date"]
    peak = max(series, key=lambda p: p["total"]) if series else None
    current = series[-1]["total"] if series else 0
    return {"reached": reached, "next": next((m for m in MILESTONES if m > current), None),
            "peak": {"date": peak["date"], "total": peak["total"]} if peak else None}


def unusual(series: list[dict[str, Any]], min_abs: int = 5, min_pct: float = 20.0) -> list[dict[str, Any]]:
    """Day-to-day jumps worth a human look (source glitch or real event)."""
    out = []
    for prev, cur in itertools.pairwise(series):
        delta = cur["total"] - prev["total"]
        share = pct(abs(delta), prev["total"])
        if abs(delta) >= min_abs and (share is None or share >= min_pct):
            out.append({"from": prev["date"], "to": cur["date"], "delta": delta, "pct": share})
    return out


def monthly(series: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The last observation of each month."""
    months: dict[str, dict[str, Any]] = {}
    for point in series:
        months[point["date"][:7]] = point
    return [{"month": m, "date": p["date"], "total": p["total"]} for m, p in sorted(months.items())]


def rank(counts: dict[str, int], domain: str) -> dict[str, Any] | None:
    """Competition ranking (1, 2, 2, 4); ties listed."""
    if domain not in counts:
        return None
    mine = counts[domain]
    return {"rank": 1 + sum(1 for v in counts.values() if v > mine), "of": len(counts),
            "tied_with": sorted(k for k, v in counts.items() if v == mine and k != domain)}


def latest_release(releases: dict[str, Any], prerelease: bool) -> dict[str, Any] | None:
    rows = [r for r in releases.values() if r.get("prerelease") is prerelease and not r.get("deleted")]
    if not rows:
        return None
    row = max(rows, key=lambda r: str(r["published_utc"]))
    return {"tag": row["tag"], "version": from_tag(row["tag"]), "published_utc": row["published_utc"]}


def uptake(point: dict[str, Any] | None, release: dict[str, Any] | None, group: str) -> dict[str, Any] | None:
    """Share of the channel's reporters on the latest release of that channel."""
    if point is None or release is None:
        return None
    count = point["versions"].get(release["version"], 0)
    return {"version": release["version"], "count": count, "denominator": point[group],
            "pct": pct(count, point[group])}


def release_uptake(series: list[dict[str, Any]], releases: dict[str, Any]) -> list[dict[str, Any]]:
    """Days from publication to observed shares of all reporters."""
    out = []
    first = day(series[0]["date"]) if series else None
    for row in sorted(releases.values(), key=lambda r: str(r["published_utc"])):
        version = from_tag(row["tag"])
        published = day(str(row["published_utc"])[:10])
        item: dict[str, Any] = {"version": version, "published": published.isoformat(),
                                "prerelease": bool(row.get("prerelease")),
                                "before_history": first is None or published < first, "days_to": {}}
        for mark in UPTAKE_THRESHOLDS:
            hit = next((p for p in series if day(p["date"]) >= published
                        and (pct(p["versions"].get(version, 0), p["total"]) or 0) >= mark), None)
            item["days_to"][str(mark)] = (day(hit["date"]) - published).days if hit else None
        item["latest_count"] = series[-1]["versions"].get(version, 0) if series else 0
        out.append(item)
    return out


def fragmentation(point: dict[str, Any] | None) -> dict[str, Any] | None:
    if point is None:
        return None
    counts = sorted(point["versions"].values(), reverse=True)
    return {"versions": len(counts), "top_share": pct(counts[0], point["total"]) if counts else None,
            "newest": max(point["versions"], key=sort_key) if counts else None}


def github_series(snaps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for snap in snaps:
        gh = snap.get("github") or {}
        if gh.get("status") not in ("ok", "partial") or not ("stars" in gh or isinstance(gh.get("assets"), dict)):
            continue
        out.append({"date": snap["date"], "stars": gh.get("stars"), "forks": gh.get("forks"),
                    "open_issues": gh.get("open_issues"), "closed_issues": gh.get("closed_issues"),
                    "contributors": (gh.get("contributors") or {}).get("humans"), "releases": gh.get("release_count"),
                    # No release data this run: unknown, never zero.
                    "downloads": sum(gh["assets"].values()) if isinstance(gh.get("assets"), dict) else None,
                    "assets": gh["assets"] if isinstance(gh.get("assets"), dict) else None})
    return out


def last_valid(series: list[dict[str, Any]], key: str, count: int = 1) -> list[dict[str, Any]]:
    """The newest `count` points that have a value for `key` (gaps are skipped, not zero)."""
    return [p for p in series if p.get(key) is not None][-count:]


def download_delta(prev: dict[str, int], cur: dict[str, int]) -> dict[str, Any]:
    """Downloads since the previous snapshot. A counter that went down is a reset."""
    delta, resets = 0, []
    for asset, count in cur.items():
        before = prev.get(asset)
        if before is None:
            delta += count
        elif count >= before:
            delta += count - before
        else:
            resets.append(asset)
    return {"delta": delta, "resets": resets, "deleted": sorted(set(prev) - set(cur))}


def downloads_since(gh: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Downloads between the two newest snapshots that both have release data."""
    pair = last_valid(gh, "assets", 2)
    if len(pair) < 2:
        return None
    return {"from": pair[0]["date"], "to": pair[1]["date"], **download_delta(pair[0]["assets"], pair[1]["assets"])}


def traffic_summary(traffic: dict[str, Any], today: dt.date | None, days: int = 14, *,
                    status: str | None = None) -> dict[str, Any] | None:
    """Totals of daily counts with the real date range; uniques are never summed.

    `current` is False when no stored day falls in the last `days` days (traffic
    API failing or not configured any more): the stored figures are then shown
    with their own dates, never as "the last 14 days".
    """
    if not traffic or status == "not_configured":
        return None
    out = {}
    for kind, rows in traffic.items():
        stored = sorted(d for d in rows if today is None or day(d) <= today)
        if not stored:
            continue
        window = [d for d in stored if today is not None and (today - day(d)).days < days]
        dates = window or [d for d in stored if (day(stored[-1]) - day(d)).days < days]
        out[kind] = {"from": dates[0], "to": dates[-1], "days": len(dates),
                     "current": bool(window) and status != "error",
                     "count": sum(rows[d]["count"] for d in dates),
                     "uniques_max_day": max(rows[d]["uniques"] for d in dates)}
    return out or None


def summarize(snaps: list[dict[str, Any]], traffic: dict[str, Any], status: dict[str, Any],
              releases: dict[str, Any], today: dt.date | None = None) -> dict[str, Any]:
    series = ha_series(snaps)
    last = series[-1] if series else None
    stable_rel, beta_rel = latest_release(releases, False), latest_release(releases, True)
    eco = next((s for s in reversed(snaps) if (s.get("ha") or {}).get("status") in ("ok", "missing_domain")), None)
    eco_ha = (eco or {}).get("ha") or {}
    gh = github_series(snaps)
    stars = [g for g in gh if g["stars"] is not None]
    return {
        "kpi": None if last is None else {
            "date": last["date"], "total": last["total"], "stable": last["stable"],
            "prerelease": last["prerelease"], "unknown": last["unknown"],
            "stable_pct": pct(last["stable"], last["total"]), "prerelease_pct": pct(last["prerelease"], last["total"]),
            "versions": len(last["versions"])},
        "changes": {name: change(series, days) for name, days in WINDOWS.items()},
        "rolling_mean_7d": rolling_mean(series),
        "milestones": milestones(series),
        "unusual": unusual(series),
        "monthly": monthly(series),
        "uptake": {"stable": uptake(last, stable_rel, "stable"), "prerelease": uptake(last, beta_rel, "prerelease")},
        "release_uptake": release_uptake(series, releases),
        "fragmentation": fragmentation(last),
        "ecosystem": None if eco is None else {
            "date": eco["date"], "cohort": eco_ha.get("cohort", {}), "missing": eco_ha.get("cohort_missing", []),
            "rank": rank(eco_ha.get("cohort", {}), "daikin_cycle_ml"), "discovered": eco_ha.get("discovered", {})},
        "github": {
            "latest": gh[-1] if gh else None,
            "stars_7d": change(stars, 7, "stars"), "stars_30d": change(stars, 30, "stars"),
            "forks_30d": change([g for g in gh if g["forks"] is not None], 30, "forks"),
            "downloads": next(({"date": p["date"], "total": p["downloads"]}
                               for p in last_valid(gh, "downloads")), None),
            "downloads_delta": downloads_since(gh)},
        "traffic": traffic_summary(traffic, today or (day(snaps[-1]["date"]) if snaps else None),
                                   status=(status.get("sources") or {}).get("traffic")),
        "status": status,
    }
