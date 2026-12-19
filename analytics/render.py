"""Static outputs: SVG badges, CSV tables, history JSON and the weekly report."""
from __future__ import annotations

import csv
import datetime as dt
import io
from typing import Any
from xml.sax.saxutils import escape

from .metrics import day, ha_series, pct
from .versions import channel, sort_key

STALE_DAYS = 3
DISCLAIMER = ("Counts are Home Assistant installations that report analytics, not people, heat pumps, "
              "all installed copies or new installs. Changes are net reporting-count changes.")


def md(text: object) -> str:
    """Escape a value for a Markdown table cell or line."""
    out = str(text)
    for char in "\\`*_[]<>|#":
        out = out.replace(char, "\\" + char)
    return out.replace("\n", " ")


def badge(label: str, value: str, color: str) -> str:
    label, value = escape(label), escape(value)
    lw, vw = 6 * len(label) + 12, 6 * len(value) + 12
    width = lw + vw
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="20" role="img" '
            f'aria-label="{label}: {value}"><title>{label}: {value}</title>'
            f'<rect width="{lw}" height="20" fill="#555"/><rect x="{lw}" width="{vw}" height="20" fill="{color}"/>'
            f'<g fill="#fff" font-family="Verdana,DejaVu Sans,sans-serif" font-size="11" text-anchor="middle">'
            f'<text x="{lw / 2}" y="14">{label}</text><text x="{lw + vw / 2}" y="14">{value}</text></g></svg>\n')


def _signed(change: dict[str, Any] | None) -> str:
    if not change:
        return "n/a"
    sign = "+" if change["delta"] >= 0 else ""
    share = f" ({sign}{change['pct']}%)" if change["pct"] is not None else ""
    return f"{sign}{change['delta']}{share}"


def badges(summary: dict[str, Any], today: dt.date) -> dict[str, str]:
    kpi = summary["kpi"]
    if kpi is None:
        return {"installs.svg": badge("HA installs", "no data", "#9f9f9f")}
    age = (today - day(kpi["date"])).days
    stale = age > STALE_DAYS
    blue = "#9f9f9f" if stale else "#007ec6"
    out = {
        "installs.svg": badge("HA installs", str(kpi["total"]) + (" (stale)" if stale else ""), blue),
        "stable.svg": badge("stable", f"{kpi['stable_pct']}%", blue),
        "beta.svg": badge("beta", f"{kpi['prerelease_pct']}%", blue),
        "versions.svg": badge("versions in use", str(kpi["versions"]), blue),
        "growth-7d.svg": badge("7 days", _signed(summary["changes"]["7d"]), blue),
        "growth-30d.svg": badge("30 days", _signed(summary["changes"]["30d"]), blue),
        "freshness.svg": badge("data", f"{kpi['date']}", "#e05d44" if stale else "#4c1"),
    }
    up = summary["uptake"]["stable"]
    if up is not None:
        out["uptake.svg"] = badge(f"on {up['version']}", f"{up['pct']}%" if up["pct"] is not None else "n/a", blue)
    return out


