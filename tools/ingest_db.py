"""Ingest a Daikin Cycle ML database into the anonymised test fixtures.

The integration keeps its history in ``/config/.storage/daikin_cycle_ml_*.db``
(SQLite). A copy of a real database is the best test base for the storage
and report code. This tool turns one into a small, anonymised fixture:

- keeps every row, or with ``--days N`` the last N local days, of every
  time-series table
  (cycles + their features, cop_samples, cop_hourly, daily_summary,
  daily_stats, period_reports that end in the window, alerts) and every
  ``model_state`` row (per-day rows such as ``energy_acc.<day>`` only for
  days in the window);
- replaces every entity id (``sensor.x``, ``climate.y``, ...) in alert
  texts and model state by a placeholder (``sensor.user_1``), the same
  placeholder for the same id across the file;
- never stores a time-zone name, only the UTC offset at the newest row;
- writes ``tests/fixtures/db/<name>.sql.gz`` (a gzipped SQL dump, stable
  bytes: no time stamp in the gzip header) and updates ``INDEX.json``.

Usage:
    python tools/ingest_db.py DB --name NAME --model MODEL [--days N]
        [--note TEXT] [--out DIR]

Open the source with a copy, never the live file. Names of reporters are
never stored; ``--note`` describes the installation or the problem.
"""
from __future__ import annotations

import argparse
import gzip
import io
import json
import re
import sqlite3
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "tests" / "fixtures" / "db"

ENTITY_RE = re.compile(
    r"\b(sensor|binary_sensor|climate|automation|weather|notify|number|select|"
    r"switch|water_heater|input_number|input_boolean|script|button)\.([a-z0-9_]+)\b"
)
PER_DAY_KEY_RE = re.compile(r"^[a-z_]+\.(\d{4}-\d{2}-\d{2})$")
OWN_PREFIX = "daikin_cycle_ml"


class Anonymiser:
    """Same entity id -> same placeholder, numbered per domain."""

    def __init__(self) -> None:
        self.map: dict[str, str] = {}
        self._n: dict[str, int] = {}

    def entity(self, match: re.Match[str]) -> str:
        domain, obj = match.group(1), match.group(2)
        if obj.startswith(OWN_PREFIX) and domain != "automation":
            return match.group(0)
        key = f"{domain}.{obj}"
        if key not in self.map:
            self._n[domain] = self._n.get(domain, 0) + 1
            self.map[key] = f"{domain}.user_{self._n[domain]}"
        return self.map[key]

    def text(self, value: Any) -> Any:
        return ENTITY_RE.sub(self.entity, value) if isinstance(value, str) else value


def _tables(src: sqlite3.Connection) -> list[str]:
    rows = src.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    return [r[0] for r in rows]


