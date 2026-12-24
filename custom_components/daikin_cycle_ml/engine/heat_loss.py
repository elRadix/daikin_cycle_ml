"""#495 PR 4: the house's heat loss (UA) from its day rows.

Each valid day gives one point: the mean space-heat power (signed flow x dT
over the day) against the mean indoor - outdoor difference and the sun.
A weighted least-squares fit of

    P [W] = UA * (Tin - Tout) - G - S * sun

gives the heat-loss coefficient UA (W/K), the internal gains G (W) and the
solar gain S (W at the sun's full height all day). Recent days weigh more
(60-day half-life), so the value follows insulation work. The sun term is
only fitted when the sun varies enough between the days.

A day is valid when the space heat was measured for most of it, the room
held steady (else the floor stored or released heat), defrost took little
of it and the house actually needed heat. The result is published once the
gate passes: enough days, enough outdoor spread and a fit that explains the
data. Pure module: no Home Assistant imports.
"""
from __future__ import annotations

import datetime as dt
import math
from collections.abc import Iterable, Mapping
from typing import Any

MIN_HEAT_COVERAGE = 0.9      # share of the day with a space-heat measurement
MIN_TEMP_COVERAGE = 0.75     # at least 18 hours on an ordinary day
MAX_ROOM_DRIFT_K = 0.5
# #570: with the floor's heat capacity known, a day whose room drifted is
# corrected for the heat the floor stored or gave back (capacity x drift)
# instead of rejected, up to this drift (more is a sensor jump or a window)
MAX_ROOM_DRIFT_STORED_K = 2.0
MAX_DEFROST_SHARE = 0.10
# a rebuilt day whose sample gaps are unknown: more defrost than this share of
# the sampled time could be in its heat, so the day is left out (#1566)
MAX_UNPROVEN_DEFROST = 0.02
MIN_DT_K = 3.0               # indoor - outdoor: below it gains dominate
MIN_DAYS = 14
MIN_SPREAD_K = 6.0
MIN_R2 = 0.4
HALF_LIFE_D = 60.0
MIN_SUN_SPREAD = 0.02        # spread of the daily sun fraction before S is fitted
MIN_SUN_DAYS = 7             # #570: days with a measured sun before S is fitted
CLASS_MAX_REL_SIGMA = 0.15
# #582: days that scatter around the line (a floor that stores heat, a fixed
# flow temperature that overheats mild days) keep R² low while UA itself is
# well known: the fit is published when its uncertainty is this small
SCATTER_MAX_REL_SIGMA = 0.05
DEFAULT_DESIGN_C = -7.0
DEFAULT_REF_INDOOR_C = 20.0

