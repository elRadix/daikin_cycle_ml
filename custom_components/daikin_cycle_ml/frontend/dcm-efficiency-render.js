/*
 * Daikin Cycle ML — Efficiency card: HTML of the hero, the tabs and help.
 * Part of custom:daikin-efficiency-card (see daikin-efficiency-card.js).
 * Pure string builders: tested under Node, no DOM.
 */
(function () {
  "use strict";

  const P = (window.DaikinEfficiencyCardParts = window.DaikinEfficiencyCardParts || {});
  const TABS = ["live", "today", "eff", "curve", "advice", "control"];
  const SETTINGS = { en: "Settings and diagnostics",
  pl: "Ustawienia i diagnostyka", nl: "Instellingen en diagnose",
    fr: "Réglages et diagnostic", it: "Impostazioni e diagnostica" ,
    de: "Einstellungen und Diagnose" };
  const GEAR = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M5 4v7m0 4v5m7-16v2m0 4v10m7-16v11m0 4v1M3 11h4m3-5h4m3 9h4"/></svg>';
  const LVL_ICON = { good: "✅", watch: "⚠️", bad: "⛔", info: "ℹ️" };
  const SIGNED = { cop_ok: 1, td_ok: 1, sh_ok: 1, sh_below: 1, sh_low: 1 };

  function makeFmt(lang) {
    const nf = (d) => new Intl.NumberFormat(lang, { minimumFractionDigits: d, maximumFractionDigits: d });
    const f0 = nf(0), f1 = nf(1), f2 = nf(2);
    const hm = new Intl.DateTimeFormat(lang, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
    const ok = (v) => v !== null && v !== undefined && isFinite(v);
    return {
      n0: (v) => (ok(v) ? f0.format(v) : "—"), n1: (v) => (ok(v) ? f1.format(v) : "—"), n2: (v) => (ok(v) ? f2.format(v) : "—"),
      time: (ms) => hm.format(new Date(ms)),
      dur: (s) => { if (!ok(s)) return "—"; const m = Math.round(s / 60); return m < 60 ? m + " min" : Math.floor(m / 60) + " h " + String(m % 60).padStart(2, "0"); },
      fill(tpl, p, signed) {
        return String(tpl || "").replace(/\{(\w+)\}/g, (_, k) => {
          const v = p ? p[k] : undefined;
          if (v === null || v === undefined) return "—";
          if (typeof v !== "number") return String(v);
          /* 1 decimal unless the value has two (datasheet COPs such as 4.92) */
          const s = Number.isInteger(v) ? f0.format(v) : Math.abs(Math.round(v * 10) / 10 - v) < 1e-9 ? f1.format(v) : f2.format(v);
          return signed && k === "pct" && v > 0 ? "+" + s : s;
        });
      },
    };
  }

  function verdictTemplate(x, V, f) {
    // The exact flow comparison already selected the warning. Do not print
    // "7 is below 7" when both values round to the same displayed number.
    if (x.k === "h_below_min" && f.n2(x.p.flow) === f.n2(x.p.min)) return V.h_below_min_rounded;
    return V[x.k] || V.none;
  }

  function verdict(a, key, V, t, f) {
    const x = a[key];
    if (!x) return "";
    return `<div class="vd ${x.lvl}" data-vd="${key}" data-k="${x.k}"><span class="vi" role="img" aria-label="${P.data.esc(t["lvl_" + x.lvl])}" title="${P.data.esc(t["lvl_" + x.lvl])}">${LVL_ICON[x.lvl]}</span>`
      + `<span>${P.data.esc(f.fill(verdictTemplate(x, V, f), x.p, SIGNED[x.k]))}</span></div>`;
  }

  function eventCoverage(a, V) {
    const { defrostMissing, backupMissing } = a.events.p;
    const notes = [];
    if (defrostMissing) notes.push(V.ev_defrost_missing);
    if (backupMissing) notes.push(V.ev_backup_missing);
    return notes.length ? '<div class="note">' + P.data.esc(notes.join(" ")) + '</div>' : "";
  }

  /* the worst level of the given checks, for a row's dot ("" when all good) */
  const lv = (a, ...keys) => { const l = keys.map((k) => a[k] && a[k].lvl); return l.includes("bad") ? "bad" : l.includes("watch") ? "watch" : ""; };
  const tile = (label, value, sub, color) => `<div class="tile"><div class="tl">${P.data.esc(label)}</div>`
    + `<div class="tv"${color ? ` style="color:color-mix(in srgb, ${color} 45%, var(--primary-text-color, #202020))"` : ""}>${P.data.esc(value)}</div>${sub ? `<div class="ts">${P.data.esc(sub)}</div>` : ""}</div>`;

  /* legend marks look like what they label: a dot for points, a line or a
     dashed line for lines, a square for an area (Tweakers: the curve tab
     had dot colours that the legend did not show) */
  const legend = (items) => `<div class="legend">${items.map((i) => {
    const st = i.s === "dash" || i.s === "dotted" ? `border-top:2px ${i.s === "dash" ? "dashed" : "dotted"} ${i.c};background:none;height:0`
      : `background:${i.c}${i.dash || i.s === "line" ? ";height:2px" : ""}`;
    const mark = `<i class="${i.s || "box"}" style="${st}"></i>${P.data.esc(i.l)}`;
    return i.key ? `<button type="button" data-act="live-line" data-key="${i.key}" aria-pressed="${!i.off}">${mark}</button>` : `<span>${mark}</span>`;
  }).join("")}</div>`;

  const measures = (body, extra = "") => `<div class="eff-metrics ${extra}">${body}</div>`;
  const unit = (value, fmt, label) => value === null || value === undefined ? "—" : fmt(value) + " " + label;

  const sect = (title, extra) => `<div class="sect">${P.data.esc(title)}${extra ? ` <span class="muted">${P.data.esc(extra)}</span>` : ""}</div>`;

  function adviceFooter(a, t, esc, canOpen) {
    const lvl = a.overall.lvl, count = a.open.length;
    const status = `${LVL_ICON[lvl]} ${esc(t["lvl_" + lvl])}${count ? ` · ${count}` : ""}`;
    return `<footer class="eff-footer"><span>${esc(t.tab_advice)}</span>`
      + (canOpen ? `<button class="chip ${lvl}" data-act="todo" type="button" aria-label="${esc(t.tab_advice + " · " + t.todo_open + ": " + t["lvl_" + lvl] + (count ? " · " + count : ""))}">${status}</button>`
        : `<span class="chip ${lvl}">${status}</span>`) + "</footer>";
  }

  function hero(m, a, t, f) {
    const L = m.live, C = P.charts.C, esc = P.data.esc;
    const mode = L.defrost ? t.defrost : L.buh ? t.buh : L.mode ? t[L.mode] : null;
    const cop = L.cop10 !== null ? L.cop10 : L.cop;
    const compressorShownRunning = L.running && !L.compressorOffWithoutAux;
    const running = compressorShownRunning ? t.running + (mode ? " · " + mode : "") : a.compressor.k === "c_unconfirmed" ? "—" : t.idle;
    const power = L.displayOnly ? L.power : L.power10 !== null ? L.power10 : L.power;
    const heat = L.displayOnly ? L.reportedHeat : L.kw10 !== null ? L.kw10 : L.kw;
    return P.ui.lead(t.tab_live, running, t.heat_note) + measures(
      tile(t.lwt, unit(L.lwt, f.n1, "°C")) + tile(t.flow, unit(L.flow, f.n1, "l/min")) + tile(t.dt, unit(L.dt, f.n1, "K")), "three")
      + `<div class="eff-live-support"><span><b>${esc(compressorShownRunning ? f.n1(cop) : "—")}</b> ${esc(t.cop10)}</span>`
      + `<span><b>${esc(unit(power, f.n0, "W"))}</b> ${esc(t.elec)}</span>`
      + `<span><b style="color:color-mix(in srgb, ${C.lwt} 45%, var(--primary-text-color, #202020))">${L.displayOnly && heat != null ? "≈" + esc(unit(heat, f.n2, "kW")) : esc(unit(L.running ? heat : null, f.n2, "kW"))}</b> ${esc(t.heat_out)}</span></div>`;
  }

  /* Liquid − LWT axis: at least −2…10 K, widened to what was measured
     (Tweakers: values below −3 K fell off the bottom); 4 intervals of a
     round step, so 0 is always a grid line */
  function liquidRange(vals) {
    const v = vals.filter((x) => x !== null && Number.isFinite(x));
    const lo = Math.min(-2, ...v.map((x) => x - 1)), hi = Math.max(10, ...v.map((x) => x + 1));
    for (const k of [4, 5, 10, 20, 50]) {
      const a = Math.floor(lo / k) * k;
      if (a + 4 * k >= hi) return { lo: a, hi: a + 4 * k };
    }
    return { lo: Math.floor(lo), hi: Math.ceil(hi) };
  }

  function renderLive(m, a, V, t, f, ui, cfg) {
    const L = m.live, C = P.charts.C, esc = P.data.esc, LIM = P.assess.LIMITS;
    const gap = L.lwt10 !== null && L.target !== null ? L.lwt10 - L.target : null;
    let s = `<div class="tracker"><div class="sect">${esc(t.tracker)}</div><div class="cells">`
      + tile(t.target, f.n1(L.target) + " °") + tile(t.mean10, f.n1(L.lwt10 !== null ? L.lwt10 : L.lwt) + " °")
      + tile(t.gap, gap === null ? "—" : (gap > 0 ? "+" : "") + f.n1(gap) + " K", null, gap === null || L.mode === "dhw" ? null : Math.abs(gap) <= LIM.track_ok_k ? C.good : Math.abs(gap) <= LIM.track_bad_k ? C.watch : C.bad)
      + tile(t.speed, f.n0(L.rps) + " rps") + `</div>` + verdict(a, "tracker", V, t, f) + `</div>`;
    s += P.liveUI.renderTimeline(m, t, f, ui);
    if (ui.historyFailed) s += `<div class="note">ℹ️ ${esc(t.history_off)}</div>`;
    const w = { ...m.win, selected:m.liveSample, recorded:true, holds:!m.win.historical && !m.live.hydraulicsUnavailable }, pick = P.liveUI.pick(m.lang), bands = [{ role: "defrost_active", color: C.defrost }, { role: "dhw_active", color: C.dhw }, { role: "buh_active", color: C.buh }];
    const runs = [{ c: C.defrost, l: t.defrost }, { c: C.dhw, l: t.dhw }, { c: C.buh, l: t.buh }];
    const lang = m.lang, off = ui.hidden || {}, line = (plot, key, c, l) => ({ c, l, key: plot + ":" + key, off: off[plot + ":" + key] });   /* #1590: tap to hide */
    const clock = new Intl.DateTimeFormat(lang, { hour:"2-digit", minute:"2-digit", hourCycle: "h23",
      ...(m.liveTimeZone ? { timeZone:m.liveTimeZone } : {}) });
    const tm = ms => clock.format(ms), liveVerdict = key => w.historical ? "" : verdict(a, key, V, t, f);
    /* #617: now / min / avg / max of every line over the chosen range */
    const st = (win, lines) => P.ui.stats(win, lines, lang, f);
    s += sect(t.ch_water) + P.charts.lineChart(w, {
      title: t.ch_water, live:"water", off, peak: f.n1, pick, bands, empty: t.no_history, yL: { pad: 6, step: 2, unit: "°C" },
      refBands: [{ key: "sp", get: (p) => p.sp, k: LIM.track_ok_k, color: C.target }],
      series: [{ key: "sp", get: (p) => p.sp, color: C.target, dash: "5 3", width: 1.5 }, { key: "ret", get: (p) => p.ret, color: C.ret }, { key: "lwt", get: (p) => p.lwt, color: C.lwt }],
    }, tm) + legend([line("water", "lwt", C.lwt, t.lwt), line("water", "ret", C.ret, t.ret), line("water", "sp", C.target, t.setpoint + " ±1 K"), ...runs])
      + st(w, [{ k: "lwt", l: t.lwt, c: C.lwt, get: (p) => p.lwt, d: 1, u: "°C" }, { k: "ret", l: t.ret, c: C.ret, get: (p) => p.ret, d: 1, u: "°C" },
        { k: "sp", l: t.setpoint, c: C.target, get: (p) => p.sp, d: 1, u: "°C", dash: 1 }])
      + liveVerdict("water");
    s += sect(t.ch_compressor) + P.charts.lineChart(w, {
      title: t.ch_compressor, live:"compressor", off, peak: f.n0, pick, bands, markers: "compressor_running", empty: t.no_history,
      yL: { fixed: { lo: 0, hi: Math.max(60, ...w.samples.map((p) => p.rps || 0)) }, unit: t.rps }, yR: { pad: 500, step: 500, unit: "W" },
      series: [{ key: "power", get: (p) => p.power, color: C.power, axis: "r", width: 1.5 }, { key: "rps", get: (p) => p.rps, color: C.rps }],
    }, tm) + legend([line("compressor", "rps", C.rps, t.rps), line("compressor", "power", C.power, t.power), { c: C.good, l: "▲ " + t.start }, { c: C.bad, l: "▲ " + t.stop }, ...runs])
      + st(w, [{ k: "rps", l: t.rps, c: C.rps, get: (p) => p.rps, d: 0 }, { k: "power", l: t.power, c: C.power, get: (p) => p.power, d: 0, u: "W" }])
      + liveVerdict("compressor");
    const DT = P.assess.dtLimits(m.specs);
    s += sect(t.ch_hydraulics) + P.charts.lineChart(w, {
      title: t.ch_hydraulics, live:"hydraulics", off, peak: f.n1, pick, bands, empty: t.no_history, yL: { fixed: { lo: 0, hi: Math.max(25, ...w.samples.map((p) => p.flow || 0)) }, unit: "l/min" }, yR: { fixed: { lo: 0, hi: Math.max(12, Math.ceil((DT.high + 2) / 4) * 4) }, unit: "ΔT K" },
      refs: [{ key: "flow", y: m.specs.minFlow, color: C.bad, label: t.min_flow }, { key: "dt", y: DT.design, axis: "r", color: C.dt, label: t.design_dt.replace("{dt}", (DT.design % 1 === 0 ? f.n0(DT.design) : f.n1(DT.design))) }],
      series: [{ key: "dt", get: (p) => p.dt, color: C.dt, axis: "r", width: 1.5 }, { key: "flow", get: (p) => p.flow, color: C.flow }],
    }, tm) + legend([line("hydraulics", "flow", C.flow, t.flow + " (←)"), line("hydraulics", "dt", C.dt, t.dt + " (→)"), { c: C.dt, l: "- - " + t.design_dt.replace("{dt}", (DT.design % 1 === 0 ? f.n0(DT.design) : f.n1(DT.design))) }].concat(m.specs.minFlow !== null ? [{ c: C.bad, l: "- - " + t.min_flow }] : []).concat(runs))
      + st(w, [{ k: "flow", l: t.flow, c: C.flow, get: (p) => p.flow, d: 1, u: "l/min" }, { k: "dt", l: t.dt, c: C.dt, get: (p) => p.dt, d: 1, u: "K" }])
      + liveVerdict("hydraulics");
    s += sect(t.ch_comfort) + P.charts.lineChart(w, {
      title: t.ch_comfort, live:"comfort", off, peak: f.n1, pick, bands, overlay: off["comfort:room"] ? null : P.recovery.overlay(m), empty: t.no_history, yL: { pad: 2, step: 1, unit: "°C" }, yR: { pad: 6, step: 2, unit: "°C" },
      series: [{ key: "out", get: (p) => p.out, color: C.out, axis: "r", width: 1.5 }, { key: "roomSp", get: (p) => p.roomSp, color: C.roomSp, dash: "5 3", width: 1.5 }, { key: "room", get: (p) => p.room, color: C.room }],
    }, tm) + legend([line("comfort", "room", C.room, t.room), line("comfort", "roomSp", C.roomSp, t.room_sp), line("comfort", "out", C.out, t.outdoor + " (→)"), ...P.recovery.legend(m), ...runs])
      + st(w, [{ k: "room", l: t.room, c: C.room, get: (p) => p.room, d: 1, u: "°C" }, { k: "roomSp", l: t.room_sp, c: C.roomSp, get: (p) => p.roomSp, d: 1, u: "°C", dash: 1 },
        { k: "out", l: t.outdoor, c: C.out, get: (p) => p.out, d: 1, u: "°C" }])
      + P.recovery.block(m, m.win.latest || m.win.to, tm, f, tile, ui) + liveVerdict("comfort") + liveVerdict("cop");
    if (!m.liveHasLiquid) s += `<button class="more" data-act="adv">${esc(ui.adv ? t.adv_hide : t.adv_show)}</button>`;
    if (m.liveHasLiquid || ui.adv) {
      const liq = (p) => (p.liquid !== null && p.lwt !== null && p.kw > 0 ? p.liquid - p.lwt : null);
      s += sect(t.ch_liquid) + P.charts.lineChart(w, {
        title: t.ch_liquid, live:"liquid", peak: f.n1, pick, bands, empty: t.no_history, yL: { fixed: liquidRange(w.samples.map(liq)), unit: "K" },
        refs: [{ y: LIM.liquid_watch_k, color: C.watch, label: LIM.liquid_watch_k + " K" }],
        series: [{ get: liq, color: C.liquid }],
      }, tm) + legend([{ c: C.liquid, l: t.ch_liquid }, ...runs]) + st(w, [{ k: "liquid", l: t.ch_liquid, c: C.liquid, get: liq, d: 1, u: "K" }]) + liveVerdict("liquid");
    }
    return s;
  }

  function renderToday(m, a, V, t, f, ui) {
    const T = m.today, C = P.charts.C, U = P.ui, W = U.design(m.lang);
    let s = U.lead(W.today, f.n2(T.cop) + " · " + t.cop_today,
      [unit(T.th, f.n1, "kWh") + " " + t.th_today, unit(T.el, f.n1, "kWh") + " " + t.el_today].join(" · "))
      + measures(tile(t.el_today, unit(T.el, f.n1, "kWh")) + tile(t.th_today, unit(T.th, f.n1, "kWh"))
        + tile(t.runtime, f.dur(T.runtime_s)) + tile(t.starts, f.n0(T.starts)));
    if (T.unpairedDuration > 0) s += `<div class="note">${P.data.esc(t.unpaired_energy)}: +${P.data.esc(f.n2(T.unpairedEl))} kWh</div>`;
    const hours = P.charts.copBars(m.curve.recentAll, m.now, t, f,
      { selected: ui.copHour, lang: m.lang, timeZone: m.timeZone });
    const colours = { heating: C.lwt, dhw: C.dhw, cooling: C.out };
    s += U.frame(t.cop_hourly, W.hourNote, hours.html
      + (hours.modes.length ? legend(hours.modes.map((mode) => ({ c: colours[mode], l: t[mode] }))) : ""));
    s += verdict(a, "todayCop", V, t, f);
    let more = `<div class="tiles">` + tile(t.cycles, f.n0(T.cycles), T.avgRun !== null ? t.avg_run + " " + f.n0(T.avgRun) + " min" : "")
      + tile(t.defrosts, f.n0(T.defrosts), T.defrost_s ? f.dur(T.defrost_s) : "", T.defrosts ? C.defrost : null)
      + tile(t.buh_min, f.dur(T.buh_s), "", T.buh_s ? C.buh : null) + tile(t.duty, unit(T.duty, f.n0, "%")) + `</div>`;
    /* #547: what the house and the weather called for so far; #1663: heating on its own */
    const X = T.expect;
    if (X) {
      more += `<div class="tiles">` + tile(t.heating + ": " + t.exp_so_far, f.n1(X.soFar) + " kWh", t.used + " " + f.n1(X.act) + " kWh"
        + (X.pct !== null ? " (" + (X.pct > 0 ? "+" : "") + f.n0(X.pct) + " %)" : ""))
        + tile(t.exp_today, f.n1(X.day) + " kWh", t.heating + " + " + t.dhw + (X.conf ? " · " + t.confidence + " " + (t.conf[X.conf] || X.conf) : ""))
        + tile(t.exp_tomorrow, f.n1(X.tm) + " kWh", X.tmCop !== null ? "COP " + f.n1(X.tmCop) : "") + `</div>`;
    }
    if (T.wx) more += `<div class="note">${P.data.esc(T.wx.k === "none" ? t.wx_none : t.wx_err.replace("{e}", T.wx.e))}</div>`;
    s += U.todayEnergyModes(T.modes, t, f, ui);
    s += window.DcmDefrostLearning?.render(T.defrostLearning, m.lang, m.now, m.timeZone) || "";
    s += U.sec(ui, "today-context", W.operating, "", lv(a, "cycles", "events"),
      more + verdict(a, "cycles", V, t, f) + verdict(a, "events", V, t, f) + (a.events.k === "ev_none" ? "" : eventCoverage(a, V)));
    return s;
  }

  function renderEff(m, a, V, t, f, ui) {
    const E = m.eff, S = m.specs, C = P.charts.C, max = Math.max(7, (S.nomCop || 0) + 1, E.week || 0);
    const row = (lab, val) => `<div class="gr"><span>${P.data.esc(lab)}</span>${P.charts.gauge(val, max, C.cop, S.nomCop)}<b>${P.data.esc(f.n2(val))}</b></div>`;
    const U = P.ui, W = U.design(m.lang);
    const range = E.p10 !== null && E.p90 !== null ? W.hourRange + ": " + f.n2(E.p10) + "–" + f.n2(E.p90) : "";
    let s = U.lead(W.week, f.n2(E.week) + " COP · " + t.week, range)
      + U.frame(W.period, "", `<div class="gauges">${row(t.day, E.day)}${row(t.week, E.week)}${row(t.month, E.month)}</div>`);
    const bm = E.byMode || {};
    const modes = ["heating", "dhw", "cooling"].filter((k) => bm[k] && P.data.num(bm[k].cop_mean) !== null);
    if (modes.length) s += measures(modes.map((k) => tile(t[k] + " · " + t.week, f.n2(P.data.num(bm[k].cop_mean)), f.n0(P.data.num(bm[k].n_hours)) + " h")).join(""));
    s += U.sec(ui, "eff-sheet", t.vs_sheet, unit(E.norm, f.n2, "COP"), lv(a, "sheet"),
      measures(tile(t.norm, f.n2(E.norm), t.nominal + " " + f.n2(S.nomCop))
        + tile(t.vs_sheet, E.vsSheet === null ? "—" : (E.vsSheet > 0 ? "+" : "") + f.n1(E.vsSheet) + " %")) + verdict(a, "sheet", V, t, f));
    s += P.ui.sec(ui, "eff-spf", t.spf, f.n2(E.spf), lv(a, "spf"), `<div class="gauges">` + `<div class="gr"><span>${P.data.esc(t.spf)}</span>${P.charts.gauge(E.spf, max, C.cop, S.scop35)}<b>${P.data.esc(f.n2(E.spf))}</b></div>`
      + `<div class="gr"><span>${P.data.esc(t.scop35)}</span>${P.charts.gauge(S.scop35, max, "var(--secondary-text-color)")}<b>${P.data.esc(f.n2(S.scop35))}</b></div>`
      + `<div class="gr"><span>${P.data.esc(t.scop55)}</span>${P.charts.gauge(S.scop55, max, "var(--secondary-text-color)")}<b>${P.data.esc(f.n2(S.scop55))}</b></div></div>`
      + `<div class="tiles">` + tile(t.spf_ytd, f.n2(E.spfYtd)) + tile(t.scop365, f.n2(E.scop365)) + `</div>` + verdict(a, "spf", V, t, f));
    s += P.ui.sec(ui, "eff-trend", t.degradation, E.trend === null ? "—" : f.n1(E.trend) + " %", lv(a, "trend"), `<div class="tiles">` + tile(t.week, E.degrWeek === null ? "—" : f.n1(E.degrWeek) + " %")
      + tile(t.trend30, E.trend === null ? "—" : f.n1(E.trend) + " %") + `</div>` + verdict(a, "trend", V, t, f));
    return s;
  }

  /* Selected point stays distinct from the fitted line and its extrapolation. */
  function pointDetail(m, key, t, f) {
    const esc = P.data.esc, Cv = m.curve, L = m.live;
    const num = (v) => { const x = P.data.num(v); return x === null ? null : Math.round(x * 10) / 10; };
    const value = (v, unit = "") => v === null ? "—" : f.fill("{v}", { v }) + unit;
    const temp = (v) => value(num(v), " °C");
    const cop = (v) => value(num(v));
    const metrics = (out, lwt, cp) => [[t.outdoor, temp(out)], [t.lwt, temp(lwt)], ["COP", cop(cp)]];
    if (!key) return "";
    let title, rows, note;
    const b = Cv.pts.find((p) => p.key === key);
    if (b) {
      title = `${t.bucket_detail}: ${b.key} °C`;
      rows = [[t.lwt, temp(b.y)], ["COP", cop(b.cop)], [t.samples, value(num(b.n))]];
      note = t.pt_band_short;
    } else if (key === "now" && L.out !== null && L.lwt !== null) {
      const fit = Cv.fit ? num(Cv.fit.a + Cv.fit.b * L.out) : null;
      const evidence = P.assess.curveEvidence(Cv.fit, L.out);
      title = t.now;
      rows = [...metrics(L.out, L.lwt, L.cop10 !== null ? L.cop10 : L.cop), [t.heat_out, value(num(L.kw), " kW")]];
      note = fit === null || evidence === "learning" ? "" : evidence === "extrapolated"
        ? t.fit_extrap + ": " + f.n1(fit) + " °C." : f.fill(t.pt_fit, { fit, dev: num(L.lwt - fit) }, true);
    } else if (key.startsWith("r")) {
      const p = Cv.recent.find((point, index) => P.data.recentKey(point, index) === key);
      if (!p) return "";
      const ts = P.data.num(p.ts);
      const time = ts === null ? "—" : P.charts.copClock(m.lang, m.timeZone, true).format(new Date(ts * 1000));
      title = `${t.pt_hour_title}: ${time}`;
      rows = [...metrics(p.outdoor_mean, p.lwt_mean, p.cop_mean), [t.samples, value(num(p.n_samples))]];
      note = t.cop_hour_rollup;
    }
    if (!rows) return "";
    return `<strong>${esc(title)}</strong><dl style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:4px 12px;margin:6px 0">`
      + rows.map(([label, amount]) => `<div><dt class="muted">${esc(label)}</dt><dd style="margin:0;font-weight:700">${esc(amount)}</dd></div>`).join("")
      + `</dl>${note ? `<div class="muted">${esc(note)}</div>` : ""}`;
  }

  function renderCurve(m, a, V, t, f, ui) {
    const S = m.specs, Cv = m.curve, C = P.charts.C, PT = P.charts.PT, esc = P.data.esc, L = m.live;
    const U = P.ui, W = U.design(m.lang), K = P.curve2;
    const days = Cv.two?.fit_days ?? Cv.two?.days;
    const line = P.charts.fitLine(Cv), d1 = (v) => f.n1(v) + "°";
    const said = !line ? "" : `<p class="note" data-fit-note>${esc(f.fill(t.fit_note, { lo: f.n0(line.lo) + "°", a: d1(line.atLo), hi: f.n0(line.hi) + "°", b: d1(line.atHi) })
      + (line.near === null ? "" : " " + f.fill(t.fit_near, { r: d1(line.near) })))}</p>`;
    let s = U.lead(t.tab_curve, W.curve, W.curveNote, K.usable(Cv.two) && Number.isFinite(days) && days > 0 ? f.fill(W.days, {n:days}) : "")
      + U.frame(t.curve_title, t.pt_key + " " + t.pt_tap, P.charts.curveChart(m, ui.bucket, t, f, pointDetail(m, ui.bucket, t, f)) + said
        + legend([{ c: PT.hi, l: t.pt_cop_hi, s: "dot" }, { c: PT.mid, l: t.pt_cop_mid, s: "dot" }, { c: PT.lo, l: t.pt_cop_lo, s: "dot" },
          { c: PT.none, l: t.pt_cop_none, s: "dot" }, ...(line ? [{ c: P.charts.INK, l: t.fitted, s: "line" }] : []),
          ...(line ? [{ c: P.charts.INK, l: t.fit_extrap, s: "dotted" }] : []),
          { c: C.out, l: t.now, s: "dot" }, { c: P.charts.RING, l: t.recent_pts, s: "ring" }, { c: C.defrost, l: t.defrost_zone }]
          .concat(K.legend(Cv.two, t))));
    s += K.block(Cv.two, L, f, m.lang, ui, m.admin === true && !m.offline) + measures(tile(t.tile_now, unit(L.lwt, f.n1, "°C")) + tile(t.tile_save, unit(m.advice.saving, f.n1, "%")));
    s += P.ui.sec(ui, "curve-24h", t.strip24, "", "", P.charts.strip24(m.day, t, (ms) => f.time(ms)));
    const cop = L.cop10 !== null ? L.cop10 : L.cop, car = P.data.carnot(L.lwt, L.out);
    const hpRunning = L.running && !L.compressorOffWithoutAux;
    const eta = hpRunning && cop !== null && car ? cop / car : null;
    const demand = P.assess.heatBalanceDemand(L);
    const supply = hpRunning && L.power !== null && L.cop !== null ? (L.power * L.cop) / 1000 : null;
    const T = m.today, share = T.runtime_s > 0 && T.defrost_s !== null ? (T.defrost_s / T.runtime_s) * 100 : null;
    let e = `<div class="panels"><div class="panel"><div class="tl">${esc(t.carnot)}</div><div class="tv">${esc(eta === null ? "—" : f.n0(eta * 100) + " %")}</div>`
      + P.charts.gauge(eta === null ? null : eta * 100, 100, "#8E2463") + `<div class="ts">max COP ${esc(f.n1(car))}</div></div>`
      + `<div class="panel"><div class="tl">${esc(t.balance)}</div><div class="tv">${esc(demand !== null && supply !== null ? (demand - supply >= 0 ? "+" : "") + f.n2(demand - supply) + " kW" : "—")}</div>`
      + `<div class="ts">${esc(t.demand)} ${esc(f.n2(demand))} · ${esc(t.supply)} ${esc(f.n2(supply))} kW</div></div>`
      + `<div class="panel"><div class="tl">${esc(t.defrost_impact)}</div><div class="tv">${esc(f.n0(T.defrosts))} ×</div>`
      + `<div class="ts">${esc(f.dur(T.defrost_s))}${share !== null ? " · " + esc(f.n0(share)) + " %" : ""}</div></div></div>`;
    e += verdict(a, "carnot", V, t, f) + verdict(a, "balance", V, t, f) + verdict(a, "events", V, t, f) + (a.events.k === "ev_none" ? "" : eventCoverage(a, V));
    s += P.ui.sec(ui, "curve-eff", t.carnot, eta === null ? "—" : f.n0(eta * 100) + " %", lv(a, "carnot", "balance", "events"), e);
    const fit = Cv.fit, n = Cv.pts.reduce((x, p) => x + (p.n || 0), 0);
    const rng = (lo, hi) => (lo === null || hi === null ? "—" : f.n0(lo) + " … " + f.n0(hi) + " °C");
    s += P.ui.sec(ui, "curve-spec", t.specs_box, fit ? "LWT = " + f.n1(fit.a) + (fit.b < 0 ? " − " : " + ") + f.n2(Math.abs(fit.b)) + " × T" : m.model || "", "",
      `<div class="specs"><div class="tl">${esc(t.specs_box)} · ${esc(m.model)}</div><div class="sg">`
      + `<span>${esc(t.spec_lwt)}</span><b>${esc(rng(S.lwtMin, S.lwtMax))}</b><span>${esc(t.spec_out)}</span><b>${esc(rng(S.outMin, S.outMax))}</b>`
      + `<span>${esc(t.spec_cop)}</span><b>${esc(f.n2(S.nomCop))}</b><span>${esc(t.spec_defrost)}</span><b>${esc(f.n0(S.defrostBelow))} °C</b>`
      + `<span>${esc(t.spec_buh)}</span><b>${esc(f.n0(S.buhAbove))} °C</b><span>${esc(t.spec_off)}</span><b>${esc(f.n0(S.offAbove))} °C</b>`
      + `<span>${esc(t.formula)}</span><b>${esc(fit ? "LWT = " + f.n1(fit.a) + (fit.b < 0 ? " − " : " + ") + f.n2(Math.abs(fit.b)) + " × T_out" : "—")}</b>`
      + `<span>${esc(t.samples)}</span><b>${esc(f.n0(n))} · ${esc(Cv.pts.length)} ${esc(t.bands)}</b></div></div>`);
    s += U.sec(ui, "curve-setting", W.settings, "", a.lwt.some((x) => x.lvl === "bad") ? "bad"
      : a.lwt.some((x) => x.lvl === "watch") ? "watch" : lv(a, "curveFit", "curveLive"),
      K.note(Cv.two, t) + measures(tile(t.tile_best, unit(m.advice.optimal, f.n1, "°C")) + tile(t.tile_trend, unit(m.eff.trend, f.n1, "%")))
      + verdict(a, "curveFit", V, t, f) + verdict(a, "curveLive", V, t, f) + renderLwt(a, t, f, m.lang in P.i18n ? m.lang : "en"));
    return s;
  }

  /* everything that needs attention, from every tab: one diagnosis on
     top with the checks behind it, then the others (#42). Every check of
     the badge count appears exactly once (data-todo). */
  function renderTodo(m, a, V, t, f, lang) {
    const esc = P.data.esc, D = P.diagnose.T[lang] || P.diagnose.T.en, dx = a.dx;
    const byKey = Object.fromEntries(a.actions.map((x) => [x.key, x]));
    const hold = P.diagnose.held(a);
    /* alt: the diagnosis' own wording of a check; a held curve advice says so */
    const item = (x, alt) => `<li class="vd ${x.lvl}" data-todo="${x.key}"><span class="vi">${LVL_ICON[x.lvl]}</span>`
      + `<span>${x.key === "advice" && hold ? esc(D.dx_held) + " " : ""}`
      + `${esc(f.fill(alt && alt[x.key] ? D[alt[x.key]] : verdictTemplate(x, V, f), x.p, SIGNED[x.k]))}`
      + (x.tab !== "advice" ? ` <button class="go" data-act="tab" data-tab="${x.tab}">${esc(t.todo_see)} ${esc(t["tab_" + x.tab])} ›</button>` : "")
      + `</span></li>`;
    const list = (keys, alt) => keys.map((k) => byKey[k]).filter(Boolean).map((x) => item(x, alt)).join("");
    /* #611: a blueprint corrects it: a way to the Control tab */
    const toCtl = (d) => (/^trim_/.test(d.id) ? ` <button class="go" data-act="tab" data-tab="control">${esc(t.todo_see)} ${esc(t.tab_control)} ›</button>` : "");
    const block = (d, small) => `<div class="dx ${d.lvl}${small ? " sm" : ""}" data-dx="${d.id}"><div class="dh">${LVL_ICON[d.lvl]} ${esc(f.fill(D[d.id + "_t"], d.p))}</div>`
      + `<div class="da">${esc(f.fill(D[d.id + "_a"], d.p))}${toCtl(d)}</div>`
      + (small ? "" : `<div class="db">${esc(D.dx_because)}</div>`) + `<ul>${list(d.because, d.alt)}</ul></div>`;
    let s = `<div class="todo" id="todo">${sect(D.dx_title, a.open.length ? String(a.open.length) : "")}`;
    if (!dx.head && !dx.rest.length) {
      return s + `<div class="dx good" data-dx="ok"><div class="dh">${LVL_ICON.good} ${esc(D.dx_ok_t)}</div><div class="da">${esc(P.control.dcmRoom(m) ? D.dcm_ok : D.dx_ok_a)}</div></div>`
        + `<div class="vd good"><span class="vi">${LVL_ICON.good}</span><span>${esc(t.todo_none)}</span></div></div>`;
    }
    if (dx.head) s += block(dx.head, false);
    else return s + `<div class="dx ${dx.rest[0].lvl}" data-dx="rest"><ul>${dx.rest.map((x) => item(x)).join("")}</ul></div></div>`;
    if (dx.more.length || dx.rest.length) {
      s += sect(D.dx_more) + dx.more.map((d) => block(d, true)).join("")
        + (dx.rest.length ? `<ul>${dx.rest.map((x) => item(x)).join("")}</ul>` : "");
    }
    return s + `</div>`;
  }

  /* concrete advice under the heating curve (#42), same direction as the
     main advice */
  function renderLwt(a, t, f, lang) {
    const esc = P.data.esc, D = P.diagnose.T[lang] || P.diagnose.T.en, W = P.diagnose.WHAT[lang] || P.diagnose.WHAT.en;
    if (!a.lwt.length) return "";
    return sect(D.lw_title) + a.lwt.map((x) => {
      const p = x.k === "lw_paused" ? Object.assign({}, x.p, { what: W[x.p.what] || x.p.what }) : x.p;
      return `<div class="vd ${x.lvl}" data-lw="${x.k}"><span class="vi">${LVL_ICON[x.lvl]}</span><span>${esc(f.fill(D[x.k], p))}</span></div>`;
    }).join("");
  }

  // Work with integer grid indices so a declared maximum between steps
  // is never used as a target. Without a minimum, keep the current origin.
  const GRID_EPS = 1e-9;
  const controlDomain = (c) => ["number", "input_number", "climate"].includes(c.domain);
  function gridTarget(c, choose, direction, tolerance = 0) {
    if (c.value === null || c.off || !controlDomain(c)) return null;
    const origin = c.min === null ? c.value : c.min;
    const lo = c.min === null ? -Infinity : 0;
    const hi = c.max === null ? Infinity : Math.floor((c.max - origin) / c.step + GRID_EPS);
    if (hi < lo) return null;
    const n = choose((c.value - origin) / c.step);
    const v = Number((origin + Math.min(hi, Math.max(lo, n)) * c.step).toFixed(12));
    return (c.min === null || v >= c.min) && (c.max === null || v <= c.max)
      && (v - c.value) * direction > tolerance ? v : null;
  }

  function adviceTarget(c, d) {
    return gridTarget(c, () => Math.round((c.value + d - (c.min === null ? c.value : c.min)) / c.step), d);
  }

  function manualTarget(c, direction) {
    if (direction !== 1 && direction !== -1) return null;
    return gridTarget(c, (n) => direction > 0 ? Math.floor(n + GRID_EPS) + 1 : Math.ceil(n - GRID_EPS) - 1,
      direction, GRID_EPS * c.step);
  }

  /* the configured control: − / + one step and, when possible, apply advice */
  const LWT_FEEDBACK = {
    en: {pending:"Sending request…", sent:"Request sent. Check the actual setting on the heat pump.", uncertain:"It is not certain the setting was changed. Check the setting on the heat pump."},
    nl: {pending:"Verzoek versturen…", sent:"Verzoek verstuurd. Controleer de werkelijke instelling op de warmtepomp.", uncertain:"Het is niet zeker dat de instelling is gewijzigd. Controleer de instelling op de warmtepomp."},
    fr: {pending:"Envoi de la demande…", sent:"Demande envoyée. Vérifiez le réglage réel sur la pompe à chaleur.", uncertain:"La modification n’est pas certaine. Vérifiez le réglage sur la pompe à chaleur."},
    it: {pending:"Invio della richiesta…", sent:"Richiesta inviata. Verifica l’impostazione effettiva sulla pompa di calore.", uncertain:"Non è certo che l’impostazione sia cambiata. Verifica l’impostazione sulla pompa di calore."},
    de: {pending:"Anfrage wird gesendet…", sent:"Anfrage gesendet. Prüfe die tatsächliche Einstellung an der Wärmepumpe.", uncertain:"Es ist nicht sicher, ob die Einstellung geändert wurde. Prüfe die Einstellung an der Wärmepumpe."},
    pl: {pending:"Wysyłanie polecenia…", sent:"Polecenie wysłane. Sprawdź rzeczywiste ustawienie na pompie ciepła.", uncertain:"Nie ma pewności, czy ustawienie się zmieniło. Sprawdź ustawienie na pompie ciepła."},
  };
  function control(m, x, t, f, ui) {
    const esc = P.data.esc, c = m.control;
    if (!c) return /^ad_(lower|raise)/.test(x.k) ? `<div class="note">🎛️ ${esc(t.ctl_need)}</div>` : "";
    const btn = (v, label, cls, dir) => `<button type="button" class="ctl ${cls || ""}" data-act="set-lwt" data-v="${v ?? ""}"`
      + `${dir ? ` data-lwt-direction="${dir}"` : ""}${v === null || m.offline || ui.lwtRequest?.state === "pending" ? " disabled" : ""}>${esc(label)}</button>`;
    const A = m.advice, d = !/^ad_(lower|raise)/.test(x.k) ? null : A.delta ? A.delta : (x.k === "ad_lower" ? -A.step : A.step) || null;
    const knownUnit = ["°C", "°F", "K"].includes(c.unit);
    // Advice is a temperature difference, so Fahrenheit needs no +32 offset.
    const target = d && knownUnit ? adviceTarget(c, c.unit === "°F" ? d * 9 / 5 : d) : null;
    const applied = target === null ? null : Number((target - c.value).toFixed(12));
    const change = applied === null ? "" : (applied > 0 ? "+" : "") + f.fill("{d}", { d: applied });
    return sect(t.ctl_title, c.name) + `<div class="ctlrow">${btn(manualTarget(c, -1), "− " + f.n1(c.step), "", -1)}`
      + `<b class="ctlv">${esc(c.value === null ? "—" : f.n1(c.value) + " " + c.unit)}</b>${btn(manualTarget(c, 1), "+ " + f.n1(c.step), "", 1)}`
      + (applied === null ? "" : btn(target, f.fill(t.ctl_apply, { d: change, unit: c.unit }), "apply")) + `</div>`
      + (ui.lwtRequest ? `<div class="note" data-lwt-feedback role="status">${esc((LWT_FEEDBACK[m.lang] || LWT_FEEDBACK.en)[ui.lwtRequest.state])}</div>` : "")
      + (d && !knownUnit ? `<div class="note">${esc(t.ctl_unit_unknown)}</div>` : "")
      + (c.off ? `<div class="note">${esc(t.ctl_off)}</div>` : "");
  }

  function renderAdvice(m, a, V, t, f, ui, curveEnabled) {
    const A = m.advice, esc = P.data.esc, L = m.live, lang = m.lang in P.i18n ? m.lang : "en";
    /* #42: on hold (no apply) while the main advice says a curve change will not help */
    /* #1875: neither while DCM corrects the room itself */
    const auto = a.dx.auto.has("advice"), hold = P.diagnose.held(a), still = hold || auto, x = hold ? Object.assign({}, a.advice, { lvl: "info" }) : a.advice;
    const U = P.ui, W = U.design(lang), D = P.diagnose.T[lang], main = a.dx.head;
    const advice = (hold ? D.dx_held + " " : "") + f.fill(V[x.k], x.p);
    let s = U.lead(t.tab_advice + " · " + W.advice, main ? f.fill(D[main.id + "_t"], main.p) : advice,
      main ? f.fill(D[main.id + "_a"], main.p) : a.open.length || !P.control.dcmRoom(m) ? "" : D.dcm_ok)
      + measures(tile(t.room, unit(L.room, f.n1, "°C")) + tile(W.roomTarget, unit(L.roomSp, f.n1, "°C"))
        + tile(t.setpoint_now, unit(A.setpoint, f.n1, "°C")) + tile(t.confidence, unit(A.confidence === null ? null : A.confidence * 100, f.n0, "%")))
      + (curveEnabled ? `<div class="eff-link-row"><b>${esc(W.review)}</b><button type="button" class="ctl" data-act="tab" data-tab="curve">${esc(t.tab_curve)} →</button></div>` : "")
      + eventCoverage(a, V)
      + U.sec(ui, "advice-evidence", D.dx_title, String(a.open.length), main?.lvl, renderTodo(m, a, V, t, f, lang))
      + `<div class="adv ${x.lvl}"${hold ? ' data-held="1"' : ""}><div class="tl">${esc(t.advice_title)}</div>`
      + `<div class="at">${hold ? esc(P.diagnose.T[lang].dx_held) + " " : ""}${esc(f.fill(V[x.k], x.p))}</div>`
      + `<div class="cells">` + tile(t.setpoint_now, f.n1(A.setpoint) + " °") + tile(t.setpoint_new, f.n1(!still && A.target !== null && /^ad_(lower|raise)/.test(x.k) ? A.target : A.setpoint) + " °")
      + tile(t.saving, f.n1(!still && x.k === "ad_lower" ? A.saving : 0) + " %") + tile(t.confidence, f.n0(A.confidence === null ? null : A.confidence * 100) + " %") + `</div>`
      + P.charts.gauge(A.confidence === null ? null : A.confidence * 100, 100, P.charts.C.info) + `</div>`;
    /* #574: a blueprint steers the water temperature: no apply buttons, say so */
    s += P.control.ownerNote(m) || control(m, still ? Object.assign({}, x, { k: "held" }) : x, t, f, ui);
    s += sect(t.comfort_guard, L.room !== null ? f.n1(L.room) + " °" + (L.roomSp !== null ? " / " + f.n1(L.roomSp) + " °" : "") : "")
      + verdict(a, "comfort", V, t, f) + sect(t.tracker) + verdict(a, "tracker", V, t, f);
    /* #613: a missing room reading and a missing setpoint are fixed in different places */
    if (L.room === null) s += `<div class="note">🌡️ ${esc(t.room_need)}</div>`;
    if (L.roomSp === null) s += `<div class="note" data-sp-need="1">🎯 ${esc(t.sp_need)}</div>`;
    else if (L.roomSpSrc === "profile") s += `<div class="note" data-sp-src="profile">🎯 ${esc(f.fill(t.sp_profile, { sp: L.roomSp }))}</div>`;
    return s + `<div class="note">🔁 ${esc(t.when_change)}</div>` + (m.control || P.control.curveOwner(m) || auto || !/^ad_(lower|raise)/.test(x.k) ? "" : `<div class="note">🛠️ ${esc(t.how_change)}</div>`);
  }

  function helpVals(m) {
    const S = m.specs, LIM = P.assess.LIMITS, DT = P.assess.dtLimits(S);
    return {
      trk: LIM.track_ok_k, trkBad: LIM.track_bad_k, model: m.model || "heat pump", lwtMin: S.lwtMin, lwtMax: S.lwtMax,
      buh: S.buhAbove, starts: LIM.starts_watch_h, dtDesign: DT.design, dtLow: DT.low, dtHigh: DT.high,
      room: LIM.room_ok_k, copOk: Math.round(LIM.cop_ok_ratio * 100), defrost: S.defrostBelow, defWatch: LIM.defrost_watch_pct,
      nom: S.nomCop, scop35: S.scop35, scop55: S.scop55, off: S.offAbove, caOk: Math.round(LIM.carnot_ok * 100), caHigh: 70,
    };
  }

  function renderHelp(m, a, V, t, f, tab, open) {
    const esc = P.data.esc, keys = a.tabs[tab] || [];
    const now = keys.map((k) => a[k]).filter(Boolean).map((x) => `<li class="${x.lvl}">${LVL_ICON[x.lvl]} ${esc(f.fill(verdictTemplate(x, V, f), x.p, SIGNED[x.k]))}</li>`).join("");
    return `<div class="help"><button class="hh" data-act="help" aria-expanded="${open}">💡 ${esc(t.help_title)} <span>${open ? "▾" : "▸"}</span></button>`
      + (open ? `<div class="hb">` + (now ? `<div class="tl">${esc(t.help_now)}</div><ul>${now}</ul>` : "")
        + (t["h_" + tab] || []).map((p) => `<p>${esc(f.fill(p, helpVals(m)))}</p>`).join("") + `</div>` : "") + `</div>`;
  }

  function render(m, a, config, ui, setupOpen = false) {
    const lang = P.i18n[m.lang] ? m.lang : "en";
    const t = P.i18n[lang], f = makeFmt(lang), esc = P.data.esc;
    /* #42: under a diagnosis that rules out a cause (capacity: "a warmer
       curve will not help"), the checks it names state the fact only, on
       every tab */
    const alt = (a.dx && a.dx.head && a.dx.head.alt) || {};
    const V = Object.assign({}, P.verdicts[lang]);
    for (const key of Object.keys(alt)) if (a[key]) V[a[key].k] = (P.diagnose.T[lang] || P.diagnose.T.en)[alt[key]];
    const enabled = (Array.isArray(config.tabs) && config.tabs.length ? config.tabs : TABS).filter((x) => TABS.includes(x));
    const tabs = enabled.length ? enabled : TABS;
    const tab = tabs.includes(ui.tab) ? ui.tab : tabs[0];
    const icon = '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 19V5m0 14h18M6 15l4-4 4 2 6-7m-5 0h5v5"/></svg>';
    const label = esc(SETTINGS[lang]);
    const head = `<div class="head" data-ds-header><div class="ic" aria-hidden="true">${icon}</div><div class="hm"><div class="ht" id="eff-title">${esc(config.title || t.title)}</div>`
      + `<div class="hs" title="${esc([t.subtitle, m.meta].filter(Boolean).join(" · "))}">${["Daikin Cycle ML", m.model || m.meta].filter(Boolean).map(esc).join(" · ")}</div></div>`
      + (window.DcmSetup ? `<button type="button" class="eff-settings" data-act="settings" data-card-settings title="${label}" aria-label="${label}" aria-expanded="${setupOpen}"><span aria-hidden="true">${GEAR}</span></button>` : "") + "</div>";
    if (!m.ok) return head + `<div class="body"><div class="note warn">⚠️ ${esc(t.not_found)}</div></div>`;
    let s = head + `<div class="tabs n${tabs.length}" style="--eff-tab-count:${tabs.length}" role="tablist" aria-labelledby="eff-title">`
      + tabs.map(k => P.ui.tabButton(k, tab, t, k === "control" ? P.control.level(m) : a.tabLvl[k])).join("")
      + `</div><div class="body" id="eff-panel" role="tabpanel" aria-labelledby="eff-tab-${tab}" data-eff-panel="${tab}">`;
    if (tab === "live") s += hero(m, a, t, f) + renderLive(m, a, V, t, f, ui, config);
    else if (tab === "today") s += renderToday(m, a, V, t, f, ui);
    else if (tab === "eff") s += renderEff(m, a, V, t, f, ui);
    else if (tab === "curve") s += renderCurve(m, a, V, t, f, ui);
    else if (tab === "advice") s += renderAdvice(m, a, V, t, f, ui, tabs.includes("curve"));
    else if (tab === "control") s += P.control.render(m, t, f, ui);
    if (config.show_help !== false) s += renderHelp(m, a, V, t, f, tab, ui.help !== false);
    return s + `</div>` + adviceFooter(a, t, esc, tabs.includes("advice"));
  }

  Object.assign(P, { render: { TABS, makeFmt, render, renderHelp, renderTodo, renderLwt, helpVals, liquidRange, manualTarget, controlDomain } });
  if (window.__dcmEffBoot) window.__dcmEffBoot();
})();
