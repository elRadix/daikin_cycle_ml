"""History on the adoption-data branch: dated snapshots, catalogs and status.

Every write is atomic (temp file + rename). A run never overwrites a manual
observation, and a same-day re-run keeps an earlier good source when the new
attempt failed.
"""
from __future__ import annotations

import contextlib
import json
import os
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from . import SCHEMA_VERSION

GOOD = ("ok", "partial")
LOCK_STALE_S = 3600
BASELINE = Path(__file__).parent / "baseline"


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=path.suffix)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        raise


def write_json(path: Path, data: Any) -> None:
    write_text(path, json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False) + "\n")


def read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


class Locked(Exception):
    """Another collection holds the store."""


class Store:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    @contextlib.contextmanager
    def lock(self, now: float | None = None) -> Iterator[None]:
        path = self.root / ".lock"
        self.root.mkdir(parents=True, exist_ok=True)
        now = time.time() if now is None else now
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            if now - path.stat().st_mtime < LOCK_STALE_S:
                raise Locked(str(path)) from None
            path.unlink()
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(fd)
        try:
            yield
        finally:
            with contextlib.suppress(FileNotFoundError):
                path.unlink()

    def snapshot_path(self, date: str) -> Path:
        return self.root / "snapshots" / date[:4] / f"{date}.json"

    def snapshots(self) -> list[dict[str, Any]]:
        out = []
        for path in sorted((self.root / "snapshots").glob("*/*.json")):
            data = read_json(path)
            if isinstance(data, dict) and data.get("schema") == SCHEMA_VERSION:
                out.append(data)
        return sorted(out, key=lambda s: str(s["date"]))

    def seed_baseline(self, source: Path = BASELINE) -> list[str]:
        """Copy the manually verified observations once; never overwrite a day."""
        added = []
        for path in sorted(source.glob("*.json")):
            data = read_json(path)
            target = self.snapshot_path(data["date"])
            if not target.exists():
                write_json(target, data)
                added.append(data["date"])
        return added

    def save_snapshot(self, snap: dict[str, Any]) -> dict[str, Any]:
        path = self.snapshot_path(snap["date"])
        old = read_json(path)
        if isinstance(old, dict):
            if old.get("provenance") == "manual":
                raise ValueError(f"{snap['date']} is a manual observation; correct it by hand")
            for source in ("ha", "github"):
                before = old.get(source) or {}
                if before.get("status") in GOOD and snap[source].get("status") not in GOOD:
                    snap[source] = before
                elif before.get("status") in GOOD and snap[source].get("status") == "partial":
                    # A part that failed now but was read earlier today keeps that reading.
                    carried = sorted(k for k in before if k not in snap[source])
                    for key in carried:
                        snap[source][key] = before[key]
                    if carried:
                        snap[source]["carried"] = carried
            snap["revisions"] = int(old.get("revisions", 1)) + 1
            snap["first_retrieved_utc"] = old.get("first_retrieved_utc", old.get("retrieved_utc"))
        else:
            snap["revisions"] = 1
            snap["first_retrieved_utc"] = snap["retrieved_utc"]
        write_json(path, snap)
        return snap

    # GitHub release catalog: stable ids, assets by id, deleted kept.
    def releases(self) -> dict[str, Any]:
        data = read_json(self.root / "github" / "releases.json", {})
        return dict(data) if isinstance(data, dict) else {}

    def merge_releases(self, releases: list[dict[str, Any]], seen_utc: str) -> dict[str, Any]:
        catalog = self.releases()
        current = set()
        for rel in releases:
            key = str(rel["id"])
            current.add(key)
            row = catalog.setdefault(key, {"assets": {}})
            row.update(tag=rel["tag"], published_utc=rel["published_utc"], prerelease=rel["prerelease"],
                       last_seen_utc=seen_utc, deleted=False)
            for asset in rel["assets"]:
                row["assets"][str(asset["id"])] = asset["name"]
        for key, row in catalog.items():
            if key not in current:
                row["deleted"] = True
        write_json(self.root / "github" / "releases.json", catalog)
        return catalog

    def traffic(self) -> dict[str, Any]:
        data = read_json(self.root / "github" / "traffic.json", {})
        return dict(data) if isinstance(data, dict) else {}

    def merge_traffic(self, traffic: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
        """By date; the newest reading of a day wins (GitHub keeps 14 days)."""
        data = self.traffic()
        for kind, rows in traffic.items():
            days = data.setdefault(kind, {})
            for row in rows:
                days[row["date"]] = {"count": row["count"], "uniques": row["uniques"]}
        write_json(self.root / "github" / "traffic.json", data)
        return data

    def quarantine(self, date: str, source: str, raw: Any, problems: list[str]) -> Path:
        path = self.root / "quarantine" / f"{date}-{source}.json"
        write_json(path, {"date": date, "source": source, "problems": problems, "raw": raw})
        return path

    def status(self) -> dict[str, Any]:
        data = read_json(self.root / "status.json", {})
        return dict(data) if isinstance(data, dict) else {}

    def update_status(self, snap: dict[str, Any], now_utc: str) -> dict[str, Any]:
        status = self.status()
        status["last_attempt_utc"] = now_utc
        ha = snap["ha"]
        if ha.get("status") in GOOD:
            status["last_success_utc"] = now_utc
            status["consecutive_failures"] = 0
        else:
            status["consecutive_failures"] = int(status.get("consecutive_failures", 0)) + 1
        etag = (ha.get("freshness") or {}).get("etag")
        if etag and etag == status.get("ha_etag"):
            status["unchanged_runs"] = int(status.get("unchanged_runs", 0)) + 1
        else:
            status["unchanged_runs"] = 0
        status["ha_etag"] = etag
        status["sources"] = {"ha": ha.get("status"), "github": snap["github"].get("status"),
                             "traffic": snap["github"].get("traffic_status", "not_configured")}
        write_json(self.root / "status.json", status)
        return status
