"""#659: how fast the house answers a comfort-trim step, and what follows.

Pure: no Home Assistant import. From the steps the comfort trim reported
(``report_action``) and the room samples of the control tracker (every
30 min) it measures the lag between a step and the room's response. The
control sensor publishes per trim automation:

- ``lag_h``: the measured response time (dead time plus time constant of
  a first-order fit), used by the blueprint as its cooldown; the cooldown
  input stays as a floor;
- ``reverse_ok``: a step against the last one is allowed only once the
  last one has had the lag to work and the room still moves its way;
- ``damping_k``: after 2 reversals in 48 h the offset range shrinks by
  1 K (2 K after 4), until a day without a reversal;
- ``hold_until``: no step until the lag has passed after hot water or a
  defrost ended (the dip they cause is not a curve error).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from statistics import median
from typing import Any

MAX_LAG_H = 8.0
MIN_LAG_H = 0.5
MIN_MEASURED = 2           # steps
MIN_PAIRS = 12             # room slopes (6 h of samples)
MIN_R2 = 0.3
LOOKBACK_S = 14 * 86400.0
DEFAULT_LAG_H = 3.0        # until two steps are measured
TREND_WINDOW_S = 5400.0    # room trend over the last 1.5 h
FLAT_KPH = 0.05            # slower than this the room has stopped moving
DAY_S = 86400.0


def _num(v: Any) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x == x else None


def steps(actions: Sequence[Mapping[str, Any]]) -> list[tuple[float, int]]:
    """(ts, +1 / -1) of every step that changed the offset."""
    out: list[tuple[float, int]] = []
    for a in actions:
        o, n = _num(a.get("old")), _num(a.get("new"))
        if a.get("kind") == "step" and o is not None and n is not None and o != n:
            out.append((float(a["ts"]), 1 if n > o else -1))
    return out


def _series(rooms: Sequence[Sequence[Any]]) -> list[tuple[float, float]]:
    out = []
    for row in rooms:
        r = _num(row[1]) if len(row) > 1 else None
        if r is not None:
            out.append((float(row[0]), r))
    return out


def _offset_at(acts: Sequence[tuple[float, float, float]], t: float) -> float:
    """The offset at ``t`` from the (ts, old, new) writes (before the first: its old)."""
    val = acts[0][1]
    for ts, _old, new in acts:
        if ts > t:
            break
        val = new
    return val


def _solve3(m: list[list[float]], v: list[float]) -> list[float] | None:
    """Cramer's rule for a 3 x 3 system (None when singular)."""
    def det(a: list[list[float]]) -> float:
        return (a[0][0] * (a[1][1] * a[2][2] - a[1][2] * a[2][1])
                - a[0][1] * (a[1][0] * a[2][2] - a[1][2] * a[2][0])
                + a[0][2] * (a[1][0] * a[2][1] - a[1][1] * a[2][0]))
    d = det(m)
    if abs(d) < 1e-9:
        return None
    out = []
    for col in range(3):
        mc = [[v[r] if c == col else m[r][c] for c in range(3)] for r in range(3)]
        out.append(det(mc) / d)
    return out


def _fit(rows: Sequence[tuple[float, float, float]]) -> tuple[float, float, float] | None:
    """slope = a + b * offset + c * room by least squares: (b, c, R²)."""
    xtx = [[0.0] * 3 for _ in range(3)]
    xty = [0.0] * 3
    for slope, off, room in rows:
        x = (1.0, off, room)
        for r in range(3):
            xty[r] += x[r] * slope
            for c in range(3):
                xtx[r][c] += x[r] * x[c]
    coef = _solve3(xtx, xty)
    if coef is None:
        return None
    mean = sum(r[0] for r in rows) / len(rows)
    tot = sum((r[0] - mean) ** 2 for r in rows)
    res = sum((r[0] - coef[0] - coef[1] * r[1] - coef[2] * r[2]) ** 2 for r in rows)
    return coef[1], coef[2], (1.0 - res / tot) if tot > 0 else 0.0


