"""Build a public numeric projection of reviewed measurement tables from a database copy.

The explicit field list excludes arbitrary SQL, model payloads, logs, alerts,
free-form metadata and identifiers. Timestamps and numeric measurements remain
potentially identifying. Human consent and review are required before publication.
"""
from __future__ import annotations

import argparse
import datetime
import gzip
import io
import json
import math
import re
from contextlib import closing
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

# Schema, values and output order are independent of untrusted source DDL.
FIELDS = {
    "cycles": "id start_ts end_ts duration_s mode dT_max dT_avg rps_max rps_avg outdoor_temp buh_used defrost_used quality_score cop_avg cop_sample_count thermal_kw_avg is_reconstructed",
    "cop_samples": "id ts cop lwt outdoor r1t r4t flow_lmin power_stable mode source cop_source boiler_active buh_active is_transition_artifact is_reconstructed thermal_kw power_w rps",
    "cop_hourly": "ts_hour mode n_samples cop_mean cop_p10 cop_p50 cop_p90 cop_std lwt_mean outdoor_mean",
    "model_state": "key value_json",
}
ENUM = {
    "mode": {"heating", "cooling", "dhw", "defrost", "idle", "unknown"},
    "source": {"interval", "tick", "cycle_close"},
    "cop_source": {"cop_sensor", "computed_power_meter", "computed_espaltherma_v2_stats",
                   "computed_inverter_estimated_v1", "espaltherma_heat_output"},
    "key": {"public"},
}
TIME = {"cycles": "COALESCE(end_ts,start_ts)", "cop_samples": "ts", "cop_hourly": "ts_hour*3600"}


def _allowed(column: str, value: Any) -> bool:
    if column == "value_json":
        return isinstance(value, str) and re.fullmatch(r"-?(?:0|[1-9][0-9]{0,8})", value) is not None
    if column in ENUM:
        return value in ENUM[column]
    return type(value) in (float, int) and math.isfinite(value)


def privacy_check(db: sqlite3.Connection) -> None:
    """Reject unexpected objects, DDL, fields and non-numeric payloads before writing."""
    for kind, table, sql in db.execute("SELECT type,name,sql FROM sqlite_master"):
        if kind != "table" or table not in FIELDS:
            raise ValueError("Unexpected public object")
        fields = [r[1] for r in db.execute(f"PRAGMA table_info({table})")]
        if not set(fields) <= set(FIELDS[table].split()) or sql != _ddl(table, fields):
            raise ValueError("Unexpected public schema")
        for row in db.execute(f"SELECT * FROM {table}"):
            if any(v is not None and not _allowed(k, v) for k, v in zip(fields, row, strict=True)):
                raise ValueError("Unexpected public value")


def _ddl(table: str, fields: list[str]) -> str:
    return f"CREATE TABLE {table} ({','.join(fields)})"


def _local_day(ts: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def build(src_path: Path, days: int) -> tuple[sqlite3.Connection, dict[str, Any]]:
    """Copy only approved measurements. Do not copy source tables, indices or triggers."""
    dst = sqlite3.connect(":memory:")
    counts = {}
    with closing(sqlite3.connect(src_path.resolve().as_uri() + "?mode=ro", uri=True)) as src:
        src.execute("PRAGMA trusted_schema=OFF")
        src.execute("BEGIN")
        tables = {r[1] for r in src.execute("PRAGMA table_list") if r[2] == "table" and r[0] == "main"}
        bounds = [src.execute(f"SELECT MIN({expr}), MAX({expr}) FROM {table}").fetchone()
                  for table, expr in TIME.items() if table in tables]
        newest = max((b for _, b in bounds if b is not None), default=0)
        oldest = min((a for a, _ in bounds if a is not None), default=0)
        first = datetime.date.fromtimestamp(newest) - datetime.timedelta(days=days-1) if days else datetime.date.fromtimestamp(oldest)
        cutoff = time.mktime(first.timetuple())
        for table, names in FIELDS.items():
            if table not in tables:
                continue
            present = {r[1] for r in src.execute(f"PRAGMA table_info({table})")}
            fields = [k for k in names.split() if k in present]
            if not fields or (table == "model_state" and len(fields) != 2):
                continue
            dst.execute(_ddl(table, fields))
            where = f"{TIME[table]} >= :cut ORDER BY {TIME[table]}" if table in TIME else "key='public'"
            counts[table] = 0
            for row in src.execute(f"SELECT {','.join(fields)} FROM {table} WHERE {where}", {"cut": cutoff}):
                clean = [v if _allowed(k, v) else None for k, v in zip(fields, row, strict=True)]
                if table == "model_state" and None in clean:
                    continue
                dst.execute(f"INSERT INTO {table} VALUES ({','.join('?'*len(fields))})", clean)
                counts[table] += 1
    dst.commit()
    privacy_check(dst)
    return dst, {"first_day": first.isoformat(), "last_day": _local_day(newest), "newest_ts": round(newest, 3),
                 "rows": counts, "projection": "public_numeric_v1"}


def dump_gz(conn: sqlite3.Connection, path: Path) -> None:
    privacy_check(conn)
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
    if (args.days < 0 or args.note or not re.fullmatch(r"[a-z0-9_]{1,60}", args.name)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", args.model)):
        ap.error("Use a public model code and fixture slug, nonnegative days and no free-form notes")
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
