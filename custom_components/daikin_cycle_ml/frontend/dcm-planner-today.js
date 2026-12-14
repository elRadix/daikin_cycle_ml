/*
 * Daikin Cycle ML — Planner card: the Today tab (#672, v2.0). Part of
 * custom:daikin-planner-card (see daikin-planner-card.js). Pure functions,
 * no DOM: tested under Node.
 *
 * The next recommendation first (time, why, modelled saving, what it does
 * to the room), four tiles (room, today's modelled saving, the price now,
 * the sun), a compact price chart of the day with the now line and the
 * cheap / dear windows still ahead, the actions to come, the full timeline
 * (folded on a phone) and yesterday's cost against the usual hours. All
 * from the plan and heat_cost_total sensors; nothing is invented: a value
 * that is not there reads "—" with the reason.
 */
(function () {
  "use strict";

  const P = (window.DaikinPlannerCardParts = window.DaikinPlannerCardParts || {});
  const STALE_S = 3600;          // the plan is rebuilt every 15 minutes
  const UPCOMING = 4;
  const C = { cheap: "#43A047", normal: "#90A4AE", expensive: "#E53935", none: "#B0BEC5", actual: "#0097E0", usual: "#90A4AE" };

  /* what an action does to the room, from the plan's own comfort band */
  function comfort(kind, raw, house, T, lang) {
    const M = P.model, band = Array.isArray(house.band_k) ? house.band_k.map(M.num) : null, target = M.num(house.target_c);
    const f = (v) => M.fmt(v, 1, lang);
    if (kind === "preheat" && band && target !== null) return M.fill(T.td.c_up, { k: f(band[1]), to: f(target + band[1]) });
    if (kind === "coast" && band && target !== null) return M.fill(T.td.c_down, { k: f(band[0]), to: f(target - band[0]) });
    if (kind === "solar_boost" && M.num(raw && raw.extra_k) !== null) return M.fill(T.td.c_up_k, { k: f(M.num(raw.extra_k)) });
    if (kind === "dhw_reheat") return T.td.c_dhw;
    return null;
  }

  /* the cheapest (and dearest) window still ahead, by its mean price */
  function windows(m) {
    const M = P.model, tl = m.tl, out = {};
    for (const kind of ["cheap", "expensive"]) {
      let best = null;
      for (const b of m.bands.filter((x) => x.kind === kind && !x.past)) {
        const ps = tl.price.filter((r) => r.v !== null && r.ts >= b.start && r.ts < b.end).map((r) => r.v);
        if (!ps.length) continue;
        const mean = ps.reduce((s, v) => s + v, 0) / ps.length;
        if (!best || (kind === "cheap" ? mean < best.mean : mean > best.mean)) best = { start: b.start, end: b.end, mean };
      }
      out[kind] = best ? Object.assign(best, { x0: tl.x(best.start), x1: tl.x(best.end) }) : null;
    }
    const vals = tl.price.map((r) => r.v).filter((v) => v !== null);
    out.flat = vals.length && !tl.price.some((r) => r.level) ? M.num(vals[0]) : null;
    return out;
  }

  function model(m, a, ctx) {
    const M = P.model, T = m.T, td = T.td, lang = m.lang, hhmm = ctx.hhmm, cash = ctx.cash;
    const now = M.num(a.now), house = a.house || {}, tl = m.tl;
    const nr = a.next || null, nx = m.next;
    const hero = nx ? { kind: nx.kind, when: hhmm(nx.start) + "–" + hhmm(nx.end), title: nx.title, why: nx.why, saving: nx.saving,
      basis: nx.basis, comfort: comfort(nx.kind, nr, house, T, lang) } : null;
    const room = M.num(house.room_c), target = M.num(house.target_c);
    const band = Array.isArray(house.band_k) ? house.band_k.map(M.num) : null;
    const cur = tl.price.find((r) => now !== null && r.ts <= now && now < r.ts + 3600);
    const sun = tl.solar.find((r) => now !== null && r.ts <= now && now < r.ts + 3600);
    const peak = tl.solar.filter((r) => r.kw !== null && (now === null || r.ts + 3600 > now)).sort((x, y) => y.kw - x.kw)[0];
    const saved = M.num(a.saving_cost);
    const sub = [];
    if (target !== null) sub.push(M.fill(td.target, { t: M.fmt(target, 1, lang) }));
    if (band && target !== null) sub.push(M.fill(td.band, { lo: M.fmt(target - band[0], 1, lang), hi: M.fmt(target + band[1], 1, lang) }));
    const kpis = [
      { c: "comfort", k: td.k_room, v: room !== null ? M.fmt(room, 1, lang) + " °C" : T.none, sub: room !== null || sub.length ? sub.join(" · ") : td.no_room },
      { c: "saving", k: T.saving_today, v: saved !== null && saved >= 0.005 ? cash(saved) : T.none,
        sub: saved !== null && saved >= 0.005 ? T.basis.modelled : td.no_saving },
      { c: "price", k: T.price_now, v: cur && cur.v !== null ? cash(cur.v) + "/kWh" : T.none,
        sub: cur && cur.level ? T.levels[cur.level] : cur && cur.v !== null ? td.flat : td.no_price, level: cur && cur.level },
      { c: "solar", k: td.k_solar, v: sun && sun.kw !== null ? M.fmt(sun.kw, 1, lang) + " kW" : T.none,
        sub: !tl.solar.length ? td.no_solar : peak && peak.kw > 0 ? M.fill(td.peak, { kw: M.fmt(peak.kw, 1, lang), t: hhmm(peak.ts) }) : T.src.forecast },
    ];
    const win = windows(m);
    const caps = [];
    if (win.cheap) caps.push(M.fill(td.cheapest, { from: hhmm(win.cheap.start), to: hhmm(win.cheap.end), p: cash(win.cheap.mean) }));
    if (win.expensive) caps.push(M.fill(td.dearest, { from: hhmm(win.expensive.start), to: hhmm(win.expensive.end), p: cash(win.expensive.mean) }));
    if (win.flat !== null) caps.push(M.fill(td.flat_all, { p: cash(win.flat) }));
    if (tl.priceMin !== null && tl.priceMin < 0) caps.push(td.negative);
    const ahead = m.planned.filter((p) => !p.past).sort((x, y) => x.start - y.start);
    const upcoming = ahead.slice(0, UPCOMING).map((p) => ({ kind: p.kind, t: hhmm(p.start) + "–" + hhmm(p.end), name: T.td.kind[p.kind] || p.kind,
      cost: p.cost, saving: p.cost === null || Math.abs(p.cost) < 0.005 ? null : p.cost > 0 ? cash(p.cost) : "+" + cash(-p.cost) }));
    const ts = M.num(a.ts) !== null ? M.num(a.ts) : now;
    const clockNow = ctx.ui && M.num(ctx.ui.clock) !== null ? M.num(ctx.ui.clock) : Date.now() / 1000;
    const tlOpen = ctx.ui && typeof ctx.ui.tl === "boolean" ? ctx.ui.tl : !(ctx.ui && ctx.ui.narrow);
    return { hero, kpis, win, caps, upcoming, arrival: arrivalRows(a, hhmm, lang), more: Math.max(0, ahead.length - UPCOMING), tlOpen,
      updated: ts === null ? null : M.fill(td.updated, { t: hhmm(ts) }), stale: ts !== null && clockNow - ts > STALE_S,
      alt: tl.priceMin === null ? td.no_price : M.fill(td.chart_alt, { lo: cash(tl.priceMin), hi: cash(tl.priceMax),
        cheap: win.cheap ? hhmm(win.cheap.start) + "–" + hhmm(win.cheap.end) : T.none }) };
  }

  /* the day's prices as bars from the zero line (negative prices go below it) */
  function priceChart(m) {
    const M = P.model, tl = m.tl, td = m.today, n = tl.price.length || 24;
    if (tl.priceMin === null) return `<div class="note warn">${M.esc(m.T.no_price)}</div>`;
    const W = m.narrow ? 320 : 480, L = 14, R = 14, top = 14, H = 92, base = H - 16, PW = W - L - R, bw = PW / n;
    const lo = Math.min(0, tl.priceMin), hi = Math.max(0, tl.priceMax), span = hi - lo || 1;
    const Y = (v) => top + (hi - v) / span * (base - top);
    let s = `<svg class="pc" viewBox="0 0 ${W} ${H}" role="img" aria-label="${M.esc(td.alt)}">`;
    for (const k of ["cheap", "expensive"]) {
      const w = td.win[k];
      if (!w) continue;
      const x0 = L + w.x0 * PW, x1 = L + w.x1 * PW;
      s += `<rect x="${x0.toFixed(1)}" y="2" width="${Math.max(2, x1 - x0).toFixed(1)}" height="${base - 2}" rx="3" fill="${C[k]}" opacity=".12"/>`
        + `<text class="wl" x="${((x0 + x1) / 2).toFixed(1)}" y="11" fill="${C[k]}">${M.esc(m.T.levels[k])}</text>`;
    }
    const nowX = tl.nowX;
    for (const r of tl.price) {
      if (r.v === null) continue;
      const y0 = Y(Math.max(0, r.v)), y1 = Y(Math.min(0, r.v)), past = nowX !== null && (r.i + 1) / n <= nowX + 1e-9;
      s += `<rect x="${(L + r.i * bw + 0.6).toFixed(1)}" y="${y0.toFixed(1)}" width="${Math.max(1, bw - 1.2).toFixed(1)}" height="${Math.max(1.5, y1 - y0).toFixed(1)}"`
        + ` rx="1.5" fill="${C[r.level || "none"]}" opacity="${past ? 0.35 : 1}"/>`;
    }
    s += `<line class="z" x1="${L}" x2="${W - R}" y1="${Y(0).toFixed(1)}" y2="${Y(0).toFixed(1)}"/>`;
    const step = m.narrow ? 6 : 3;
    for (let i = 0; i < n; i += step) if (m.hours[i]) s += `<text class="ax" x="${(L + i * bw + bw / 2).toFixed(1)}" y="${H - 3}">${M.esc(m.hours[i].label)}</text>`;
    if (nowX !== null && nowX > 0 && nowX < 1) {
      const x = (L + nowX * PW).toFixed(1);
      s += `<line class="now" x1="${x}" x2="${x}" y1="12" y2="${base}"/>`;
    }
    return s + `</svg>`;
  }

  const ARRIVAL = {
    en: ["Heat-delay preview · advice only", "Modeled room range", "Electrical power"],
    nl: ["Warmtevertraging · alleen advies", "Berekend temperatuurbereik", "Elektrisch vermogen"],
    fr: ["Délai de chauffe · conseil uniquement", "Plage de température estimée", "Puissance électrique"],
    it: ["Ritardo termico · solo consiglio", "Intervallo di temperatura stimato", "Potenza elettrica"],
  };

  function arrivalRows(a, hhmm, lang) {
    const M = P.model, d = a.delayed_heat_advice;
    if (!d || d.basis !== "modeled_advice_only"
        || ![d.starts, d.ends, d.room_low_c, d.room_high_c, d.hp_kw].every(Array.isArray)) return null;
    const rows = d.starts.slice(0, 25).flatMap((t, i) => {
      const start = M.num(t), end = M.num(d.ends[i]), low = M.num(d.room_low_c[i]);
      const high = M.num(d.room_high_c[i]), power = M.num(d.hp_kw[i]);
      if ([start, end, low, high, power].includes(null) || start >= end || low > high || power < 0) return [];
      return [[hhmm(start) + "–" + hhmm(end), M.fmt(low, 1, lang) + "–" + M.fmt(high, 1, lang) + " °C",
        M.fmt(power, 2, lang) + " kW"]];
    });
    return rows.length ? { labels: ARRIVAL[lang] || ARRIVAL.en, rows } : null;
  }

  function render(m) {
    const M = P.model, R = P.render, td = m.today, T = m.T, esc = M.esc;
    let h = "";
    if (td.hero) {
      h += `<section class="hero k-${td.hero.kind}" aria-label="${esc(T.td.next_head)}"><div class="hk">${esc(T.td.next_head)} · ${esc(td.hero.when)}</div>`
        + `<div class="hv">${esc(td.hero.title)}</div>` + (td.hero.why ? `<div class="hw">${esc(td.hero.why)}</div>` : "")
        + `<div class="hm2">` + (td.hero.saving ? `<span class="sv">${esc(td.hero.saving)}${td.hero.basis ? " · " + esc(td.hero.basis) : ""}</span>` : "")
        + (td.hero.comfort ? `<span class="cf">${esc(td.hero.comfort)}</span>` : "") + `</div></section>`;
    } else {
      h += `<section class="hero"><div class="hk">${esc(T.td.next_head)}</div><div class="hv">${esc(T.nothing_next)}</div>`
        + `<div class="hw">${esc(T.td.nothing_why)}</div></section>`;
    }
    h += `<div class="kpis">` + td.kpis.map((k) => `<div class="kpi c-${k.c}${k.level ? " lv-" + k.level : ""}"><div class="tk">${esc(k.k)}</div>`
      + `<div class="tv">${esc(k.v)}</div>` + (k.sub ? `<div class="ts">${esc(k.sub)}</div>` : "") + `</div>`).join("") + `</div>`;
    h += `<div class="grid2"><section class="sect"><div class="sh"><h4>${esc(T.td.price_head)}</h4></div>${priceChart(m)}`
      + td.caps.map((c) => `<div class="muted">${esc(c)}</div>`).join("") + `</section>`;
    h += `<section class="sect"><div class="sh"><h4>${esc(T.td.up_head)}</h4>`
      + (td.more ? `<button type="button" class="x btn" data-tab="plan" style="font-size:.8em;width:auto">${esc(M.fill(T.td.more, { n: td.more }))}</button>` : "") + `</div>`
      + (td.upcoming.length ? `<div class="up">` + td.upcoming.map((u) => `<div class="ur k-${u.kind}"><span class="t">${esc(u.t)}</span>`
        + `<span class="n">${esc(u.name)}</span><span class="s${u.cost !== null && u.cost < 0 ? " neg" : ""}">${esc(u.saving || "")}</span></div>`).join("") + `</div>`
        : `<div class="note">${esc(T.nothing_next)}</div>`) + `</section></div>`;
    h += `<details class="tlx"${td.tlOpen ? " open" : ""}><summary data-act="tl" aria-expanded="${td.tlOpen}">${esc(T.td.tl_head)}</summary>`
      + `<div><div class="chart">${R.timelineSvg(m)}</div>${R.legend(m)}${R.hourBox(m)}</div></details>`;
    if (td.arrival && !td.stale) {
      const [heading, temperature, power] = td.arrival.labels;
      h += `<details class="tlx"><summary>${esc(heading)}</summary><div class="up">`
        + td.arrival.rows.map(([time, range, kw]) => `<div class="ur"><span class="t">${esc(time)}</span>`
          + `<span class="n" title="${esc(temperature)}">${esc(range)}</span>`
          + `<span class="s" title="${esc(power)}">${esc(kw)}</span></div>`).join("") + `</div></details>`;
    }
    h += costBars(m) + R.notes(m);
    return h;
  }

  /* #643: yesterday's measured cost against the same kWh at the usual hours, on one scale */
  function costBars(m) {
    const M = P.model, c = m.cost, T = m.T, esc = M.esc;
    if (!c) return "";
    let bars = "";
    if (c.actual !== null && c.normal !== null) {
      const top = Math.max(c.actual, c.normal) || 1;
      const bar = (k, v, col) => `<span>${esc(T.td[k])}</span><span class="bar"><i style="width:${(v / top * 100).toFixed(1)}%;background:${col}"></i></span><b>${esc(m.cash(v))}</b>`;
      bars = `<div class="cb">${bar("actual", c.actual, C.actual)}${bar("usual", c.normal, C.usual)}</div>`;
    }
    return `<section class="sect"><div class="sh"><h4>${esc(T.td.cost_head)}</h4></div>${bars}${P.render.cost(m)}`
      + `<div class="muted">${esc(T.td.cost_basis)}</div></section>`;
  }

  P.today = { model, render, priceChart, costBars, comfort, windows };
  if (window.__dcmPlannerBoot) window.__dcmPlannerBoot();
})();
