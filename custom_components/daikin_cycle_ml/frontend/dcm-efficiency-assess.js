/* Daikin Cycle ML — Efficiency card assessments.
   Each verdict carries a level, a translation key and its parameters.
   Limits come from hp_specs and the rules shown in Help. */
(function () {
  "use strict";
  const P = (window.DaikinEfficiencyCardParts = window.DaikinEfficiencyCardParts || {});
  const LIMITS = {
    track_ok_k: 1.0,        /* 10-min mean within ±1 K of the target */
    track_bad_k: 2.0,       /* more than 2 K off = not following the curve */
    settle_min: 10,         /* first 10 min of a run: still heating up */
    rise_k10: 0.3,          /* #623: water rising faster (K per 10 min): warming up */
    step_up_k: 0.5,         /* target raised this much in 30 min: give it time */
    recover_min: 20,        /* after a defrost the water climbs back */
    top_share: 0.85,        /* below this share of the top speed: the unit holds back */
    window_min: 60,         /* the tracker judges the last hour of heating ... */
    collect_min: 30,        /* ... once 30 min of it were settled */
    settle_run_min: 30,     /* settled: 30 min into a run */
    dt_low_k: 3.0,          /* defaults for a 5 K target; see dtLimits() */
    dt_high_k: 8.0,
    dt_design_k: 5.0,       /* Daikin default design ΔT for space heating */
    starts_watch_h: 3,      /* starts in the last hour */
    starts_bad_h: 4,
    room_ok_k: 0.5,
    room_bad_k: 1.0,
    cop_ok_ratio: 0.9,      /* measured COP >= 90 % of the datasheet */
    cop_bad_ratio: 0.75,
    cop_suspect_ratio: 1.4, /* far above the datasheet: check the meter */
    low_output_share: 0.3,  /* #569: below 30 % of the rated output the datasheet COP does not apply */
    liquid_watch_k: 6.0,    /* R3T (liquid) − LWT */
    carnot_low: 0.30,
    carnot_ok: 0.40,
    carnot_high: 0.80,
    balance_ok_pct: 15,
    balance_bad_pct: 30,
    defrost_watch_pct: 10,  /* share of compressor time */
    defrost_bad_pct: 20,
    spf_ok_ratio: 0.9,      /* season SPF vs SCOP W35 of the datasheet */
    curve_dev_k: 1.5,       /* live LWT vs fitted curve */
    curve_spread_k: 4,      /* outdoor spread needed to judge the slope */
    curve_flat_kk: 0.1,     /* |slope| below 0.1 K per K = flat (fixed water temperature) */
    design_out_c: -10,      /* outdoor used to check the curve end */
    avg_run_watch_min: 30,
  };
  const v = (lvl, k, p) => ({ lvl, k, p: p || {} });
  const r1 = (x) => (x === null || x === undefined ? null : Math.round(x * 10) / 10);
  const RANK = { bad: 3, watch: 2, good: 1, info: 0 };
  const worst = (list) => list.filter(Boolean).reduce((a, b) => (RANK[b.lvl] > RANK[a.lvl] ? b : a), v("info", "none"));
  function retainLivePhases(parsed, previous) {
    for (const [role, rows] of Object.entries(previous.spans)) {
      const list = parsed.spans[role] ||= [], newest = list.at(-1)?.t ?? -Infinity;
      for (const row of rows) if (!row.recorded && row.t > newest) P.liveUI.appendPhaseObservation(list, row);
    }
  }
  /* #623: one reading cannot tell a shortfall. The last hour of history,
     only its settled heating (no hot water, backup heater or defrost, 30
     min into the run and 20 min after a defrost): time-weighted mean of
     leaving water minus target and compressor speed, and its minutes. */
  function settledWindow(buf, now) {
    const from = now - LIMITS.window_min * 60, sp = (buf && buf.spans) || {};
    // A live fallback may be useful for the chart, but cannot fill a
    // missing Recorder interval. An unavailable state is not recorded off.
    const recordedSpans = (role, on) => P.data.toSpans((sp[role] || [])
      .filter((x) => x.t <= now).map((x) => ({ t: x.t, on: x.recorded === true && x.on === on })), now);
    const runs = recordedSpans("compressor_running", true);
    const quiet = ["dhw_active", "buh_active", "defrost_active"].map((role) => recordedSpans(role, false));
    const covers = (list, t0, end, wait = 0) => list.some((x) => t0 >= x.from + wait && end <= x.to);
    const smp = ((buf && buf.samples) || []).filter((x) => x.t <= now);
    let dur = 0, gap = 0, rps = 0, rdur = 0;
    smp.forEach((x, i) => {
      const end = Math.min(i + 1 < smp.length ? smp[i + 1].t : now, x.t + 120);
      const t0 = Math.max(x.t, from);
      if (end <= t0 || !(x.kw > 0) || x.lwt === null || x.sp === null || !isFinite(x.lwt) || !isFinite(x.sp)) return;
      if (!covers(runs, t0, end, LIMITS.settle_run_min * 60) || !quiet.every((list, i) => covers(list, t0, end, i === 2 ? LIMITS.recover_min * 60 : 0))) return;
      const d = end - t0;
      dur += d; gap += (x.lwt - x.sp) * d;
      if (x.rps !== null && isFinite(x.rps)) { rps += x.rps * d; rdur += d; }
    });
    return { min: Math.round(dur / 60), gap: dur ? gap / dur : null, rps: rdur ? rps / rdur : null };
  }
  /* The cycle label can lag a reported mode change. */
  function spaceHeating(L) {
    return L.running && !L.compressorOffWithoutAux && L.mode === "heating" && !L.defrost
      && L.inputOperationMode !== "cooling" && L.inputOperationMode !== "dhw";
  }
  function heatingSteady(L, now) {
    return spaceHeating(L)
      && !(L.started && now - L.started < LIMITS.settle_min * 60);
  }
  function tracker(m) {
    const L = m.live, S = m.specs;
    if (!L.running) {
      if (L.out !== null && S.offAbove !== null && L.out >= S.offAbove) return v("info", "trk_off_warm", { out: r1(L.out), off: S.offAbove });
      return v("info", "trk_off");
    }
    if (L.defrost || L.buhDefrost) return v("info", "trk_defrost");
    if (L.mode === "dhw") return v("info", "trk_dhw");
    if (L.mode === "cooling") return v("info", "trk_cooling");
    if (L.started && m.now - L.started < LIMITS.settle_min * 60) {
      return v("info", "trk_settling", { min: Math.round((m.now - L.started) / 60) });
    }
    const lwt = L.lwt10 !== null ? L.lwt10 : L.lwt;
    if (L.target === null || lwt === null) return v("info", "trk_no_target");
    const gap = lwt - L.target, a = Math.abs(gap);
    const p = { gap: r1(gap), abs: r1(a), lwt: r1(lwt), target: r1(L.target), rps: L.rps };
    /* #623: below the target is a shortfall only once the water has
       settled: not while it rises (prod-1: 25 min median, 108 min p90 to
       reach its plateau), recovers from a defrost or follows a raised
       target, and not at part speed (the unit holds back on purpose). The
       verdict reads the last hour of settled heating, never one reading. */
    const W = L.win || { min: 0, gap: null, rps: null };
    const speed = W.rps !== null ? W.rps : L.rps;
    const share = S.rpsMax && speed !== null && speed !== undefined ? speed / S.rpsMax : null;
    const rising = L.rise !== null && L.rise !== undefined && L.rise >= LIMITS.rise_k10;
    const raised = (L.stepUp || 0) >= LIMITS.step_up_k;
    const recover = L.sinceDefrost !== null && L.sinceDefrost !== undefined && L.sinceDefrost < LIMITS.recover_min * 60;
    const part = share !== null && share < LIMITS.top_share;
    const enough = W.min >= LIMITS.collect_min && W.gap !== null;
    Object.assign(p, { rise: r1(L.rise), top: S.rpsMax, step: r1(L.stepUp), pct: share === null ? null : Math.round(share * 100),
      eta: rising && gap < 0 ? Math.max(5, Math.round((a / L.rise) * 10 / 5) * 5) : null,
      win: W.min, need: LIMITS.collect_min, rps: speed === null || speed === undefined ? L.rps : Math.round(speed) });
    if (L.buh) return rising || raised || recover || part || !enough ? v("info", "trk_buh_help", p) : v("watch", "trk_buh", p);
    if (a <= LIMITS.track_ok_k) return v("good", "trk_on", p);
    if (gap < 0 && recover) return v("info", "trk_recover", p);
    if (gap < 0 && rising) return v("info", "trk_rising", p);
    if (gap < 0 && raised) return v("info", "trk_raised", p);
    if (!enough) return v("info", gap < 0 ? "trk_collecting" : "trk_above_wait", p);
    /* judged on the settled hour: its mean gap */
    const wg = W.gap, wa = Math.abs(wg);
    Object.assign(p, { gap: r1(wg), abs: r1(wa) });
    if (wa <= LIMITS.track_ok_k) return v("good", "trk_on", p);
    if (wg < 0 && part) return v("info", "trk_held", p);
    if (wa <= LIMITS.track_bad_k) return v("watch", wg > 0 ? "trk_above" : "trk_below", p);
    /* far above with a cold room (its hour): the heat does not get out of the
       water, not a low demand; never "a lower curve helps" (#623) */
    const rm = L.room1h !== null && L.room1h !== undefined ? L.room1h : L.room;
    const coldRoom = rm !== null && L.roomSp !== null && rm - L.roomSp < -LIMITS.room_ok_k;
    return v("bad", wg > 0 ? (coldRoom ? "trk_far_above_cold" : "trk_far_above") : "trk_far_below", p);
  }
  /* #466: the installer sets the target ΔT (card option target_dt, default
     5 K). Low = 60 % of it, high = 3 K above. These bands describe
     a temperature difference, not flow adequacy or pump authority. */
  function dtLimits(S) {
    const design = S && S.dtTarget ? S.dtTarget : LIMITS.dt_design_k;
    return { design, low: Math.round(design * 6) / 10, high: design + 3 };
  }
  /* Reuse the tracker’s transition windows and a reported reverse ΔT
     only as vetoes. Their absence does not prove a stable, fresh sample. */
  function dtComparisonPaused(L, now) {
    const runAge = now - L.started;
    return L.pauseWater || L.buh || L.dtSigned < 0
      || (Number.isFinite(L.started) && L.started > 0 && runAge >= 0 && runAge < LIMITS.settle_min * 60)
      || (Number.isFinite(L.sinceDefrost) && L.sinceDefrost >= 0 && L.sinceDefrost < LIMITS.recover_min * 60);
  }

  function hydraulicInputUnavailable(L, role) {
    return L.unavailableHydraulicInputs?.includes(role) === true;
  }

  function water(m) {
    const L = m.live, S = m.specs;
    if (L.displayOnly && L.lwt !== null) return v("info", "w_no_dt");
    if (L.hydraulicsUnavailable || hydraulicInputUnavailable(L, "supply") || L.lwt === null) return v("info", "w_no_data");
    const DT = dtLimits(S);
    const p = { lwt: r1(L.lwt), ret: r1(L.ret), dt: r1(L.dt), max: S.lwtMax, min: S.lwtMin, buh: S.buhAbove,
      target: DT.design, low: DT.low, high: DT.high, minFlow: S.minFlow };
    if (S.lwtMax !== null && L.lwt > S.lwtMax) return v("bad", "w_over_max", p);
    if (!L.cycleOpen) return v("info", "w_idle", p);
    if (L.defrost) return v("info", "w_defrost", p);
    if (L.mode === "dhw") return v("info", "w_dhw", p);
    if (spaceHeating(L) && S.buhAbove !== null && L.lwt > S.buhAbove) return v("watch", "w_buh_zone", p);
    if (L.dt === null || hydraulicInputUnavailable(L, "return")) return v("info", "w_no_dt", p);
    if (!spaceHeating(L) || L.rps === 0 || dtComparisonPaused(L, m.now)) return v("info", "w_dt_observed", p);
    const W = L.steady;
    const steady = W && W.minutes >= 10 && L.rps > 0 && L.dtSigned === L.dt && L.flow > 0
      && !hydraulicInputUnavailable(L, "flow") && L.inputOperationMode === "heating"
      && [W.kw, W.max_kw, W.minutes, W.low_k, W.high_k].every(Number.isFinite)
      && W.kw > 0 && W.max_kw >= W.kw && W.low_k <= L.dt && W.high_k >= L.dt;
    if (steady) Object.assign(p, { minutes: W.minutes, kw: r1(W.kw) });
    if (L.dt < DT.low) {
      const kw = steady ? W.kw : L.kw;
      const design = kw > 0 ? (kw / (4.186 * DT.design)) * 60 : null;
      const belowFlowLimit = !hydraulicInputUnavailable(L, "flow") && L.flow !== null && L.flow > 0 && S.minFlow !== null
        && design !== null && design <= S.minFlow;
      if (steady && !belowFlowLimit && W.high_k < DT.low && S.kw > 0) {
        return v("info", W.max_kw < LIMITS.low_output_share * S.kw ? "w_low_load" : "w_steady_low", p);
      }
      return v("info", belowFlowLimit ? "w_dt_flow_limit" : "w_dt_low", { ...p, design: r1(design) });
    }
    if (L.dt > DT.high) return v("info", steady && W.low_k > DT.high ? "w_steady_high" : "w_dt_high", p);
    return v("info", "w_dt_in_band", p);
  }

  function compressor(m) {
    const L = m.live, T = m.today;
    const n = T.startsHour;
    const p = { n: n === null ? 0 : n, rps: L.rps, avg: T.avgRun === null ? null : Math.round(T.avgRun), power: L.power === null ? null : Math.round(L.power) };
    if (T.shortPattern || T.highRate || (n !== null && n >= LIMITS.starts_bad_h)) return v("bad", "c_short", p);
    if (n !== null && n >= LIMITS.starts_watch_h) return v("watch", "c_starts", p);
    if (!L.running) return v("info", "c_off", p);
    if (L.defrost) return v("info", "c_defrost", p);
    if (L.compressorOffWithoutAux && !(L.rps > 0)) return v("info", "c_off", p);
    if (L.compressorOff || L.rps === null || L.rps <= 0) return v("info", "c_unconfirmed", p);
    if (L.mode === "dhw") return v("info", "c_dhw", p);
    return v("good", "c_ok", p);
  }

  function hydraulics(m) {
    const L = m.live, S = m.specs;
    const p = { flow: r1(L.flow), min: S.minFlow };
    if (!L.cycleOpen) return v("info", "h_idle", p);
    if (L.hydraulicsUnavailable || hydraulicInputUnavailable(L, "flow") || L.flow === null || L.flow < 0) return v("info", "h_no_sensor", p);
    /* A still-open cycle is not proof of demand once the compressor
       reports off. Keep measured flow visible without claiming a fault. */
    if (!L.running || L.compressorOffWithoutAux) return v("info", "h_observed", p);
    if (L.flow === 0) return v("bad", "h_no_flow", p);
    if (L.mode === "dhw" && !L.defrost) return v("info", "h_dhw", p);
    if (spaceHeating(L) && !L.pauseWater && S.minFlow !== null && L.flow < S.minFlow) {
      return v("bad", "h_below_min", { ...p, flow: L.flow });
    }
    /* The water assessment already describes the ΔT band. A flow value
       and the same ΔT reading do not independently confirm adequacy. */
    return v("info", "h_observed", p);
  }

  function comfort(m) {
    const L = m.live;
    if (L.room === null) return v("info", "r_none", { out: r1(L.out) });
    if (L.roomSp === null) return v("info", "r_no_sp", { room: r1(L.room), out: r1(L.out) });
    /* #623: judged on the room's last hour when the history has it (an
       open door or the sun on the sensor is no reason to move the curve) */
    const room = L.room1h !== null && L.room1h !== undefined ? L.room1h : L.room;
    const d = room - L.roomSp;
    const p = { room: r1(room), sp: r1(L.roomSp), d: r1(d), abs: r1(Math.abs(d)), out: r1(L.out) };
    if (L.mode === "dhw" && L.running && d < -LIMITS.room_ok_k) return v("info", "r_dhw", p);
    if (d <= -LIMITS.room_bad_k) return v("bad", "r_cold", p);
    if (d < -LIMITS.room_ok_k) return v("watch", "r_cool", p);
    if (d > LIMITS.room_bad_k) return v("watch", "r_warm", p);
    return v("good", "r_ok", p);
  }

  function copLive(m) {
    const L = m.live, S = m.specs;
    if (!L.running || L.compressorOffWithoutAux || L.mode !== "heating") return v("info", L.running && L.mode === "dhw" && !L.defrost ? "cop_dhw" : "cop_idle");
    if (L.defrost) return v("info", "cop_defrost");
    const cop = L.cop10 !== null ? L.cop10 : L.cop;
    if (cop === null) return v("info", "cop_none");
    const exp = P.data.datasheetCop(S.points, L.out, L.lwt);
    const p = { cop: r1(cop), exp: r1(exp), out: r1(L.out), lwt: r1(L.lwt) };
    if (exp === null) return v("info", "cop_no_sheet", p);
    const ratio = cop / exp;
    p.pct = Math.round((ratio - 1) * 100);
    if (ratio > LIMITS.cop_suspect_ratio) return v("watch", "cop_suspect", p);
    if (ratio >= LIMITS.cop_ok_ratio) return v("good", "cop_ok", p);
    p.pct = Math.abs(p.pct);
    const why = notJudged(m, L.kw10 !== null ? L.kw10 : L.kw);
    if (why) return v("info", why === "est" ? "cop_est" : "cop_low_out", p);
    if (ratio >= LIMITS.cop_bad_ratio) return v("watch", "cop_below", p);
    return v("bad", "cop_low", p);
  }

  /* #569: a COP below the datasheet is shown, not judged, when its
     electricity is ESPAltherma's estimate (current x 230 V x power factor 1
     + 100 W: 10-40 % above the real draw at low load) or when the unit runs
     far below the output the datasheet COP is rated at */
  function notJudged(m, kw) {
    if (m.eff.powerEst) return "est";
    const rated = m.specs.kw;
    if (kw !== null && kw !== undefined && rated && kw < LIMITS.low_output_share * rated) {
      return "low_out";
    }
    return null;
  }

  function liquid(m) {
    const L = m.live;
    if (!heatingSteady(L, m.now) || L.liquid === null || L.lwt === null) return v("info", L.running && L.mode === "dhw" ? "liq_dhw" : "liq_none");
    const d = L.liquid - L.lwt;
    const p = { d: r1(d), abs: r1(Math.abs(d)), liq: r1(L.liquid), lwt: r1(L.lwt) };
    /* Tweakers: "−3 K above" read wrong; below the leaving water is normal */
    return d > LIMITS.liquid_watch_k ? v("watch", "liq_high", p) : v("good", d < 0 ? "liq_below" : "liq_ok", p);
  }

  function todayCop(m) {
    const T = m.today, S = m.specs, w = m.day.samples.filter((s) => s.kw > 0);
    if (T.cop === null) return v("info", "td_none");
    const out = P.data.mean(w.map((s) => s.out)), lwt = P.data.mean(w.map((s) => s.lwt));
    const exp = P.data.datasheetCop(S.points, out, lwt);
    const p = { cop: r1(T.cop), exp: r1(exp), out: r1(out), lwt: r1(lwt) };
    if (exp === null) return v("info", "td_no_sheet", p);
    const ratio = T.cop / exp;
    p.pct = Math.round((ratio - 1) * 100);
    if (ratio >= LIMITS.cop_ok_ratio) return v("good", "td_ok", p);
    p.pct = Math.abs(p.pct);
    const why = notJudged(m, P.data.mean(w.map((s) => s.kw)));
    if (why) return v("info", why === "est" ? "td_est" : "td_low_out", p);
    if (ratio >= LIMITS.cop_bad_ratio) return v("watch", "td_below", p);
    return v("bad", "td_low", p);
  }

  function events(m) {
    const T = m.today, S = m.specs;
    const share = T.runtime_s > 0 && T.defrost_s !== null ? (T.defrost_s / T.runtime_s) * 100 : null;
    /* BUH during a defrost and its recovery protects the water: part of a
       normal defrost, never a reason to act (only the rest is) */
    const out = T.buhOut === null || T.buhOut === undefined ? T.buh_s : T.buhOut;
    const defrostMissing = T.defrosts === null && T.defrost_s === null;
    const backupMissing = T.buh_s === null && !(out > 0) && !(T.buhDefrost > 0);
    const p = { n: T.defrosts, pct: share === null ? null : Math.round(share), buh: Math.round(out / 60),
      buhd: T.buhDefrost ? Math.round(T.buhDefrost / 60) : 0, below: S.defrostBelow, defrostMissing, backupMissing };
    if (share !== null && share > LIMITS.defrost_bad_pct) return v("bad", "ev_defrost_bad", p);
    if (p.buh > 0) return v("watch", "ev_buh", p);
    if (share !== null && share > LIMITS.defrost_watch_pct) return v("watch", "ev_defrost_watch", p);
    if (defrostMissing && backupMissing) return v("info", "ev_none", p);
    if (defrostMissing || backupMissing) return v("info", "ev_partial", p);
    if (T.defrosts > 0 || T.defrost_s > 0 || T.buhDefrost > 0 || T.buh_s > 0) {
      // A reported duration alone cannot establish the count or an exact share.
      if (!(T.defrosts > 0) || share === null || ((T.buh_s > 0 || T.buhDefrost > 0) && !p.buhd)) return v("info", "ev_observed", p);
      return v("good", p.buhd > 0 ? "ev_ok_defrost_buh" : "ev_ok_defrost", p);
    }
    return v("good", "ev_ok", p);
  }

  function cycles(m) {
    const T = m.today;
    const p = { n: T.cycles || 0, short: T.shortRuns || 0, avg: T.avgRun === null ? null : Math.round(T.avgRun), starts: T.starts || 0 };
    if (T.shortPattern || T.highRate) return v("bad", "cy_short", p);
    if (T.avgRun !== null && T.cycles > 1 && T.avgRun < LIMITS.avg_run_watch_min) return v("watch", "cy_avg_short", p);
    if (!T.cycles) return v("info", "cy_none", p);
    return v("good", "cy_ok", p);
  }

  function sheet(m) {
    const E = m.eff;
    const p = { pct: r1(E.vsSheet), norm: r1(E.norm), nom: m.specs.nomCop };
    if (E.vsSheet === null) return v("info", "sh_none", p);
    if (E.band === "on_spec") return v("good", "sh_ok", p);
    if (E.band === "power_estimated") return v("info", "sh_est", p);   /* #569 */
    if (E.band === "low_output") return v("info", "sh_low_out", p);
    if (E.band === "below_spec") return v("watch", "sh_below", p);
    return v("bad", "sh_low", p);
  }

  function spf(m) {
    const E = m.eff, S = m.specs;
    const p = { spf: r1(E.spf), scop: S.scop35, scop55: S.scop55 };
    if (E.spf === null || S.scop35 === null) return v("info", "spf_none", p);
    if (E.spf >= S.scop35 * LIMITS.spf_ok_ratio) return v("good", "spf_ok", p);
    if (S.scop55 !== null && E.spf >= S.scop55) return v("watch", "spf_mid", p);
    return v("bad", "spf_low", p);
  }

  function trend(m) {
    const E = m.eff;
    const p = { week: r1(E.degrWeek), trend: r1(E.trend) };
    if (E.degr === "critical") return v("bad", "tr_critical", p);
    if (E.degr === "warning") return v("watch", "tr_warning", p);
    if (!E.trendValid) return v("info", "tr_wait", p);
    return v("good", "tr_ok", p);
  }

  function curveFit(m) {
    const C = m.curve, S = m.specs, f = C.fit;
    const p = { n: C.pts.length, a: f ? r1(f.a) : null, b: f ? Math.round(-f.b * 100) / 100 : null, buh: S.buhAbove, max: S.lwtMax, t: LIMITS.design_out_c };
    if (!f || f.spread < LIMITS.curve_spread_k) return v("info", "cv_learning", p);
    if (Math.abs(f.b) < LIMITS.curve_flat_kk) return v("info", P.curve2.weather(m, p) ? "cv_flat_wd" : "cv_flat", p);
    if (f.b >= 0) return v("watch", "cv_rising", p);
    const end = f.a + f.b * LIMITS.design_out_c;
    p.end = r1(end);
    if (S.lwtMax !== null && end > S.lwtMax) return v("bad", "cv_over_max", p);
    if (S.buhAbove !== null && end > S.buhAbove) return v("watch", "cv_buh", p);
    return v("good", "cv_ok", p);
  }

  /* #623: the tracker says the water is still on its way (warming up,
     back from a defrost, a raised target, held back at part speed): a
     point below the curve is the same moment, not a curve too low */
  const WAITING = ["trk_rising", "trk_recover", "trk_raised", "trk_held", "trk_buh_help", "trk_collecting"];

  function curveEvidence(fit, out) {
    if (!fit || fit.spread < LIMITS.curve_spread_k) return "learning";
    return out < fit.lo || out > fit.hi ? "extrapolated" : "supported";
  }

  function curveLive(m, trk) {
    const L = m.live, f = m.curve.fit;
    if (!f || !heatingSteady(L, m.now) || L.lwt === null || L.out === null) return v("info", "cl_none");
    const evidence = curveEvidence(f, L.out);
    if (evidence === "learning") return v("info", "cl_learning", { span: LIMITS.curve_spread_k });
    const exp = f.a + f.b * L.out, d = L.lwt - exp;
    if (evidence === "extrapolated") return v("info", "cl_extrapolated", { exp: r1(exp), out: r1(L.out), lo: r1(f.lo), hi: r1(f.hi) });
    const p = { d: r1(d), abs: r1(Math.abs(d)), exp: r1(exp), lwt: r1(L.lwt), out: r1(L.out) };
    if (Math.abs(d) <= LIMITS.curve_dev_k) return v("good", "cl_ok", p);
    if (d < 0 && trk && WAITING.includes(trk.k)) return v("info", "cl_below_wait", p);
    /* warmer than the line while the target is not: not a setting that is too high */
    if (d > 0 && L.target !== null && L.target - exp <= LIMITS.curve_dev_k) return v("info", "cl_above_target", Object.assign(p, { target: r1(L.target) }));
    return v("watch", d > 0 ? "cl_above" : "cl_below", p);
  }

  function carnotV(m) {
    const L = m.live;
    const cop = L.cop10 !== null ? L.cop10 : L.cop;
    const c = P.data.carnot(L.lwt, L.out);
    if (!heatingSteady(L, m.now) || cop === null || c === null) return v("info", "ca_none");
    const eta = cop / c;
    const p = { pct: Math.round(eta * 100), max: r1(c), cop: r1(cop) };
    if (eta > LIMITS.carnot_high) return v("watch", "ca_high", p);
    if (eta >= LIMITS.carnot_ok) return v("good", "ca_ok", p);
    if (eta >= LIMITS.carnot_low) return v("watch", "ca_mid", p);
    return v("bad", "ca_low", p);
  }

  function heatBalanceDemand(L) {
    if (!L.running || L.flow === null || L.dt === null || L.hydraulicsUnavailable
      || ["flow", "supply", "return"].some((role) => hydraulicInputUnavailable(L, role))) return null;
    return (L.flow / 60) * 4.186 * L.dt;
  }

  function balance(m) {
    const L = m.live;
    if (!heatingSteady(L, m.now) || L.power === null || L.cop === null) return v("info", "ba_none");
    const demand = heatBalanceDemand(L), supply = (L.power * L.cop) / 1000;
    if (demand === null) return v("info", "ba_none");
    const pct = (Math.abs(demand - supply) / Math.max(demand, supply, 0.01)) * 100;
    const p = { demand: r1(demand), supply: r1(supply), pct: Math.round(pct) };
    if (pct <= LIMITS.balance_ok_pct) return v("good", "ba_ok", p);
    if (pct <= LIMITS.balance_bad_pct) return v("watch", "ba_watch", p);
    return v("bad", "ba_bad", p);
  }

  function advice(m) {
    const A = m.advice;
    const p = { step: A.step, saving: r1(A.saving), target: r1(A.target), sp: r1(A.setpoint), opt: r1(A.optimal), n: A.samples || 0, bucket: A.bucket };
    if (A.suppressed === "dhw_active") return v("info", "ad_dhw", p);
    if (A.suppressed === "buh_active") return v("info", "ad_buh", p);
    /* never against the live comfort reading: no warmer curve for a room
       that is warm enough, no cooler curve for a room that is cold */
    const L = m.live, d = L.room !== null && L.roomSp !== null ? L.room - L.roomSp : null;
    Object.assign(p, { room: r1(L.room), rsp: r1(L.roomSp) });
    if (A.state === "lower_lwt" && d !== null && d < -LIMITS.room_ok_k) return v("good", "ad_floor", p);
    if (A.state === "raise_lwt" && d !== null && d >= -LIMITS.room_ok_k) return v("good", "ad_room_ok", p);
    if (A.state === "lower_lwt") return v("watch", "ad_lower", p);
    if (A.state === "raise_lwt") return v("watch", d === null ? "ad_raise" : "ad_raise_room", p);
    if (A.state === "keep") {
      const map = {
        within_deadband: ["good", "ad_keep_ok"], no_indoor_sensor: ["info", "ad_no_room"],
        unit_tracking_behind: ["watch", "ad_tracking"], comfort_floor_reached: ["good", "ad_floor"],
        comfort_ceiling_reached: ["good", "ad_ceiling"], low_confidence: ["info", "ad_low_conf"],
        insufficient_samples: ["info", "ad_few"], room_warm_enough: ["good", "ad_room_ok"],
      };
      const e = map[A.reason] || ["good", "ad_keep_ok"];
      return v(e[0], e[1], p);
    }
    return v("info", "ad_no_data", p);
  }

  /* all verdicts, grouped per tab */
  function assess(m) {
    const trk = tracker(m);
    const a = {
      tracker: trk, water: water(m), compressor: compressor(m), hydraulics: hydraulics(m),
      comfort: comfort(m), cop: copLive(m), liquid: liquid(m),
      todayCop: todayCop(m), events: events(m), cycles: cycles(m),
      sheet: sheet(m), spf: spf(m), trend: trend(m),
      curveFit: curveFit(m), curveLive: curveLive(m, trk), carnot: carnotV(m), balance: balance(m),
      advice: advice(m),
    };
    a.tabs = {
      live: ["tracker", "water", "compressor", "hydraulics", "comfort", "cop"],
      today: ["todayCop", "cycles", "events"],
      eff: ["sheet", "spf", "trend"],
      curve: ["curveFit", "curveLive", "carnot", "balance", "events"],
      advice: ["advice", "comfort", "tracker"],
    };
    /* one list of what needs attention (watch / bad) over every tab, each
       check once, at the first tab that shows it: the header badge, the
       tab dots and the Advice tab's to-do list all read it */
    const seen = new Set();
    a.actions = [];
    for (const tab of ["live", "today", "eff", "curve", "advice"]) {
      for (const key of a.tabs[tab]) {
        const x = a[key];
        if (seen.has(key) || !x || (x.lvl !== "bad" && x.lvl !== "watch")) continue;
        seen.add(key);
        a.actions.push(Object.assign({ key, tab }, x));
      }
    }
    a.actions.sort((x, y) => RANK[y.lvl] - RANK[x.lvl]);
    a.tabLvl = {};
    for (const tab of Object.keys(a.tabs)) a.tabLvl[tab] = worst(a.tabs[tab].map((k) => a[k])).lvl;
    a.overall = a.actions.length ? a.actions[0] : worst(Object.keys(a.tabs).flatMap((t) => a.tabs[t]).map((k) => a[k]));
    /* #42: one diagnosis over all of them (dcm-efficiency-diagnose.js) */
    a.dx = P.diagnose ? P.diagnose.diagnose(m, a) : { head: null, more: [], rest: a.actions };
    a.lwt = P.diagnose ? P.diagnose.lwtAdvice(m, a, a.dx) : [];
    return a;
  }

  Object.assign(P, { assess: { LIMITS, RANK, assess, worst, heatingSteady, dtLimits, settledWindow, curveEvidence, retainLivePhases, heatBalanceDemand } });
  if (window.__dcmEffBoot) window.__dcmEffBoot();
})();