def _csv(header: list[str], rows: list[list[Any]]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(header)
    for row in rows:
        # A leading = + - @ would run as a formula in a spreadsheet.
        writer.writerow(["'" + c if isinstance(c, str) and c and c[0] in "=+-@" else c for c in row])
    return buf.getvalue()


def tables(snaps: list[dict[str, Any]]) -> dict[str, str]:
    series = ha_series(snaps)
    history = _csv(["date", "total", "stable", "prerelease", "unknown", "provenance"],
                   [[p["date"], p["total"], p["stable"], p["prerelease"], p["unknown"], p["provenance"]] for p in series])
    versions = _csv(["date", "version", "channel", "count", "pct"],
                    [[p["date"], v, channel(v), c, pct(c, p["total"])]
                     for p in series for v, c in sorted(p["versions"].items(), key=lambda i: sort_key(i[0]))])
    eco_rows = []
    for snap in snaps:
        ha = snap.get("ha") or {}
        eco_rows += [[snap["date"], d, c] for d, c in sorted((ha.get("cohort") or {}).items())]
        eco_rows += [[snap["date"], d, ""] for d in ha.get("cohort_missing") or []]
    ecosystem = _csv(["date", "domain", "count"], eco_rows)
    gh_rows = []
    for snap in snaps:
        gh = snap.get("github") or {}
        if "stars" in gh:
            gh_rows.append([snap["date"], gh["stars"], gh.get("forks"), gh.get("open_issues"),
                            gh.get("closed_issues"), (gh.get("contributors") or {}).get("humans"),
                            gh.get("release_count"),
                            sum(gh["assets"].values()) if isinstance(gh.get("assets"), dict) else ""])
    github = _csv(["date", "stars", "forks", "open_issues", "closed_issues", "contributors", "releases",
                   "downloads"], gh_rows)
    return {"history.csv": history, "versions.csv": versions, "ecosystem.csv": ecosystem, "github.csv": github}


def history_json(snaps: list[dict[str, Any]], releases: dict[str, Any]) -> dict[str, Any]:
    series = ha_series(snaps)
    return {
        "ha": series,
        "ecosystem": [{"date": s["date"], "cohort": (s.get("ha") or {}).get("cohort", {})}
                      for s in snaps if (s.get("ha") or {}).get("cohort")],
        "github": [{"date": s["date"], "stars": s["github"]["stars"], "forks": s["github"].get("forks"),
                    "downloads": sum(s["github"]["assets"].values())
                    if isinstance(s["github"].get("assets"), dict) else None}
                   for s in snaps if "stars" in (s.get("github") or {})],
        "releases": sorted(({"tag": r["tag"], "published": str(r["published_utc"])[:10],
                             "prerelease": bool(r.get("prerelease"))}
                            for r in releases.values() if not r.get("deleted")), key=lambda r: r["published"]),
    }


def week_key(date: dt.date) -> str:
    year, week, _ = date.isocalendar()
    return f"{year}-W{week:02d}"


def weekly_report(snaps: list[dict[str, Any]], summary: dict[str, Any],
                  releases: dict[str, Any], today: dt.date) -> tuple[str, str]:
    key = week_key(today)
    monday = today - dt.timedelta(days=today.weekday())
    partial = today.weekday() < 6
    lines = [f"# DCM adoption — week {key}" + (" (partial week)" if partial else ""), "",
             f"_{DISCLAIMER}_", "", "## Installations", ""]
    kpi = summary["kpi"]
    if kpi is None:
        lines.append("- No trusted observation yet.")
    else:
        lines += [f"- Reporting installations on {kpi['date']}: **{kpi['total']}** "
                  f"(stable {kpi['stable']}, beta {kpi['prerelease']}, unknown {kpi['unknown']})",
                  f"- Change over 7 days: {_signed(summary['changes']['7d'])}; "
                  f"30 days: {_signed(summary['changes']['30d'])}",
                  f"- Versions in use: {kpi['versions']}"]
    lines += ["", "## Releases this week", ""]
    week = [r for r in releases.values()
            if not r.get("deleted") and monday <= day(str(r["published_utc"])[:10]) <= today]
    lines += [f"- {md(r['tag'])} ({'beta' if r.get('prerelease') else 'stable'}, "
              f"{str(r['published_utc'])[:10]})" for r in sorted(week, key=lambda r: str(r["published_utc"]))] or ["- None."]
    for group, label in (("stable", "Latest stable"), ("prerelease", "Latest beta")):
        up = summary["uptake"][group]
        if up is not None:
            lines.append(f"- {label} {md(up['version'])}: {up['count']} of {up['denominator']} "
                         f"{'stable' if group == 'stable' else 'beta'} reporters ({up['pct']}%)")
    lines += ["", "## Ecosystem", ""]
    eco = summary["ecosystem"]
    if eco and eco["rank"]:
        tie = f", tied with {', '.join(md(t) for t in eco['rank']['tied_with'])}" if eco["rank"]["tied_with"] else ""
        lines.append(f"- Rank {eco['rank']['rank']} of {eco['rank']['of']} curated Daikin domains{tie}.")
    else:
        lines.append("- Not available.")
    lines += ["", "## GitHub engagement", ""]
    latest = summary["github"]["latest"]
    if latest:
        dl = summary["github"]["downloads"]
        downloads = "n/a" if dl is None else (
            str(dl["total"]) if dl["date"] == latest["date"] else f"{dl['total']} (on {dl['date']})")
        lines.append(f"- Stars {latest['stars']} (7 days {_signed(summary['github']['stars_7d'])}), "
                     f"forks {latest['forks']}, open issues {latest['open_issues']}, "
                     f"release downloads {downloads}")
        lines.append("- Stars, downloads and clones are engagement, not installations.")
    else:
        lines.append("- Not available.")
    lines += ["", "## Milestones", ""]
    ms = summary["milestones"]
    lines += [f"- {mark} reached on {date}" for mark, date in ms["reached"].items()] or ["- None reached yet."]
    if ms["next"]:
        lines.append(f"- Next: {ms['next']}")
    lines += ["", "## Unusual changes (for review)", ""]
    recent = [u for u in summary["unusual"] if day(u["to"]) >= monday]
    lines += [f"- {u['from']} → {u['to']}: {u['delta']:+d}" for u in recent] or ["- None."]
    st = summary["status"]
    lines += ["", "## Sources and coverage", "",
              f"- Observations this week: {sum(1 for s in snaps if monday <= day(s['date']) <= today)}",
              f"- Last successful collection: {st.get('last_success_utc', 'never')}",
              "- Sources: " + (", ".join(f"{md(k)} {md(v)}" for k, v in sorted(st.get("sources", {}).items()))
                               or "none"), ""]
    return key, "\n".join(lines)
