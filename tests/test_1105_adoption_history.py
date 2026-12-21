"""#1105 Adoption Observatory: history store, metrics, outputs, workflow and site."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
from pathlib import Path

import pytest
import yaml

from analytics import DOMAIN, cli, metrics, render
from analytics.store import Locked, Store, read_json
from tests.test_1105_adoption_sources import (
    API,
    REPO,
    FakeResp,
    client,
    gh_routes,
    ha_payload,
    http_error,
)

ROOT = Path(__file__).resolve().parent.parent
HA = "https://analytics.home-assistant.io/custom_integrations.json"
NOW = dt.datetime(2026, 12, 19, 5, 23, tzinfo=dt.UTC)


def snap(date, total, versions=None, status="ok", provenance="automated", **gh):
    versions = versions or {"1.40.3": total}
    return {"schema": 1, "date": date, "provenance": provenance,
            "ha": {"status": status, "domain": {"total": total, "versions": versions},
                   "cohort": {DOMAIN: total, "big": 100, "same": total}, "cohort_missing": ["gone"], "discovered": {}},
            "github": {"status": "ok", **gh} if gh else {"status": "error"}}


def days(start, totals, **kw):
    base = dt.date.fromisoformat(start)
    return [snap((base + dt.timedelta(days=i)).isoformat(), t, **kw) for i, t in enumerate(totals) if t is not None]


def run(tmp_path, ha_resp=None, gh=None, now=NOW):
    store = Store(tmp_path / "data")
    c, _ = client({HA: ha_resp or FakeResp(ha_payload(), {"ETag": "W/1"})})
    g, _ = client(gh or gh_routes(), token="tok")
    return store, cli.collect(store, now, c, g, None)


def test_collect_seeds_baseline_and_writes_a_compact_snapshot(tmp_path):
    store, saved = run(tmp_path)
    assert [s["date"] for s in store.snapshots()] == ["2026-12-15", "2026-12-17", "2026-12-18", "2026-12-19"]
    assert saved["retrieved_utc"] == "2026-12-19T05:23:00Z" and saved["revisions"] == 1
    assert saved["github"]["assets"] == {"11": 5} and saved["github"]["release_count"] == 2
    assert "releases" not in saved["github"] and "tok" not in json.dumps(saved)
    assert store.releases()["1"]["assets"] == {"11": "dcm.zip"}
    assert store.status()["sources"] == {"ha": "ok", "github": "ok", "traffic": "not_configured"}
    assert len(json.dumps(saved)) < 4000


def test_same_day_rerun_keeps_good_sources_and_counts_revisions(tmp_path):
    store, _ = run(tmp_path)
    url = f"{API}/repos/{REPO}"
    store, saved = run(tmp_path, ha_resp=http_error(HA, 500), gh={url: http_error(url, 500)})
    assert saved["revisions"] == 2 and saved["ha"]["status"] == "ok" and saved["github"]["status"] == "ok"
    assert saved["first_retrieved_utc"] == "2026-12-19T05:23:00Z"
    st = store.status()
    assert st["consecutive_failures"] == 1 and st["sources"]["ha"] == "error"
    store, _ = run(tmp_path)
    assert store.status()["unchanged_runs"] == 0 and store.status()["consecutive_failures"] == 0
    store, _ = run(tmp_path)
    assert store.status()["unchanged_runs"] == 1  # same ETag as the previous successful read


def test_quarantine_keeps_bad_data_out_of_history(tmp_path):
    bad = ha_payload(**{DOMAIN: {"total": 41, "versions": {"1.40.3": 40}}})
    store, saved = run(tmp_path, ha_resp=FakeResp(bad))
    assert saved["ha"]["status"] == "quarantined"
    q = read_json(tmp_path / "data" / "quarantine" / "2026-12-19-ha.json")
    assert q["problems"] == ["versions_do_not_sum_to_total"] and q["raw"]["total"] == 41
    assert [p["date"] for p in metrics.ha_series(store.snapshots())] == ["2026-12-15", "2026-12-17", "2026-12-18"]


def test_manual_observation_is_never_overwritten(tmp_path):
    store = Store(tmp_path)
    store.seed_baseline()
    with pytest.raises(ValueError, match="manual"):
        store.save_snapshot({"date": "2026-12-15", "ha": {}, "github": {}, "retrieved_utc": "x"})
    assert store.seed_baseline() == []


def test_lock_refuses_a_second_run_and_expires(tmp_path):
    store = Store(tmp_path)
    with store.lock(now=1e9), pytest.raises(Locked), store.lock(now=1e9):
        pass
    (tmp_path / ".lock").write_text("")
    os.utime(tmp_path / ".lock", (0, 0))
    with store.lock(now=1e9):
        assert (tmp_path / ".lock").exists()
    assert not (tmp_path / ".lock").exists()


def test_release_catalog_marks_deleted_and_traffic_dedupes(tmp_path):
    store = Store(tmp_path)
    rel = {"id": 1, "tag": "v1", "published_utc": "2026-12-01T00:00:00Z", "prerelease": False,
           "assets": [{"id": 5, "name": "a.zip", "downloads": 1}]}
    store.merge_releases([rel], "t1")
    cat = store.merge_releases([], "t2")
    assert cat["1"]["deleted"] is True and cat["1"]["assets"] == {"5": "a.zip"}
    store.merge_traffic({"views": [{"date": "2026-12-01", "count": 1, "uniques": 1}]})
    data = store.merge_traffic({"views": [{"date": "2026-12-01", "count": 3, "uniques": 2}]})
    assert data == {"views": {"2026-12-01": {"count": 3, "uniques": 2}}}
    (tmp_path / "github" / "traffic.json").write_text("[]")
    assert store.traffic() == {}


def test_windows_need_an_old_enough_base():
    s = metrics.ha_series(days("2026-01-01", [10, 12, None, None, 15, 20, 20, 21, 30]))
    assert metrics.change(s, 7)["delta"] == 18 and metrics.change(s, 7)["pct"] == 150.0
    assert metrics.change(s, 30) is None and metrics.change([], 7) is None
    assert metrics.change(s, None)["from"] == "2026-01-01"
    gap = metrics.ha_series(days("2026-01-01", [10, None, None, None, 14]))
    assert metrics.change(gap, 1) is None  # a 4-day-old base is not a 1-day change
    zero = metrics.ha_series([snap("2026-01-01", 0, {}), snap("2026-01-08", 3, {"1.0.0": 3})])
    assert metrics.change(zero, 7)["pct"] is None
    assert metrics.rolling_mean(s) == pytest.approx(21.2)  # 15, 20, 20, 21, 30 in the last 7 days and metrics.rolling_mean([]) is None


def test_milestones_unusual_monthly_and_rank():
    s = metrics.ha_series(days("2026-01-30", [40, 49, 50, 49, 101, 102]))
    ms = metrics.milestones(s)
    assert ms["reached"] == {"50": "2026-02-01", "100": "2026-02-03"} and ms["next"] == 250
    assert ms["peak"] == {"date": "2026-02-04", "total": 102}
    assert metrics.unusual(s) == [{"from": "2026-01-30", "to": "2026-01-31", "delta": 9, "pct": 22.5},
                                  {"from": "2026-02-02", "to": "2026-02-03", "delta": 52, "pct": 106.1}]
    assert metrics.unusual(metrics.ha_series(days("2026-01-01", [40, 45]))) == []  # 12.5 %: below the bar
    assert [m["month"] for m in metrics.monthly(s)] == ["2026-01", "2026-02"]
    assert metrics.rank({"a": 9, "b": 5, "c": 5, "d": 1}, "c") == {"rank": 2, "of": 4, "tied_with": ["b"]}
    assert metrics.rank({}, "c") is None
    assert metrics.milestones([])["peak"] is None


def test_release_uptake_and_fragmentation():
    v = [{"1.0.0": 10}, {"1.0.0": 8, "1.1.0": 2}, {"1.0.0": 6, "1.1.0": 4}, {"1.0.0": 5, "1.1.0": 5}]
    s = metrics.ha_series([snap(f"2026-03-0{i + 1}", 10, x) for i, x in enumerate(v)])
    rel = {"1": {"tag": "v1.1.0", "published_utc": "2026-03-01T09:00:00Z", "prerelease": False},
           "0": {"tag": "v1.0.0", "published_utc": "2026-01-01T09:00:00Z", "prerelease": False}}
    up = {u["version"]: u for u in metrics.release_uptake(s, rel)}
    assert up["1.1.0"]["days_to"] == {"10": 1, "25": 2, "50": 3} and not up["1.1.0"]["before_history"]
    assert up["1.0.0"]["before_history"] and up["1.1.0"]["latest_count"] == 5
    assert metrics.uptake(s[-1], metrics.latest_release(rel, False), "stable")["pct"] == 50.0
    assert metrics.latest_release(rel, True) is None and metrics.uptake(None, None, "stable") is None
    assert metrics.fragmentation(s[-1]) == {"versions": 2, "top_share": 50.0, "newest": "1.1.0"}
    assert metrics.fragmentation(None) is None


def test_github_downloads_and_traffic_are_never_installations():
    assert metrics.download_delta({"1": 5, "2": 3, "3": 1}, {"1": 7, "2": 1, "4": 2}) == {
        "delta": 4, "resets": ["2"], "deleted": ["3"]}
    t = {"views": {"2026-01-0%d" % d: {"count": 2, "uniques": d} for d in range(1, 4)}}
    assert metrics.traffic_summary(t, dt.date(2026, 1, 3)) == {"views": {
        "from": "2026-01-01", "to": "2026-01-03", "days": 3, "current": True, "count": 6, "uniques_max_day": 3}}
    assert metrics.traffic_summary({}, None) is None and metrics.traffic_summary({"views": {}}, None) is None
    s = days("2026-01-01", [10, 11], stars=5, forks=1, assets={"1": 3})
    summary = metrics.summarize(s, {}, {}, {})
    assert summary["github"]["downloads_delta"] == {"from": "2026-01-01", "to": "2026-01-02",
                                                    "delta": 0, "resets": [], "deleted": []}
    assert summary["github"]["latest"]["downloads"] == 3


def test_empty_history_summarizes_without_inventing_values():
    summary = metrics.summarize([], {}, {}, {})
    assert summary["kpi"] is None and summary["ecosystem"] is None and summary["changes"]["7d"] is None
    assert render.badges(summary, dt.date(2026, 1, 1)) == {"installs.svg": render.badge("HA installs", "no data", "#9f9f9f")}
    key, text = render.weekly_report([], summary, {}, dt.date(2026, 12, 20))
    assert key == "2026-W51" and "No trusted observation yet." in text and "(partial week)" not in text


def test_badges_escape_and_turn_stale():
    assert "&lt;b&gt;" in render.badge("<b>", "1", "#fff") and "<b>" not in render.badge("<b>", "1", "#fff")
    summary = metrics.summarize(days("2026-01-01", list(range(10, 50))), {}, {}, {
        "1": {"tag": "v1.40.3", "published_utc": "2026-01-01T00:00:00Z", "prerelease": False}})
    fresh = render.badges(summary, dt.date(2026, 2, 10))
    assert set(fresh) == {"installs.svg", "stable.svg", "beta.svg", "versions.svg", "growth-7d.svg",
                          "growth-30d.svg", "freshness.svg", "uptake.svg"}
    assert "49</text>" in fresh["installs.svg"] and "+7 (+16.7%)" in fresh["growth-7d.svg"]
    stale = render.badges(summary, dt.date(2026, 2, 20))
    assert "(stale)" in stale["installs.svg"] and "#e05d44" in stale["freshness.svg"]


def test_weekly_report_and_markdown_escaping():
    assert render.md("a|b_*c") == "a\\|b\\_\\*c"
    s = days("2026-12-07", [40, 40, 40, 40, 40, 40, 40, 41, 52])
    rel = {"1": {"tag": "v1.41.0", "published_utc": "2026-12-15T10:00:00Z", "prerelease": False}}
    summary = metrics.summarize(s, {}, {"last_success_utc": "x", "sources": {"ha": "ok"}}, rel)
    key, text = render.weekly_report(s, summary, rel, dt.date(2026, 12, 15))
    assert key == "2026-W51" and "(partial week)" in text and render.DISCLAIMER in text
    assert "- v1.41.0 (stable, 2026-12-15)" in text and "Rank 2 of 3 curated Daikin domains, tied with same." in text
    assert "## Unusual changes (for review)\n\n- 2026-12-14 → 2026-12-15: +11" in text
    assert "- Sources: ha ok" in text


def test_tables_are_csv_and_neutralize_formulas():
    s = [snap("2026-01-01", 2, {"=cmd": 1, "1.0.0": 1}, stars=1, forks=0, assets={"1": 4}, release_count=1)]
    t = render.tables(s)
    assert t["history.csv"].splitlines() == ["date,total,stable,prerelease,unknown,provenance",
                                             "2026-01-01,2,1,0,1,automated"]
    assert "'=cmd" in t["versions.csv"] and "2026-01-01,gone," in t["ecosystem.csv"]
    assert t["github.csv"].splitlines()[1] == "2026-01-01,1,0,,,,1,4"


def test_build_writes_outputs_and_a_deterministic_site(tmp_path):
    store, _ = run(tmp_path)
    site = tmp_path / "site"
    cli.build(store, site, NOW.date())
    first = {p.relative_to(site): p.read_bytes() for p in site.rglob("*") if p.is_file()}
    cli.build(store, site, NOW.date())
    second = {p.relative_to(site): p.read_bytes() for p in site.rglob("*") if p.is_file()}
    assert first == second
    names = {str(p) for p in first}
    assert {"adoption/index.html", "adoption/app.js", "adoption/data/summary.json", "adoption/data/history.json",
            "adoption/data/tables/history.csv", "adoption/data/badges/installs.svg",
            "adoption/data/reports/2026-W51.md", ".nojekyll"} <= names
    html = first[Path("adoption/index.html")].decode()
    assert '<dd id="last-checked">Not available</dd>' in html
    assert '<dd id="last-success">Not available</dd>' in html
    assert "index.html" not in names  # nothing at the site root: a Pages deploy must not claim it
    assert json.loads(first[Path("adoption/data/reports.json")]) == ["2026-W51"]
    assert "tok" not in "".join(v.decode(errors="ignore") for v in first.values())


def test_cli_main_exit_code_and_step_summary(tmp_path, monkeypatch):
    calls = []

    def fake_collect(store, now, c, g, t, repo=REPO):
        calls.append((g.token, t))
        store.update_status({"ha": {"status": "error"}, "github": {"status": "ok"}}, "now")
        return {"ha": {"status": "error"}, "github": {"status": "ok"}, "revisions": 1}

    monkeypatch.setattr(cli, "collect", fake_collect)
    monkeypatch.setenv("GITHUB_TOKEN", "gh")
    monkeypatch.delenv("ADOPTION_TRAFFIC_TOKEN", raising=False)
    summary_file = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary_file))
    assert cli.main(["collect", "--data", str(tmp_path / "d")]) == 1
    assert calls == [("gh", None)] and "| Home Assistant | error |" in summary_file.read_text()
    assert cli.main(["build", "--data", str(tmp_path / "d"), "--site", str(tmp_path / "s")]) == 0
    monkeypatch.setenv("ADOPTION_TRAFFIC_TOKEN", "tt")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY")
    cli.main(["collect", "--data", str(tmp_path / "d")])
    assert calls[-1][1].token == "tt"


def test_workflow_is_pinned_least_privilege_and_never_releases():
    text = (ROOT / ".github" / "workflows" / "adoption-analytics.yml").read_text()
    wf = yaml.safe_load(text)
    on = wf.get("on", wf.get(True))
    assert set(on) == {"schedule", "workflow_dispatch"} and wf["permissions"] == {"contents": "read"}
    assert wf["concurrency"]["cancel-in-progress"] is False
    collect, deploy = wf["jobs"]["collect"], wf["jobs"]["deploy"]
    assert collect["if"] == "github.ref == 'refs/heads/main'" and collect["permissions"] == {"contents": "write"}
    assert deploy["permissions"] == {"pages": "write", "id-token": "write"}
    for job in wf["jobs"].values():
        assert job["timeout-minutes"] <= 15
        for step in job["steps"]:
            if "uses" in step:
                assert re.fullmatch(r"actions/[a-z-]+@[0-9a-f]{40}", step["uses"]), step["uses"]
    assert collect["steps"][0]["with"]["persist-credentials"] is False
    assert "add-mask" in text and "push -q origin adoption-data" in text
    for forbidden in ("gh release", "git tag", "refs/tags", "origin main", "origin beta"):
        assert forbidden not in text


def test_site_sets_text_only_and_loads_nothing_external():
    site = ROOT / "analytics" / "site"
    js = (site / "app.js").read_text()
    html = (site / "index.html").read_text()
    assert ".innerHTML" not in js and "eval(" not in js and "insertAdjacentHTML" not in js
    assert "Content-Security-Policy" in html and not re.search(r'(src|href)="https?://(?!github\.com)', html)
    ids = set(re.findall(r'id="([^"]+)"', html))
    assert set(re.findall(r'byId\("([^"]+)"\)', js)) <= ids


def test_analytics_stays_outside_the_integration():
    integration = ROOT / "custom_components" / "daikin_cycle_ml"
    for path in integration.rglob("*.py"):
        assert "analytics" not in re.findall(r"^\s*(?:from|import)\s+([\w.]+)", path.read_text(), re.M), path
    assert all(len(p.read_text().splitlines()) < 500 for p in (ROOT / "analytics").rglob("*.py"))


def test_missing_release_data_is_unknown_not_zero():
    """100 -> no release data -> 105 is +5 since the last valid reading, not 100 -> 0 -> +105."""
    s = [snap("2026-03-01", 10, stars=5, assets={"1": 100}),
         snap("2026-03-02", 10, stars=6, errors={"releases": "http_error"}),
         snap("2026-03-03", 10, stars=7, assets={"1": 105})]
    gh = metrics.github_series(s)
    assert [g["downloads"] for g in gh] == [100, None, 105]
    summary = metrics.summarize(s, {}, {}, {})
    assert summary["github"]["downloads_delta"] == {"from": "2026-03-01", "to": "2026-03-03",
                                                    "delta": 5, "resets": [], "deleted": []}
    gap = metrics.summarize(s[:2], {}, {}, {})
    assert gap["github"]["latest"]["downloads"] is None and gap["github"]["downloads_delta"] is None
    assert gap["github"]["downloads"] == {"date": "2026-03-01", "total": 100}
    assert render.tables(s)["github.csv"].splitlines()[2].endswith(",")
    assert [g["downloads"] for g in render.history_json(s, {})["github"]] == [100, None, 105]
    _, text = render.weekly_report(s[:2], gap, {}, dt.date(2026, 3, 2))
    assert "release downloads 100 (on 2026-03-01)" in text


def test_stored_traffic_is_never_shown_as_the_last_14_days():
    rows = {"2026-01-0%d" % d: {"count": 5, "uniques": d} for d in range(1, 6)}
    old = metrics.traffic_summary({"views": rows}, dt.date(2026, 3, 1))["views"]
    assert old == {"from": "2026-01-01", "to": "2026-01-05", "days": 5, "current": False,
                   "count": 25, "uniques_max_day": 5}
    rows["2026-02-25"] = {"count": 7, "uniques": 1}
    now = metrics.traffic_summary({"views": rows}, dt.date(2026, 3, 1))["views"]
    assert (now["from"], now["to"], now["days"], now["count"], now["current"]) == (
        "2026-02-25", "2026-02-25", 1, 7, True)
    js = (ROOT / "analytics" / "site" / "app.js").read_text()
    assert '"Traffic (last 14 days)"' not in js and "(stored, not current)" in js


def test_a_partial_rerun_keeps_parts_read_earlier_the_same_day(tmp_path):
    store, first = run(tmp_path)
    url = f"{API}/repos/{REPO}/releases?per_page=100"
    store, saved = run(tmp_path, gh=gh_routes(**{url: http_error(url, 502)}))
    assert saved["github"]["status"] == "partial" and saved["github"]["errors"] == {"releases": "http_error"}
    assert saved["github"]["assets"] == first["github"]["assets"] and "assets" in saved["github"]["carried"]


def test_deploy_only_when_pages_uses_github_actions():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "adoption-analytics.yml").read_text())
    steps = wf["jobs"]["deploy"]["steps"]
    check, deploy = steps[0], steps[-1]
    assert "repos/$REPO/pages" in check["run"] and ".build_type" in check["run"]
    assert deploy["if"] == "steps.pages.outputs.build_type == 'workflow'"


def test_pages_artifact_depends_on_collector_attempt_not_deploy_attempt():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "adoption-analytics.yml").read_text())
    collect, deploy = wf["jobs"]["collect"], wf["jobs"]["deploy"]
    upload = next(step for step in collect["steps"] if step.get("uses", "").startswith("actions/upload-pages-artifact@"))
    publish = next(step for step in deploy["steps"] if step.get("uses", "").startswith("actions/deploy-pages@"))
    # Whole-run retries share a run id but upload a different artifact.
    assert upload["with"]["name"] == collect["outputs"]["pages_artifact"]
    assert upload["with"]["name"] == "github-pages-${{ github.run_attempt }}"
    # A deploy-only retry still needs the name from the successful collect job.
    assert deploy["needs"] == "collect"
    assert publish["with"]["artifact_name"] == "${{ needs.collect.outputs.pages_artifact }}"


def test_release_only_observation_survives_repo_endpoint_failure(tmp_path):
    repo_url = f"{API}/repos/{REPO}"
    store, saved = run(tmp_path, gh=gh_routes(**{repo_url: http_error(repo_url, 503)}))
    assert saved["github"]["status"] == "partial" and "stars" not in saved["github"]
    assert saved["github"]["assets"] == {"11": 5}
    result = cli.build(store, None, NOW.date())
    assert result["github"]["downloads"] == {"date": "2026-12-19", "total": 5}
    assert result["github"]["stars_7d"] is None
    assert render.history_json(store.snapshots(), store.releases())["github"][-1]["downloads"] == 5
    assert (store.root / "tables/github.csv").read_text().splitlines()[-1].endswith(",2,5")


def test_failed_recent_traffic_is_cached_and_future_rows_are_excluded(tmp_path):
    store = Store(tmp_path / "data")
    store.merge_traffic({"views": [
        {"date": date, "count": count, "uniques": count}
        for date, count in (("2026-11-03", 100), ("2026-12-06", 11), ("2026-12-19", 7), ("2026-12-22", 99))
    ]})
    store.update_status({"ha": {"status": "ok"}, "github": {"traffic_status": "error"}}, "2026-12-19T10:00:00Z")
    traffic = cli.build(store, None, NOW.date())["traffic"]["views"]
    assert traffic == {"from": "2026-12-06", "to": "2026-12-19", "days": 2, "current": False,
                       "count": 18, "uniques_max_day": 11}
    store.update_status({"ha": {"status": "ok"}, "github": {"traffic_status": "not_configured"}},
                        "2026-12-19T11:00:00Z")
    assert cli.build(store, None, NOW.date())["traffic"] is None


def test_pages_needs_explicit_adoption_opt_in():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "adoption-analytics.yml").read_text())
    deploy = wf["jobs"]["deploy"]
    assert "vars.ADOPTION_PUBLISH_PAGES == 'true'" in deploy["if"]


def test_adoption_checks_every_four_hours_off_the_hour():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "adoption-analytics.yml").read_text())
    # PyYAML follows YAML 1.1 and interprets the Actions key `on` as True.
    assert wf[True]["schedule"] == [{"cron": "23 1,5,9,13,17,21 * * *"}]


def test_six_adoption_checks_keep_one_snapshot_per_utc_day(tmp_path):
    for hour in (1, 5, 9, 13, 17, 21):
        store, saved = run(tmp_path, now=NOW.replace(hour=hour))
    assert saved["first_retrieved_utc"] == "2026-12-19T01:23:00Z"
    assert saved["retrieved_utc"] == "2026-12-19T21:23:00Z"
    assert saved["revisions"] == 6
    assert [s["date"] for s in store.snapshots() if s["provenance"] == "automated"] == ["2026-12-19"]
