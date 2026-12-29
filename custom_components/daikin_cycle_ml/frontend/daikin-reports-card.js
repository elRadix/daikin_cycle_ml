/*
 * Daikin Cycle ML — Reports card (native Lovelace card, #508).
 *
 *   type: custom:daikin-reports-card
 *
 * Week, month, year and heating-season reports per mode: COP, energy,
 * temperatures, flow, cycling, backup heater, defrost, alerts and ML
 * anomalies, compared with the previous period or the same period a year
 * earlier (energy per degree day, COP at the same outdoor temperature),
 * with a verdict per metric. The reports are stored by the integration for
 * good and read through the service daikin_cycle_ml.get_report.
 *
 * Options (all optional):
 *   device_id:   heat pump device (when you have several)
 *   title:       card title
 *   period_type: day | week | month | year | season | range (default month)
 *   mode:        all | heating | dhw | cooling (default all)
 *   compare:     previous | last_year | none (default previous)
 *   default_tab: overview | energy | temps | cycling | events | forecast | savings | solar | compare
 *   language:    '' (auto) | en | nl | fr | it | de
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

  const CARD_VERSION = "1.9.24";
  const TAG = "daikin-reports-card";
  const EDITOR_TAG = "daikin-reports-card-editor";
  const PARTS = ["model", "i18n", "render", "charts"];
  const P = (window.DaikinReportsCardParts = window.DaikinReportsCardParts || {});
  const REFRESH_MS = 15 * 60 * 1000;   /* the current period grows: reload now and then */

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
    .badge { border: 0; font: inherit; font-size: .75em; cursor: pointer; border-radius: 999px; padding: 3px 10px; min-height: 32px; font-weight: 800; color: #10151a; white-space: nowrap; }
    .why { display: flex; gap: 8px; align-items: center; width: 100%; text-align: left; font: inherit; font-size: .86em; line-height: 1.35;
      color: var(--primary-text-color); background: var(--secondary-background-color); border: 0; border-left: 4px solid #8E8E93;
      border-radius: 10px; padding: 8px 10px; cursor: pointer; }
    .why.good { border-left-color: #43A047; } .why.watch { border-left-color: #FB8C00; } .why.act { border-left-color: #E53935; }
    .why > span:nth-child(2) { flex: 1; min-width: 0; } .why .dt { color: var(--dcm-text-accent, color-mix(in srgb, var(--dcm-accent, #0097E0) 45%, var(--primary-text-color, #202020))); font-weight: 700; white-space: nowrap; }
    .body { padding: 10px 14px 14px; color: var(--primary-text-color); display: grid; gap: 10px; min-width: 0; }
    .ctls { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.8fr) minmax(0, 1fr) minmax(0, 1.3fr); gap: 8px; }
    .ctl { display: grid; gap: 3px; min-width: 0; }
    .ctl > span { font-size: .72em; font-weight: 700; color: var(--secondary-text-color); text-transform: uppercase; letter-spacing: .05em; }
    select, input[type="date"] { width: 100%; box-sizing: border-box; min-width: 0; min-height: 36px; font: inherit; font-size: .9em; padding: 4px 6px; border-radius: 8px;
      border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); }
    .stp { display: flex; gap: 4px; min-width: 0; }
    .nav { min-width: 32px; min-height: 36px; border-radius: 8px; border: 1px solid var(--divider-color); background: var(--card-background-color);
      color: var(--primary-text-color); font: inherit; font-weight: 800; cursor: pointer; }
    .nav[disabled] { opacity: .35; cursor: default; }
    .tabs { display: flex; gap: 4px; overflow-x: auto; scrollbar-width: none; border-bottom: 1px solid var(--divider-color); }
    .tabs::-webkit-scrollbar { display: none; }
    .tab { border: 0; background: none; font: inherit; font-size: .86em; font-weight: 700; padding: 8px 10px; min-height: 36px; cursor: pointer;
      color: var(--secondary-text-color); border-bottom: 3px solid transparent; white-space: nowrap; }
    .tab.on { color: var(--primary-text-color); border-bottom-color: var(--dcm-accent, #0097E0); }
    .tab:focus-visible, .nav:focus-visible, select:focus-visible, input:focus-visible { outline: 2px solid var(--dcm-accent, #0097E0); outline-offset: 1px; }
    .panel { display: grid; gap: 10px; min-width: 0; }
    .tiles { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
    .tile { background: var(--secondary-background-color); border-radius: 12px; padding: 8px 10px; min-width: 0; }
    .tk { font-size: .72em; font-weight: 700; color: var(--secondary-text-color); text-transform: uppercase; letter-spacing: .05em; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .tv { font-size: 1.35em; font-weight: 800; font-variant-numeric: tabular-nums; }
    .tv small { font-size: .55em; font-weight: 700; color: var(--secondary-text-color); }
    .chg { display: inline-block; font-size: .76em; font-weight: 800; border-radius: 999px; padding: 1px 7px; font-variant-numeric: tabular-nums; white-space: nowrap; }
    .chg.n { background: var(--secondary-background-color, var(--card-background-color)); color: var(--primary-text-color); border: 1px solid var(--divider-color); }
    .vds { display: grid; gap: 6px; }
    .vd { display: grid; grid-template-columns: auto 1fr auto; gap: 8px; align-items: center; border-radius: 8px; padding: 6px 10px;
      background: var(--secondary-background-color); font-size: .88em; }
    .pill { font-weight: 800; color: #10151a; border-radius: 999px; padding: 1px 8px; font-size: .82em; white-space: nowrap; }
    .vv { font-weight: 700; font-variant-numeric: tabular-nums; white-space: nowrap; }
    .note { padding: 9px 12px; border-radius: 10px; background: var(--secondary-background-color); font-size: .86em; line-height: 1.35; }
    .note.err { border-left: 4px solid #E53935; } .note.warn { border-left: 4px solid #F9A825; }
    .muted { color: var(--secondary-text-color); font-size: .82em; }
    h4 { margin: 4px 0 0; font-size: .82em; text-transform: uppercase; letter-spacing: .05em; color: var(--secondary-text-color); }
    .kvs { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 6px 12px; }
    .kv { display: flex; justify-content: space-between; gap: 8px; border-bottom: 1px solid var(--divider-color); padding: 4px 0; font-size: .9em; min-width: 0; }
    .kv b { font-variant-numeric: tabular-nums; white-space: nowrap; }
    .tw { overflow-x: auto; }
    table { border-collapse: collapse; width: 100%; font-size: .86em; color: inherit; }
    th, td { text-align: left; padding: 4px 6px; border-bottom: 1px solid var(--divider-color); }
    th { font-size: .78em; color: var(--secondary-text-color); font-weight: 700; }
    .alert-types th { font: inherit; color: inherit; }
    td.r { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
    .cmp-scroll { min-width: 0; border: 1px solid var(--divider-color); border-radius: 10px; }
    .cmp-scroll:focus-visible { outline: 2px solid var(--dcm-accent, #0097E0); outline-offset: 1px; }
    .cmp { min-width: 320px; color: var(--primary-text-color); background: var(--card-background-color); }
    .cmp th, .cmp td { padding: 8px; line-height: 1.3; }
    .cmp thead th { background: var(--secondary-background-color); color: var(--primary-text-color); }
    .cmp thead th + th { text-align: right; }
    .cmp tbody th { font-size: inherit; color: var(--primary-text-color); font-weight: 600; }
    .cmp tbody th small { color: var(--secondary-text-color); white-space: nowrap; }
    .cmp tbody tr:last-child > * { border-bottom: 0; }

    .chart { width: 100%; max-width: 560px; height: auto; max-height: 220px; display: block; margin: 0 auto; }
    .chart .ax { fill: var(--secondary-text-color); font-size: 8.5px; font-variant-numeric: tabular-nums; }
    .chart .ax.u { font-weight: 700; } .chart .ax.hl { fill: var(--primary-text-color); font-weight: 800; }
    .chart .gl { stroke: var(--divider-color, #e0e0e0); stroke-width: 1; }
    .chart .avg { stroke: var(--secondary-text-color); stroke-width: 1; stroke-dasharray: 3 3; } .chart .avgt { font-weight: 700; }
    .chart rect.hi { fill: var(--dcm-accent, #0097E0); }
    .tb { display: flex; align-items: center; justify-content: space-between; gap: 4px; min-height: 18px; }
    .spk { width: 62px; height: 18px; flex-shrink: 0; } .spk path { fill: none; stroke: var(--dcm-accent, #0097E0); stroke-width: 1.6; stroke-linejoin: round; }
    .lg { justify-content: center; display: flex; gap: 12px; flex-wrap: wrap; font-size: .76em; color: var(--secondary-text-color); }
    .lg i { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 4px; vertical-align: -1px; }
    .lg i.line, .lg i.dash { height: 0; border-top: 2.5px solid; border-radius: 0; width: 14px; vertical-align: 3px; } .lg i.dash { border-top-style: dashed; }
    .chk { margin: 0; padding-left: 18px; font-size: .86em; }
    @container (max-width: 520px) {
      .ctls { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .ctl.per { grid-column: 1 / -1; grid-row: 1; }      /* the period picker gets a full row */
      .tabs { flex-wrap: wrap; } .tab { padding: 6px 8px; }
      .tiles { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    }
  `;

  function define() {
    if (!PARTS.every((k) => P[k]) || customElements.get(TAG)) return;
    const M = P.model, R = P.render;

    class DaikinReportsCard extends HTMLElement {
      static getConfigElement() { return document.createElement(EDITOR_TAG); }

      static getStubConfig() { return { period_type: "month" }; }

      setConfig(config) {
        if (!config || typeof config !== "object") throw new Error("Invalid configuration");
        for (const [k, list] of [["period_type", M.TYPES], ["mode", M.MODES], ["compare", M.AGAINST], ["default_tab", M.TABS]]) {
          if (config[k] && !list.includes(config[k])) throw new Error(k + " must be one of: " + list.join(", "));
        }
        this._config = Object.assign({}, config);
        this._ui = {};
        this._pickAvailable = false;
        this._resp = null;
        this._responseSelection = null;
        this._request = null;
        this._reportScope = null;
        this._sig = null;
        this._maybeFetch();
        this._draw();
      }

      set hass(hass) { this._hass = hass; this._maybeFetch(); this._draw(); this._setup?.refreshPermissions?.(); this._diagDraw?.refreshScope(); }

      get hass() { return this._hass; }

      getCardSize() { return 9; }

      getGridOptions() { return { columns: 12, min_columns: 6, rows: "auto" }; }

      connectedCallback() {
        this._timer = setInterval(() => { this._request = null; this._maybeFetch(); }, REFRESH_MS);
      }

      disconnectedCallback() { clearInterval(this._timer); }

      _maybeFetch() {
        if (!this._config || !this._hass) return;
        const ids = M.resolveEntities(this._hass, this._config);
        const entryId = M.entryOf(this._hass, { last_month_report: ids.last_month_report });
        const source = this._hass.entities?.[ids.last_month_report];
        const scope = JSON.stringify([this._hass.user?.id, this._hass.user?.is_admin === true,
          ids.last_month_report, source?.device_id, source?.config_entry_id, source?.unique_id, entryId]);
        if (scope !== this._reportScope) {
          this._reportScope = scope;
          this._request = null;
          this._resp = null;
          this._responseSelection = null;
          this._pickAvailable = false;
          this._ui = {};
          this._sig = null;
        }
        if (this._hass.connected === false) {
          // Retire any pre-disconnect reply and retry once on reconnect, even
          // when Home Assistant sends exactly the same states and request key.
          this._request = null;
          this._ui.loading = false;
          return;
        }
        if (!ids.last_month_report || (source && !entryId)) return;
        const data = M.request(entryId, this._config, this._ui, this._hass);
        /* a new nightly build changes the sensor: reload then too */
        const st = this._hass.states[ids.last_month_report];
        const key = JSON.stringify(data) + "@" + ((st && st.last_updated) || "");
        if (this._request && key === this._request.key) return;
        const request = this._request = { key, data };
        this._fetch(data, request);
      }

      async _fetch(data, request) {
        this._ui.loading = true; this._ui.error = "";
        this._draw(true);
        try {
          const res = await this._hass.callWS({ type: "call_service", domain: M.DOMAIN, service: "get_report",
            service_data: data, return_response: true });
          if (request !== this._request) return;            /* even when the new lookup has the same key */
          const response = (res && res.response) || res || {};
          if (this._pickAvailable) {
            this._pickAvailable = false;
            /* The service returns mode-specific keys, newest first. Only
               change periods for a mode switch, not an explicit selection. */
            const first = Array.isArray(response.available) ? response.available[0] : null;
            if (data.period && response.found === false && first && first !== data.period) {
              this._set({ key: first });
              return;
            }
          }
          this._resp = response;
          if (!this._ui.key && this._resp.key) this._ui.key = this._resp.key;
          // A moving default date range may cross midnight while awaiting
          // the service. Bind data to the original request, not the current day.
          const { entry_id, ...selection } = data;
          if (data.period_type !== "range" && !data.period && response.key) selection.period = response.key;
          if (entry_id) selection.entry_id = entry_id;
          this._responseSelection = JSON.stringify(selection);
        } catch (err) {
          if (request !== this._request) return;
          this._ui.error = (err && (err.message || (err.body && err.body.message))) || String(err);
        }
        this._ui.loading = false;
        this._draw(true);
      }

      _draw(force) {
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
          this.shadowRoot.addEventListener("change", (ev) => this._onChange(ev));
          this.shadowRoot.addEventListener("keydown", (ev) => this._onTabKey(ev));
        }
        const lang = (this._hass.locale && this._hass.locale.language) || this._hass.language || "";
        const tz = this._hass.config?.time_zone || "";
        const ids = M.resolveEntities(this._hass, this._config);
        const sources = Object.entries(ids).map(([role, id]) => [role, id, this._hass.states[id]?.state, this._hass.states[id]?.last_updated]);
        const sig = JSON.stringify(this._ui) + "#" + lang + "#" + tz + "#" + (this._hass.config?.currency || "") + "#" + (this._hass.connected === false) + "#" + (this._resp ? this._resp.key + this._resp.mode + this._resp.against : "-") + "#" + JSON.stringify(sources);
        if (!force && sig === this._sig) return;
        this._sig = sig;
        const entryId = M.entryOf(this._hass, { last_month_report: ids.last_month_report });
        const selection = JSON.stringify(M.request(entryId, this._config, this._ui, this._hass));
        this._m = M.buildModel(this._hass, this._config, this._ui, selection === this._responseSelection ? this._resp : null);
        const root = this.shadowRoot.getElementById("root");
        root.setAttribute("lang", this._m.lang);
        dcmPatch(root, R.render(this._m, this._config));
        /* a patched <select> keeps its old choice: follow the selected option */
        for (const sel of root.querySelectorAll("select[data-ctl]")) {
          const opt = sel.querySelector("option[selected]");
          if (opt && sel.value !== opt.value) sel.value = opt.value;
        }
        this._diagInfo = { lang: this._m.lang, ids: this._m.ids };
        this._diagDraw();
        if (!this._setup && window.DcmSetup) {
          this._setup = window.DcmSetup.mount(this, { card: "reports", version: CARD_VERSION, headerSettings: true, host: this.shadowRoot.querySelector("ha-card"),
            root, diagBox: this._diagBox, info: () => this._diagInfo, entry: dcmDiagEntry, onSolar: () => this._set({ tab: "solar" }) });
        }
        if (this._setup) this._setup.draw();
      }

      _set(patch) {
        if (["type", "key", "start", "end"].some((k) => Object.hasOwn(patch, k))) this._pickAvailable = false;
        Object.assign(this._ui, patch);
        this._maybeFetch();
        this._draw(true);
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
        this.shadowRoot.getElementById("reports-tab-" + tab)?.focus();
      }

      _onClick(ev) {
        const path = ev.composedPath ? ev.composedPath() : [ev.target];
        if (path.some((el) => el && el.hasAttribute && el.hasAttribute("data-card-settings"))) {
          this._setup?.toggle?.(); return;
        }
        for (const el of path) {
          if (!el || !el.getAttribute) continue;
          const tab = el.getAttribute("data-tab");
          if (tab) {
            this._set({ tab });
            /* phones: the tab row scrolls; keep the chosen tab in view */
            const on = this.shadowRoot.querySelector(".tab.on");
            if (on && on.scrollIntoView) on.scrollIntoView({ block: "nearest", inline: "nearest" });
            return;
          }
          const act = el.getAttribute("data-act");
          if ((act === "prev" || act === "next") && this._m) {
            const k = act === "prev" ? this._m.prevKey : this._m.nextKey;
            if (k) this._set({ key: k });
            return;
          }
        }
      }

      _onChange(ev) {
        const el = ev.target;
        const ctl = el && el.getAttribute && el.getAttribute("data-ctl");
        if (!ctl) return;
        /* A different period type starts at its newest period. */
        if (ctl === "type") this._set({ type: el.value, key: null });
        else if (ctl === "mode" && el.value !== this._m.ui.mode) {
          this._pickAvailable = true;
          this._set({ mode: el.value });
        }
        else if (ctl === "key") { if (el.value) this._set({ key: el.value }); }
        else if (ctl === "start" || ctl === "end") { if (el.value) this._set({ [ctl]: el.value }); }
        else this._set({ [ctl]: el.value });
      }
    }

    const LABELS = {
      device_id: "Heat pump (when you have several)", title: "Title", language: "Language",
      period_type: "Period", mode: "Mode", compare: "Compare with", default_tab: "Tab",
    };

    class DaikinReportsCardEditor extends HTMLElement {
      setConfig(config) { this._config = Object.assign({}, config); this._render(); }

      set hass(hass) { this._hass = hass; this._render(); }

      _schema() {
        const lang = window.DcmSetup?.editorLanguage?.(this) || "en";
        const T = P.i18n[lang] || P.i18n.en, opt = (v, l) => ({ value: v, label: window.DcmSetup?.editorOption?.(lang, l) || l });
        const sel = (list, labels) => ({ select: { mode: "dropdown", options: list.map((v) => opt(v, labels[v])) } });
        return [
          { name: "device_id", selector: { device: { integration: M.DOMAIN } } },
          { name: "title", selector: { text: {} } },
          { name: "period_type", selector: sel(M.TYPES, T.types) },
          { name: "mode", selector: sel(M.MODES, T.modes) },
          { name: "compare", selector: sel(M.AGAINST, T.against) },
          { name: "default_tab", selector: sel(M.TABS, T.tabs) },
          { name: "language", selector: { select: { mode: "dropdown", options: [opt("", "Auto (Home Assistant)"), opt("en", "English"), opt("nl", "Nederlands"), opt("fr", "Français"), opt("it", "Italiano"), opt("de", "Deutsch"), opt("pl", "Polski")] } } },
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

    customElements.define(TAG, DaikinReportsCard);
    if (!customElements.get(EDITOR_TAG)) customElements.define(EDITOR_TAG, DaikinReportsCardEditor);
    window.DaikinReportsCard = { version: CARD_VERSION, parts: P, Card: DaikinReportsCard };
    if (!window.__dcmReportsCardLogged) {
      window.__dcmReportsCardLogged = true;
      console.info(`%c DAIKIN-REPORTS-CARD %c ${CARD_VERSION} `,
        "color:#fff;background:#0097E0;font-weight:700", "color:#0097E0;background:#fff;font-weight:700");
    }
  }

  window.customCards = window.customCards || [];
  if (!window.customCards.some((c) => c.type === TAG)) {
    window.customCards.push({
      type: TAG,
      name: "Daikin Cycle ML · Reports",
      description: "Week, month, year and heating-season reports: COP, energy, temperatures, cycling and events, compared with the previous period or last year.",
      preview: true,
      documentationURL: "https://github.com/elRadix/daikin_cycle_ml/tree/main/dashboard/cards/daikin-reports-card",
    });
  }
  window.__dcmReportsBoot = define;
  define();
})();