# W/m² at the design temperature -> class (#368 profiles)
CLASSES = ((15.0, "passive"), (30.0, "very_good"), (50.0, "good"), (80.0, "moderate"))


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def day_point(day: Mapping[str, Any], cap_kwh_k: float | None = None) -> tuple[dict[str, float] | None, str | None]:
    """One regression point from a day row, or (None, reason).

    ``cap_kwh_k``: heat the house stores per K of room temperature (#570);
    the day's heat is corrected by ``cap_kwh_k x indoor_drift``."""
    # the home profile's outdoor sensor (building mean) wins over the unit's R1T
    day_s = _num(day.get("day_len_s")) or 86400.0
    min_temp_s = MIN_TEMP_COVERAGE * day_s
    t_in = _num(day.get("indoor_mean"))
    indoor_s = _num(day.get("indoor_s"))
    if indoor_s is not None and indoor_s < min_temp_s:
        t_in = None
    t_out = _num(day.get("outdoor_building_mean"))
    building_s = _num(day.get("outdoor_building_s"))
    if t_out is None or building_s is None or building_s < min_temp_s:
        t_out = _num(day.get("outdoor_mean"))
        reference_s = _num(day.get("outdoor_reference_s"))
        if day.get("outdoor_source") == "running_hours":
            # Running-hour temperature represents a whole day only when the
            # unit ran for most of that local day. Explicit measured coverage
            # below still takes precedence over this runtime proxy.
            runtime_s = _num(day.get("runtime_s"))
            if runtime_s is None or runtime_s < min_temp_s:
                t_out = None
        if reference_s is not None and reference_s < min_temp_s:
            t_out = None
    heat, heat_s = _num(day.get("heat_sh_signed_kwh")), _num(day.get("heat_sh_s")) or 0.0
    if "heat_off_s" not in day:
        # rows written before heat_off_s existed left hot-water time out of heat_sh_s: it is
        # zero space heat, so the day's DHW runtime counts in the coverage
        heat_s += _num(day.get("dhw_runtime_s")) or 0.0
    run_s = _num(day.get("heat_runtime_s")) or 0.0
    if day.get("building_reconstructed") and run_s > 0:
        # a day rebuilt from cop_samples: samples exist only while the
        # compressor heats, so the time it stood still is zero heat. The day
        # is complete when every heating run was measured (heat_sh_s holds
        # the sampled seconds, compared with the day's heating runtime)
        sampled = _num(day.get("heat_sh_s")) or 0.0
        heat_s = max(heat_s, min(1.0, sampled / run_s) * day_s)
        if heat is not None and sampled > 0:
            # #1566: no sample is taken during a defrost, so the heating power
            # before it was carried over it. The house got no heat then. Only
            # heat credited inside a gap between samples can be that
            defrost_s = (_num(day.get("defrost_min")) or 0.0) * 60.0
            gap_s, gap_kwh = _num(day.get("heat_gap_s")), _num(day.get("heat_gap_kwh"))
            if gap_s is None or gap_kwh is None:
                if defrost_s > MAX_UNPROVEN_DEFROST * sampled:
                    return None, "defrost"
            elif gap_s > 0 and gap_kwh > 0:
                # an estimate: the day's defrost total does not say which gap
                # it was in. Heat below zero in a gap was no credit to take off
                heat -= gap_kwh * min(1.0, defrost_s / gap_s)
    if t_in is None or t_out is None:
        return None, "no_temperature"
    if heat is None and (_num(day.get("heat_off_s")) or 0.0) >= MIN_HEAT_COVERAGE * day_s:
        return None, "no_heat"  # #1513: fully measured, the heating was off all day
    if heat is None or heat_s < MIN_HEAT_COVERAGE * day_s:
        return None, "low_coverage"
    if heat <= 0:
        # #1513: without heat only the room's cooling down is left, which says
        # what the house stores and not what it loses
        return None, "no_heat"
    drift = _num(day.get("indoor_drift"))
    cap = cap_kwh_k if cap_kwh_k is not None and cap_kwh_k > 0 else None
    if drift is not None and abs(drift) > (MAX_ROOM_DRIFT_STORED_K if cap else MAX_ROOM_DRIFT_K):
        return None, "room_drift"
    stored = cap * drift if cap and drift is not None and heat is not None else 0.0
    if stored:
        # a warmer room at the end of the day: that heat went into the floor, not out
        heat = (heat or 0.0) - stored
    if (_num(day.get("defrost_min")) or 0.0) * 60.0 > MAX_DEFROST_SHARE * day_s:
        return None, "defrost"
    if t_in - t_out < MIN_DT_K or heat <= 0:
        return None, "no_heating_need"
    sun = _num(day.get("sun_h"))
    # Old accumulators counted only positive elevations; zero cannot
    # distinguish a missing sensor on those rows. New rows carry coverage.
    sun_observed_s = _num(day.get("sun_observed_s"))
    if sun_observed_s is not None and sun_observed_s < min_temp_s:
        sun = None
    elif sun_observed_s is None and _num(day.get("sun_s")) == 0:
        sun = None
    return {
        "p_w": heat * 1000.0 * 3600.0 / day_s,
        "dt_k": t_in - t_out,
        "sun": (sun or 0.0) * 3600.0 / day_s,
        "sun_known": sun is not None,
        "t_in": t_in, "t_out": t_out, "cov": min(1.0, heat_s / day_s),
        "stored_kwh": round(stored, 3),
    }, None


