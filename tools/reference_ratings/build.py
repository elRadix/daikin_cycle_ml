#!/usr/bin/env python3
"""tools/reference_ratings/* -> custom_components/daikin_cycle_ml/data/reference_ratings.json (#1047).

Validates every transcribed row (units, positive capacity, positive or
quarantined input, COP range), derives the missing one of input / COP
(marked ``derived``), merges rows that repeat the same rating, refuses
two different values for one rating, applies quarantine.json and writes
the bundled file. ``--check`` exits 1 when the bundled file is stale.

    python3 tools/reference_ratings/build.py           # write
    python3 tools/reference_ratings/build.py --check   # CI drift check
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
OUT = REPO / "custom_components" / "daikin_cycle_ml" / "data" / "reference_ratings.json"
REGIMES = ("en14511_rated", "uni_ts_11300", "en14825_seasonal", "max_output", "min_output")
_NUMERIC = ("t_out_db", "t_out_wb", "t_ewc", "t_lwc", "plr_pct", "capacity_kw", "input_kw", "cop")
# shared_row is part of the key: EEDEN22 p106 prints a model-specific 2/1 W35
# rating and a second 2/1 W35 row (BAFA) with one value for every model.
_KEY = ("model", "mode", "regime", "condition", "application", "t_out_db", "t_out_wb", "t_lwc", "plr_pct",
        "shared_row")
_RANGES = {"t_out_db": (-30.0, 46.0), "t_out_wb": (-30.0, 40.0), "t_ewc": (5.0, 80.0), "t_lwc": (5.0, 80.0),
           "plr_pct": (1.0, 100.0), "capacity_kw": (0.1, 60.0), "input_kw": (0.0, 30.0)}
_COP_RANGE = {"heating": (0.8, 12.0), "cooling": (0.8, 20.0)}


class BuildError(Exception):
    """A transcribed row is invalid or contradicts another row."""


def _num(value: str) -> float | int | None:
    if value == "":
        return None
    f = float(value)
    return int(f) if f.is_integer() else f


def _clean(row: dict[str, str], where: str) -> dict[str, Any]:
    rec: dict[str, Any] = {k: v for k, v in row.items() if v != "" and k not in _NUMERIC}
    for k in _NUMERIC:
        v = _num(row.get(k, ""))
        if v is None:
            continue
        lo, hi = _RANGES.get(k, (-1e9, 1e9))
        if k != "cop" and not lo <= v <= hi:
            raise BuildError(f"{where}: {k}={v} outside [{lo}, {hi}]")
        rec[k] = v
    if rec.get("regime") not in REGIMES:
        raise BuildError(f"{where}: regime {rec.get('regime')!r}")
    if rec.get("mode") not in _COP_RANGE:
        raise BuildError(f"{where}: mode {rec.get('mode')!r}")
    if "capacity_kw" not in rec:
        raise BuildError(f"{where}: no capacity")
    if "cop" in rec:
        lo, hi = _COP_RANGE[rec["mode"]]
        if not lo <= rec["cop"] <= hi:
            raise BuildError(f"{where}: cop={rec['cop']} outside [{lo}, {hi}]")
    rec["shared_row"] = rec.get("shared_row") == "1"
    for k in ("pdf_page", "printed_page"):
        if k in rec:
            rec[k] = [int(p) for p in str(rec[k]).split(";")]
    return rec


def _derive(rec: dict[str, Any]) -> None:
    """Fill input or COP from the other; published values are never changed."""
    cap, inp, cop = rec["capacity_kw"], rec.get("input_kw"), rec.get("cop")
    if cop is not None:
        rec["cop_basis"] = "published"
    if inp is not None:
        rec["input_basis"] = "published"
    if cop is None and inp is not None and inp > 0:
        rec["cop"] = round(cap / inp, 2)
        rec["cop_basis"] = "derived"
    elif inp is None and cop is not None:
        rec["input_kw"] = round(cap / cop, 3)
        rec["input_basis"] = "derived"
    elif cop is not None and inp is not None and inp > 0 and abs(cap / inp - cop) > 0.011 * cop + 0.01:
        raise BuildError(f"{rec['model']}: published COP {cop} != {cap}/{inp}")


def _merge(old: dict[str, Any], new: dict[str, Any]) -> None:
    for k in ("capacity_kw", "input_kw", "cop"):
        if old.get(k) != new.get(k):
            raise BuildError(f"{old['model']} {old.get('t_out_db')}/{old.get('t_lwc')} {old['regime']}: "
                             f"{k} {old.get(k)} (p{old.get('pdf_page')}) vs {new.get(k)} (p{new.get('pdf_page')})")
    used = [u for u in (old.get("used_for", ""), new.get("used_for", "")) if u]
    if used:
        old["used_for"] = "; ".join(dict.fromkeys("; ".join(used).split("; ")))
    if "t_ewc" not in old and "t_ewc" in new:
        old["t_ewc"] = new["t_ewc"]
    old["pdf_page"] = sorted(set(old.get("pdf_page", []) + new.get("pdf_page", [])))


def _quarantine_key(q: dict[str, Any]) -> tuple[Any, ...]:
    return (q["source"], q["model"], q["regime"], q["t_out_db"], q["t_lwc"])


def build() -> dict[str, Any]:
    sources = json.loads((HERE / "sources.json").read_text(encoding="utf-8"))
    quarantine = json.loads((HERE / "quarantine.json").read_text(encoding="utf-8"))["records"]
    mapping = json.loads((HERE / "model_map.json").read_text(encoding="utf-8"))
    q_index = {_quarantine_key(q): q["reason"] for q in quarantine}
    merged: dict[tuple[Any, ...], dict[str, Any]] = {}
    for path in sorted((HERE / "transcriptions").glob("*.csv")):
        with path.open(encoding="utf-8") as fh:
            for n, row in enumerate(csv.DictReader(fh), 2):
                where = f"{path.name}:{n}"
                if row["source"] not in sources or path.stem != row["source"]:
                    raise BuildError(f"{where}: source {row['source']!r}")
                rec = _clean(row, where)
                _derive(rec)
                key = (rec["source"],) + tuple(rec.get(k) for k in _KEY)
                if key in merged:
                    _merge(merged[key], rec)
                else:
                    merged[key] = rec
    used_q = set()
    for rec in merged.values():
        qk = (rec["source"], rec["model"], rec["regime"], rec.get("t_out_db"), rec.get("t_lwc"))
        if qk in q_index:
            rec["quarantine"] = q_index[qk]
            used_q.add(qk)
        elif rec.get("input_basis") == "published" and rec["input_kw"] <= 0:
            raise BuildError(f"{rec['model']}: input {rec['input_kw']} kW must be quarantined")
    stale = set(q_index) - used_q
    if stale:
        raise BuildError(f"quarantine entries match no record: {sorted(stale)}")
    models = {r["model"] for r in merged.values()}
    for profile, links in mapping["profiles"].items():
        for link in links:
            if link["model"] not in models:
                raise BuildError(f"model_map {profile}: no record for {link['model']!r}")
    records = sorted(merged.values(), key=lambda r: (r["source"], r["model"], r["mode"], r["regime"],
                                                     r.get("condition", ""), r.get("t_lwc", -99), r.get("t_out_db", 0)))
    order = ("model", "indoor", "mode", "regime", "standard", "condition", "application", "t_out_db", "t_out_wb",
             "t_ewc", "t_ewc_note", "t_lwc", "plr_pct", "capacity_kw", "input_kw", "input_basis", "cop", "cop_basis",
             "shared_row", "quarantine", "used_for", "source", "table", "pdf_page", "printed_page", "note")
    return {
        "schema_version": 1,
        "_meta": {
            "issue": "#1047",
            "note": "Manufacturer rating records with exact condition, regime and source. Regimes are never mixed: "
                    "en14511_rated (fixed-point certification), uni_ts_11300 (full-load variable LWT), "
                    "en14825_seasonal (part load; LWT only where printed), max_output, min_output.",
            "license": "Values are published by Daikin Europe N.V. in the listed documents; compiled with page "
                       "references for attribution.",
            "generated_by": "tools/reference_ratings/build.py",
        },
        "sources": sources,
        "profiles": mapping["profiles"],
        "unmapped_profiles": mapping["unmapped"],
        "records": [{k: r[k] for k in order if k in r} for r in records],
    }


def render(payload: dict[str, Any]) -> str:
    """One record per line: reviewable diffs, compact file."""
    head = {k: v for k, v in payload.items() if k != "records"}
    body = ",\n".join("    " + json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in payload["records"])
    text = json.dumps(head, indent=2, ensure_ascii=False)
    return text[:-2] + ',\n  "records": [\n' + body + "\n  ]\n}\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    try:
        text = render(build())
    except BuildError as exc:
        print(f"build failed: {exc}", file=sys.stderr)
        return 2
    if args.check:
        current = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if current != text:
            print(f"{OUT.relative_to(REPO)} is stale: run tools/reference_ratings/build.py", file=sys.stderr)
            return 1
        return 0
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUT.relative_to(REPO)}: {text.count(chr(10))} lines")
    return 0


if __name__ == "__main__":
    sys.exit(main())
