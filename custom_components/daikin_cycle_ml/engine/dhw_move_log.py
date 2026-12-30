"""#1921: per hot-water run what its best start would give against the usual one.

``dhw_best_time.plan`` compares every start of a day before the run. Its last
word before the run starts is kept here for ``KEEP_D`` days: a run DCM moved
has gained that difference, a run that stayed at its usual time missed it.
Estimates from the forecast of that day, never a measured saving.
Pure: no Home Assistant import.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

KEY = "dhw_move_log"
KEEP_D = 30
FIELDS = ("kwh", "solar_kwh")
Log = dict[str, dict[str, Any]]


def update(log: Mapping[str, Mapping[str, Any]], compare: Mapping[str, Any] | None,
           moved: tuple[float, float] | None, now: float) -> Log:
    """The log with the latest comparison; ``moved`` is (start now, usual start) of a run DCM moved."""
    out: Log = {k: dict(v) for k, v in log.items() if v["usual_ts"] > now - KEEP_D * 86400}
    mine = str(round(moved[1])) if moved is not None else None
    if compare:
        key = str(round(compare["usual_ts"]))
        # The plan went on to a later run: nothing to gain any more on the ones before it.
        # A confirmed move is an attribution receipt, not a pending forecast.
        out = {k: v for k, v in out.items()
               if v["moved"] or not now < v["usual_ts"] < compare["usual_ts"] or k == mine}
        seen = out.get(key)
        starts = {r["ts"]: r for r in compare["starts"]}
        usual = starts.get(compare["usual_ts"])
        best = starts.get(moved[0] if moved is not None and key == mine else compare["best_ts"])
        # Once the best start has passed, the comparison only has the later ones left.
        # A backward clock adjustment must not unconfirm a saved move.
        if usual and best and (seen is None or (not seen["moved"] and now < seen["best_ts"])):
            out[key] = {"usual_ts": compare["usual_ts"], "best_ts": best["ts"], "moved": False,
                        "kwh": round(usual["kwh"] - best["kwh"], 3),
                        "solar_kwh": round(best["solar_kwh"] - usual["solar_kwh"], 3)}
    if mine in out:
        out[mine]["moved"] = True
    return out


def summary(log: Mapping[str, Mapping[str, Any]], now: float) -> dict[str, Any]:
    """The runs that are over, moved (``gained``) and not (``missed``) apart."""
    done = [r for r in log.values() if max(r["usual_ts"], r["best_ts"]) <= now]

    def total(moved: bool) -> dict[str, Any]:
        rows = [r for r in done if r["moved"] is moved]
        return {"runs": len(rows), **{k: round(sum(r[k] for r in rows), 1) for k in FIELDS}}
    return {"window_days": KEEP_D, "gained": total(True), "missed": total(False)}