def _solve(a: list[list[float]], b: list[float]) -> list[float] | None:
    """Gauss-Jordan for a small square system; None when singular."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for c in range(n):
        piv = max(range(c, n), key=lambda r: abs(m[r][c]))
        if abs(m[piv][c]) < 1e-12:
            return None
        m[c], m[piv] = m[piv], m[c]
        for r in range(n):
            if r != c:
                f = m[r][c] / m[c][c]
                m[r] = [x - f * y for x, y in zip(m[r], m[c], strict=True)]
    return [m[i][n] / m[i][i] for i in range(n)]


def _inverse_diag(a: list[list[float]]) -> list[float] | None:
    n = len(a)
    out = []
    for i in range(n):
        e = [1.0 if j == i else 0.0 for j in range(n)]
        col = _solve(a, e)
        if col is None:  # pragma: no cover - the fit itself was solvable
            return None
        out.append(col[i])
    return out


def fit(days: Iterable[tuple[int, Mapping[str, Any]]], cap_kwh_k: float | None = None) -> dict[str, Any]:
    """``days``: (age in days, day row). Returns the fit and the gate.
    ``cap_kwh_k``: see :func:`day_point`."""
    pts: list[tuple[float, dict[str, float]]] = []
    rejected: dict[str, int] = {}
    reconstructed = 0
    measured = False
    live = False
    days_of: list[Any] = []
    for age, row in days:
        measured = measured or (_num(row.get("heat_sh_s")) or 0.0) > 0
        # a day rebuilt from history gets its heat from the COP samples, which
        # need a valid COP: no heat there does not mean no flow (Tweakers report)
        live = live or not row.get("building_reconstructed")
        p, why = day_point(row, cap_kwh_k)
        if p is None:
            rejected[why or "?"] = rejected.get(why or "?", 0) + 1
            continue
        reconstructed += 1 if row.get("building_reconstructed") else 0
        days_of.append((row.get("day"), bool(row.get("building_reconstructed"))))
        pts.append((0.5 ** (max(0, age) / HALF_LIFE_D), p))
    out: dict[str, Any] = {"valid_days": len(pts), "rejected": rejected,
                           "reconstructed_days": reconstructed, "published": False,
                           # one point per valid day for the Building card (newest first)
                           "points": [{"day": d, "dt_k": round(p["dt_k"], 2), "p_w": round(p["p_w"]),
                                       "t_out": round(p["t_out"], 1), "sun": round(p["sun"], 3),
                                       "cov": round(p["cov"], 2), "rec": rec}
                                      for (d, rec), (_, p) in sorted(zip(days_of, pts, strict=True),
                                                                     key=lambda x: str(x[0][0]), reverse=True)]}
    if len(pts) < 3:
        # no live day with any flow x dT at all: no flow meter or flow attribute
        out["reason"] = "no_flow_measurement" if rejected and live and not measured else "too_few_days"
        return out
    # #570: the sun term is fitted on measured sun only. Days rebuilt from
    # history have none: read as 0 against about 0.065 on live days, the sun
    # coefficient bridged the level between the two groups (11.8 kW on one
    # install, -4.3 kW and a poor fit on another). Those days take the mean
    # of the measured ones, so they carry no information about S.
    known = [p["sun"] for _, p in pts if p["sun_known"]]
    use_sun = len(known) >= MIN_SUN_DAYS and max(known) - min(known) >= MIN_SUN_SPREAD
    sun_fill = sum(known) / len(known) if known else 0.0
    ys = [p["p_w"] for _, p in pts]
    raw_w = [w for w, _ in pts]
    ws = [w * len(raw_w) / sum(raw_w) for w in raw_w]  # mean weight 1

    def solve(with_sun: bool, with_gains: bool = True) -> tuple[list[list[float]], list[list[float]], list[float] | None]:
        rows = [[p["dt_k"]] + ([-1.0] if with_gains else [])
                + ([-(p["sun"] if p["sun_known"] else sun_fill)] if with_sun else [])
                for _, p in pts]
        k = len(rows[0])
        xtx = [[sum(w * r[i] * r[j] for w, r in zip(ws, rows, strict=True)) for j in range(k)] for i in range(k)]
        xty = [sum(w * r[i] * y for w, r, y in zip(ws, rows, ys, strict=True)) for i in range(k)]
        return rows, xtx, _solve(xtx, xty)

    rows, xtx, beta = solve(use_sun)
    if use_sun and (beta is None or beta[2] < 0):
        # If sun is redundant or would cool the house, fit without it.
        use_sun = False
        rows, xtx, beta = solve(False)
    if beta is None:
        out["reason"] = "no_spread"
        return out
    with_gains = beta[1] >= 0
    if not with_gains:
        # #582: people and appliances cannot take heat away either. Negative
        # gains mean the house got more heat on mild days than the line says
        # (a fixed flow temperature overheating it): fit through the origin.
        rows, xtx, beta2 = solve(use_sun, with_gains=False)
        if use_sun and (beta2 is None or beta2[1] < 0):
            use_sun = False
            rows, xtx, beta2 = solve(False, with_gains=False)
        if beta2 is None:
            out["reason"] = "no_spread"
            return out
        beta = [beta2[0], 0.0, *beta2[1:]]
        out["gains_clamped"] = True
    coef = beta if with_gains else [beta[0], *beta[2:]]
    pred = [sum(b * x for b, x in zip(coef, r, strict=True)) for r in rows]
    wsum = sum(ws)
    ybar = sum(w * y for w, y in zip(ws, ys, strict=True)) / wsum
    ss_res = sum(w * (y - f) ** 2 for w, y, f in zip(ws, ys, pred, strict=True))
    ss_tot = sum(w * (y - ybar) ** 2 for w, y in zip(ws, ys, strict=True))
    diag = _inverse_diag(xtx) or [0.0] * len(xtx)
    s2 = ss_res / max(1, len(ys) - len(xtx))
    ua, gains = beta[0], beta[1]
    t_outs = [p["t_out"] for _, p in pts]
    t_in_mean = sum(w * p["t_in"] for w, (_, p) in zip(ws, pts, strict=True)) / wsum
    out.update({
        "ua_w_k": round(ua, 1),
        "sigma_w_k": round(math.sqrt(max(0.0, s2 * diag[0])), 1),
        "gains_w": round(gains, 0),
        "solar_w": round(beta[2], 0) if use_sun else None,
        "r2": round(1.0 - ss_res / ss_tot, 3) if ss_tot > 0 else None,
        "t_out_range": [round(min(t_outs), 1), round(max(t_outs), 1)],
        "t_in_mean": round(t_in_mean, 2),
        "balance_point_c": round(t_in_mean - gains / ua, 1) if ua > 0 else None,
        "method": "flow_dt",
    })
    spread = max(t_outs) - min(t_outs)
    r2 = out["r2"] or 0.0
    if len(pts) < MIN_DAYS:
        out["reason"] = "too_few_days"
    elif spread < MIN_SPREAD_K:
        out["reason"] = "small_outdoor_spread"
    elif ua <= 0 or (r2 < MIN_R2 and not out["sigma_w_k"] <= SCATTER_MAX_REL_SIGMA * ua):
        out["reason"] = "poor_fit"
    else:
        out["published"] = True
        out["reason"] = None
        if r2 < MIN_R2:
            out["scatter"] = True  # #582: UA is known, single days are not
    return out


# #582: the room above the comfort maximum while the unit heated. A fixed
# flow temperature (a flat curve) overheats the house on mild days; the room
# thermostat then stops the unit for a day and the floor gives the heat back.
OVERHEAT_MARGIN_K = 0.3
OVERHEAT_DAYS = 7


def overheating(rows: Iterable[Mapping[str, Any]], comfort_max_c: float | None,
                today: str) -> dict[str, Any] | None:
    """Days of the last week whose mean room temperature stayed above the
    comfort maximum while space heat was delivered, newest first."""
    if comfort_max_c is None:
        return None
    first = _shift_day(today, -OVERHEAT_DAYS)
    days: list[dict[str, Any]] = []
    for r in rows:
        day, t_in = str(r.get("day") or ""), _num(r.get("indoor_mean"))
        heat = _num(r.get("heat_sh_signed_kwh"))
        if first <= day < today and t_in is not None and heat is not None and heat > 0 \
                and t_in > comfort_max_c + OVERHEAT_MARGIN_K:
            days.append({"day": day, "indoor_mean": round(t_in, 2), "excess_k": round(t_in - comfort_max_c, 2)})
    days.sort(key=lambda d: d["day"], reverse=True)
    return {"days": days, "comfort_max_c": comfort_max_c,
            "max_excess_k": max((d["excess_k"] for d in days), default=None)}


def _shift_day(day: str, n: int) -> str:
    return (dt.date.fromisoformat(day) + dt.timedelta(days=n)).isoformat()


def peak_load(res: Mapping[str, Any], *, design_c: float = DEFAULT_DESIGN_C,
              ref_indoor_c: float = DEFAULT_REF_INDOOR_C) -> dict[str, Any] | None:
    """Heat needed at the design temperature, at the reference and the real indoor."""
    ua = _num(res.get("ua_w_k"))
    if not res.get("published") or ua is None:
        return None
    t_in = _num(res.get("t_in_mean")) or ref_indoor_c
    return {
        "kw": round(ua * (ref_indoor_c - design_c) / 1000.0, 2),
        "at_comfort_kw": round(ua * (t_in - design_c) / 1000.0, 2),
        "design_temp_c": design_c, "ref_indoor_c": ref_indoor_c,
    }


def specific_load(res: Mapping[str, Any], peak: Mapping[str, Any] | None,
                  floor_area_m2: float | None) -> dict[str, Any] | None:
    """W/m² at the design temperature and the class (when confident)."""
    area = _num(floor_area_m2)
    if not peak or not area or area <= 0:
        return None
    wm2 = float(peak["kw"]) * 1000.0 / area
    ua, sigma = _num(res.get("ua_w_k")) or 0.0, _num(res.get("sigma_w_k"))
    confident = ua > 0 and sigma is not None and sigma / ua <= CLASS_MAX_REL_SIGMA
    cls = next((name for lim, name in CLASSES if wm2 <= lim), "poor") if confident else None
    return {"w_m2": round(wm2, 1), "class": cls, "floor_area_m2": area}


def installer_check(peak: Mapping[str, Any] | None, calc_w: float | None) -> dict[str, Any] | None:
    """The installer's calculated heat loss (W at the design temperature) vs measured."""
    calc = _num(calc_w)
    if not peak or not calc or calc <= 0:
        return None
    measured_w = float(peak["kw"]) * 1000.0
    return {"calc_w": calc, "measured_w": round(measured_w),
            "diff_pct": round((measured_w - calc) / calc * 100.0, 1)}


