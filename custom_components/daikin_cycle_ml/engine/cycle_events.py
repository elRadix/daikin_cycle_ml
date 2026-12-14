"""Short run / short pause of the last closed cycle, one rule for the
binary sensors and the alerts.

A cycle record is written when the run closes. Its ``off_s`` is the pause
*before* the run, so the pause happened at ``start_ts``, not at
``end_ts``. prod-1 (2026-12-06): a 4.5 min pause at 05:24 was followed by
a 21 h run; when that run closed at 03:02 the next night the old rule
(record closed less than 1 h ago) alerted the pause, with the time since
the close as its length ("1 min"), and again 35 min later ("35 min, less
than 5 min").

Pure module: no Home Assistant imports.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

RECENT_S = 3600.0   # a run or pause older than this is not a live event


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v)


def _flag(v: Any) -> bool:
    """is_transient / is_dhw_tail as stored: bool, 0/1 or "0"/"1"."""
    try:
        return int(float(v or 0)) == 1
    except (TypeError, ValueError):
        return False


def is_run_segment(record: Mapping[str, Any]) -> bool:
    """A continuation or forced split/cap does not measure a full run."""
    return (
        _flag(record.get("is_run_segment"))
        or _flag(record.get("continued"))
        or record.get("ended_by") in ("split", "cap")
    )


def _short(rec: Mapping[str, Any] | None, short_run_s: float) -> bool:
    if not isinstance(rec, Mapping) or _flag(rec.get("is_transient")) or is_run_segment(rec):
        return False
    dur = _num(rec.get("duration_s"))
    return dur is not None and dur < short_run_s


def short_off_pause(
    cycles: Sequence[Mapping[str, Any]],
    *,
    now: float,
    mode_now: Any = None,
    short_off_s: float,
    short_run_s: float,
    dhw_tail: bool = False,
) -> dict[str, Any] | None:
    """The short pause before the last closed run, or None.

    ``{"off_s", "key"}``: the measured pause and a key that names it (the
    start of the run after it), so one pause is alerted once.

    Not a short pause: a transient or DHW record, DHW now or a DHW tail,
    a run that continues a split (it had no pause), a pause longer than
    the threshold, a pause more than an hour ago, or a pause between two
    runs that were both long (normal restart hysteresis). A transient
    pump pulse before the pause is not a short run.
    """
    if not cycles:
        return None
    last = cycles[-1]
    if not isinstance(last, Mapping):
        return None
    if _flag(last.get("is_transient")) or last.get("continued") is True or dhw_tail:
        return None
    if str(last.get("mode", "")).strip().lower() == "dhw":
        return None
    if str(mode_now or "").strip().lower() == "dhw":
        return None
    off = _num(last.get("off_s"))
    start = _num(last.get("start_ts"))
    if off is None or off >= short_off_s:
        return None
    # the pause ended when this run started
    if start is not None and now - start > RECENT_S:
        return None
    if len(cycles) >= 2:
        prev = cycles[-2] if isinstance(cycles[-2], Mapping) else None
        if not (_short(last, short_run_s) or _short(prev, short_run_s)):
            return None
    return {"off_s": off, "key": start}


# #605: rows read back from the database after a restart have no
# ``continued`` key (no column): a segment is recognised by its gap to the
# record before it. A heating <-> DHW split starts the next segment at the
# same timestamp; the run after the 48 h cap starts on the next tick.
SPLIT_GAP_S = 5.0
CAP_GAP_S = 120.0


def continues(rec: Mapping[str, Any], prev: Mapping[str, Any] | None, *, cap_s: float) -> bool:
    """True when ``rec`` continues the run of ``prev`` (no compressor start)."""
    if "continued" in rec:
        return rec.get("continued") is True
    if not isinstance(prev, Mapping):
        return False
    start, end = _num(rec.get("start_ts")), _num(prev.get("end_ts"))
    if start is None or end is None:
        return False
    gap = start - end
    if 0.0 <= gap <= SPLIT_GAP_S:
        return True
    dur = _num(prev.get("duration_s"))
    return 0.0 <= gap <= CAP_GAP_S and dur is not None and dur >= cap_s - CAP_GAP_S


def short_run_key(last: Mapping[str, Any] | None) -> float | None:
    """The run a short-run alert is about (its start), for once-per-run."""
    return _num((last or {}).get("start_ts")) if isinstance(last, Mapping) else None


def pause_for(store: Any, options: Mapping[str, Any] | None, *, now: float, mode_now: Any = None,
              short_off_min: float | None = None, dhw_tail: bool = False) -> dict[str, Any] | None:
    """``short_off_pause`` on a cycle store and the entry options.

    ``short_off_min`` is the threshold in use (learned or configured);
    without it the configured one."""
    opts = options or {}
    try:
        cycles = list(store.cycles())[-2:]
    except (AttributeError, TypeError):
        return None
    if short_off_min is None:
        short_off_min = float(opts.get("short_off_threshold_min", 5))
    return short_off_pause(
        cycles, now=now, mode_now=mode_now,
        short_off_s=float(short_off_min) * 60.0,
        short_run_s=float(opts.get("short_run_threshold_min", 20)) * 60.0,
        dhw_tail=dhw_tail,
    )
