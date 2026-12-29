/*
 * Daikin Cycle ML — Reports card: HTML of the controls, tabs, tiles,
 * tables and charts. Part of custom:daikin-reports-card. Pure functions on
 * the view model of dcm-reports-model.js: tested under Node.
 */
(function () {
  "use strict";

  const P = (window.DaikinReportsCardParts = window.DaikinReportsCardParts || {});
  const COL = { good: "#43A047", watch: "#FB8C00", act: "#E53935", incomplete: "#8E8E93", line: "#0097E0", bar: "#7FB8DA", alt: "#FB8C00" };

  function fmt(lang) {
    const cache = {};
    return (v, dec) => {
      if (v === null || v === undefined || !isFinite(v)) return "—";
      const k = String(dec);
      cache[k] = cache[k] || new Intl.NumberFormat(lang, { minimumFractionDigits: dec, maximumFractionDigits: dec });
      return cache[k].format(v);
    };
  }

  function unitOf(T, u) { return u === "kwh" ? T.kwh : u === "h" ? T.h : u === "min" ? T.min : u; }

  /* A raw change describes the period; only the backend verdict judges it. */
  function chip(row, f) {
    if (row.delta === null && row.pct === null) return "";
    const txt = row.pct !== null ? (row.pct > 0 ? "+" : "") + f(row.pct, 1) + " %" : (row.delta > 0 ? "+" : "") + f(row.delta, row.dec);
    return `<span class="chg n">${P.model.esc(txt)}</span>`;
  }

  function select(name, label, value, opts) {
    const E = P.model.esc;
    return `<label class="ctl"><span>${E(label)}</span><select data-ctl="${name}" aria-label="${E(label)}">`
      + opts.map(([v, l]) => `<option value="${E(v)}"${v === value ? " selected" : ""}>${E(l)}</option>`).join("")
      + `</select></label>`;
  }

  function controls(m) {
    const T = m.T, E = P.model.esc, u = m.ui;
    const periods = m.available.map((k) => [k, P.model.periodLabel(m.ptype || u.type, k, m.lang, T)]);
    if (m.key && !m.available.includes(m.key)) periods.unshift([m.key, m.label]);
    /* the oldest and newest day with a report bound the date pickers */
    const days = u.type === "day" ? m.available : [];
    const lim = (days.length ? ` min="${E(days[days.length - 1])}" max="${E(days[0])}"` : ` max="${E(P.model.isoDay(0, m.now, m.timeZone))}"`);
    let which;
    if (u.type === "range") {
      const [a, b] = P.model.rangeOf(u, m.now, m.timeZone);
      which = `<label class="ctl"><span>${E(T.lbl_from)}</span><input type="date" data-ctl="start" value="${E(a)}" max="${E(b)}" aria-label="${E(T.lbl_from)}"></label>`
        + `<label class="ctl"><span>${E(T.lbl_to)}</span><input type="date" data-ctl="end" value="${E(b)}" min="${E(a)}" max="${E(P.model.isoDay(0, m.now, m.timeZone))}" aria-label="${E(T.lbl_to)}"></label>`;
    } else {
      const pick = u.type === "day"
        ? `<input type="date" data-ctl="key" value="${E(m.key || "")}"${lim} aria-label="${E(T.lbl_period)}">`
        : `<select data-ctl="key" aria-label="${E(T.lbl_period)}">${periods.map(([v, l]) => `<option value="${E(v)}"${v === m.key ? " selected" : ""}>${E(l)}</option>`).join("")}</select>`;
      which = `<div class="ctl per"><span>${E(T.lbl_period)}</span><div class="stp">`
        + `<button type="button" class="nav" data-act="prev" aria-label="${E(T.prev)}"${m.prevKey ? "" : " disabled"}>‹</button>`
        + pick
        + `<button type="button" class="nav" data-act="next" aria-label="${E(T.next)}"${m.nextKey ? "" : " disabled"}>›</button></div></div>`;
    }
    return `<div class="ctls">`
      + select("type", T.lbl_type, u.type, m.types.map((t) => [t, T.types[t]]))
      + which
      + select("mode", T.lbl_mode, u.mode, m.modes.map((x) => [x, T.modes[x]]))
      + select("against", T.lbl_compare, u.against, m.againsts.map((x) => [x, T.against[x]]))
      + `</div>`;
  }

  function tabs(m) {
    const E = P.model.esc;
    return `<div class="tabs" role="tablist">` + m.tabs.map((t) => `<button type="button" role="tab" id="reports-tab-${t}" tabindex="${t === m.ui.tab ? 0 : -1}" aria-controls="reports-panel" data-tab="${t}" aria-selected="${t === m.ui.tab}" class="tab${t === m.ui.tab ? " on" : ""}">${E(m.T.tabs[t])}</button>`).join("") + `</div>`;
  }

  /* ---------- charts: dcm-reports-charts.js ---------- */

  const C = () => P.charts.COL;
  function shortLabel(m, key) {
    const t = m.ptype, k = String(key || "");
    if (t === "week") return "W" + Number(k.split("-W")[1] || 0);
    if (t === "month") {
      const [y, mo] = k.split("-").map(Number);
      try { return new Intl.DateTimeFormat(m.lang, { month: "short", timeZone: "UTC" }).format(new Date(Date.UTC(y, mo - 1, 15))); } catch (e) { return k; }
    }
    if (t === "day") return P.charts.dayLabel(k, "day", m.lang);
    return k;
  }
  function hist(m, key) { return m.history.map((x) => x[key]); }
  function histLabels(m) { return m.history.map((x) => shortLabel(m, x.key)); }
  function dayLabels(m) { return m.days.map((d) => P.charts.dayLabel(d.day, m.ptype, m.lang)); }
  function daySlots(m) { return m.days.map((d) => d.day); }
  function hourSlots(m) { return m.hours.map((h) => h.ts); }
  function hourLabels(m) {
    const labels = m.hours.map((h) => {
      if (!h.local_time) return String(h.hour).padStart(2, "0") + "h"; // Older report response.
      return h.local_time.endsWith(":00") ? h.local_time.slice(0, 2) + "h" : h.local_time;
    });
    const counts = new Map();
    for (const label of labels) counts.set(label, (counts.get(label) || 0) + 1);
    return labels.map((label, i) => counts.get(label) > 1 && m.hours[i].utc_offset
      ? `${label} (${m.hours[i].utc_offset})` : label);
  }
  const runMin = (d) => (d.runs ? (d.runtime_s || 0) / 60 / d.runs : null);

  /* last periods: electricity bars (shown period highlighted, average) + COP */
  function histChart(m, f, barKey, barName, dec) {
    if (m.history.length < 2) return "";
    const T = m.T;
    return `<h4>${P.model.esc(P.model.fill(T.history, { n: m.history.length }))}</h4>` + P.charts.chart({
      title: barName, labels: histLabels(m), f, hi: m.history.length - 1, avg: true, avgLabel: T.avg, decL: dec,
      bars: { values: hist(m, barKey), name: barName, dec },
      lines: [{ values: hist(m, "cop"), name: T.cop_chart, color: C().cop, right: true, dec: 2 }], unitR: "COP" });
  }

  /* ---------- panels ---------- */

  function spark(values) {
    const v = values.map((x) => (x === null || x === undefined || !isFinite(x) ? null : x)), ok = v.filter((x) => x !== null);
    if (ok.length < 3) return "";
    const lo = Math.min(...ok), hi = Math.max(...ok), sp = hi - lo || 1, n = v.length - 1;
    let d = "", pen = false;
    v.forEach((x, i) => {
      if (x === null) { pen = false; return; }
      d += (pen ? " L" : " M") + ((i / n) * 60).toFixed(1) + " " + (16 - ((x - lo) / sp) * 14).toFixed(1);
      pen = true;
    });
    d = d.trimStart();
    return `<svg viewBox="0 0 62 18" class="spk" aria-hidden="true"><path d="${d}"/></svg>`;
  }

  function tile(m, t, f) {
    const E = P.model.esc;
    return `<div class="tile"><div class="tk">${E(m.T.m[t.k])}</div><div class="tv">${E(f(t.value, t.dec))}`
      + (t.unit ? ` <small>${E(unitOf(m.T, t.unit))}</small>` : "") + `</div><div class="tb">${chip(t, f)}${spark(hist(m, t.k))}</div></div>`;
  }

  function verdictList(m, f) {
    const E = P.model.esc, T = m.T;
    if (!m.refFound) return `<div class="note">${E(P.model.fill(T.no_ref, { p: m.refLabel || "—" }))}</div>`;
    return `<div class="vds" id="verdicts">` + m.judged.map((j) => `<div class="vd ${j.v}"><span class="pill" style="background:${COL[j.v]}">${E(T.verdict[j.v])}</span>`
      + `<span>${E(T.v_text[j.k] || j.k)}</span><span class="vv">${j.pct !== null ? E((j.pct > 0 ? "+" : "") + f(j.pct, 1) + " %") : j.delta !== null ? E((j.delta > 0 ? "+" : "") + f(j.delta, 1)) : ""}</span></div>`).join("") + `</div>`;
  }

  function overview(m, f) {
    const T = m.T, E = P.model.esc;
    let h = `<div class="tiles">${m.tiles.map((t) => tile(m, t, f)).join("")}</div>`;
    if (m.refFound) h += `<div class="muted">${E(P.model.fill(T.vs, { p: m.refLabel }))}</div>`;
    return h + verdictList(m, f);
  }

  function energy(m, f) {
    const T = m.T, E = P.model.esc;
    let h = "";
    if (Number.isFinite(m.data.observed_el_kwh) && m.data.unpaired_duration_s > 0) {
      h += `<div class="note">${E(T.unpaired_energy)}: <b>${E(f(m.data.observed_el_kwh, 3))} ${E(T.kwh)}</b> (+${E(f(m.data.unpaired_el_kwh, 3))} ${E(T.kwh)}, ${E(f(m.data.unpaired_duration_s / 60, 1))} ${E(T.min)})</div>`;
    }
    const modes = Object.entries(m.byMode);
    if (modes.length) {
      h += `<h4>${E(T.by_mode)}</h4><div class="tw"><table><tr><th></th><th>${E(T.m.el_kwh)}</th><th>${E(T.m.th_kwh)}</th><th>${E(T.m.cop)}</th><th>${E(T.m.runtime_h)}</th></tr>`
        + modes.map(([k, v]) => `<tr><td>${E(T.modes[k] || k)}</td><td>${E(f(v.el_kwh, 1))}</td><td>${E(f(v.th_kwh, 1))}</td><td>${E(f(v.cop, 2))}</td><td>${E(f(v.runtime_h, 1))}</td></tr>`).join("")
        + `</table></div>`;
    }
    if (m.ptype === "day") {
      h += `<h4>${E(T.per_hour)}</h4>` + (m.hours.length ? P.charts.chart({
        title: T.run_chart, labels: hourLabels(m), hourlyTs: hourSlots(m), f, decL: 0, unitL: T.min,
        bars: { values: m.hours.map((x) => x.run_min), name: T.run_chart, color: C().bar, dec: 0, unit: T.min },
        lines: [{ values: m.hours.map((x) => x.cop_mean), name: T.cop_chart, color: C().cop, right: true, dec: 2 }], unitR: "COP" })
        : `<div class="muted">${E(T.no_hours)}</div>`);
    } else if (m.days.length) {
      h += `<h4>${E(T.per_day)}</h4>` + P.charts.chart({
        title: T.energy_chart, labels: dayLabels(m), civilDates: daySlots(m), f, avg: true, avgLabel: T.avg, decL: 0, unitL: T.kwh,
        bars: { values: m.days.map((d) => d.el_kwh), name: T.energy_chart, dec: 1, unit: T.kwh },
        lines: [{ values: m.days.map((d) => d.cop), name: T.cop_chart, color: C().cop, right: true, dec: 2 }], unitR: "COP" });
    }
    h += histChart(m, f, "el_kwh", T.energy_chart, 0);
    const cop = m.trend.cop;
    if (cop) h += `<div class="muted">${E(T.trend)} ${E(T.m.cop)}: ${E(T["t_" + cop.direction])}</div>`;
    if (m.checks.length) {
      h += `<h4>${E(T.checks)}</h4><ul class="chk">${m.checks.map(([k, n]) => `<li>${E(T.ch[k] || k)}: ${E(P.model.fill(T.days, { n }))}</li>`).join("")}</ul>`;
    }
    return h;
  }

  function temps(m, f) {
    const T = m.T, E = P.model.esc, t = m.temps;
    const kv = (k, v, u) => `<div class="kv"><span>${E(T.m[k])}</span><b>${E(f(v, 1))}${u ? " " + E(u) : ""}</b></div>`;
    let h = `<div class="kvs">${kv("outdoor_mean", t.mean, "°C")}${kv("outdoor_min", t.min, "°C")}${kv("outdoor_max", t.max, "°C")}`
      + `${kv("lwt_mean", t.lwt, "°C")}${kv("return_mean", t.ret, "°C")}${kv("dt_mean", t.dt, "K")}${kv("flow_mean", t.flow, "l/min")}${kv("dd", t.dd, "")}</div>`;
    if (m.scheme) h += `<div class="muted">${E(P.model.fill(T.scheme, { s: m.scheme }))}</div>`;
    const temp = (labels, rows, out, lo, hi, lwt, ret, slots = {}) => P.charts.chart({
      title: T.temp_chart, labels, f, ...slots, decL: 0, unitL: "°C",
      band: { lo: rows.map(lo), hi: rows.map(hi), name: T.band },
      lines: [{ values: rows.map(out), name: T.m.outdoor_mean, color: C().out, dec: 1 },
        { values: rows.map(lwt), name: T.m.lwt_mean, color: C().lwt, dec: 1 },
        ...(ret ? [{ values: rows.map(ret), name: T.m.return_mean, color: C().ret, dec: 1, dash: true }] : [])] });
    if (m.ptype === "day") {
      h += `<h4>${E(T.per_hour)}</h4>` + (m.hours.length
        ? temp(hourLabels(m), m.hours, (x) => x.outdoor_mean, (x) => x.outdoor_min, (x) => x.outdoor_max, (x) => x.lwt_mean, null, { hourlyTs: hourSlots(m) })
        : `<div class="muted">${E(T.no_hours)}</div>`);
    } else if (m.days.length) {
      h += `<h4>${E(T.per_day)}</h4>` + temp(dayLabels(m), m.days, (d) => (d.outdoor_mean !== undefined && d.outdoor_mean !== null ? d.outdoor_mean : d.outdoor_run_mean),
        (d) => d.outdoor_min, (d) => d.outdoor_max, (d) => d.lwt_mean, (d) => d.return_mean, { civilDates: daySlots(m) });
    } else if (m.history.length) {
      h += temp(histLabels(m), m.history, (x) => x.outdoor_mean, () => null, () => null, (x) => x.lwt_mean, null);
    }
    return h;
  }

  function cycling(m, f) {
    const T = m.T, E = P.model.esc, d = m.data;
    const kv = (k, v, dec, u) => `<div class="kv"><span>${E(T.m[k])}</span><b>${E(f(v, dec))}${u ? " " + E(u) : ""}</b></div>`;
    const der = (m.resp && m.resp.derived) || {};
    let h = `<div class="kvs">${kv("cycles", d.cycles, 0)}${kv("runs", d.runs, 0)}${kv("run_mean_min", d.run_mean_min, 0, T.min)}`
      + `${kv("starts_per_h", der.starts_per_h, 2)}${kv("runtime_h", d.runtime_h, 1, T.h)}${kv("quality_mean", d.quality_mean, 0)}${kv("rps_mean", d.rps_mean, 0, "rps")}</div>`;
    if (m.ptype === "day") {
      if (m.hours.length) {
        h += `<h4>${E(T.per_hour)}</h4>` + P.charts.chart({ title: T.run_chart, labels: hourLabels(m), hourlyTs: hourSlots(m), f, decL: 0, unitL: T.min,
          bars: { values: m.hours.map((x) => x.run_min), name: T.run_chart, color: C().run, dec: 0, unit: T.min } });
      }
    } else if (m.days.length) {
      h += `<h4>${E(T.per_day)}</h4>` + P.charts.chart({ title: T.cycles_chart, labels: dayLabels(m), civilDates: daySlots(m), f, avg: true, avgLabel: T.avg, decL: 0,
        bars: { values: m.days.map((x) => x.cycles), name: T.cycles_chart, dec: 0 },
        lines: [{ values: m.days.map(runMin), name: T.mean_run, color: C().run, right: true, dec: 0 }], unitR: T.min });
    }
    if (m.history.length > 1) {
      h += `<h4>${E(P.model.fill(T.history, { n: m.history.length }))}</h4>` + P.charts.chart({ title: T.cycles_chart, labels: histLabels(m), f,
        hi: m.history.length - 1, decL: 0, bars: { values: hist(m, "cycles"), name: T.cycles_chart, dec: 0 },
        lines: [{ values: hist(m, "quality_mean"), name: T.m.quality_mean, color: C().cop, right: true, dec: 0 }] });
    }
    const tr = m.trend.starts_per_h;
    if (tr) h += `<div class="muted">${E(T.trend)} ${E(T.m.starts_per_h)}: ${E(T["t_" + tr.direction])}</div>`;
    return h;
  }

  function alertLabel(T, key) {
    if (Object.hasOwn(T.alert_types, key)) return T.alert_types[key];
    const label = key.replace(/[_-]+/g, " ").trim();
    return label ? label[0].toLocaleUpperCase() + label.slice(1) : T.alert_unknown;
  }

  function events(m, f) {
    const T = m.T, E = P.model.esc, d = m.data, der = (m.resp && m.resp.derived) || {};
    const kv = (k, v, dec, u) => `<div class="kv"><span>${E(T.m[k])}</span><b>${E(f(v, dec))}${u ? " " + E(u) : ""}</b></div>`;
    let h = `<div class="kvs">${kv("buh_min", d.buh_min, 0, T.min)}`
      /* BUH in defrosts protects the water: shown apart, the share leaves it out */
      + `${d.buh_defrost_min ? kv("buh_defrost_min", d.buh_defrost_min, 0, T.min) : ""}${kv("buh_share_pct", der.buh_share_pct, 1, "%")}`
      + `${kv("defrost_count", d.defrost_count, 0)}${kv("defrost_min", d.defrost_min, 0, T.min)}${kv("ml_anomalies", d.ml_anomalies, 0)}${kv("alerts_total", der.alerts_total, 0)}</div>`;
    const rows = m.ptype === "day" ? [] : m.days, labels = m.ptype === "day" ? [] : dayLabels(m);
    const src = rows.length > 1 ? { rows, labels, h: T.per_day, civilDates: daySlots(m) } : m.history.length > 1 ? { rows: m.history, labels: histLabels(m), h: P.model.fill(T.history, { n: m.history.length }) } : null;
    if (src) {
      h += `<h4>${E(src.h)}</h4>` + P.charts.chart({ title: T.defrost_chart, labels: src.labels, civilDates: src.civilDates, f, decL: 0,
        bars: { values: src.rows.map((x) => x.defrost_count), name: T.defrost_chart, color: C().defrost, dec: 0 },
        lines: [{ values: src.rows.map((x) => x.buh_min), name: T.buh_chart, color: C().buh, right: true, dec: 0 }], unitR: T.min });
    }
    h += `<h4>${E(T.alerts_by_type)}</h4>`;
    h += m.alerts.length
      ? `<div class="tw"><table class="alert-types" aria-label="${E(T.alerts_by_type)}">${m.alerts.map(([k, n]) => `<tr><th scope="row">${E(alertLabel(T, k))}</th><td class="r">${E(n)}</td></tr>`).join("")}</table></div>`
      : `<div class="muted">${E(T.no_alerts)}</div>`;
    return h;
  }

  function compare(m, f) {
    const T = m.T, E = P.model.esc;
    const header = (text) => `<th scope="col">${E(text)}</th>`;
    const h = `<div class="tw cmp-scroll" tabindex="0" role="region" aria-label="${E(T.tabs.compare)}"><table class="cmp"><thead><tr>`
      + header(T.metric) + header(m.label || T.this_p) + header(m.refFound ? m.refLabel || T.ref_p : T.ref_p) + header(T.change)
      + `</tr></thead><tbody>`
      + m.rows.map((r) => {
        const unit = r.unit ? ` <small>${E(unitOf(T, r.unit))}</small>` : "";
        return `<tr><th scope="row">${E(T.m[r.k] || r.k)}${unit}</th><td class="r">${E(f(r.value, r.dec))}</td><td class="r">${E(f(r.ref, r.dec))}</td><td class="r">${chip(r, f)}</td></tr>`;
      }).join("") + `</tbody></table></div>`;
    return h + histChart(m, f, "el_per_dd", T.m.el_per_dd, 2);
  }

  /* why the header says Good / Watch / Act: the checks behind it (#542) */
  function why(m, f) {
    const T = m.T, E = P.model.esc;
    if (!m.overall) return "";
    if (m.overall === "incomplete") return `<button type="button" class="why incomplete" data-tab="overview">${E(m.comparisonNote)}</button>`;
    const off = m.judged.filter((j) => j.v === "watch" || j.v === "act")
      .sort((a, b) => (a.v === "act" ? 0 : 1) - (b.v === "act" ? 0 : 1));
    const list = off.map((j) => (T.v_text[j.k] || j.k) + " " + (j.pct !== null ? (j.pct > 0 ? "+" : "") + f(j.pct, 1) + " %" : j.delta !== null ? (j.delta > 0 ? "+" : "") + f(j.delta, 1) : "")).join("; ");
    const txt = P.model.fill(T.why[m.overall] || "", { p: m.refLabel, list: list.trim(), n: m.judged.length });
    return `<button type="button" class="why ${m.overall}" data-tab="overview"><span class="pill" style="background:${COL[m.overall]}">${E(T.verdict[m.overall])}</span>`
      + `<span>${E(txt)}</span><span class="dt">${E(T.details)}</span></button>`;
  }

  /* #547: the house against the heat-loss fit, the heat pump against the
     expected electricity, and how good the day-ahead forecast was */
  function forecast(m, f) {
    const T = m.T, E = P.model.esc, e = m.expect;
    const wx = m.wx ? `<div class="note">${E(m.wx.k === "none" ? T.wx_none : P.model.fill(T.wx_err, { e: m.wx.e }))}</div>` : "";
    if (!e) return `<div class="note">${E(T.fc_none)}</div>` + wx;
    const kv = (label, v, dec, u, extra) => `<div class="kv"><span>${E(label)}</span><b>${E(f(v, dec))}${u ? " " + E(u) : ""}</b>`
      + (extra ? `<small class="muted">${E(extra)}</small>` : "") + `</div>`;
    const pct = (v) => (v === null || v === undefined ? "" : (v >= 0.05 ? "+" : "") + f(Math.abs(v) < 0.05 ? 0 : v, 1) + " %");
    const days = (n) => (n ? P.model.fill(T.days, { n }) : "");
    let h = `<div class="kvs">`
      + kv(T.m.ua_w_k, e.ua_w_k, 0, "W/K", days(e.ua_days))
      + kv(T.fc_heat_need, e.heat_need_kwh, 0, T.kwh, "")
      + kv(T.fc_heat, e.heat_kwh, 0, T.kwh, pct(e.heat_delta_pct))
      + kv(T.fc_el_expected, e.el_expected_kwh, 1, T.kwh, days(e.el_days))
      + kv(T.fc_el, e.el_kwh, 1, T.kwh, pct(e.el_delta_pct))
      + kv(T.fc_forecast, e.forecast_el_kwh, 1, T.kwh, days(e.forecast_days))
      + kv(T.m.forecast_wape_pct, e.forecast_wape_pct, 1, "%", "")
      + kv(T.fc_hit, e.forecast_hit_pct, 0, "%", "") + `</div>`;
    if (e.el_delta_pct !== null && e.el_delta_pct !== undefined) {
      const k = Math.abs(e.el_delta_pct) <= 5 ? "fc_on" : e.el_delta_pct > 0 ? "fc_above" : "fc_below";
      h += `<div class="muted">${E(P.model.fill(T[k], { p: f(Math.abs(e.el_delta_pct), 1) }))}</div>`;
    }
    const rows = m.days.map((d) => d.expect || {});
    const reasons = {};
    rows.forEach((x) => { if (x.reason) reasons[x.reason] = (reasons[x.reason] || 0) + 1; });
    if (m.ptype !== "day" && rows.some((x) => x.el_expected_kwh !== null && x.el_expected_kwh !== undefined)) {
      h += `<h4>${E(T.per_day)}</h4>` + P.charts.chart({
        title: T.fc_chart, labels: dayLabels(m), civilDates: daySlots(m), f, decL: 0, unitL: T.kwh,
        bars: { values: rows.map((x) => (x.el_kwh === undefined ? null : x.el_kwh)), name: T.fc_el, dec: 1, unit: T.kwh },
        lines: [{ values: rows.map((x) => (x.el_expected_kwh === undefined ? null : x.el_expected_kwh)), name: T.fc_el_expected, color: C().cop, dec: 1 },
          { values: rows.map((x) => (x.forecast_el_kwh === undefined ? null : x.forecast_el_kwh)), name: T.fc_forecast, color: C().out, dec: 1, dash: true }] });
      if (rows.filter((x) => x.ua_day_w_k !== null && x.ua_day_w_k !== undefined).length > 1) {
        h += P.charts.chart({ title: T.fc_ua_chart, labels: dayLabels(m), civilDates: daySlots(m), f, decL: 0, unitL: "W/K",
          lines: [{ values: rows.map((x) => (x.ua_day_w_k === undefined ? null : x.ua_day_w_k)), name: T.m.ua_w_k, color: C().lwt, dec: 0 }] });
      }
    }
    if (m.ptype === "day" && rows[0]) {
      const src = rows[0].forecast_source;
      if (src) h += `<div class="muted">${E(T.fc_source[src] || src)}</div>`;
    }
    const why = Object.entries(reasons);
    if (why.length) h += `<h4>${E(T.fc_not_judged)}</h4><ul class="chk">${why.map(([k, n]) => `<li>${E(T.fc_reason[k] || k)}: ${E(P.model.fill(T.days, { n }))}</li>`).join("")}</ul>`;
    return h + wx;
  }

  /* #639: savings against the frozen baseline of the user's own history;
     the kWh is always shown, with how certain it is (#1885) */
  function savings(m, f) {
    const T = m.T, S = T.sv, E = P.model.esc, fill = P.model.fill, sv = m.sv, p = sv.period, b = sv.base;
    const day = (k) => (k ? P.charts.dayLabel(k, "day", m.lang) : "");
    let h = "";
    if (b) h += `<div class="muted">${E(fill(S.base, { src: S.src[b.source] || b.source, first: day(b.first_day), last: day(b.last_day), n: b.days, freeze: day(b.freeze_day) }))}</div>`;
    if (!p) return h + (b ? "" : `<div class="note" data-sv="none">${E(S.none)}</div>`) + heatSource(m, f) + `<div class="muted">${E(S.note)}</div>`;
    const kwh = (v) => f(Math.abs(v), 1), pct = (v) => f(Math.abs(v), 1);
    let head;
    if (!p.days || !Number.isFinite(p.saved_kwh)) head = S.collecting;
    else head = fill(p.saved_kwh >= 0 ? S.less : S.more, { kwh: kwh(p.saved_kwh), pct: pct(p.saved_pct || 0), conf: S.conf[p.confidence] });
    h += `<div class="note" data-sv="${E(p.shown ? "shown" : p.status)}">${E(head)}</div>`;
    const fn = p.functions;   /* #1887: the same three lines as the Planner */
    if (p.days && Number.isFinite(p.saved_kwh) && fn && Number.isFinite(fn.kwh)) {
      const one = (v, n = 10) => Math.round(v * n) / n, mine = one(fn.kwh), whole = one(p.saved_kwh);
      // Match Planner: a fully priced function ledger wins over a period
      // average. Only legacy payloads without cost_delta use that fallback.
      const functionCost = Object.hasOwn(fn, "cost_delta") ? fn.cost_delta : fn.kwh * fn.price_paid;
      const priced = Number.isFinite(fn.price_paid) && fn.currency === m.currency && Number.isFinite(functionCost);
      const cost = priced ? [one(functionCost, 100), one(whole * fn.price_paid, 100)] : null;
      const cash = (v) => new Intl.NumberFormat(m.lang, { style: "currency", currency: m.currency }).format(v);
      const row = (name, k, c) => `<tr><td>${E(name)}</td><td style="text-align:end;font-weight:600">${E((cost ? cash(c) + " · " : "") + f(k, 1) + " " + T.kwh)}</td></tr>`;
      h += `<table data-sv="split">${row(S.split.dcm, mine, cost && cost[0])}${row(S.split.rest, one(whole - mine), cost && one(cost[1] - cost[0], 100))}${row(S.split.all, whole, cost && cost[1])}</table><div class="muted">${E(S.split.note)}</div>`;
    } else if (p.days && Number.isFinite(p.saved_kwh) && S.split.unavailable?.[p.functions_reason]) {
      h += `<div class="muted" data-sv="split-unavailable">${E(S.split.unavailable[p.functions_reason])}</div>`;
    }
    const kv = (label, v, dec, u) => (v === null || v === undefined ? "" : `<div class="kv"><span>${E(label)}</span><b>${E(f(v, dec))}${u ? " " + E(u) : ""}</b></div>`);
    h += `<div class="kvs">` + kv(S.expected, p.el_expected_kwh, 1, T.kwh) + kv(S.used, p.el_kwh, 1, T.kwh)
      + kv(S.saved, p.saved_kwh, 1, T.kwh) + kv(S.cop, p.cop, 2, "") + kv(S.cop_base, p.cop_base, 2, "")
      + kv(S.starts, p.starts_avoided, 0, "") + kv(S.buh, p.buh_avoided_min, 0, T.min) + kv(S.room, p.less_heat_kwh, 1, T.kwh) + `</div>`;
    const cd = p.control_days || {};
    if (p.days) h += `<div class="muted">${E(fill(S.control, { b: cd.blueprint || 0, mx: cd.mixed || 0, mn: cd.manual || 0 }))}</div>`;
    /* per day: the saving and its running total */
    const judged = m.days.map((x, i) => ({ day: x.day, s: sv.days[i] })).filter((x) => x.s && x.s.reason === null && x.s.saved_kwh !== undefined);
    if (m.ptype !== "day" && judged.length > 1) {
      let run = null;   /* the running total: empty before the first judged day, flat over skipped days */
      const per = sv.days.map((s) => (s && s.reason === null ? s.saved_kwh : null));
      const cum = per.map((v) => (v === null ? run : (run = Math.round(((run || 0) + v) * 10) / 10)));
      h += `<h4>${E(T.per_day)}</h4>` + P.charts.chart({ title: S.chart, labels: dayLabels(m), civilDates: daySlots(m), f, decL: 1, unitL: T.kwh,
        bars: { values: per, name: S.day_saved, dec: 1, unit: T.kwh },
        lines: [{ values: cum, name: S.cum, color: C().cop, dec: 1 }] });
      const by = judged.filter((x) => x.s.saved_pct !== null && x.s.saved_pct !== undefined).sort((x, y) => y.s.saved_pct - x.s.saved_pct);
      if (by.length > 1) {
        const line = (lbl, x) => `<div class="kv"><span>${E(lbl)}</span><b>${E(day(x.day))}</b><small class="muted">${E((x.s.saved_pct >= 0 ? "−" : "+") + pct(x.s.saved_pct) + " % " + T.kwh)}</small></div>`;
        h += `<div class="kvs">${line(S.best, by[0])}${line(S.worst, by[by.length - 1])}</div>`;
      }
    }
    const reasons = {};
    sv.days.forEach((s) => { if (s && s.reason) reasons[s.reason] = (reasons[s.reason] || 0) + 1; });
    const why = Object.entries(reasons);
    if (why.length) h += `<h4>${E(S.skipped)}</h4><ul class="chk">${why.map(([k, n]) => `<li>${E(S.reason[k] || k)}: ${E(fill(T.days, { n }))}</li>`).join("")}</ul>`;
    const g = m.so && m.so.period;           /* #641: the green part of the same days */
    if (g && g.green_pct !== null && g.green_pct !== undefined) h += `<div class="muted" data-sv="green">${E(fill(T.so.sv_green, { p: f(g.green_pct, 0), kwh: f(g.green_kwh, 1) }))}</div>`;
    const si = sv.since;
    if (si && si.days && Number.isFinite(si.saved_kwh)) h += `<div class="muted">${E(fill(S.since, { kwh: (si.saved_kwh >= 0 ? "−" : "+") + kwh(si.saved_kwh), pct: pct(si.saved_pct || 0), n: si.days }))}</div>`;
    return h + heatSource(m, f) + `<div class="muted">${E(S.note)}</div>`;
  }

  /* #644 PR 2 (hybrids): which source made the heat, at what it cost;
     the sensor's week / month / year (month for a day period) */
  function heatSource(m, f) {
    const hs = m.hs;
    if (!hs) return "";
    const T = m.T, S = T.hs, E = P.model.esc, fill = P.model.fill, p = hs.period, n = hs.now;
    const money = (v, d) => (m.currency ? new Intl.NumberFormat(m.lang, { style: "currency", currency: m.currency,
      minimumFractionDigits: d, maximumFractionDigits: d }).format(v) : f(v, d));
    let h = `<h4>${E(S.title)}</h4>`;
    if (hs.reason) return h + `<div class="note" data-hs="none">${E(S.why[hs.reason] || S.why.no_gas_price)}</div>`;
    if (n && n.cheaper) h += `<div class="note" data-hs="now">${E(fill(S.now, { hp: money(n.hp, 3), boiler: money(n.boiler, 3),
      src: S.src[n.cheaper], cop: f(n.cop, 1), be: f(n.break_even_cop, 1) }))}</div>`;
    const a = n && n.advice;                 /* #644 PR 3: the best switch-over temperature */
    if (a && a.reason === null) {
      const A = S.adv, v = { el: money(a.el, 3), gas: money(a.gas, 3), t: f(a.t_switch, 1), be: f(a.break_even_cop, 1), s: f(a.setting, 1) };
      let t = a.always ? fill(A[a.always], v) : fill(A.above, v);
      if (a.action) t += " " + fill(A[a.action], v);
      if (Array.isArray(a.support_c)) t += ` (${f(a.support_c[0], 1)}–${f(a.support_c[1], 1)} °C)`;
      h += `<div class="note${a.action === "lower" || a.action === "raise" ? " warn" : ""}" data-hs="advice">${E(t)}</div>`;
    }
    if (hs.currencyUnverified) h += `<div class="note" data-hs="currency">${E(S.currency_unverified)}</div>`;
    if (hs.currencyExcluded > 0) h += `<div class="muted" data-hs="currency-days">${E(fill(S.currency_excluded, {n: hs.currencyExcluded}))}</div>`;
    if (!p || !p.days) return h + `<div class="muted" data-hs="wait">${E(S.wait)}</div>`;
    const kv = (label, a, b) => `<div class="kv"><span>${E(label)}</span><b>${E(a)}</b><small class="muted">${E(b)}</small></div>`;
    h += `<div class="note${p.lost > 0.5 ? " warn" : ""}" data-hs="period">${E(fill(S.head, { per: S.per[hs.ptype],
      p: p.right_share === null ? "—" : f(p.right_share * 100, 0), lost: money(p.lost, 2) }))}</div>`;
    const cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);
    h += `<div class="kvs">` + ["heat_pump", "boiler"].map((k) => kv(cap(S.src[k]), f(p[k].heat_kwh, 0) + " " + T.kwh,
      money(p[k].cost, 2) + (p[k].lost > 0 ? " · " + fill(S.lost, { v: money(p[k].lost, 2) }) : ""))).join("") + `</div>`;
    return h + (hs.eta === "assumed" ? `<div class="muted" data-hs="eta">${E(S.eta)}</div>` : "");
  }

  /* #641: the heat pump's green share in the period, per day and the best
     days; today's solar plan and, without a Solar boost blueprint, the
     solar a boost could have used yesterday */
  function solar(m, f) {
    const T = m.T, S = T.so, E = P.model.esc, fill = P.model.fill, so = m.so, p = so.period;
    const day = (k) => (k ? P.charts.dayLabel(k, "day", m.lang) : "");
    const kv = (label, v, txt) => (v === null || v === undefined ? "" : `<div class="kv"><span>${E(label)}</span><b>${E(txt)}</b></div>`);
    const kwh = (v) => f(v, 1) + " " + T.kwh;
    let h = "";
    if (!p && (!so.sensor || so.reason)) h += `<div class="note" data-so="none">${E(S.why[so.reason] || S.why.no_solar)}</div>`;
    const known = p && (p.coverage_complete !== false || Number.isFinite(p.hp_kwh));
    if (p && p.coverage_complete === false) h += `<div class="note" data-so="incomplete">${E(known && p.missing_days > 0
      ? fill(S.partial_days, { n: p.days, d: p.days + p.missing_days }) : S.why.incomplete)}</div>`;
    if (known) {
      h += `<div class="note" data-so="${p.green_pct === null ? "low" : "share"}">${E(p.green_pct === null ? S.low
        : fill(S.head, { p: f(p.green_pct, 0), kwh: f(p.green_kwh, 1), hp: f(p.hp_kwh, 1) }))}</div>`;
      const money = (v) => (m.currency ? new Intl.NumberFormat(m.lang, { style: "currency", currency: m.currency }).format(v) : f(v, 2));
      const valueConfirmed = Number.isFinite(p.value) && p.currency_status === "confirmed"
        && /^[A-Z]{3}$/.test(p.currency || "") && p.currency === m.currency;
      h += `<div class="kvs">` + kv(S.direct, p.direct_kwh, kwh(p.direct_kwh)) + kv(S.battery, p.battery_kwh, kwh(p.battery_kwh))
        + kv(S.grid_hp, p.hp_kwh, kwh(Math.max(0, p.hp_kwh - (p.green_kwh || 0)))) + kv(S.solar, p.solar_kwh, kwh(p.solar_kwh))
        + kv(S.export, p.export_kwh, kwh(p.export_kwh)) + kv(S.import, p.import_kwh, kwh(p.import_kwh))
        + kv(S.value, p.value, valueConfirmed ? money(p.value) : S.value_unverified) + `</div>`;
      if (valueConfirmed && p.days_unpriced_currency > 0) h += `<div class="muted" data-so="currency-days">${E(fill(T.hs.currency_excluded, {n: p.days_unpriced_currency}))}</div>`;
      const days = m.days.map((x, i) => ({ day: x.day, b: so.days[i]?.coverage_complete === false ? null : so.days[i] }));
      if (m.ptype !== "day" && days.filter((x) => x.b).length > 1) {
        const val = (k) => days.map((x) => (x.b && x.b[k] !== undefined ? x.b[k] : null));
        h += `<h4>${E(T.per_day)}</h4>` + P.charts.chart({ title: S.chart, labels: dayLabels(m), civilDates: daySlots(m), f, decL: 1, unitL: T.kwh,
          bars: { values: val("green_kwh"), name: S.day_green, color: "#F9A825", dec: 1, unit: T.kwh },
          lines: [{ values: val("hp_kwh"), name: S.day_hp, color: C().hi, dec: 1 }] });
        const best = days.filter((x) => x.b && x.b.green_kwh > 0).sort((a, b) => b.b.green_kwh - a.b.green_kwh).slice(0, 3);
        if (best.length) h += `<h4>${E(S.best)}</h4><div class="kvs">` + best.map((x) => kv(day(x.day), 1,
          fill(S.best_row, { kwh: f(x.b.green_kwh, 1), p: x.b.green_pct === null || x.b.green_pct === undefined ? "—" : f(x.b.green_pct, 0) }))).join("") + `</div>`;
      }
    }
    if (so.missed) h += `<div class="note warn" data-so="missed">${E(fill(S.missed, { day: day(so.missed.day), exp: f(so.missed.export_kwh, 1),
      grid: f(so.missed.grid_kwh, 1), kwh: f(so.missed.could_kwh, 1), cap: so.missed.capped ? S.missed_cap : "" }))}</div>`;
    const pl = so.plan;
    if (pl) {
      h += `<h4>${E(S.today)}</h4>`;
      if (Number.isFinite(so.forecast)) h += `<div class="kvs">` + kv(so.forecastHours < so.dayHours ? S.partialForecast : S.forecast, so.forecast, kwh(so.forecast)) + `</div>`;
      const time = { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: m.timeZone };
      const clock = new Intl.DateTimeFormat(m.lang, time);
      const withOffset = new Intl.DateTimeFormat(m.lang, { ...time, timeZoneName: "shortOffset" });
      const hhmm = (ts, offset = false) => (offset ? withOffset : clock).format(ts * 1000);
      const offsetOf = (ts) => withOffset.formatToParts(ts * 1000).find((p) => p.type === "timeZoneName")?.value;
      const validBoost = pl.ok && Number.isFinite(pl.start) && Number.isFinite(pl.end);
      const spansOffset = validBoost && offsetOf(pl.start) !== offsetOf(pl.end);
      h += `<div class="note" data-so="plan">${E(validBoost ? fill(S.boost, { from: hhmm(pl.start, spansOffset), to: hhmm(pl.end, spansOffset),
        kwh: f(pl.boost_kwh, 1), k: f(pl.extra_k, 1) }) : S.reason[pl.reason] || S.unavailable)}</div>`;
      /* Use the plan's own HA day, excluding rows after local midnight. */
      const slots = (Array.isArray(pl.rows) ? pl.rows : []).filter((r) => Number.isFinite(r?.ts));
      const dayClock = new Intl.DateTimeFormat("en", { timeZone: m.timeZone, year: "numeric", month: "numeric", day: "numeric" });
      const planDay = slots.length ? dayClock.format(slots[0].ts * 1000) : null;
      const rows = slots.filter((r) => dayClock.format(r.ts * 1000) === planDay);
      if (rows.length > 1) {
        const col = (fn) => rows.map((r) => {
          const value = fn(r);
          return Number.isFinite(value) ? Math.round(value * 100) / 100 : null;
        });
        const labels = rows.map((r) => hhmm(r.ts));
        const repeated = new Set(labels.filter((label, i) => labels.indexOf(label) !== i));
        h += P.charts.chart({ title: S.plan_chart, hourlyTs: rows.map((r) => r.ts),
          labels: rows.map((r, i) => repeated.has(labels[i]) ? hhmm(r.ts, true) : labels[i]), f, decL: 1, unitL: T.kwh,
          bars: { values: col((r) => r.pv), name: S.pv, color: "#F9A825", dec: 1, unit: T.kwh },
          lines: [{ values: col((r) => Number.isFinite(r.base) && Number.isFinite(r.hp) ? r.base + r.hp : null), name: S.used, color: C().hi, dec: 1 },
            { values: col((r) => r.spare), name: S.spare, color: C().cop, dec: 1, dash: true }] });
      }
      const ln = so.learning || {};
      h += `<div class="muted">${E(ln.skill === null || ln.skill === undefined ? S.learn_none
        : fill(ln.skill > 0 ? S.learn : S.learn_raw, { n: ln.slots || 0, s: f(Math.abs(ln.skill) * 100, 0) }))}</div>`;
    }
    if (so.mode && S.mode[so.mode]) h += `<div class="muted">${E(S.mode[so.mode])}</div>`;
    return h + `<div class="muted">${E(S.note)}</div>`;
  }

  const PANELS = { overview, energy, temps, cycling, events, forecast, savings, solar, compare };

  const headIcon = (d) => `<svg aria-hidden="true" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${d}"/></svg>`;
  function headGear(m, esc) {
    const label = window.DcmSetup?.I18N?.[m.lang]?.sec.settings;
    return label && m.ok ? `<button class="head-gear" type="button" aria-label="${esc(label)}" title="${esc(label)}" data-card-settings aria-expanded="false">
      ${headIcon("M5 3v18m7-18v18m7-18v18M2 9h6m1 6h6m1-8h6")}</button>` : "";
  }

  function render(m, config) {
    const T = m.T, E = P.model.esc, f = fmt(m.lang);
    const title = (config && config.title) || T.title || "Reports";
    const badge = m.overall ? `<button type="button" class="badge" data-tab="overview" title="${E(T.details)}" style="background:${COL[m.overall]}">${E(T.verdict[m.overall])}</button>` : "";
    let h = `<div class="head" data-ds-header><div class="ic" aria-hidden="true">${headIcon("M4 20h16M6 17v-6m6 6V7m6 10V4")}</div><div class="hm"><div class="ht">${E(title)}</div>`
      + `<div class="hs">${E(["Daikin Cycle ML", m.model, m.label].filter(Boolean).join(" · "))}</div></div>${badge}${headGear(m, E)}</div>`;
    if (!m.ok) return h + `<div class="body"><div class="note">${E(T.no_entity)}</div></div>`;
    h += `<div class="body">` + controls(m);
    if (m.offline) return h + `<div class="note" role="status">${E(T.offline)}</div></div>`;
    if (m.error) return h + `<div class="note err">${E(P.model.fill(T.error, { msg: m.error }))}</div></div>`;
    if (!m.resp) return h + `<div class="note" role="status">${E(T.loading)}</div></div>`;
    if (!m.found) return h + `<div class="note">${E(m.available.length ? T.not_found : T.none)}</div></div>`;
    h += why(m, f) + tabs(m);
    const stamp = m.resp.last_success_ts;
    if (Number.isFinite(stamp) && stamp > 0 && stamp <= m.now / 1000 && T.last_built) {
      const built = new Intl.DateTimeFormat(m.lang, { dateStyle: "short", timeStyle: "short", timeZone: m.timeZone }).format(new Date(stamp * 1000));
      h += `<div class="muted" data-report-built>${E(P.model.fill(T.last_built, { time: built }))}</div>`;
    }
    if (m.loading) h += `<div class="muted" role="status">${E(T.loading)}</div>`;
    if (!m.finalised && !(m.running && m.overall === "incomplete")) h += `<div class="note">${E(T.open)}</div>`;
    if (m.partial && m.overall !== "incomplete") h += `<div class="note">${E(m.comparisonNote)}</div>`;
    h += `<div class="panel" role="tabpanel" id="reports-panel" aria-labelledby="reports-tab-${m.ui.tab}">${PANELS[m.ui.tab](m, f)}</div>`;
    return h + `</div>`;
  }

  P.render = { render, savings, fmt, why, shortLabel, COL };
  if (window.__dcmReportsBoot) window.__dcmReportsBoot();
})();
