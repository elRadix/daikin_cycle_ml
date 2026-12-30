/*
 * Daikin Cycle ML — Building card (native Lovelace card, #495).
 *
 *   type: custom:daikin-building-card
 *
 * The house as the heat pump measures it: heat loss (W/K) from the days
 * with a steady room, the peak load at the design temperature, W/m² and
 * the insulation class, the installer's calculation and the heat pump size
 * against it, degree days and heat per degree day, and the home profile.
 * Everything is read from the integration's sensors.
 *
 * Options (all optional):
 *   device_id:   heat pump device (when you have several)
 *   title:       card title
 *   default_tab: live | overview | battery | heat_loss | degree_days | profile
 *   language:    '' (auto) | en | nl | fr | it | de
 *   pv_entity:   solar power sensor (W or kW): panels on the roof of the Live tab
 *   emitters:    auto (home profile) | underfloor | radiators | mixed | fan_coils,
 *                or combined: underfloor+fan_coils, radiators+fan_coils, ...
 *   night:       auto (sun.sun below the horizon) | on | off
 *   upstairs:    emitters of a second storey (radiators, fan_coils, ...): two floors
 *   boiler:      auto (hybrid unit) | on | off: the chimney of a gas boiler
 */
(function () {
  "use strict";

  /* DCM-PATCH:BEGIN (same block in every native card; tests/test_488_card_patch.py)
   * #488: a redraw updates the nodes that changed instead of replacing the
   * whole card (innerHTML). Replacing it made the page jump to the top on
   * some browsers (iOS Safari has no scroll anchoring), reset scrolled
   * tables, dropped the focus and wiped a number being typed. */
  function dcmPatch(root, html) {
    const tpl = document.createElement("template");
    tpl.innerHTML = html;
    dcmSync(root, tpl.content);
  }
  function dcmSync(live, next) {
    const a = Array.from(live.childNodes), b = Array.from(next.childNodes);
    b.forEach((y, i) => {
      const x = a[i];
      if (!x) { live.appendChild(y); return; }
      if (x.nodeType !== y.nodeType || x.nodeName !== y.nodeName) { live.replaceChild(y, x); return; }
      if (x.nodeType !== 1) { if (x.nodeValue !== y.nodeValue) x.nodeValue = y.nodeValue; return; }
      /* an input keeps what is typed in it until its stored value changes */
      const val = x.nodeName === "INPUT" && x.getAttribute("value") !== y.getAttribute("value");
      // A user-edited switch has dirty checkedness: updating its attribute alone
      // does not restore its property. Preserve drafts unless the model changed.
      const checked = x.nodeName === "INPUT" && ["checkbox", "radio"].includes(y.type) && x.hasAttribute("checked") !== y.hasAttribute("checked");
      for (const at of Array.from(x.attributes)) if (!y.hasAttribute(at.name)) x.removeAttribute(at.name);
      for (const at of Array.from(y.attributes)) if (x.getAttribute(at.name) !== at.value) x.setAttribute(at.name, at.value);
      if (val) x.value = y.getAttribute("value") || "";
      if (checked) x.checked = y.hasAttribute("checked");
      dcmSync(x, y);
    });
    for (let i = a.length - 1; i >= b.length; i--) live.removeChild(a[i]);
  }
  /* DCM-PATCH:END */

  /* DCM-DIAG:BEGIN (same block in every native card; tests/test_card_diagnostics_export.py)
   * Diagnostics for a bug report straight from the card: the same file as
   * Home Assistant's "Download diagnostics", without the list of every other
   * custom integration Home Assistant adds (custom_components,
   * integration_manifest, setup_times). Download, or copy to paste.
   * #572: named daikin_cycle_ml_diagnostics_<date>_<time>.json; the Android
   * app names a blob: download after its random id, so there the file goes
   * through the app's own handleBlob message, which keeps the name. */
  const DCM_DIAG_T = {
    pl: { label: "Dane diagnostyczne do zgłoszenia błędu", save: "Pobierz", copy: "Kopiuj", busy: "Zbieranie danych…", saved: "Zapisano: {name}", copied: "Skopiowano: wklej dane do zgłoszenia",
      no_entry: "Nie znaleziono pasującego wpisu integracji Daikin Cycle ML.", failed: "Niedostępne: {msg}" },
    de: { label: "Diagnosedaten für einen Fehlerbericht", save: "Herunterladen", copy: "Kopieren", busy: "Daten werden gesammelt…", saved: "Gespeichert: {name}", copied: "Kopiert – füge die Daten in deinen Fehlerbericht ein",
      no_entry: "Kein passender Eintrag für Daikin Cycle ML gefunden.", failed: "Nicht verfügbar: {msg}" },
    en: { label: "Diagnostics for a bug report", save: "Download", copy: "Copy", busy: "Collecting…", saved: "Saved: {name}", copied: "Copied: paste it into your issue",
      no_entry: "No Daikin Cycle ML entry found for this card.", failed: "Not available: {msg}" },
    nl: { label: "Diagnose voor een foutmelding", save: "Downloaden", copy: "Kopiëren", busy: "Verzamelen…", saved: "Opgeslagen: {name}", copied: "Gekopieerd: plak het in je issue",
      no_entry: "Geen Daikin Cycle ML-installatie gevonden voor deze kaart.", failed: "Niet beschikbaar: {msg}" },
    fr: { label: "Diagnostic pour un rapport de bug", save: "Télécharger", copy: "Copier", busy: "Collecte…", saved: "Enregistré : {name}", copied: "Copié : collez-le dans votre issue",
      no_entry: "Aucune installation Daikin Cycle ML trouvée pour cette carte.", failed: "Indisponible : {msg}" },
    it: { label: "Diagnostica per una segnalazione di bug", save: "Scarica", copy: "Copia", busy: "Raccolta…", saved: "Salvato: {name}", copied: "Copiato: incollalo nella tua issue",
      no_entry: "Nessuna installazione di Daikin Cycle ML trovata per questa scheda.", failed: "Non disponibile: {msg}" },
  };
  const DCM_DIAG_DROP = ["custom_components", "integration_manifest", "setup_times"];
  function dcmDiagEntry(hass, ids) {
    const found = new Set();
    for (const id of Object.values(ids || {})) {
      const e = id && hass && hass.entities && hass.entities[id];
      if (!e || (e.platform && e.platform !== "daikin_cycle_ml")) continue;
      const d = e.device_id && hass.devices && hass.devices[e.device_id];
      const entry = e.config_entry_id || d?.config_entry_id
        || (Array.isArray(d?.config_entries) && d.config_entries.length === 1 ? d.config_entries[0] : null);
      if (typeof entry === "string" && entry) found.add(entry);
    }
    return found.size === 1 ? [...found][0] : null;
  }
  const dcmDiagText = (raw) => JSON.stringify(Object.fromEntries(Object.entries(raw).filter(([k]) => !DCM_DIAG_DROP.includes(k))), null, 2);
  const dcmDiagName = (ms, d = new Date(ms), p = (n) => String(n).padStart(2, "0")) =>
    `daikin_cycle_ml_diagnostics_${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}.json`;
  function dcmDiagAndroid(text, name) {
    const v2 = window.externalAppV2, v1 = window.externalApp;
    if (!(v2 && v2.postMessage) && !(v1 && v1.externalBus)) return false;
    const bytes = new TextEncoder().encode(text); let bin = "";
    for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    const payload = { type: "handleBlob", data: "data:application/json;base64," + btoa(bin), filename: name };
    if (v2 && v2.postMessage) v2.postMessage(JSON.stringify({ type: "externalBus", payload })); else v1.externalBus(JSON.stringify(payload));
    return true;
  }
  async function dcmDiagRun(hass, entryId, how, isCurrent) {
    const raw = await hass.callApi("GET", "diagnostics/config_entry/" + entryId);
    if (!isCurrent()) return null;
    const text = dcmDiagText(raw);
    if (how === "copy") { await navigator.clipboard.writeText(text); return { key: "copied" }; }
    const name = dcmDiagName(Date.now());
    if (dcmDiagAndroid(text, name)) return { key: "saved", name };
    const url = URL.createObjectURL(new Blob([text], { type: "application/json" }));
    const a = document.createElement("a");
    a.href = url; a.download = name;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    return { key: "saved", name };
  }
  function dcmDiagHtml(t, msg) {
    const b = "font:inherit;font-size:12px;min-height:32px;padding:4px 12px;border-radius:8px;cursor:pointer;"
      + "border:1px solid var(--divider-color,#ccc);background:var(--card-background-color,#fff);color:var(--primary-text-color)";
    const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
    return `<div style="display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding:8px 16px 12px;font-size:12px;color:var(--secondary-text-color)">`
      + `<span>${esc(t.label)}</span><span style="display:flex;gap:8px">`
      + `<button type="button" data-diag="save" style="${b}">${esc(t.save)}</button>`
      + `<button type="button" data-diag="copy" style="${b}">${esc(t.copy)}</button></span>`
      + (msg ? `<span role="status">${esc(msg)}</span>` : "") + `</div>`;
  }
  /* mounts the row in box; info() -> { lang, ids }; returns the redraw */
  function dcmDiag(card, box, info) {
    let msg = "", scope = null, request = 0;
    const selected = () => dcmDiagEntry(card._hass, info().ids);
    const scopeKey = () => JSON.stringify([selected(), card._hass?.user?.id ?? null, card._hass?.user?.is_admin === true]);
    const sync = () => {
      const current = scopeKey();
      if (scope !== current) { scope = current; request += 1; msg = ""; }
    };
    const tr = () => DCM_DIAG_T[info().lang] || DCM_DIAG_T.en;
    const draw = () => { sync(); dcmPatch(box, dcmDiagHtml(tr(), msg)); };
    box.addEventListener("click", async (ev) => {
      const path = ev.composedPath ? ev.composedPath() : [ev.target];
      const btn = path.find((n) => n && n.getAttribute && n.getAttribute("data-diag"));
      if (!btn) return;
      sync();
      const t = tr(), entry = selected(), id = ++request;
      if (!entry) { msg = t.no_entry; draw(); return; }
      const isCurrent = () => id === request && scope === scopeKey();
      msg = t.busy; draw();
      try {
        const done = await dcmDiagRun(card._hass, entry, btn.getAttribute("data-diag"), isCurrent);
        if (!done || !isCurrent()) { draw(); return; }
        msg = t[done.key].replace("{name}", done.name || "");
      } catch (err) {
        if (!isCurrent()) { draw(); return; }
        msg = t.failed.replace("{msg}", (err && (err.message || (err.body && err.body.message))) || String(err));
      }
      draw();
    });
    draw.refreshScope = () => { if (scope !== scopeKey()) draw(); };
    return draw;
  }
  /* DCM-DIAG:END */

  const CARD_VERSION = "1.12.17";
  const TAG = "daikin-building-card";
  const EDITOR_TAG = "daikin-building-card-editor";
  const PARTS = ["model", "i18n", "render", "live"];
  const P = (window.DaikinBuildingCardParts = window.DaikinBuildingCardParts || {});
  const STYLE = `
    :host { display: block; }
    ha-card { overflow: hidden; container-type: inline-size; }
    .head { display:flex; gap:12px; align-items:center; padding:14px 14px 12px; background:var(--card-background-color); }
    .ic { width:42px; height:42px; border-radius:12px; display:grid; place-items:center; flex-shrink:0;
      color:#fff; background:#08779e; }
    .hm { min-width:0; flex:1; }
    .ht { font-size:1.25em; font-weight:800; letter-spacing:-.025em; color:var(--primary-text-color); overflow-wrap:anywhere; }
    .hs { font-size:.8em; line-height:1.25; font-weight:500; margin-top:2px; color:var(--secondary-text-color); overflow-wrap:anywhere; }
    .head-gear { display:grid; place-items:center; flex-shrink:0; width:44px; height:44px; padding:0; font:inherit; cursor:pointer;
      border:1px solid var(--divider-color); border-radius:9px; color:var(--primary-text-color); background:var(--card-background-color); }
    .head-gear:focus-visible, .head .badge:focus-visible { outline:2px solid var(--dcm-accent, #0097E0); outline-offset:1px; }
    .badge { border-radius: 999px; padding: 3px 10px; font-size: .75em; font-weight: 800; color: #10151a; white-space: nowrap; }
    .body { padding: 10px 14px 14px; color: var(--primary-text-color); display: grid; gap: 10px; min-width: 0; }
    .tabs { display: flex; gap: 4px; overflow-x: auto; scrollbar-width: none; border-bottom: 1px solid var(--divider-color); }
    .tabs::-webkit-scrollbar { display: none; }
    .tab { border: 0; background: none; font: inherit; font-size: .86em; font-weight: 700; padding: 8px 10px; min-height: 36px; cursor: pointer;
      color: var(--secondary-text-color); border-bottom: 3px solid transparent; white-space: nowrap; }
    .tab.on { color: var(--primary-text-color); border-bottom-color: var(--dcm-accent, #0097E0); }
    .tab:focus-visible { outline: 2px solid var(--dcm-accent, #0097E0); outline-offset: 1px; }
    .panel { display: grid; gap: 10px; min-width: 0; }
    .tiles { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
    .tile { background: var(--secondary-background-color); border-radius: 12px; padding: 8px 10px; min-width: 0; }
    .tk { font-size: .72em; font-weight: 700; color: var(--secondary-text-color); text-transform: uppercase; letter-spacing: .05em; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .tv { font-size: 1.35em; font-weight: 800; font-variant-numeric: tabular-nums; }
    .tv small { font-size: .55em; font-weight: 700; color: var(--secondary-text-color); }
    .ts { font-size: .76em; color: var(--secondary-text-color); margin-top: 2px; line-height: 1.3; }
    .vds { display: grid; gap: 6px; }
    .vd { display: grid; grid-template-columns: auto 1fr; gap: 10px; align-items: start; border-radius: 8px; padding: 7px 10px;
      background: var(--secondary-background-color); font-size: .88em; line-height: 1.35; }
    .dot { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-top: 4px; }
    .pill { font-weight: 800; color: #10151a; border-radius: 999px; padding: 1px 8px; font-size: .9em; white-space: nowrap; display: inline-block; }
    .note { padding: 9px 12px; border-radius: 10px; background: var(--secondary-background-color); font-size: .86em; line-height: 1.35; }
    .lvwx { margin-top: 8px; }
    .muted { color: var(--secondary-text-color); font-size: .82em; line-height: 1.35; }
    h4 { margin: 4px 0 0; font-size: .82em; text-transform: uppercase; letter-spacing: .05em; color: var(--secondary-text-color); }
    .kvs { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 6px 12px; }
    .kv { display: flex; justify-content: space-between; gap: 8px; border-bottom: 1px solid var(--divider-color); padding: 4px 0; font-size: .9em; min-width: 0; }
    .kv b { font-variant-numeric: tabular-nums; text-align: right; }
    .tw { overflow-x: auto; }
    table { border-collapse: collapse; width: 100%; font-size: .86em; color: inherit; }
    th, td { text-align: left; padding: 4px 6px; border-bottom: 1px solid var(--divider-color); }
    th { font-size: .78em; color: var(--secondary-text-color); font-weight: 700; }
    th.r, td.r { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
    .chart { width: 100%; max-width: 560px; height: auto; display: block; margin: 0 auto; }
    .chart .ax { fill: var(--secondary-text-color); font-size: 10px; }
    .chart .grid { stroke: var(--divider-color); stroke-width: 1; }
    .lg { justify-content: center; display: flex; gap: 12px; flex-wrap: wrap; font-size: .76em; color: var(--secondary-text-color); }
    .lg i { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 4px; vertical-align: -1px; }
    .bh { display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; }
    .bt { font-size: 1.15em; font-weight: 800; }
    .bp { border: 1.5px solid; border-radius: 999px; padding: 3px 12px; font-weight: 700; font-size: .86em; white-space: nowrap; }
    .scene { width: 100%; height: auto; display: block; border-radius: 12px; }
    .scene .sky { fill: var(--secondary-background-color); }
    .scene .sk { fill: var(--secondary-text-color); font-size: 11px; font-weight: 700; letter-spacing: .06em; }
    .scene .sv { fill: var(--primary-text-color); font-size: 20px; font-weight: 700; }
    .scene .roof { fill: none; stroke: var(--secondary-text-color); stroke-width: 10; stroke-linejoin: round; opacity: .55; }
    .scene .wall { fill: var(--divider-color); }
    .scene .room { fill: var(--card-background-color); }
    .scene .tin { fill: var(--primary-text-color); font-size: 34px; font-weight: 800; }
    .scene .tl { fill: var(--secondary-text-color); font-size: 11px; }
    .scene .wave { fill: none; stroke: #FF7043; stroke-width: 2; stroke-linecap: round; }
    .scene .pipe { fill: var(--secondary-text-color); opacity: .7; }
    .scene .out { fill: none; stroke: #0097E0; stroke-width: 2.5; stroke-linecap: round; stroke-linejoin: round; }
    .scene .bat { fill: none; stroke: var(--secondary-text-color); stroke-width: 2.5; }
    .scene .batcap { fill: var(--secondary-text-color); }
    .scene .seg { fill: var(--divider-color); }
    .scene .seg.on { fill: #2ECC71; }
    .bk { text-align: right; }
    .bal { background: var(--secondary-background-color); border-radius: 12px; padding: 10px 12px; display: grid; gap: 6px; }
    .bal .row { display: flex; justify-content: space-between; gap: 8px; align-items: baseline; flex-wrap: wrap; }
    .bal .row > b { font-size: 1.15em; font-variant-numeric: tabular-nums; }
    .bal .bar { position: relative; height: 10px; border-radius: 999px; background: var(--divider-color); }
    .bal .bar i { position: absolute; top: 0; bottom: 0; border-radius: 999px; }
    .bal .bar b { position: absolute; left: 50%; top: -3px; bottom: -3px; width: 2px; background: var(--primary-text-color); opacity: .6; }
    .tiles.t2 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .say { font-size: .9em; line-height: 1.4; }
    .seg3 { display: grid; grid-template-columns: repeat(3, 1fr); gap: 4px; padding: 4px; border-radius: 12px; background: var(--secondary-background-color); }
    .seg3 span { text-align: center; padding: 8px 4px; border-radius: 9px; font-weight: 700; font-size: .86em; color: var(--secondary-text-color); }
    .seg3 span.on { background: var(--card-background-color); color: var(--primary-text-color); box-shadow: 0 1px 3px rgba(0,0,0,.25); }
    .pfs { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px 12px; }
    .pfg { border: 1px solid var(--divider-color); border-radius: 12px; padding: 8px 12px 12px; margin: 0; min-width: 0; }
    .pfg > legend { padding: 0 6px; font-weight: 700; font-size: .86em; }
    .pf { display: grid; gap: 3px; min-width: 0; }
    .pf > span { font-size: .72em; font-weight: 700; color: var(--secondary-text-color); text-transform: uppercase; letter-spacing: .05em; }
    .pf input, .pf select { width: 100%; box-sizing: border-box; min-width: 0; min-height: 36px; font: inherit; font-size: .9em; padding: 4px 8px; border-radius: 8px;
      border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); }
    .pfa { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; font-size: .86em; }
    .pfa .ok { color: #2E7D32; } .pfa .err { color: #C62828; }
    .btn { min-height: 36px; padding: 4px 16px; border-radius: 8px; border: 0; background: var(--dcm-action-background, color-mix(in srgb, var(--dcm-accent, #0097E0) 65%, #000)); color: #fff; font: inherit; font-weight: 700; cursor: pointer; }
    .btn[disabled] { opacity: .5; cursor: default; }
    tr.ls td { color: var(--secondary-text-color); }
    .lv { width: 100%; height: auto; display: block; border-radius: 14px; --lv-s1: rgba(0,151,224,.14); --lv-s2: var(--card-background-color); }
    .lv.night { --lv-s1: #0B1026; --lv-s2: #1C2541; }
    .lv .s1 { stop-color: var(--lv-s1); } .lv .s2 { stop-color: var(--lv-s2); }
    .lv .gr { fill: rgba(124,179,66,.28); } .lv.night .gr { fill: #26301F; } .lv .mn { fill: var(--lv-s1); }
    .lv .roof { fill: var(--secondary-text-color); opacity: .45; } .lv .wall { fill: var(--divider-color); }
    .lv .in { fill: var(--card-background-color); } .lv.night .in { fill: #4A3F25; } .lv.night .roof { fill: #37474F; opacity: 1; } .lv.night .wall { fill: #455A64; }
    .lv .lb { fill: var(--secondary-text-color); font-size: 11px; font-weight: 700; } .lv .bg { fill: var(--primary-text-color); font-size: 20px; font-weight: 800; }
    .lv .tin { fill: var(--primary-text-color); font-size: 26px; font-weight: 800; } .lv .sm { fill: var(--primary-text-color); font-size: 10px; } .lv .b { font-weight: 700; }
    .lv.night .lb { fill: #B0BEC5; } .lv.night .bg, .lv.night .tin, .lv.night .sm { fill: #ECEFF1; }
    .lv .screed { fill: rgba(141,110,99,.3); stroke: rgba(141,110,99,.6); } .lv .lvl { fill: #FB8C00; }
    .lv .mani { fill: #90A4AE; stroke: #607D8B; } .lv .loop { stroke: rgba(255,255,255,.75); stroke-width: 1; }
    .lv .unit { fill: var(--secondary-background-color); stroke: var(--secondary-text-color); } .lv .ring { fill: none; stroke: var(--secondary-text-color); stroke-width: 1.5; }
    .lv .blade { stroke: var(--primary-text-color); stroke-width: 3; stroke-linecap: round; }
    .lv .rad { fill: #ECEFF1; stroke: #90A4AE; stroke-width: 1.5; } .lv .fin { stroke: #90A4AE; stroke-width: 1.5; }
    .lv .pipe { fill: none; stroke-width: 5; stroke-linecap: round; stroke-linejoin: round; }
    .lv .dots { fill: none; stroke-width: 2; stroke-dasharray: 2 10; stroke-linecap: round; opacity: .85; }
    .lv .hit { fill: none; stroke: transparent; stroke-width: 16; }
    .lv .la, .lv .air { stroke: #FB8C00; stroke-width: 3; fill: none; animation: lvleak 2s ease-in infinite; }
    .lv .rise { fill: none; stroke: #FB8C00; stroke-width: 2; opacity: 0; animation: lvrise 2.4s ease-out infinite; }
    .lv .pring { fill: none; stroke-width: 2; animation: lvring 2s ease-out infinite; }
    .lv .ray { stroke: #FDD835; stroke-width: 2; stroke-linecap: round; } .lv .sun { transform-origin: 28px 30px; animation: lvspin 18s linear infinite; }
    .lv .star { fill: #fff; animation: lvtw 3s ease-in-out infinite; } .lv .frost { font-size: 14px; fill: #29B6F6; animation: lvpulse 1.2s ease-in-out infinite; }
    .lv .pv { fill: #1A237E; stroke: #90CAF9; stroke-width: .8; } .lv .pv.on { animation: lvshine 2.4s ease-in-out infinite; } .lv .pvt { fill: #F9A825; font-weight: 700; }
    .lv .wire { fill: none; stroke: #FBC02D; stroke-width: 2; opacity: .6; } .lv .wdots { fill: none; stroke: #FFF59D; stroke-width: 2; stroke-dasharray: 2 8; stroke-linecap: round; }
    .lv .bdg { fill: var(--card-background-color); stroke: #FB8C00; } .lv.night .bdg + .sm { fill: var(--primary-text-color); } .lv .chg { animation: lvpulse 2.2s ease-in-out infinite; }
    .lv .fan { animation: lvspin 1s linear infinite; } .lv .mv { animation: lvflow linear infinite; }
    .lv .pipe, .lv .dots, .lv .rise, .lv .air, .lv .wire, .lv .wdots, .lv .pring, .lv .beam, .lv text { pointer-events: none; }
    .lv .hot { cursor: pointer; outline: none; } .lv .hot.sel, .lv .hot:focus-visible { filter: drop-shadow(0 0 3px var(--dcm-accent, #0097E0)) drop-shadow(0 0 1px var(--dcm-accent, #0097E0)); }
    .lv .chim { fill: #8D6E63; } .lv .fascia { fill: none; stroke: #37474F; stroke-width: 3; stroke-linejoin: round; stroke-linecap: round; } .lv .ridge { fill: #37474F; }
    .lv .ins { fill: #FFD54F; opacity: .85; } .lv .win { fill: rgba(144,202,249,.45); stroke: var(--secondary-text-color); stroke-width: 1.5; }
    .lv.night .win { fill: #FFCA28; opacity: .9; } .lv .winf { stroke: var(--secondary-text-color); stroke-width: 1.2; } .lv .sill { fill: var(--secondary-text-color); opacity: .6; }
    .lv .pnl { fill: url(#lvPanel); stroke: #CFD8DC; stroke-width: 1; stroke-linejoin: round; } .lv .cell { stroke: rgba(207,216,220,.55); stroke-width: .7; }
    .lv .glint { fill: #fff; opacity: 0; animation: lvglint 3s ease-in-out infinite; } @keyframes lvglint { 0%, 100% { opacity: 0; } 50% { opacity: .28; } }
    .lv .grill { stroke: var(--secondary-text-color); stroke-width: .8; opacity: .35; } .lv .rps { fill: var(--primary-text-color); font-size: 13px; font-weight: 800; }
    .lv.night .rps { fill: #ECEFF1; }
    .lv .ou { fill: #263238; stroke: #11181C; stroke-width: 1; transition: fill .6s; } .lv .ou.sol { fill: #2E7D32; stroke: #1B5E20; }
    .lv .brand { fill: #fff; font-size: 7px; font-weight: 800; letter-spacing: 1.2px; } .lv .ogr { stroke: rgba(255,255,255,.18); stroke-width: .8; }
    .lv .oring { fill: none; stroke: rgba(255,255,255,.55); stroke-width: 1.5; } .lv .oblade { stroke: #ECEFF1; stroke-width: 3; stroke-linecap: round; }
    .lv .lv-dummy {} .lv text.rps, .lv .ou-s { fill: #fff; } .lv .ou-s { font-size: 8px; }
    .lv .tin2 { fill: var(--primary-text-color); font-size: 20px; font-weight: 800; } .lv.night .tin2 { fill: #ECEFF1; }
    .lv .slab { fill: var(--divider-color); stroke: rgba(141,110,99,.5); }
    .lv .beam { fill: none; stroke: #FDD835; stroke-width: 1.6; stroke-dasharray: 3 7; stroke-linecap: round; opacity: .85; animation: lvflow 1.4s linear infinite; }
    @keyframes lvflow { to { stroke-dashoffset: -24; } } @keyframes lvspin { to { transform: rotate(360deg); } }
    @keyframes lvleak { 0% { opacity: 0; stroke-dasharray: 0 30; } 40% { opacity: 1; } 100% { opacity: 0; stroke-dasharray: 30 0; } }
    @keyframes lvrise { 0% { opacity: 0; transform: translateY(4px); } 40% { opacity: .8; } 100% { opacity: 0; transform: translateY(-22px); } }
    @keyframes lvring { 0% { r: 4.2; opacity: .9; } 100% { r: 11; opacity: 0; } } @keyframes lvtw { 0%, 100% { opacity: .3; } 50% { opacity: 1; } }
    @keyframes lvpulse { 0%, 100% { opacity: .7; } 50% { opacity: 1; } } @keyframes lvshine { 0%, 100% { fill: #1A237E; } 50% { fill: #3949AB; } }
    .lvbal { display: grid; gap: 5px; background: var(--secondary-background-color); border-radius: 12px; padding: 10px 12px; font-size: .88em; }
    .lvr { display: grid; grid-template-columns: minmax(88px, auto) 1fr auto; gap: 8px; align-items: center; }
    .lvtd { display: grid; gap: 5px; background: var(--secondary-background-color); border-radius: 12px; padding: 10px 12px; font-size: .88em; cursor: pointer; }
    .lvtd.sel { outline: 2px solid var(--dcm-accent, #0097E0); outline-offset: 2px; }
    .lvtdh { display: flex; gap: 8px; align-items: baseline; } .lvtdh span:first-child { flex: 1; } .lvtdh b { font-variant-numeric: tabular-nums; }
    .lvb.lvtdb { position: relative; overflow: visible; } .lvtdb i { border-radius: 999px; } .lvtdb u { position: absolute; top: -3px; width: 3px; height: 14px; background: var(--primary-text-color, #212121); border-radius: 1px; }
    .chg { font-size: .9em; font-weight: 600; padding: 0 6px; border-radius: 999px; } .chg.g { color: #2E7D32; background: rgba(67,160,71,.15); }
    .chg.b { color: #E65100; background: rgba(251,140,0,.15); } .chg.n { color: var(--secondary-text-color); background: var(--divider-color); }
    .lvr b { font-variant-numeric: tabular-nums; } .lvb { height: 8px; border-radius: 999px; background: var(--divider-color); overflow: hidden; }
    .lvb i { display: block; height: 100%; border-radius: 999px; animation: lvgrow .8s ease-out; }
    .lvb i.live { background-image: linear-gradient(45deg, rgba(255,255,255,.28) 25%, transparent 25%, transparent 50%, rgba(255,255,255,.28) 50%, rgba(255,255,255,.28) 75%, transparent 75%);
      background-size: 16px 16px; animation: lvgrow .8s ease-out, lvstripe 1s linear infinite; }
    @keyframes lvgrow { from { width: 0; } } @keyframes lvstripe { to { background-position: 16px 0; } }
    .tiles.t4 { grid-template-columns: repeat(4, minmax(0, 1fr)); } .tile.hot, .lvr.hot { cursor: pointer; } .lvr.hot { min-height:24px; } .lvr.sel { outline: 2px solid var(--dcm-accent, #0097E0); outline-offset: 2px; border-radius: 6px; } .tile.sel { outline: 2px solid var(--dcm-accent, #0097E0); }
    .lvpop { padding: 10px 12px; border-radius: 12px; background: rgba(0,151,224,.1); border-left: 4px solid var(--dcm-accent, #0097E0); font-size: .9em; line-height: 1.4; animation: lvin .25s ease-out; }
    .lvph { display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px; }
    .lvx { border: 0; background: none; color: inherit; font: inherit; cursor: pointer; padding: 2px 6px; min-height: 28px; }
    .lvhint { text-align: center; } @keyframes lvin { from { opacity: 0; transform: translateY(6px); } }
    @media (prefers-reduced-motion: reduce) { .lv *, .lvb i, .lvpop { animation: none !important; } }
    .doc { font-size: .82em; text-align: right; }
    .doc a { color: var(--dcm-text-accent, color-mix(in srgb, var(--dcm-accent, #0097E0) 45%, var(--primary-text-color, #202020))); text-decoration: none; font-weight: 600; }
    @container (max-width: 520px) {
      .pfs { grid-template-columns: minmax(0, 1fr); }
      .tiles, .tiles.t4 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    }
  `;

  function define() {
    if (!PARTS.every((k) => P[k]) || customElements.get(TAG)) return;
    const M = P.model, R = P.render;

    class DaikinBuildingCard extends HTMLElement {
      static getConfigElement() { return document.createElement(EDITOR_TAG); }

      static getStubConfig() { return {}; }

      setConfig(config) {
        if (!config || typeof config !== "object") throw new Error("Invalid configuration");
        if (config.default_tab && !M.TABS.includes(config.default_tab)) throw new Error("default_tab must be one of: " + M.TABS.join(", "));
        this._config = Object.assign({}, config);
        this._ui = {};
        this._sig = null;
        this._draw();
      }

      set hass(hass) { this._hass = hass; this._draw(); this._setup?.refreshPermissions?.(); this._diagDraw?.refreshScope(); }

      get hass() { return this._hass; }

      getCardSize() { return 7; }

      getGridOptions() { return { columns: 12, min_columns: 6, rows: "auto" }; }

      _sigOf(ids) {
        /* redraw only when one of the card's own entities changed */
        const lang = (this._hass.locale && this._hass.locale.language) || this._hass.language || "";
        const extra = [this._config.pv_entity, "sun.sun"].map((id) => (id && this._hass.states[id] && this._hass.states[id].last_updated) || "-");
        return JSON.stringify(this._ui) + "#" + lang + "#" + (this._hass.connected === false) + "#" + Object.values(ids).concat(extra)
          .map((id) => (id && this._hass.states[id] && this._hass.states[id].last_updated) || id).join(",");
      }

      _draw() {
        if (!this._config || !this._hass) return;
        if (!this.shadowRoot) {
          this.attachShadow({ mode: "open" });
          this.shadowRoot.innerHTML = `<style>${STYLE}</style><ha-card><div id="root"></div></ha-card>`;
          const diagBox = document.createElement("div");
          diagBox.hidden = true; // Settings owns the export controls, including during lazy setup.
          this.shadowRoot.querySelector("ha-card").appendChild(diagBox);
          this._diagDraw = dcmDiag(this, diagBox, () => this._diagInfo || { lang: "en", ids: {} });
          this._diagBox = diagBox;
          /* #588: the Setup tab (dcm-setup.js) mounts on the next redraw once loaded */
          if (window.addEventListener) window.addEventListener("dcm-setup-ready", () => { this._sig = null; this._draw(); }, { once: true });
          this.shadowRoot.addEventListener("click", (ev) => this._onClick(ev));
          /* Enter / Space on a focused part of the Live tab opens it, like a tap */
          this.shadowRoot.addEventListener("keydown", (ev) => {
            this._onTabKey(ev);
            if ((ev.key === "Enter" || ev.key === " ") && ev.target && ev.target.hasAttribute && ev.target.hasAttribute("data-pop")) {
              ev.preventDefault();
              this._onClick(ev);
            }
          });
        }
        const ids = M.resolveEntities(this._hass, this._config);
        const scope = JSON.stringify([M.entryOf(this._hass, ids), this._config.device_id, ids.building_heat_loss, ids.building_peak_load, this._hass.user?.id, this._hass.user?.is_admin === true, this._hass.connected === false]);
        const root = this.shadowRoot.getElementById("root");
        if (scope !== this._profileScope) {
          this._profileScope = scope;
          delete this._ui.form;
          this._sig = null;
          // Do not preserve an edited input when the selected installation changes.
          root.replaceChildren();
        }
        const sig = this._sigOf(ids);
        if (sig === this._sig) return;
        this._sig = sig;
        this._m = M.buildModel(this._hass, this._config, this._ui);
        root.setAttribute("lang", this._m.lang);
        dcmPatch(root, R.render(this._m, this._config));
        this._diagInfo = { lang: this._m.lang, ids: this._m.ids };
        this._diagDraw();
        if (!this._setup && window.DcmSetup) {
          this._setup = window.DcmSetup.mount(this, { card: "building", version: CARD_VERSION, headerSettings: true, host: this.shadowRoot.querySelector("ha-card"),
            root, diagBox: this._diagBox, info: () => this._diagInfo, entry: dcmDiagEntry });
        }
        if (this._setup) this._setup.draw();
      }

      async _saveProfile() {
        if (this._ui.form?.busy || this._hass?.user?.is_admin !== true || !this._m?.entryId || this._hass.connected === false) return;
        const T = (P.i18n[this._m.lang] || P.i18n.en).form;
        const values = {};
        let invalid = null;
        for (const el of this.shadowRoot.querySelectorAll("[data-pf]")) {
          const key = el.getAttribute("data-pf");
          if (el.validity?.badInput) { invalid = key; break; }
          values[key] = el.value;
        }
        const req = invalid ? { error: invalid } : M.profileRequest(values, this._m.entryId);
        if (req.error) {
          this._ui.form = { msg: M.fill(T.bad, { f: (P.i18n[this._m.lang] || P.i18n.en).p[req.error] }), err: true };
          this._draw();
          return;
        }
        const pending = { busy: true };
        this._ui.form = pending;
        this._draw();
        let reply;
        try {
          await this._hass.callService(M.DOMAIN, "set_home_profile", req.data);
          reply = { msg: T.saved };
        } catch (err) {
          reply = { msg: M.fill(T.failed, { msg: (err && (err.message || (err.body && err.body.message))) || String(err) }), err: true };
        }
        if (this._ui.form !== pending) return;
        this._ui.form = reply;
        this._draw();
      }

      _onTabKey(ev) {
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
        this.shadowRoot.getElementById("building-tab-" + tab)?.focus();
      }

      _onClick(ev) {
        const path = ev.composedPath ? ev.composedPath() : [ev.target];
        if (path.some((el) => el && el.hasAttribute && el.hasAttribute("data-card-settings"))) {
          this._setup?.toggle?.(); return;
        }
        for (const el of path) {
          if (el && el.getAttribute && el.getAttribute("data-act") === "save-profile") { this._saveProfile(); return; }
          /* the Live tab: a part of the house opens its explanation, again closes it */
          if (el && el.hasAttribute && el.hasAttribute("data-pop")) {
            const k = el.getAttribute("data-pop");
            this._ui.pop = k && k !== this._ui.pop ? k : null;
            this._draw();
            return;
          }
          const tab = el && el.getAttribute && el.getAttribute("data-tab");
          if (!tab) continue;
          this._ui.tab = tab;
          this._draw();
          const on = this.shadowRoot.querySelector(".tab.on");
          if (on && on.scrollIntoView) on.scrollIntoView({ block: "nearest", inline: "nearest" });
          return;
        }
      }
    }

    const LABELS = { device_id: "Heat pump (when you have several)", title: "Title", default_tab: "Tab", language: "Language",
      pv_entity: "Solar power sensor (optional)", emitters: "Heat emitters (ground floor)", upstairs: "Heat emitters upstairs (second storey)",
      night: "Night sky", boiler: "Gas boiler (chimney)" };

    const EMIT = { auto: "Auto (home profile)", underfloor: "Underfloor", radiators: "Radiators", mixed: "Underfloor + radiators",
      fan_coils: "Fan coils", "underfloor+fan_coils": "Underfloor + fan coils", "radiators+fan_coils": "Radiators + fan coils",
      "underfloor+radiators+fan_coils": "Underfloor + radiators + fan coils" };

    class DaikinBuildingCardEditor extends HTMLElement {
      setConfig(config) { this._config = Object.assign({}, config); this._render(); }

      set hass(hass) { this._hass = hass; this._render(); }

      _schema() {
        const lang = window.DcmSetup?.editorLanguage?.(this) || "en";
        const T = P.i18n[lang] || P.i18n.en, opt = (v, l) => ({ value: v, label: window.DcmSetup?.editorOption?.(lang, l) || l });
        return [
          { name: "device_id", selector: { device: { integration: M.DOMAIN } } },
          { name: "title", selector: { text: {} } },
          { name: "default_tab", selector: { select: { mode: "dropdown", options: M.TABS.map((t) => opt(t, T.tabs[t])) } } },
          { name: "language", selector: { select: { mode: "dropdown", options: [opt("", "Auto (Home Assistant)"), opt("en", "English"), opt("nl", "Nederlands"), opt("fr", "Français"), opt("it", "Italiano"), opt("de", "Deutsch"), opt("pl", "Polski")] } } },
          { name: "pv_entity", selector: { entity: { domain: "sensor", device_class: "power" } } },
          { name: "emitters", selector: { select: { mode: "dropdown", options: P.live.EMITTERS.map((e) => opt(e === "auto" ? "" : e, EMIT[e])) } } },
          { name: "upstairs", selector: { select: { mode: "dropdown", options: [opt("", "None (one storey)")].concat(P.live.EMITTERS.filter((e) => e !== "auto").map((e) => opt(e, EMIT[e]))) } } },
          { name: "night", selector: { select: { mode: "dropdown", options: [opt("", "Auto (after sunset)"), opt("on", "Always"), opt("off", "Never")] } } },
          { name: "boiler", selector: { select: { mode: "dropdown", options: [opt("", "Auto (hybrid unit)"), opt("on", "Yes"), opt("off", "No")] } } },
        ];
      }

      _render() {
        if (!this._config || !this._hass) return;
        if (!this._form) {
          this._form = document.createElement("ha-form");
          this._form.computeLabel = (s) => window.DcmSetup?.editorLabel?.(window.DcmSetup.editorLanguage(this), s.name) || LABELS[s.name] || s.name;
          this._form.addEventListener("value-changed", (ev) => {
            const cfg = Object.assign({}, ev.detail.value);
            for (const k of Object.keys(cfg)) if (cfg[k] === "" || cfg[k] === undefined || cfg[k] === null) delete cfg[k];
            this._config = cfg;
            this.dispatchEvent(new CustomEvent("config-changed", { detail: { config: cfg }, bubbles: true, composed: true }));
          });
          this.appendChild(this._form);
        }
        this._form.hass = this._hass;
        this._form.schema = this._schema();
        this._form.data = Object.assign({}, this._config);
      }
    }

    customElements.define(TAG, DaikinBuildingCard);
    if (!customElements.get(EDITOR_TAG)) customElements.define(EDITOR_TAG, DaikinBuildingCardEditor);
    window.DaikinBuildingCard = { version: CARD_VERSION, parts: P, Card: DaikinBuildingCard };
    if (!window.__dcmBuildingCardLogged) {
      window.__dcmBuildingCardLogged = true;
      console.info(`%c DAIKIN-BUILDING-CARD %c ${CARD_VERSION} `,
        "color:#fff;background:#0097E0;font-weight:700", "color:#0097E0;background:#fff;font-weight:700");
    }
  }

  window.customCards = window.customCards || [];
  if (!window.customCards.some((c) => c.type === TAG)) {
    window.customCards.push({
      type: TAG,
      name: "Daikin Cycle ML · Building",
      description: "Your house as the heat pump measures it: heat loss, peak load, W/m², degree days and the home profile.",
      preview: true,
      documentationURL: "https://github.com/elRadix/daikin_cycle_ml/tree/main/dashboard/cards/daikin-building-card",
    });
  }
  window.__dcmBuildingBoot = define;
  define();
})();
