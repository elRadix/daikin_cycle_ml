#!/usr/bin/env python3
"""Before/after coverage + audit of manufacturer reference data (#1047).

Reads datasheets.json (the "before": what the consumers read today) and
reference_ratings.json (the imported records) and writes:

* docs/reference_coverage.json  machine-readable
* docs/REFERENCE_COVERAGE.md    human-readable

``--check`` exits 1 when either file is stale (run by the tests).
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent.parent
DATA = REPO / "custom_components" / "daikin_cycle_ml" / "data"
OUT_JSON = REPO / "docs" / "reference_coverage.json"
OUT_MD = REPO / "docs" / "REFERENCE_COVERAGE.md"
GRID_T_OUT = (-15, -7, 2, 7, 12)
GRID_LWT = (35, 45, 55)
HT_T_OUT = (-7, -2, 2, 7)
HT_LWT = (55, 60, 65, 70, 80)
REGIMES = ("en14511_rated", "uni_ts_11300", "en14825_seasonal", "max_output", "min_output")
# Sources named in #1047 that this import does not cover yet. Status:
# not_yet_researched | not_retrieved (named, not fetched) | quarantined.
OPEN_SOURCES = [
    ("KEYMARK 011-1W0929, 011-1W1130, 011-1W1338, 011-1W0314", "not_retrieved",
     "EPSK08/12/14, EPSKS and EVLQ08 nominal and seasonal points: the certificate PDFs were not fetched"),
    ("EDLQ/EBLQ 11-16 C(V3/W1) data books", "not_yet_researched", "no certification table imported"),
    ("EPGA, EVLQ05, EKHBRD / ERRQ cascade pairs, EPSKS seasonal, GEO brine", "not_yet_researched",
     "no source document imported"),
    ("EPSK cold-weather W65-75 (variable temperature certification)", "not_yet_researched",
     "EEDEN25 p40 holds W35/45/55 and UNI/TS rows only"),
    ("EVLQ08 A2/W35 COP 4.24 in datasheets.json", "open",
     "EN14825 point possibly labelled as fixed W35; no source in this import to confirm"),
]


def _load_module() -> Any:
    path = REPO / "custom_components" / "daikin_cycle_ml" / "engine" / "reference_ratings.py"
    spec = importlib.util.spec_from_file_location("reference_ratings", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _grid(cells: set[tuple[float, float]], ts: tuple[int, ...], ws: tuple[int, ...]) -> int:
    return sum(1 for t in ts for w in ws if (float(t), float(w)) in cells)


def _band(n: int) -> str:
    return "0" if n == 0 else "1" if n == 1 else "2" if n == 2 else ">=3"


def _audit(ds: dict[str, Any], data: dict[str, Any], rr: Any) -> list[dict[str, Any]]:
    """Existing datasheets.json points against the imported records."""
    rated = [r for r in data["records"] if r["regime"] == "en14511_rated" and r["mode"] == "heating"]
    mapped = {k: {link["model"] for link in v} for k, v in data["profiles"].items()}
    findings: list[dict[str, Any]] = []
    for key, prof in sorted(ds.items()):
        pts = prof.get("points") or []
        seen: dict[tuple[Any, Any], list[str]] = defaultdict(list)
        for p in pts:
            seen[(p.get("cop"), p.get("hc"))].append(p["label"])
            if p.get("hc") is None:
                continue
            same = sorted({r["model"] for r in rated if r.get("t_out_db") == p["t_out"] and r.get("t_lwc") == p["t_lwc"]
                           and r.get("cop") == p["cop"] and r["capacity_kw"] == p["hc"]})
            if same and not set(same) & mapped.get(key, set()):
                findings.append({"profile": key, "point": p["label"], "kind": "value_from_other_model",
                                 "detail": f"equals the rating of {', '.join(same)}, which is not mapped to this profile"})
            mine = [r for r in rated if r["model"] in mapped.get(key, set()) and rr.usable(r)
                    and r.get("t_out_db") == p["t_out"] and r.get("t_lwc") == p["t_lwc"]]
            if mine and not any(r.get("cop") == p["cop"] for r in mine):
                findings.append({"profile": key, "point": p["label"], "kind": "differs_from_source",
                                 "detail": f"datasheets.json {p['cop']} / {p['hc']} kW; source "
                                           + ", ".join(f"{r['cop']} / {r['capacity_kw']} kW ({r['model']})" for r in mine)})
        for (cop, hc), labels in seen.items():
            if len(labels) > 1:
                findings.append({"profile": key, "point": ", ".join(labels), "kind": "same_value_two_conditions",
                                 "detail": f"COP {cop} / {hc} kW at {len(labels)} conditions"})
    by_points: dict[str, list[str]] = defaultdict(list)
    for key, prof in ds.items():
        sig = json.dumps(sorted((p["t_out"], p["t_lwc"], p["cop"]) for p in prof.get("points") or []))
        if len(prof.get("points") or []) >= 3:
            by_points[sig].append(key)
    for keys in by_points.values():
        families = {k[:4] for k in keys}
        if len(families) > 1:
            findings.append({"profile": ", ".join(sorted(keys)), "point": "all", "kind": "identical_across_families",
                             "detail": "the same point set is stored for different model families"})
    return findings


def report() -> dict[str, Any]:
    rr = _load_module()
    ds = json.loads((DATA / "datasheets.json").read_text(encoding="utf-8"))["models"]
    data = rr.parse(json.loads((DATA / "reference_ratings.json").read_text(encoding="utf-8")))
    recs = data["records"]
    before_cells = after_cells = 0
    profiles: dict[str, Any] = {}
    bands: Counter[str] = Counter()
    for key in sorted(ds):
        prof = ds[key]
        pts = {(float(p["t_out"]), float(p["t_lwc"])) for p in prof.get("points") or []}
        cov = rr.coverage(data, key)
        _, rated = rr.profile_records(data, key, "en14511_rated")
        rated_cells = set(rr._points(rated, "en14511_rated", "cop"))  # noqa: SLF001
        _, mx = rr.profile_records(data, key, "max_output")
        max_cells = set(rr._points(mx, "max_output", "capacity_kw"))  # noqa: SLF001
        before = _grid(pts, GRID_T_OUT, GRID_LWT)
        after = _grid(pts | rated_cells, GRID_T_OUT, GRID_LWT)
        before_cells += before
        after_cells += after
        n_after = len(pts | rated_cells)
        bands[_band(n_after)] += 1
        status = ("imported" if cov["regimes"] else "unmapped" if key in data["unmapped_profiles"]
                  else "not_yet_researched")
        profiles[key] = {
            "family": prof.get("family"), "verified": prof.get("verified"), "datasheet_points": len(pts),
            "regimes": cov["regimes"], "models": cov["models"],
            "grid_before": before, "grid_after": after, "rated_points_after": n_after,
            "max_output_cells_w55_w80": _grid(max_cells, HT_T_OUT, HT_LWT),
            "status": status, "reason": data["unmapped_profiles"].get(key, ""),
        }
    mapped_models = {link["model"] for v in data["profiles"].values() for link in v}
    unmapped_models = sorted({r["model"] for r in recs} - mapped_models)
    size = len(GRID_T_OUT) * len(GRID_LWT)
    return {
        "issue": "#1047",
        "grid": {"t_out": list(GRID_T_OUT), "lwt": list(GRID_LWT),
                 "note": "illustrative research grid, not an operating envelope"},
        "totals": {
            "profiles": len(ds), "datasheet_points": sum(len(p.get("points") or []) for p in ds.values()),
            "profiles_verified": sum(1 for p in ds.values() if p.get("verified") is True),
            "grid_positions": len(ds) * size, "grid_before": before_cells, "grid_after": after_cells,
            "reference_records": len(recs),
            "reference_records_usable": sum(1 for r in recs if rr.usable(r)),
            "quarantined": sum(1 for r in recs if r.get("quarantine")),
            "shared_rows": sum(1 for r in recs if r.get("shared_row")),
            "by_regime": dict(Counter(r["regime"] for r in recs)),
            "by_source": dict(Counter(r["source"] for r in recs)),
            "by_mode": dict(Counter(r["mode"] for r in recs)),
            "derived_cop": sum(1 for r in recs if r.get("cop_basis") == "derived"),
            "derived_input": sum(1 for r in recs if r.get("input_basis") == "derived"),
            "profiles_by_rated_points": dict(sorted(bands.items())),
            "profiles_with_records": sum(1 for p in profiles.values() if p["status"] == "imported"),
        },
        "profiles": profiles,
        "rating_models_without_profile": unmapped_models,
        "quarantine": [{k: r[k] for k in ("model", "regime", "t_out_db", "t_lwc", "capacity_kw", "input_kw",
                                          "quarantine", "source") if k in r}
                       for r in recs if r.get("quarantine")],
        "audit": _audit(ds, data, rr),
        "open_sources": [{"source": s, "status": st, "note": n} for s, st, n in OPEN_SOURCES],
    }


def _md(rep: dict[str, Any]) -> str:
    t = rep["totals"]
    pct = lambda n: f"{100 * n / t['grid_positions']:.1f}%"  # noqa: E731
    out = [
        "# Manufacturer reference coverage",
        "",
        "Generated by `tools/reference_ratings/coverage.py` from",
        "`data/datasheets.json` (what the COP comparison reads today) and",
        "`data/reference_ratings.json` (imported manufacturer records, #1047).",
        "Do not edit by hand.",
        "",
        "## Totals",
        "",
        "| | Value |",
        "|---|---:|",
        f"| Profiles in datasheets.json | {t['profiles']} |",
        f"| Points in datasheets.json | {t['datasheet_points']} |",
        f"| Profiles marked verified | {t['profiles_verified']} |",
        f"| Grid positions filled before (outdoor -15/-7/2/7/12 x LWT 35/45/55) | "
        f"{t['grid_before']} / {t['grid_positions']} ({pct(t['grid_before'])}) |",
        f"| Grid positions filled with the rated records | "
        f"{t['grid_after']} / {t['grid_positions']} ({pct(t['grid_after'])}) |",
        f"| Reference records (unique) | {t['reference_records']} |",
        f"| Usable by a resolver | {t['reference_records_usable']} |",
        f"| Quarantined | {t['quarantined']} |",
        f"| Shared rows (one value for every model) | {t['shared_rows']} |",
        f"| COP derived from capacity / input | {t['derived_cop']} |",
        f"| Input derived from capacity / COP | {t['derived_input']} |",
        f"| Profiles with imported records | {t['profiles_with_records']} |",
        "",
        "The grid is a research metric, not an operating envelope. Records",
        "of other regimes (UNI/TS, EN 14825 seasonal, maximum and minimum",
        "output) are counted per profile below and never fill this grid.",
        "",
        "### Records by regime",
        "",
        "| Regime | Records |",
        "|---|---:|",
        *[f"| {k} | {v} |" for k, v in sorted(t["by_regime"].items())],
        "",
        "### Records by source",
        "",
        "| Source | Records |",
        "|---|---:|",
        *[f"| {k} | {v} |" for k, v in sorted(t["by_source"].items())],
        "",
        "### Profiles by number of rated points",
        "",
        "| Rated points | Profiles |",
        "|---|---:|",
        *[f"| {k} | {v} |" for k, v in t["profiles_by_rated_points"].items()],
        "",
        "## Per profile",
        "",
        "Level: exact (label is the nameplate), family_code (catalogue code",
        "without the revision letter), row_label (table row covers the family).",
        "",
        "| Profile | Status | Grid before | Grid after | Regimes (level: usable records) |",
        "|---|---|---:|---:|---|",
    ]
    for key, p in rep["profiles"].items():
        regs = "; ".join(f"{r} ({v['level']}: {v['heating_usable']})" for r, v in p["regimes"].items()) or p["reason"]
        out.append(f"| {key} | {p['status']} | {p['grid_before']} | {p['grid_after']} | {regs} |")
    out += ["", "## Rating models without a profile", "",
            "Imported, but no app profile is equated with them (see the",
            "unmapped reasons above):", ""]
    out += [f"- {m}" for m in rep["rating_models_without_profile"]]
    out += ["", "## Quarantine", "", "Kept with their published values, never used by a resolver:", "",
            "| Model | Regime | Point | Capacity / input | Reason |", "|---|---|---|---|---|"]
    for q in rep["quarantine"]:
        out.append(f"| {q['model']} | {q['regime']} | A{q.get('t_out_db')}/W{q.get('t_lwc')} | "
                   f"{q['capacity_kw']} / {q.get('input_kw')} kW | {q['quarantine']} |")
    out += ["", "## Audit of datasheets.json", "",
            "Found by comparing the existing profile points with the imported",
            "records. Nothing in datasheets.json was changed by this import.", "",
            "| Profile | Point | Finding | Detail |", "|---|---|---|---|"]
    for f in rep["audit"]:
        out.append(f"| {f['profile']} | {f['point']} | {f['kind']} | {f['detail']} |")
    out += ["", "## Open sources (gap register)", "", "| Source | Status | Note |", "|---|---|---|"]
    out += [f"| {s['source']} | {s['status']} | {s['note']} |" for s in rep["open_sources"]]
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    rep = report()
    texts = {OUT_JSON: json.dumps(rep, indent=1, ensure_ascii=False) + "\n", OUT_MD: _md(rep)}
    if args.check:
        stale = [p for p, txt in texts.items() if not p.exists() or p.read_text(encoding="utf-8") != txt]
        for p in stale:
            print(f"{p.relative_to(REPO)} is stale: run tools/reference_ratings/coverage.py", file=sys.stderr)
        return 1 if stale else 0
    for p, txt in texts.items():
        p.write_text(txt, encoding="utf-8")
    print(json.dumps(rep["totals"], indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
