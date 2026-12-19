"""python -m analytics collect|build [--data DIR] [--site DIR]"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

from . import REPO, SCHEMA_VERSION, github_source, ha_source
from .http import Client
from .metrics import summarize
from .render import badges, history_json, tables, weekly_report
from .store import GOOD, Store, read_json, write_json, write_text

HERE = Path(__file__).parent


def cohort() -> list[str]:
    return list(read_json(HERE / "cohort.json")["domains"])


def collect(store: Store, now: dt.datetime, client: Client, gh_client: Client,
            traffic_client: Client | None, repo: str = REPO) -> dict[str, Any]:
    now_utc = now.astimezone(dt.UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    date = now_utc[:10]
    with store.lock(now.timestamp()):
        store.seed_baseline()
        ha, raw = ha_source.collect(client, cohort())
        if ha["status"] == "quarantined":
            store.quarantine(date, "ha", (raw or {}).get("daikin_cycle_ml"), ha["problems"])
        gh = github_source.collect(gh_client, repo, traffic_client)
        if "traffic" in gh:
            store.merge_traffic(gh.pop("traffic"))
        releases = gh.pop("releases", None)
        if releases is not None:
            store.merge_releases(releases, now_utc)
            gh["release_count"] = len(releases)
            gh["assets"] = {str(a["id"]): a["downloads"] for r in releases for a in r["assets"]}
        snap = {"schema": SCHEMA_VERSION, "date": date, "provenance": "automated",
                "retrieved_utc": now_utc, "ha": ha, "github": gh}
        attempt = copy.deepcopy(snap)
        saved = store.save_snapshot(snap)
        store.update_status(attempt, now_utc)
        return saved


def build(store: Store, site: Path | None, today: dt.date) -> dict[str, Any]:
    snaps = store.snapshots()
    releases = store.releases()
    summary = summarize(snaps, store.traffic(), store.status(), releases)
    write_json(store.root / "latest.json", summary)
    for name, text in tables(snaps).items():
        write_text(store.root / "tables" / name, text)
    for name, svg in badges(summary, today).items():
        write_text(store.root / "badges" / name, svg)
    key, report = weekly_report(snaps, summary, releases, today)
    write_text(store.root / "reports" / f"{key}.md", report)
    if site is not None:
        out = site / "adoption"
        if out.exists():
            shutil.rmtree(out)
        shutil.copytree(HERE / "site", out)
        data = out / "data"
        write_json(data / "summary.json", summary)
        write_json(data / "history.json", history_json(snaps, releases))
        write_json(data / "status.json", store.status())
        reports = sorted(p.stem for p in (store.root / "reports").glob("*.md"))
        write_json(data / "reports.json", reports)
        for sub in ("tables", "badges", "reports"):
            shutil.copytree(store.root / sub, data / sub, dirs_exist_ok=True)
        write_text(site / "index.html", '<!doctype html><meta charset="utf-8"><title>DCM</title>'
                   '<meta http-equiv="refresh" content="0; url=adoption/">'
                   '<a href="adoption/">DCM Adoption Observatory</a>\n')
        write_text(site / ".nojekyll", "")
    return summary


def step_summary(snap: dict[str, Any], summary: dict[str, Any]) -> str:
    kpi = summary.get("kpi") or {}
    rows = [("Home Assistant", snap["ha"].get("status")), ("GitHub", snap["github"].get("status")),
            ("Traffic", snap["github"].get("traffic_status")), ("Installations", kpi.get("total", "n/a")),
            ("Snapshot revisions", snap.get("revisions"))]
    return "| Item | Value |\n|---|---|\n" + "".join(f"| {k} | {v} |\n" for k, v in rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m analytics")
    parser.add_argument("command", choices=("collect", "build"))
    parser.add_argument("--data", type=Path, default=Path("adoption-data"))
    parser.add_argument("--site", type=Path, default=None)
    args = parser.parse_args(argv)
    store = Store(args.data)
    now = dt.datetime.now(dt.UTC)
    if args.command == "build":
        build(store, args.site, now.date())
        return 0
    gh_client = Client(token=os.environ.get("GITHUB_TOKEN") or None)
    traffic_token = os.environ.get("ADOPTION_TRAFFIC_TOKEN") or None
    traffic_client = Client(token=traffic_token) if traffic_token else None
    snap = collect(store, now, Client(), gh_client, traffic_client)
    summary = build(store, None, now.date())
    text = step_summary(snap, summary)
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if target:
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(text)
    sys.stdout.write(json.dumps({"ha": snap["ha"].get("status"), "github": snap["github"].get("status")}) + "\n")
    # The fresh attempt decides the exit code, not an earlier good reading kept for the day.
    return 0 if store.status()["sources"]["ha"] in GOOD else 1
