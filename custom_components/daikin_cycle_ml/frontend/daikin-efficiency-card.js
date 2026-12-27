/*
 * Daikin Cycle ML — Efficiency card (native Lovelace card)
 *
 *   type: custom:daikin-efficiency-card
 *
 * Served by the integration itself, no extra frontend cards needed.
 * Live hero (COP, power, heat) and five tabs: Live (setpoint tracker,
 * water, compressor, flow / ΔT and comfort graphs), Today, Efficiency,
 * Curve (heating curve, Carnot, heat balance, defrost, specifications)
 * and Advice. Every graph and tab says whether the current state is
 * good, worth watching or needs action, within the datasheet limits of
 * the configured model. English / Dutch / French / Italian / German, light and dark theme.
 *
 * Files: this one (element, editor, style) + dcm-efficiency-data.js,
 * -assess.js, -charts.js, -verdicts.js, -i18n.js, -render.js, -diagnose.js. Each
 * file registers itself on window.DaikinEfficiencyCardParts; the
 * element is defined once all parts are loaded (any order).
 *
 * Config (all optional):
 *   device_id:   pick the heat pump when there are several
 *   title:       header title
 *   default_tab: live | today | eff | curve | advice
 *   range:       30m | 3h | 6h | 12h | 24h (Live graphs)
 *   tabs:        list of tabs to show (default: all)
 *   language:    '' (auto) | en | nl | fr | it | de
 *   show_help:   true | false
 *   min_flow:    minimum water flow of your unit in l/min (installation manual)
 *   target_dt:   chart's ΔT comparison reference in K; falls back to the
 *                integration's ΔT scoring reference, else 5; no unit setting
 *   climate_entity: Daikin climate entity of the leaving water or its offset;
 *                the Advice tab can then change it (one step, or the advice)
 *   room_entity: room sensor or room thermostat (climate: temperature + setpoint)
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
      for (const at of Array.from(x.attributes)) if (!y.hasAttribute(at.name)) x.removeAttribute(at.name);
      for (const at of Array.from(y.attributes)) if (x.getAttribute(at.name) !== at.value) x.setAttribute(at.name, at.value);
      if (val) x.value = y.getAttribute("value") || "";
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
    for (const id of Object.values(ids || {})) {
      const e = id && hass && hass.entities && hass.entities[id];
      const d = e && e.device_id && hass.devices && hass.devices[e.device_id];
      if (d && typeof d.config_entry_id === "string" && d.config_entry_id) return d.config_entry_id;   /* HA 2026.8+ (config_entries removed in 2027.8) */
      if (d && Array.isArray(d.config_entries) && d.config_entries.length) return d.config_entries[0];
    }
    return null;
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
  async function dcmDiagRun(hass, entryId, how) {
    const text = dcmDiagText(await hass.callApi("GET", "diagnostics/config_entry/" + entryId));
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
    let msg = "";
    const tr = () => DCM_DIAG_T[info().lang] || DCM_DIAG_T.en;
    const draw = () => dcmPatch(box, dcmDiagHtml(tr(), msg));
    box.addEventListener("click", async (ev) => {
      const path = ev.composedPath ? ev.composedPath() : [ev.target];
      const btn = path.find((n) => n && n.getAttribute && n.getAttribute("data-diag"));
      if (!btn) return;
      const t = tr(), entry = dcmDiagEntry(card._hass, info().ids);
      if (!entry) { msg = t.no_entry; draw(); return; }
      msg = t.busy; draw();
      try {
        const done = await dcmDiagRun(card._hass, entry, btn.getAttribute("data-diag"));
        msg = t[done.key].replace("{name}", done.name || "");
      } catch (err) {
        msg = t.failed.replace("{msg}", (err && (err.message || (err.body && err.body.message))) || String(err));
      }
      draw();
    });
    return draw;
  }
  /* DCM-DIAG:END */
  const CARD_VERSION = "1.17.12";
  const TAG = "daikin-efficiency-card";
  const EDITOR_TAG = "daikin-efficiency-card-editor";
  const PARTS = ["data", "assess", "charts", "verdicts", "i18n", "render", "diagnose", "control", "ctltext", "ui", "dyntext", "bpsync"];
  const P = (window.DaikinEfficiencyCardParts = window.DaikinEfficiencyCardParts || {});

  const STYLE = `
    :host { display: block; }
    ha-card { overflow: hidden; container-type: inline-size; }
    .head { display: flex; gap: 12px; align-items: center; padding: 14px 16px;
      background: linear-gradient(135deg, rgba(0,151,224,0.16), rgba(0,151,224,0.04));
      border-bottom: 3px solid var(--dcm-accent, #0097E0); }
    .ic { width: 40px; height: 40px; border-radius: 10px; background: var(--dcm-accent, #0097E0);
      display: flex; align-items: center; justify-content: center; font-size: 20px; flex-shrink: 0; }
    .hm { min-width: 0; }
    .ht { font-weight: 800; text-transform: uppercase; letter-spacing: .6px; color: var(--primary-text-color);
      white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .hs { font-size: .82em; font-weight: 600; color: var(--secondary-text-color); }
    .hero { display: grid; grid-template-columns: 1fr auto; gap: 4px 12px; padding: 12px 16px 8px; color: var(--primary-text-color); }
    .st { display: flex; align-items: center; gap: 6px; font-weight: 700; font-size: .86em; }
    .st .dot { width: 10px; height: 10px; border-radius: 50%; background: var(--disabled-text-color, #9e9e9e); }
    .st.on .dot { background: #43A047; animation: pulse 2s infinite; }
    @keyframes pulse { 0% { box-shadow: 0 0 0 0 rgba(67,160,71,.6); } 70% { box-shadow: 0 0 0 8px rgba(67,160,71,0); } 100% { box-shadow: 0 0 0 0 rgba(67,160,71,0); } }
    .big { font-size: 2.4em; font-weight: 800; line-height: 1.1; font-variant-numeric: tabular-nums; }
    .hr { text-align: right; display: flex; flex-direction: column; gap: 4px; align-items: flex-end; }
    .pw { font-size: .95em; font-variant-numeric: tabular-nums; }
    .chip { border-radius: 12px; padding: 3px 10px; font-size: .8em; font-weight: 800; color: #fff; border: 0; font-family: inherit; cursor: pointer; }
    .chip:focus-visible, .go:focus-visible { outline: 2px solid var(--dcm-accent, #0097E0); outline-offset: 2px; }
    .tdot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-left: 4px; vertical-align: middle; }
    .tdot.watch { background: #FB8C00; } .tdot.bad { background: #E53935; }
    .todo { margin-bottom: 12px; } .todo ul { list-style: none; margin: 0; padding: 0; }
    .dx { border-radius: 12px; padding: 10px 12px; margin: 6px 0 10px; background: var(--secondary-background-color); border-left: 5px solid #1E88E5; }
    .dx.good { border-left-color: #43A047; } .dx.watch { border-left-color: #FB8C00; } .dx.bad { border-left-color: #E53935; }
    .dx .dh { font-weight: 700; font-size: 1.05em; line-height: 1.3; } .dx .da { margin: 4px 0 2px; line-height: 1.4; }
    .dx .db { margin-top: 8px; font-size: 0.85em; text-transform: uppercase; letter-spacing: .04em; color: var(--secondary-text-color); }
    .dx.sm { padding: 7px 10px; margin: 6px 0; } .dx.sm .dh { font-size: 1em; }
    .go { border: 0; background: none; padding: 2px 0; margin-left: 4px; color: var(--dcm-accent, #0097E0); font: inherit; font-weight: 700; cursor: pointer; white-space: nowrap; }
    .chip.good { background: #43A047; } .chip.watch { background: #FB8C00; } .chip.bad { background: #E53935; } .chip.info { background: #1E88E5; }
    .note-s { grid-column: 1 / -1; font-size: .72em; color: var(--secondary-text-color); }
    .tabs { display: flex; gap: 2px; overflow-x: auto; scrollbar-width: none; padding: 6px 8px 0; border-bottom: 1px solid var(--divider-color); } .tabs::-webkit-scrollbar { display: none; }
    .tab { flex: 1 0 auto; white-space: nowrap; line-height: 1.15; border: 0; background: none; padding: 8px 4px; cursor: pointer; font: inherit;
      font-size: .84em; font-weight: 700; color: var(--secondary-text-color); border-bottom: 3px solid transparent; border-radius: 8px 8px 0 0; min-height: 40px; padding-inline: 10px; }
    .tab.on { color: var(--primary-text-color); border-bottom-color: var(--dcm-accent, #0097E0); background: var(--secondary-background-color); }
    .tab:focus-visible, .win:focus-visible, .more:focus-visible, .hh:focus-visible { outline: 2px solid var(--dcm-accent, #0097E0); }
    .body { padding: 10px 14px 14px; color: var(--primary-text-color); }
    .sect { font-weight: 800; margin: 14px 0 4px; font-size: .92em; }
    .muted { color: var(--secondary-text-color); font-size: .82em; font-weight: 500; }
    .tracker { background: var(--secondary-background-color); border-radius: 12px; padding: 4px 10px 8px; }
    .tracker .sect { margin-top: 6px; }
    .cells { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; }
    .cells .tile { background: var(--card-background-color); }
    .tiles { display: grid; grid-template-columns: repeat(auto-fill, minmax(96px, 1fr)); gap: 8px; margin: 8px 0; }
    .tile { background: var(--secondary-background-color); border-radius: 10px; padding: 7px 9px; min-width: 0; }
    .tl { font-size: .7em; font-weight: 700; text-transform: uppercase; letter-spacing: .3px; color: var(--secondary-text-color); overflow-wrap: anywhere; line-height: 1.25; }
    .tv { font-size: 1.2em; font-weight: 800; font-variant-numeric: tabular-nums; }
    .ts { font-size: .72em; color: var(--secondary-text-color); }
    .wins { display: flex; gap: 6px; margin: 12px 0 0; }
    .win { border: 1px solid var(--divider-color); background: none; border-radius: 14px; padding: 4px 12px; cursor: pointer; font: inherit;
      font-size: .82em; font-weight: 700; color: var(--secondary-text-color); min-height: 30px; }
    .win.on { background: var(--dcm-accent, #0097E0); border-color: var(--dcm-accent, #0097E0); color: #fff; }
    .chart { width: 100%; height: auto; display: block; touch-action: pan-y; }
    .chart polyline, .chart line, .chart path { vector-effect: non-scaling-stroke; }
    .chart .grid { stroke: var(--divider-color); stroke-width: 1; }
    .chart .tick { font-size: 8px; fill: var(--secondary-text-color); }
    .chart .rl { font-size: 8px; font-weight: 700; }
    .chart .unit { font-weight: 700; }
    .chart .empty { font-size: 10px; fill: var(--secondary-text-color); }
    .chart .track { fill: var(--secondary-background-color); }
    .chart .callout { fill: var(--card-background-color, #fff); stroke: var(--divider-color); }
    .chart .ct { font-size: 8.5px; fill: var(--primary-text-color); } .chart .ct.b { font-weight: 800; }
    .chart .pt { cursor: pointer; }
    .legend { display: flex; flex-wrap: wrap; gap: 3px 10px; font-size: .74em; color: var(--secondary-text-color); margin: 2px 0 4px; }
    .legend i { display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 4px; vertical-align: -1px; }
    .legend i.dot { border-radius: 50%; }
    .legend i.ring { border-radius: 50%; background: none !important; border: 1.5px solid #5C6BC0; width: 8px; height: 8px; }
    .cwrap { position: relative; }
    .pop { position: absolute; max-width: min(340px, 92%); padding: 8px 24px 8px 10px; border-radius: 10px; font-size: .78em; line-height: 1.35;
      background: var(--card-background-color, #fff); color: var(--primary-text-color); border: 1px solid #AD1457;
      box-shadow: 0 4px 14px rgba(0,0,0,.25); cursor: pointer; z-index: 2; }
    .pop .px { position: absolute; top: 4px; right: 8px; color: var(--secondary-text-color); }
    .note-k { font-size: .76em; color: var(--secondary-text-color); margin: 0 0 6px; line-height: 1.35; }
    .legend i.small { width: 6px; height: 6px; opacity: .6; vertical-align: 1px; }
    .legend i.line, .legend i.dash { width: 14px; vertical-align: 3px; border-radius: 0; }
    .vd { display: flex; gap: 8px; align-items: flex-start; border-left: 4px solid; border-radius: 8px; padding: 7px 10px; margin: 6px 0;
      background: var(--secondary-background-color); font-size: .84em; line-height: 1.35; }
    .vd.good { border-color: #43A047; } .vd.watch { border-color: #FB8C00; } .vd.bad { border-color: #E53935; } .vd.info { border-color: #1E88E5; }
    .vi { flex-shrink: 0; }
    .mt { display: grid; gap: 4px; } .mr { display: grid; grid-template-columns: 1fr 1fr 1fr auto; gap: 6px; font-size: .84em; }
    .gauges { display: grid; gap: 6px; margin: 6px 0; }
    .gr { display: grid; grid-template-columns: 7em 1fr 3em; gap: 8px; align-items: center; font-size: .84em; }
    .gr b { text-align: right; font-variant-numeric: tabular-nums; }
    .gauge { position: relative; height: 10px; border-radius: 5px; background: var(--secondary-background-color); overflow: visible; }
    .gauge span { display: block; height: 100%; border-radius: 5px; }
    .gauge .mk { position: absolute; top: -3px; width: 2px; height: 16px; background: var(--primary-text-color); }
    .panels { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin: 10px 0 4px; }
    .panel { background: var(--secondary-background-color); border-radius: 10px; padding: 7px 9px; min-width: 0; }
    .panel .gauge { margin: 4px 0; background: var(--card-background-color); }
    .specs { border: 1px solid var(--divider-color); border-radius: 10px; padding: 8px 10px; margin: 10px 0; }
    .sg { display: grid; grid-template-columns: auto 1fr; gap: 3px 12px; font-size: .84em; margin-top: 4px; }
    .detail { border: 1px solid var(--divider-color); border-radius: 10px; padding: 6px 10px; margin: 6px 0; font-size: .86em; }
    .adv { border-radius: 12px; padding: 10px 12px; background: var(--secondary-background-color); border-left: 5px solid #1E88E5; }
    .adv.good { border-left-color: #43A047; } .adv.watch { border-left-color: #FB8C00; } .adv.bad { border-left-color: #E53935; }
    .adv .at { font-weight: 700; margin: 4px 0 8px; line-height: 1.35; }
    .note { padding: 9px 12px; border-radius: 10px; background: var(--secondary-background-color); font-size: .84em; margin: 8px 0; line-height: 1.35; }
    .note.warn { border-left: 4px solid #E53935; }
    .ctlrow { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin: 4px 0 8px; }
    .ctl { border: 1px solid var(--divider-color, #ccc); border-radius: 8px; background: var(--card-background-color); color: var(--primary-text-color); padding: 6px 12px; font: inherit; cursor: pointer; }
    .ctl.apply { background: var(--primary-color, #03a9f4); color: var(--text-primary-color, #fff); border-color: transparent; }
    .ctl:disabled { opacity: .5; cursor: default; }
    .ctlv { font-size: 1.2em; min-width: 3.5em; text-align: center; }
    .more { border: 0; background: none; color: var(--dcm-accent, #0097E0); font: inherit; font-weight: 700; font-size: .86em; cursor: pointer; padding: 8px 0; min-height: 32px; }
    .help { margin-top: 14px; border-top: 1px dashed var(--divider-color); }
    .hh { width: 100%; display: flex; justify-content: space-between; border: 0; background: none; font: inherit; font-weight: 800;
      color: var(--primary-text-color); padding: 10px 0 4px; cursor: pointer; min-height: 36px; }
    .hb { font-size: .84em; color: var(--secondary-text-color); line-height: 1.45; }
    .hb ul { margin: 4px 0 8px; padding-left: 0; list-style: none; } .hb li { margin: 3px 0; color: var(--primary-text-color); }
    .hb p { margin: 6px 0; }
    @container (max-width: 440px) { .cells { grid-template-columns: repeat(2, 1fr); } }
    @container (max-width: 340px) { .cells, .panels { grid-template-columns: repeat(2, 1fr); } .mr { grid-template-columns: 1fr 1fr; } }
  `;

  function define() {
    if (!PARTS.every((k) => P[k]) || customElements.get(TAG)) return;
    P.dyntext.merge();   /* #623: tracker texts into the verdict table */
    const D = P.data;

    class DaikinEfficiencyCard extends HTMLElement {
      static getConfigElement() { return document.createElement(EDITOR_TAG); }

      static getStubConfig() { return { default_tab: "live", range: "3h" }; }

      setConfig(config) {
        if (!config || typeof config !== "object") throw new Error("Invalid configuration");
        if (config.default_tab && !P.render.TABS.includes(config.default_tab)) {
          throw new Error("default_tab must be one of: " + P.render.TABS.join(", "));
        }
        if (config.range && !D.RANGES[config.range]) throw new Error("range must be one of: " + Object.keys(D.RANGES).join(", "));
        this._config = Object.assign({}, config);
        this._ui = { tab: config.default_tab || "live", range: config.range || "3h", adv: false, help: false, bucket: "now", historyFailed: false, open: P.ui.loadOpen() };
        this._buf = this._buf || { samples: [], spans: {} };
        this._sig = null;
        this._draw();
      }
      set hass(hass) {
        this._hass = hass;
        /* #1784: another user or another registry binding of a source: forget the old history */
        if (this._config && this._ids && this._scopeKey() !== this._scope) this._resetScope();
        if (this._config && !this._histAsked) this._loadHistory();
        if (this._config && this._ids) D.appendLive(this._buf, hass, this._ids, Date.now() / 1000);
        this._draw();
      }

      get hass() { return this._hass; }

      getCardSize() { return 12; }
      getGridOptions() { return { columns: 12, min_columns: 6, rows: "auto" }; }

      connectedCallback() {
        if (!this._timer) this._timer = setInterval(() => { this._sig = null; this._draw(); }, 30000);
        /* #466: redraw the charts at the new width when the card resizes */
        if (!this._ro && typeof ResizeObserver === "function") {
          this._ro = new ResizeObserver(() => { const w = this._chartWidth(); if (w !== this._w) { this._sig = null; this._draw(); } });
          this._ro.observe(this);
        }
      }

      disconnectedCallback() {
        if (this._timer) { clearInterval(this._timer); this._timer = null; }
        if (this._ro) { this._ro.disconnect(); this._ro = null; }
      }

      _chartWidth() {
        const w = this.getBoundingClientRect ? this.getBoundingClientRect().width : 0;
        return w > 0 ? Math.round((w - 24) / 20) * 20 : 360;   /* 20 px steps: no redraw per pixel */
      }

      /* #1784: the history of one signed-in user and one set of registry bindings.
         Key: user id and role, the heat pump picked, and device / config entry / registry
         entry of every source read (the sources resolved at the last load). */
      _scopeKey() {
        const hass = this._hass || {}, user = hass.user || {}, ents = hass.entities || {};
        const bind = (id) => { const e = id && ents[id]; return (id || "") + "@" + (e ? (e.device_id || "") + "/" + (e.config_entry_id || "") : "-"); };
        const room = typeof this._config.room_entity === "string" ? this._config.room_entity : null;
        const roles = D.HISTORY_ROLES.map((r) => bind(this._ids && this._ids[r])).join("|");
        return [user.id || "", user.is_admin ? "admin" : "user", this._config.device_id || "", room ? bind(room) : "", roles].join("#");
      }
      /* Another scope: the local history goes, a reply still on its way is dropped (generation). */
      _resetScope() {
        this._gen = (this._gen || 0) + 1;
        this._histAsked = false;
        this._ids = null;
        this._scope = null;
        this._buf = { samples: [], spans: {} };
        this._ui.historyFailed = false;
        this._sig = null;
      }
      async _loadHistory() {
        this._histAsked = true;
        const hass = this._hass, gen = this._gen || 0;
        this._ids = D.resolveEntities(hass, this._config);
        this._scope = this._scopeKey();
        const room = typeof this._config.room_entity === "string" ? this._config.room_entity : null;
        const ids = D.HISTORY_ROLES.map((r) => this._ids[r]).concat(room ? [room] : []).filter(Boolean);
        if (!ids.length || typeof hass.callWS !== "function") { this._ui.historyFailed = true; return; }
        const now = Date.now();
        try {
          const res = await hass.callWS({
            type: "history/history_during_period", entity_ids: ids,
            start_time: new Date(now - 86400000).toISOString(), end_time: new Date(now).toISOString(),
            minimal_response: false, no_attributes: false, significant_changes_only: false,
          });
          if (gen !== (this._gen || 0)) return;   /* #1784: asked by a scope that is gone */
          const parsed = D.parseHistory(res, this._ids, room);
          const live = this._buf.samples.filter((s) => !parsed.samples.length || s.t > parsed.samples[parsed.samples.length - 1].t);
          parsed.samples = parsed.samples.concat(live);
          P.assess.retainLivePhases(parsed, this._buf); D.appendLive(parsed, this._hass, this._ids, Date.now() / 1000);
          this._buf = parsed;
        } catch (err) {
          if (gen !== (this._gen || 0)) return;
          this._ui.historyFailed = true;
          console.debug("daikin-efficiency-card: history unavailable", err);
        }
        this._sig = null;
        this._draw();
      }
      _signature() {
        const ids = this._ids || D.resolveEntities(this._hass, this._config);
        const parts = [...Object.values(ids), this._config.climate_entity].map((id) => {
          const st = id && this._hass.states[id];
          return st ? id + "@" + (st.last_updated || st.state) : "-";
        });
        return parts.join("|") + "#" + JSON.stringify(this._ui) + "#" + this._buf.samples.length + "#" + (this._hass.config?.unit_system?.temperature || "")
          + "#" + ((this._hass.locale && this._hass.locale.language) || this._hass.language || "");
      }
      _draw() {
        if (!this._config || !this._hass) return;
        const sig = this._signature();
        if (sig === this._sig) return;
        this._sig = sig;
        if (!this.shadowRoot) {
          this.attachShadow({ mode: "open" });
          this.shadowRoot.innerHTML = `<style>${STYLE}${P.control.STYLE}${P.bpsync.STYLE}${P.ui.STYLE}</style><ha-card><div id="root"></div></ha-card>`;
          const diagBox = document.createElement("div");
          this.shadowRoot.querySelector("ha-card").appendChild(diagBox);
          this._diagDraw = dcmDiag(this, diagBox, () => this._diagInfo || { lang: "en", ids: {} });
          this._diagBox = diagBox;
          /* #588: the Setup tab (dcm-setup.js) mounts on the next redraw once loaded */
          if (window.addEventListener) window.addEventListener("dcm-setup-ready", () => { this._sig = null; this._draw(); }, { once: true });
          this.shadowRoot.addEventListener("click", (ev) => this._onClick(ev));
          this.shadowRoot.addEventListener("toggle", (ev) => P.ui.onToggle(this, ev), true);   /* #617: a row opened or closed */
        }
        this._w = this._chartWidth();
        P.charts.setWidth(this._w);
        const m = D.buildModel(this._hass, this._config, this._buf, Date.now() / 1000, this._ui.range);
        m.buf = this._buf; this._lastModel = m;
        const a = P.assess.assess(m);
        const root = this.shadowRoot.getElementById("root");
        root.setAttribute("lang", m.lang);
        dcmPatch(root, P.render.render(m, a, this._config, this._ui)); if (this._ui.tab === "control" && m.ctl && m.ctl.a.blueprint_catalog) P.bpsync.load(this);   /* #625 */
        this._diagInfo = { lang: m.lang, ids: m.ids };
        this._diagDraw();
        if (!this._setup && window.DcmSetup) {
          this._setup = window.DcmSetup.mount(this, { card: "efficiency", version: CARD_VERSION, host: this.shadowRoot.querySelector("ha-card"),
            root, diagBox: this._diagBox, info: () => this._diagInfo, entry: dcmDiagEntry, onControl: () => { this._ui.tab = "control"; this._sig = null; this._draw(); } });
        }
        if (this._setup) this._setup.draw();
      }
      _onClick(ev) {
        const path = ev.composedPath ? ev.composedPath() : [ev.target];
        for (const el of path) {
          if (!el || !el.getAttribute) continue;
          const act = el.getAttribute("data-act");
          if (!act) continue;
          if (act === "tab") this._ui.tab = el.getAttribute("data-tab");
          else if (act === "todo") this._ui.tab = "advice";
          else if (/^(bp|fc|bs)-/.test(act)) { this._ctlEntry = () => dcmDiagEntry(this._hass, this._ids); return (act[1] === "s" ? P.bpsync : P.control).click(this, el, act); }
          else if (act === "range") this._ui.range = el.getAttribute("data-range");
          else if (act === "set-lwt") {
            const raw = el.getAttribute("data-v"), dir = el.getAttribute("data-lwt-direction");
            const m = this._lastModel, c = m?.control, id = this._config.climate_entity;
            if (el.disabled || raw === null || raw === "" || !c || c.id !== id
                || c.value === null || c.off || !P.render.controlDomain(c) || P.control.curveOwner(m)) return;
            const v = Number(raw), dom = c.domain;
            if (!Number.isFinite(v) || v === c.value || (dir !== null && P.render.manualTarget(c, Number(dir)) !== v)) return;
            this._hass.callService(...(dom === "number" || dom === "input_number"
              ? [dom, "set_value", { entity_id: id, value: v }] : ["climate", "set_temperature", { entity_id: id, temperature: v }]));
            return;
          } else if (act === "adv") this._ui.adv = !this._ui.adv;
          else if (act === "help") this._ui.help = !this._ui.help;
          else if (act === "bucket") {
            const k = el.getAttribute("data-key");
            this._ui.bucket = this._ui.bucket === k ? "off" : k;   /* the live dot's pop-up is open until closed */
          } else continue;
          return this._draw();
        }
      }
    }
    const LABELS = {
      device_id: "Heat pump (when you have several)", title: "Title", default_tab: "Tab shown first",
      range: "Live graphs: time range", tabs: "Tabs", language: "Language", show_help: "Show help",
      min_flow: "Minimum flow of your unit (l/min, from the installation manual)",
      target_dt: "Chart ΔT reference (K; empty uses the integration’s scoring reference, not a heat-pump setting)",
      climate_entity: "Daikin climate or number entity of the leaving water (or its offset): change the curve from the card",
      room_entity: "Room sensor or room thermostat (sensor or climate entity)",
    };
    class DaikinEfficiencyCardEditor extends HTMLElement {
      setConfig(config) { this._config = Object.assign({}, config); this._render(); }
      set hass(hass) { this._hass = hass; this._render(); }
      _schema() {
        const lang = window.DcmSetup?.editorLanguage?.(this) || "en";
        const opt = (v, l) => ({ value: v, label: window.DcmSetup?.editorOption?.(lang, l) || l });
        const tabs = P.render.TABS.map((k) => opt(k, (P.i18n[lang] || P.i18n.en)["tab_" + k]));
        return [
          { name: "device_id", selector: { device: { integration: D.DOMAIN } } },
          { name: "title", selector: { text: {} } },
          { name: "default_tab", selector: { select: { mode: "dropdown", options: tabs } } },
          { name: "range", selector: { select: { mode: "dropdown", options: Object.keys(D.RANGES).map((r) => opt(r, r)) } } },
          { name: "tabs", selector: { select: { multiple: true, options: tabs } } },
          { name: "language", selector: { select: { mode: "dropdown", options: [opt("", "Auto (Home Assistant)"), opt("en", "English"), opt("nl", "Nederlands"), opt("fr", "Français"), opt("it", "Italiano"), opt("de", "Deutsch"), opt("pl", "Polski")] } } },
          { name: "show_help", selector: { boolean: {} } },
          { name: "min_flow", selector: { number: { min: 0, max: 100, step: 0.5, mode: "box", unit_of_measurement: "l/min" } } },
          { name: "target_dt", selector: { number: { min: 2, max: 15, step: 0.5, mode: "box", unit_of_measurement: "K" } } },
          { name: "climate_entity", selector: { entity: { domain: ["climate", "number", "input_number"] } } },
          { name: "room_entity", selector: { entity: { domain: ["sensor", "climate"] } } },
        ];
      }
      _render() {
        if (!this._config || !this._hass) return;
        if (!this._form) {
          this._form = document.createElement("ha-form");
          this._form.computeLabel = (s) => window.DcmSetup?.editorLabel?.(window.DcmSetup.editorLanguage(this), s.name) || LABELS[s.name] || s.name;
          this._form.addEventListener("value-changed", (ev) => {
            const cfg = Object.assign({}, ev.detail.value);
            for (const k of Object.keys(cfg)) {
              if (cfg[k] === "" || cfg[k] === undefined || cfg[k] === null || (Array.isArray(cfg[k]) && !cfg[k].length)) delete cfg[k];
            }
            if (cfg.show_help === true) delete cfg.show_help;
            this._config = cfg;
            this.dispatchEvent(new CustomEvent("config-changed", { detail: { config: cfg }, bubbles: true, composed: true }));
          });
          this.appendChild(this._form);
        }
        this._form.hass = this._hass;
        this._form.schema = this._schema();
        this._form.data = Object.assign({ show_help: true }, this._config);
      }
    }

    customElements.define(TAG, DaikinEfficiencyCard);
    if (!customElements.get(EDITOR_TAG)) customElements.define(EDITOR_TAG, DaikinEfficiencyCardEditor);
    window.DaikinEfficiencyCard = { version: CARD_VERSION, parts: P, Card: DaikinEfficiencyCard };
    if (!window.__dcmEffCardLogged) {
      window.__dcmEffCardLogged = true;
      console.info(`%c DAIKIN-EFFICIENCY-CARD %c ${CARD_VERSION} `,
        "color:#fff;background:#0097E0;font-weight:700", "color:#0097E0;background:#fff;font-weight:700");
    }
  }

  window.customCards = window.customCards || [];
  if (!window.customCards.some((c) => c.type === TAG)) {
    window.customCards.push({
      type: TAG,
      name: "Daikin Cycle ML · Efficiency",
      description: "Live COP, setpoint tracker, water / compressor / flow / comfort graphs, heating curve and advice, with a verdict on every graph.",
      preview: true,
      documentationURL: "https://github.com/elRadix/daikin_cycle_ml/tree/main/dashboard/cards/daikin-efficiency-card",
    });
  }
  window.__dcmEffBoot = define;
  define();
})();
