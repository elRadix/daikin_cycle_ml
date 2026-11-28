/*
 * Daikin Cycle ML — Building card: HTML of the tabs, tiles and the heat-loss
 * chart. Part of custom:daikin-building-card. Pure functions on the view
 * model of dcm-building-model.js: tested under Node.
 */
(function () {
  "use strict";

  const P = (window.DaikinBuildingCardParts = window.DaikinBuildingCardParts || {});
  const COL = { good: "#43A047", watch: "#FB8C00", act: "#E53935", dot: "#7FB8DA", line: "#0097E0", new: "#FB8C00" };
  const CLS_COL = { passive: "#2E7D32", very_good: "#43A047", good: "#7CB342", moderate: "#FB8C00", poor: "#E53935" };

  function fmt(lang) {
    const cache = {};
    return (v, dec) => {
      if (v === null || v === undefined || !isFinite(v)) return "—";
      const k = String(dec);
      cache[k] = cache[k] || new Intl.NumberFormat(lang, { minimumFractionDigits: dec, maximumFractionDigits: dec });
      return cache[k].format(v);
    };
  }

  function tile(k, v, unit, sub) {
    const E = P.model.esc;
    return `<div class="tile"><div class="tk">${E(k)}</div><div class="tv">${E(v)}${unit ? ` <small>${E(unit)}</small>` : ""}</div>`
      + (sub ? `<div class="ts">${sub}</div>` : "") + `</div>`;
  }

  function note(text, col) {
    return `<div class="note"${col ? ` style="border-left:4px solid ${col}"` : ""}>${P.model.esc(text)}</div>`;
  }

  function kv(k, v) {
    const E = P.model.esc;
    return `<div class="kv"><span>${E(k)}</span><b>${E(v)}</b></div>`;
  }

  function pct(f, p) { return (p > 0 ? "+" : "") + f(p, 0) + " %"; }

  function statusNote(m) {
    const T = m.T, F = P.model.fill;
    if (m.published) return "";
    const why = (T.reason && T.reason[m.reason]) || T.reason.too_few_days;
    return note(F(T.learning, { n: m.validDays, min: m.minDays }) + ". " + why, COL.watch);
  }

  function overview(m) {
    const T = m.T, f = fmt(m.lang), F = P.model.fill, E = P.model.esc;
    const ua = m.published ? f(m.ua, 0) : "—";
    const uaSub = m.published ? (m.fit.sigma !== null ? "± " + f(m.fit.sigma, 0) + " W/K" : "")
      : (m.learning !== null ? E(F(T.learning_value, { v: f(m.learning, 0) })) : E(F(T.learning, { n: m.validDays, min: m.minDays })));
    const pk = m.peak;
    const pkSub = pk.kw !== null ? E(F(T.at_design, { t: f(pk.design, 0), r: f(pk.ref, 0) })) : "";
    const cls = m.specific.cls;
    const spSub = m.specific.w_m2 === null ? E(T.no_area)
      : cls ? `<span class="pill" style="background:${CLS_COL[cls]}">${E(T.cls[cls])}</span>` : E(T.cls_unsure);
    let html = `<div class="tiles">`
      + tile(T.t_ua, ua, "W/K", uaSub)
      + tile(T.t_peak, f(pk.kw, 1), "kW", pkSub)
      + tile(T.t_spec, f(m.specific.w_m2, 0), "W/m²", spSub)
      + tile(T.t_per_dd, f(m.dd.perDd, 1), T.c_per, E(T.win.week))
      + tile(T.t_dd_today, f(m.dd.today, 1), "", m.dd.scheme ? E(T.scheme + " " + m.dd.scheme) : "")
      + `</div>`;
    html += statusNote(m);
    if (pk.comfort !== null && pk.kw !== null) html += `<div class="muted">${E(F(T.at_comfort, { v: f(pk.comfort, 1) }))}</div>`;
    const rows = [];
    if (m.installer) {
      const col = m.installer === "close" ? COL.good : COL.watch;
      rows.push([T.installer, F(T.inst[m.installer], { p: pct(f, m.peak.diff) }), col]);
    }
    if (m.sizing) {
      const col = m.sizing.verdict === "ok" ? COL.good : COL.watch;
      rows.push([T.sizing, F(T.size[m.sizing.verdict], { kw: f(m.nominalKw, 0), peak: f(pk.kw, 1) }), col]);
    }
    if (rows.length) {
      html += `<div class="vds">` + rows.map(([k, v, col]) => `<div class="vd"><i class="dot" style="background:${col}"></i>`
        + `<span><b>${E(k)}</b><br>${E(v)}</span></div>`).join("") + `</div>`;
    }
    return html;
  }

  function svgChart(m) {
    const T = m.T, c = m.chart, f = fmt(m.lang), E = P.model.esc;
    if (!c) return note(T.no_points);
    const W = 520, H = 230, L = 40, R = 12, Tp = 12, B = 34;
    const xs = c.pts.map((p) => p.x), ys = c.pts.map((p) => p.y).concat(c.line ? c.line.map((p) => p.y) : []);
    const x0 = Math.floor(Math.min(0, ...xs)), x1 = Math.ceil(Math.max(...xs) + 1);
    const y0 = Math.min(0, Math.floor(Math.min(...ys))), y1 = Math.ceil(Math.max(...ys) * 1.1 + 0.01);
    const X = (x) => L + (x - x0) / (x1 - x0 || 1) * (W - L - R);
    const Y = (y) => Tp + (1 - (y - y0) / (y1 - y0 || 1)) * (H - Tp - B);
    const tick = (a, b, n) => { const s = Math.max(1, Math.ceil((b - a) / n)); const out = []; for (let v = Math.ceil(a / s) * s; v <= b; v += s) out.push(v); return out; };
    let s = `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${E(T.chart)}">`;
    for (const v of tick(y0, y1, 5)) s += `<line x1="${L}" x2="${W - R}" y1="${Y(v)}" y2="${Y(v)}" class="grid"/><text class="ax" x="${L - 5}" y="${Y(v) + 3}" text-anchor="end">${f(v, 0)}</text>`;
    for (const v of tick(x0, x1, 8)) s += `<text class="ax" x="${X(v)}" y="${H - B + 13}" text-anchor="middle">${f(v, 0)}</text>`;
    s += `<text class="ax" x="${(L + W - R) / 2}" y="${H - 4}" text-anchor="middle">${E(T.ax_x)}</text>`;
    s += `<text class="ax" x="4" y="${Tp + 4}">${E(T.ax_y)}</text>`;
    c.pts.forEach((p, i) => {
      s += `<circle cx="${X(p.x).toFixed(1)}" cy="${Y(p.y).toFixed(1)}" r="${i === 0 ? 4.5 : 3.2}" fill="${i === 0 ? COL.new : COL.dot}" fill-opacity="${i === 0 ? 1 : 0.8}">`
        + `<title>${E((p.day || "") + " · " + f(p.x, 1) + " K · " + f(p.y, 2) + " kW")}</title></circle>`;
    });
    if (c.line) s += `<line x1="${X(c.line[0].x)}" y1="${Y(c.line[0].y)}" x2="${X(c.line[1].x)}" y2="${Y(c.line[1].y)}" stroke="${COL.line}" stroke-width="2.5"${m.published ? "" : ' stroke-dasharray="6 4"'}/>`;
    s += `</svg>`;
    s += `<div class="lg"><span><i style="background:${COL.dot}"></i>${E(T.lg_day)}</span><span><i style="background:${COL.new}"></i>${E(T.lg_new)}</span>`
      + (c.line ? `<span><i style="background:${COL.line}"></i>${E(T.lg_line)}</span>` : "") + `</div>`;
    return s;
  }

  function heatLoss(m) {
    const T = m.T, f = fmt(m.lang), fit = m.fit, E = P.model.esc;
    let html = `<h4>${E(T.chart)}</h4>` + svgChart(m) + statusNote(m);
    html += `<h4>${E(T.fit)}</h4><div class="kvs">`
      + kv(T.t_ua, m.published ? f(m.ua, 0) + " W/K" : (m.learning !== null ? "(" + f(m.learning, 0) + " W/K)" : "—"))
      + kv(T.f_sigma, fit.sigma !== null ? f(fit.sigma, 0) + " W/K" : "—")
      + kv(T.f_gains, fit.gains !== null ? f(fit.gains, 0) + " W" : "—")
      + kv(T.f_solar, fit.solar !== null ? f(fit.solar, 0) + " W" : "—")
      + kv(T.f_r2, f(fit.r2, 2))
      + kv(T.f_balance, fit.balance !== null ? f(fit.balance, 1) + " °C" : "—")
      + kv(T.f_tout, fit.tOut && fit.tOut[0] !== null ? f(fit.tOut[0], 1) + " … " + f(fit.tOut[1], 1) + " °C" : "—")
      + kv(T.f_tin, fit.tIn !== null ? f(fit.tIn, 1) + " °C" : "—")
      + kv(T.f_valid, String(m.validDays))
      + kv(T.f_recon, String(fit.reconstructed))
      + `</div>`;
    if (fit.rejected.length) {
      html += `<h4>${E(T.rejected)}</h4><div class="kvs">` + fit.rejected.map(([k, n]) => kv((T.rej && T.rej[k]) || k, String(n))).join("") + `</div>`;
    }
    return html + `<div class="muted">${E(T.how)}</div>`;
  }

  function degreeDays(m) {
    const T = m.T, f = fmt(m.lang), d = m.dd, E = P.model.esc, F = P.model.fill;
    let html = `<div class="tiles">` + tile(T.today, f(d.today, 1), "", d.outdoor !== null ? E(T.outdoor + ": " + f(d.outdoor, 1) + " °C") : "")
      + tile(T.yesterday, f(d.yesterday, 1), "", "")
      + tile(d.since ? F(T.season, { d: d.since }) : T.win.season, f(d.season, 0), "", d.scheme ? E(T.scheme + " " + d.scheme) : "")
      + `</div>`;
    html += `<div class="tw"><table><thead><tr><th></th><th class="r">${E(T.c_heat)}</th><th class="r">${E(T.c_dd)}</th>`
      + `<th class="r">${E(T.c_days)}</th><th class="r">${E(T.c_per)}</th></tr></thead><tbody>`
      + d.windows.map((w) => `<tr><td>${E(T.win[w.w])}</td><td class="r">${f(P.model.num(w.kwh), 0)} kWh</td><td class="r">${f(P.model.num(w.dd), 0)}</td>`
        + `<td class="r">${w.days === undefined ? "—" : E(w.days)}</td><td class="r"><b>${f(P.model.num(w.kwh_per_dd), 2)}</b></td></tr>`).join("")
      + `</tbody></table></div>`;
    return html + `<div class="muted">${E(T.dd_how)}</div>`;
  }

  function profileTab(m) {
    const T = m.T, f = fmt(m.lang), E = P.model.esc;
    const unit = { floor_area_m2: " m²", screed_thickness_cm: " cm", design_temp_c: " °C", ref_indoor_c: " °C", calc_heat_loss_w: " W" };
    const show = (k, v) => {
      if (v === null || v === "" || v === "unknown" || ((k === "floor_area_m2" || k === "screed_thickness_cm" || k === "calc_heat_loss_w") && !(Number(v) > 0))) return T.not_set;
      if (T.choice[k]) return T.choice[k][v] || String(v);
      const n = P.model.num(v);
      return n === null ? String(v) : f(n, n % 1 ? 1 : 0) + (unit[k] || "");
    };
    let html = m.profileSet ? "" : note(T.profile_empty);
    html += `<div class="kvs">` + m.profile.map((p) => kv(T.p[p.k], show(p.k, p.v))).join("") + `</div>`;
    return html + `<div class="muted">${E(T.profile_hint)}</div>`;
  }

  function render(m, config) {
    const T = m.T, E = P.model.esc;
    const title = (config && config.title) || T.title;
    const head = `<div class="head"><div class="ic">🏠</div><div class="hm"><div class="ht">${E(title)}</div>`
      + `<div class="hs">${E(m.model || "Daikin Cycle ML")}</div></div>`
      + (m.published ? `<span class="badge" style="background:${COL.good}">${E(fmt(m.lang)(m.ua, 0))} W/K</span>` : "") + `</div>`;
    if (!m.ok) return head + `<div class="body">${note(T.no_entity, COL.act)}</div>`;
    const tabs = `<div class="tabs" role="tablist">` + m.tabs.map((t) => `<button type="button" role="tab" data-tab="${t}" aria-selected="${t === m.tab}" class="tab${t === m.tab ? " on" : ""}">${E(T.tabs[t])}</button>`).join("") + `</div>`;
    const body = { overview, heat_loss: heatLoss, degree_days: degreeDays, profile: profileTab }[m.tab](m);
    return head + `<div class="body">${tabs}<div class="panel">${body}</div></div>`;
  }

  P.render = { render, fmt, overview, heatLoss, degreeDays, profileTab, svgChart };
  if (window.__dcmBuildingBoot) window.__dcmBuildingBoot();
})();