def lag_h(actions: Sequence[Mapping[str, Any]], rooms: Sequence[Sequence[Any]],
          now: float) -> tuple[float | None, int]:
    """(lag in h, steps seen). The room's slope is fitted on the offset
    ``D`` hours earlier and the room itself (a first-order house with a dead
    time); the lag is the ``D`` that fits best. A later step's arrival does
    not fool it the way "the room moved" would."""
    acts = [(float(a["ts"]), float(a["old"]), float(a["new"])) for a in actions
            if a.get("kind") == "step" and now - float(a["ts"]) <= LOOKBACK_S
            and _num(a.get("old")) is not None and _num(a.get("new")) is not None]
    n = sum(1 for _ts, o, nw in acts if o != nw)
    series = [(t, r) for t, r in _series(rooms) if now - t <= LOOKBACK_S]
    pairs = [((t0 + t1) / 2, (r1 - r0) / ((t1 - t0) / 3600.0), (r0 + r1) / 2)
             for (t0, r0), (t1, r1) in zip(series, series[1:]) if 0 < t1 - t0 <= 3600.0]
    if n < MIN_MEASURED or len(pairs) < MIN_PAIRS:
        return None, n
    best: tuple[float, float, float] | None = None
    d = 0.0
    while d <= MAX_LAG_H:
        rows = [(slope, _offset_at(acts, t - d * 3600.0), room) for t, slope, room in pairs]
        fit = _fit(rows)
        if fit is not None and fit[0] > 0 and fit[1] < 0 and (best is None or fit[2] > best[2] + 1e-9):
            best = (d, -1.0 / fit[1], fit[2])
        d += 0.5
    if best is None or best[2] < MIN_R2:
        return None, n
    # the dead time plus the time constant: about two thirds of the step has shown
    lag = min(max(best[0] + best[1], MIN_LAG_H), MAX_LAG_H)
    return round(lag * 2) / 2, n


def trend_kph(rooms: Sequence[Sequence[Any]], now: float) -> float | None:
    """Room change per hour over the last TREND_WINDOW_S."""
    win = [(t, r) for t, r in _series(rooms) if now - TREND_WINDOW_S <= t <= now]
    if len(win) < 2 or win[-1][0] - win[0][0] < 1800.0:
        return None
    return round((win[-1][1] - win[0][1]) / ((win[-1][0] - win[0][0]) / 3600.0), 3)


def damping_k(actions: Sequence[Mapping[str, Any]], now: float) -> int:
    """1 K less range after 2 reversals in 48 h, 2 K after 4; 0 after a day
    without a reversal."""
    st = [s for s in steps(actions) if now - s[0] <= 2 * DAY_S]
    flips = [st[i][0] for i in range(1, len(st)) if st[i][1] != st[i - 1][1]]
    if not flips or now - flips[-1] > DAY_S:
        return 0
    return min(2, len(flips) // 2)


def note_pause(state: dict[str, Any], now: float, active: bool) -> bool:
    """Track hot water / defrost: returns True when it started or ended."""
    p: dict[str, Any] = state.setdefault("trim_pause", {})
    if active and p.get("since") is None:
        p["since"] = now
        return True
    if not active and p.get("since") is not None:
        p["since"] = None
        p["end"] = now
        return True
    return False


def normalize(data: Any) -> dict[str, Any]:
    if not isinstance(data, Mapping):
        return {}
    return {k: float(v) if _num(v) is not None else None for k, v in data.items() if k in ("since", "end")}


def response(ctrl: Mapping[str, Any], rooms: Sequence[Sequence[Any]], now: float,
             pause: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """What the comfort trim reads from the control sensor (see module doc)."""
    acts = list(ctrl.get("actions") or [])
    lag, measured = lag_h(acts, rooms, now)
    use = lag if lag is not None else DEFAULT_LAG_H
    st = steps(acts)
    trend = trend_kph(rooms, now)
    if not st:
        reverse_ok = True
    else:
        ts, sign = st[-1]
        # still moving the last step's way (or stopped): its effect has shown
        reverse_ok = now - ts >= use * 3600.0 and (trend is None or trend * sign > -FLAT_KPH)
    p = pause or {}
    if p.get("since") is not None:
        hold_until: float | None = now + use * 3600.0
    elif p.get("end") is not None and now < float(p["end"]) + use * 3600.0:
        hold_until = float(p["end"]) + use * 3600.0
    else:
        hold_until = None
    return {"lag_h": lag, "measured": measured, "cooldown_h": use, "trend_kph": trend,
            "reverse_ok": reverse_ok, "last_sign": st[-1][1] if st else 0,
            "damping_k": damping_k(acts, now), "hold_until": hold_until}
