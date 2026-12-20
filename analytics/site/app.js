"use strict";
// DCM Adoption Observatory (#1105). Data from data/*.json; every value goes in through textContent.
(function () {
  const SVG = "http://www.w3.org/2000/svg";
  const STALE_DAYS = 3;
  const RANGES = [["30d", 30], ["90d", 90], ["1y", 365], ["All", null]];
  const COLORS = ["#0a6cbd", "#1f7a3a", "#b35c00", "#7a3fb5", "#b42318", "#2a8a8a", "#7a7a7a", "#c44d94"];

  function el(tag, attrs, text) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, v);
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }
  function svg(tag, attrs, text) {
    const node = document.createElementNS(SVG, tag);
    for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, String(v));
    if (text !== undefined) node.textContent = String(text);
    return node;
  }
  const byId = (id) => document.getElementById(id);
  const fmt = (v) => (v === null || v === undefined ? "n/a" : String(v));
  function signed(c) {
    if (!c) return "n/a";
    const s = c.delta >= 0 ? "+" : "";
    return s + c.delta + (c.pct === null ? "" : " (" + s + c.pct + "%)");
  }
  const days = (a, b) => Math.round((Date.parse(b) - Date.parse(a)) / 86400000);
  const today = () => new Date().toISOString().slice(0, 10);

  function table(head, rows, numeric, meRow) {
    const wrap = el("div", { class: "table-wrap" });
    const t = el("table");
    const thead = el("thead");
    const tr = el("tr");
    head.forEach((h, i) => tr.append(el("th", numeric.includes(i) ? { class: "n" } : {}, h)));
    thead.append(tr);
    t.append(thead);
    const body = el("tbody");
    rows.forEach((r, j) => {
      const row = el("tr", meRow === j ? { class: "me" } : {});
      r.forEach((c, i) => row.append(el("td", numeric.includes(i) ? { class: "n" } : {}, fmt(c))));
      body.append(row);
    });
    t.append(body);
    wrap.append(t);
    return wrap;
  }

  function kpis(s) {
    const box = byId("kpis");
    const k = s.kpi;
    if (!k) { box.append(el("p", {}, "No trusted observation yet.")); return; }
    const items = [
      ["Reporting installations", k.total, "on " + k.date],
      ["Stable", k.stable, k.stable_pct + "%"],
      ["Beta", k.prerelease, k.prerelease_pct + "%"],
      ["7 days", signed(s.changes["7d"]), "net change"],
      ["30 days", signed(s.changes["30d"]), "net change"],
      ["Versions in use", k.versions, "top " + fmt(s.fragmentation && s.fragmentation.top_share) + "%"],
    ];
    if (s.milestones.next) items.push(["Next milestone", s.milestones.next, "peak " + fmt(s.milestones.peak && s.milestones.peak.total)]);
    if (s.ecosystem && s.ecosystem.rank) items.push(["Ecosystem rank", s.ecosystem.rank.rank + " / " + s.ecosystem.rank.of, "curated cohort"]);
    for (const [label, value, sub] of items) {
      const card = el("div", { class: "kpi" });
      card.append(el("div", { class: "l" }, label), el("div", { class: "v" }, value), el("div", { class: "s" }, sub));
      box.append(card);
    }
  }

  function collectionTime(id, value) {
    if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(value) ||
        !Number.isFinite(Date.parse(value))) return;
    byId(id).replaceChildren(el("time", { datetime: value }, value.replace("T", " ").replace(/Z$/, " UTC")));
  }

  function banner(s, status) {
    const b = byId("banner");
    const last = s.kpi ? s.kpi.date : null;
    const msgs = [];
    if (!last) msgs.push("No data collected yet.");
    else if (days(last, today()) > STALE_DAYS) msgs.push("Data is stale: last trusted observation " + last + ".");
    if (status && status.consecutive_failures > 0) msgs.push("Last " + status.consecutive_failures + " collection(s) failed.");
    const newest = (s.unusual || []).slice(-1)[0];
    if (newest && days(newest.to, today()) <= 7) msgs.push("Unusual change " + newest.from + " → " + newest.to + ": " + newest.delta + " (under review).");
    if (msgs.length) {
      b.hidden = false;
      b.className = "banner" + (last && days(last, today()) <= STALE_DAYS ? " warn" : "");
      b.textContent = msgs.join(" ");
    }
    collectionTime("last-checked", status && status.last_attempt_utc);
    collectionTime("last-success", status && status.last_success_utc);
  }

  function lineChart(target, series, keys, releases, opts) {
    target.textContent = "";
    if (!series.length) { target.append(el("p", {}, "No data in this range.")); return; }
    // Drawn at the container width so labels stay readable on a phone.
    const W = Math.max(320, Math.min(900, target.clientWidth || 900)), H = W < 600 ? 220 : 260, L = 44, R = 12, T = 12, B = 28;
    const x0 = Date.parse(series[0].date), x1 = Math.max(Date.parse(series[series.length - 1].date), x0 + 86400000);
    let vmax = 1, vmin = Infinity;
    series.forEach((p) => keys.forEach((k) => { if (p[k] !== null && p[k] !== undefined) { vmax = Math.max(vmax, p[k]); vmin = Math.min(vmin, p[k]); } }));
    const log = opts && opts.log;
    const lo = log ? Math.max(1, vmin) : 0;
    const scale = (v) => (log ? (Math.log10(Math.max(v, 1)) - Math.log10(lo)) / Math.max(Math.log10(vmax) - Math.log10(lo), 1e-9) : v / vmax);
    const X = (d) => L + (W - L - R) * (Date.parse(d) - x0) / (x1 - x0);
    const Y = (v) => H - B - (H - T - B) * scale(v);
    const root = svg("svg", { viewBox: "0 0 " + W + " " + H, role: "img", "aria-label": (opts && opts.label) || "chart" });
    for (let i = 0; i <= 4; i++) {
      const v = log ? Math.pow(10, Math.log10(lo) + (Math.log10(vmax) - Math.log10(lo)) * i / 4) : vmax * i / 4;
      root.append(svg("line", { class: "gridline", x1: L, x2: W - R, y1: Y(v), y2: Y(v) }));
      root.append(svg("text", { x: L - 6, y: Y(v) + 4, "text-anchor": "end" }, Math.round(v)));
    }
    root.append(svg("line", { class: "axis", x1: L, x2: W - R, y1: H - B, y2: H - B }));
    root.append(svg("text", { x: L, y: H - 8 }, series[0].date));
    root.append(svg("text", { x: W - R, y: H - 8, "text-anchor": "end" }, series[series.length - 1].date));
    (releases || []).forEach((r) => {
      const t = Date.parse(r.published);
      if (t < x0 || t > x1) return;
      const line = svg("line", { class: "rel" + (r.prerelease ? " beta" : ""), x1: X(r.published), x2: X(r.published), y1: T, y2: H - B });
      line.append(svg("title", {}, r.tag + " " + r.published));
      root.append(line);
    });
    keys.forEach((k, ki) => {
      let d = "", prev = null;
      series.forEach((p) => {
        if (p[k] === null || p[k] === undefined) { prev = null; return; }
        const gap = prev && days(prev.date, p.date) > 3;
        d += (prev && !gap ? "L" : "M") + X(p.date).toFixed(1) + " " + Y(p[k]).toFixed(1);
        prev = p;
      });
      const path = svg("path", { class: "series" + (ki === 1 ? " beta" : ""), d: d });
      if (opts && opts.colors) path.style.stroke = opts.colors[ki % opts.colors.length];
      root.append(path);
      if (ki === 0 && !(opts && opts.noDots)) series.forEach((p) => {
        if (p[k] === null || p[k] === undefined) return;
        const dot = svg("circle", { class: "dot" + (p.provenance === "manual" ? " manual" : ""), cx: X(p.date), cy: Y(p[k]), r: 3 });
        dot.append(svg("title", {}, p.date + ": " + p[k] + (p.provenance === "manual" ? " (manual)" : "")));
        root.append(dot);
        if (p.provenance === "manual") root.append(svg("text", { x: X(p.date) + 4, y: Y(p[k]) - 6 }, "m"));
      });
    });
    target.append(root);
    if (opts && opts.colors) {
      const legend = el("div", { class: "legend" });
      keys.forEach((k, ki) => {
        const item = el("span", { class: "key" });
        const sw = el("i");
        sw.style.background = opts.colors[ki % opts.colors.length];
        item.append(sw, document.createTextNode(k));
        legend.append(item);
      });
      target.append(legend);
    }
  }

  function trend(history) {
    const box = byId("ranges");
    const draw = (n) => {
      const last = history.ha.length ? history.ha[history.ha.length - 1].date : today();
      const rows = n === null ? history.ha : history.ha.filter((p) => days(p.date, last) < n);
      lineChart(byId("trend"), rows, ["total", "prerelease"], history.releases, { label: "Reporting installations over time" });
      box.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.n === String(n))));
    };
    RANGES.forEach(([label, n]) => {
      const b = el("button", { type: "button", "data-n": String(n) }, label);
      b.addEventListener("click", () => draw(n));
      box.append(b);
    });
    draw(null);
  }

  function versions(history) {
    const box = byId("versions");
    const last = history.ha[history.ha.length - 1];
    if (!last) { box.append(el("p", {}, "No data.")); return; }
    const rows = Object.entries(last.versions).sort((a, b) => b[1] - a[1]);
    const bar = el("div", { class: "bar", role: "img", "aria-label": "Version distribution" });
    rows.forEach(([v, c], i) => {
      const seg = el("span", { title: v + ": " + c });
      seg.style.width = (100 * c / last.total) + "%";
      seg.style.background = COLORS[i % COLORS.length];
      bar.append(seg);
    });
    box.append(bar, table(["Version", "Installations", "Share"],
      rows.map(([v, c]) => [v, c, (100 * c / last.total).toFixed(1) + "%"]), [1, 2]));
  }

  function uptake(s) {
    const box = byId("uptake");
    for (const [key, label] of [["stable", "Latest stable"], ["prerelease", "Latest beta"]]) {
      const u = s.uptake[key];
      if (!u) continue;
      const p = el("p", {}, label + " " + u.version + ": " + u.count + " of " + u.denominator + " " +
        (key === "stable" ? "stable" : "beta") + " reporters (" + fmt(u.pct) + "%)");
      const meter = el("div", { class: "meter" });
      const fill = el("span");
      fill.style.width = (u.pct || 0) + "%";
      meter.append(fill);
      box.append(p, meter);
    }
    const rows = (s.release_uptake || []).slice(-12).reverse().map((r) => [r.version, r.prerelease ? "beta" : "stable", r.published,
      r.before_history ? "before history" : fmt(r.days_to["10"]), fmt(r.days_to["25"]), fmt(r.days_to["50"]), r.latest_count]);
    if (rows.length) box.append(table(["Release", "Channel", "Published", "Days to 10%", "25%", "50%", "Now"], rows, [3, 4, 5, 6]));
  }

  function eco(s, history) {
    const box = byId("eco");
    const e = s.ecosystem;
    if (!e) { box.append(el("p", {}, "No data.")); return; }
    const rows = Object.entries(e.cohort).sort((a, b) => b[1] - a[1]);
    let rank = 0, prev = null;
    const ranked = rows.map(([d, c], i) => { if (c !== prev) { rank = i + 1; prev = c; } return [rank, d, c]; });
    const me = ranked.findIndex((r) => r[1] === "daikin_cycle_ml");
    const chart = el("div", { class: "chart" });
    const draw = () => {
      const top = rows.slice(0, 6).map((r) => r[0]);
      if (!top.includes("daikin_cycle_ml")) top.push("daikin_cycle_ml");
      const series = history.ecosystem.map((p) => Object.assign({ date: p.date }, ...top.map((d) => ({ [d]: p.cohort[d] ?? null }))));
      lineChart(chart, series, top, [], { log: byId("log").checked, colors: COLORS, noDots: true, label: "Ecosystem trends" });
    };
    byId("log").checked = true;
    byId("log").addEventListener("change", draw);
    box.append(chart);
    draw();
    box.append(table(["Rank", "Domain", "Installations"], ranked, [0, 2], me));
    if (e.missing.length) box.append(el("p", { class: "note" }, "Not in the source (missing, not zero): " + e.missing.join(", ")));
    const found = Object.keys(e.discovered || {});
    if (found.length) box.append(el("p", { class: "note" }, "Other Daikin domains discovered (not in the cohort): " + found.join(", ")));
  }

  function github(s, history) {
    const box = byId("github");
    const g = s.github.latest;
    if (!g) {
      box.append(el("p", {}, "No GitHub engagement observation."));
    } else {
      // Missing release data is unknown, never zero: show the last valid total with its date.
      const dl = s.github.downloads;
      const downloads = !dl ? "n/a" : (dl.date === g.date ? String(dl.total) : dl.total + " (on " + dl.date + ")");
      box.append(table(["Stars", "7 days", "Forks", "Open issues", "Closed issues", "Contributors", "Release downloads"],
        [[g.stars, signed(s.github.stars_7d), g.forks, g.open_issues, g.closed_issues, g.contributors, downloads]], [0, 2, 3, 4, 5, 6]));
      const d = s.github.downloads_delta;
      if (d) box.append(el("p", { class: "note" }, "Downloads " + d.from + " → " + d.to + ": +" + d.delta +
        (d.resets.length ? " (" + d.resets.length + " counter reset)" : "")));
      const chart = el("div", { class: "chart" });
      box.append(chart);
      lineChart(chart, history.github, ["stars"], [], { label: "Stars over time" });
    }
    const trafficStatus = s.status && s.status.sources && s.status.sources.traffic;
    if (trafficStatus === "error") {
      box.append(el("p", { class: "note" }, "Traffic collection failed." +
        (s.traffic ? " Showing cached observations with their UTC dates." : " No cached observations are available.")));
    }
    if (s.traffic) {
      // Real date range; stored figures are never labelled as the last 14 days.
      const rows = Object.entries(s.traffic).map(([k, v]) => [k, v.from + " – " + v.to + (v.current ? "" : " (stored, not current)"),
        v.days, v.count, v.uniques_max_day]);
      box.append(table(["Traffic", "Dates", "Days", "Total", "Max uniques in a day"], rows, [2, 3, 4]));
    } else if (trafficStatus !== "error") {
      box.append(el("p", { class: "note" }, trafficStatus === "not_configured"
        ? "Traffic is not configured." : "No traffic observations are available."));
    }
  }

  function reports(list) {
    const ul = byId("reports");
    list.slice(-8).reverse().forEach((k) => {
      const li = el("li");
      li.append(el("a", { href: "data/reports/" + encodeURIComponent(k) + ".md" }, k));
      ul.append(li);
    });
    if (!list.length) ul.append(el("li", {}, "None yet."));
  }

  const get = (p) => fetch(p, { cache: "no-cache" }).then((r) => { if (!r.ok) throw new Error(p); return r.json(); });
  Promise.all([get("data/summary.json"), get("data/history.json"), get("data/status.json"), get("data/reports.json")])
    .then(([s, h, st, rep]) => { banner(s, st); kpis(s); trend(h); versions(h); uptake(s); eco(s, h); github(s, h); reports(rep); })
    .catch(() => { const b = byId("banner"); b.hidden = false; b.textContent = "The adoption data could not be loaded."; });
})();
