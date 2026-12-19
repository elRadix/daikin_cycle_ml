"""Manufacturer rating records: loader, resolver and coverage (#1047).

``data/reference_ratings.json`` holds every imported manufacturer rating
with its exact condition, regime and source page (built by
tools/reference_ratings/build.py). datasheets.json stays the profile
file the existing consumers read; this module is a separate, read-only
reference layer.

Rules the resolver keeps:

* regimes are never mixed: a COP is interpolated from one regime only
  (``en14511_rated`` by default); a maximum-output map never stands in
  for a nominal rating;
* only heating records with a printed leaving water temperature take part;
  shared rows (one value printed for every model) and quarantined records
  never do;
* a profile uses the records of its best evidence level only
  (exact > family_code > row_label);
* interpolation is bounded: the point must lie between rated outdoor
  temperatures on the LWT levels used, and between those LWT levels.
  Outside the rated points the answer is None (no extrapolation).

No Home Assistant imports: the caller loads the file in an executor.
"""
from __future__ import annotations

import json
import logging
import math
from collections.abc import Iterable, Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

_LOGGER = logging.getLogger(__name__)

SCHEMA_VERSION = 1
BUNDLED_PATH = Path(__file__).resolve().parent.parent / "data" / "reference_ratings.json"
REGIMES = ("en14511_rated", "uni_ts_11300", "en14825_seasonal", "max_output", "min_output")
LEVELS = ("exact", "family_code", "row_label")
GRID_T_OUT = (-15, -7, 2, 7, 12)
GRID_LWT = (35, 45, 55)
_EXACT_K = 0.05


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    f = float(value)
    return f if math.isfinite(f) else None


def _valid_record(rec: Any) -> bool:
    if not isinstance(rec, Mapping):
        return False
    if not isinstance(rec.get("model"), str) or rec.get("regime") not in REGIMES:
        return False
    if rec.get("mode") not in ("heating", "cooling"):
        return False
    cap = _finite(rec.get("capacity_kw"))
    return cap is not None and cap > 0


def parse(raw: Any) -> dict[str, Any]:
    """Validated payload, or {} when unusable. Invalid records are dropped."""
    if not isinstance(raw, Mapping) or raw.get("schema_version") != SCHEMA_VERSION:
        return {}
    records = raw.get("records")
    profiles = raw.get("profiles")
    if not isinstance(records, list) or not isinstance(profiles, Mapping):
        return {}
    clean = [dict(r) for r in records if _valid_record(r)]
    if len(clean) != len(records):
        _LOGGER.warning("reference ratings: %d invalid records dropped", len(records) - len(clean))
    links: dict[str, list[dict[str, str]]] = {}
    for key, items in profiles.items():
        if isinstance(key, str) and isinstance(items, list):
            links[key] = [dict(i) for i in items if isinstance(i, Mapping)
                          and isinstance(i.get("model"), str) and i.get("level") in LEVELS]
    sources = raw.get("sources")
    unmapped = raw.get("unmapped_profiles")
    return {"records": clean, "profiles": links,
            "sources": dict(sources) if isinstance(sources, Mapping) else {},
            "unmapped_profiles": dict(unmapped) if isinstance(unmapped, Mapping) else {}}


