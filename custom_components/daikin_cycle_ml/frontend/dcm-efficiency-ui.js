/*
 * Daikin Efficiency card — shared layout pieces (#617).
 *
 * - sec(): a section as a row that opens and closes (<details>), with a
 *   one-line summary and a level dot. Rows that need attention (watch /
 *   bad) open by themselves; what the viewer opens or closes is kept in
 *   the browser (localStorage, per viewer, optional).
 * - stats(): now / min / avg / max of every line of a graph over the
 *   chosen time range. The mean is time-weighted (a value holds until the
 *   next sample, as in Home Assistant's history).
 * - status(): one status line at the top of a tab.
 */
(function () {
  "use strict";
  const P = (window.DaikinEfficiencyCardParts = window.DaikinEfficiencyCardParts || {});
  const KEY = "dcm-efficiency-open";
  const W = {
    en: { last: "Last in view", now: "Now", min: "Min", avg: "Avg", max: "Max" },
    nl: { last: "Laatste in venster", now: "Nu", min: "Min", avg: "Gem", max: "Max" },
    fr: { last: "Dernier de la période", now: "Actuel", min: "Min", avg: "Moy", max: "Max" },
    it: { last: "Ultimo visibile", now: "Ora", min: "Min", avg: "Media", max: "Max" },
  };

  function loadOpen() {
    try {
      const v = JSON.parse(window.localStorage.getItem(KEY) || "{}");
      return v && typeof v === "object" && !Array.isArray(v) ? v : {};
    } catch (err) {
      return {};
    }
  }

  function saveOpen(open) {
    try { window.localStorage.setItem(KEY, JSON.stringify(open)); } catch (err) { /* private window: the defaults apply */ }
  }

  const isOpen = (ui, id, lvl) => (ui && ui.open && typeof ui.open[id] === "boolean" ? ui.open[id] : lvl === "watch" || lvl === "bad");

  /* a row that opens and closes; body is HTML; sum and title are text */
  function sec(ui, id, title, sum, lvl, body) {
    const esc = P.data.esc;
    return `<details class="sec" data-sec="${esc(id)}"${isOpen(ui, id, lvl) ? " open" : ""}><summary>`
      + `<i class="lv ${lvl || ""}"></i><span class="st-t">${esc(title)}</span><span class="st-s">${esc(sum || "")}</span></summary>`
      + `<div class="sb">${body}</div></details>`;
  }

  /* the viewer opened or closed a row: remember it (no redraw needed) */
  function onToggle(card, ev) {
    const path = ev.composedPath ? ev.composedPath() : [ev.target];
    const el = path[0];
    if (!el || !el.getAttribute || !el.getAttribute("data-sec")) return;
    const id = el.getAttribute("data-sec");
    if (!card._ui.open) card._ui.open = {};
    if (card._ui.open[id] === el.open) return;
    card._ui.open[id] = el.open;
    saveOpen(card._ui.open);
  }

  /* The active tab is the single tab stop; arrow/Home/End selects a tab. */
  function onTabKey(card, ev) {
    const current = ev.composedPath()[0];
    if (!current?.matches?.('[role="tab"]') || ev.altKey || ev.ctrlKey || ev.metaKey
        || !["ArrowLeft", "ArrowRight", "Home", "End"].includes(ev.key)) return;
    const tabs = Array.from(current.closest('[role="tablist"]').querySelectorAll('[role="tab"]'));
    const direction = getComputedStyle(current).direction === "rtl" ? -1 : 1;
    const offset = (ev.key === "ArrowRight" ? 1 : -1) * direction;
    const index = ev.key === "Home" ? 0 : ev.key === "End" ? tabs.length - 1
      : (tabs.indexOf(current) + offset + tabs.length) % tabs.length;
    const tab = tabs[index].dataset.tab;
    ev.preventDefault();
    tabs[index].click();
    card.shadowRoot.getElementById("eff-tab-" + tab)?.focus();
  }

  function status(lvl, title, text, extra) {
    const esc = P.data.esc;
    return `<div class="stl ${lvl || "good"}"><b>${esc(title)}</b>${text ? `<span>${esc(text)}</span>` : ""}${extra || ""}</div>`;
  }

  /* one row per line: { l: label, c: colour, get: (sample) => number, d: decimals, u: unit, dash } */
  function summarize(samples, to, get, recorded = false) {
    let sum = 0, dur = 0, lo = null, hi = null, now = null;
    samples.forEach((s, i) => {
      const v = get(s);
      if (v === null || v === undefined || !Number.isFinite(v)) return;
      const next = samples[i + 1];
      const end = recorded && (!next || next.t - s.t > 300 || !Number.isFinite(get(next))) ? s.t : (next?.t ?? to);
      lo = lo === null ? v : Math.min(lo, v);
      hi = hi === null ? v : Math.max(hi, v);
      now = v;
      if (end > s.t) { sum += v * (end - s.t); dur += end - s.t; }
    });
    return { now, min: lo, max: hi, avg: dur > 0 ? sum / dur : now };
  }

  function stats(win, lines, lang, f) {
    const esc = P.data.esc, w = W[lang] || W.en, samples = (win && win.samples) || [];
    if (!samples.length) return "";
    const fmt = (v, d) => (v === null ? "—" : d === 0 ? f.n0(v) : d === 2 ? f.n2(v) : f.n1(v));
    const rows = lines.map((x) => {
      const r = summarize(samples, win.to, x.get, win.recorded);
      if (r.now === null) return "";
      const u = x.u ? " " + x.u : "";
      return `<tr data-stat="${esc(x.k || x.l)}"><td><i style="background:${x.c}${x.dash ? ";opacity:.55" : ""}"></i>${esc(x.l)}</td>`
        + `<td class="now">${esc(fmt(r.now, x.d) + u)}</td><td>${esc(fmt(r.min, x.d))}</td><td>${esc(fmt(r.avg, x.d))}</td><td>${esc(fmt(r.max, x.d))}</td></tr>`;
    }).join("");
    if (!rows) return "";
    return `<table class="stats"><thead><tr><th></th><th>${esc(win.historical ? w.last : w.now)}</th><th>${esc(w.min)}</th><th>${esc(w.avg)}</th><th>${esc(w.max)}</th></tr></thead><tbody>${rows}</tbody></table>`;
  }

  const STYLE = `
    .head .chip { flex: 0 0 auto; max-width: 42%; min-height: 36px; border: 1px solid var(--divider-color); border-radius: 999px;
      color: var(--primary-text-color); background: color-mix(in srgb, var(--eff-level) 15%, var(--card-background-color)); overflow-wrap: anywhere; }
    .chip, .dx, .vd, .adv, .stl { --eff-level: var(--eff-accent); }
    :is(.chip, .dx, .vd, .adv, .stl).good { --eff-level: #43A047; }
    :is(.chip, .dx, .vd, .adv, .stl).watch { --eff-level: #FB8C00; }
    :is(.chip, .dx, .vd, .adv, .stl).bad { --eff-level: #E53935; }
    .body > :first-child { margin-block-start: 0; }
    .tracker, .gauges, .tile, .panel, .specs, .note { border: 1px solid var(--divider-color); border-radius: var(--eff-radius); }
    .tracker, .gauges { padding: 10px 12px; }
    .tile, .panel { padding: 9px 10px; overflow-wrap: anywhere; }
    .body[data-eff-panel="today"] > .tiles { grid-template-columns: repeat(3, minmax(0, 1fr)); }
    .sect { font-size: 1em; margin: 14px 0 6px; overflow-wrap: anywhere; }
    .dx, .stl, .adv, .vd { border: 1px solid var(--divider-color); border-inline-start: 4px solid var(--eff-level);
      border-radius: var(--eff-radius); background: color-mix(in srgb, var(--eff-level) 8%, var(--card-background-color)); }
    .body[data-eff-panel="control"] > .dx:first-child { padding: 14px; border-radius: var(--eff-hero-radius); }
    .body[data-eff-panel="control"] > .dx:first-child .dh { font-size: 1.24em; font-weight: 800; }
    .body[data-eff-panel="control"] > .dx:first-child .da { color: var(--secondary-text-color); }
    details.sec { border: 1px solid var(--divider-color); border-radius: var(--eff-radius); margin-block: 6px; min-width: 0; }
    .body :is(button, summary, a):focus-visible { outline: 2px solid var(--eff-accent); outline-offset: -2px; }
    .body :is(.win, .ctl, .hh, .more) { min-height: 44px; }
    .body .go { max-width: 100%; white-space: normal; overflow-wrap: anywhere; text-align: start; }
    .body .wins { flex-wrap: wrap; }
    .win.on { color: var(--primary-text-color); background: var(--eff-tint); }
    @container (max-width: 599px) {
      .body[data-eff-panel="today"] > .tiles, .cells, .panels { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    }
    @container (max-width: 420px) {
      .head { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: 2px 8px; }
      .head .hm { display: contents; }
      .head .ht { grid-area: 1 / 2; }
      .head .hs { grid-area: 2 / 2 / auto / -1; }
      .head .ic { grid-area: 1 / 1 / 3; align-self: start; }
      .head .chip { grid-area: 1 / 3; max-width: 95px; }
    }
    @container (max-width: 359px) {
      .tab { font-size: .73em; }
      .head { padding-inline: 12px; }
      .hr .pw { overflow-wrap: anywhere; }
    }
    details.sec > summary { list-style: none; display: grid; grid-template-columns: 10px minmax(0,1fr) auto 12px; gap: 8px; align-items: center;
      padding: 6px 10px; box-sizing: border-box; min-height: 44px; cursor: pointer; font-weight: 700; font-size: .92em; }
    details.sec > summary::-webkit-details-marker { display: none; }
    details.sec > summary::after { content: "›"; color: var(--secondary-text-color); transition: transform .15s; text-align: center; }
    details.sec[open] > summary::after { transform: rotate(90deg); }
    details.sec > summary:focus-visible { outline: 2px solid var(--dcm-accent, #0097E0); outline-offset: -2px; border-radius: 6px; }
    details.sec .lv { width: 9px; height: 9px; border-radius: 50%; background: var(--divider-color); }
    details.sec .lv.good { background: #43A047; } details.sec .lv.watch { background: #FB8C00; } details.sec .lv.bad { background: #E53935; } details.sec .lv.info { background: #1E88E5; }
    details.sec .st-t { min-width: 0; } details.sec .st-s { color: var(--secondary-text-color); font-weight: 500; font-size: .9em; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 14em; }
    details.sec > .sb { padding: 8px 10px 10px; border-top: 1px solid var(--divider-color); min-width: 0; }
    @container (max-width: 420px) {
      details.sec > summary { grid-template-columns: 9px minmax(0, 1fr) minmax(0, .8fr) 12px; gap: 5px; }
      details.sec .st-s { white-space: normal; overflow-wrap: anywhere; }
    }
    .stl { border-radius: 12px; padding: 10px 12px; margin: 4px 0 10px; background: var(--secondary-background-color); border-left: 5px solid #43A047; }
    .stl.watch { border-left-color: #FB8C00; } .stl.bad { border-left-color: #E53935; } .stl.info { border-left-color: #1E88E5; }
    .stl b { display: block; font-size: 1.02em; line-height: 1.3; } .stl span { display: block; font-size: .86em; color: var(--secondary-text-color); margin-top: 2px; line-height: 1.35; }
    .stats { color:var(--primary-text-color); width: 100%; border-collapse: collapse; font-size: .78em; font-variant-numeric: tabular-nums; margin: 2px 0 4px; }
    .stats th { color: var(--secondary-text-color); font-weight: 600; text-align: right; padding: 2px 4px; }
    .stats td { text-align: right; padding: 2px 4px; white-space: nowrap; border-top: 1px solid var(--divider-color); }
    .stats th:first-child, .stats td:first-child { text-align: left; white-space: normal; }
    .stats td:first-child i { display: inline-block; width: 10px; height: 3px; border-radius: 2px; margin-right: 6px; vertical-align: middle; }
    .stats td.now { font-weight: 800; }
    @media (prefers-reduced-motion: reduce) { details.sec > summary::after { transition: none; } .st.on .dot { animation: none; } }
  `;

  Object.assign(P, { ui: { sec, isOpen, onToggle, onTabKey, loadOpen, saveOpen, status, stats, summarize, STYLE, KEY } });
  if (window.__dcmEffBoot) window.__dcmEffBoot();
})();
