"""#639: what the heat pump saves against the user's own frozen baseline.

The 120-day expectation of #547 follows the house, so an improvement fades
out of it after a few months. A saving needs a reference that stays put:
the #547 models (heat-loss fit, COP per outdoor band, hot water per
weekday) are frozen once, as they stood on the freeze day:

- ``blueprint``: the day of the first blueprint write, when at least
  ``MIN_BASE_DAYS`` qualifying days come before it;
- ``own_history``: without a blueprint, the first day after ``OWN_DAYS``
  qualifying days on which the models are complete (a published fit and
  COP bands); a blueprint baseline replaces it once a blueprint writes;
- ``reset``: service ``reset_savings_baseline``, the days before today.

Every finished day after the freeze is judged at its own weather:

- ``saved_kwh``: the electricity the frozen heat pump would have used for
  the heat this day delivered (frozen COP at the day's outdoor temperature)
  plus the same for hot water (#1918: the day's hot-water heat at the frozen
  hot-water COP, so under the owner's earlier schedule; the frozen kWh of the
  weekday when no heat is known), minus what it used, plus ``less_heat_kwh``;
- ``less_heat_kwh`` (#1883): the electricity not needed because the room was
  cooler than in the baseline (a warmer room counts against it), for the
  hours a heating function was in control only. It rests on the difference
  between two needs of the same fit, not on the fit's level (prod-1: the
  linear fit was 15 % off inside its own window);
- ``heat_kwh`` against ``heat_expected_kwh``: the heat the frozen house
  needed at the day's weather and room temperature, scaled by the fit's own
  error over the baseline days (``heat_scale``); a separate figure, because
  it moves with the season (a shoulder-season baseline reads winter days
  high). ``room_kwh``: electricity for a room above (+) or below (-) the
  baseline room temperature over the whole day, whoever set it.

A day colder or warmer than the frozen COP bands (one band of margin) is
not judged: the baseline never saw that weather.

A period sums its days. No figure is shown below ``MIN_BASE_DAYS``
baseline days and ``MIN_AFTER_DAYS`` judged days; a difference inside
twice the standard error of the daily differences is "no measurable
difference". Days carry their control state (share of hours under a
function on Automatic or a blueprint): gains are a difference in the period, not a causal claim.

Pure module: no Home Assistant imports.
"""
from __future__ import annotations

import datetime as dt
import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

from . import day_expect as de

SAVINGS_VERSION = 1
BASE_DAYS = de.WINDOW_D    # the models look back 120 days from the freeze day
OWN_DAYS = 30              # own-history baseline: after the first 30 qualifying days
MIN_BASE_DAYS = 14         # qualifying days before the freeze
MIN_AFTER_DAYS = 7         # judged days before a period figure is shown
BAND_K = de.BAND_K
MIN_HDD = 0.5              # below this a degree-day ratio is noise
CONTROL_GAP_S = 6 * 3600   # a blueprint controls until 6 h after its last report
BLUEPRINT_SHARE = 0.9      # >= 90 % of the day under control: a blueprint day
MANUAL_SHARE = 0.1         # <= 10 %: a manual day
HIGH_DAYS, MEDIUM_DAYS = 28, 14
SCALE_RANGE = (0.5, 2.0)   # the fit's in-sample heat error outside this: no heat figure
SOURCES = ("blueprint", "own_history", "reset")
CONTROL_TAGS = ("blueprint", "mixed", "manual")

Models = tuple[Mapping[str, Any], Mapping[str, Any], Mapping[str, Any]]


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    f = float(v)
    return f if math.isfinite(f) else None


def _r(v: float | None, n: int = 2) -> float | None:
    return round(v, n) if v is not None else None


def _shift(day: str, days: int) -> str:
    return (dt.date.fromisoformat(day) + dt.timedelta(days=days)).isoformat()


# ---------- one day's values ----------

