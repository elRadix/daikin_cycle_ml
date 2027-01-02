/*
 * Daikin Cycle ML — Planner card: Today, tomorrow and their details page (#1828).
 * Part of custom:daikin-planner-card (see daikin-planner-card.js).
 * Shows only values other parts already validated; a missing value is left out or said in words.
 */
(function () {
  "use strict";
  const P = (window.DaikinPlannerCardParts = window.DaikinPlannerCardParts || {});
  const ROOM = "room_temp_climate_start_stop", fin = Number.isFinite;
  const E = (v) => P.model.esc(v), F = (text, vars) => P.model.fill(text, vars);
  const deg = (m, v) => P.model.fmt(v, 1, m.lang) + "°";
  const KIND = { dhw_reheat: ["drop", "water"], scheduled: ["drop", "water"], ask: ["ask", "water"], preheat: ["heat", "heat"],
    solar_boost: ["sun", "sunInk"], coast: ["pause", "night"] };
  const RUN = { dhw: "water", heating: "heat", cooling: "ice" };

  function nowPanel(m, all = true) {
    const L = P.words(m.lang), K = P.look, C = K.C, live = m.today.live, native = P.control.nativeStatus(m), stop = native?.roomStop;
    const room = live.room ?? null, hot = m.waterComfort?.tankC, tank = fin(hot) ? P.model.fmt(hot, 0, m.lang) + "°" : null;
    const held = ["ask", "act"].includes(native?.functions?.[ROOM]) && ["holding", "confirmed"].includes(native?.outcomes?.[ROOM]);
    const known = { 2: ["heat", C.heat, L.heating, live.target === null ? L.heating_p : F(L.heating_to, { t: deg(m, live.target) })],
      3: ["drop", C.water, L.dhw, tank ? F(L.dhw_p, { t: tank }) : L.dhw_plain], 4: ["snow", C.water, L.defrost, L.defrost_p],
      6: ["snow", C.water, L.cooling, L.cooling_p],
      5: held && fin(stop?.on_below_c) ? ["pause", C.water, L.pause, F(L.pause_p, { t: deg(m, stop.on_below_c) })] : ["pause", C.water, L.idle, L.idle_p] };
    const text = known[live.mode] || (live.running ? ["heat", C.heat, L.running, L.running_p] : ["ask", "#5f6670", L.blind, L.blind_p]);
    const num = (value, name, sub) => (value === null || value === undefined ? "" : `<div><b>${E(value)}</b><span>${E([name, sub].filter(Boolean).join(" · "))}</span></div>`);
    const nums = num(room === null ? null : deg(m, room), L.room, live.target === null ? "" : F(L.goal, { t: deg(m, live.target) }))
      + num(m.tabs.includes("water") ? tank || null : null, L.tank) + num(live.outdoor === null ? null : deg(m, live.outdoor), L.outside);
    return K.hero(...text) + (all && nums ? `<div class="dp-nums">${nums}</div>` : "");
  }

  /* Sun on top, what ran and what is planned below, on one clock. */
  function strip(m, tl, slots, nowOn) {
    const L = P.words(m.lang), K = P.look, C = K.C, W = 348, X = (ts) => Math.max(0, Math.min(W, W * (ts - tl.start) / (tl.end - tl.start)));
    const sun = (tl.solar || []).filter((r) => r.kw > 0), top = Math.max(1, ...sun.map((r) => r.kw)), scale = Math.min(19, 62 / top);
    const now = nowOn ? Math.max(tl.now ?? m.waterClock, m.waterClock) : null, clock = (ts) => m.hhmm(ts);
    let s = `<svg class="dp-strip" viewBox="0 0 ${W} 150" role="img" aria-label="${E(L.strip)}"><rect class="lane" x="0" y="22" width="${W}" height="108" rx="10"/>`;
    for (const r of sun) s += `<rect x="${(X(r.ts) + 1).toFixed(1)}" y="${(92 - r.kw * scale).toFixed(1)}" width="${Math.max(2, X(r.ts + 3600) - X(r.ts) - 2).toFixed(1)}" height="${(r.kw * scale).toFixed(1)}" rx="3" fill="${C.sun}"><title>${E(clock(r.ts) + " · " + P.model.fmt(r.kw, 1, m.lang) + " kW")}</title></rect>`;
    const used = [];
    if (nowOn) for (const r of tl.runs || []) {
      if (!RUN[r.mode] || r.end <= tl.start || r.start >= tl.end || r.start >= now) continue;
      const end = Math.min(now, r.end);
      used.push(r.mode);
      s += `<rect x="${X(r.start).toFixed(1)}" y="98" width="${Math.max(4, X(end) - X(r.start)).toFixed(1)}" height="24" rx="5" fill="${C[RUN[r.mode]]}"><title>${E(L[{ dhw: "water", heating: "heat", cooling: "cool" }[r.mode]] + " · " + clock(r.start) + "–" + clock(end))}</title></rect>`;
    }
    const planned = slots.filter((r) => ["scheduled", "dhw_reheat"].includes(r.kind) && !r.inputsExpired
      && r.start < tl.end && (r.end ?? r.start) >= tl.start
      && (now === null || (r.kind === "dhw_reheat" ? r.start >= now : (r.end ?? r.start) >= now)));
    for (const r of planned) {
      // A marker near midnight cannot extend into the next day's graph.
      const left = Math.min(W - 1, X(r.start) + 1), width = Math.min(W - left, Math.max(14, X(r.end ?? r.start + 3600) - X(r.start) - 2));
      s += `<rect class="plan" x="${left.toFixed(1)}" y="99" width="${width.toFixed(1)}" height="22" rx="5" stroke="${C.water}" stroke-width="2" stroke-dasharray="4 3"><title>${E(L.water_planned + " · " + clock(r.start))}</title></rect>`;
    }
    if (now !== null && now > tl.start && now < tl.end) {
      const x = X(now), side = x < 40 ? "start" : x > W - 40 ? "end" : "middle";
      s += `<line x1="${x.toFixed(1)}" x2="${x.toFixed(1)}" y1="18" y2="126" stroke="var(--dp-ink)" stroke-width="2"/><text class="nw" x="${x.toFixed(1)}" y="12" text-anchor="${side}">${E(F(L.now, { t: clock(now) }))}</text>`;
    }
    for (let i = 0; i <= 4; i++) s += `<text class="ax" x="${i * W / 4}" y="146" text-anchor="${["start", "middle", "middle", "middle", "end"][i]}">${i === 4 ? "24" : E(String(Number(clock(tl.start + i * (tl.end - tl.start) / 4).slice(0, 2))))}</text>`;
    const items = [sun.length && [C.sun, nowOn ? L.sun : L.sun_expected], used.includes("dhw") && [C.water, L.water], used.includes("heating") && [C.heat, L.heat],
      used.includes("cooling") && [C.ice, L.cool], planned.length && [C.water, L.water_planned, true]].filter(Boolean);
    return s + "</svg>" + (items.length ? K.legend(items) : "");
  }

  /* How long a plan of DCM still counts (#1845). A hot-water run is too late once its start has passed. */
  function planEnds(m, slot) {
    const L = P.words(m.lang), end = slot.kind === "dhw_reheat" ? slot.start : slot.end, left = Math.floor((end - m.waterClock) / 60);
    if (!(left > 0)) return "";
    return F(L.plan_ends, { t: m.hhmm(end), d: F(left < 60 ? L.only_min : L.hours_min, { h: Math.floor(left / 60), m: left < 60 ? left : left % 60 }) });
  }

  /* Approved before the start: DCM sends the command 5 minutes early (#1847). */
  const FEATURE = { preheat: "cheap_hours_preheat", coast: "cheap_hours_preheat", solar_boost: "solar_boost" };
  const approved = (m, slot, rows) => m.control?.attributes?.native_control?.functions?.[FEATURE[slot.kind]] === "approved_waiting"
    && slot === rows.find((r) => FEATURE[r.kind] === FEATURE[slot.kind] && r.start > m.waterClock);

  /* Everything still to come, in the order of the clock. */
  function events(m, slots, all) {
    const L = P.words(m.lang), native = P.control.nativeStatus(m), night = native?.roomNight, start = m.planTimeline.start, end = m.planTimeline.end;
    const tomorrow = m.planForecastDay === "tomorrow", now = tomorrow ? start : m.waterClock;
    const rows = slots.filter((r) => (r.kind === "dhw_reheat" || r.end == null ? r.start >= now : r.end > now) && !r.inputsExpired).map((r) => {
      const [icon, color] = KIND[r.kind] || ["ok", "ok"], water = ["scheduled", "dhw_reheat"].includes(r.kind);
      const run = [m.waterComfort?.eco, m.waterComfort?.normal].find((x) => x && x.start === r.start), target = run?.short;
      return { ts: r.start, icon, color, title: r.kind === "ask" ? r.action : water ? L.water + (run?.eco ? " · Eco" : "") : m.T.td.kind[r.kind] || r.kind,
        sub: r.kind === "scheduled" ? (target ? F(L.schedule_to, { t: target }) : L.schedule) : all && r.why ? r.why
          : r.status === "ask" ? m.today.live.labels[12] : r.status === "forecast" ? "" : approved(m, r, slots) ? F(L.approved_at, { t: m.hhmm(r.start - 300) }) : [L.proposal, tomorrow ? "" : planEnds(m, r)].filter(Boolean).join(" · "),
        why: r.kind === "scheduled" ? L.schedule : r.status === "forecast" ? "" : r.why };
    });
    if (night?.acts && /^\d\d:\d\d$/.test(night.from || "") && /^\d\d:\d\d$/.test(night.until || "")) {
      const day = m.today.live.target;
      for (const [at, on] of [[night.from, true], [night.until, false]]) {
        const t = on ? night.night_c : night.phase === "day" ? day : null;
        for (let ts = start; ts < end; ts += 900) if (ts >= now && m.hhmm(ts) === at) {
          rows.push({ ts, icon: on ? "moon" : "home", color: on ? "night" : "heat", title: on ? L.night_on : L.day_on, sub: fin(t) ? F(L.becomes, { t: deg(m, t) }) : "", why: L.night_why });
          break;
        }
      }
    }
    return rows.sort((a, b) => a.ts - b.ts);
  }

  function today(m) {
    const L = P.words(m.lang), K = P.look, C = K.C, tomorrow = m.planForecastDay === "tomorrow";
    const tl = tomorrow ? m.planTimeline : m.tl, slots = P.plan.slots(m), rows = events(m, slots, false);
    const day = (key, text, on, off) => [`data-plan-day="${key}"`, text, on, off];
    // The next hot-water run belongs in this list, also when it is tomorrow.
    const next = m.waterComfort?.eco || m.waterComfort?.normal, late = !tomorrow && next && next.start >= tl.end && next.start < tl.end + 86400 && !rows.some((r) => r.color === "water")
      ? K.row("drop", C.water, F(L.tomorrow_at, { t: m.hhmm(next.start) }), L.water + (next.eco ? " · Eco" : ""), next.short ? F(L.schedule_to, { t: next.short }) : L.schedule) : "";
    return (P.asks?.render(m) || "") + (tomorrow ? "" : nowPanel(m)) + warnings(m)
      + `<div class="dp-sw"><h3 class="dp-h">${E(L.day)}</h3>${K.seg(L.day, [day("today", L.today, !tomorrow), day("tomorrow", L.tomorrow, tomorrow, m.planOutlook ? "" : L.no_tomorrow)])}</div>`
      + strip(m, tl, slots, !tomorrow) + `<h3 class="dp-h">${E(tomorrow ? L.planned : L.soon)}</h3>`
      + (rows.length ? rows.map((r) => K.row(r.icon, C[r.color], tomorrow || r.ts > m.waterClock ? m.hhmm(r.ts) : F(L.now, { t: "" }).trim(), r.title, r.sub)).join("") : late ? "" : `<p class="dp-note">${E(L.nothing)}</p>`)
      + late + (tomorrow ? `<p class="dp-note">${E(L.room_decides)}</p>` : "") + K.more('data-tab="plan"', L.more_day);
  }

  /* Too cold for a shower, at the top of the tank as well (#1885). While it heats, the page says so already. */
  const EMPTY_C = 35;
  function emptyTank(m) {
    const L = P.words(m.lang), c = m.waterComfort, next = c?.eco || c?.normal;
    if (!m.tabs.includes("water") || !fin(c?.tankC) || m.today.live.mode === 3 || c.heating) return "";
    // Do not substitute the lower probe for an unavailable companion: a
    // stratified tank can still have hot water at the top. One-probe tanks
    // retain the original warning when that is all the installation has.
    if (c.secondProbe && (!c.secondProbe.current || !fin(c.secondProbe.celsius))) return "";
    if (Math.max(c.tankC, c.secondProbe?.celsius ?? c.tankC) >= EMPTY_C) return "";
    const ahead = next && next.start - m.tl.end, when = next && (ahead < 0 ? m.hhmm(next.start) : ahead < 86400 ? F(L.tomorrow_at, { t: m.hhmm(next.start) }) : next.time);
    return [L.tank_empty, next ? F(L.tank_next, { t: when }) : ""].filter(Boolean).join(" ");
  }

  /* Only what the owner has to know now; everything else is on the details page. */
  function warnings(m) {
    const L = P.words(m.lang), note = (text, attrs = "") => `<div class="note warn"${attrs}>${E(text)}</div>`;
    const first = m.notes.find((n) => n.cls === "warn");
    return `<div class="dp-warn">` + (m.powerLimitBlocked ? note(m.T.powerLimitWarning, " data-power-limit-warning") : first ? note(first.text) : "")
      + (emptyTank(m) ? note(emptyTank(m), " data-tank-empty") : "")
      + (m.today.stale ? note(L.stale, " data-plan-stale") : "") + "</div>";
  }

  const SKY = [[/rain|pour|hail|lightning/, "rain", "water"], [/snow/, "snow", "ice"], [/sunny|clear/, "sun", "sunInk"]];
  function weather(m) {
    const L = P.words(m.lang), K = P.look, wx = m.planWeather, day = wx?.today, tl = m.tl, best = tl.solar.filter((r) => r.kw > 0).sort((a, b) => b.kw - a.kw)[0];
    const hourly = (wx?.hourly || []).filter((r) => r.ts >= m.waterClock - 3600 && fin(r.temperature)), every = Math.max(1, Math.floor(Math.min(24, hourly.length) / 6));
    const cells = hourly.filter((_, i) => i % every === 0).slice(0, 6).map((r) => {
      const [, icon, color] = SKY.find(([re]) => re.test(r.condition || "")) || [0, "cloud", ""];
      return `<div><small>${E(m.hhmm(r.ts).slice(0, 2))}</small>${K.icon(icon, color ? K.C[color] : "#7c8894", 20)}<b>${E(P.model.fmt(r.temperature, 0, m.lang))}°</b></div>`;
    }).join("");
    const sub = [fin(day?.low) && fin(day?.temperature) && day.low <= day.temperature ? F(L.f_weather_s, { lo: deg(m, day.low), hi: deg(m, day.temperature) }) : "",
      best ? F(L.f_weather_sun, { kw: P.model.fmt(best.kw, 1, m.lang) + " kW", t: m.hhmm(best.ts) }) : ""].filter(Boolean).join(" · ");
    return K.fold(m, "weather", L.f_weather, sub ? sub.charAt(0).toUpperCase() + sub.slice(1) : L.f_weather_none, (cells ? `<div class="dp-wx">${cells}</div>` : "") + P.today.dailyWeather(m), true);
  }

  function costs(m) {
    const L = P.words(m.lang), K = P.look, a = m.estimates || {}, y = P.model.measuredTariff(m.hass, m.ids)?.yesterday, kwh = (v) => P.model.fmt(v, 1, m.lang) + " kWh";
    const el = [a.heating_el_kwh, a.dhw_el_kwh].filter(fin), rows = [];
    if (fin(a.heating_el_kwh)) rows.push([L.expected_heat, kwh(a.heating_el_kwh) + (fin(a.heating_cost) ? " · " + m.cash(a.heating_cost) : "")]);
    if (fin(a.dhw_el_kwh)) rows.push([L.expected_water, kwh(a.dhw_el_kwh)]);
    if (fin(a.cop)) rows.push([L.cop, P.model.fmt(a.cop, 1, m.lang)]);
    const sub = fin(y?.cost) && fin(y?.kwh) ? F(L.f_cost_y, { d: new Date(y.day + "T12:00:00Z").toLocaleDateString(m.lang, { day: "numeric", month: "long", timeZone: "UTC" }), c: m.cash(y.cost), k: kwh(y.kwh) })
      : el.length ? F(L.f_cost_e, { k: kwh(el.reduce((x, v) => x + v, 0)) }) : L.f_cost_none;
    return K.fold(m, "cost", L.f_cost, sub, (K.table(rows) + K.old(P.today.costBars(m))) || `<p>${E(L.f_cost_none)}</p>`, true);
  }

  function why(m) {
    const L = P.words(m.lang), rows = events(m, P.plan.slots(m), true).filter((r) => r.why);
    return P.look.fold(m, "why", L.f_why, L.f_why_s, rows.map((r) => `<p><b>${E(m.hhmm(r.ts) + " " + r.title.charAt(0).toLowerCase() + r.title.slice(1))}</b> – ${E(r.why)}</p>`).join("") || `<p>${E(L.nothing)}</p>`, true);
  }

  function details(m) {
    const L = P.words(m.lang), K = P.look, T = m.T;
    const context = P.render.inputFreshness(m) + (m.heatingSchedule ? `<div class="note" data-heating-schedule>${E(m.heatingSchedule)}</div>` : "");
    const page = m.plan ? P.plan.render(m) : P.render.actionList(m);
    return K.back('data-tab="today"', L.today_details, T.tabs.today) + nowPanel(m, false) + warnings(m) + `<div class="dp-gap"></div>` + weather(m) + costs(m) + why(m)
      + K.fold(m, "hours", L.f_hours, L.f_hours_s, K.old(page), !!m.planHour || m.planForecastDay !== "today")
      + K.fold(m, "data", L.f_data, L.f_data_s, K.old((P.health?.render(m) || "") + P.today.render(m)
        + (context ? `<div class="planner-context" data-planner-context>${context}</div>` : "")));
  }

  P.day = { today, details, strip, events, planEnds, emptyTank };
  if (window.__dcmPlannerBoot) window.__dcmPlannerBoot();
})();
