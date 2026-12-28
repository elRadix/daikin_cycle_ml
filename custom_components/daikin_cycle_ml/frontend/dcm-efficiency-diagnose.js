/*
 * Daikin Cycle ML — Efficiency card: one diagnosis over every verdict (#42).
 * Part of custom:daikin-efficiency-card (see daikin-efficiency-card.js).
 *
 * The verdicts of dcm-efficiency-assess.js judge one graph each. Here a
 * rule table turns combinations of them into a diagnosis: a cause, one
 * action and the verdicts that support it ("because"). The diagnosis with
 * the most weight is the headline of the Advice tab; the others and the
 * verdicts no rule explains follow under "Also". Rules exclude each other
 * where they would contradict (raise vs lower the curve, comfort vs
 * efficiency), and a measurement doubt comes first: the COP verdicts are
 * then held, not acted on.
 *
 * lwtAdvice() adds concrete advice under the heating curve (Curve tab),
 * in the same direction as the headline.
 */
(function () {
  "use strict";

  const P = (window.DaikinEfficiencyCardParts = window.DaikinEfficiencyCardParts || {});
  const RANK = { bad: 3, watch: 2, good: 1, info: 0 };
  const r1 = (x) => (x === null || x === undefined ? null : Math.round(x * 10) / 10);

  /* verdicts that rest on the measured COP: held when it is in doubt */
  const COP_KEYS = ["cop", "todayCop", "sheet", "spf", "trend", "carnot", "balance"];

  /* rules, in order of priority (measurement first, comfort before
     efficiency); each returns null or { because: [verdict keys], p } */
  function rules(m, a) {
    const k = (key) => (a[key] ? a[key].k : "");
    const lvl = (key) => (a[key] ? a[key].lvl : "info");
    const off = (key) => lvl(key) === "watch" || lvl(key) === "bad";
    const is = (key, ...ks) => ks.includes(k(key));
    const L = m.live, A = m.advice, S = m.specs;
    const room = L.room !== null && L.roomSp !== null ? L.room - L.roomSp : null;
    const cold = is("comfort", "r_cold", "r_cool");
    const warm = is("comfort", "r_warm");
    /* #623: the water still warming up, recovering from a defrost or held
       back at part speed is no shortfall, whatever an older reading says */
    /* #623: the water is still on its way, or the settled hour is not
       collected yet: a below-target reading is no reason to act */
    const warmUp = is("tracker", "trk_settling", "trk_rising", "trk_recover", "trk_raised", "trk_buh_help", "trk_collecting");
    const held = is("tracker", "trk_held");
    const lag = is("tracker", "trk_below", "trk_far_below") || (is("advice", "ad_tracking") && !warmUp && !held);
    /* running now at the limit, outside a defrost (or no tracker reading) */
    const buhNow = is("tracker", "trk_buh") || (!!L.buh && !L.buhDefrost && is("tracker", "trk_no_target"));
    const buhUsed = buhNow || is("events", "ev_buh");                 /* or earlier today */
    /* an instantaneous heat-balance gap (watch) is noisy: ΔT lags the power;
       only a large one (bad) puts the measurement in doubt */
    const measure = is("cop", "cop_suspect") || is("carnot", "ca_high") || lvl("balance") === "bad";
    const step = Math.abs(A.delta || 0) || A.step || 1;
    const supp = (keys) => keys.filter((x) => off(x));
    /* only the verdict results that belong to the rule: [key] or [] */
    const pick = (key, ...ks) => (off(key) && is(key, ...ks) ? [key] : []);
    const copLow = () => [].concat(pick("cop", "cop_below", "cop_low"), pick("todayCop", "td_below", "td_low"),
      pick("sheet", "sh_below", "sh_low"), pick("spf", "spf_mid", "spf_low"));
    const out = r1(L.out);
    const R = [];

    if (measure) {
      /* every COP-based verdict is held until the measurement is checked */
      R.push(["measure", { because: supp(COP_KEYS) }]);
    }
    if (is("hydraulics", "h_no_flow", "h_below_min")) {
      R.push(["no_flow", { because: pick("hydraulics", "h_no_flow", "h_below_min"), p: { flow: r1(L.flow), min: S.minFlow } }]);
    }
    if (cold && is("tracker", "trk_far_above_cold")) {
      /* #623: the water is warmer than its target, the room stays cold:
         the heat does not reach the room; a warmer curve adds cycling */
      R.push(["no_reach", { because: [].concat(pick("comfort", "r_cold", "r_cool"), pick("tracker", "trk_far_above_cold"),
        pick("advice", "ad_tracking", "ad_raise", "ad_raise_room"), pick("curveLive", "cl_above")),
        p: { room: r1(L.room1h !== null && L.room1h !== undefined ? L.room1h : L.room), sp: r1(L.roomSp), abs: a.tracker.p.abs } }]);
    } else if (cold && held) {
      /* below the target at part speed with a cool room: the unit asks for
         less heat than the room needs (its own room setpoint or modulation) */
      R.push(["held_cold", { because: [].concat(pick("comfort", "r_cold", "r_cool"), pick("advice", "ad_tracking", "ad_raise", "ad_raise_room"), pick("curveLive", "cl_below")),
        p: { room: r1(L.room), sp: r1(L.roomSp), abs: a.tracker.p.abs, pct: a.tracker.p.pct } }]);
    } else if (cold && warmUp) {
      /* the water has not reached its current target yet: a warmer curve
         would only move the target further away; judge once it levels off
         (the integration's "raise" waits too) */
      R.push(["warming", { because: [].concat(pick("comfort", "r_cold", "r_cool"), pick("advice", "ad_tracking", "ad_raise", "ad_raise_room"), pick("curveLive", "cl_below")),
        cap: "info", p: { room: r1(L.room), sp: r1(L.roomSp), eta: a.tracker.p.eta } }]);
    } else if (cold && (lag || buhNow)) {
      R.push(["capacity", { because: [].concat(pick("comfort", "r_cold", "r_cool"), pick("tracker", "trk_below", "trk_far_below", "trk_buh"),
        pick("events", "ev_buh"), pick("advice", "ad_tracking", "ad_raise", "ad_raise_room"), pick("curveLive", "cl_below")), p: { room: r1(L.room), sp: r1(L.roomSp) } }]);
    } else if ((cold || is("advice", "ad_raise", "ad_raise_room")) && !warm) {
      R.push(["curve_low", { because: [].concat(pick("comfort", "r_cold", "r_cool"), pick("advice", "ad_raise", "ad_raise_room"), pick("curveLive", "cl_below")),
        p: { step: !is("advice", "ad_raise", "ad_raise_room") && room !== null ? Math.max(1, Math.round(-room)) : step, room: r1(L.room), sp: r1(L.roomSp) } }]);
    }
    if (!cold && (warm || is("advice", "ad_lower"))) {
      R.push(["curve_high", { because: [].concat(pick("comfort", "r_warm"), pick("advice", "ad_lower"), pick("curveLive", "cl_above"),
        pick("water", "w_buh_zone"), pick("curveFit", "cv_buh", "cv_over_max"), pick("compressor", "c_short", "c_starts"),
        pick("cycles", "cy_short", "cy_avg_short"), measure ? [] : copLow()),
        p: { step: !is("advice", "ad_lower") && room !== null ? Math.max(1, Math.round(room)) : step, saving: r1(A.saving), room: r1(L.room), sp: r1(L.roomSp) } }]);
    }
    if (is("compressor", "c_short", "c_starts") || is("cycles", "cy_short", "cy_avg_short")) {
      R.push(["cycling", { because: [].concat(pick("compressor", "c_short", "c_starts"), pick("cycles", "cy_short", "cy_avg_short"),
        pick("tracker", "trk_far_above_cold")), p: { out } }]);
    }
    if (is("events", "ev_defrost_bad", "ev_defrost_watch")) {
      R.push(["defrost", { because: ["events"], p: { below: S.defrostBelow } }]);
    }
    const buhParts = [].concat(pick("events", "ev_buh"), pick("tracker", "trk_buh"), pick("water", "w_buh_zone"), pick("curveFit", "cv_buh", "cv_over_max"));
    if (buhUsed && lag && !cold) {
      /* below its target with the backup heater: the heat pump alone does
         not reach it; a warmer curve would only use the heater more */
      R.push(["buh_lag", { because: buhParts.concat(pick("tracker", "trk_below", "trk_far_below"), pick("advice", "ad_tracking"), pick("curveLive", "cl_below")), p: { buh: S.buhAbove } }]);
    } else if (buhParts.length) {
      /* "in use" only when it ran; otherwise the water sits where it would need it */
      R.push([buhUsed ? "buh" : "buh_zone", { because: buhParts, p: { buh: S.buhAbove } }]);
    }
    /* below the target with a comfortable room: the target is higher than
       needed, unless the integration says the comfort floor is reached */
    if (lag && !cold && !buhUsed && !is("advice", "ad_floor")) {
      R.push(["lag_ok", { because: [].concat(pick("tracker", "trk_below", "trk_far_below"), pick("advice", "ad_tracking"), pick("curveLive", "cl_below")),
        p: { target: r1(L.target), room: r1(L.room) } }]);
    }
    const effParts = [].concat(copLow(), pick("carnot", "ca_mid", "ca_low"), pick("trend", "tr_warning", "tr_critical"));
    if (!measure && effParts.length) {
      R.push(["eff_low", { because: effParts }]);
    }
    if (is("curveFit", "cv_rising")) {
      R.push(["curve_shape", { because: ["curveFit"] }]);
    }
    return whoActs(m, R, is);
  }

  /* #611: who acts on a curve headline. A blueprint that steers the water
     (comfort trim, curve sync) corrects the room itself: say so instead of
     a step by hand, unless it has sat at its limit for a day. Without one,
     a room reading the integration's curve advice does not back (it has a
     room sensor and keeps the curve) is a wait-a-day note, never a step
     that contradicts it. */
  function whoActs(m, R, is) {
    const own = P.control ? P.control.curveOwner(m) : null;
    const bp = own ? (m.ctl.a.blueprints || {})[own.id] || {} : {};
    const limit = bp.reason_verdict === "at_limit";
    const dcm = !own && Math.abs(m.live.room - m.live.roomSp) < 2 && P.control && P.control.dcmRoom(m);   /* #1875: 2 K off is no correction any more */
    for (const r of R) {
      if (r[0] !== "curve_high" && r[0] !== "curve_low") continue;
      const up = r[0] === "curve_low";
      if (own && !limit) {
        r[0] = up ? "trim_low" : "trim_high";
        r[1].p = Object.assign({}, r[1].p, { name: own.name });
        r[1].cap = "info";
      } else if (dcm) {
        r[0] = up ? "dcm_low" : "dcm_high";
        r[1].cap = "info";
      } else if (!own && r[1].p.room !== null && m.advice.state === "keep" && !m.advice.suppressed
        && !is("advice", "ad_no_room")) {
        /* the integration sees the room too (its own sensor) and keeps the curve */
        r[0] = up ? "room_cool" : "room_warm";
      }
    }
    return R;
  }

  /* the diagnoses (headline first), and what no rule explains */
  function diagnose(m, a) {
    const order = rules(m, a).map(([id, r], i) => {
      const lvls = r.because.map((key) => (a[key] ? a[key].lvl : "info"));
      const lvl = r.cap || lvls.reduce((x, y) => (RANK[y] > RANK[x] ? y : x), "watch");
      const because = r.because.filter((key, j, arr) => a[key] && arr.indexOf(key) === j)
        .sort((x, y) => RANK[a[y].lvl] - RANK[a[x].lvl]);   /* worst first (stable) */
      return { id, i, lvl, p: r.p || {}, because };
    });
    /* measurement doubt always first (fix the data before acting on it);
       then the worst level, then the rule order */
    order.sort((x, y) => (y.id === "measure") - (x.id === "measure") || RANK[y.lvl] - RANK[x.lvl] || x.i - y.i);
    /* every verdict belongs to the first diagnosis that uses it */
    const used = new Set();
    for (const d of order) {
      d.because = d.because.filter((key) => !used.has(key));
      d.because.forEach((key) => used.add(key));
    }
    const list = order.filter((d) => d.because.length);
    /* #1875: what DCM corrects itself is a note in every tab, never a task */
    const auto = new Set(list.filter((d) => /^dcm_/.test(d.id)).flatMap((d) => d.because));
    for (const x of a.actions) if (auto.has(x.key)) x.lvl = a[x.key].lvl = "info";
    /* a check's own text may name a cause the diagnosis rules out ("the
       curve is probably too low" under "a warmer curve will not help"):
       there it states the fact only */
    for (const d of list) d.alt = ALT[d.id] || {};
    const rest = a.actions.filter((x) => !used.has(x.key));
    return { head: list[0] || null, more: list.slice(1), rest, auto };
  }

  const ALT = {
    capacity: { comfort: "alt_room_low" },
    buh_lag: { comfort: "alt_room_low" },
    held_cold: { comfort: "alt_room_low" },
    warming: { comfort: "alt_room_low" },
    no_reach: { comfort: "alt_room_low" },
    /* #611: the trim moves the water, the curve stays: the room is a fact */
    trim_high: { comfort: "alt_room_high", advice: "alt_trim_lower" },
    trim_low: { comfort: "alt_room_low", advice: "alt_trim_raise" },
    dcm_high: { comfort: "alt_room_high", advice: "alt_dcm" },
    dcm_low: { comfort: "alt_room_low", advice: "alt_dcm" },
  };

  /* advice under the heating curve, in the direction of the headline */
  function lwtAdvice(m, a, dx) {
    const C = m.curve, f = C.fit, L = m.live, A = m.advice, S = m.specs, LIM = P.assess.LIMITS;
    const out = [];
    if (A.suppressed === "dhw_active" || A.suppressed === "buh_active") out.push(["info", "lw_paused", { what: A.suppressed }]);
    if (!f || f.spread < LIM.curve_spread_k) {
      out.push(["info", "lw_learning", { n: C.pts.length, spread: f ? r1(f.spread) : 0, need: LIM.curve_spread_k }]);
    } else {
      const end = f.a + f.b * LIM.design_out_c, mild = f.a + f.b * 15;
      const p = { t: LIM.design_out_c, end: r1(end), mild: r1(mild), buh: S.buhAbove, max: S.lwtMax };
      if (Math.abs(f.b) < LIM.curve_flat_kk) out.push(["info", P.curve2.weather(m, p) ? "lw_flat_wd" : "lw_flat", p]);
      else if (f.b >= 0) out.push(["watch", "lw_rising", p]);
      else if (S.lwtMax !== null && end > S.lwtMax) out.push(["bad", "lw_end_max", p]);
      else if (S.buhAbove !== null && end > S.buhAbove) out.push(["watch", "lw_end_buh", p]);
      else out.push(["good", "lw_shape_ok", p]);
      /* bands that ran well away from the fitted curve */
      const odd = C.pts.filter((q) => (q.n || 0) >= 3 && Math.abs(q.y - (f.a + f.b * q.x)) > LIM.curve_dev_k)
        .sort((x, y) => Math.abs(y.y - (f.a + f.b * y.x)) - Math.abs(x.y - (f.a + f.b * x.x))).slice(0, 3);
      for (const q of odd) {
        const d = q.y - (f.a + f.b * q.x);
        out.push(["info", d > 0 ? "lw_band_above" : "lw_band_below", { band: q.key, lwt: r1(q.y), d: r1(Math.abs(d)) }]);
      }
    }
    /* which end of the curve to move: the part for the current weather */
    const head = dx && dx.head;
    if (head && (head.id === "curve_high" || head.id === "curve_low") && L.out !== null) {
      const where = L.out >= 7 ? "mild" : L.out <= 0 ? "cold" : "all";
      out.push(["watch", `lw_${head.id === "curve_high" ? "lower" : "raise"}_${where}`, { step: head.p.step, out: r1(L.out) }]);
    }
    /* not while the unit is short, still warming up or holding back, in any
       diagnosis on the card (#623) */
    const ids = dx ? [dx.head].concat(dx.more || []).filter(Boolean).map((x) => x.id) : [];
    /* the reason follows the diagnosis: above its target (no_reach), on its way (warming), short (the rest) */
    const noRaise = ids.includes("no_reach") ? "lw_no_raise_reach" : ids.some((x) => ["capacity", "buh_lag", "held_cold"].includes(x))
      ? "lw_no_raise" : ids.includes("warming") ? "lw_no_raise_wait" : null;
    if (noRaise) out.push(["watch", noRaise, {}]);
    const trk = a.tracker ? a.tracker.k : "";
    if (trk === "trk_below" || trk === "trk_far_below") out.push(["info", "lw_lag", { abs: a.tracker.p.abs }]);
    if (trk === "trk_above" || trk === "trk_far_above") out.push(["info", "lw_min_output", { abs: a.tracker.p.abs }]);
    return out.map(([lvl, k, p]) => ({ lvl, k, p }));
  }

  /* texts: t = title, a = action; lw_* = curve advice */
  const T = {
    pl: {},  // Polish texts are merged from dcm-efficiency-dyntext.js.
    de: {},  // German texts are merged from dcm-efficiency-dyntext.js.
    en: {
      dx_title: "Main advice", dx_because: "Because", dx_more: "Also", dx_ok_t: "All good",
      dx_held: "On hold until the main advice above is dealt with:",
      alt_room_low: "The room is {abs} K below its setpoint ({room} ° / {sp} °).",
      alt_room_high: "The room is {abs} K above its setpoint ({room} ° / {sp} °).",
      alt_trim_lower: "The heating-curve advice points the same way ({step} °C cooler water): the trim takes the water there step by step.",
      alt_trim_raise: "The heating-curve advice points the same way ({step} °C warmer water): the trim takes the water there step by step.",
      dx_ok_a: "Nothing needs attention. The checks keep running: water, compressor, flow, comfort and efficiency.",
      measure_t: "Check the measurement first",
      measure_a: "The COP reads higher than the heat pump can deliver, or heat in and heat out do not match. Check the flow sensor and the power meter (Configure → Device) before acting on the efficiency checks below.",
      no_flow_t: "Too little water flow", no_flow_a: "Check the pump, the filter and closed valves; the unit protects itself at low flow.",
      held_cold_t: "The unit asks for less heat than the room needs", held_cold_a: "The water is {abs} K below its target with the compressor at {pct} % of its top speed: the heat pump has capacity left and holds back. Usually the unit's own room setpoint is lower than the temperature you want, or room modulation lowers the water. Set the unit's room setpoint to your real target ({sp} °) first; raise the curve 1 °C only if the room stays cool for a day after that.",
      warming_t: "The room is cool, the water is still warming up", warming_a: "The room is {room} ° for a setpoint of {sp} °, and the water is still on its way to its target (after a start, a defrost, hot water or a higher target). Wait until it levels off before you change the curve.",
      capacity_t: "The heat pump cannot keep up",
      capacity_a: "The room stays below the setpoint while the compressor runs near its top speed and the water no longer rises to its target, or the backup heater helps. A warmer curve will not help: check the capacity for this weather and the backup-heater settings.",
      curve_low_t: "Raise the heating curve", curve_low_a: "Raise the curve by {step} °C and wait a day before the next step; the unit reaches its target, so a warmer target warms the room.",
      curve_high_t: "Lower the heating curve", curve_high_a: "Lower the curve by {step} °C and wait a day before the next step: cooler water raises the COP and the room stays comfortable.",
      trim_high_t: "Room warm: {name} corrects it", trim_high_a: "{name} steers the water temperature: it lowers the water one step at a time and waits between steps. Leave the heating curve as it is. Lower the curve by hand only when the Control tab says the trim has sat at its limit for over a day.",
      trim_low_t: "Room cool: {name} corrects it", trim_low_a: "{name} steers the water temperature: it raises the water one step at a time and waits between steps. Leave the heating curve as it is. Raise the curve by hand only when the Control tab says the trim has sat at its limit for over a day.",
      room_warm_t: "The room is warmer than its setpoint", room_warm_a: "The room is {room} ° for a setpoint of {sp} °, but the heating-curve advice keeps the curve for now (see below). Wait: if the room stays this warm for a day, lower the curve by 1 °C.",
      room_cool_t: "The room is cooler than its setpoint", room_cool_a: "The room is {room} ° for a setpoint of {sp} °, but the heating-curve advice keeps the curve for now (see below). Wait: if the room stays this cool for a day, raise the curve by 1 °C.",
      cycling_t: "Too many compressor starts", cycling_a: "The heat pump gives more than the house needs at {out} °C. Lower the curve for mild weather, or raise the hysteresis / anti-recycling time.",
      defrost_t: "Many defrosts", defrost_a: "Defrosting takes a large share of the run time. Check that the outdoor unit is free of snow, leaves and walls in front of it.",
      buh_t: "Backup heater in use", buh_a: "Keep the water below {buh} °C where the heat pump works alone: check the curve end in cold weather and the backup-heater settings (balance temperature).",
      buh_zone_t: "Water in the backup-heater range", buh_zone_a: "The water (or the curve in cold weather) goes above {buh} °C, where the heat pump needs the backup heater. Lower the cold end of the curve as far as the rooms stay warm, so the heat pump keeps working alone.",
      buh_lag_t: "The heat pump alone does not reach its target", buh_lag_a: "The water stays below its target with the compressor near its top speed, and the backup heater helps. A warmer curve would only use the heater more: check the heat pump's capacity for this weather and the backup heater's balance temperature.",
      lag_ok_t: "The target is higher than needed", lag_ok_a: "The water stays below its target while the room is comfortable: the curve can come down without losing comfort.",
      eff_low_t: "Efficiency below the datasheet", eff_low_a: "Lower water temperatures, the right ΔT and fewer starts raise the COP. If the trend keeps dropping, have the unit serviced (refrigerant, heat exchanger).",
      dcm_high_t: "Room warm: DCM corrects it", dcm_high_a: "DCM controls the room and pauses the heating when it is warm enough. You do not need to do anything. If the room stays too warm for a whole day, look at the heating curve.", dcm_low_t: "Room cool: DCM corrects it", dcm_low_a: "DCM controls the room and brings it back to its target, also after the night or hot water. You do not need to do anything. If the room stays too cool for a whole day, look at the heating curve.", alt_dcm: "The heating-curve advice is {step} °C, but DCM controls the room: nothing to do now.", dcm_ok: "DCM controls the room. You do not need to do anything.",
      curve_shape_t: "Check the curve settings", curve_shape_a: "The water gets warmer when it gets milder outside. Check that the heating runs weather-dependent and the two curve points are not swapped.",
      lw_title: "Heating-curve advice",
      lw_paused: "Advice paused while {what} runs: only heating periods count.",
      lw_learning: "Learning your curve: {n} outdoor bands over {spread} K; {need} K of outdoor range is needed to judge its slope.",
      lw_rising: "The measured curve rises with the outdoor temperature: check the curve settings.",
      lw_flat: "The water stays near {mild} °C whatever the weather (a fixed setpoint): a weather-dependent curve lets it cool down in mild weather and raises the COP.", lw_flat_wd: "The water stays near {mild} °C whatever the weather, although the unit uses a weather-dependent curve ({cw} ° at {co} °, {mw} ° at {mo} °). So the setting is not the cause: in mild weather the compressor often cannot run any slower.",
      lw_end_max: "At {t} °C your curve gives {end} °C, above the unit's maximum of {max} °C: lower the cold end of the curve.",
      lw_end_buh: "At {t} °C your curve gives {end} °C, above {buh} °C where the backup heater helps: lower the cold end of the curve.",
      lw_shape_ok: "Your curve gives {end} °C at {t} °C and {mild} °C at 15 °C, within the heat pump's own range.",
      lw_band_above: "Outdoor {band} °C: the water ran at {lwt} °C, {d} K above the trend line (hot water, a boost or a setpoint change).",
      lw_band_below: "Outdoor {band} °C: the water ran at {lwt} °C, {d} K below the trend line.",
      lw_lower_mild: "Mild weather ({out} °C): lower the mild end of the curve by {step} °C, keep the cold end.",
      lw_lower_cold: "Cold weather ({out} °C): lower the cold end of the curve by {step} °C, keep the mild end.",
      lw_lower_all: "At {out} °C: shift the whole curve {step} °C down.",
      lw_raise_mild: "Mild weather ({out} °C): raise the mild end of the curve by {step} °C, keep the cold end.",
      lw_raise_cold: "Cold weather ({out} °C): raise the cold end of the curve by {step} °C, keep the mild end.",
      lw_raise_all: "At {out} °C: shift the whole curve {step} °C up.",
      lw_no_raise: "Do not raise the curve: the unit does not reach its current target (see Main advice).",
      lw_lag: "The water stays {abs} K below its target: a curve change shows only once the unit reaches the target.",
      lw_min_output: "The water runs {abs} K above its target: the unit's lowest output is above the need, a lower curve will not change that.",
    },
    nl: {
      dx_title: "Belangrijkste advies", dx_because: "Omdat", dx_more: "Verder", dx_ok_t: "Alles in orde",
      dx_held: "In de wacht tot het belangrijkste advies hierboven is opgelost:",
      alt_room_low: "De kamer is {abs} K onder het setpoint ({room} ° / {sp} °).",
      alt_room_high: "De kamer is {abs} K boven het setpoint ({room} ° / {sp} °).",
      alt_trim_lower: "Het stooklijnadvies wijst dezelfde kant op ({step} °C koeler water): de bijsturing brengt het water er stap voor stap.",
      alt_trim_raise: "Het stooklijnadvies wijst dezelfde kant op ({step} °C warmer water): de bijsturing brengt het water er stap voor stap.",
      dx_ok_a: "Niets vraagt aandacht. De controles lopen door: water, compressor, debiet, comfort en rendement.",
      measure_t: "Controleer eerst de meting",
      measure_a: "De COP is hoger dan de warmtepomp kan leveren, of warmte in en warmte uit kloppen niet. Controleer de debietsensor en de vermogensmeter (Configureren → Apparaat) voor je iets doet met de rendementscontroles hieronder.",
      no_flow_t: "Te weinig waterdebiet", no_flow_a: "Controleer de pomp, het filter en dichte kranen; bij te weinig debiet beschermt de unit zichzelf.",
      held_cold_t: "De unit vraagt minder warmte dan de kamer nodig heeft", held_cold_a: "Het water zit {abs} K onder zijn doel terwijl de compressor op {pct} % van zijn topsnelheid draait: de warmtepomp heeft vermogen over en houdt in. Meestal staat het kamersetpoint van de unit lager dan de temperatuur die je wilt, of verlaagt kamermodulatie het water. Zet eerst het kamersetpoint van de unit op je echte doel ({sp} °); verhoog de stooklijn pas 1 °C als de kamer daarna een dag te koel blijft.",
      warming_t: "De kamer is koel, het water warmt nog op", warming_a: "De kamer is {room} ° bij een setpoint van {sp} °, en het water is nog onderweg naar zijn doel (na een start, ontdooiing, warm water of een hoger doel). Wacht tot het stabiel is voordat je de stooklijn aanpast.",
      capacity_t: "De warmtepomp kan het niet bijhouden",
      capacity_a: "De kamer blijft onder het setpoint terwijl de compressor bijna op topsnelheid draait en het water niet meer naar zijn doel stijgt, of de bijverwarming meehelpt. Een warmere stooklijn helpt niet: controleer het vermogen voor dit weer en de instellingen van de bijverwarming.",
      curve_low_t: "Verhoog de stooklijn", curve_low_a: "Verhoog de stooklijn met {step} °C en wacht een dag voor de volgende stap; de unit haalt zijn doel, dus een warmer doel verwarmt de kamer.",
      curve_high_t: "Verlaag de stooklijn", curve_high_a: "Verlaag de stooklijn met {step} °C en wacht een dag voor de volgende stap: koeler water verhoogt de COP en de kamer blijft comfortabel.",
      trim_high_t: "Kamer warm: {name} corrigeert het", trim_high_a: "{name} stuurt de watertemperatuur: hij verlaagt het water stap voor stap en wacht tussen de stappen. Laat de stooklijn zoals hij is. Verlaag de stooklijn pas met de hand als het tabblad Regeling zegt dat de bijsturing al meer dan een dag op zijn grens zit.",
      trim_low_t: "Kamer koel: {name} corrigeert het", trim_low_a: "{name} stuurt de watertemperatuur: hij verhoogt het water stap voor stap en wacht tussen de stappen. Laat de stooklijn zoals hij is. Verhoog de stooklijn pas met de hand als het tabblad Regeling zegt dat de bijsturing al meer dan een dag op zijn grens zit.",
      room_warm_t: "De kamer is warmer dan het setpoint", room_warm_a: "De kamer is {room} ° bij een setpoint van {sp} °, maar het stooklijnadvies behoudt de stooklijn voorlopig (zie hieronder). Wacht: blijft de kamer een dag zo warm, verlaag de stooklijn dan met 1 °C.",
      room_cool_t: "De kamer is koeler dan het setpoint", room_cool_a: "De kamer is {room} ° bij een setpoint van {sp} °, maar het stooklijnadvies behoudt de stooklijn voorlopig (zie hieronder). Wacht: blijft de kamer een dag zo koel, verhoog de stooklijn dan met 1 °C.",
      cycling_t: "Te veel compressorstarts", cycling_a: "De warmtepomp geeft bij {out} °C meer dan het huis nodig heeft. Verlaag de stooklijn voor zacht weer, of verhoog de hysterese / anti-pendeltijd.",
      defrost_t: "Veel ontdooiingen", defrost_a: "Ontdooien neemt een groot deel van de looptijd. Controleer of de buitenunit vrij is van sneeuw, bladeren en een muur ervoor.",
      buh_t: "Bijverwarming gebruikt", buh_a: "Houd het water onder {buh} °C, waar de warmtepomp het alleen doet: controleer het koude einde van de stooklijn en de instellingen van de bijverwarming (evenwichtstemperatuur).",
      buh_zone_t: "Water in het bereik van de bijverwarming", buh_zone_a: "Het water (of de stooklijn bij koud weer) gaat boven {buh} °C, waar de warmtepomp de bijverwarming nodig heeft. Verlaag het koude einde van de stooklijn zover de kamers warm blijven, zodat de warmtepomp het alleen blijft doen.",
      buh_lag_t: "De warmtepomp alleen haalt zijn doel niet", buh_lag_a: "Het water blijft onder zijn doel terwijl de compressor bijna op topsnelheid draait, en de bijverwarming helpt mee. Een warmere stooklijn laat de bijverwarming alleen meer werken: controleer het vermogen van de warmtepomp voor dit weer en de evenwichtstemperatuur van de bijverwarming.",
      lag_ok_t: "Het doel is hoger dan nodig", lag_ok_a: "Het water blijft onder zijn doel terwijl de kamer comfortabel is: de stooklijn kan omlaag zonder comfort te verliezen.",
      eff_low_t: "Rendement onder het datasheet", eff_low_a: "Lagere watertemperaturen, de juiste ΔT en minder starts verhogen de COP. Blijft de trend dalen, laat de unit dan nakijken (koudemiddel, warmtewisselaar).",
      dcm_high_t: "Kamer warm: DCM corrigeert dit", dcm_high_a: "DCM regelt de kamer en pauzeert de verwarming als het warm genoeg is. Je hoeft niets te doen. Blijft de kamer een hele dag te warm, bekijk dan de stooklijn.", dcm_low_t: "Kamer koel: DCM corrigeert dit", dcm_low_a: "DCM regelt de kamer en brengt haar terug naar het doel, ook na de nacht of warm water. Je hoeft niets te doen. Blijft de kamer een hele dag te koel, bekijk dan de stooklijn.", alt_dcm: "Het stooklijnadvies is {step} °C, maar DCM regelt de kamer: nu niets te doen.", dcm_ok: "DCM regelt de kamer. Je hoeft niets te doen.",
      curve_shape_t: "Controleer de stooklijninstellingen", curve_shape_a: "Het water wordt warmer als het buiten zachter wordt. Controleer of de verwarming weersafhankelijk draait en of de twee punten van de stooklijn niet verwisseld zijn.",
      lw_title: "Stooklijnadvies",
      lw_paused: "Advies gepauzeerd zolang {what} loopt: alleen verwarmingsperioden tellen.",
      lw_learning: "Je stooklijn wordt geleerd: {n} buitentemperatuurbanden over {spread} K; {need} K bereik is nodig om de helling te beoordelen.",
      lw_rising: "De gemeten stooklijn stijgt met de buitentemperatuur: controleer de stooklijninstellingen.",
      lw_flat: "Het water blijft rond {mild} °C, wat het weer ook doet (een vast setpoint): een weersafhankelijke stooklijn laat het bij zacht weer afkoelen en verhoogt de COP.", lw_flat_wd: "Het water blijft rond {mild} °C, wat het weer ook doet, al gebruikt de unit een weersafhankelijke stooklijn ({cw} ° bij {co} °, {mw} ° bij {mo} °). De instelling is dus niet de oorzaak: bij zacht weer kan de compressor vaak niet trager draaien.",
      lw_end_max: "Bij {t} °C geeft je stooklijn {end} °C, boven het maximum van de unit ({max} °C): verlaag het koude einde van de stooklijn.",
      lw_end_buh: "Bij {t} °C geeft je stooklijn {end} °C, boven {buh} °C waar de bijverwarming helpt: verlaag het koude einde van de stooklijn.",
      lw_shape_ok: "Je stooklijn geeft {end} °C bij {t} °C en {mild} °C bij 15 °C, binnen het bereik van de warmtepomp zelf.",
      lw_band_above: "Buiten {band} °C: het water liep op {lwt} °C, {d} K boven de trendlijn (warm water, een boost of een gewijzigd setpoint).",
      lw_band_below: "Buiten {band} °C: het water liep op {lwt} °C, {d} K onder de trendlijn.",
      lw_lower_mild: "Zacht weer ({out} °C): verlaag het zachte einde van de stooklijn met {step} °C, laat het koude einde staan.",
      lw_lower_cold: "Koud weer ({out} °C): verlaag het koude einde van de stooklijn met {step} °C, laat het zachte einde staan.",
      lw_lower_all: "Bij {out} °C: verschuif de hele stooklijn {step} °C omlaag.",
      lw_raise_mild: "Zacht weer ({out} °C): verhoog het zachte einde van de stooklijn met {step} °C, laat het koude einde staan.",
      lw_raise_cold: "Koud weer ({out} °C): verhoog het koude einde van de stooklijn met {step} °C, laat het zachte einde staan.",
      lw_raise_all: "Bij {out} °C: verschuif de hele stooklijn {step} °C omhoog.",
      lw_no_raise: "Verhoog de stooklijn niet: de unit haalt zijn huidige doel niet (zie Belangrijkste advies).",
      lw_lag: "Het water blijft {abs} K onder zijn doel: een andere stooklijn is pas te zien als de unit het doel haalt.",
      lw_min_output: "Het water loopt {abs} K boven zijn doel: het laagste vermogen van de unit ligt boven de vraag, een lagere stooklijn verandert dat niet.",
    },
    fr: {
      dx_title: "Conseil principal", dx_because: "Parce que", dx_more: "Aussi", dx_ok_t: "Tout va bien",
      dx_held: "En attente tant que le conseil principal ci-dessus n'est pas réglé :",
      alt_room_low: "La pièce est {abs} K sous sa consigne ({room} ° / {sp} °).",
      alt_room_high: "La pièce est {abs} K au-dessus de sa consigne ({room} ° / {sp} °).",
      alt_trim_lower: "Le conseil de loi d'eau va dans le même sens (eau {step} °C plus fraîche) : l'ajustement y amène l'eau pas à pas.",
      alt_trim_raise: "Le conseil de loi d'eau va dans le même sens (eau {step} °C plus chaude) : l'ajustement y amène l'eau pas à pas.",
      dx_ok_a: "Rien ne demande d'attention. Les contrôles continuent : eau, compresseur, débit, confort et rendement.",
      measure_t: "Vérifiez d'abord la mesure",
      measure_a: "Le COP est plus élevé que ce que la pompe à chaleur peut fournir, ou la chaleur entrante et sortante ne concordent pas. Vérifiez le capteur de débit et le compteur électrique (Configurer → Appareil) avant d'agir sur les contrôles de rendement ci-dessous.",
      no_flow_t: "Débit d'eau trop faible", no_flow_a: "Vérifiez la pompe, le filtre et les vannes fermées ; à faible débit l'unité se protège.",
      held_cold_t: "L'unité demande moins de chaleur que la pièce n'en a besoin", held_cold_a: "L'eau est {abs} K sous sa cible avec le compresseur à {pct} % de sa vitesse maximale : la pompe à chaleur a de la puissance en réserve et se retient. En général la consigne d'ambiance de l'unité est plus basse que la température voulue, ou la modulation d'ambiance baisse l'eau. Réglez d'abord la consigne d'ambiance de l'unité sur votre vraie cible ({sp} °) ; montez la loi d'eau de 1 °C seulement si la pièce reste fraîche un jour de plus.",
      warming_t: "La pièce est fraîche, l'eau chauffe encore", warming_a: "La pièce est à {room} ° pour une consigne de {sp} °, et l'eau monte encore vers sa cible (après un démarrage, un dégivrage, l'eau chaude ou une cible plus haute). Attendez qu'elle se stabilise avant de changer la loi d'eau.",
      capacity_t: "La pompe à chaleur ne suit pas",
      capacity_a: "La pièce reste sous la consigne alors que le compresseur tourne presque à sa vitesse maximale et que l'eau ne monte plus vers sa cible, ou que l'appoint aide. Une loi d'eau plus chaude n'aidera pas : vérifiez la puissance pour ce temps et les réglages de l'appoint.",
      curve_low_t: "Relevez la loi d'eau", curve_low_a: "Relevez la loi d'eau de {step} °C et attendez un jour avant l'étape suivante ; l'unité atteint sa cible, une cible plus chaude chauffe donc la pièce.",
      curve_high_t: "Baissez la loi d'eau", curve_high_a: "Baissez la loi d'eau de {step} °C et attendez un jour avant l'étape suivante : une eau plus fraîche augmente le COP et la pièce reste confortable.",
      trim_high_t: "Pièce chaude : {name} corrige", trim_high_a: "{name} pilote la température de l'eau : il baisse l'eau pas à pas et attend entre deux pas. Laissez la loi d'eau telle quelle. Ne la baissez à la main que si l'onglet Pilotage indique que l'ajustement est à sa limite depuis plus d'un jour.",
      trim_low_t: "Pièce fraîche : {name} corrige", trim_low_a: "{name} pilote la température de l'eau : il monte l'eau pas à pas et attend entre deux pas. Laissez la loi d'eau telle quelle. Ne la relevez à la main que si l'onglet Pilotage indique que l'ajustement est à sa limite depuis plus d'un jour.",
      room_warm_t: "La pièce est plus chaude que la consigne", room_warm_a: "La pièce est à {room} ° pour une consigne de {sp} °, mais le conseil de loi d'eau la garde pour l'instant (voir plus bas). Attendez : si la pièce reste aussi chaude un jour, baissez la loi d'eau de 1 °C.",
      room_cool_t: "La pièce est plus fraîche que la consigne", room_cool_a: "La pièce est à {room} ° pour une consigne de {sp} °, mais le conseil de loi d'eau la garde pour l'instant (voir plus bas). Attendez : si la pièce reste aussi fraîche un jour, relevez la loi d'eau de 1 °C.",
      cycling_t: "Trop de démarrages du compresseur", cycling_a: "La pompe à chaleur fournit à {out} °C plus que la maison ne demande. Baissez la loi d'eau pour le temps doux, ou augmentez l'hystérésis / le temps anti-cycle.",
      defrost_t: "Beaucoup de dégivrages", defrost_a: "Le dégivrage prend une grande part du temps de marche. Vérifiez que l'unité extérieure est dégagée (neige, feuilles, mur devant).",
      buh_t: "Appoint électrique utilisé", buh_a: "Gardez l'eau sous {buh} °C, où la pompe à chaleur travaille seule : vérifiez l'extrémité froide de la loi d'eau et les réglages de l'appoint (température d'équilibre).",
      buh_zone_t: "Eau dans la plage de l'appoint", buh_zone_a: "L'eau (ou la loi d'eau par temps froid) dépasse {buh} °C, où la pompe à chaleur a besoin de l'appoint. Baissez l'extrémité froide de la loi d'eau tant que les pièces restent chaudes, pour que la pompe à chaleur travaille seule.",
      buh_lag_t: "La pompe à chaleur seule n'atteint pas sa cible", buh_lag_a: "L'eau reste sous sa cible avec le compresseur presque à sa vitesse maximale, et l'appoint aide. Une loi d'eau plus chaude ne ferait que solliciter davantage l'appoint : vérifiez la puissance de la pompe à chaleur pour ce temps et la température d'équilibre de l'appoint.",
      lag_ok_t: "La cible est plus haute que nécessaire", lag_ok_a: "L'eau reste sous sa cible alors que la pièce est confortable : la loi d'eau peut baisser sans perte de confort.",
      eff_low_t: "Rendement sous la fiche technique", eff_low_a: "Une eau plus fraîche, le bon ΔT et moins de démarrages augmentent le COP. Si la tendance continue de baisser, faites contrôler l'unité (fluide, échangeur).",
      dcm_high_t: "Pièce chaude : DCM corrige", dcm_high_a: "DCM régule la pièce et met le chauffage en pause quand il fait assez chaud. Vous n'avez rien à faire. Si la pièce reste trop chaude une journée entière, regardez la loi d'eau.", dcm_low_t: "Pièce fraîche : DCM corrige", dcm_low_a: "DCM régule la pièce et la ramène à sa consigne, aussi après la nuit ou l'eau chaude. Vous n'avez rien à faire. Si la pièce reste trop fraîche une journée entière, regardez la loi d'eau.", alt_dcm: "Le conseil de loi d'eau est de {step} °C, mais DCM régule la pièce : rien à faire maintenant.", dcm_ok: "DCM régule la pièce. Vous n'avez rien à faire.",
      curve_shape_t: "Vérifiez les réglages de la loi d'eau", curve_shape_a: "L'eau devient plus chaude quand il fait plus doux dehors. Vérifiez que le chauffage suit la météo et que les deux points de la loi d'eau ne sont pas inversés.",
      lw_title: "Conseil loi d'eau",
      lw_paused: "Conseil en pause pendant {what} : seules les périodes de chauffage comptent.",
      lw_learning: "Apprentissage de votre loi d'eau : {n} plages extérieures sur {spread} K ; {need} K d'écart extérieur sont nécessaires pour juger la pente.",
      lw_rising: "La loi d'eau mesurée monte avec la température extérieure : vérifiez ses réglages.",
      lw_flat: "L'eau reste vers {mild} °C quel que soit le temps (consigne fixe) : une loi d'eau en fonction de la météo la laisse refroidir par temps doux et augmente le COP.", lw_flat_wd: "L'eau reste vers {mild} °C quel que soit le temps, bien que l'unité utilise une loi d'eau ({cw} ° à {co} °, {mw} ° à {mo} °). Le réglage n'est donc pas en cause : par temps doux, le compresseur ne peut souvent pas tourner plus lentement.",
      lw_end_max: "À {t} °C votre loi d'eau donne {end} °C, au-dessus du maximum de l'unité ({max} °C) : baissez l'extrémité froide de la loi d'eau.",
      lw_end_buh: "À {t} °C votre loi d'eau donne {end} °C, au-dessus de {buh} °C où l'appoint aide : baissez l'extrémité froide de la loi d'eau.",
      lw_shape_ok: "Votre loi d'eau donne {end} °C à {t} °C et {mild} °C à 15 °C, dans la plage de la pompe à chaleur seule.",
      lw_band_above: "Extérieur {band} °C : l'eau était à {lwt} °C, {d} K au-dessus de la droite de tendance (eau chaude sanitaire, boost ou consigne modifiée).",
      lw_band_below: "Extérieur {band} °C : l'eau était à {lwt} °C, {d} K sous la droite de tendance.",
      lw_lower_mild: "Temps doux ({out} °C) : baissez l'extrémité douce de la loi d'eau de {step} °C, gardez l'extrémité froide.",
      lw_lower_cold: "Temps froid ({out} °C) : baissez l'extrémité froide de la loi d'eau de {step} °C, gardez l'extrémité douce.",
      lw_lower_all: "À {out} °C : décalez toute la loi d'eau de {step} °C vers le bas.",
      lw_raise_mild: "Temps doux ({out} °C) : relevez l'extrémité douce de la loi d'eau de {step} °C, gardez l'extrémité froide.",
      lw_raise_cold: "Temps froid ({out} °C) : relevez l'extrémité froide de la loi d'eau de {step} °C, gardez l'extrémité douce.",
      lw_raise_all: "À {out} °C : décalez toute la loi d'eau de {step} °C vers le haut.",
      lw_no_raise: "Ne relevez pas la loi d'eau : l'unité n'atteint pas sa cible actuelle (voir Conseil principal).",
      lw_lag: "L'eau reste {abs} K sous sa cible : un changement de loi d'eau ne se verra que quand l'unité atteindra sa cible.",
      lw_min_output: "L'eau est {abs} K au-dessus de sa cible : la puissance minimale de l'unité dépasse le besoin, une loi d'eau plus basse n'y changera rien.",
    },
    it: {
      dx_title: "Consiglio principale", dx_because: "Perché", dx_more: "Inoltre", dx_ok_t: "Tutto bene",
      dx_held: "In attesa finché il consiglio principale qui sopra non è risolto:",
      alt_room_low: "La stanza è {abs} K sotto il suo setpoint ({room} ° / {sp} °).",
      alt_room_high: "La stanza è {abs} K sopra il suo setpoint ({room} ° / {sp} °).",
      alt_trim_lower: "Il consiglio sulla curva va nella stessa direzione (acqua più fresca di {step} °C): la regolazione ci porta l'acqua un passo alla volta.",
      alt_trim_raise: "Il consiglio sulla curva va nella stessa direzione (acqua più calda di {step} °C): la regolazione ci porta l'acqua un passo alla volta.",
      dx_ok_a: "Niente richiede attenzione. I controlli continuano: acqua, compressore, portata, comfort ed efficienza.",
      measure_t: "Controlla prima la misura",
      measure_a: "Il COP è più alto di quanto la pompa di calore possa fornire, oppure il calore in ingresso e in uscita non coincidono. Controlla il sensore di portata e il contatore elettrico (Configura → Dispositivo) prima di agire sui controlli di efficienza qui sotto.",
      no_flow_t: "Portata d'acqua troppo bassa", no_flow_a: "Controlla la pompa, il filtro e le valvole chiuse; con poca portata l'unità si protegge.",
      held_cold_t: "L'unità chiede meno calore di quanto serve alla stanza", held_cold_a: "L'acqua è {abs} K sotto il suo obiettivo con il compressore al {pct} % della velocità massima: la pompa di calore ha potenza in riserva e si trattiene. Di solito il setpoint ambiente dell'unità è più basso della temperatura voluta, oppure la modulazione ambiente abbassa l'acqua. Imposta prima il setpoint ambiente dell'unità sul tuo obiettivo reale ({sp} °); alza la curva di 1 °C solo se la stanza resta fresca per un altro giorno.",
      warming_t: "La stanza è fresca, l'acqua si sta ancora scaldando", warming_a: "La stanza è a {room} ° con un setpoint di {sp} °, e l'acqua sta ancora salendo verso l'obiettivo (dopo un avvio, uno sbrinamento, l'acqua calda o un obiettivo più alto). Aspetta che si stabilizzi prima di cambiare la curva.",
      capacity_t: "La pompa di calore non tiene il passo",
      capacity_a: "La stanza resta sotto il setpoint mentre il compressore gira quasi alla velocità massima e l'acqua non sale più verso l'obiettivo, oppure la resistenza ausiliaria aiuta. Una curva climatica più calda non aiuta: controlla la potenza per questo clima e le impostazioni della resistenza ausiliaria.",
      curve_low_t: "Alza la curva climatica", curve_low_a: "Alza la curva climatica di {step} °C e attendi un giorno prima del passo successivo; l'unità raggiunge il suo obiettivo, quindi un obiettivo più caldo scalda la stanza.",
      curve_high_t: "Abbassa la curva climatica", curve_high_a: "Abbassa la curva climatica di {step} °C e attendi un giorno prima del passo successivo: acqua più fresca alza il COP e la stanza resta confortevole.",
      trim_high_t: "Stanza calda: ci pensa {name}", trim_high_a: "{name} regola la temperatura dell'acqua: la abbassa un passo alla volta e attende tra i passi. Lascia la curva climatica com'è. Abbassala a mano solo quando la scheda Controllo dice che la regolazione è al suo limite da più di un giorno.",
      trim_low_t: "Stanza fresca: ci pensa {name}", trim_low_a: "{name} regola la temperatura dell'acqua: la alza un passo alla volta e attende tra i passi. Lascia la curva climatica com'è. Alzala a mano solo quando la scheda Controllo dice che la regolazione è al suo limite da più di un giorno.",
      room_warm_t: "La stanza è più calda del setpoint", room_warm_a: "La stanza è a {room} ° con un setpoint di {sp} °, ma il consiglio sulla curva la mantiene per ora (vedi sotto). Attendi: se la stanza resta così calda per un giorno, abbassa la curva di 1 °C.",
      room_cool_t: "La stanza è più fresca del setpoint", room_cool_a: "La stanza è a {room} ° con un setpoint di {sp} °, ma il consiglio sulla curva la mantiene per ora (vedi sotto). Attendi: se la stanza resta così fresca per un giorno, alza la curva di 1 °C.",
      cycling_t: "Troppi avvii del compressore", cycling_a: "A {out} °C la pompa di calore fornisce più di quanto la casa richieda. Abbassa la curva climatica per il clima mite, o aumenta l'isteresi / il tempo anti-ciclo.",
      defrost_t: "Molti sbrinamenti", defrost_a: "Lo sbrinamento prende una grande parte del tempo di funzionamento. Controlla che l'unità esterna sia libera (neve, foglie, muro davanti).",
      buh_t: "Resistenza ausiliaria in uso", buh_a: "Tieni l'acqua sotto {buh} °C, dove la pompa di calore lavora da sola: controlla l'estremo freddo della curva climatica e le impostazioni della resistenza ausiliaria (temperatura di equilibrio).",
      buh_zone_t: "Acqua nella fascia della resistenza ausiliaria", buh_zone_a: "L'acqua (o la curva climatica col freddo) supera {buh} °C, dove la pompa di calore ha bisogno della resistenza ausiliaria. Abbassa l'estremo freddo della curva finché le stanze restano calde, così la pompa di calore lavora da sola.",
      buh_lag_t: "La sola pompa di calore non raggiunge l'obiettivo", buh_lag_a: "L'acqua resta sotto il suo obiettivo con il compressore quasi alla velocità massima, e la resistenza ausiliaria aiuta. Una curva climatica più calda chiederebbe solo più resistenza: controlla la potenza della pompa di calore per questo clima e la temperatura di equilibrio della resistenza.",
      lag_ok_t: "L'obiettivo è più alto del necessario", lag_ok_a: "L'acqua resta sotto il suo obiettivo mentre la stanza è confortevole: la curva climatica può scendere senza perdere comfort.",
      eff_low_t: "Efficienza sotto la scheda tecnica", eff_low_a: "Acqua più fresca, il giusto ΔT e meno avvii alzano il COP. Se la tendenza continua a scendere, fai controllare l'unità (refrigerante, scambiatore).",
      dcm_high_t: "Stanza calda: DCM corregge", dcm_high_a: "DCM regola la stanza e mette in pausa il riscaldamento quando è abbastanza calda. Non devi fare nulla. Se la stanza resta troppo calda per un giorno intero, guarda la curva climatica.", dcm_low_t: "Stanza fresca: DCM corregge", dcm_low_a: "DCM regola la stanza e la riporta all'obiettivo, anche dopo la notte o l'acqua calda. Non devi fare nulla. Se la stanza resta troppo fresca per un giorno intero, guarda la curva climatica.", alt_dcm: "Il consiglio sulla curva è di {step} °C, ma DCM regola la stanza: ora non c'è nulla da fare.", dcm_ok: "DCM regola la stanza. Non devi fare nulla.",
      curve_shape_t: "Controlla le impostazioni della curva climatica", curve_shape_a: "L'acqua diventa più calda quando fuori è più mite. Controlla che il riscaldamento segua il meteo e che i due punti della curva climatica non siano invertiti.",
      lw_title: "Consiglio curva climatica",
      lw_paused: "Consiglio in pausa durante {what}: contano solo i periodi di riscaldamento.",
      lw_learning: "Apprendimento della tua curva climatica: {n} fasce esterne su {spread} K; servono {need} K di escursione esterna per giudicare la pendenza.",
      lw_rising: "La curva climatica misurata sale con la temperatura esterna: controlla le sue impostazioni.",
      lw_flat: "L'acqua resta intorno a {mild} °C con qualsiasi clima (setpoint fisso): una curva climatica in base al meteo la lascia raffreddare con clima mite e alza il COP.", lw_flat_wd: "L'acqua resta intorno a {mild} °C con qualsiasi clima, anche se l'unità usa una curva climatica ({cw} ° a {co} °, {mw} ° a {mo} °). L'impostazione quindi non è la causa: con clima mite il compressore spesso non può girare più lentamente.",
      lw_end_max: "A {t} °C la tua curva climatica dà {end} °C, sopra il massimo dell'unità ({max} °C): abbassa l'estremo freddo della curva.",
      lw_end_buh: "A {t} °C la tua curva climatica dà {end} °C, sopra {buh} °C dove aiuta la resistenza ausiliaria: abbassa l'estremo freddo della curva.",
      lw_shape_ok: "La tua curva climatica dà {end} °C a {t} °C e {mild} °C a 15 °C, nel campo della sola pompa di calore.",
      lw_band_above: "Esterna {band} °C: l'acqua era a {lwt} °C, {d} K sopra la retta di tendenza (acqua calda sanitaria, boost o setpoint modificato).",
      lw_band_below: "Esterna {band} °C: l'acqua era a {lwt} °C, {d} K sotto la retta di tendenza.",
      lw_lower_mild: "Clima mite ({out} °C): abbassa l'estremo mite della curva climatica di {step} °C, mantieni l'estremo freddo.",
      lw_lower_cold: "Clima freddo ({out} °C): abbassa l'estremo freddo della curva climatica di {step} °C, mantieni l'estremo mite.",
      lw_lower_all: "A {out} °C: sposta tutta la curva climatica di {step} °C verso il basso.",
      lw_raise_mild: "Clima mite ({out} °C): alza l'estremo mite della curva climatica di {step} °C, mantieni l'estremo freddo.",
      lw_raise_cold: "Clima freddo ({out} °C): alza l'estremo freddo della curva climatica di {step} °C, mantieni l'estremo mite.",
      lw_raise_all: "A {out} °C: sposta tutta la curva climatica di {step} °C verso l'alto.",
      lw_no_raise: "Non alzare la curva climatica: l'unità non raggiunge il suo obiettivo attuale (vedi Consiglio principale).",
      lw_lag: "L'acqua resta {abs} K sotto il suo obiettivo: una modifica della curva si vedrà solo quando l'unità raggiungerà l'obiettivo.",
      lw_min_output: "L'acqua è {abs} K sopra il suo obiettivo: la potenza minima dell'unità supera il fabbisogno, una curva più bassa non cambierà nulla.",
    },
  };
  /* what is running when the advice pauses */
  const WHAT = {
    pl: { dhw_active: "ciepła woda", buh_active: "grzałka wspomagająca" },
    de: { dhw_active: "Warmwasserbereitung", buh_active: "Heizstab" }, en: { dhw_active: "hot water", buh_active: "the backup heater" },
    nl: { dhw_active: "warm water", buh_active: "de bijverwarming" },
    fr: { dhw_active: "l'eau chaude", buh_active: "l'appoint électrique" },
    it: { dhw_active: "l'acqua calda", buh_active: "la resistenza ausiliaria" },
  };

  /* the integration's own curve advice waits while the main advice says a
     curve change will not help (or the measurement is in doubt) */
  const HOLDS = ["measure", "capacity", "buh_lag"];
  const held = (a) => !!(a.dx && a.dx.head && HOLDS.includes(a.dx.head.id) && a.advice && /^ad_(raise|lower)/.test(a.advice.k));

  Object.assign(P, { diagnose: { diagnose, lwtAdvice, rules, held, T, WHAT, COP_KEYS, HOLDS } });
  if (window.__dcmEffBoot) window.__dcmEffBoot();
})();
