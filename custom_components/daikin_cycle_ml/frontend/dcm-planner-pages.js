/*
 * Daikin Cycle ML — Planner card: the pages Hot water, Savings, Logbook and Control (#1828).
 * Part of custom:daikin-planner-card (see daikin-planner-card.js).
 * First the answer in one look, then the details in folds. The content comes from the other parts.
 */
(function () {
  "use strict";
  const P = (window.DaikinPlannerCardParts = window.DaikinPlannerCardParts || {});
  const fin = Number.isFinite, E = (v) => P.model.esc(v), F = (text, vars) => P.model.fill(text, vars);
  const ICON = { room_temp_climate_start_stop: ["home", "heat"], smart_hot_water: ["drop", "water"], solar_boost: ["sun", "sunInk"], quiet_hours: ["moon", "night"],
    cheap_hours_preheat: ["plug", "ok"], damped_lwt_comfort_trim: ["tune", "heat"], mild_weather_turnover_guard: ["shield", "ok"], learning_phase_guard: ["shield", "night"], p1p2_curve_sync: ["curve", "water"] };
  const DONE = { heating_off: "pause", heating_on: "heat", schedule_moved: "drop", schedule_restored: "drop" };
  const icon = (id) => ICON[id] || ["ok", "ok"];

  const cap = (text) => text.charAt(0).toUpperCase() + text.slice(1);

  function dayOf(m, ts) {
    const o = { year: "numeric", month: "2-digit", day: "2-digit" };
    const civil = options => {
      const parts = Object.fromEntries(new Intl.DateTimeFormat("en-CA", options)
        .formatToParts(ts * 1000).map(({type, value}) => [type, value]));
      return [parts.year, parts.month, parts.day].join("-");
    };
    try { return civil({ ...o, timeZone: m.hass?.config?.time_zone }); }
    catch (_) { return civil(o); }
  }

  // Civil days need not contain 24 hours across daylight-saving changes.
  const previousDay = value => new Date(Date.parse(value + "T00:00:00Z") - 86400000).toISOString().slice(0, 10);

  /* ---------- Hot water ---------- */

  function share(m, run) {
    const L = P.words(m.lang), K = P.look, sun = run.sun, grid = 100 - run.own, battery = Math.max(0, run.own - run.sun);
    const parts = [[sun, K.C.sun, L.own_sun], [battery, K.C.battery, L.battery], [grid, K.C.grid, L.grid]].filter(([p]) => p > 0);
    return `<div class="dp-sh">${parts.map(([p, c]) => `<span style="width:${p}%;background:${c}"></span>`).join("")}</div>${K.legend(parts.map(([p, c, t]) => [c, F(t, { p })]))}`;
  }

  function water(m) {
    const L = P.words(m.lang), K = P.look, C = K.C, w = P.water.parts(m), c = w.comfort, data = m.water?.data, T = m.T;
    const goal = data?.tank_target?.target_c, normal = c.normal, now = m.waterClock ?? Date.now() / 1000;
    if (m.waterPage === "details") return waterDetails(m, w, normal);
    const heat = fin(c.tankC) ? Math.max(.12, Math.min(1, (c.tankC - 10) / Math.max(1, (fin(goal) ? goal : 50) - 10))) : 0, y = (112 - 78 * heat).toFixed(0);
    const tank = `<svg width="104" height="128" viewBox="0 0 104 128" role="img" aria-label="${E(c.tankTemperature ? L.tank + " " + c.tankTemperature : L.tank_none)}"><rect x="6" y="6" width="92" height="116" rx="18" fill="none" stroke="#9aa3ab" stroke-width="3"/>`
      + (heat ? `<path d="M12 ${y}q20-9 40 0t40 0V104a12 12 0 0 1-12 12H24a12 12 0 0 1-12-12z" fill="#84b9f3"/>` : "") + `<text x="52" y="84" text-anchor="middle" font-size="24"${heat > .35 ? "" : ' style="fill:var(--dp-ink)"'}>${E(fin(c.tankC) ? P.model.fmt(c.tankC, 0, m.lang) + "°" : "—")}</text></svg>`;
    const n = data?.learning_v2?.showers, facts = [fin(n) && n >= 1 ? F(L.showers, { n: P.model.fmt(Math.floor(n), 0, m.lang) }) : "", fin(goal) ? F(L.tank_goal, { t: P.model.fmt(goal, 0, m.lang) + "°" }) : "",
      !fin(c.tankC) && c.history ? F(T.waterComfort.lastReading, { temp: c.history.temperature, time: c.history.time }) : ""].filter(Boolean).join(" ");
    const smart = P.control.nativeStatus(m)?.functions?.smart_hot_water;
    const best = P.besttime?.view(m.hass?.connected === false || m.hw?.state === "unavailable" ? null : data?.schedule?.move_plan, m.lang), when = (ts) => (dayOf(m, ts) === dayOf(m, now) ? m.hhmm(ts) : F(L.tomorrow_at, { t: m.hhmm(ts) }));
    const day = (ts) => new Intl.DateTimeFormat(m.lang, { weekday: "long", ...(m.hass?.config?.time_zone ? { timeZone: m.hass.config.time_zone } : {}) }).format(ts * 1000);
    const far = (ts) => ![now, now + 86400].some((at) => dayOf(m, at) === dayOf(m, ts));
    const row = (x) => K.row("drop", C.water, far(x.start) ? day(x.start) + " " + m.hhmm(x.start) : when(x.start), x.eco ? L.water + " · Eco" : best && best.c.best_ts === x.start ? L.best_time : L.water,
      x.short ? F(L.schedule_to, { t: x.short }) : L.schedule, smart === "act" && !x.eco ? K.pill(L.act, "g") : "");
    const next = [c.eco, normal].filter(Boolean).map(row).join("") || `<p class="dp-note">${E(L.next_none)}</p>`;
    const run = P.besttime?.runs(data?.solar_runs, m.lang, m.hass).at(-1), fmt = (v, d) => P.model.fmt(v, d, m.lang);
    const last = run ? `<p class="dp-sub">${E((dayOf(m, run.start) === dayOf(m, now) ? L.today : cap(day(run.start))) + " " + run.from + "–" + run.to + " · " + F(L.electricity, { k: fmt(run.hp, 1) + " kWh" }))}</p>`
      + (run.known ? share(m, run) : "") : `<p class="dp-note">${E(L.last_none)}</p>`;
    const boost = w.boost ? `<details class="dp-boost" data-dp-fold="boost"${m.folds?.get("boost") ? " open" : ""}><summary class="dp-btn pri">${E(L.extra)}</summary>${K.old(w.boost)}</details>` : "";
    const week = w.week ? `<h3 class="dp-h">${E(L.f_week)}</h3><p class="dp-note">${E(L.f_week_s)}</p>${K.old(w.week)}` : "";
    const off = data?.water_off === true;       // #2030: no run starts then
    return w.style + (off ? `<div class="note warn" role="status">${E(m.water.T.waterOff)}</div>` : "") + `<div class="dp-tk">${tank}<div><h2>${E(c.title)}</h2>${facts ? `<p>${E(facts)}</p>` : ""}${c.until ? `<p>${E(c.until.text)}</p>` : ""}</div></div>`
      + (off ? "" : `<h3 class="dp-h">${E(L.next_run)}</h3>${next}`) + `${w.target}<h3 class="dp-h">${E(L.last_run)}</h3>${last}${boost}${week}<div class="dp-gap"></div>` + K.more('data-dp-page="details"', L.more_water);
  }

  function waterDetails(m, w, normal) {
    const L = P.words(m.lang), K = P.look, data = m.water?.data || {}, kwh = m.water?.drawEnergy;
    const use = fin(data.draws_today) && fin(kwh) ? F(L.f_use_s, { n: data.draws_today, k: P.model.fmt(kwh, 1, m.lang) + " kWh" }) : "";
    return w.style + K.back('data-dp-page=""', L.water_details, L.water)
      + K.fold(m, "use", L.f_use, use, K.old(w.use, " hw-design"))
      + K.fold(m, "best", normal ? F(L.f_best, { t: normal.time }) : L.f_best_any, L.f_best_s, K.old(w.best))
      + K.fold(m, "learned", L.f_learned, L.f_learned_s, K.old(w.learned)) + K.fold(m, "tank", L.f_tank, L.f_tank_s, K.old(w.tank + P.render.inputFreshness(m)));
  }

  /* ---------- Savings ---------- */

  /* One colour per function, in the order of the stack: checked for colour-blind readers, light and dark. */
  const STACK = { room_temp_climate_start_stop: "#f47230", smart_hot_water: "#257de0", damped_lwt_comfort_trim: "#1baf7a",
    solar_boost: "#c98500", cheap_hours_preheat: "#d55181", mild_weather_turnover_guard: "#6a4ce2" };

  /* What each function saved, per day of the week or month, or per month of the year (#1889). */
  function stack(m) {
    const at = m.hass?.states?.[m.ids?.savings]?.attributes?.periods, year = m.sv.sp === "year", key = String(at?.[year ? "month" : m.sv.sp]?.key || "");
    const iso = (t) => new Date(t).toISOString().slice(0, 10), L = P.words(m.lang), order = Object.keys(STACK), [y, n] = [+key.slice(0, 4), +key.slice(-2)];
    if (!/^\d{4}-W?\d{2}$/.test(key) || (year && !m.sv.energy?.fk)) return null;
    let slots;
    if (year) slots = Array.from({ length: 12 }, (_, i) => `${y}-${String(i + 1).padStart(2, "0")}`);
    else {   // week 1 has 4 January in it
      const jan4 = Date.UTC(y, 0, 4), first = key.includes("W") ? jan4 + ((n - 1) * 7 - (new Date(jan4).getUTCDay() + 6) % 7) * 864e5 : Date.UTC(y, n - 1, 1);
      slots = Array.from({ length: key.includes("W") ? 7 : new Date(Date.UTC(y, n, 0)).getUTCDate() }, (_, i) => iso(first + i * 864e5));
    }
    const rank = (r) => (order.indexOf(r.name) + 1 || 99), field = year ? "monthly" : "daily";
    // #1970: a finished day that is not final yet has a lighter bar and stays out of every total
    const early = year ? {} : m.hass.states[m.ids.savings].attributes.provisional || {}, soon = Object.keys(early).sort(), of = (r, d) => r[field][d] ?? early[d]?.[r.name];
    const extra = [...new Set(soon.flatMap((d) => Object.keys(early[d])))].filter((name) => !m.savings.some((r) => r.name === name)).map((name) => ({ name, daily: {} }));
    const rows = [...m.savings, ...extra].filter((r) => slots.some((d) => fin(of(r, d)))).sort((a, b) => rank(a) - rank(b));
    if (!rows.length) return null;
    const today = dayOf(m, m.waterClock ?? Date.now() / 1000);
    const names = rows.map((r) => P.views.controllerLabel(m, r.name)), color = rows.map((r) => STACK[r.name] || P.look.C.grid), num = (v, d = 1) => P.model.fmt(v, d, m.lang);
    const date = (d, opt) => new Intl.DateTimeFormat(m.lang, { ...opt, timeZone: "UTC" }).format(new Date(d.length === 7 ? d + "-15" : d)).replace(".", "");
    const days = slots.map((d) => rows.map((r, i) => ({ i, v: of(r, d) })).filter((x) => fin(x.v))), side = (sign) => days.map((l) => l.reduce((t, x) => t + (x.v * sign > 0 ? x.v : 0), 0));
    const up = Math.max(...side(1), 0), down = Math.min(...side(-1), 0), step = [0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500].find((s) => (up - down) / s <= 4) || 1000;
    const top = Math.max(step, Math.ceil(up / step - 1e-9) * step), low = Math.floor(down / step + 1e-9) * step, py = (v) => 14 + 120 * (top - v) / (top - low), w = 316 / slots.length, bw = Math.min(30, w * 0.72);
    let svg = "";
    for (let v = low; v <= top + 1e-9; v += step) svg += `<line x1="30" x2="346" y1="${py(v).toFixed(1)}" y2="${py(v).toFixed(1)}" stroke="var(--dp-line)" stroke-width="${Math.abs(v) < 1e-9 ? 2 : 1}"/><text class="ax" x="25" y="${(py(v) + 4).toFixed(1)}" text-anchor="end">${E(num(Math.abs(v) < 1e-9 ? 0 : v, step < 1 ? 1 : 0))}</text>`;
    const sum = (l) => l.reduce((t, x) => t + x.v, 0), parts = (l) => l.map((x) => names[x.i] + " " + num(x.v)).join(" · ");
    slots.forEach((d, i) => {
      const x = 30 + w * i, tick = year || slots.length === 7 || i === 0 || (i + 1) % 5 === 0 && i < 30;
      let plus = 0, minus = 0, g = "";
      days[i].forEach(({ i: r, v }) => {   // a loss stands below the zero line, never hidden
        const from = v > 0 ? plus : minus, to = from + v, h = Math.abs(py(to) - py(from));
        if (v > 0) plus = to; else minus = to;
        if (h >= 0.4) g += `<rect x="${(x + (w - bw) / 2).toFixed(1)}" y="${(Math.min(py(from), py(to)) + (h > 3 ? 0.75 : 0)).toFixed(1)}" width="${bw.toFixed(1)}" height="${(h > 3 ? h - 1.5 : h).toFixed(1)}" rx="1.5" fill="${color[r]}"${early[d] ? ` fill-opacity=".35" stroke="${color[r]}" stroke-dasharray="3 2"` : ""}/>`;
      });
      if (days[i].length) svg += `<g><title>${E(date(d, year ? { month: "long" } : { day: "numeric", month: "short" }) + ": " + num(sum(days[i])) + " kWh. " + parts(days[i]) + (early[d] ? ". " + L.saved_early : ""))}</title><rect x="${x.toFixed(1)}" y="14" width="${w.toFixed(1)}" height="120" fill="transparent"/>${g}</g>`;
      if (slots.length === 7 && d === today) svg += `<text class="ax" data-running style="font-size:9px" x="${(x + w / 2).toFixed(1)}" y="${(py(0) - 5).toFixed(1)}" text-anchor="middle">${E(L.saved_running)}</text>`;
      if (tick) svg += `<text class="ax" x="${(x + w / 2).toFixed(1)}" y="150" text-anchor="middle">${E(date(d, year ? { month: "narrow" } : slots.length === 7 ? { weekday: "short" } : { day: "numeric" }))}</text>`;
    });
    const title = year ? L.saved_months : L.saved_days;
    const list = slots.map((d, i) => [d, days[i]]).filter(([, l]) => l.length).reverse().map(([d, l]) => [date(d, year ? { month: "short" } : { weekday: "short", day: "numeric", month: "short" }), num(sum(l)) + " kWh" + (l.length > 1 ? " (" + parts(l) + ")" : "") + (early[d] ? " · " + L.saved_early : "")]);
    const wait = soon.map((d) => date(d, { weekday: "short", day: "numeric", month: "short" }) + " " + num(Object.values(early[d]).reduce((t, v) => t + v, 0)) + " kWh").join(" · ");
    return { title, svg: `<div data-savings-stack><h3 class="dp-h" style="text-transform:none">${E(title)} (kWh)</h3><svg class="dp-strip" viewBox="0 0 348 156" role="img" aria-label="${E(title + ", kWh")}">${svg}</svg>${P.look.legend(names.map((x, i) => [color[i], x]))}${wait ? `<p class="dp-note" data-savings-early>${E(F(L.saved_early_note, { d: wait }))}</p>` : ""}</div>`, list };
  }

  function savings(m) {
    const L = P.words(m.lang), K = P.look, S = m.T.s2, sv = m.sv, ms = sv.measured, parts = P.views.savingsParts(m), kwh = (v) => P.model.fmt(v, 0, m.lang) + " kWh";
    const said = ms?.compared > 0 && ms.saved !== null, month = /^\d{4}-\d{2}$/.test(ms?.key || "") && sv.sp === "month" ? new Intl.DateTimeFormat(m.lang, { month: "long", timeZone: "UTC" }).format(new Date(ms.key + "-15T00:00:00Z")) : "";
    const title = month || (sv.sp === "year" && /^\d{4}/.test(ms?.key || "") ? ms.key.slice(0, 4) : sv.sp === "week" ? L.period_week : S.per[sv.sp]);
    // Whole amounts read faster; the cents stay in "How is this worked out?".
    const whole = (v) => (Math.abs(v) < 3 ? m.cash(Math.abs(v)) : new Intl.NumberFormat(m.lang, { style: "currency", currency: m.hass.config.currency, maximumFractionDigits: 0 }).format(Math.abs(v)));
    // A cost over some of the days never stands beside the kWh as if both were the whole period.
    const missed = P.views.missedRows(m);
    const saved = stack(m), part = ms?.kwhAll > 0 && ms.daysAll > ms.days;
    return `<div class="dp-sw"><h3 class="dp-h" style="text-transform:none">${E(title.charAt(0).toUpperCase() + title.slice(1))}</h3>${K.seg(S.period, sv.periods.map((k) => [`data-sp="${k}"`, S.per[k], k === sv.sp]))}</div>`
      + (ms ? `<div class="dp-hero" data-savings-total><small>${E(L.measured_el)}</small><b>${E(part ? kwh(ms.kwhAll) : whole(ms.cost))}</b>${part ? `<small>${E(F(L.cost_part, { n: ms.days, d: ms.daysAll, v: whole(ms.cost), kwh: kwh(ms.kwh) }))}</small>` : ms.kwh === null ? "" : `<span>${E(kwh(ms.kwh))}</span>`}</div>` : `<p class="dp-note">${E(S.no_cost)}</p>`)
      + `<h3 class="dp-h">${E(L.dcm_saves)}</h3>`
      + K.hero("ok", (said ? ms.saved >= 0 : sv.energy?.good) ? K.C.ok : "#5f6670", said ? F(ms.saved >= 0 ? L.saves_when : L.saves_more, { v: whole(ms.saved), t: L["when_" + sv.sp] }) : sv.energy?.title || L.saves_none,
        said ? F(L.saves_how, { n: ms.compared }) : sv.energy?.sub || S.no_comparison)
      + (said && sv.energy ? `<p class="dp-note">${E(sv.energy.title + ". " + sv.energy.sub)}</p>` : "")
      + (saved ? saved.svg : "")
      + (sv.energy?.split.length ? `<div class="dp-gap"></div><div data-savings-split>${K.table(sv.energy.split)}<p class="dp-note">${E(L.split_note)}</p></div>` : "")
      + (missed.length ? `<div data-savings-missed><h3 class="dp-h">${E(L.missed)}</h3>${K.table(missed)}<p class="dp-note">${E(L.missed_note)}</p>${m.tabs?.includes("control") ? K.more('data-tab="control"', L.missed_open) : ""}</div>` : "") + `<div class="dp-gap"></div>`
      + (saved ? K.fold(m, "days", L.saved_list, saved.title, `<div class="dp-days">${K.table(saved.list)}</div>`) : "") + K.fold(m, "function", L.f_function, parts.ledger.map(([name, v]) => name + " " + v).join(" · ") || L.f_function_none, K.old(parts.functions))
      + K.fold(m, "how", L.f_how, L.f_how_s, K.old(parts.how), !ms);
  }

  /* ---------- Logbook ---------- */

  function log(m) {
    const L = P.words(m.lang), K = P.look, advice = P.views.adviceItems(m), kind = ["action", "advice"].includes(m.logKind) ? m.logKind : "all", now = m.waterClock ?? Date.now() / 1000;
    const undo = P.control.nativeStatus(m)?.undo || [], offered = new Set(), wait = m.pc?.wait, admin = m.pc?.admin && m.pc.entry;
    const first = new Map();   // the same advice on one day is one line, with its times inside
    const items = [...P.views.noticeItems(m), ...advice.items].filter((r) => r.ts <= now && (kind === "all" || r.type === kind)).sort((a, b) => b.ts - a.ts).filter((r) => {
      const key = r.same && [dayOf(m, r.ts), r.feature, r.title].join("|"), top = key && first.get(key);
      if (key && !top) first.set(key, Object.assign(r, { times: [m.hhmm(r.ts)] }));
      return !top || m.adviceDetailsOpen?.has(r.key) || !top.times.push(m.hhmm(r.ts));
    });
    const line = (r) => {
      const [name, color] = icon(r.feature), ask = admin && r.action && r.confirmed && undo.includes(r.feature) && !offered.has(r.feature) && offered.add(r.feature);
      const failed = wait?.state === "failed" && wait.id === r.feature ? `<p role="status">${E(L.failed)}</p>` : "";
      return `<details class="dp-lg" data-advice-details="${E(r.key)}"${m.adviceDetailsOpen?.has(r.key) ? " open" : ""}><summary>${K.round(DONE[r.action] || name, r.action === "heating_off" ? K.C.water : K.C[color])}<span><b>${E(r.title)}</b><small>${E((r.at || m.hhmm(r.ts)) + (r.sub ? " · " + r.sub : "") + (r.times?.length > 1 ? " · " + r.times.length + "×" : ""))}</small></span>${K.pill(r.status, r.tone)}</summary>`
        + `<div class="dp-db">${r.body}${r.times?.length > 1 ? `<p>${E(r.times.join(" · "))}</p>` : ""}${ask ? `<button type="button" class="dp-btn" data-pc-wait="${E(r.feature)}"${wait?.state === "sending" ? " disabled" : ""}>${E(L.undo)}</button>${failed}` : ""}</div></details>`;
    };
    const today = dayOf(m, now), yesterday = previousDay(today), groups = { today: [], yesterday: [], older: [], plan: [] };   // the plan moves often and sends nothing: one fold
    for (const r of items) (r.plan ? groups.plan : dayOf(m, r.ts) >= today ? groups.today : dayOf(m, r.ts) === yesterday ? groups.yesterday : groups.older).push(line(r));
    return `<section data-notification-log><div class="dp-sw"><h3 class="dp-h">${E(L.today)}</h3>${K.seg(m.T.tabs.advice, [["all", L.all], ["action", L.actions], ["advice", L.advice]].map(([k, t]) => [`data-log-kind="${k}"`, t, k === kind]))}</div>`
      + (groups.today.join("") || `<p class="dp-note">${E(L.log_none)}</p>`) + (groups.yesterday.length ? `<h3 class="dp-h">${E(L.yesterday)}</h3>${groups.yesterday.join("")}` : "")
      + (groups.plan.length ? K.fold(m, "plan", F(L.plan_log, { n: groups.plan.length }), L.plan_log_s, groups.plan.join("")) : "")
      + K.fold(m, "older", L.older, "", groups.older.join(""), !groups.today.length && !groups.yesterday.length)
      + (kind === "action" ? "" : K.fold(m, "filter", L.f_filter, L.f_filter_s, K.old(advice.filters + advice.none + advice.pages + advice.caption), !!(m.adviceView.kind || m.adviceView.status))) + "</section>";
  }

  /* ---------- Control: one line per function, grouped by what DCM really does ---------- */

  function control(m, rows, extra) {
    const L = P.words(m.lang), K = P.look, state = P.control.nativeStatus(m), admin = m.pc?.admin && m.pc.entry && state && !state.starting;
    const line = (r) => {
      const [name, color] = icon(r.id), tone = r.unfit ? "n" : K.TONE[r.mode] || "n";
      const inner = `${K.round(name, K.C[color])}<div><b>${E(r.name)}</b><small${r.attrs || ""}>${E(r.line)}</small></div>${K.pill(r.chip, tone, ` data-native-mode="${r.mode}"`)}<span class="dp-ch" aria-hidden="true">›</span>`;
      return `<li data-pc-feature="${r.id}" data-row-mode="${r.mode}">` + (admin && !r.unfit ? `<button type="button" class="dp-row" data-pc-profile="${r.id}" aria-label="${E([r.name, r.chip, r.line].filter(Boolean).join(" · "))}">${inner}</button>`
        : `<details class="dp-lg" data-pc-disclosure="why-${r.id}"${m.controlOpen?.has("why-" + r.id) ? " open" : ""}><summary>${K.round(name, K.C[color])}<span><b>${E(r.name)}</b><small${r.attrs || ""}>${E(r.line)}</small></span>${K.pill(r.chip, tone, ` data-native-mode="${r.mode}"`)}</summary><div class="dp-db pc-about">${r.about}</div></details>`)
        + r.after + "</li>";
    };
    const list = (some) => `<ul class="dp-list">${some.map(line).join("")}</ul>`, part = (pick) => rows.filter(pick);
    const acting = part((r) => ["act", "ask"].includes(r.mode)), tells = part((r) => r.mode === "advise"), rest = part((r) => !["act", "ask", "advise"].includes(r.mode));
    const wait = m.pc?.wait, can = admin && acting.some((r) => P.control.waits.includes(r.id) && !r.paused);
    const stop = can || wait?.all && wait.state === "failed" ? `<div class="dp-ask dp-pau" data-pc-pause><b>${E(L.stop_all)}</b><p>${E(L.stop_all_p + (acting.some((r) => r.id === "damped_lwt_comfort_trim") ? " " + L.stop_trim : ""))}</p>`
      + `<button type="button" class="dp-btn" data-pc-wait="all"${wait?.state === "sending" ? " disabled" : ""}>${E(L.stop_btn)}</button>${wait?.all && wait.state === "failed" ? `<p role="status">${E(L.failed)}</p>` : ""}</div>` : "";
    const order = ["room_temp_climate_start_stop", "smart_hot_water", "solar_boost", "cheap_hours_preheat"], at = (r) => (order.indexOf(r.id) + 1) || 9;
    for (const some of [acting, tells, rest]) some.sort((a, b) => at(a) - at(b));
    return extra.urgent + `<h3 class="dp-h" style="margin-top:0">${E(L.regulates)}</h3>${acting.length ? list(acting) : `<p class="dp-note">${E(extra.none || L.regulates_none)}</p>`}`
      + (tells.length ? `<h3 class="dp-h">${E(L.advises)}</h3>${list(tells)}` : "")
      + K.fold(m, "rest", F(L.rest, { n: rest.length }), "", rest.length ? list(rest) : "", !acting.length && !tells.length)
      + stop + (stop ? `<div class="dp-gap"></div>` : "") + K.fold(m, "tech", L.f_tech, L.f_tech_s, `<div class="dp-old pc-hub">${extra.tech}</div>`);
  }

  P.pages = { water, savings, log, control, icon };
  if (window.__dcmPlannerBoot) window.__dcmPlannerBoot();
})();