def day_values(day: str, modes: Mapping[str, Mapping[str, Any]], scheme: str) -> tuple[dict[str, Any] | None, str]:
    """The values a day is judged on, or ``(None, reason)``.

    ``modes``: mode -> daily_stats row (``data``, ``checks``)."""
    all_row = modes.get("all")
    if not all_row:
        return None, "no_day"
    data = all_row.get("data") or {}
    heat_row, dhw_row = modes.get("heating"), modes.get("dhw")
    if (_num(((modes.get("cooling") or {}).get("data") or {}).get("el_kwh")) or 0.0) >= de.MIN_COOLING_KWH:
        return None, "cooling"
    if not (de.valid_row(heat_row) if heat_row else de.valid_row(all_row)) or (dhw_row and not de.valid_row(dhw_row)):
        return None, "checks"
    hd = (heat_row or {}).get("data") or {}
    heat_el = _num(hd.get("el_kwh")) or 0.0
    dhw_el = _num(((dhw_row or {}).get("data") or {}).get("el_kwh")) or 0.0
    if heat_el + dhw_el <= 0:
        return None, "no_energy"
    t_out = de.t_out_of(data)
    if t_out is None:
        return None, "no_temperature"
    return {
        "day": day, "weekday": dt.date.fromisoformat(day).weekday(), "t_out": t_out,
        "t_in": _num(data.get("indoor_mean")), "sun_h": _num(data.get("sun_h")),
        "day_s": _num(data.get("day_len_s")) or 86400.0,
        "hdd": _num((data.get("degree_days") or {}).get(scheme)),
        "heat_el": heat_el, "heat_th": _num(hd.get("th_kwh")) or 0.0, "dhw_el": dhw_el,
        "dhw_th": _num(((dhw_row or {}).get("data") or {}).get("th_kwh")) or 0.0,
        "runs": _num(data.get("runs")) or 0.0, "run_h": (_num(data.get("runtime_s")) or 0.0) / 3600.0,
        "buh_min": _num(data.get("buh_min")) or 0.0, "quality": _num(data.get("quality_mean")),
    }, ""


# ---------- the baseline ----------

def ready(models: Models) -> bool:
    """The models can judge a day: a published fit and COP bands."""
    fit, cop_m, _ = models
    return bool(fit.get("published")) and _num(fit.get("ua_w_k")) is not None and bool(cop_m)


