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
    let s = f(T.need, { need: sa.needed_c, day: dayName(w.weekday), time: w.time || "" });
    const adv = sa.advice || {};
    if (adv.kind === "lower") {
      s += " " + f(T.lower, { from: adv.from_c, to: adv.setpoint_c, kwh: P.model.num(adv.kwh_week) === null ? "—" : Number(adv.kwh_week).toFixed(1) });
      if (P.model.num(adv.eur_month) !== null) s += " " + f(T.per_month, { eur: Number(adv.eur_month).toFixed(2) });
    } else if (adv.kind === "raise") {
      s += " " + f(T.raise, { from: adv.from_c, to: adv.setpoint_c });
    } else if (sa.reason === "insufficient_capacity" && P.model.num(sa.hp_max_tank_c) !== null) {
      s += " " + f(T.capacity, { cap: Number(sa.hp_max_tank_c).toLocaleString(lang) });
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
  function model(hass, ids, T0, lang, hhmm, tl) {
    const st = ids.dhw_usage && hass.states[ids.dhw_usage];
    if (!st) return null;
    const a = st.attributes || {}, num = P.model.num, f = P.model.fill, T = T0.w;
    if (a.reason === "no_tank" || (num(a.tank_c) === null && !a.profile)) return null;
    const fmt = (v, d) => (num(v) === null ? T0.none : Number(v).toLocaleString(lang, { minimumFractionDigits: d, maximumFractionDigits: d }));
    const sa = a.setpoint_advice || null, sched = a.schedule || {}, prof = a.profile || null;
    const days = weekdayNames(lang);
    const sp = sa ? num(sa.setpoint_c) : null;
    const tiles = [
      { k: T.tank_now, v: num(a.tank_c) === null ? T0.none : fmt(a.tank_c, 1) + " °C",
        sub: sp === null ? null : f(T.setpoint, { sp: fmt(sp, 0), src: T.src[sa.setpoint_source] || "" }) },
      { k: T.drawn, v: num(st.state) === null ? T0.none : fmt(st.state, 2) + " kWh",
        sub: f(num(a.draws_today) === 1 ? T.draws_1 : T.draws_n, { n: num(a.draws_today) || 0, l: num(a.litres_40_today) || 0 }) },
      { k: T.loss, v: num(a.standing_loss_k_per_h) === null ? T0.none : fmt(a.standing_loss_k_per_h, 2) + " K/h",
        sub: num(a.standing_loss_kwh_day) === null ? null : f(T.per_day, { kwh: fmt(a.standing_loss_kwh_day, 2) }) },
      { k: T.needed, v: sa && num(sa.needed_c) !== null ? fmt(sa.needed_c, 0) + " °C" : T0.none,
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
      kwh: num(d.kwh), l: num(d.litres_40) })).filter((d) => d.ts !== null);
    return {
      T, tiles, next, notes, learning, days, hm: heatmap(prof), ready: !!(prof && prof.ready),
      advice: adviceText(sa, T, lang, days),
      draws: draws.map((d) => Object.assign(d, { time: hhmm(d.ts), x: tl && tl.start !== null ? tl.x(d.ts) : null })),
      tank: tl ? tl.tank : [], tankPlan: tl ? tl.tankPlan : [], nowX: tl ? tl.nowX : null, fmt, reheat, leg: !!leg,
      sch: scheduleModel(hass, a, T, lang, hhmm),
    };
  }

  /* ---------- HTML ---------- */

  function tankSvg(w, labels) {
    const esc = P.model.esc, W = 640, L = 34, PW = W - L - 8, H = 96, y0 = 8, h = 60;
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
    s += `<path d="${w.tank.map((p, i) => (i ? "L" : "M") + X(p.x).toFixed(1) + " " + Y(p.v).toFixed(1)).join("")}" fill="none" stroke="${PURPLE}" stroke-width="2" stroke-linejoin="round"/>`;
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

  function heatSvg(w) {
    const esc = P.model.esc, W = 640, L = 40, R = 52, PW = W - L - R, ch = 15, H = 7 * ch + 20, cw = PW / SLOTS;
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

  function render(m) {
    const w = m.water, esc = P.model.esc, T = w.T;

    const tiles = `<div class="tiles t4">` + w.tiles.map((t) => `<div class="tile"><div class="tk">${esc(t.k)}</div>`
      + `<div class="tv">${esc(t.v)}</div>${t.sub ? `<div class="ts">${esc(t.sub)}</div>` : ""}</div>`).join("") + `</div>`;
    const next = `<div class="act k-dhw_reheat"><div class="ah"><b>${esc(w.next.title)}</b>`
      + `<span class="bs">${esc(T.basis)}</span></div><div class="aw">${esc(w.next.why)}</div>`
      + (w.reheat ? `<div class="aw"><b>${esc(w.reheat)}</b></div>` : "")
      + `</div>`;
    const labels = (m.hours || []).map((x) => x.label);
    const curve = tankSvg(w, labels);
    const draws = w.draws.length
      ? `<div class="tw"><table><tr><th>${esc(T.col.time)}</th><th class="r">${esc(T.col.l)}</th><th class="r">kWh</th><th class="r">K</th></tr>`
        + w.draws.map((d) => `<tr><td>${esc(d.time)}</td><td class="r">${d.l === null ? "—" : esc(d.l)}</td>`
          + `<td class="r">${esc(w.fmt(d.kwh, 2))}</td><td class="r">${esc(w.fmt(d.k, 1))}</td></tr>`).join("") + `</table></div>`
      : `<div class="muted">${esc(T.no_draws)}</div>`;
    return tiles
      + (w.advice ? `<div class="note adv">${esc(w.advice)}</div>` : "")
      + next
      + schedHtml(w)
      + (curve ? `<h4>${esc(T.curve)}</h4><div class="chart">${curve}</div>` : "")
      + `<h4>${esc(T.today_draws)}</h4>` + draws
      + `<h4>${esc(T.week)}</h4>` + (w.ready ? `<div class="chart">${heatSvg(w)}</div><div class="muted">${esc(T.week_hint)}</div>` : "")
      + (w.learning ? `<div class="note">${esc(w.learning)}</div>` : "")
      + `<h4>${esc(T.safety)}</h4>`
      + w.notes.map((n) => `<div class="note ${n.cls}">${esc(n.text)}</div>`).join("")
      + `<div class="muted">${esc(T.safety_ro)}</div><div class="note">${esc(T.exec)}</div>`;
  }

  const hm = (sec) => String(Math.floor(sec / 3600) % 24 === 0 && sec >= 86400 ? 24 : Math.floor(sec / 3600)).padStart(2, "0") + ":" + String(Math.floor((sec % 3600) / 60)).padStart(2, "0");
  P.water = { model, render, heatmap, adviceText, weekdayNames, scheduleModel, hm };
  if (window.__dcmPlannerBoot) window.__dcmPlannerBoot();
})();
