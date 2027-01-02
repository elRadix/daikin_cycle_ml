/*
 * Daikin Cycle ML — Planner card: the Hot water tab (#652 phase 3, on the
 * #651 tank measurement). Part of custom:daikin-planner-card (see
 * daikin-planner-card.js). Pure functions, no DOM: tested under Node.
 *
 * Everything comes from the integration's dhw_usage sensor: today's draws
 * and standing loss (#651 phase 1), the weekly pattern (phase 2), the tank
 * temperature advice (phase 3) and the reheats judged with the next boost
 * (#642). Today's tank curve is the plan sensor's tank series. Texts are
 * built here in the card's language from the numbers, never copied from
 * the server's text.
 */
(function () {
  "use strict";

  const P = (window.DaikinPlannerCardParts = window.DaikinPlannerCardParts || {});
  /* #1585: a draw no reheat has measured yet */
  const PROVISIONAL = {
    en: ["provisional", "Provisional: the sensor in the tank sees that you use hot water, not how much. The next reheat measures the real amount."],
    pl: ["wstępnie", "Wstępnie: czujnik w zasobniku widzi, że używasz ciepłej wody, ale nie ile. Rzeczywistą ilość zmierzy następne dogrzewanie."],
    nl: ["voorlopig", "Voorlopig: de sensor in de boiler ziet dát je warm water gebruikt, niet hoeveel. Bij de volgende opwarming meet DCM de echte hoeveelheid."],
    fr: ["provisoire", "Provisoire : la sonde du ballon voit que vous utilisez de l’eau chaude, pas combien. Le prochain réchauffage mesure la quantité réelle."],
    it: ["provvisorio", "Provvisorio: la sonda del serbatoio vede che usi acqua calda, non quanta. Il prossimo riscaldamento misura la quantità reale."],
    de: ["vorläufig", "Vorläufig: Der Fühler im Speicher sieht, dass du Warmwasser nutzt, nicht wie viel. Die nächste Aufheizung misst die echte Menge."],
  };
  const DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
  const SLOTS = 48;
  const PURPLE = "#8E24AA";

  function weekdayNames(lang) {
    let f;
    try { f = new Intl.DateTimeFormat(lang, { weekday: "short", timeZone: "UTC" }); }
    catch (e) { f = new Intl.DateTimeFormat("en", { weekday: "short", timeZone: "UTC" }); }
    /* 2024-01-01 was a Monday */
    return DAYS.map((_, i) => f.format(new Date(Date.UTC(2024, 0, 1 + i))).replace(/\.$/, ""));
  }

  function heatmap(profile) {
    const w = (profile && profile.weekdays) || {};
    let max = 0;
    const rows = DAYS.map((d) => {
      const day = w[d] || null;
      const cells = new Array(SLOTS).fill(null);
      for (const s of (day && day.slots) || []) {
        const i = P.model.num(s.slot), p = P.model.num(s.p);
        if (i !== null && i >= 0 && i < SLOTS && p !== null) {
          cells[i] = { p, kwh: P.model.num(s.kwh_draw), time: s.time };
          max = Math.max(max, p);
        }
      }
      return { day: d, cells, kwh: day ? P.model.num(day.kwh_day) : null, conf: day ? day.confidence : null };
    });
    return { rows, max };
  }

  function adviceText(sa, T, lang, days) {
    if (!sa || P.model.num(sa.needed_c) === null) return null;
    const f = P.model.fill, w = sa.worst || {};
    const dayName = (d) => days[DAYS.indexOf(d)] || d || "";
    const limited = sa.reason === "insufficient_capacity" && P.model.num(sa.hp_max_tank_c) !== null;
    let s = limited ? f(T.capacity, { cap: Number(sa.hp_max_tank_c).toLocaleString(lang) }) : f(T.need, { need: sa.needed_c, day: dayName(w.weekday), time: w.time || "" });
    const adv = limited ? {} : sa.advice || {};
    if (adv.kind === "lower") {
      s += " " + f(T.lower, { from: adv.from_c, to: adv.setpoint_c, kwh: P.model.num(adv.kwh_week) === null ? "—" : Number(adv.kwh_week).toFixed(1) });
      if (P.model.num(adv.eur_month) !== null) s += " " + f(T.per_month, { eur: Number(adv.eur_month).toFixed(2) });
    } else if (adv.kind === "raise") {
      s += " " + f(T.raise, { from: adv.from_c, to: adv.setpoint_c });
    } else if (sa.reason === "setpoint_ok") {
      s += " " + T.fits;
    }
    for (const r of (sa.late_reheats || []).slice(0, 1)) {
      s += " " + f(T.late, { reheat: r.reheat, h: r.hours, time: r.time, day: dayName(r.weekday) });
    }
    return s;
  }

  /* beta.2: the active Onecta hot-water schedule (7 rows, one bar per day) and the
     hot-water writes of blueprints in the last 7 days, placed on their weekday and time */
  const ACT_CLS = (a) => (typeof a === "number" ? "num" : ["comfort", "on", "heating", "powerful", "boost"].includes(a) ? "comfort"
    : a === "eco" ? "eco" : "off");
  function weekdayOf(hass, ts) {
    const tz = hass && hass.config && hass.config.time_zone;
    let f;
    try { f = new Intl.DateTimeFormat("en-US", { weekday: "long", timeZone: tz || undefined }); }
    catch (e) { f = new Intl.DateTimeFormat("en-US", { weekday: "long" }); }
    return f.format(new Date(ts * 1000)).toLowerCase();
  }
  const secOf = (hm) => { const m = /^(\d{1,2}):(\d{2})/.exec(String(hm || "")); return m ? Number(m[1]) * 3600 + Number(m[2]) * 60 : null; };
  function scheduleModel(hass, a, T, lang, hhmm) {
    const cur = (a.schedule || {}).current || null;
    const changes = (Array.isArray(a.blueprint_changes) ? a.blueprint_changes : []).filter((c) => c && P.model.num(c.ts) !== null);
    const today = weekdayOf(hass, Date.now() / 1000);
    let rows = null;
    if (cur && cur.days) {
      /* the action in force at 00:00 is the last one of the day before */
      const last = (d) => { const xs = cur.days[d] || []; return xs.length ? xs[xs.length - 1].action : null; };
      rows = DAYS.map((d, i) => {
        const xs = (cur.days[d] || []).map((x) => ({ s: secOf(x.time), a: x.action, time: x.time })).filter((x) => x.s !== null);
        const segs = [];
        let from = 0, act = last(DAYS[(i + 6) % 7]);
        for (const x of xs) { if (x.s > from && act !== null) segs.push({ s: from, e: x.s, a: act }); from = x.s; act = x.a; }
        if (act !== null && from < 86400) segs.push({ s: from, e: 86400, a: act });
        return { day: d, segs, today: d === today };
      });
    }
    const label = (v) => (typeof v === "number" ? v + " °C" : (T.act[v] || v || "—"));
    const bp = changes.map((c) => {
      const ts = Number(c.ts), wd = weekdayOf(hass, ts);
      return { ts, day: wd, s: secOf(hhmm(ts)), time: hhmm(ts), name: (T.bp_names || {})[c.blueprint] || c.blueprint || c.automation || "",
        kind: (T.bp_kind || {})[c.kind] || c.kind || "", chg: c.old === undefined && c.new === undefined ? "" : `${label(c.old)} → ${label(c.new)}`,
        held: !!c.held, reason: c.reason || "" };
    });
    return { cur, rows, bp, label, src: (a.schedule || {}).source || null, err: (a.schedule || {}).error || null };
  }

  /* the Hot water tab's model, or null when no tank reports */
  const COMFORT_STATUSES = new Set(["enough", "low", "learning", "unavailable"]);
  const ADVICE_MAX_AGE_S = 300;
  const RESERVE_LEVELS = new Set(["low", "medium", "high"]);

  // Raw Celsius controls hue, while the independent reserve band controls height.
  const TEMP_COLORS = [[10, [38, 117, 246]], [25, [14, 163, 181]], [42, [227, 151, 35]], [60, [224, 56, 70]]];
  function tankColor(celsius) {
    if (celsius === null) return null;
    const t = Math.max(10, Math.min(60, celsius));
    const i = TEMP_COLORS.findIndex(([edge], index) => index > 0 && t <= edge);
    const [lo, cold] = TEMP_COLORS[i - 1], [hi, warm] = TEMP_COLORS[i];
    const scale = (t - lo) / (hi - lo);
    return `rgb(${cold.map((channel, n) => Math.round(channel + scale * (warm[n] - channel))).join(", ")})`;
  }

  function comfortAdvice(st, labels, hass, lang, now = Date.now() / 1000) {
    const plan = st && st.attributes && st.attributes.comfort_plan;
    if (!plan || plan.mode !== "advice" || plan.estimated !== true || !COMFORT_STATUSES.has(plan.status)) return null;
    const timestamp = (v) => typeof v === "number" && Number.isFinite(v) && v > 0 && v <= 8.64e12 ? v : null;
    const asOf = timestamp(plan.as_of), sample = timestamp(plan.tank_sample_ts);
    const maxAge = typeof plan.freshness_s === "number" && Number.isFinite(plan.freshness_s) && plan.freshness_s > 0
      ? Math.min(ADVICE_MAX_AGE_S, plan.freshness_s) : ADVICE_MAX_AGE_S;
    const fresh = (ts) => ts !== null && ts <= now && now - ts <= maxAge;
    const sourceAvailable = !["unknown", "unavailable"].includes(st.state) && st.attributes.restored !== true;
    const connected = hass.connected !== false;
    const stale = !connected || !sourceAvailable || !fresh(asOf) || !fresh(sample);
    const until = timestamp(plan.until_ts);
    const status = stale ? "unavailable" : plan.status;
    const reason = stale ? "tank_stale" : plan.reason;
    const words = (group, key) => Object.hasOwn(group, key) ? group[key] : null;
    let formatter, offsetFormatter;
    const opts = { weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" };
    const tz = hass.config && hass.config.time_zone;
    try {
      formatter = new Intl.DateTimeFormat(lang, {...opts, timeZone: tz});
      offsetFormatter = new Intl.DateTimeFormat(lang, {...opts, timeZone: tz, timeZoneName: "shortOffset"});
    } catch (e) { formatter = new Intl.DateTimeFormat(lang, opts); }
    const local = (ts) => formatter.format(new Date(ts * 1000));
    const when = (v) => {
      const wall = local(v);
      const repeated = [1800, 3600, 7200].some((d) => local(v - d) === wall || local(v + d) === wall);
      return repeated && offsetFormatter ? offsetFormatter.format(new Date(v * 1000)) : wall;
    };
    const choice = plan.learned_window;
    const drawAt = timestamp(st.attributes.learning_v2?.next?.ts);
    const learned = status === "enough" && choice && !choice.hold_only && fresh(timestamp(choice.as_of))
      && timestamp(choice.start_ts) >= now && timestamp(choice.draw_ts) > choice.start_ts
      && [choice.target_c, choice.demand_kwh, choice.reserve_kwh, choice.cop, choice.compared,
          choice.solar_kwh, choice.estimated_kwh].every(Number.isFinite);
    const suggestion = learned ? choice : plan.next, start = timestamp(suggestion && suggestion.start_ts);
    const why = suggestion && words(labels.planReason, suggestion.reason);
    const fallback = !learned && suggestion && (suggestion.reason === "schedule" || suggestion.reason === "fallback");
    const actionableStatus = status === "enough" || status === "low";
    // Low is a forecast here: the tank is at its setting now, so say when it may run short.
    const full = status === "low" && until !== null && until > now
      && ["after_use", "schedule"].includes(plan.next?.reason);
    const reasonText = full ? P.model.fill(labels.shortLater, {time: when(until)}) : words(labels.reason, reason);
    // A weak model can explain a known schedule, never a new reheat time.
    const immediate = status === "low" && suggestion && suggestion.reason === "reserve" && start === asOf;
    const showNext = !stale && start !== null && (start >= now || immediate) && why && (actionableStatus || fallback);
    const target = showNext && typeof suggestion.target_c === "number" && Number.isFinite(suggestion.target_c)
      ? suggestion.target_c : null;
    const temp = (v) => typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= 90 ? v : null;
    const fahrenheit = hass.config && hass.config.unit_system && hass.config.unit_system.temperature === "°F";
    const temperature = (v, minimumFractionDigits = 1) => v === null ? null : new Intl.NumberFormat(lang, {
      minimumFractionDigits, maximumFractionDigits: 1,
    }).format(fahrenheit ? v * 1.8 + 32 : v) + (fahrenheit ? " °F" : " °C");
    const metric = (n) => n.toLocaleString(lang, { maximumFractionDigits: 2 });
    const week = !stale && Array.isArray(plan.learned_week) && !st.attributes.pause_reason
      ? plan.learned_week.filter(row => row && timestamp(row.reheat_ts) >= now).map(row => {
        const live = learned && choice.reheat_ts === row.reheat_ts;
        const goal = live ? choice.target_c : row.target_c;
        const cap = st.attributes.hp_max_tank_c;
        const valid = Number.isFinite(goal) && Number.isFinite(cap) && goal >= 45 && goal <= Math.min(cap, 60);
        return {day: row.reheat_day, reheat: row.reheat, goal: valid ? goal : null, time: when(live ? choice.start_ts : row.reheat_ts),
          target: valid ? temperature(goal, 0) : labels.schedule,
          draw: valid && timestamp(row.draw_ts) > row.reheat_ts ? when(row.draw_ts) : "—"};
      }) : [];
    const detail = learned ? [
      P.model.fill(labels.learnedDraw, {draw: when(choice.draw_ts), demand: metric(choice.demand_kwh), reserve: metric(choice.reserve_kwh)}),
      P.model.fill(labels.learnedOptions, {count: choice.compared, cop: metric(choice.cop), pv: metric(choice.solar_kwh), energy: metric(choice.estimated_kwh)})
    ] : [];
    const later = learned && choice.later_block;
    if (later && timestamp(later.start_ts) > choice.start_ts && later.start_ts < choice.draw_ts && temp(later.target_c) !== null)
      detail.push(P.model.fill(labels.learnedLater, {time: when(later.start_ts), target: temperature(later.target_c, 0)}));
    const tankC = !stale && fresh(sample) ? temp(plan.tank_c) : null;
    const tankTemperature = temperature(tankC);
    const companion = plan.second_probe_display;
    const secondAt = timestamp(companion && companion.reported_ts);
    const secondC = sourceAvailable && secondAt !== null && secondAt <= now ? temp(companion.temp_c) : null;
    const secondProbe = companion && typeof companion === "object" ? {
      temperature: temperature(secondC), celsius: secondC,
      time: secondC !== null ? when(secondAt) : null,
      current: connected && secondC !== null && fresh(secondAt),
      showLayout: plan.tank_layout_r8t_upper === true,
    } : null;
    const reserveLevel = tankC !== null && RESERVE_LEVELS.has(plan.reserve_level) ? plan.reserve_level : null;
    // History is displayed separately; never make it actionable or mark it live.
    const observed = plan.last_observation || {ts: sample, temp_c: plan.tank_c, reserve_level: plan.reserve_level};
    const observedAt = timestamp(observed.ts), lastC = temp(observed.temp_c);
    const history = tankTemperature === null && observedAt !== null && observedAt <= now && lastC !== null
      ? {ts: observedAt, time: when(observedAt), temperature: temperature(lastC),
        reserveLevel: RESERVE_LEVELS.has(observed.reserve_level) ? observed.reserve_level : null} : null;
    const short = (v) => temp(v) === null ? null : temperature(temp(v), 0).replace(/ °[CF]$/, "°");
    const scheduled = plan.scheduled_reheat || {};
    const scheduledAt = timestamp(scheduled.start_ts), scheduledAsOf = timestamp(scheduled.as_of);
    const scheduleExpiry = scheduledAsOf === null ? null : scheduledAsOf + 6 * 3600;
    const normal = connected && sourceAvailable && scheduledAt !== null && scheduledAt > now && scheduledAsOf !== null && scheduledAsOf <= now
      && now < scheduleExpiry ? {start: scheduledAt, time: when(scheduledAt),
        target: temperature(temp(scheduled.target_c)), short: short(scheduled.target_c), fallback: true} : null;
    // #2039: an Eco run before the next full run is the next one the user gets.
    const warm = st.attributes.week_plan?.next_eco || {}, ecoAt = timestamp(warm.start_ts), ecoAsOf = timestamp(warm.as_of);
    const eco = connected && sourceAvailable && ecoAt !== null && ecoAt > now && ecoAsOf !== null && ecoAsOf <= now && now < ecoAsOf + 6 * 3600
      && (!normal || ecoAt < normal.start) ? {start: ecoAt, time: when(ecoAt), short: short(warm.target_c), eco: true} : null;
    // A native setpoint event does not imply a run duration. Retain an
    // overlapping window only when the schedule source reports both bounds.
    const scheduledEnd = timestamp(scheduled.end_ts);
    const normalWindow = connected && sourceAvailable && scheduledAt !== null && scheduledEnd !== null && scheduledEnd > scheduledAt
      && scheduledEnd > now && scheduledAsOf !== null && scheduledAsOf <= now && now < scheduleExpiry
      ? {start: scheduledAt, end: scheduledEnd} : null;
    const adviceExpiry = !stale ? Math.min(asOf, sample) + maxAge : null;
    // The companion probe can age out before the primary measurement.
    const expiry = Math.min(adviceExpiry ?? Infinity, secondProbe?.current ? secondAt + maxAge : Infinity,
      normal ? Math.min(normal.start, scheduleExpiry) : Infinity, eco ? Math.min(eco.start, ecoAsOf + 6 * 3600) : Infinity,
      normalWindow ? Math.min(normalWindow.end, scheduleExpiry) : Infinity);
    const expires = Number.isFinite(expiry) ? expiry : null;
    return {
      nextDraw: !stale && drawAt > now ? when(drawAt) : null,
      decision: reasonText && reason !== "reserve_sufficient" ? reasonText
        : words(labels.planReason, choice?.reason) || why || labels.noNext,
      week, status, mode: "advice", estimated: true, reason: reasonText,
      heating: tankC !== null && plan.heating === true,
      activity: tankC !== null && typeof plan.heating === "boolean" ? plan.heating : null,
      tankC, tankTemperature, secondProbe, reserveLevel, thermalColor: tankColor(tankC), history, normal, eco, normalWindow, expires,
      title: history ? labels.lastReadingTitle : full ? labels.fullTitle : labels.status[status], badge: labels.advice, explanation: labels.explanation,
      until: status === "enough" && until !== null && until >= now
        ? { ts: until, text: P.model.fill(labels.until, { time: when(until) }) } : null,
      next: showNext ? {
        planWindow: learned ? {day: choice.reheat_day, time: choice.reheat, target} : null,
        start, time: immediate ? labels.now : when(start), target,
        targetText: target === null ? null : P.model.fill(labels.target, { temp: temperature(target, 0) }),
        reason: why, fallback, detail,
      } : null,
      noNext: stale || !showNext ? labels.noNext : null,
      labels: { next: labels.next, measured: labels.measured, estimated: labels.estimated },
    };
  }

  function model(hass, ids, T0, lang, hhmm, tl) {
    const st = ids.dhw_usage && hass.states[ids.dhw_usage];
    if (!st) return null;
    const a = st.attributes || {}, num = P.model.num, f = P.model.fill, T = T0.w;
    if (a.reason === "no_tank" || (num(a.tank_c) === null && !a.profile)) return null;
    const fmt = (v, d) => (num(v) === null ? T0.none : Number(v).toLocaleString(lang, { minimumFractionDigits: d, maximumFractionDigits: d }));
    const sourceAvailable = hass.connected !== false && st.state !== "unavailable";
    const sa = sourceAvailable ? a.setpoint_advice || null : null, sched = sourceAvailable ? a.schedule || {} : {}, prof = a.profile || null;
    const days = weekdayNames(lang);
    const sp = sa ? num(sa.setpoint_c) : null;
    const prov = PROVISIONAL[lang] || PROVISIONAL.en;
    const tiles = [
      { k: T.tank_now, v: !sourceAvailable || num(a.tank_c) === null ? T0.none : fmt(a.tank_c, 1) + " °C",
        sub: sp === null ? null : f(T.setpoint, { sp: fmt(sp, 0), src: T.src[sa.setpoint_source] || "" }) },
      { k: T.drawn, v: num(a.kwh_drawn ?? st.state) === null ? T0.none : fmt(a.kwh_drawn ?? st.state, 2) + " kWh",
        sub: f(num(a.draws_today) === 1 ? T.draws_1 : T.draws_n, { n: num(a.draws_today) || 0, l: num(a.litres_40_today) || 0 }) + (num(a.draws_provisional) > 0 ? ` (${prov[0]})` : "") },
      { k: T.loss, v: num(a.standing_loss_k_per_h) === null ? T0.none : fmt(a.standing_loss_k_per_h, 2) + " K/h",
        sub: num(a.standing_loss_kwh_day) === null ? null : f(T.per_day, { kwh: fmt(a.standing_loss_kwh_day, 2) }) },
      { k: T.needed, v: sa && sa.reason !== "insufficient_capacity" && num(sa.needed_c) !== null ? fmt(sa.needed_c, 0) + " °C" : T0.none,
        sub: sa && sa.advice ? T.kind[sa.advice.kind]
          : (sa ? T.kind[sa.reason === "setpoint_ok" ? "ok" : sa.reason] || null : null) },
    ];
    /* beta.2: the move (default of Smart hot water) when there is one, else the extra boost */
    const mp = sched.move_plan || {}, bp = sched.boost_plan || {};
    const plan = mp.boost ? mp : bp, b = plan.boost || null;
    const heatTo = b && num(b.target_c) !== null ? f(T.heat_to, { c: fmt(b.target_c, 0) }) : "";
    const next = b ? { title: f(b.kind === "move" ? T.move : T.boost, { start: b.start, reheat: b.reheat }) + heatTo,
      why: f(T.boost_why, { t: fmt(b.t_out, 0), cop: fmt(b.cop, 1), rt: fmt(b.reheat_t_out, 0), rcop: fmt(b.reheat_cop, 1), kwh: fmt(b.saving_kwh, 1) }) }
      : { title: T.no_boost, why: T.boost_reason[plan.reason] || T.boost_reason.none };
    /* #652: the next reheat and its target (the setpoint) */
    const nr = plan.next_reheat || bp.next_reheat || null;
    /* a planned move: the next reheat is the moved one, to the plan's temperature */
    const mvd = b && b.kind === "move" && nr && nr.time === b.reheat;
    const rsp = mvd && num(b.target_c) !== null ? b.target_c : sp;
    const reheat = nr && nr.time ? f(T.reheat_to, { time: mvd ? b.start : nr.time, sp: rsp === null ? T0.none : fmt(rsp, 0) }) : null;
    const leg = sched.legionella || null;
    const notes = [];
    if (leg && leg.status === "overdue") notes.push({ cls: "warn", text: num(leg.days_since) === null ? T.leg.never : f(T.leg.overdue, { d: fmt(leg.days_since, 0) }) });
    else if (leg && leg.status === "ok") notes.push({ cls: "", text: f(T.leg.ok, { d: fmt(leg.days_since, 1) }) });
    else if (leg && leg.status === "off") notes.push({ cls: "warn", text: T.leg.off });
    const learning = !prof || !prof.ready ? f(T.learning, { n: prof ? prof.days || 0 : 0, need: 7 }) : null;   /* #672: under Weekly pattern */
    const draws = (Array.isArray(a.draws) ? a.draws : []).map((d) => ({ ts: num(d.onset_ts) || num(d.ts), k: num(d.k),
      kwh: num(d.kwh), l: num(d.litres_40), open: num(a.draws_provisional) > 0 && d.measured !== true })).filter((d) => d.ts !== null);
    return {
      T, lang, tiles, provisional: prov[1], next, notes, learning, days, data: a, drawEnergy: num(a.kwh_drawn ?? st.state), hm: heatmap(prof), ready: !!(prof && prof.ready),
      advice: adviceText(sa, T, lang, days),
      draws: draws.map((d) => Object.assign(d, { time: hhmm(d.ts), x: tl && tl.start !== null ? tl.x(d.ts) : null })),
      tank: tl ? tl.tank : [], tankPlan: tl ? tl.tankPlan : [], nowX: tl ? tl.nowX : null, fmt, reheat, leg: !!leg,
      sch: scheduleModel(hass, sourceAvailable ? a : {...a, schedule: null}, T, lang, hhmm),
      planned: !!(P.besttime && P.besttime.view(sched.move_plan, lang)),
      bestTime: P.besttime ? (narrow) => P.besttime.render(hass.connected === false || st.state === "unavailable" ? null : sched.move_plan, lang, hass, narrow, a.solar_runs) : () => "",   /* #1581 */
    };
  }

  /* ---------- HTML ---------- */

  function tankSvg(w, labels, compact = false, secondary = false) {
    const esc = P.model.esc, W = compact ? 320 : 640, L = 34, PW = W - L - 8, H = 96, y0 = 8, h = 60;
    if (w.tank.length < 2) return "";
    const v = w.tank.concat(w.tankPlan || []).map((p) => p.v), lo = Math.floor(Math.min(...v) - 1), hi = Math.ceil(Math.max(...v) + 1), span = hi - lo || 1;
    const X = (fx) => L + fx * PW, Y = (t) => y0 + h - ((t - lo) / span) * h;
    let s = `<svg class="tl wt" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(w.T.curve)}">`
      + `<rect class="bg" x="${L}" y="${y0}" width="${PW}" height="${h}" rx="3"/>`
      + `<text class="sc" x="2" y="${y0 + 8}">${hi}°</text><text class="sc" x="2" y="${y0 + h}">${lo}°</text>`;
    for (let i = 0; i <= 24; i += 6) {
      const x = X(i / 24).toFixed(1);
      s += `<line class="gl" x1="${x}" y1="${y0}" x2="${x}" y2="${y0 + h}"/>` + (i < 24 && labels[i] ? `<text class="ax" x="${x}" y="${H - 4}">${esc(labels[i])}</text>` : "");
    }
    const trace = w.tank.map((p, i) => {
      const connected = i > 0 && (!secondary || p.ts - w.tank[i - 1].ts <= 90 * 60);
      return (connected ? "L" : "M") + X(p.x).toFixed(1) + " " + Y(p.v).toFixed(1);
    }).join("");
    s += `<path class="tank-recorded" d="${trace}" fill="none" stroke="${secondary ? "var(--primary-text-color)" : PURPLE}" stroke-width="${secondary ? 2.8 : 2}" stroke-linejoin="round"/>`;
    if (secondary) for (const p of w.tank) {
      s += `<circle class="tank-observation" cx="${X(p.x).toFixed(1)}" cy="${Y(p.v).toFixed(1)}" r="2" fill="var(--primary-text-color)"/>`;
    }
    /* #672: the modelled tank after now, dashed (measured before it is solid) */
    const fut = (w.tankPlan || []).slice();
    if (fut.length) fut.unshift(w.tank[w.tank.length - 1]);
    if (fut.length > 1) s += `<path d="${fut.map((p, i) => (i ? "L" : "M") + X(p.x).toFixed(1) + " " + Y(p.v).toFixed(1)).join("")}" fill="none" stroke="${PURPLE}" stroke-width="2" stroke-dasharray="5 3" opacity=".85"/>`;
    for (const d of w.draws) {
      if (d.x === null) continue;
      const x = X(d.x);
      s += `<path d="M${x.toFixed(1)} ${y0 + h + 2}l-4 7h8z" fill="#0097E0"><title>${esc(d.time + " · " + (d.l === null ? "" : d.l + " L"))}</title></path>`;
    }
    if (w.nowX !== null && w.nowX > 0 && w.nowX < 1) s += `<line class="now" x1="${X(w.nowX).toFixed(1)}" y1="${y0}" x2="${X(w.nowX).toFixed(1)}" y2="${y0 + h}"/>`;
    return s + "</svg>";
  }

  function heatSvg(w, narrow) {
    const esc = P.model.esc, W = narrow ? 340 : 640, L = 40, R = 52, PW = W - L - R, ch = 15, H = 7 * ch + 20, cw = PW / SLOTS;
    let s = `<svg class="tl wh" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(w.T.week)}">`;
    w.hm.rows.forEach((r, j) => {
      const y = 2 + j * ch;
      s += `<text class="ln" x="2" y="${y + 11}">${esc(w.days[j])}</text>`
        + `<rect class="bg" x="${L}" y="${y}" width="${PW}" height="${ch - 2}" rx="2"/>`;
      r.cells.forEach((c, i) => {
        if (!c || c.p <= 0) return;
        const op = (0.18 + 0.82 * (c.p / (w.hm.max || 1))).toFixed(2);
        s += `<rect x="${(L + i * cw + 0.4).toFixed(1)}" y="${y}" width="${Math.max(1, cw - 0.8).toFixed(1)}" height="${ch - 2}" rx="1.5" fill="${PURPLE}" opacity="${op}">`
          + `<title>${esc(w.days[j] + " " + c.time + " · " + Math.round(c.p * 100) + " %" + (c.kwh === null ? "" : " · " + c.kwh + " kWh"))}</title></rect>`;
      });
      if (r.kwh !== null) s += `<text class="sc" x="${W - R + 4}" y="${y + 10}">${esc(w.fmt(r.kwh, 1))} kWh</text>`;
    });
    for (let hh = 0; hh <= 24; hh += 6) {
      const x = (L + hh * 2 * cw).toFixed(1);
      s += `<text class="ax" x="${x}" y="${H - 3}">${String(hh).padStart(2, "0")}:00</text>`;
    }
    return s + "</svg>";
  }

  const POLICY = {
    en: { advice: "Adaptive control: advice only (not enough mature clean comparison evidence).", qualified: "Adaptive reserve qualified on mature clean prospective evidence.", clean: "Clean prospective comparisons", confounded: "Manual or externally changed days", unattributed_days: "Unattributed days", confirmed_automatic: "Confirmed automatic run", manual_or_unowned: "Manual or unowned target", unattributed: "Physical observation; control not attributed" },
    nl: { advice: "Adaptieve sturing: alleen advies (nog onvoldoende betrouwbare, uitgerijpte vergelijkingen).", qualified: "Adaptieve reserve gekwalificeerd met uitgerijpt, betrouwbaar prospectief bewijs.", clean: "Betrouwbare prospectieve vergelijkingen", confounded: "Handmatig of extern gewijzigde dagen", unattributed_days: "Niet-toegeschreven dagen", confirmed_automatic: "Bevestigde automatische beurt", manual_or_unowned: "Handmatig of niet-toegeschreven doel", unattributed: "Fysieke meting; sturing niet toegeschreven" },
    de: { advice: "Adaptive Steuerung: nur Empfehlung (noch nicht genügend ausgereifte, saubere Vergleiche).", qualified: "Adaptive Reserve durch ausgereifte, saubere prospektive Evidenz qualifiziert.", clean: "Saubere prospektive Vergleiche", confounded: "Manuell oder extern geänderte Tage", unattributed_days: "Nicht zugeordnete Tage", confirmed_automatic: "Bestätigter automatischer Lauf", manual_or_unowned: "Manuelles oder nicht zugeordnetes Ziel", unattributed: "Physische Beobachtung; Steuerung nicht zugeordnet" },
    fr: { advice: "Commande adaptative : conseil uniquement (comparaisons fiables arrivées à maturité insuffisantes).", qualified: "Réserve adaptative qualifiée par des preuves prospectives fiables et matures.", clean: "Comparaisons prospectives fiables", confounded: "Jours modifiés manuellement ou de l’extérieur", unattributed_days: "Jours non attribués", confirmed_automatic: "Chauffe automatique confirmée", manual_or_unowned: "Consigne manuelle ou non attribuée", unattributed: "Observation physique ; commande non attribuée" },
    it: { advice: "Controllo adattivo: solo consiglio (confronti maturi e affidabili insufficienti).", qualified: "Riserva adattiva qualificata da evidenza prospettica matura e affidabile.", clean: "Confronti prospettici affidabili", confounded: "Giorni modificati manualmente o esternamente", unattributed_days: "Giorni non attribuiti", confirmed_automatic: "Ciclo automatico confermato", manual_or_unowned: "Obiettivo manuale o non attribuito", unattributed: "Osservazione fisica; controllo non attribuito" },
    pl: { advice: "Sterowanie adaptacyjne: tylko porada (za mało dojrzałych, wiarygodnych porównań).", qualified: "Rezerwa adaptacyjna zakwalifikowana na podstawie dojrzałych, wiarygodnych danych prospektywnych.", clean: "Wiarygodne porównania prospektywne", confounded: "Dni zmienione ręcznie lub zewnętrznie", unattributed_days: "Dni nieprzypisane", confirmed_automatic: "Potwierdzony cykl automatyczny", manual_or_unowned: "Cel ręczny lub nieprzypisany", unattributed: "Obserwacja fizyczna; sterowanie nieprzypisane" },
  };

  function learningPanel(w, c, disclosure) {
    const v = w?.data.learning_v2;
    if (!v || !Number.isFinite(v.days)) return "";
    const E = P.model.esc, t = w.T.learningV2;
    const value = (n, suffix = "", d = 2) => Number.isFinite(n) ? w.fmt(n, d) + suffix : "—";
    const kwh = n => value(n, " kWh");
    const percent = n => Number.isFinite(n) ? value(100 * n, "%", 0) : "—";
    const live = c.tankC != null && !w.data.pause_reason && Number.isFinite(v.observed);
    const line = (label, text) => `<div><dt>${E(label)}</dt><dd>${E(text)}</dd></div>`;
    const head = `<section class="hw-learning"><h4>${E(t.title)}</h4>`
      + `<div class="hw-learn-top"><span>${E(t.days)} · ${E(v.days)}</span>`
      + (v.days < 7 ? `<progress max="7" value="${v.days}" aria-label="${E(t.days)}"></progress>`
        : `<strong>${E(v.adaptive ? t.adaptive : t.weekly)}</strong>`) + "</div>";
    const cov = w.data.profile?.learning_coverage, ct = t.coverageLabels;
    const coverage = cov && ct && Number.isFinite(cov.window_days) ? '<details class="hw-learning-coverage" '
      + disclosure("coverage") + '><summary>' + E(ct.title) + '</summary><dl>'
      + line(ct.span, value(cov.span_days,"",0) + " / " + value(cov.window_days,"",0))
      + line(ct.covered,value(cov.covered_days,"",0)) + line(ct.profile,value(w.data.profile.days,"",0))
      + line(ct.retrospective,value(cov.hourly_days,"",0)) + line(ct.observedUse,value(cov.observed_event_days,"",0))
      + line(ct.observedQuiet,value(cov.observed_no_event_days,"",0))
      + Object.keys(cov.excluded || {}).filter(k => Number.isFinite(cov.excluded[k]) && cov.excluded[k] > 0 && ct[k])
        .map(k => line(ct[k],value(cov.excluded[k],"",0))).join("") + '</dl></details>' : "";
    if (v.days < 7 || !v.seven || !v.thirty) return head + coverage + "</section>";
    const metric = (n, row, name = "") => `<tr><th scope="row">${name ? E(name) + " · " : ""}${E(row.days)} / ${n}</th><td>${E(percent(row.precision))}</td>`
      + `<td>${E(percent(row.recall))}</td><td>${E(value(row.mae))}</td></tr>`;
    const evidence = (n, row) => `<p class="muted">${E(n)} · ${E(t.predictions)} ${E(row.predictions)} · ${E(t.draws)} ${E(row.draws)} · ${E(t.matched)} ${E(row.hits)}</p>`;
    const columns = `<thead><tr><th>${E(t.period)}</th><th>${E(t.precision)}</th><th>${E(t.recall)}</th><th>${E(t.error)} (kWh)</th></tr></thead>`;
    const comparison = v.baseline && v.candidate ? `<p class="muted hw-learning-models">${E(t.modelComparison)}</p>`
      + `<table>${columns}<tbody>${metric(14,v.baseline,t.weekly)}${metric(14,v.candidate,t.adaptive)}</tbody></table>`
      + evidence(t.weekly,v.baseline) + evidence(t.adaptive,v.candidate) : "";
    const q = v.prospective, pt = w.T.prospectiveEvidence, policy = POLICY[w.lang] || POLICY.en;
    const control = typeof v.control_adaptive === "boolean" && Number.isFinite(q?.adaptive_days) ? `<p class="muted">${E(v.control_adaptive ? policy.qualified : policy.advice)}</p><dl>${line(policy.clean,value(q.adaptive_days,"",0))}${line(policy.confounded,value(q.policy_confounded,"",0))}${line(policy.unattributed_days,value(q.policy_unattributed,"",0))}</dl>` : "";
    const ordered = v.ordered_shadow, orderedPanel = ct && pt && ordered?.incumbent?.days > 0
      && ordered.incumbent.days === ordered.candidate?.days
      ? '<p class="muted">' + E(ct.ordered) + '</p><table class="hw-ordered-models">' + columns + '<tbody>'
        + metric(14,ordered.incumbent,pt.pairIncumbent) + metric(14,ordered.candidate,pt.pairCandidate) + '</tbody></table>' : "";
    const pair = q?.paired;
    const cal = pair?.calibration;
    const calibration = ct && pt && cal?.days > 0 && Array.isArray(cal.incumbent) && Array.isArray(cal.candidate)
      ? '<p class="muted">' + E(ct.calibration) + ' · ' + E(value(cal.days,"",0)) + '</p><dl>'
        + [ ["incumbent",pt.pairIncumbent], ["candidate",pt.pairCandidate] ].flatMap(([key,label]) =>
          cal[key].map((bin,i) => bin.predictions > 0 ? line(label + " · " + ["0–49%","50–74%","75–100%"][i],
            ct.expected + " " + percent(bin.expected) + " / " + ct.observed + " " + percent(bin.observed)
            + " (n=" + value(bin.predictions,"",0) + ")") : "")).join("") + '</dl>' : "";
    const paired = pair?.basis === "prospective_reconciled_inferred_draws" && pt && Number.isFinite(pair.days)
      && pair.incumbent?.days === pair.days && pair.candidate?.days === pair.days
      ? `<section class="hw-prospective-paired"><h5>${E(pt.pairTitle)}</h5><p class="muted">${E(pt.pairExplain)}</p>`
        + `<dl>${line(pt.pairDays,value(pair.days,"",0))}${line(pt.pending,value(pair.pending,"",0))}`
        + `${line(pt.pairUnreconciled,value(pair.unreconciled,"",0))}${line(pt.missing,value(pair.missing,"",0))}${line(pt.pairUnpaired,value(pair.unpaired,"",0))}</dl>`
        + `<table>${columns}<tbody>${metric(q.retention_days,pair.incumbent,pt.pairIncumbent)}${metric(q.retention_days,pair.candidate,pt.pairCandidate)}</tbody></table>`
        + evidence(pt.pairIncumbent,pair.incumbent) + evidence(pt.pairCandidate,pair.candidate) + calibration + `</section>` : "";
    const prospective = q?.basis === "prospective_inferred_draws" && pt && Number.isFinite(q.current_epoch?.days)
      ? `<section class="hw-prospective"><h5>${E(pt.title)}</h5><p class="muted">${E(pt.explain)}</p>`
        + `<dl>${line(pt.maturation,value(q.maturation_days,"",0))}${line(pt.pending,value(q.pending,"",0))}`
        + `${line(pt.missing,value(q.missing,"",0))}${Number.isFinite(q.unpersisted) ? line(pt.unpersisted,value(q.unpersisted,"",0)) : ""}${line(pt.changed,value(q.source_changed,"",0))}</dl>`
        + `<table>${columns}<tbody>${metric(q.retention_days,q.current_epoch)}</tbody></table>`
        + evidence(pt.title,q.current_epoch) + paired + control + `</section>` : "";
    const savings = w.data.setpoint_advice?.advice?.kwh_week;
    return head + coverage + (v.changed ? `<p class="note">${E(t.shift)}</p>` : "")
      + (live ? '<dl>' + (c.nextDraw ? line(t.next, c.nextDraw) + line(t.freq, percent(v.next.frequency)) : "")
        + line(t.showers, value(v.showers, "", 1)) + line(t.reserve, kwh(v.reserve_kwh))
        + line(t.predicted, kwh(v.expected)) + line(t.actual, kwh(v.observed))
        + line(t.extra, value(v.unexpected, "", 0)) + line(t.reason, w.data.comfort_plan?.learned_window?.hold_only ? t.hold : c.decision || t.wait)
        + (Number.isFinite(v.gradient_k) ? line("R8T − R5T",value(v.gradient_k," K",1)) : "")
        + (v.minutes > 0 ? line(t.duration, value(v.minutes, " min", 0)) : "") + "</dl>" : "")
      + `<details ${disclosure("quality")}><summary>${E(t.quality)} · ±30 min</summary>`
      + `<p class="muted hw-learning-policy">${E(t.historicPolicy)}</p>`
      + `<table>${columns}<tbody>${metric(7,v.seven)}${metric(30,v.thirty)}</tbody></table>`
      + evidence(7,v.seven) + evidence(30,v.thirty) + comparison + orderedPanel + prospective
      + "<dl>" + line(t.saving,kwh(savings)) + line(t.meter,Number.isFinite(v.meter_change) ? kwh(v.meter_change) : t.missing)
      + `</dl><p class="muted">${E(t.caution)}</p></details></section>`;
  }

  function weekly(w, disclosure, narrow, windowPlan, week) {
    const E = P.model.esc, T = w.T, a = w.data, sa = a.setpoint_advice || {};
    const pause = a.pause_reason === "holiday" ? T.holiday : a.pause_reason === "away" ? T.away : "";
    const head = `<section class="hw-week"><h4>${E(T.week)}</h4>`
      + (pause ? `<p class="note">${E(pause)}</p>` : "");
    if (!w.ready) return head + `<div class="note">${E(w.learning)}</div></section>`;
    const outlook = week?.length ? `<details ${disclosure("reheats")}><summary>${E(T.weekTargets)}</summary>`
      + `<table><thead><tr><th>${E(T.reheatTime)}</th><th>${E(T.firstDraw)}</th><th>${E(T.weekTarget)}</th></tr></thead><tbody>`
      + week.map(row => `<tr><th scope="row">${E(row.time)}</th><td>${E(row.draw)}</td><td>${E(row.target)}</td></tr>`).join("")
      + `</tbody></table><p class="muted">${E(T.weekCheck)}</p></details>` : "";
    const rows = (sa.days || []).map(day => {
      const index = DAYS.indexOf(day.weekday);
      if (index < 0) return "";
      const n = a.profile.weekdays?.[day.weekday]?.days;
      return (day.events || []).map(event => {
        // The live plan covers every draw before the following reheat.
        // Match by the reheat day (which can precede the draw day).
        const matches = windowPlan?.day && windowPlan.time && windowPlan.day === event.reheat_day
          && windowPlan.time === event.reheat && Number.isFinite(windowPlan.target);
        const planned = week?.find(row => row.day && row.day === event.reheat_day && row.reheat === event.reheat);
        const need = matches ? windowPlan.target : planned ? planned.goal : P.model.num(event.needed_c);
        const cap = P.model.num(a.hp_max_tank_c);
        const value = need !== null && cap !== null && Math.ceil(need) <= cap
          ? w.fmt(Math.ceil(need), 0) + " °C" : "—";
        return `<tr><th scope="row">${E(w.days[index])} ${E(event.time)}</th>`
          + `<td>${E(w.fmt(event.p * 100, 0))}% · ${E(n)}×</td><td>${E(w.fmt(event.kwh, 1))}</td><td>${E(value)}</td></tr>`;
      }).join("");
    }).join("");
    return head + `<div class="chart">${heatSvg(w, narrow)}</div><div class="muted">${E(T.week_hint)}</div>`
      + outlook
      + (!pause && !windowPlan && w.advice ? `<div class="note adv">${E(w.advice)}</div>` : "")
      + (rows ? `<details ${disclosure("weekly")}><summary>${E(T.forecast)}</summary>`
        + `<table><thead><tr><th>${E(T.drawTime)}</th><th>${E(T.frequency)}</th><th>kWh</th><th>°C</th></tr></thead>`
        + `<tbody>${rows}</tbody></table><p class="muted">${E(windowPlan ? T.planReserveNote : T.reserveNote)}</p></details>` : "") + "</section>";
  }

  function schedSvg(w) {
    const esc = P.model.esc, sc = w.sch, W = 640, L = 40, PW = W - L - 8, ch = 17, H = 7 * ch + 20;
    const X = (sec) => L + (sec / 86400) * PW;
    let s = `<svg class="tl ws" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(w.T.sched)}">`;
    sc.rows.forEach((r, j) => {
      const y = 2 + j * ch;
      s += `<text class="ln${r.today ? " td" : ""}" x="2" y="${y + 12}">${esc(w.days[j])}</text>`
        + `<rect class="bg${r.today ? " td" : ""}" x="${L}" y="${y}" width="${PW}" height="${ch - 3}" rx="2"/>`;
      for (const g of r.segs) {
        const cls = ACT_CLS(g.a);
        if (cls === "off") continue;
        s += `<rect class="sa ${cls}" x="${X(g.s).toFixed(1)}" y="${y}" width="${Math.max(1, X(g.e) - X(g.s)).toFixed(1)}" height="${ch - 3}" rx="2">`
          + `<title>${esc(w.days[j] + " " + P.water.hm(g.s) + "–" + P.water.hm(g.e) + " · " + sc.label(g.a))}</title></rect>`;
      }
      for (const b of sc.bp.filter((x) => x.day === r.day && x.s !== null)) {
        const x = X(b.s), cy = y + (ch - 3) / 2;
        s += `<path class="bpm" d="M${x.toFixed(1)} ${(cy - 6).toFixed(1)}l5 6l-5 6l-5 -6z"><title>${esc(b.time + " · " + b.name + " · " + b.kind + (b.chg ? " · " + b.chg : ""))}</title></path>`;
      }
    });
    for (let hh = 0; hh <= 24; hh += 6) s += `<text class="ax" x="${X(hh * 3600).toFixed(1)}" y="${H - 3}"${hh === 24 ? ' text-anchor="end"' : ""}>${String(hh).padStart(2, "0")}:00</text>`;
    return s + "</svg>";
  }

  function schedHtml(w) {
    const esc = P.model.esc, T = w.T, sc = w.sch;
    let s = `<h4>${esc(T.sched)}</h4>`;
    if (sc.rows) {
      s += `<div class="muted">${esc(P.model.fill(T.sched_from, { name: sc.cur.name }))}${sc.cur.read_only ? " · " + esc(T.sched_ro) : ""}</div>`
        + `<div class="chart">${schedSvg(w)}</div>`
        + `<div class="lgd"><span><i class="sw comfort"></i>${esc(T.act.comfort)}</span><span><i class="sw eco"></i>${esc(T.act.eco)}</span>`
        + `<span><i class="sw off"></i>${esc(T.act.turn_off)}</span><span><i class="sw bpm"></i>${esc(T.bp_marker)}</span></div>`;
    } else s += `<div class="note">${esc(sc.src === "runs" ? T.sched_learned : T.sched_none)}</div>`;
    s += `<h4>${esc(T.bp_head)}</h4>`;
    if (!sc.bp.length) return s + `<div class="muted">${esc(T.bp_none)}</div>`;
    return s + `<ul class="bpl">` + sc.bp.map((b) => `<li><span class="lt">${esc(w.days[DAYS.indexOf(b.day)] || "")} ${esc(b.time)}</span>`
      + `<span><b>${esc(b.name)}</b> · ${esc(b.kind)}${b.chg ? " · " + esc(b.chg) : ""}${b.held ? ` <span class="hb">${esc(T.bp_held)}</span>` : ""}`
      + (b.reason ? `<span class="muted"> ${esc(b.reason)}</span>` : "") + `</span></li>`).join("") + `</ul>`;
  }

  function detail(m, compact = false) {
    const w = m.water, esc = P.model.esc, T = w.T;

    const tiles = `<div class="tiles t4">` + w.tiles.map((t) => `<div class="tile"><div class="tk">${esc(t.k)}</div>`
      + `<div class="tv">${esc(t.v)}</div>${t.sub ? `<div class="ts">${esc(t.sub)}</div>` : ""}</div>`).join("") + `</div>`;
    const next = w.planned ? "" : `<div class="act k-dhw_reheat"><div class="ah"><b>${esc(w.next.title)}</b>`
      + `<span class="bs">${esc(T.basis)}</span></div><div class="aw">${esc(w.next.why)}</div>`
      + (w.reheat ? `<div class="aw"><b>${esc(w.reheat)}</b></div>` : "")
      + `</div>`;
    const labels = (m.hours || []).map((x) => x.label);
    const curve = tankSvg(w, labels);
    const draws = w.draws.length
      ? `<div class="tw"><table><tr><th>${esc(T.col.time)}</th><th class="r">${esc(T.col.l)}</th><th class="r">kWh</th><th class="r">K</th></tr>`
        + w.draws.map((d) => `<tr><td>${esc(d.time)}</td><td class="r">${d.l === null ? "—" : (d.open ? "± " : "") + esc(d.l)}</td>`
          + `<td class="r">${esc(w.fmt(d.kwh, 2))}</td><td class="r">${esc(w.fmt(d.k, 1))}</td></tr>`).join("") + `</table></div>` + (w.draws.some((d) => d.open) ? `<div class="muted">± ${esc(w.provisional)}</div>` : "")
      : `<div class="muted">${esc(T.no_draws)}</div>`;
    return (compact ? "" : tiles)
      + (compact && next ? `<h4>${esc(m.T.waterComfort.blueprintPlan)}</h4>` : "") + next
      + schedHtml(w)
      + (!compact && curve ? `<h4>${esc(T.curve)}</h4><div class="chart">${curve}</div>` : "")
      + (compact ? "" : `<h4>${esc(T.today_draws)}</h4>` + draws)
      + `<h4>${esc(T.safety)}</h4>`
      + w.notes.map((n) => `<div class="note ${n.cls}">${esc(n.text)}</div>`).join("")
      + `<div class="muted">${esc(T.safety_ro)}</div><div class="note">${esc(T.exec)}</div>`;
  }

  // Opening the official importer is a manual setup step, never a service call.

  function extraBoost(sensor, labels, hass, lang, now, preview, mutation) {
    const caps = hass.connected !== false && sensor && !["unknown", "unavailable"].includes(sensor.state) && sensor.attributes?.extra_boost;
    if (!caps || !labels) return null;
    const pending = ["scheduled", "ask_pending", "waiting_readback", "active", "return_pending", "recovery"].includes(caps.state);
    const plan = mutation || (!pending && preview && ["preview", "unavailable", "satisfied"].includes(preview.state) ? preview : caps);
    const state = Object.hasOwn(labels.states, plan.state) ? plan.state : "unavailable";
    const time = (ts) => {
      if (typeof ts !== "number" || !Number.isFinite(ts) || ts <= 0 || ts > 8.64e12) return null;
      const options = { weekday: "short", hour: "2-digit", minute: "2-digit",
        hourCycle: "h23" };
      try {
        return new Intl.DateTimeFormat(lang, {...options, timeZone: hass.config?.time_zone}).format(new Date(ts * 1000));
      } catch {
        return new Intl.DateTimeFormat(lang, options).format(new Date(ts * 1000));
      }
    };
    const isPending = ["scheduled", "ask_pending", "waiting_readback", "active", "return_pending", "recovery"].includes(state);
    const planShown = state === "preview" || isPending;
    const timeLimit = plan.expires_ts ?? plan.ready_by_ts;
    const deadline = typeof timeLimit === "number" && Number.isFinite(timeLimit) && timeLimit > 0 && timeLimit <= 8.64e12 ? timeLimit : null;
    const requestId = typeof plan.request_id === "string" && plan.request_id.trim() ? plan.request_id : null;
    // Do not infer completion of an active run from a clock; only backend
    // status can confirm a stop, cancellation, or satisfied reserve.
    const expired = (state === "preview" || state === "scheduled" || state === "ask_pending") && deadline !== null && deadline <= now;
    const C = plan.target_c;
    const F = hass.config?.unit_system?.temperature === "°F";
    const target = planShown && !expired && typeof C === "number" && Number.isFinite(C) && C >= 0 && C <= 90
      ? new Intl.NumberFormat(lang, {maximumFractionDigits: 1}).format(F ? C * 1.8 + 32 : C) + (F ? " °F" : " °C") : null;
    return {
      state: expired ? (["scheduled", "ask_pending"].includes(state) ? "awaiting" : "expired") : state, target, requestId,
      start: planShown && !expired ? time(plan.start_ts) : null,
      /* ready_by_ts is when the water is needed; a run takes about an hour (#1903). */
      ready: planShown && !expired ? time(typeof plan.start_ts === "number" && typeof plan.ready_by_ts === "number" ? Math.min(plan.ready_by_ts, plan.start_ts + 3600) : plan.ready_by_ts) : null,
      reason: !expired && Object.hasOwn(labels.reasons, plan.reason) ? labels.reasons[plan.reason] : null,
      blocker: !isPending && caps.can_request !== true && ["native_queue_unavailable", "native_queue_emhass"].includes(caps.act_blocked)
        && plan.reason !== caps.act_blocked ? labels.reasons[caps.act_blocked] : null,
      partial: state === "preview" && !expired && plan.partial === true,
      expires: (["preview", "scheduled", "ask_pending"].includes(state)) && !expired ? deadline : null,
      queueSupported: typeof caps.can_request === "boolean" || typeof caps.can_cancel === "boolean",
      canPreview: caps.can_preview === true && !isPending && !pending,
      canRequest: caps.can_request === true && !isPending && !pending && !mutation,
      canCancel: (mutation ? mutation.can_cancel === true : caps.can_cancel === true) && isPending && requestId !== null,
    };
  }

  function boostPanel(m) {
    const b = m.extraBoost, L = m.T.waterComfort.extraBoost, E = P.model.esc;
    if (!b || !L) return "";
    const fill = P.model.fill;
    /* The strategy that queues an extra run by itself keeps its own button; everyone else can start one in the Onecta schedule. */
    const once = b.canRequest || b.canCancel || b.requestId && b.queueSupported ? null : P.week?.once(m);
    const busy = m.extraBoostFeedback === "busy";
    const message = busy ? L.busy : m.extraBoostFeedback === "error" ? L.error : L.states[b.state];
    const canControl = !!m.extraBoostEntry;
    const button = (action, primary = false) => `<button type="button" class="btn${primary ? " pri" : ""}" data-hw-boost="${action}"${busy || !canControl ? " disabled" : ""}>${E(L[action])}</button>`;
    const help = b.canRequest ? L.queueHelp : b.queueSupported && !b.canPreview ? L.requestHelp : L.previewHelp;
    return (once || "") + `<section class="hw-extra" aria-label="${E(once ? L.preview : L.title)}" aria-busy="${busy}"><div><h4>${E(once ? L.preview : L.title)}</h4><p>${E(help)}</p>`
      + (once && b.state === "idle" && message === L.states.idle ? "" : `<div role="status" class="hw-extra-status">${E(message)}</div>`)
      + [b.start && fill(L.start, {time: b.start}), b.ready && fill(L.ready, {time: b.ready}), b.target && fill(L.target, {temp: b.target}), b.reason, once ? null : b.blocker, b.partial && L.partial]
        .filter(Boolean).map((text) => `<div class="muted">${E(text)}</div>`).join("")
      + `</div><div class="hw-extra-action">`
      + (b.canRequest ? button("request", true) : "")
      + (b.canPreview ? button("preview", !b.canRequest && !once) : "")
      + (b.canCancel ? button("cancel") : "")
      + (!canControl && (b.canPreview || b.canRequest || b.canCancel) ? `<div class="muted">${E(L.noControl)}</div>` : "")
      + `</div></section>`;
  }

  const HOT_WATER_DESIGN_COPY = {
    en: ["Hot water tank", "Boiler activity today", "Measured heating", "Last measured", "Next Daikin time", "Planner suggestion", "Points indicate scheduled settings, not heating duration.", "The higher reading is shown at the top.", "Hot water", "Tank, Daikin schedule and measured activity"],
    pl: ["Zasobnik CWU", "Praca kotła dzisiaj", "Zmierzone podgrzewanie", "Ostatni pomiar", "Następna pora Daikin", "Sugestia Planner", "Punkty oznaczają zaplanowane ustawienia, a nie czas podgrzewania.", "Wyższy odczyt jest pokazany u góry.", "Ciepła woda", "Zasobnik, harmonogram Daikin i zmierzona praca"],
    nl: ["Warmwatertank", "Boileractiviteit vandaag", "Gemeten opwarming", "Laatst gemeten", "Volgend Daikin-tijdvak", "Voorstel van Planner", "Punten tonen schematijden, geen opwarmduur.", "De hoogste meting staat bovenaan.", "Warm water", "Tank, Daikin-schema en gemeten activiteit"],
    fr: ["Ballon d’eau chaude", "Activité du ballon aujourd’hui", "Chauffe mesurée", "Dernière mesure", "Prochain horaire Daikin", "Suggestion du planificateur", "Les repères indiquent les heures du programme, pas la durée de chauffe.", "La valeur la plus élevée apparaît en haut.", "Eau chaude", "Ballon, programme Daikin et chauffe mesurée"],
    it: ["Serbatoio dell’acqua calda", "Attività del bollitore oggi", "Riscaldamento misurato", "Ultima misura", "Prossimo orario Daikin", "Suggerimento del Planner", "I marcatori indicano gli orari programmati, non la durata del riscaldamento.", "Il valore più alto appare in alto.", "Acqua calda", "Serbatoio, programma Daikin e attività misurata"],
    de: ["Warmwasserspeicher", "Speicheraktivität heute", "Gemessenes Aufheizen", "Letzte Messung", "Nächste Daikin-Zeit", "Vorschlag des Planers", "Die Markierungen zeigen die geplanten Zeiten, nicht die Dauer des Aufheizens.", "Der höchste Wert steht oben.", "Warmwasser", "Speicher, Daikin-Zeitplan und gemessene Aktivität"],
  };

  const HOT_WATER_DESIGN_STYLE = `
.hw-learning dl{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(150px,100%),1fr));gap:12px 16px}
.hw-learning dt,.hw-learn-top span{color:var(--secondary-text-color);font-size:.87em}
.hw-learning dd{margin:2px 0;font-weight:600;font-variant-numeric:tabular-nums}
.hw-learning .hw-learn-top{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:6px;border-bottom:1px solid var(--divider-color,#8884);padding-bottom:10px}
.hw-learning progress{max-width:100%;accent-color:var(--primary-color)}
.hw-learning table{table-layout:fixed}.hw-learning{overflow-wrap:anywhere}
:is(.hw-week,.hw-learning){min-width:0;margin:16px 0;padding:14px;border:1px solid var(--divider-color,#8884);border-radius:16px}
:is(.hw-week,.hw-learning) h4{margin:0 0 10px}:is(.hw-week,.hw-learning) summary{cursor:pointer;min-height:44px;display:flex;align-items:center;font-weight:600}
:is(.hw-week,.hw-learning) summary::before{content:"＋";margin-right:8px}:is(.hw-week,.hw-learning) details[open] summary::before{content:"−"}
:is(.hw-week,.hw-learning) table{width:100%;font-size:clamp(11px,3vw,14px);border-collapse:collapse;font-variant-numeric:tabular-nums}
:is(.hw-week,.hw-learning) th,:is(.hw-week,.hw-learning) td{padding:7px 2px;text-align:right;border-bottom:1px solid var(--divider-color,#8884)}
:is(.hw-week,.hw-learning) th:first-child{text-align:left}:is(.hw-week,.hw-learning) .chart{overflow:auto}:is(.hw-week,.hw-learning) svg{width:100%}:is(.hw-week,.hw-learning) .tl .sc,:is(.hw-week,.hw-learning) .tl .ax{font-size:10px}

    .hw-design-heading{display:flex;align-items:start;justify-content:space-between;gap:6px;min-width:0}
    .hw-design-heading h2{margin:0;font-size:1.28em}
    .hw-design-heading p{margin:3px 0 0;color:var(--secondary-text-color);font-size:.86em}
    .hw-design-heading .hw-kicker{background:color-mix(in srgb,var(--dcm-accent,#097cb1) 11%,var(--secondary-background-color));color:var(--primary-text-color);border-radius:20px;padding:4px 8px;white-space:nowrap;font-weight:650}
    .hw-design.hw-layout,:host(.hw-wide) .hw-design.hw-layout{grid-template-columns:minmax(0,.78fr) minmax(0,1.35fr);grid-template-areas:"tank side";align-items:stretch;gap:12px}
    .hw-design .hw-tank-panel{grid-area:tank;display:flex;flex-direction:column;align-items:stretch;gap:2px;min-width:0;padding:12px}
    .hw-design .hw-water-side{grid-area:side;display:grid;align-content:start;gap:9px;min-width:0}
    .hw-design .hw-tank-panel h3,.hw-design .hw-boiler-activity h3{margin:0 0 4px;font-size:1.04em}
    .hw-design .hw-summary,.hw-design .hw-boiler-activity,.hw-design .hw-reason{border:1px solid var(--divider-color);border-radius:13px}
    .hw-design .hw-tank-panel{background:color-mix(in srgb,var(--dcm-accent,#097cb1) 5%,var(--card-background-color,var(--primary-background-color,#fff)))}
    .hw-design .hw-tank,:host(.hw-wide) .hw-design .hw-tank{width:100%;height:auto;max-width:250px;flex:none;align-self:center;margin:10px auto 4px}
    .hw-design .hw-tank .shell{stroke:color-mix(in srgb,var(--primary-text-color,#22384a) 50%,var(--card-background-color,var(--primary-background-color,#fff)))}
    .hw-design .hw-tank .temp-zone-warm{fill:color-mix(in srgb,#ffba50 30%,var(--card-background-color,var(--primary-background-color,#fff)))}
    .hw-design .hw-tank .temp-zone-cool{fill:color-mix(in srgb,#4c9bd7 29%,var(--card-background-color,var(--primary-background-color,#fff)))}
    .hw-design .hw-tank .temp-zone-alone{fill:color-mix(in srgb,var(--hw-temperature-color,#5f9ec4) 24%,var(--card-background-color,var(--primary-background-color,#fff)))}
    .hw-design .hw-tank .readout-bg{fill:transparent;stroke:none}
    .hw-design .hw-tank .probe-caption{font-size:15px;fill:var(--primary-text-color,#152637)}
    .hw-design .hw-tank .readout{font-size:26px}
    .hw-design .hw-tank .probe-older .probe-readout{font-size:22px}
    .hw-design .hw-tank .probe-older .readout-bg{stroke:var(--secondary-text-color,#516779);stroke-dasharray:3 2}
    .hw-design .hw-status{border-top:1px solid var(--divider-color);padding-top:6px;min-width:0}
    .hw-design .hw-status h4{margin:2px 0;font-size:.95em}
    .hw-design .hw-boiler-activity{margin:0;padding:11px;background:var(--card-background-color,var(--primary-background-color,#fff))}
    .hw-design .hw-card-head{display:flex;justify-content:space-between;align-items:start;gap:4px 8px;flex-wrap:wrap}
    .hw-design .hw-boiler-activity .hw-basis{padding:3px 7px;border-radius:20px;background:var(--secondary-background-color)}
    .hw-design .hw-track-grid{display:grid;grid-template-columns:minmax(0,.72fr) minmax(0,1.28fr);gap:4px 8px;align-items:center;margin:9px 0}
    .hw-design .hw-track-label{font-size:.83em;font-weight:650}
    .hw-design .hw-track{height:20px;background:var(--secondary-background-color,#edf3f8);border-radius:4px;position:relative;min-width:0}
    .hw-design .hw-track i,.hw-design .hw-track small{position:absolute}
    .hw-design .hw-track i{height:12px;top:4px;border-radius:3px;min-width:3px}
    .hw-design .hw-track .hw-schedule-point{width:6px;transform:translateX(-1px);background:#9876d1}
    .hw-design .hw-track .hw-observed-bar{background:#349a67}
    .hw-design .hw-track small{height:100%;border-left:1px solid var(--divider-color)}
    .hw-design .hw-track-ticks{position:relative;height:1.2em;font-size:.71em;color:var(--secondary-text-color)}
    .hw-design .hw-track-ticks span{position:absolute;transform:translateX(-50%);white-space:nowrap;overflow-wrap:normal}
    .hw-design .hw-track-ticks span:first-child{transform:none}
    .hw-design .hw-track-ticks span:last-child{transform:translateX(-100%)}
    .hw-design .hw-track-note{display:block;color:var(--secondary-text-color);font-size:.73em;padding:0 0 4px}
    .hw-design .hw-activity-summary{display:grid;gap:3px;margin:6px 0 1px}
    .hw-design .hw-activity-summary div{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:baseline;gap:2px 6px;border-top:1px solid var(--divider-color);padding:5px 0;font-size:.85em}
    .hw-design .hw-activity-summary dt{color:var(--secondary-text-color)}
    .hw-design .hw-activity-summary dd{margin:0;font-weight:750}
    .hw-design .hw-reason,:host(.hw-wide) .hw-design .hw-reason{grid-area:auto;margin:0;align-items:start;background:var(--card-background-color,var(--primary-background-color,#fff))}
    .hw-design .hw-reason h3{margin:0 0 3px;font-size:1em}
    .hw-design details.hw-activity-detail>summary{font-size:.78em;color:var(--secondary-text-color);cursor:pointer;padding:7px 0 1px}
    .hw-design .hw-activity-detail .hw-native-schedule{margin-top:5px}
    .hw-design.hw-layout.hw-narrow{grid-template-columns:minmax(136px,.86fr) minmax(0,1.14fr);gap:6px}
    .hw-design.hw-narrow .hw-tank-panel,.hw-design.hw-narrow .hw-boiler-activity,.hw-design.hw-narrow .hw-reason{padding:7px}
    .hw-design.hw-narrow .hw-tank{margin:7px auto 3px}
    .hw-design.hw-narrow .hw-track-grid{grid-template-columns:minmax(0,1fr);gap:3px;margin:6px 0}
    .hw-design.hw-narrow .hw-track-grid .hw-track-spacer{display:none}
    .hw-design.hw-narrow .hw-track{height:16px}
    .hw-design.hw-narrow .hw-track i{height:8px}
    .hw-design.hw-narrow .hw-tank-panel h3,.hw-design.hw-narrow .hw-boiler-activity h3{font-size:.93em}
    .hw-design.hw-narrow .hw-status,.hw-design.hw-narrow .hw-reason{font-size:.86em}
    .hw-design.hw-narrow .hw-rail{grid-template-columns:1fr;gap:7px}
    .hw-design.hw-narrow .hw-stop{grid-template-rows:auto;justify-items:start;text-align:start}
    .hw-design.hw-narrow .hw-rail::before,.hw-design.hw-narrow .hw-rail::after,.hw-design.hw-narrow .hw-stop-marker{display:none}
    /* This is not the horizontal tank summary: a dedicated full-width,
       vertical panel keeps translated evidence readable on phones. */
    .hw-standing-loss{display:grid;grid-template-columns:minmax(0,1fr);align-content:start;gap:7px;box-sizing:border-box;min-width:0;width:100%;max-width:100%;margin:10px 0;padding:12px;border:1px solid var(--divider-color);border-radius:13px;background:var(--card-background-color,var(--primary-background-color,#fff));overflow-wrap:anywhere}
    .hw-standing-loss[data-standing-loss="watch"],.hw-standing-loss[data-standing-loss="elevated"]{border-inline-start:4px solid var(--warning-color,#ed9b27)}
    .hw-standing-loss>h3{margin:0;font-size:1.04em;line-height:1.25}
    .hw-standing-loss>p{margin:0;min-width:0;font-size:.88em;line-height:1.4}
    .hw-standing-loss>.hw-stats{margin:0;grid-template-columns:repeat(2,minmax(0,1fr));min-width:0;gap:8px}
    .hw-standing-loss>.hw-stats>div{box-sizing:border-box;padding:8px;min-width:0}
    .hw-standing-loss>.hw-stats dd{margin:3px 0;font-size:1.05em;line-height:1.3}
    .hw-standing-loss>.hw-stats small{display:block;line-height:1.3}
    .hw-standing-loss>.hw-loss-detail{display:grid;grid-template-columns:minmax(0,1fr);gap:3px;min-width:0;font-size:.82em;line-height:1.35}
    .hw-standing-loss>.hw-loss-detail>p{margin:0}
    .hw-standing-loss>.hw-loss-note{border-top:1px solid var(--divider-color);padding-top:7px;font-size:.78em;line-height:1.4}
`;

  let lastDay;
  function dayAxis(now, dayFormat) {
    const day = dayFormat.format(now * 1000), zone = dayFormat.resolvedOptions().timeZone;
    if (lastDay?.day === day && lastDay.zone === zone) return lastDay;
    const match = (ts) => dayFormat.format(ts * 1000) === day;
    const first = (lo, hi, seekInside) => {
      while (hi - lo > 1) {
        const mid = Math.floor((lo + hi) / 2);
        if (match(mid) === seekInside) hi = mid;
        else lo = mid;
      }
      return hi;
    };
    const ts = Math.floor(now), start = first(ts - 27 * 3600, ts, true), end = first(ts, ts + 27 * 3600, false);
    const time = new Intl.DateTimeFormat("en-GB", {hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: zone});
    const delta = Math.abs(end - start - 86400);
    // Compare against the actual local clock; omit nonexistent schedule times and
    // show both possible instants when a local clock hour repeats.
    const wall = (hm) => {
      const expected = secOf(hm), atStart = secOf(time.format(start * 1000));
      const candidate = start + expected - atStart;
      return [...new Set([candidate, candidate - delta, candidate + delta])]
        .filter((at) => at >= start && at < end && time.format(at * 1000) === hm).sort((a,b) => a-b);
    };
    const x = (at) => (Math.max(0, Math.min(1, (at - start) / (end - start))) * 100).toFixed(3);
    const ticks = [0, 6, 12, 18, 24].map((h) => ({label: String(h).padStart(2, "0"), at: h === 24 ? end : h === 0 ? start : wall(String(h).padStart(2,"0") + ":00")[0]}));
    return lastDay = {day, zone, start, end, wall, x, ticks};
  }

  // Tank samples arrive in pieces. A run measured by the heat pump is one block from start to end.
  function wholeRuns(rows, runs, now) {
    const heated = (Array.isArray(runs) ? runs : []).filter((r) => r && r.mode === "dhw"
      && Number.isFinite(r.start) && Number.isFinite(r.end) && r.start < r.end && r.end <= now);
    const seen = rows.filter(Boolean), within = (x, r) => x.first_ts < r.end + 600 && x.last_ts > r.start - 600;
    return [...heated.map((r) => {
      const matching = seen.filter((x) => within(x, r));
      const overlaps = (x, unit) => x.first_ts < unit.end && x.last_ts >= unit.start;
      const attributed = matching.filter((x) => overlaps(x, r));
      const control = attributed.some((x) => x.control_outcome === "manual_or_unowned") ? "manual_or_unowned"
        : attributed.length === 1 && attributed[0].control_outcome === "confirmed_automatic"
          && heated.filter((other) => overlaps(attributed[0], other)).length === 1 ? "confirmed_automatic" : "unattributed";
      return {first_ts: r.start, last_ts: r.end, auxiliary: matching.some((x) => x.auxiliary === true), control_outcome: control};
    }),
    ...seen.filter((x) => !heated.some((r) => within(x, r)))];
  }

  function activityTracks(axis, entries, historyRows, L, text, label, timeLabel) {
    const E = P.model.esc;
    const ticks = axis.ticks.filter((t) => t.at !== undefined);
    const guides = ticks.slice(1, -1).map((t) => `<small style="left:${axis.x(t.at)}%"></small>`).join("");
    const points = entries.map((entry) => axis.wall(entry.time).map((at) =>
      `<i class="hw-schedule-point" style="left:${axis.x(at)}%" title="${E(entry.time)} · ${E(label(entry.action))}"></i>`).join("")).join("");
    const logged = historyRows.map((x) =>
      `<i class="hw-observed-bar" style="left:${axis.x(x.first_ts)}%;width:${(axis.x(x.last_ts) - axis.x(x.first_ts)).toFixed(3)}%" title="${E(timeLabel(x.first_ts))}–${E(timeLabel(x.last_ts))}"></i>`).join("");
    return `<div class="hw-track-grid" aria-hidden="true"><div class="hw-track-label">${E(L.scheduleTitle)}</div><div class="hw-track" data-water-lane="schedule">${guides}${points}</div>`
      + `<div class="hw-track-label">${E(text[2])}</div><div class="hw-track" data-water-lane="observed">${guides}${logged}</div><span class="hw-track-spacer"></span>`
      + `<div class="hw-track-ticks">${ticks.map((t) => `<span style="left:${axis.x(t.at)}%">${E(t.label)}</span>`).join("")}</div></div>`
      + (entries.length ? `<small class="hw-track-note">${E(text[6])}</small>` : "");
  }

  const STANDING_LOSS_COPY = {
  "en": [
    "Cylinder cooling comparison",
    "Learning: {d} of {n} qualified days in this temperature band.",
    "Reference learned; waiting for a later comparable observation.",
    "Cooling is within the learned range.",
    "Faster cooling observed; waiting for repeated evidence.",
    "Repeated faster cooling: check hot-water use, circulation, pipe insulation and tank-room temperature.",
    "No recent comparable quiet reading.",
    "No verified tank probe and volume.",
    "Learning storage unavailable.",
    "Reference",
    "Recent quiet window",
    "Tank band: {lo}–{hi} °C",
    "Approximate 24 h heat equivalent, not measured energy. Ambient temperature was not measured; a change is not proof of a fault.",
    "Qualified observation",
    "Earlier increase; the latest window is no longer elevated. Waiting for recovery confirmation.",
    "The probe indicates no detected draw or reheat, not proof that none occurred. Unreported booster use or a change in tank-room temperature can affect the comparison.",
    "Reference coverage: {d} days · {h} h",
    "Recent window: {h} h",
    "Change: {k} K/h{pct}"
  ],
  "nl": [
    "Afkoeling warmwatervat",
    "Aan het leren: {d} van {n} geschikte dagen in deze temperatuurband.",
    "Referentie geleerd; wacht op een latere vergelijkbare meting.",
    "Afkoeling ligt binnen het geleerde bereik.",
    "Snellere afkoeling gezien; wacht op herhaald bewijs.",
    "Herhaaldelijk snellere afkoeling: controleer warmwaterverbruik, circulatie, leidingisolatie en de temperatuur rond het vat.",
    "Geen recente vergelijkbare rustige meting.",
    "Geen geverifieerde vatsensor en inhoud.",
    "Opslag voor het leren niet beschikbaar.",
    "Referentie",
    "Recent rustig meetvenster",
    "Vatband: {lo}–{hi} °C",
    "Geschat warmte-equivalent over 24 uur, geen gemeten energie. Omgevingstemperatuur is niet gemeten; een afwijking bewijst geen defect.",
    "Geschikte meting",
    "Eerdere stijging; het laatste meetvenster is niet meer verhoogd. Wacht op bevestiging van herstel.",
    "Geen afname of opwarming gedetecteerd betekent niet dat er zeker geen was. Ongemelde bijverwarming of een verandering van de temperatuur rond het vat kan de vergelijking beïnvloeden.",
    "Referentiedekking: {d} dagen · {h} u",
    "Recent venster: {h} u",
    "Verschil: {k} K/h{pct}"
  ],
  "fr": [
    "Comparaison du refroidissement du ballon",
    "Apprentissage : {d} jours valides sur {n} dans cette plage.",
    "Référence apprise ; attente d'une observation comparable ultérieure.",
    "Refroidissement dans la plage apprise.",
    "Refroidissement plus rapide ; attente de confirmations.",
    "Refroidissement répété plus rapide : vérifiez puisages, circulation, isolation des tuyaux et température du local.",
    "Pas de mesure calme comparable récente.",
    "Sonde et volume du ballon non vérifiés.",
    "Stockage d'apprentissage indisponible.",
    "Référence",
    "Mesure calme récente",
    "Plage du ballon : {lo}–{hi} °C",
    "Équivalent thermique estimé sur 24 h, pas une énergie mesurée. Température ambiante non mesurée ; un écart ne prouve pas une panne.",
    "Observation valide",
    "Hausse antérieure ; la dernière fenêtre n'est plus élevée. Attente de confirmation du retour à la normale.",
    "Aucun puisage ou réchauffage détecté ne garantit leur absence. Un appoint non signalé ou une variation de température du local peut influencer la comparaison.",
    "Couverture de référence : {d} jours · {h} h",
    "Fenêtre récente : {h} h",
    "Écart : {k} K/h{pct}"
  ],
  "it": [
    "Confronto del raffreddamento del serbatoio",
    "Apprendimento: {d} giorni validi su {n} in questa fascia.",
    "Riferimento appreso; in attesa di un'osservazione comparabile successiva.",
    "Raffreddamento nell'intervallo appreso.",
    "Raffreddamento più rapido; in attesa di conferme.",
    "Raffreddamento ripetutamente più rapido: controlla prelievi, circolazione, isolamento dei tubi e temperatura del locale.",
    "Nessuna misura tranquilla comparabile recente.",
    "Sonda e volume del serbatoio non verificati.",
    "Memoria di apprendimento non disponibile.",
    "Riferimento",
    "Misura tranquilla recente",
    "Fascia del serbatoio: {lo}–{hi} °C",
    "Equivalente termico stimato su 24 h, non energia misurata. Temperatura ambiente non misurata; una deviazione non prova un guasto.",
    "Osservazione valida",
    "Aumento precedente; l'ultima finestra non è più elevata. In attesa della conferma del ripristino.",
    "Nessun prelievo o riscaldamento rilevato non ne prova l'assenza. Un booster non segnalato o una variazione della temperatura del locale può influire sul confronto.",
    "Copertura di riferimento: {d} giorni · {h} h",
    "Finestra recente: {h} h",
    "Variazione: {k} K/h{pct}"
  ],
  "de": [
    "Speicherabkühlung im Vergleich",
    "Lernen: {d} von {n} geeigneten Tagen in diesem Temperaturbereich.",
    "Referenz gelernt; warte auf spätere vergleichbare Messung.",
    "Abkühlung im gelernten Bereich.",
    "Schnellere Abkühlung beobachtet; warte auf Bestätigung.",
    "Wiederholt schnellere Abkühlung: Entnahme, Zirkulation, Rohrisolierung und Umgebungstemperatur am Speicher prüfen.",
    "Keine aktuelle vergleichbare Ruhemessung.",
    "Speicherfühler und Volumen nicht verifiziert.",
    "Lernspeicher nicht verfügbar.",
    "Referenz",
    "Letzte Ruhemessung",
    "Speicherbereich: {lo}–{hi} °C",
    "Geschätztes Wärmeäquivalent für 24 h, keine gemessene Energie. Umgebungstemperatur nicht gemessen; eine Abweichung beweist keinen Defekt.",
    "Geeignete Messung",
    "Frühere Erhöhung; das letzte Fenster ist nicht mehr erhöht. Warte auf Bestätigung der Erholung.",
    "Keine erkannte Entnahme oder Aufheizung beweist nicht deren Abwesenheit. Nicht gemeldete Zusatzheizung oder eine geänderte Umgebungstemperatur kann den Vergleich beeinflussen.",
    "Referenzabdeckung: {d} Tage · {h} h",
    "Letztes Fenster: {h} h",
    "Änderung: {k} K/h{pct}"
  ],
  "pl": [
    "Porównanie stygnięcia zasobnika",
    "Uczenie: {d} z {n} odpowiednich dni w tym zakresie temperatur.",
    "Wzorzec wyuczony; oczekiwanie na późniejszą porównywalną obserwację.",
    "Stygnięcie w wyuczonym zakresie.",
    "Zaobserwowano szybsze stygnięcie; oczekiwanie na potwierdzenia.",
    "Powtarzające się szybsze stygnięcie: sprawdź pobory, cyrkulację, izolację rur i temperaturę pomieszczenia.",
    "Brak niedawnego porównywalnego pomiaru bez poboru.",
    "Niezweryfikowany czujnik lub pojemność zasobnika.",
    "Pamięć uczenia niedostępna.",
    "Wzorzec",
    "Ostatni spokojny pomiar",
    "Zakres zasobnika: {lo}–{hi} °C",
    "Szacowany ekwiwalent ciepła w 24 h, nie zmierzona energia. Nie zmierzono temperatury otoczenia; odchylenie nie dowodzi usterki.",
    "Odpowiednia obserwacja",
    "Wcześniejszy wzrost; ostatnie okno nie jest już podwyższone. Oczekiwanie na potwierdzenie powrotu do normy.",
    "Brak wykrytego poboru lub dogrzewania nie dowodzi ich braku. Niezgłoszona grzałka lub zmiana temperatury pomieszczenia mogą wpływać na porównanie.",
    "Pokrycie wzorca: {d} dni · {h} godz.",
    "Ostatnie okno: {h} godz.",
    "Zmiana: {k} K/h{pct}"
  ]
};

  function standingLoss(m, w) {
    const row = w?.data?.standing_loss_learning;
    if (!row) return "";
    const T = STANDING_LOSS_COPY[m.lang] || STANDING_LOSS_COPY.en, E = P.model.esc;
    const now = m.waterClock ?? Date.now() / 1000;
    const fresh = Number.isFinite(row.observed_at) && row.observed_at <= now && now - row.observed_at <= 72 * 3600;
    const status = m.hass?.connected === false || (row.observed_at !== undefined && !fresh) ? "stale" : row.status;
    const code = {learning: 1, ready: 2, normal: 3, watch: 4, elevated: 5, stale: 6, unavailable: 7, storage_unavailable: 8, recovering: 14};
    const message = status === "learning" ? P.model.fill(T[1], {d: row.days || 0, n: row.need_days || 7}) : T[code[status] || 7];
    const band = fresh && Number.isFinite(row.band_low_c) && Number.isFinite(row.band_high_c)
      ? P.model.fill(T[11], {lo: row.band_low_c, hi: row.band_high_c}) : null;
    const compared = fresh && m.hass?.connected !== false && ["normal", "watch", "elevated", "recovering", "ready"].includes(status);
    const tile = (label, rate, energy) => "<div><dt>" + E(label) + "</dt><dd>"
      + (Number.isFinite(rate) ? E(w.fmt(rate, 2)) + " K/h" : "—") + "</dd>"
      + (Number.isFinite(rate) && Number.isFinite(energy) ? "<small>" + E(w.fmt(energy, 2)) + " kWh/24 h</small>" : "") + "</div>";
    const rows = compared ? '<dl class="hw-stats">' + tile(T[9], row.baseline_k_per_h, row.baseline_kwh_day)
      + (status !== "ready" ? tile(T[10], row.current_k_per_h, row.current_kwh_day) : "") + "</dl>" : "";
    const coverage = Number.isFinite(row.baseline_hours) ? P.model.fill(T[16], {d: row.days, h: w.fmt(row.baseline_hours, 1)}) : null;
    const window = fresh && Number.isFinite(row.window_hours) ? P.model.fill(T[17], {h: w.fmt(row.window_hours, 1)}) : null;
    const diff = compared && status !== "ready" && Number.isFinite(row.difference_k_per_h)
      ? P.model.fill(T[18], {k: (row.difference_k_per_h > 0 ? "+" : "") + w.fmt(row.difference_k_per_h, 2),
        pct: Number.isFinite(row.difference_pct) ? " (" + (row.difference_pct > 0 ? "+" : "") + w.fmt(row.difference_pct, 1) + "%)" : ""}) : null;
    const ct = w.T.learningV2?.coverageLabels;
    const windowReason = m.hass?.connected !== false && status !== "stale" && ct?.[row.window_reason]
      ? ct.lossStatus + ": " + ct[row.window_reason] : null;
    const bandDays = ct && row.training_by_band ? Object.entries(row.training_by_band)
      .filter(([k,v]) => Number.isFinite(Number(k)) && Number.isFinite(v))
      .map(([k,v]) => k + "–" + (Number(k) + 5) + " °C: " + v + "/" + (row.need_days || 7)).join(" · ") : "";
    let stamp = null;
    if (fresh) {
      const dt = new Date(row.observed_at * 1000);
      try { stamp = dt.toLocaleString(m.lang, {timeZone: m.hass?.config?.time_zone, dateStyle: "medium", timeStyle: "short", hourCycle: "h23"}); }
      catch (_) { stamp = dt.toISOString(); }
    }
    return '<section class="hw-standing-loss" data-standing-loss="' + E(status || "unavailable") + '"><h3>' + E(T[0]) + "</h3><p>" + E(message) + "</p>"
      + (band ? '<p class="muted">' + E(band) + "</p>" : "") + rows
      + '<div class="hw-loss-detail muted">'
      + [coverage, window, diff, windowReason, bandDays ? ct.bandDays + ": " + bandDays : null, stamp ? T[13] + ": " + stamp : null].filter(Boolean).map(line => "<p>" + E(line) + "</p>").join("") + "</div>"
      + '<p class="hw-loss-note muted">' + E(T[12] + " " + T[15]) + "</p></section>";
  }

  function parts(m) {
    const w = m.water, L = m.T.waterComfort, E = P.model.esc;
    const c = m.waterComfort || {
      status: "unavailable", title: L.status.unavailable, badge: L.advice,
      explanation: L.explanation, noNext: L.noNext,
    };
    const acting = P.control?.actingMode(m, "smart_hot_water") || null;
    const controlLink = `<aside class="hw-blueprint">${acting ? "" : `<p>${E(L.enableHint)}</p>`}`
      + `<button type="button" class="pc-action" style="min-height:44px" data-tab="control">${E(L.openControl)}</button></aside>`;
    const disclosure = (key) => `data-hw-disclosure="${E(key)}"${m.hwOpen && m.hwOpen.has(key) ? " open" : ""}`;
    const level = c.reserveLevel || (c.history && c.history.reserveLevel) || "unknown";
    const text = HOT_WATER_DESIGN_COPY[m.lang] || HOT_WATER_DESIGN_COPY.en;
    const lastText = c.history && P.model.fill(L.lastReading, { temp: c.history.temperature, time: c.history.time });
    const primary = c.tankTemperature || c.history?.temperature || "—";
    const second = c.secondProbe?.temperature || "—";
    const positions = c.secondProbe?.showLayout === true;
    const both = c.tankC != null && c.secondProbe?.current;
    let top = positions ? [L.probeUpper, second, !c.secondProbe.current] : [L.probePrimaryShort, primary, !!c.history];
    let lower = positions ? [L.probeLower, primary, !!c.history] : [L.probeSecondShort, second, !c.secondProbe?.current];
    if (both) {
      const primaryWarmer = c.tankC >= c.secondProbe.celsius;
      top = [L.probeUpper, primaryWarmer ? primary : second, false];
      lower = [L.probeLower, primaryWarmer ? second : primary, false];
    }
    const readout = ([label, value, older], y) =>
      `<g class="probe-band${older ? " probe-older" : ""}" data-tank-probe="${y === 55 ? "top" : "lower"}" aria-hidden="true">`
      + `<rect class="readout-bg" x="14" y="${y}" width="132" height="48" rx="8"/>`
      + `<text class="probe-caption" x="80" y="${y + 15}" text-anchor="middle">${E(label)}</text>`
      + `<text class="readout probe-readout" x="80" y="${y + 38}" text-anchor="middle">${E(value)}</text></g>`;
    const secondReport = c.secondProbe?.temperature && c.secondProbe.time
      ? P.model.fill(c.secondProbe.current ? L.secondReport : L.secondReportOlder, { time: c.secondProbe.time }) : null;
    const singleLabel = c.tankTemperature ? `${L.measuredTank}: ${c.tankTemperature}` : lastText || L.noTankTemperature;
    const tankLabel = c.secondProbe ? `${top[0]}: ${top[1]}. ${lower[0]}: ${lower[1]}.`
      + (lastText ? ` ${lastText}` : "") + (secondReport ? ` ${secondReport}` : "") : singleLabel;
    const tint = c.thermalColor ? ` style="--hw-temperature-color:${E(c.thermalColor)}"` : "";
    // The colored panels distinguish the two readings, not estimated reserve
    // or liquid level. The reserve estimate keeps its own explicit text below.
    const tank = `<svg class="hw-tank reserve-${level}${c.history ? " historical" : ""}${c.heating ? " heating" : ""}${tint ? " thermal" : ""}"${tint} viewBox="0 0 160 219" role="img" aria-label="${E(tankLabel)}" focusable="false">`
      + `<path class="steam" d="M56 19c-10-6 7-10 0-17m24 17c-10-6 7-10 0-17m24 17c-10-6 7-10 0-17"/>`
      + `<ellipse class="tank-shadow" cx="80" cy="210" rx="66" ry="7"/>`
      + `<path d="M46 35V20h19v15m30 0V20h19v15" fill="var(--secondary-background-color)" stroke="var(--divider-color)" stroke-width="2"/>`
      + `<rect class="shell" x="6" y="34" width="148" height="168" rx="24" fill="var(--card-background-color,var(--primary-background-color,#fff))"/>`
      + (c.secondProbe ? `<path class="temp-zone-warm" d="M13 117V58q0-17 17-17h100q17 0 17 17v59q-34 7-67 0t-67 0Z"/>`
        + `<path class="temp-zone-cool" d="M13 121q34-7 67 0t67 0v58q0 17-17 17H30q-17 0-17-17Z"/>`
        + readout(top, 55) + readout(lower, 130)
        : `<rect class="temp-zone-alone" x="13" y="41" width="134" height="155" rx="18"/>`
          + `<rect class="readout-bg" x="14" y="95" width="132" height="45" rx="8"/>`
          + `<text class="readout" x="80" y="125" text-anchor="middle" aria-hidden="true">${E(primary)}</text>`)
      + `</svg>`;
    const available = c.status !== "unavailable";
    const reports = c.secondProbe
      ? (lastText ? `<div class="hw-measure">${E(lastText)}</div>` : "")
        + `<div class="hw-measure">${E(secondReport || L.secondUnavailable)}</div>`
      : (!c.tankTemperature ? `<div class="hw-measure">${E(lastText || L.noTankTemperature)}</div>` : "");
    const status = `<section class="hw-summary hw-tank-panel" aria-label="${E(text[0])}"><h3>${E(text[0])}</h3><div class="hw-kicker">${E(L.measuredTank)}</div>`
      + tank + `<div class="hw-status">${both ? `<div class="hw-kicker">${E(text[7])}</div>` : ""}${reports}`
      + (P.target ? P.target.line(m) : "") + `<h4>${E(c.title)}</h4>`
      + (c.until ? `<div class="hw-until">${E(c.until.text)}</div>` : "") + (c.reason ? `<div class="muted">${E(c.reason)}</div>` : "")
      + `<div class="hw-reserve-label">${E(c.history && c.history.reserveLevel ? L.lastReserve : L.estimatedReserve)} · <b>${E(L.reserveLevel[level])}</b></div></div></section>`;
    const next = c.next && !c.next.fallback
      ? `<aside class="hw-reason"><div><h3>${E(text[5])}</h3><span class="hw-basis">${E(L.proposalOnly)}</span><br><b>${E(L.next)} · <time datetime="${E(new Date(c.next.start * 1000).toISOString())}">${E(c.next.time)}</time></b><div>${E(c.next.reason)}</div>`
        + (c.next.targetText ? `<div>${E(c.next.targetText)}</div>` : "")
        + (c.next.detail || []).map(line => `<small style="display:block;margin-top:6px">${E(line)}</small>`).join("") + `</div></aside>`
      : `<aside class="hw-reason muted"><div><h3>${E(text[5])}</h3><div>${E(c.noNext || L.scheduleUnchanged)}</div></div></aside>`;
    const now = m.waterClock ?? Date.now() / 1000;
    const todayDraws = w ? w.draws.filter((d) => d.ts > 0 && d.ts <= now && (!m.tl || (d.ts >= m.tl.start && d.ts < m.tl.end))) : [];
    const events = todayDraws.map((d) => `<li><details ${disclosure("draw-" + d.ts)}><summary><time datetime="${E(new Date(d.ts * 1000).toISOString())}">${E(d.time)}</time>`
      + `<span>${E(L.drawEvent)}</span><span class="hw-basis">${E(L.observed)}</span></summary><p>${E(L.estimated)}: ${E(w.fmt(d.kwh, 2))} kWh${d.l === null ? "" : ` · ${E(d.l)} L (40 °C)`}</p>${d.open ? `<p>${E(w.provisional)}</p>` : ""}</details></li>`);
    if (c.next) events.push(`<li><details ${disclosure("next")}><summary><time datetime="${E(new Date(c.next.start * 1000).toISOString())}">${E(c.next.time)}</time>`
      + `<span>${E(L.next)}</span><span class="hw-basis">${E(c.next.fallback ? L.schedule : L.estimated)}</span></summary>`
      + `<p>${E(c.next.reason)}${c.next.targetText ? " · " + E(c.next.targetText) : ""}</p></details></li>`);
    const labels = Array.from({length: 24}, (_, h) => m.tl && m.hhmm
      ? m.hhmm(m.tl.start + (m.tl.end - m.tl.start) * h / 24) : null);
    const visibleTank = w && c.history ? w.tank.filter((p) => p.ts <= c.history.ts) : w && w.tank;
    const forecastFresh = available && m.tl && m.tl.now !== null && m.tl.now <= now && now - m.tl.now <= ADVICE_MAX_AGE_S;
    const alignedPlan = forecastFresh && c.next && m.tl.plan.some((p) => p.kind === "dhw_reheat" && p.start === c.next.start);
    const showProjection = !!(w && alignedPlan && w.tankPlan.length > 1);
    const curve = w ? tankSvg({ ...w, tank: visibleTank, tankPlan: showProjection ? w.tankPlan : [] }, labels, m.narrow, true) : "";
    const lastDraw = todayDraws.at(-1);
    /* #1735: a washbasin moves the sensor too little to count as a draw */
    const small = w && Array.isArray(w.data.weak_use_candidates) ? w.data.weak_use_candidates.length : 0;
    const smallUse = small ? P.model.fill(L.smallUse, { n: small }) : "";
    const timeLabel = (t) => m.hhmm ? m.hhmm(t) : "—";
    // Three chronological stops, not a proportional time axis. Each has its
    // own text column, so close events and translated lines cannot collide.
    const stop = (kind, time, label, name, ts) => `<li class="hw-stop is-${kind}"><span class="hw-stop-marker" aria-hidden="true"></span>`
      + `<div class="hw-stop-time">${ts ? `<time datetime="${E(new Date(ts * 1000).toISOString())}">${E(time)}</time>` : E(time)}</div>`
      + `<div class="hw-stop-label">${E(label)}</div><div class="hw-stop-basis">${E(name)}</div></li>`;
    const railNext = c.eco || c.normal;
    const rail = `<ol class="hw-rail${railNext ? " has-next" : ""}">`
      + stop(lastDraw ? "actual" : "unknown", lastDraw ? lastDraw.time : "—", lastDraw ? L.drawEvent : smallUse || L.noDraw, lastDraw ? L.observed : "", lastDraw && lastDraw.ts)
      + stop("now", timeLabel(now), L.now, "", now)
      + stop(railNext ? "next" : "unknown", railNext ? railNext.time : "—", L.nextScheduled,
        railNext ? L.schedule : L.noNextShort, railNext && railNext.start)
      + `</ol>`;
    let dayFormat;
    try { dayFormat = new Intl.DateTimeFormat("en-CA", { timeZone: m.hass?.config?.time_zone }); }
    catch (e) { dayFormat = new Intl.DateTimeFormat("en-CA"); }
    const axis = dayAxis(now, dayFormat);
    const sch = w?.data?.schedule, current = sch?.current;
    // A schedule can contain only setpoint changes, not heating durations.
    const scheduleFresh = m.hass?.connected !== false && m.hw?.state !== "unavailable" && current && current.enabled !== false && !sch.error
      && Number.isFinite(sch.ts) && sch.ts <= now && now - sch.ts < 6 * 3600;
    const currentDay = scheduleFresh ? current.days?.[weekdayOf(m.hass || {}, now)] : null;
    const entries = Array.isArray(currentDay) ? currentDay.filter((entry) => entry
      && (Number.isFinite(entry.action) || (typeof entry.action === "string" && entry.action.trim()))
      && /^(?:[01]\d|2[0-3]):[0-5]\d$/.test(entry.time)).slice(0, 24) : [];
    const raw = w?.data?.observed_reheats;
    const historyRows = wholeRuns(Array.isArray(raw) ? raw : [], m.tl?.runs, now).filter((x) => x && Number.isFinite(x.first_ts)
      && Number.isFinite(x.last_ts) && x.first_ts > 0 && x.first_ts <= x.last_ts && x.last_ts <= now
      && x.first_ts < axis.end && x.last_ts >= axis.start).sort((a,b) => a.last_ts - b.last_ts).slice(-6);
    const activity = c.activity === true ? L.heating : c.activity === false ? L.inactive : L.activityUnknown;
    const nextConfirmed = railNext ? railNext.time : "—";
    // Previous activity only supplies the dated "Last measured" summary,
    // never a bar, an event today, an energy reading, or a recommendation.
    const previous = w?.data?.last_observed_reheat;
    const validPrevious = previous && Number.isFinite(previous.first_ts) && Number.isFinite(previous.last_ts)
      && previous.first_ts >= now - 7 * 86400 && previous.first_ts <= previous.last_ts && previous.last_ts < axis.start;
    const lastActivity = historyRows.at(-1) || (validPrevious ? previous : null);
    const measuredTime = (x, dated = false) => {
      const firstDate = dayFormat.format(x.first_ts * 1000), lastDate = dayFormat.format(x.last_ts * 1000);
      const at = (ts, date) => `<time datetime="${E(new Date(ts * 1000).toISOString())}">${E(date + timeLabel(ts))}</time>`;
      return at(x.first_ts, dated ? firstDate + " · " : "")
        + (x.last_ts > x.first_ts ? "–" + at(x.last_ts, dated && firstDate !== lastDate ? lastDate + " · " : "") : "");
    };
    const olderActivity = lastActivity && lastActivity.last_ts < axis.start;
    const lastMeasured = lastActivity ? measuredTime(lastActivity, olderActivity)
      + (olderActivity ? ` <small>${E(lastActivity.auxiliary === true ? L.auxiliaryObserved : L.reheatObserved)}</small>` : "") : "—";
    const schedule = `<div class="hw-native-schedule"><b>${E(L.scheduleTitle)}</b><div>`
      + (railNext ? `${E(L.nextScheduled)} · <time datetime="${E(new Date(railNext.start * 1000).toISOString())}">${E(nextConfirmed)}</time>`
        + (railNext.target ? ` · ${E(P.model.fill(L.normalTarget, {temp: railNext.target}))}` : "") : E(L.noNextShort))
      + `</div>`
      + (entries.length ? `<ul aria-label="${E(L.scheduleTitle)}">${entries.map((entry) =>
        `<li><b>${E(entry.time)}</b> · ${E(w.sch.label(entry.action))}</li>`).join("")}</ul>` : "")
      + `<small>${E(L.scheduleUnchanged)}</small></div>`;
    const attribution = POLICY[m.lang] || POLICY.en;
    const allActivity = historyRows.length ? `<ol>${historyRows.map((x) => `<li>${measuredTime(x)}`
        + ` <span>${E(x.auxiliary === true ? L.auxiliaryObserved : L.reheatObserved)}</span>`
        + ` <small>${E(attribution[x.control_outcome] || attribution.unattributed)}</small></li>`).join("")}</ol>`
      : `<small>${E(L.noActivity)}</small>`;
    const timeline = `<section class="hw-boiler-activity" aria-label="${E(text[1])}"><div class="hw-card-head"><h3>${E(text[1])}</h3>`
      + `<span class="hw-basis${c.activity === true ? " is-heating" : ""}">${E(activity)}</span></div>`
      + activityTracks(axis, entries, historyRows, L, text, (v) => w?.sch.label(v), timeLabel)
      + `<dl class="hw-activity-summary"><div><dt>${E(text[3])}</dt><dd>${lastMeasured}</dd></div>`
      + `<div><dt>${E(text[4])}</dt><dd>${E(nextConfirmed)}</dd></div></dl>`
      + `<details class="hw-activity-detail" ${disclosure("activity")}><summary>${E(L.timeline)}</summary>${schedule}${allActivity}<div class="hw-timeline">${rail}</div></details></section>`;
    const chartDetails = curve
      ? `<h4>${E(w.T.curve)}</h4><div class="chart hw-temperature">${curve}</div><div class="muted hw-legend">${E(showProjection ? L.tankLegend : L.tankMeasuredLegend)}</div>`
      : "";
    const eventDetails = events.length
      ? `<section class="hw-event-details"><h4>${E(L.timeline)}</h4><ol>${events.join("")}</ol></section>` : "";
    const a = w && w.data;
    const stats = a ? `<dl class="hw-stats">` + [
      [L.drawCount, w.fmt(a.draws_today, 0), smallUse || L.observed],
      [L.drawEnergy, w.drawEnergy === null ? m.T.none : w.fmt(w.drawEnergy, 2) + " kWh", L.estimated],
      [w.T.loss, w.fmt(a.standing_loss_kwh_day, 1) === m.T.none ? m.T.none : P.model.fill(w.T.per_day, { kwh: w.fmt(a.standing_loss_kwh_day, 1) }), L.estimated],
    ].map(([label, value, basis]) => `<div><dt>${E(label)}</dt><dd>${E(value)}</dd><small>${E(basis)}</small></div>`).join("") + "</dl>" : "";
    const heading = `<div class="hw-design-heading"><div><h2>${E(text[8])}</h2><p>${E(text[9])}</p></div>`
      + (m.waterComfort?.mode === "advice" ? `<span class="hw-kicker" data-hw-mode="${acting ? acting.mode : "advice"}">${E(acting ? acting.label : c.badge)}</span>` : "") + "</div>";
    const chart = w ? `<details class="tlx hw-details" ${disclosure("schedule")}><summary>${E(L.details)}</summary><div>${chartDetails}${eventDetails}${a && P.model.num(a.litres_40_today) !== null ? `<p class="muted">${E(P.model.fill(L.mixedLitres, {n: w.fmt(a.litres_40_today, 0)}))}</p>` : ""}${detail(m, true)}</div></details>` : "";
    // The page itself, in dcm-planner-pages.js, decides what comes first and what stays folded (#1828).
    return { comfort: c, style: `<style>${HOT_WATER_DESIGN_STYLE}</style>`, mode: heading, use: timeline + (m.waterComfort || !w ? stats : ""), target: P.target ? P.target.render(m, disclosure) : "",
      best: w ? w.bestTime(m.narrow) : "", week: P.week ? P.week.render({ ...m, waterWeek: w?.hm }) : "", boost: boostPanel(m),
      learned: (w ? weekly(w, disclosure, m.narrow, c.next?.planWindow, c.week) : "") + (m.waterComfort ? learningPanel(w, c, disclosure) : "") + `<p class="muted hw-explain">${E(acting ? acting.text : c.explanation)}</p>`,
      tank: `<div class="hw-design${m.narrow ? " hw-narrow" : ""}">${status}${next}</div>` + standingLoss(m, w) + (m.waterComfort || !w ? chart : detail(m)) + controlLink };
  }

  const hm = (sec) => String(Math.floor(sec / 3600) % 24 === 0 && sec >= 86400 ? 24 : Math.floor(sec / 3600)).padStart(2, "0") + ":" + String(Math.floor((sec % 3600) / 60)).padStart(2, "0");
  P.water = { model, comfortAdvice, extraBoost, parts, heatmap, adviceText, weekdayNames, scheduleModel, hm };
  if (window.__dcmPlannerBoot) window.__dcmPlannerBoot();
})();