def _with_dhw_cop(dhw_m: Mapping[str, Any], values: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """The hot-water model with the COP of the baseline days (#1918)."""
    known = [v for v in values if v["dhw_el"] > 0 and v["dhw_th"] > 0]
    if not known:
        return dict(dhw_m)
    return {**dhw_m, "cop": round(sum(v["dhw_th"] for v in known) / sum(v["dhw_el"] for v in known), 3)}


def dhw_expected(dhw_m: Mapping[str, Any], v: Mapping[str, Any]) -> float:
    """The electricity the frozen heat pump would have used for the hot water of a day."""
    cop, th = _num(dhw_m.get("cop")), float(v["dhw_th"])
    if cop is None or (th <= 0 < float(v["dhw_el"])):     # no heat known: the usual kWh of the weekday
        return de.dhw_at(dhw_m, int(v["weekday"])) or 0.0
    return th / cop


def build(values: Sequence[Mapping[str, Any]], models: Models, *, source: str, freeze_day: str,
          scheme: str, now: float) -> dict[str, Any]:
    """The frozen baseline: the models of ``freeze_day`` and the habits of
    the qualifying days ``values`` before it."""
    fit, cop_m, dhw_m = models
    need = [(n, float(v["heat_th"])) for v in values
            if (n := de.need_kwh(fit, _num(v.get("t_in")), float(v["t_out"]), _num(v.get("sun_h")),
                                 float(v.get("day_s") or 86400.0))) is not None and n >= de.MIN_NEED_KWH]
    scale = sum(h for _, h in need) / sum(n for n, _ in need) if need else None
    scale = scale if scale is not None and SCALE_RANGE[0] <= scale <= SCALE_RANGE[1] else None
    hdd_days = [v for v in values if (_num(v.get("hdd")) or 0.0) >= MIN_HDD]
    hdd = sum(float(v["hdd"]) for v in hdd_days)
    run_h = sum(float(v["run_h"]) for v in values)
    qual = [float(v["quality"]) for v in values if v.get("quality") is not None]
    days = sorted(str(v["day"]) for v in values)
    return {
        "v": SAVINGS_VERSION, "source": source, "freeze_day": freeze_day, "scheme": scheme,
        "first_day": days[0] if days else None, "last_day": days[-1] if days else None,
        "days": len(values), "built_ts": round(now), "ready": ready(models),
        "fit": {k: fit.get(k) for k in ("ua_w_k", "gains_w", "solar_w", "t_in_mean", "published", "valid_days")},
        "cop": {k: dict(v) for k, v in cop_m.items()},
        "dhw": _with_dhw_cop(dhw_m, values), "heat_scale": _r(scale, 3), "heat_scale_days": len(need),
        "starts_per_h": round(sum(float(v["runs"]) for v in values) / run_h, 4) if run_h > 0 else None,
        "buh_per_hdd": round(sum(float(v["buh_min"]) for v in hdd_days) / hdd, 4) if hdd > 0 else None,
        "quality": round(sum(qual) / len(qual), 1) if qual else None,
    }


def _before(values: Sequence[Mapping[str, Any]], day: str) -> list[Mapping[str, Any]]:
    return [v for v in values if _shift(day, -BASE_DAYS) <= v["day"] < day]


def choose(stored: Mapping[str, Any] | None, values: Sequence[Mapping[str, Any]],
           models_at: Callable[[str], Models], *, first_write_day: str | None, scheme: str,
           now: float) -> dict[str, Any] | None:
    """The baseline to use. A stored baseline stays frozen, except an
    own-history one, which a blueprint baseline replaces once a blueprint
    writes with enough days before it. ``values``: qualifying days, oldest
    first; ``models_at(day)``: the #547 models from the days before ``day``."""
    ok = bool(stored) and (stored or {}).get("v") == SAVINGS_VERSION and (stored or {}).get("source") in SOURCES
    if ok and stored and "cop" not in (dhw := stored.get("dhw") or {}):   # frozen before #1918: from its own days, the rest stays
        own = [v for v in values if str(stored.get("first_day")) <= v["day"] <= str(stored.get("last_day"))]
        stored = {**stored, "dhw": _with_dhw_cop(dhw, own)}
    if ok and ((stored or {}).get("source") != "own_history" or first_write_day is None):
        return dict(stored or {})
    if first_write_day is not None:
        before = _before(values, first_write_day)
        models = models_at(first_write_day)
        if len(before) >= MIN_BASE_DAYS and ready(models):
            return build(before, models, source="blueprint", freeze_day=first_write_day, scheme=scheme, now=now)
    if ok:
        return dict(stored or {})
    for i in range(OWN_DAYS - 1, len(values)):
        day = _shift(str(values[i]["day"]), 1)
        models = models_at(day)
        if ready(models):
            out = build(_before(values, day), models, source="own_history", freeze_day=day, scheme=scheme, now=now)
            if first_write_day is not None and first_write_day < day:
                out["controlled_before"] = True   # no days without a blueprint to compare with
            return out
    return None


def reset(values: Sequence[Mapping[str, Any]], models: Models, *, today: str, scheme: str,
          now: float) -> dict[str, Any]:
    """Start measuring from today, against the days before it."""
    return build(_before(values, today), models, source="reset", freeze_day=today, scheme=scheme, now=now)


# ---------- control state ----------

def spans_of(controllers: Mapping[str, Mapping[str, Any]], now: float) -> list[tuple[float, float]]:
    """Control spans from the tracker's controllers: first write to last report + gap."""
    out = []
    for c in controllers.values():
        a, b = _num(c.get("first_write_ts")), _num(c.get("last_ts"))
        if a is not None:
            out.append((a, min(now, max(a, b or a) + CONTROL_GAP_S)))
    return out


def first_write_day(controllers: Mapping[str, Mapping[str, Any]], tz: dt.tzinfo | None = None) -> str | None:
    ts = [t for c in controllers.values() if (t := _num(c.get("first_write_ts"))) is not None]
    return dt.datetime.fromtimestamp(min(ts), tz).date().isoformat() if ts else None


def control_share(day: str, spans: Iterable[tuple[float, float]], tz: dt.tzinfo | None = None) -> float:
    """The share of the local day ``day`` covered by the control ``spans``."""
    d = dt.date.fromisoformat(day)
    start = dt.datetime.combine(d, dt.time(), tzinfo=tz).timestamp()
    end = dt.datetime.combine(d + dt.timedelta(days=1), dt.time(), tzinfo=tz).timestamp()
    total, cur = 0.0, start
    for a, b in sorted((max(a, start), min(b, end)) for a, b in spans if b > start and a < end):
        a = max(a, cur)
        if b > a:
            total += b - a
            cur = b
    return round(total / (end - start), 3)


def control_tag(share: float) -> str:
    if share >= BLUEPRINT_SHARE:
        return "blueprint"
    return "manual" if share <= MANUAL_SHARE else "mixed"


# ---------- a day against the baseline ----------

def in_range(cop_m: Mapping[str, Any], t_out: float) -> bool:
    """``t_out`` lies within the frozen COP bands, one band of margin."""
    edges = [float(k) for k in cop_m]
    return bool(edges) and min(edges) - BAND_K <= t_out < max(edges) + 2 * BAND_K


def judge(v: Mapping[str, Any], base: Mapping[str, Any], share: float, heat_share: float = 0.0,
          less_loss: float = 0.0) -> dict[str, Any]:
    """The ``savings`` block of one qualifying day. ``heat_share``: the part of
    the day a function that controls the heating was active. ``less_loss``: heat that the tank
    did not lose because DCM chose its temperature (#1964)."""
    out: dict[str, Any] = {"v": SAVINGS_VERSION, "freeze_day": base.get("freeze_day"),
                           "control_share": share, "control": control_tag(share)}
    fit, cop_m = base.get("fit") or {}, base.get("cop") or {}
    t_out = float(v["t_out"])
    if not base.get("ready"):
        return {**out, "reason": "no_model"}
    if int(base.get("days") or 0) < MIN_BASE_DAYS:
        return {**out, "reason": "base_collecting"}
    if not in_range(cop_m, t_out):
        return {**out, "reason": "out_of_range"}
    cop_x = de.cop_at(cop_m, t_out) or 0.0    # in range: the bands are not empty
    heat_el, heat_th = float(v["heat_el"]), float(v["heat_th"])
    if cop_x <= 0 or (heat_el > 0 and heat_th <= 0):   # no heat measured: nothing to judge
        return {**out, "reason": "no_model"}
    dhw_x = dhw_expected(base.get("dhw") or {}, v)
    if cop_w := _num((base.get("dhw") or {}).get("cop")):
        dhw_x += less_loss / cop_w
    actual = heat_el + float(v["dhw_el"])
    day_s, sun, scale = float(v.get("day_s") or 86400.0), _num(v.get("sun_h")), _num(base.get("heat_scale"))
    need = de.need_kwh(fit, _num(v.get("t_in")), t_out, sun, day_s)
    need_base_room = de.need_kwh(fit, None, t_out, sun, day_s)
    heat_x = need * scale if need is not None and scale is not None else None
    room = ((need - need_base_room) * scale / cop_x
            if need is not None and need_base_room is not None and scale is not None else None)
    less_heat = -room * heat_share if room is not None else 0.0
    expected = heat_th / cop_x + dhw_x + less_heat
    hdd = _num(v.get("hdd"))
    sph, bph, q0 = _num(base.get("starts_per_h")), _num(base.get("buh_per_hdd")), _num(base.get("quality"))
    return {**out, "reason": None,
            "el_expected_kwh": round(expected, 3), "el_kwh": round(actual, 3),
            "saved_kwh": round(expected - actual, 3),
            "saved_pct": round(100.0 * (expected - actual) / expected, 1) if expected >= de.MIN_NEED_KWH else None,
            "less_heat_kwh": round(less_heat, 3), "dhw_saved_kwh": round(dhw_x - float(v["dhw_el"]), 3),
            "heat_th_kwh": round(heat_th, 3), "heat_el_kwh": round(heat_el, 3),
            "heat_expected_kwh": _r(heat_x, 3), "room_kwh": _r(room, 3),
            "cop": round(heat_th / heat_el, 2) if heat_el > 0 and heat_th > 0 else None,
            "cop_base": round(cop_x, 2),
            "starts_avoided": _r(sph * float(v["run_h"]) - float(v["runs"]), 1) if sph is not None else None,
            "buh_avoided_min": _r(bph * hdd - float(v["buh_min"]), 1) if bph is not None and hdd is not None else None,
            "quality_delta": _r(float(v["quality"]) - q0, 1) if v.get("quality") is not None and q0 is not None else None}


# ---------- a period ----------

def _confidence(pcts: list[float], total_pct: float | None) -> tuple[str, str]:
    n = len(pcts)
    if n < MIN_AFTER_DAYS or total_pct is None:
        return "collecting", "low"
    mean = sum(pcts) / n
    se = math.sqrt(sum((p - mean) ** 2 for p in pcts) / (n - 1)) / math.sqrt(n)
    if abs(total_pct) < 2 * se:
        return "no_difference", "low"
    if n >= HIGH_DAYS and abs(total_pct) >= 3 * se:
        return "measured", "high"
    return "measured", "medium" if n >= MEDIUM_DAYS else "low"


def aggregate(blocks: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """A period from the ``savings`` blocks of its days. ``shown``: the
    figure may be shown (measured, confidence medium or high)."""
    judged = [b for b in blocks if b.get("reason") is None]
    x = sum(float(b["el_expected_kwh"]) for b in judged)
    a = sum(float(b["el_kwh"]) for b in judged)
    cop_days = [b for b in judged if b.get("cop")]
    th = sum(float(b["heat_th_kwh"]) for b in cop_days)
    el = sum(float(b["heat_el_kwh"]) for b in cop_days)
    el_base = sum(float(b["heat_th_kwh"]) / float(b["cop_base"]) for b in cop_days)
    pct = round(100.0 * (x - a) / x, 1) if judged and x >= de.MIN_NEED_KWH else None
    heat_days = [b for b in judged if b.get("heat_expected_kwh") is not None]
    hx = sum(float(b["heat_expected_kwh"]) for b in heat_days)
    ha = sum(float(b["heat_th_kwh"]) for b in heat_days)
    status, conf = _confidence([float(b["saved_pct"]) for b in judged if b.get("saved_pct") is not None], pct)

    def tot(key: str) -> float | None:
        vals = [float(b[key]) for b in judged if b.get(key) is not None]
        return round(sum(vals), 1) if vals else None
    return {
        "days": len(judged), "skipped": len(blocks) - len(judged),
        "status": status, "confidence": conf, "shown": status == "measured" and conf != "low",
        "el_expected_kwh": _r(x, 1) if judged else None, "el_kwh": _r(a, 1) if judged else None,
        "saved_kwh": _r(x - a, 1) if judged else None, "saved_pct": pct,
        "heat_expected_kwh": _r(hx, 1) if heat_days else None, "heat_kwh": _r(ha, 1) if heat_days else None,
        "heat_delta_pct": round(100.0 * (ha - hx) / hx, 1) if heat_days and hx >= de.MIN_NEED_KWH else None,
        "room_kwh": tot("room_kwh"), "less_heat_kwh": tot("less_heat_kwh"),
        "cop": _r(th / el, 2) if el > 0 else None, "cop_base": _r(th / el_base, 2) if el_base > 0 else None,
        "cop_gain": _r(th / el - th / el_base, 2) if el > 0 and el_base > 0 else None,
        "starts_avoided": tot("starts_avoided"), "buh_avoided_min": tot("buh_avoided_min"),
        "control_days": {t: sum(1 for b in judged if b.get("control") == t) for t in CONTROL_TAGS},
    }
