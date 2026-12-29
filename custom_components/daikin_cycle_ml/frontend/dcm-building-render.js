/*
 * Daikin Cycle ML — Building card: HTML of the tabs, tiles and the heat-loss
 * chart. Part of custom:daikin-building-card. Pure functions on the view
 * model of dcm-building-model.js: tested under Node.
 */
(function () {
  "use strict";

  const P = (window.DaikinBuildingCardParts = window.DaikinBuildingCardParts || {});
  const COL = { good: "#43A047", watch: "#FB8C00", act: "#E53935", dot: "#7FB8DA", line: "#0097E0", new: "#FB8C00" };
  const DOC_URL = "https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/BUILDING.md";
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
    if (m.published) return m.scatter ? note(T.fit_scatter, COL.watch) : "";
    const why = (T.reason && T.reason[m.reason]) || T.reason.too_few_days;
    return note(F(T.learning, { n: m.validDays, min: m.minDays }) + ". " + why
      + (m.learning !== null ? " " + T.provisional_gains : ""), COL.watch);
  }

  function overview(m) {
    const T = m.T, f = fmt(m.lang), F = P.model.fill, E = P.model.esc;
    const ua = m.published ? f(m.ua, 0) : "—";
    const uaSub = m.published ? (m.fit.sigma !== null ? "± " + f(m.fit.sigma, 0) + " W/K" : "")
      : (m.learning !== null ? E(F(T.learning_value, { v: f(m.learning, 0) })) : E(F(T.learning, { n: m.validDays, min: m.minDays })));
    const pk = m.peak;
    const sp = m.specific;
    const { checkedArea, suspect, cls } = sp;
    const perArea = sp.w_m2 !== null && sp.area !== null
      ? E(F(T.peak_area, { w: f(sp.w_m2, 0), a: f(sp.area, 0) })) : "";
    const atDesign = pk.kw !== null ? E(F(T.at_design, { t: f(pk.design, 0), r: f(pk.ref, 0) })) : "";
    const pkSub = [atDesign, perArea].filter(Boolean).join(" · ");
    const spSub = m.specific.w_m2 === null ? E(m.areaSet !== null ? F(T.area_wait, { a: f(m.areaSet, 0) }) : T.no_area)
      : cls ? `<span class="pill" style="background:${CLS_COL[cls]}">${E(T.cls[cls])}</span>` : suspect ? "" : E(T.cls_unsure);
    let html = `<div class="tiles">`
      + tile(T.t_ua, ua, "W/K", m.published ? [uaSub, E(T.ua_lower)].filter(Boolean).join(" · ") : uaSub)
      + tile(T.t_peak, f(pk.kw, 1), "kW", pkSub)
      + tile(T.t_spec, f(m.specific.w_m2, 0), "W/m²", spSub)
      + tile(T.t_per_dd, f(m.dd.perDd, 1), T.c_per, E(T.win.week))
      + tile(T.t_dd_today, f(m.dd.today, 1), "", m.dd.scheme ? E(T.scheme + " " + m.dd.scheme) : "")
      + `</div>`;
    if (suspect) html += note(F(T.area_check, { a: f(checkedArea, 0) }), COL.watch)
      + `<button type="button" class="tab profile-check" data-tab="profile">${E(T.tabs.profile)}</button>`;
    html += statusNote(m);
    if (pk.comfort !== null && pk.kw !== null) html += `<div class="muted">${E(F(T.at_comfort, { v: f(pk.comfort, 1) }))}</div>`;
    const rows = [];
    if (m.installer) {
      const col = m.installer === "close" ? COL.good : COL.watch;
      rows.push([T.installer, P.model.installerText(m, f), col]);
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
      /* newest orange; rebuilt from history as a ring; less coverage paler */
      const col = i === 0 ? COL.new : COL.dot;
      const look = p.rec && i !== 0 ? `fill="none" stroke="${col}" stroke-width="1.6"`
        : `fill="${col}" fill-opacity="${i === 0 ? 1 : p.cov < 0.95 ? 0.4 : 0.85}"`;
      s += `<circle cx="${X(p.x).toFixed(1)}" cy="${Y(p.y).toFixed(1)}" r="${i === 0 ? 4.5 : 3.2}" ${look}>`
        + `<title>${E((p.day || "") + " · " + f(p.x, 1) + " K · " + f(p.y, 2) + " kW · " + f(p.cov * 100, 0) + " %")}</title></circle>`;
    });
    if (c.line) s += `<line x1="${X(c.line[0].x)}" y1="${Y(c.line[0].y)}" x2="${X(c.line[1].x)}" y2="${Y(c.line[1].y)}" stroke="${COL.line}" stroke-width="2.5"${m.published ? "" : ' stroke-dasharray="6 4"'}/>`;
    s += `</svg>`;
    s += `<div class="lg"><span><i style="background:${COL.dot}"></i>${E(T.lg_day)}</span><span><i style="background:${COL.new}"></i>${E(T.lg_new)}</span>`
      + (c.pts.some((p) => p.cov < 0.95) ? `<span><i style="background:${COL.dot};opacity:.4"></i>${E(T.lg_low)}</span>` : "")
      + (c.pts.some((p) => p.rec) ? `<span><i style="border:1.6px solid ${COL.dot};background:none;border-radius:50%"></i>${E(T.lg_rec)}</span>` : "")
      + (c.line ? `<span><i style="background:${COL.line}"></i>${E(T.lg_line)}</span>` : "") + `</div>`;
    return s;
  }

  function heatLoss(m) {
    const T = m.T, f = fmt(m.lang), fit = m.fit, E = P.model.esc;
    let html = `<h4>${E(T.chart)}</h4>` + svgChart(m) + statusNote(m);
    html += `<h4>${E(T.fit)}</h4><div class="kvs">`
      + kv(T.t_ua, m.published ? f(m.ua, 0) + " W/K" : (m.learning !== null ? "(" + f(m.learning, 0) + " W/K)" : "—"))
      /* the fit's details mean something only once it is published: a
         provisional fit over a few days gives arbitrary gains and r² */
      + (m.published ? kv(T.f_sigma, fit.sigma !== null ? f(fit.sigma, 0) + " W/K" : "—")
        + kv(T.f_gains, fit.gains !== null ? f(fit.gains, 0) + " W" : "—")
        + kv(T.f_solar, fit.solar !== null ? f(fit.solar, 0) + " W" : "—")
        + kv(T.f_r2, f(fit.r2, 2))
        + kv(T.f_balance, fit.balance !== null ? f(fit.balance, 1) + " °C" : "—") : "")
      + kv(T.f_tout, fit.tOut && fit.tOut[0] !== null ? f(fit.tOut[0], 1) + " … " + f(fit.tOut[1], 1) + " °C" : "—")
      + kv(T.f_tin, fit.tIn !== null ? f(fit.tIn, 1) + " °C" : "—")
      + kv(T.f_valid, String(m.validDays))
      + kv(T.f_recon, String(fit.reconstructed))
      + `</div>`;
    if (fit.rejected.length) {
      html += `<h4>${E(T.rejected)}</h4><div class="kvs">` + fit.rejected.map(([k, n]) => kv((T.rej && T.rej[k]) || k, String(n))).join("") + `</div>`;
    }
    if (m.night.ua !== null) html += note(P.model.fill(T.night, { v: f(m.night.ua, 0), n: m.night.n }));
    return html + `<div class="muted">${E(T.how)} ${E(T.emitters_help)}</div>`
      + `<details><summary>${E(T.class_scale)}</summary><div class="muted">${E(P.model.fill(T.scale_bands, T.cls))}</div></details>`;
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
      + (d.last ? `<tr class="ls"><td>${E(T.win.last_season)}</td><td class="r">${f(P.model.num(d.last.kwh), 0)} kWh</td>`
        + `<td class="r">${f(P.model.num(d.last.dd), 0)}</td><td class="r">${d.last.days === undefined ? "—" : E(d.last.days)}</td>`
        + `<td class="r"><b>${f(P.model.num(d.last.kwh_per_dd), 2)}</b></td></tr>` : "")
      + `</tbody></table></div>`;
    const lastDd = d.last && P.model.num(d.last.dd_all);
    if (lastDd && d.season !== null) {
      const pct = (d.season - lastDd) / lastDd * 100;
      html += `<div class="muted">${E(F(T.dd_vs, { a: f(d.season, 0), b: f(lastDd, 0), p: (pct > 0 ? "+" : "") + f(pct, 0) + " %" }))}</div>`;
    }
    return html + `<div class="muted">${E(T.dd_how)}</div>`;
  }

  function profileTab(m) {
    const T = m.T, E = P.model.esc, FORM = P.model.FORM, fm = m.form || {};
    const val = (k) => { const p = m.profile.find((x) => x.k === k); return p ? p.v : null; };
    const field = (k) => {
      const f = FORM[k], v = val(k), id = "pf-" + k;
      let ctl;
      if (f.num) {
        const shown = v === null || (Number(v) === 0 && f.num[0] === 0) ? "" : String(v);
        const ph = f.dflt === undefined ? T.not_set : P.model.fill(T.form.dflt, { v: fmt(m.lang)(f.dflt, 0) + " " + f.unit });
        ctl = `<input id="${id}" data-pf="${k}" type="number"${k === "floor_area_m2" ? ' aria-describedby="pf-area-guide"' : ""} inputmode="decimal" min="${f.num[0]}" max="${f.num[1]}" step="${f.num[2]}" value="${E(shown)}" placeholder="${E(ph)}">`;
      } else if (f.entity) {
        const ph = f.entity === "weather" ? T.form.none_weather : T.form.none_entity;
        ctl = `<input id="${id}" data-pf="${k}" type="text" value="${E(v || "")}" placeholder="${E(ph)}" autocomplete="off" spellcheck="false">`;
      } else {
        const cur = v || f.opts[0];
        ctl = `<select id="${id}" data-pf="${k}">` + f.opts.map((o) => `<option value="${o}"${o === cur ? " selected" : ""}>${E(T.choice[k][o])}</option>`).join("") + `</select>`;
      }
      const label = T.p[k] + (f.unit ? " (" + f.unit + ")" : "");
      return `<label class="pf" for="${id}"><span>${E(label)}</span>${ctl}</label>`;
    };
    let html = m.profileSet ? "" : note(T.profile_empty);
    /* #571: the groups of Configure → Home profile, each with its heading */
    html += P.model.GROUPS.map(([g, keys]) => `<fieldset class="pfg"${m.profileWritable ? "" : " disabled"}><legend>${E(T.form.grp[g])}</legend>`
      + `<div class="pfs">` + keys.map(field).join("") + `</div>`
      + (g === "house" ? `<div id="pf-area-guide" class="muted">${E(T.area_guide)}</div>`
        + `<details><summary>${E(T.tabs.heat_loss)} · W/K · W/m²</summary><p>${E(T.area_compare)}</p></details>` : "")
      + `</fieldset>`).join("");
    html += `<div class="pfa"><button type="button" class="btn" data-act="save-profile"${fm.busy || !m.profileWritable ? " disabled" : ""}>${E(fm.busy ? T.form.saving : T.form.save)}</button>`
      + (fm.msg ? `<span role="status" class="${fm.err ? "err" : "ok"}">${E(fm.msg)}</span>` : "") + `</div>`;
    return html + `<div class="muted">${E(T.form.hint)} ${E(T.profile_hint)}</div>`;
  }



  /* #495 PR 7: the floor as a thermal battery (design from the #495 thread) */
  function duration(T, min) {
    if (min === null || min === undefined) return "—";
    const F = P.model.fill;
    return min < 60 ? F(T.min, { n: Math.round(min) }) : F(T.hours, { h: Math.floor(min / 60), m: Math.round(min % 60) });
  }

  function scene(b, B, f) {
    const E = P.model.esc;
    const segs = 10, lvl = b.level === null ? 0 : Math.round(b.level / 100 * segs);
    const heat = b.mode === "charging" || b.mode === "full";
    const warmth = b.flow === "discharging" || b.mode === "off" || b.mode === "hot_water" ? 0.55 : heat ? 1 : 0.35;
    let s = `<svg class="scene" viewBox="0 0 420 240" role="img" aria-label="${E(B.title)}">`
      + `<defs><linearGradient id="dcmFloor" x1="0" x2="1"><stop offset="0" stop-color="#FF6D00" stop-opacity="${warmth}"/>`
      + `<stop offset="1" stop-color="#FFB74D" stop-opacity="${warmth * 0.6}"/></linearGradient></defs>`
      + `<rect x="0" y="0" width="420" height="240" rx="12" class="sky"/>`
      + `<text x="14" y="26" class="sk">${E(B.outside.toUpperCase())}</text><text x="14" y="48" class="sv">${b.outdoor === null ? "—" : f(b.outdoor, 1) + "°"}</text>`
      + `<path d="M58 92 L180 22 L302 92" class="roof"/>`
      + `<rect x="72" y="92" width="216" height="128" class="wall"/>`
      + `<rect x="80" y="100" width="200" height="108" rx="2" class="room"/>`
      + `<text x="180" y="146" text-anchor="middle" class="tin">${b.indoor === null ? "—" : f(b.indoor, 1) + "°"}</text>`
      + `<text x="180" y="166" text-anchor="middle" class="tl">${E(B.room)}</text>`;
    if (heat || b.flow === "discharging" || b.mode === "off" || b.mode === "hot_water") {
      for (const x of [104, 136, 224, 256]) {
        s += `<path d="M${x} 196 q-6 -8 0 -16 q6 -8 0 -16 q-6 -8 0 -16" class="wave" style="opacity:${warmth}"/>`;
      }
    }
    s += `<rect x="80" y="200" width="200" height="10" fill="url(#dcmFloor)"/>`;
    if (b.floor) for (let i = 0; i < 9; i++) s += `<circle cx="${92 + i * 22}" cy="205" r="1.6" class="pipe"/>`;
    /* heat leaving the house: chevrons, more when the loss is larger */
    const n = b.loss === null ? 0 : Math.min(3, Math.max(1, Math.round(b.loss / 2)));
    for (let i = 0; i < n; i++) s += `<path d="M${40 - i * 10} ${120 + i * 26} l8 8 l-8 8" class="out"/><path d="M${320 + i * 10} ${120 + i * 26} l-8 8 l8 8" class="out"/>`;
    /* the battery */
    s += `<rect x="352" y="62" width="44" height="150" rx="8" class="bat"/><rect x="364" y="54" width="20" height="8" rx="2" class="batcap"/>`;
    for (let i = 0; i < segs; i++) {
      const on = b.level !== null && i < lvl;
      s += `<rect x="359" y="${198 - i * 13.6}" width="30" height="10" rx="2" class="${on ? "seg on" : "seg"}"/>`;
    }
    s += `</svg>`;
    return s;
  }

  function battery(m) {
    const T = m.T, B = T.battery, b = m.battery, f = fmt(m.lang), F = P.model.fill, E = P.model.esc;
    const flowCol = { charging: COL.new, discharging: COL.line, steady: COL.good };
    const estimate = b.turnover === null && b.turnoverEstimate != null;
    const turn = estimate ? b.turnoverEstimate : b.turnover;
    const estimatedNote = estimate ? F(B.turnover_estimated, { t: f(turn, 1) }) : "";
    let html = `<div class="bh"><div><div class="tk">${E(B.kicker)}</div><div class="bt">${E(b.floor ? B.title : B.title_house)}</div></div>`
      + (b.flow ? `<span class="bp" style="color:color-mix(in srgb, ${flowCol[b.flow]} 45%, var(--primary-text-color, #202020));border-color:${flowCol[b.flow]}">${E(B.flow[b.flow])}</span>` : "") + `</div>`;
    html += scene(b, B, f);
    if (b.capacity !== null) {
      html += `<div class="muted bk">${b.stored === null ? "—" : f(b.stored, 1)} / ${f(b.capacity, 1)} kWh · `
        + `${E(F(b.screedAssumed ? B.screed_assumed : B.screed, { cm: f(b.screed, 1) }))}${b.settled ? "" : " · " + E(B.estimate)}</div>`;
    } else if (b.floor) html += note(B.no_cap);
    if (b.balance === null) {
      return html + note(B.not_ready + (m.published ? "" : " " + F(m.T.learning, { n: m.validDays, min: m.minDays }) + "."), COL.watch)
        + (estimate ? note(estimatedNote) : "");
    }
    const max = Math.max(1, Math.abs(b.balance), b.loss || 0, b.heat || 0);
    const w = Math.min(50, Math.abs(b.balance) / max * 50);
    const neg = b.balance < 0;
    html += `<div class="bal"><div class="row"><span class="tk">${E(B.balance)}</span>`
      + `<b style="color:color-mix(in srgb, ${neg ? COL.line : COL.new} 45%, var(--primary-text-color, #202020))">${b.balance > 0 ? "+" : ""}${f(b.balance, 1)} kW</b></div>`
      + `<div class="bar"><i style="left:${neg ? 50 - w : 50}%;width:${w}%;background:${neg ? COL.line : COL.new}"></i><b></b></div>`
      + `<div class="row muted"><span>${E(B.hp_in)} <b>${f(b.heat, 1)} kW</b></span><span>${E(B.loses)} <b>${f(b.loss, 1)} kW</b></span></div></div>`;
    html += `<div class="tiles t2">` + tile(B.keeps, b.keeps === null ? "—" : duration(B, b.keeps), "", "")
      + tile(B.turnover, turn === null ? "—" : "≈ " + f(turn, estimate ? 1 : 0) + " °C", "", estimate ? E(B.turnover_datasheet) : "") + `</div>`;
    let say;
    if (b.mode === "off") {
      say = b.keeps !== null && b.keeps > 0 ? F(b.keepsFrom === "house" ? B.say.off_house : B.say.off, { t: f(b.indoor, 0), d: duration(B, b.keeps) })
        : b.capacity !== null ? B.say.off_empty : F(B.say.off_none, { loss: f(b.loss, 1) });
    } else say = F((b.floor ? null : B.say_house[b.mode]) || B.say[b.mode] || (b.floor ? B.say : B.say_house).full, { b: f(Math.abs(b.balance), 1) });
    html += `<div class="say">${E(say)}</div>`;
    html += `<div class="muted">${E(estimate ? estimatedNote
      : b.turnover !== null ? F(B.turnover_how, { t: f(b.turnover, 0) }) : B.turnover_none)}`
      + (b.limit !== null ? ` ${E(F(B.limit_how, { t: f(b.limit, 0) }))}` : "") + `</div>`;
    if (b.cools !== null) html += `<div class="muted">${E(F(B.cools, { h: f(b.cools, 1), n: b.nights }))}</div>`;  /* #655 */
    html += `<div class="seg3" role="list">` + ["charging", "full", b.mode === "hot_water" ? "hot_water" : "off"].map((k) =>
      `<span role="listitem" class="${b.mode === k || (k === "charging" && b.mode === "discharging") ? "on" : ""}">${E(B.modes[k])}</span>`).join("") + `</div>`;
    return html;
  }

  const headIcon = (d) => `<svg aria-hidden="true" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${d}"/></svg>`;
  function headGear(m, esc) {
    const label = window.DcmSetup?.I18N?.[m.lang]?.sec.settings;
    return label && m.ok ? `<button class="head-gear" type="button" aria-label="${esc(label)}" title="${esc(label)}" data-card-settings aria-expanded="false">
      ${headIcon("M5 3v18m7-18v18m7-18v18M2 9h6m1 6h6m1-8h6")}</button>` : "";
  }

  function render(m, config) {
    const T = m.T, E = P.model.esc;
    const title = (config && config.title) || T.title;
    const head = `<div class="head" data-ds-header><div class="ic" aria-hidden="true">${headIcon("M3 11l9-8 9 8v9H3zm6 9v-6h6v6")}</div><div class="hm"><div class="ht">${E(title)}</div>`
      + `<div class="hs">${E(["Daikin Cycle ML", m.model].filter(Boolean).join(" · "))}</div></div>`
      + (m.published ? `<span class="badge" style="background:${COL.good}">${E(fmt(m.lang)(m.ua, 0))} W/K</span>` : "") + headGear(m, E) + `</div>`;
    if (!m.ok) return head + `<div class="body">${note(T.no_entity, COL.act)}</div>`;
    const tabs = `<div class="tabs" role="tablist">` + m.tabs.map((t) => `<button type="button" role="tab" id="building-tab-${t}" tabindex="${t === m.tab ? 0 : -1}" aria-controls="building-panel" data-tab="${t}" aria-selected="${t === m.tab}" class="tab${t === m.tab ? " on" : ""}">${E(T.tabs[t])}</button>`).join("") + `</div>`;
    const body = { live: P.live.render, overview, battery, heat_loss: heatLoss, degree_days: degreeDays, profile: profileTab }[m.tab](m);
    /* the guide behind every number (docs/BUILDING.md), one anchor per tab */
    const anchor = { live: "7-the-thermal-battery-heat-balance-and-turnover-point", overview: "1-what-you-get", battery: "7-the-thermal-battery-heat-balance-and-turnover-point",
      heat_loss: "4-how-the-heat-loss-ua-is-measured", degree_days: "8-degree-days", profile: "3-setup" }[m.tab];
    const doc = `<div class="doc"><a href="${DOC_URL}#${anchor}" target="_blank" rel="noopener">${E(T.doc)}</a></div>`;
    return head + `<div class="body">${tabs}<div class="panel" role="tabpanel" id="building-panel" aria-labelledby="building-tab-${m.tab}">${body}</div>${doc}</div>`;
  }

  P.render = { DOC_URL, CLS_COL, render, fmt, overview, battery, scene, duration, heatLoss, degreeDays, profileTab, svgChart };
  if (window.__dcmBuildingBoot) window.__dcmBuildingBoot();
})();