# steady nights (#495 section 3): no sun and few gains between 00:00 and 07:00
NIGHT_MIN_S = 6 * 3600          # most of the night seen
NIGHT_MIN_COVERAGE = 0.9
NIGHT_MAX_DRIFT_K = 0.2
NIGHT_MAX_DEFROST = 0.10
NIGHT_MIN_DT_K = 10.0
NIGHT_MIN_COUNT = 5


def night_point(day: Mapping[str, Any]) -> float | None:
    """The least UA (W/K) one steady night shows, or None when it is not steady.

    #1566: the gains of the whole-day fit (sun, cooking, people awake) are not
    added. With them the result always followed the fit it has to check."""
    ns = _num(day.get("night_s")) or 0.0
    heat, hs = _num(day.get("night_heat_kwh")), _num(day.get("night_heat_s")) or 0.0
    t_in, t_out = _num(day.get("night_indoor_mean")), _num(day.get("night_outdoor_mean"))
    drift = _num(day.get("night_indoor_drift"))
    if ns < NIGHT_MIN_S or heat is None or hs < NIGHT_MIN_COVERAGE * ns or t_in is None or t_out is None:
        return None
    if drift is None or abs(drift) > NIGHT_MAX_DRIFT_K:
        return None
    if (_num(day.get("night_defrost_s")) or 0.0) > NIGHT_MAX_DEFROST * ns or t_in - t_out < NIGHT_MIN_DT_K:
        return None
    return heat * 1000.0 * 3600.0 / ns / (t_in - t_out)


