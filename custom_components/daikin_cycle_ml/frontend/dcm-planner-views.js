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
    const now = Math.max(P.model.num(a.now) ?? m.waterClock, m.waterClock);
    return m.planned.filter((p) => p.start !== null && p.end !== null && p.start < p.end)
      .sort((x, y) => x.start - y.start || String(x.kind).localeCompare(y.kind)).map((p) => {
      const raw = raws.find((r) => r.kind === p.kind && P.model.num(r.start) === p.start) || null;
      const it = Object.assign({}, p, { raw, past: p.end <= now, when: m.hhmm(p.start) + "–" + m.hhmm(p.end),
        comfort: P.today ? P.today.comfort(p.kind, raw, a.house || {}, m.T, m.lang) : null });
      it.details = details(m, it);
      return it;
    });
  }

  function renderPlan(m) {
    const M = P.model, T = m.T, esc = M.esc;
    const items = m.plan || [];
    const stale = m.today && m.today.stale;
    const upcoming = stale ? [] : items.filter((p) => !p.past);
    const earlier = stale ? items : items.filter((p) => p.past);
    const cards = (rows) => `<div class="acts">` + rows.map((p) => `<article class="act k-${p.kind}${p.past ? " past" : ""}">`
      + `<div class="ah"><b><span aria-hidden="true">${ICON[p.kind] || "•"}</span> ${esc(p.when)} · ${esc(T.td.kind[p.kind] || p.kind)}</b>`
      + `<span class="bs">${esc(stale ? T.td.previous_plan : p.past ? T.pl.done : p.basis || T.basis.modelled)}</span></div>`
      + `<div class="aw"><b>${esc(p.title)}</b></div>`
      + (p.why ? `<div class="aw">${esc(T.pl.why)} ${esc(p.why)}</div>` : "")
      + `<div class="hm2">` + (p.saving ? `<span class="sv${p.cost !== null && p.cost < 0 ? " neg" : ""}">${esc(p.saving)}</span>` : "")
      + (p.comfort ? `<span class="cf">${esc(p.comfort)}</span>` : "") + `</div>`
      + (p.details.length ? `<details><summary class="muted">${esc(T.pl.det)}</summary><div class="kvs">`
        + p.details.map((d) => `<div class="kv"><span>${esc(d[0])}</span><b>${esc(d[1])}</b></div>`).join("") + `</div></details>` : "")
      + `</article>`).join("") + `</div>`;
    let h = upcoming.length ? cards(upcoming)
      : `<div class="note">${esc(stale ? T.td.stale_explain : m.today && m.today.decision === "uncertain" ? T.td.unknown_explain : T.nothing_next)}</div>`;
    if (earlier.length) h += `<details class="tlx" data-plan-history${m.planHistoryOpen ? " open" : ""}><summary>${esc(stale ? T.td.previous_plan : T.td.past_head)} (${earlier.length})</summary><div>${cards(earlier)}</div></details>`;
    const bands = (stale ? [] : m.bands.filter((b) => !b.past && b.end > m.waterClock)).map((b) => `<span class="chip k-${b.kind}" title="${esc(b.why)}">${esc(b.title)}</span>`);
    if (bands.length) h += `<h4>${esc(T.pl.windows)}</h4><div class="chips">${bands.join("")}</div>`;
    return h + P.render.notes(m) + `<div class="note">${esc(T.pl.exec)}</div>`;
  }

  /* Only consume the tracker’s observed history and the explicit solar
     counterfactual. Estimates are never counted as realised savings. */
  function attrs(hass, id) {
    const st = id && hass.states[id];
    return st && st.state !== "unavailable" ? st.attributes || {} : {};
  }

  function adviceModel(hass, ids, lang) {
    const rows = attrs(hass, ids.control).advice_log;
    if (!Array.isArray(rows)) return [];
    let date;
    const fmtOpts = { dateStyle: "medium", timeStyle: "short", timeZone: hass.config && hass.config.time_zone };
    try { date = new Intl.DateTimeFormat(lang, fmtOpts); }
    catch (e) { date = new Intl.DateTimeFormat(lang, { dateStyle: "medium", timeStyle: "short" }); }
    return rows.filter((r) => r && typeof r.action === "string" && r.action.trim()
      && typeof r.ts === "number" && Number.isFinite(r.ts) && Math.abs(r.ts) < 8.64e12)
      .sort((a, b) => b.ts - a.ts).slice(0, 30)
      .map((r) => ({ ...r, when: date.format(r.ts * 1000) }));
  }

  function potentialModel(hass, ids) {
    const row = attrs(hass, ids.solar).missed;
    if (!row || typeof row.day !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(row.day)
        || typeof row.could_kwh !== "number" || !Number.isFinite(row.could_kwh) || row.could_kwh <= 0) return null;
    const noon = new Date(row.day + "T12:00:00Z");
    if (!Number.isFinite(noon.getTime()) || noon.toISOString().slice(0, 10) !== row.day) return null;
    return { day: noon, kwh: row.could_kwh };
  }

  function renderAdvice(m) {
    const M = P.model, T = m.T.al, esc = M.esc;
    const amount = (e) => {
      if (!e) return "";
      const kwh = M.num(e.kwh), cost = M.num(e.cost);
      return [kwh === null ? "" : M.fmt(kwh, 1, m.lang) + " kWh", cost === null ? "" : m.cash(cost)].filter(Boolean).join(" · ");
    };
    return `<section class="sect"><h4>${esc(T.title)}</h4><div class="muted">${esc(T.help)}</div><div class="acts">`
      + m.advice.map((r) => {
        const name = m.hass.states[r.automation]?.attributes?.friendly_name || r.blueprint || r.automation;
        const expected = amount(r.expected), lost = amount(r.lost);
        const status = Object.hasOwn(T.status, r.status) ? T.status[r.status] : T.status.unknown;
        const right = r.outcome && r.outcome.right;
        const result = right === true ? T.yes : right === false ? T.no : r.outcome ? T.unscored : T.pending;
        const outcome = r.outcome || {};
        const observed = (key, label, unit) => typeof outcome[key] === "number" && Number.isFinite(outcome[key])
          ? M.fill(label, { v: M.fmt(outcome[key], 1, m.lang) + " " + unit }) : "";
        const readings = [observed("err_after_k", T.roomError, "K"), observed("gain_k", T.outdoorGain, "K"),
          observed("export_kwh", T.solarExport, "kWh")].filter(Boolean);
        if (typeof outcome.price_window === "number" && Number.isFinite(outcome.price_window)) {
          readings.push(M.fill(T.windowPrice, { v: m.cash(outcome.price_window) + "/kWh" }));
        }
        const parts = [status, result, expected ? M.fill(T.expected, { v: expected }) : "",
          lost ? M.fill(T.lost, { v: lost }) : ""].filter(Boolean);
        return `<article class="act"><div class="ah"><b>${esc(r.action)}</b><span class="bs">${esc(r.when)}</span></div>`
          + `<div class="muted">${esc(name)}</div><div class="aw">${parts.map(esc).join(" · ")}</div>`
          + (readings.length ? `<div class="muted">${readings.map(esc).join(" · ")}</div>` : "")
          + (r.why ? `<div class="muted">${esc(r.why)}</div>` : "") + `</article>`;
      }).join("") + `</div></section>`;
  }

  function renderPotential(m) {
    if (!m.potential) return "";
    const M = P.model, T = m.T.al, esc = M.esc;
    const day = m.potential.day.toLocaleDateString(m.lang, { day: "numeric", month: "short", timeZone: "UTC" });
    const text = M.fill(T.solar, { day, kwh: M.fmt(m.potential.kwh, 1, m.lang) });
    return `<section class="sect"><h4>${esc(T.potential)}</h4><div class="note">${esc(text)}</div></section>`;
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
    return h + renderPotential(m) + `<section class="sect">${P.render.savingsTable(m)}</section>`;
  }

  P.views = { planModel, renderPlan, savingsModel, renderSavings, adviceModel, renderAdvice, potentialModel, details, PERIODS };
  if (window.__dcmPlannerBoot) window.__dcmPlannerBoot();
})();