@lru_cache(maxsize=2)
def load(path: Path = BUNDLED_PATH) -> dict[str, Any]:
    """Read and validate the bundled file once. {} on any failure."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        _LOGGER.error("reference ratings unreadable: %s", exc)
        return {}
    return parse(raw)


def usable(rec: Mapping[str, Any]) -> bool:
    """A record a resolver may use: not shared across models, not quarantined."""
    return not rec.get("shared_row") and not rec.get("quarantine")


def profile_records(data: Mapping[str, Any], profile: str | None,
                    regime: str | None = None) -> tuple[str | None, list[dict[str, Any]]]:
    """(evidence level, records) for a profile key: the best level that has
    records (of ``regime`` when given). Levels are chosen per regime, so a
    catalogue maximum-output map never hides a data book rating."""
    if not profile:
        return None, []
    links = data.get("profiles", {}).get(profile.lower(), [])
    by_model: dict[str, list[dict[str, Any]]] = {}
    for rec in data.get("records", []):
        if regime is None or rec.get("regime") == regime:
            by_model.setdefault(rec["model"], []).append(rec)
    for level in LEVELS:
        models = [link["model"] for link in links if link["level"] == level]
        recs = [r for m in models for r in by_model.get(m, [])]
        if recs:
            return level, recs
    return None, []


def _points(records: Iterable[Mapping[str, Any]], regime: str, field: str) -> dict[tuple[float, float], float]:
    """(t_out, lwt) -> value for usable heating records of one regime.

    Two records at one coordinate (e.g. the same rating from two documents)
    keep their mean; their spread is visible in the coverage report.
    """
    acc: dict[tuple[float, float], list[float]] = {}
    for rec in records:
        if rec.get("regime") != regime or rec.get("mode") != "heating" or not usable(rec):
            continue
        t, w, v = _finite(rec.get("t_out_db")), _finite(rec.get("t_lwc")), _finite(rec.get(field))
        if t is None or w is None or v is None or v <= 0:
            continue
        acc.setdefault((t, w), []).append(v)
    return {k: sum(v) / len(v) for k, v in acc.items()}


def _along(pairs: list[tuple[float, float]], x: float) -> tuple[float, str] | None:
    """Linear value at x between the nearest pair that brackets it."""
    pairs = sorted(pairs)
    for px, pv in pairs:
        if abs(px - x) <= _EXACT_K:
            return pv, "exact"
    lower = [p for p in pairs if p[0] < x]
    upper = [p for p in pairs if p[0] > x]
    if not lower or not upper:
        return None
    (x0, v0), (x1, v1) = lower[-1], upper[0]
    return v0 + (v1 - v0) * (x - x0) / (x1 - x0), "interpolated"


def interpolate(points: Mapping[tuple[float, float], float], t_out: float, lwt: float) -> dict[str, Any] | None:
    """Bounded interpolation in outdoor temperature, then in LWT. None outside."""
    levels: dict[float, list[tuple[float, float]]] = {}
    for (t, w), v in points.items():
        levels.setdefault(w, []).append((t, v))
    rows: list[tuple[float, float]] = []
    for w, pairs in sorted(levels.items()):
        hit = _along(pairs, t_out)
        if hit is not None:
            # At a rated leaving-water level, only its own outdoor
            # interpolation matters. Other levels were not used.
            if abs(w - lwt) <= _EXACT_K:
                return {"value": hit[0], "basis": hit[1]}
            rows.append((w, hit[0]))
    final = _along(rows, lwt)
    return {"value": final[0], "basis": "interpolated"} if final is not None else None


def expected(data: Mapping[str, Any], profile: str | None, t_out: Any, lwt: Any, *,
             regime: str = "en14511_rated", field: str = "cop") -> dict[str, Any] | None:
    """Rated value at the operating point from one regime, or None.

    ``field`` is ``cop`` or ``capacity_kw``. The answer carries the regime,
    the evidence level of the profile mapping and whether it was read
    exactly or interpolated, so a consumer never mistakes it for a
    measurement.
    """
    t, w = _finite(t_out), _finite(lwt)
    if t is None or w is None or regime not in REGIMES:
        return None
    level, recs = profile_records(data, profile, regime)
    pts = _points(recs, regime, field)
    hit = interpolate(pts, t, w) if pts else None
    if hit is None:
        return None
    return {"value": round(hit["value"], 3 if field == "capacity_kw" else 2), "basis": hit["basis"],
            "regime": regime, "field": field, "level": level, "points": len(pts)}


def _grid_hits(points: Iterable[tuple[float, float]]) -> int:
    cells = set(points)
    return sum(1 for t in GRID_T_OUT for w in GRID_LWT if (float(t), float(w)) in cells)


def coverage(data: Mapping[str, Any], profile: str | None) -> dict[str, Any]:
    """Per-profile, per-regime counts (best evidence level per regime) and grid hits."""
    regimes: dict[str, dict[str, Any]] = {}
    models: set[str] = set()
    for regime in REGIMES:
        level, recs = profile_records(data, profile, regime)
        if not recs:
            continue
        models.update(r["model"] for r in recs)
        heat = [r for r in recs if r.get("mode") == "heating"]
        regimes[regime] = {
            "level": level,
            "heating_usable": sum(1 for r in heat if usable(r)),
            "quarantined": sum(1 for r in recs if r.get("quarantine")),
            "shared_rows": sum(1 for r in recs if r.get("shared_row")),
        }
    _, rated = profile_records(data, profile, "en14511_rated")
    return {
        "models": sorted(models),
        "regimes": regimes,
        "rated_grid_cells": _grid_hits(_points(rated, "en14511_rated", "cop")),
        "rated_grid_size": len(GRID_T_OUT) * len(GRID_LWT),
    }


def diagnostics_view(data: Mapping[str, Any], profile: str | None, t_out: Any, lwt: Any) -> dict[str, Any]:
    """Shadow view for diagnostics: no alert, advice or control reads it."""
    key = profile.lower() if isinstance(profile, str) else None
    out: dict[str, Any] = {"loaded": bool(data.get("records")), "records_total": len(data.get("records", [])),
                           "profile": key, **coverage(data, key)}
    if key and key in data.get("unmapped_profiles", {}):
        out["unmapped_reason"] = data["unmapped_profiles"][key]
    t, w = _finite(t_out), _finite(lwt)
    out["at"] = {"t_out": t, "lwt": w}
    out["rated_cop"] = expected(data, key, t, w)
    out["uni_ts_11300_cop"] = expected(data, key, t, w, regime="uni_ts_11300")
    out["max_capacity_kw"] = expected(data, key, t, w, regime="max_output", field="capacity_kw")
    return out