def night_ua(days: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Median over the steady nights: the heat loss is at least this."""
    vals = sorted(v for v in (night_point(d) for d in days) if v is not None)
    n = len(vals)
    if n < NIGHT_MIN_COUNT:
        return {"ua_night_w_k": None, "nights": n}
    mid = vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2.0
    return {"ua_night_w_k": round(mid, 1), "nights": n}


# turnover point (#368 phase 1): above it even the lowest compressor speed
# gives more heat than the house needs, so the heat pump starts cycling
PMIN_MIN_SAMPLES = 20
PMIN_MIN_SPREAD_K = 3.0
PMIN_RPS_MARGIN = 1.15        # samples within 15 % of the minimum speed


def pmin_fit(samples: Iterable[tuple[float, float]]) -> dict[str, Any] | None:
    """Heat at minimum compressor speed against outdoor: (outdoor °C, kW) -> P = a + b * T.

    With too little outdoor spread the slope is not trusted: a flat mean."""
    pts = [(t, p) for t, p in samples if t is not None and p is not None and p > 0]
    if len(pts) < PMIN_MIN_SAMPLES:
        return None
    n = len(pts)
    tm = sum(t for t, _ in pts) / n
    pm = sum(p for _, p in pts) / n
    spread = max(t for t, _ in pts) - min(t for t, _ in pts)
    sxx = sum((t - tm) ** 2 for t, _ in pts)
    b = sum((t - tm) * (p - pm) for t, p in pts) / sxx if spread >= PMIN_MIN_SPREAD_K and sxx > 0 else 0.0
    return {"a_kw": round(pm - b * tm, 3), "b_kw_per_k": round(b, 4), "samples": n,
            "t_range": [round(min(t for t, _ in pts), 1), round(max(t for t, _ in pts), 1)]}


def turnover(res: Mapping[str, Any], pmin: Mapping[str, Any] | None) -> float | None:
    """Outdoor °C where the house needs as much as the heat pump gives at
    minimum speed: UA x (Tin - T) - G = Pmin(T)."""
    ua, t_in = _num(res.get("ua_w_k")), _num(res.get("t_in_mean"))
    if not res.get("published") or ua is None or t_in is None or not pmin:
        return None
    a = (_num(pmin.get("a_kw")) or 0.0) * 1000.0
    b = (_num(pmin.get("b_kw_per_k")) or 0.0) * 1000.0
    if ua + b <= 0:
        return None
    return round((ua * t_in - (_num(res.get("gains_w")) or 0.0) - a) / (ua + b), 1)


# Minimum *heating* output from Daikin 4PEN384973-1A, §14.7.1, p.101.
# Unlike nominal/max points, this row is explicitly common to these exact
# outdoor model IDs (at A7/W35 and A7/W45 with their listed indoor units).
_DATASHEET_MIN_HEAT_KW = {"erlq004cav3": 1.8, "erlq006cav3": 1.8, "erlq008cav3": 1.8}
# Daikin 4PEN405544-1A, §14.7.1, p.107: 1.80 kW minimum at
# A7 DB / A6 WB, W35, water ΔT 5 K for the four monobloc nameplates below.
# The CV3 keys are the existing selectable app IDs for those nameplates.
_MIN_1800W_OUTDOOR_MODELS = {
    "edlq05cv3": "edlq05cav3",
    "edlq07cv3": "edlq07cav3",
    "eblq05cv3": "eblq05cav3",
    "eblq07cv3": "eblq07cav3",
    # Daikin 4PNL355634-1A, §15.7.1, p.118, condition 1(a).
    # Hybrid heat pump only, boiler bypassed (ECPEN14-729, p.10).
    "evlq05cv3": "evlq05cav3",
    "evlq08cv3": "evlq08cav3",
}


def _datasheet_minimum(model: Any, model_code: Any) -> float | None:
    if not isinstance(model, str):
        return None
    key = model.strip().lower()
    if key in _DATASHEET_MIN_HEAT_KW:
        return _DATASHEET_MIN_HEAT_KW[key]
    # The wizard can also map broader indoor/family codes to a profile.
    # An explicitly supplied code must match the verified nameplate or
    # its exact stored key, not just map to the same monitoring family.
    for stored, nameplate in _MIN_1800W_OUTDOOR_MODELS.items():
        exact = (stored, nameplate)
        if key in exact:
            if model_code is None or (isinstance(model_code, str) and model_code.strip().lower() in exact):
                return 1.8
            return None
    return None


def turnover_advice(res: Mapping[str, Any], model: Any, *, model_code: Any = None) -> dict[str, Any]:
    """Advisory value only; never replace the learned controller threshold."""
    measured = _num(res.get("turnover_c"))
    if measured is not None:
        return {"source": "measured", "temperature_c": measured}
    fallback: dict[str, Any] = {"source": "fallback", "temperature_c": None}
    capacity = _datasheet_minimum(model, model_code)
    if capacity is None or res.get("scatter"):
        return fallback
    estimate = turnover(res, {"a_kw": capacity})
    outdoor = res.get("t_out_range")
    if estimate is None or not isinstance(outdoor, (list, tuple)) or len(outdoor) != 2:
        return fallback
    low, high = map(_num, outdoor)
    if low is None or high is None or not low <= estimate <= high:
        return fallback
    return {"source": "datasheet", "temperature_c": estimate, "capacity_kw": capacity,
            "rating_outdoor_c": 7, "rating_lwt_c": 35}
