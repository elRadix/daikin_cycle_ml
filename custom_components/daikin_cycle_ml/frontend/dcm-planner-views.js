/*
 * Daikin Cycle ML — Planner card: the Plan and Savings tabs (#672, v2.0).
 * Part of custom:daikin-planner-card (see daikin-planner-card.js). Pure
 * functions, no DOM: tested under Node.
 *
 * Plan: every planned action in time order, with why, what it does to the
 * room, the modelled saving (or extra cost) and its details (the price,
 * outside temperature and sun of its hours). Nothing here says an action
 * was carried out: the card advises; a blueprint acts only when set up.
 *
 * Savings: four things kept apart, never summed: the measured electricity
 * cost of a period, the same kWh at the usual hours (a comparison), today's
 * modelled opportunities and the blueprint ledger.
 */
(function () {
  "use strict";

  const P = (window.DaikinPlannerCardParts = window.DaikinPlannerCardParts || {});
  const PERIODS = ["week", "month", "year"];
  const ICON = { preheat: "🔥", coast: "🌙", dhw_reheat: "💧", solar_boost: "☀" };

  /* the hours an action covers: mean price, outside temperature and sun */
  function details(m, p) {
    const M = P.model, T = m.T.pl, tl = m.tl, lang = m.lang;
    const inside = (r) => r.ts !== null && r.ts < p.end && r.ts + 3600 > p.start;
    const mean = (xs) => (xs.length ? xs.reduce((s, v) => s + v, 0) / xs.length : null);
    const pr = tl.price.filter(inside).filter((r) => r.v !== null);
    const to = tl.t_out.filter(inside).filter((r) => r.v !== null);
    const sun = tl.solar.filter(inside).filter((r) => r.kw !== null);
    const out = [];
    const mp = mean(pr.map((r) => r.v));
    if (mp !== null) {
      const lv = pr.map((r) => r.level).filter(Boolean);
      out.push([T.d_price, m.cash(mp) + "/kWh" + (lv.length ? " · " + m.T.levels[lv[0]] : "")]);
    }
    const mt = mean(to.map((r) => r.v));
    if (mt !== null) out.push([T.d_out, M.fmt(mt, 1, lang) + " °C · " + m.T.src[to.some((r) => r.src === "forecast") ? "forecast" : "measured"]]);
    const ms = mean(sun.map((r) => r.kw));
    if (ms !== null && ms > 0) out.push([T.d_sun, M.fmt(ms, 1, lang) + " kW · " + m.T.src.forecast]);
    if (p.raw && p.raw.planned && p.raw.moved) out.push([T.d_usual, m.hhmm(p.raw.planned)]);
    if (p.basis) out.push([T.d_basis, p.basis]);
    return out;
  }

  function planModel(m, a) {
    const raws = Array.isArray(a.actions) ? a.actions : [];
    return m.planned.slice().sort((x, y) => x.start - y.start || String(x.kind).localeCompare(y.kind)).map((p) => {
      const raw = raws.find((r) => r.kind === p.kind && P.model.num(r.start) === p.start) || null;
      const it = Object.assign({}, p, { raw, when: m.hhmm(p.start) + "–" + m.hhmm(p.end),
        comfort: P.today ? P.today.comfort(p.kind, raw, a.house || {}, m.T, m.lang) : null });
      it.details = details(m, it);
      return it;
    });
  }

  function renderPlan(m) {
    const M = P.model, T = m.T, esc = M.esc;
    const items = m.plan || [];
    let h = items.length ? `<div class="acts">` + items.map((p) => `<article class="act k-${p.kind}${p.past ? " past" : ""}">`
      + `<div class="ah"><b><span aria-hidden="true">${ICON[p.kind] || "•"}</span> ${esc(p.when)} · ${esc(T.td.kind[p.kind] || p.kind)}</b>`
      + `<span class="bs">${esc(p.past ? T.pl.done : p.basis || T.basis.modelled)}</span></div>`
      + `<div class="aw"><b>${esc(p.title)}</b></div>`
      + (p.why ? `<div class="aw">${esc(T.pl.why)} ${esc(p.why)}</div>` : "")
      + `<div class="hm2">` + (p.saving ? `<span class="sv${p.cost !== null && p.cost < 0 ? " neg" : ""}">${esc(p.saving)}</span>` : "")
      + (p.comfort ? `<span class="cf">${esc(p.comfort)}</span>` : "") + `</div>`
      + (p.details.length ? `<details><summary class="muted">${esc(T.pl.det)}</summary><div class="kvs">`
        + p.details.map((d) => `<div class="kv"><span>${esc(d[0])}</span><b>${esc(d[1])}</b></div>`).join("") + `</div></details>` : "")
      + `</article>`).join("") + `</div>`
      : `<div class="note">${esc(T.nothing_next)}</div>`;
    const bands = m.bands.filter((b) => !b.past).map((b) => `<span class="chip k-${b.kind}" title="${esc(b.why)}">${esc(b.title)}</span>`);
    if (bands.length) h += `<h4>${esc(T.pl.windows)}</h4><div class="chips">${bands.join("")}</div>`;
    return h + P.render.notes(m) + `<div class="note">${esc(T.pl.exec)}</div>`;
  }

  /* ---------- Savings ---------- */

  function savingsModel(m, a, ui) {
    const M = P.model, T = m.T.s2;
    const st = m.ids.heat_cost_total && m.hass.states[m.ids.heat_cost_total];
    const periods = ((st && st.attributes && st.attributes.tariff) || {}).periods || {};
    const have = PERIODS.filter((k) => periods[k] && M.num(periods[k].cost) !== null);
    const want = ui && PERIODS.includes(ui.sp) ? ui.sp : "month";
    const sp = have.includes(want) ? want : have[0] || want;
    const per = periods[sp] || null;
    let measured = null;
    if (per && M.num(per.cost) !== null) {
      const cost = M.num(per.cost), normal = M.num(per.normal_cost), saved = M.num(per.saved);
      measured = { cost, normal, saved, days: per.days || 0, partial: per.days_partial || 0, compared: per.days_saved || 0, key: per.key || "",
        kwh: M.num(per.kwh), paid: M.num(per.price_paid) };
    }
    const house = a.house || {};
    const hs = house.ok ? M.num(house.saving_cost) : null;
    const dhw = m.planned.filter((p) => p.kind === "dhw_reheat" && p.cost !== null).reduce((s, p) => s + p.cost, 0);
    const modelled = [];
    if (hs !== null && Math.abs(hs) >= 0.005) modelled.push([T.m_house, m.cash(hs)]);
    if (Math.abs(dhw) >= 0.005) modelled.push([T.m_dhw, m.cash(dhw)]);
    return { periods: have, sp, measured, modelled, total: M.num(a.saving_cost) };
  }

  function renderSavings(m) {
    const M = P.model, T = m.T, S = T.s2, esc = M.esc, sv = m.sv;
    let h = `<section class="sect"><div class="sh"><h4>${esc(S.measured_head)}</h4>`;
    if (sv.periods.length > 1) {
      h += `<div class="seg" role="group" aria-label="${esc(S.period)}">` + sv.periods.map((k) => `<button type="button" data-sp="${k}"`
        + ` aria-pressed="${k === sv.sp}" class="${k === sv.sp ? "on" : ""}">${esc(S.per[k])}</button>`).join("") + `</div>`;
    }
    h += `</div>`;
    const ms = sv.measured;
    if (!ms) h += `<div class="note">${esc(S.no_cost)}</div>`;
    else {
      h += `<div class="kvs"><div class="kv"><span>${esc(S.cost)}</span><b>${esc(m.cash(ms.cost))}</b></div>`
        + (ms.kwh !== null ? `<div class="kv"><span>${esc(S.kwh)}</span><b>${esc(M.fmt(ms.kwh, 1, m.lang))} kWh</b></div>` : "")
        + (ms.paid !== null ? `<div class="kv"><span>${esc(S.paid)}</span><b>${esc(m.cash(ms.paid))}/kWh</b></div>` : "") + `</div>`;
      if (ms.normal !== null && ms.saved !== null) {
        const actual = ms.compared >= ms.days ? ms.cost : ms.normal - ms.saved, top = Math.max(actual, ms.normal) || 1;
        const bar = (k, v, col) => `<span>${esc(S[k])}</span><span class="bar"><i style="width:${(Math.max(0, v) / top * 100).toFixed(1)}%;background:${col}"></i></span><b>${esc(m.cash(v))}</b>`;
        h += `<div class="cb">${bar("actual", actual, "#0097E0")}${bar("usual", ms.normal, "#90A4AE")}</div>`
          + `<div class="${ms.saved >= 0 ? "sv" : "sv neg"}">${esc(M.fill(ms.saved >= 0 ? S.diff_saved : S.diff_more, { v: m.cash(Math.abs(ms.saved)) }))}</div>`;
      }
      if (ms.partial) h += `<div class="muted">${esc(M.fill(T.cost.partial_days, { n: ms.partial }))}</div>`;
      h += `<div class="muted">${esc(M.fill(S.days, { n: ms.days, d: ms.compared, key: ms.key }))} ${esc(S.basis)}</div>`;
    }
    h += `</section><section class="sect"><h4>${esc(S.modelled_head)}</h4>`
      + (sv.modelled.length ? `<div class="kvs">` + sv.modelled.map((r) => `<div class="kv"><span>${esc(r[0])}</span><b>${esc(r[1])}</b></div>`).join("") + `</div>`
        : `<div class="muted">${esc(S.modelled_none)}</div>`)
      + `<div class="muted">${esc(S.modelled_basis)}</div></section>`;
    return h + `<section class="sect">${P.render.savingsTable(m)}</section>`;
  }

  P.views = { planModel, renderPlan, savingsModel, renderSavings, details, PERIODS };
  if (window.__dcmPlannerBoot) window.__dcmPlannerBoot();
})();