def _local_day(ts: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def _window(src: sqlite3.Connection, days: int) -> tuple[float, str, float]:
    """(cutoff ts, first local day, newest ts) of the window."""
    newest = max(
        float(src.execute("SELECT COALESCE(MAX(ts), 0) FROM cop_samples").fetchone()[0] or 0),
        float(src.execute("SELECT COALESCE(MAX(COALESCE(end_ts, start_ts)), 0) FROM cycles").fetchone()[0] or 0),
    )
    if days <= 0:  # every row
        oldest = float(src.execute("SELECT COALESCE(MIN(start_ts), 0) FROM cycles").fetchone()[0] or 0)
        first = min(oldest, float(src.execute("SELECT COALESCE(MIN(ts), 0) FROM cop_samples").fetchone()[0] or oldest))
        first_day = min(_local_day(first), str(src.execute("SELECT COALESCE(MIN(day), '9999') FROM daily_stats").fetchone()[0]))
    else:
        first_day = _local_day(newest - (days - 1) * 86400.0)
    cutoff = time.mktime(time.strptime(first_day, "%Y-%m-%d"))
    return cutoff, first_day, newest


# table -> WHERE clause on the source (cutoff ts, first day as parameters)
FILTERS: dict[str, tuple[str, str]] = {
    "cycles": ("COALESCE(end_ts, start_ts) >= :cut", "start_ts"),
    "features": ("cycle_id IN (SELECT id FROM cycles WHERE COALESCE(end_ts, start_ts) >= :cut)", "cycle_id"),
    "cop_samples": ("ts >= :cut", "ts"),
    "cop_hourly": ("ts_hour * 3600 >= :cut", "ts_hour, mode"),
    "daily_summary": ("day >= :day", "day, mode"),
    "daily_stats": ("day >= :day", "day, mode"),
    "period_reports": ("last_day >= :day", "period_type, period_key, mode"),
    "alerts": ("ts >= :cut", "ts"),
    "model_state": ("key NOT LIKE 'native.runtime.%' AND key NOT LIKE 'nc1.comfort_trim.%'", "key"),
}


def build(src_path: Path, days: int) -> tuple[sqlite3.Connection, dict[str, Any]]:
    """In-memory trimmed, anonymised copy of ``src_path`` and its summary."""
    src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)
    cutoff, first_day, newest = _window(src, days)
    anon = Anonymiser()
    dst = sqlite3.connect(":memory:")
    for (sql,) in src.execute(
        "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' "
        "ORDER BY type DESC, name"
    ):
        dst.execute(sql)
    counts: dict[str, int] = {}
    for table in _tables(src):
        where, order = FILTERS.get(table, ("1", "rowid"))
        cur = src.execute(f"SELECT * FROM {table} WHERE {where} ORDER BY {order}", {"cut": cutoff, "day": first_day})
        cols = [d[0] for d in cur.description]
        rows = []
        for row in cur.fetchall():
            rec = dict(zip(cols, row))
            if table == "model_state":
                m = PER_DAY_KEY_RE.match(str(rec["key"]))
                if m and m.group(1) < first_day:
                    continue
                rec["value_json"] = anon.text(rec["value_json"])
            if table == "alerts":
                rec["message"] = anon.text(rec["message"])
            rows.append(tuple(rec[c] for c in cols))
        if rows:
            marks = ",".join("?" * len(cols))
            dst.executemany(f"INSERT INTO {table} ({','.join(cols)}) VALUES ({marks})", rows)
        counts[table] = len(rows)
    seq = [r for r in src.execute("SELECT name, seq FROM sqlite_sequence")] if "sqlite_sequence" in {
        r[0] for r in src.execute("SELECT name FROM sqlite_master")} else []
    dst.execute("DELETE FROM sqlite_sequence")
    dst.executemany("INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)", seq)
    dst.commit()
    offset_h = (time.mktime(time.gmtime(newest)) - newest) / -3600.0
    summary = {
        "first_day": first_day,
        "last_day": _local_day(newest),
        "newest_ts": round(newest, 3),
        "utc_offset_h": round(offset_h, 2),
        "rows": counts,
        "entities_replaced": len(anon.map),
    }
    src.close()
    return dst, summary


def dump_gz(conn: sqlite3.Connection, path: Path) -> None:
    text = "\n".join(conn.iterdump()) + "\n"
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buf, mtime=0) as gz:
        gz.write(text.encode("utf-8"))
    path.write_bytes(buf.getvalue())


def load(path: Path, target: Path | str = ":memory:") -> sqlite3.Connection:
    """Open a fixture written by ``dump_gz`` (tests use this)."""
    conn = sqlite3.connect(str(target))
    conn.executescript(gzip.decompress(Path(path).read_bytes()).decode("utf-8"))
    conn.commit()
    return conn


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("db", type=Path)
    ap.add_argument("--name", required=True, help="file name without extension, e.g. epra12eav3_20261206")
    ap.add_argument("--model", required=True)
    ap.add_argument("--days", type=int, default=0, help="last N local days; 0 = all (default)")
    ap.add_argument("--note", default="")
    ap.add_argument("--origin", choices=("user", "maintainer"), default="maintainer")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    conn, summary = build(args.db, args.days)
    target = args.out / f"{args.name}.sql.gz"
    dump_gz(conn, target)
    index_path = args.out / "INDEX.json"
    index = json.loads(index_path.read_text()) if index_path.exists() else {"files": []}
    entry = {"file": target.name, "model": args.model, "origin": args.origin, "days": args.days,
             "note": args.note, **summary}
    index["files"] = [f for f in index["files"] if f.get("file") != target.name] + [entry]
    index["files"].sort(key=lambda f: f["file"])
    index_path.write_text(json.dumps(index, indent=2, ensure_ascii=False) + "\n")
    print(f"{target} ({target.stat().st_size // 1024} KB): {summary['rows']}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
