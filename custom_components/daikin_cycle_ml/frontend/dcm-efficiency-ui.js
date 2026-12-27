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
    pl: { now: "Teraz", min: "Min", avg: "Śr.", max: "Max" },
    de: { now: "Jetzt", min: "Min.", avg: "Ø", max: "Max." }, en: { now: "Now", min: "Min", avg: "Avg", max: "Max" },
    nl: { now: "Nu", min: "Min", avg: "Gem", max: "Max" },
    fr: { now: "Actuel", min: "Min", avg: "Moy", max: "Max" },
    it: { now: "Ora", min: "Min", avg: "Media", max: "Max" },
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

  function status(lvl, title, text, extra) {
    const esc = P.data.esc;
    return `<div class="stl ${lvl || "good"}"><b>${esc(title)}</b>${text ? `<span>${esc(text)}</span>` : ""}${extra || ""}</div>`;
  }

  /* one row per line: { l: label, c: colour, get: (sample) => number, d: decimals, u: unit, dash } */
  function summarize(samples, to, get) {
    let sum = 0, dur = 0, lo = null, hi = null, now = null;
    samples.forEach((s, i) => {
      const v = get(s);
      if (v === null || v === undefined || !Number.isFinite(v)) return;
      const end = i + 1 < samples.length ? samples[i + 1].t : to;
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
      const r = summarize(samples, win.to, x.get);
      if (r.now === null) return "";
      const u = x.u ? " " + x.u : "";
      return `<tr data-stat="${esc(x.k || x.l)}"><td><i style="background:${x.c}${x.dash ? ";opacity:.55" : ""}"></i>${esc(x.l)}</td>`
        + `<td class="now">${esc(fmt(r.now, x.d) + u)}</td><td>${esc(fmt(r.min, x.d))}</td><td>${esc(fmt(r.avg, x.d))}</td><td>${esc(fmt(r.max, x.d))}</td></tr>`;
    }).join("");
    if (!rows) return "";
    return `<table class="stats"><thead><tr><th></th><th>${esc(w.now)}</th><th>${esc(w.min)}</th><th>${esc(w.avg)}</th><th>${esc(w.max)}</th></tr></thead><tbody>${rows}</tbody></table>`;
  }

  const STYLE = `
    details.sec { border-top: 1px solid var(--divider-color); }
    details.sec > summary { list-style: none; display: grid; grid-template-columns: 10px minmax(0,1fr) auto 12px; gap: 8px; align-items: center;
      padding: 10px 2px; min-height: 44px; cursor: pointer; font-weight: 700; font-size: .92em; }
    details.sec > summary::-webkit-details-marker { display: none; }
    details.sec > summary::after { content: "›"; color: var(--secondary-text-color); transition: transform .15s; text-align: center; }
    details.sec[open] > summary::after { transform: rotate(90deg); }
    details.sec > summary:focus-visible { outline: 2px solid var(--dcm-accent, #0097E0); outline-offset: -2px; border-radius: 6px; }
    details.sec .lv { width: 9px; height: 9px; border-radius: 50%; background: var(--divider-color); }
    details.sec .lv.good { background: #43A047; } details.sec .lv.watch { background: #FB8C00; } details.sec .lv.bad { background: #E53935; } details.sec .lv.info { background: #1E88E5; }
    details.sec .st-t { min-width: 0; } details.sec .st-s { color: var(--secondary-text-color); font-weight: 500; font-size: .9em; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 14em; }
    details.sec > .sb { padding: 0 0 10px; }
    .stl { border-radius: 12px; padding: 10px 12px; margin: 4px 0 10px; background: var(--secondary-background-color); border-left: 5px solid #43A047; }
    .stl.watch { border-left-color: #FB8C00; } .stl.bad { border-left-color: #E53935; } .stl.info { border-left-color: #1E88E5; }
    .stl b { display: block; font-size: 1.02em; line-height: 1.3; } .stl span { display: block; font-size: .86em; color: var(--secondary-text-color); margin-top: 2px; line-height: 1.35; }
    .stats { width: 100%; border-collapse: collapse; font-size: .78em; font-variant-numeric: tabular-nums; margin: 2px 0 4px; }
    .stats th { color: var(--secondary-text-color); font-weight: 600; text-align: right; padding: 2px 4px; }
    .stats td { text-align: right; padding: 2px 4px; white-space: nowrap; border-top: 1px solid var(--divider-color); }
    .stats th:first-child, .stats td:first-child { text-align: left; white-space: normal; }
    .stats td:first-child i { display: inline-block; width: 10px; height: 3px; border-radius: 2px; margin-right: 6px; vertical-align: middle; }
    .stats td.now { font-weight: 800; }
    @media (prefers-reduced-motion: reduce) { details.sec > summary::after { transition: none; } }
  `;

  /* #1784: the history of one signed-in user and one set of registry bindings.
     Key: user id and role, the heat pump picked, and device / config entry / registry
     entry of every source read at the last load (the room sensor too). */
  function scopeKey(hass, config, ids) {
    const user = (hass || {}).user || {}, ents = (hass || {}).entities || {};
    const bind = id => {
      const e = id && ents[id], dev = hass?.devices?.[e?.device_id];
      return [id, e?.device_id, e?.config_entry_id, e?.unique_id, dev?.config_entry_id,
        Array.isArray(dev?.config_entries) ? [...dev.config_entries].sort() : null];
    };
    return JSON.stringify([user.id, user.is_admin === true, config.device_id, bind(config.room_entity),
      bind(config.climate_entity), ...P.data.HISTORY_ROLES.map(r => bind(ids && ids[r]))]);
  }
  /* Another scope: no prior history or write feedback may leak; retire in-flight replies. */
  function resetScope(card) {
    card._gen = (card._gen || 0) + 1;
    card._histAsked = false; card._ids = null; card._scope = null;
    card._buf = { samples: [], spans: {} }; card._ui.historyFailed = false; card._sig = null;
    card._ui.lwtRequest = null; card._ui.fcBusy = false; card._ui.fcMsg = null;
  }

  /* Manual requests use Home Assistant's entity permissions; service completion is not
     independent proof of a physical write. Do not retry an uncertain request. */
  function sendLwt(card, el) {
    const raw = el.getAttribute("data-v"), dir = el.getAttribute("data-lwt-direction");
    const m = card._lastModel, c = m?.control, id = card._config.climate_entity, ui = card._ui, hass = card._hass;
    if (el.disabled || ui.lwtRequest?.state === "pending" || hass.connected === false || raw === null || raw === "" || !c || c.id !== id
        || c.value === null || c.off || !P.render.controlDomain(c) || P.control.curveOwner(m)) return;
    const v = Number(raw), dom = c.domain;
    if (!Number.isFinite(v) || v === c.value || (dir !== null && P.render.manualTarget(c, Number(dir)) !== v)) return;
    const request = {state: "pending"};
    ui.lwtRequest = request; card._draw();
    const finish = state => {
      if (card._ui !== ui || ui.lwtRequest !== request) return;
      ui.lwtRequest = {state}; card._draw();
    };
    try {
      Promise.resolve(hass.callService(...(dom === "number" || dom === "input_number"
        ? [dom, "set_value", { entity_id: id, value: v }] : ["climate", "set_temperature", { entity_id: id, temperature: v }])))
        .then(() => finish("sent"), () => finish("uncertain"));
    } catch { finish("uncertain"); }
  }

  Object.assign(P, { ui: { sec, isOpen, onToggle, loadOpen, saveOpen, status, stats, summarize, STYLE, KEY, scopeKey, resetScope, sendLwt } });
  if (window.__dcmEffBoot) window.__dcmEffBoot();
})();
