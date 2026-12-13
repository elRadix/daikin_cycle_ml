/*
 * Daikin Cycle ML — Planner card (native Lovelace card, #652).
 *
 *   type: custom:daikin-planner-card
 *
 * Today on one time axis: the import price per hour (cheap / dear), the
 * solar forecast, the outdoor temperature, the hot-water tank, the heat
 * pump's planned power, today's runs and the plan (hot water moved to a
 * cheaper hour, pre-heat and coast hours). Measured before the now line,
 * forecast and plan after it; every planned action with its saving and
 * basis. Advice only: nothing is switched. Reads the plan sensor.
 *
 * Options (all optional):
 *   device_id:   heat pump device (when you have several)
 *   title:       card title
 *   default_tab: today | actions | water | savings
 *   language:    '' (auto) | en | nl | fr | it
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

  const CARD_VERSION = "1.3.0";
  const TAG = "daikin-planner-card";
  const EDITOR_TAG = "daikin-planner-card-editor";
  const PARTS = ["model", "i18n", "render", "water"];
  const NARROW_PX = 520;
  const P = (window.DaikinPlannerCardParts = window.DaikinPlannerCardParts || {});

  const STYLE = `
    :host { display: block; }
    ha-card { overflow: hidden; container-type: inline-size; }
    .head { display: flex; gap: 12px; align-items: center; padding: 14px 16px;
      background: linear-gradient(135deg, rgba(0,151,224,0.16), rgba(0,151,224,0.04)); border-bottom: 3px solid var(--dcm-accent, #0097E0); }
    .ic { width: 40px; height: 40px; border-radius: 10px; background: var(--dcm-accent, #0097E0); display: flex; align-items: center;
      justify-content: center; font-size: 20px; flex-shrink: 0; }
    .hm { min-width: 0; flex: 1; }
    .ht { font-weight: 800; text-transform: uppercase; letter-spacing: .6px; color: var(--primary-text-color); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .hs { font-size: .82em; font-weight: 600; color: var(--secondary-text-color); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .body { padding: 10px 14px 14px; color: var(--primary-text-color); display: grid; gap: 10px; min-width: 0; }
    .tabs { display: flex; gap: 4px; overflow-x: auto; scrollbar-width: none; border-bottom: 1px solid var(--divider-color); }
    .tabs::-webkit-scrollbar { display: none; }
    .tab { border: 0; background: none; font: inherit; font-size: .86em; font-weight: 700; padding: 8px 10px; min-height: 36px; cursor: pointer;
      color: var(--secondary-text-color); border-bottom: 3px solid transparent; white-space: nowrap; }
    .tab.on { color: var(--primary-text-color); border-bottom-color: var(--dcm-accent, #0097E0); }
    .tab:focus-visible, .x:focus-visible { outline: 2px solid var(--dcm-accent, #0097E0); outline-offset: 1px; }
    .tiles { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
    .tile { background: var(--secondary-background-color); border-radius: 12px; padding: 8px 10px; min-width: 0; border-left: 4px solid transparent; }
    .tiles.t4 { grid-template-columns: repeat(4, minmax(0, 1fr)); }
    .note.adv { border-left: 4px solid #8E24AA; }
    .tile.wide { grid-column: 1 / -1; border-left-color: var(--dcm-accent, #0097E0); }
    .tile.lv-cheap { border-left-color: #43A047; } .tile.lv-expensive { border-left-color: #E53935; }
    .tk { font-size: .72em; font-weight: 700; color: var(--secondary-text-color); text-transform: uppercase; letter-spacing: .05em; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .tv { font-size: 1.15em; font-weight: 800; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
    .ts { font-size: .78em; font-weight: 600; color: var(--secondary-text-color); }
    .chart { min-width: 0; }
    .tl { width: 100%; height: auto; display: block; touch-action: manipulation; }
    .tl .bg { fill: var(--secondary-background-color); }
    .tl .ln { fill: var(--primary-text-color); font-size: 10.5px; font-weight: 700; }
    .tl .sc { fill: var(--secondary-text-color); font-size: 8.5px; font-variant-numeric: tabular-nums; }
    .tl .ax { fill: var(--secondary-text-color); font-size: 9px; text-anchor: middle; font-variant-numeric: tabular-nums; }
    .tl .gl { stroke: var(--divider-color, #e0e0e0); stroke-width: 1; }
    .tl .now { stroke: var(--primary-text-color); stroke-width: 1.5; stroke-dasharray: 3 2; }
    .tl .nowt { fill: var(--primary-text-color); font-size: 9px; font-weight: 800; text-anchor: middle; }
    .tl .pl { fill: #fff; font-size: 9px; font-weight: 700; text-anchor: middle; pointer-events: none; }
    .tl .sel { fill: var(--dcm-accent, #0097E0); opacity: .14; }
    .tl .hit { fill: transparent; cursor: pointer; }
    .lg { display: flex; gap: 6px 12px; flex-wrap: wrap; justify-content: center; font-size: .76em; color: var(--secondary-text-color); }
    .lg i { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 4px; vertical-align: -1px; }
    .lg i.line, .lg i.dash { height: 0; border-top: 2.5px solid; border-radius: 0; width: 14px; vertical-align: 3px; } .lg i.dash { border-top-style: dashed; }
    .hint { text-align: center; }
    .hour { background: var(--secondary-background-color); border-radius: 10px; padding: 8px 12px; }
    .hh { display: flex; justify-content: space-between; align-items: center; font-weight: 800; margin-bottom: 4px; }
    .x { border: 0; background: none; font: inherit; font-size: 1.2em; line-height: 1; cursor: pointer; color: var(--secondary-text-color); min-width: 32px; min-height: 32px; }
    .kvs { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 2px 12px; }
    .kv { display: flex; justify-content: space-between; gap: 8px; border-bottom: 1px solid var(--divider-color); padding: 3px 0; font-size: .88em; min-width: 0; }
    .kv b { font-variant-numeric: tabular-nums; text-align: right; }
    .note { padding: 9px 12px; border-radius: 10px; background: var(--secondary-background-color); font-size: .86em; line-height: 1.35; }
    .note.warn { border-left: 4px solid #FB8C00; }
    .muted { color: var(--secondary-text-color); font-size: .8em; }
    .ro { font-style: italic; }
    .acts { display: grid; gap: 8px; }
    .act { background: var(--secondary-background-color); border-radius: 10px; padding: 8px 12px; border-left: 4px solid #8E8E93; }
    .act.k-preheat { border-left-color: #F4511E; } .act.k-coast { border-left-color: #5C6BC0; } .act.k-dhw_reheat { border-left-color: #8E24AA; } .act.k-solar_boost { border-left-color: #7CB342; }
    .act.past { opacity: .55; }
    .ah { display: flex; justify-content: space-between; gap: 8px; align-items: baseline; }
    .bs { font-size: .72em; font-weight: 800; text-transform: uppercase; letter-spacing: .04em; color: var(--secondary-text-color);
      border: 1px solid var(--divider-color); border-radius: 999px; padding: 0 7px; white-space: nowrap; }
    .aw { font-size: .86em; line-height: 1.35; margin-top: 2px; }
    .sv { font-size: .86em; font-weight: 800; color: #2E7D32; margin-top: 2px; }
    .chips { display: flex; flex-wrap: wrap; gap: 6px; }
    .chip { font-size: .78em; font-weight: 700; border-radius: 999px; padding: 2px 9px; background: var(--secondary-background-color); border: 1px solid var(--divider-color); }
    .chip.k-cheap { border-color: #43A047; } .chip.k-expensive { border-color: #E53935; } .chip.k-solar { border-color: #FFB300; } .chip.k-mild { border-color: #0097E0; }
    h4 { margin: 4px 0 0; font-size: .82em; text-transform: uppercase; letter-spacing: .05em; color: var(--secondary-text-color); }
    .tw { overflow-x: auto; }
    table { border-collapse: collapse; width: 100%; font-size: .86em; color: inherit; }
    th, td { text-align: left; padding: 4px 6px; border-bottom: 1px solid var(--divider-color); }
    th { font-size: .78em; color: var(--secondary-text-color); font-weight: 700; }
    td.r, th.r { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; } td.neg { color: #C62828; }
    @container (max-width: 520px) {
      .tiles, .tiles.t4 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .tl .ax { font-size: 11px; } .tl .ln { font-size: 11.5px; } .tl .sc { font-size: 10px; } .tl .nowt { font-size: 10.5px; }
    }
  `;

  function define() {
    if (!PARTS.every((k) => P[k]) || customElements.get(TAG)) return;
    const M = P.model, R = P.render;

    class DaikinPlannerCard extends HTMLElement {
      static getConfigElement() { return document.createElement(EDITOR_TAG); }

      static getStubConfig() { return {}; }

      setConfig(config) {
        if (!config || typeof config !== "object") throw new Error("Invalid configuration");
        if (config.default_tab && !M.TABS.includes(config.default_tab)) throw new Error("default_tab must be one of: " + M.TABS.join(", "));
        this._config = Object.assign({}, config);
        this._ui = { narrow: this.clientWidth > 0 && this.clientWidth < NARROW_PX };
        this._sig = null;
        this._draw();
      }

      set hass(hass) { this._hass = hass; this._draw(); }

      get hass() { return this._hass; }

      getCardSize() { return 8; }

      getGridOptions() { return { columns: 12, min_columns: 6, rows: "auto" }; }

      /* a phone-wide card draws the timeline narrower (larger labels) */
      connectedCallback() {
        if (typeof ResizeObserver === "undefined" || this._ro) return;
        this._ro = new ResizeObserver(() => {
          const narrow = this.clientWidth > 0 && this.clientWidth < NARROW_PX;
          if (narrow !== !!this._ui.narrow && this._ui) this._set({ narrow });
        });
        this._ro.observe(this);
      }

      disconnectedCallback() { if (this._ro) { this._ro.disconnect(); this._ro = null; } }

      _draw(force) {
        if (!this._config || !this._hass) return;
        if (!this.shadowRoot) {
          this.attachShadow({ mode: "open" });
          this.shadowRoot.innerHTML = `<style>${STYLE}</style><ha-card><div id="root"></div></ha-card>`;
          const diagBox = document.createElement("div");
          this.shadowRoot.querySelector("ha-card").appendChild(diagBox);
          this._diagDraw = dcmDiag(this, diagBox, () => this._diagInfo || { lang: "en", ids: {} });
          this._diagBox = diagBox;
          /* #588: the Setup tab (dcm-setup.js) mounts on the next redraw once loaded */
          if (window.addEventListener) window.addEventListener("dcm-setup-ready", () => { this._sig = null; this._draw(); }, { once: true });
          this.shadowRoot.addEventListener("click", (ev) => this._onClick(ev));
        }
        const ids = M.resolveEntities(this._hass, this._config);
        const st = ids.plan && this._hass.states[ids.plan];
        const sv = ids.savings && this._hass.states[ids.savings];
        const hw = ids.dhw_usage && this._hass.states[ids.dhw_usage];
        const lang = (this._hass.locale && this._hass.locale.language) || this._hass.language || "";
        const sig = JSON.stringify(this._ui) + "#" + lang + "#" + (st ? st.last_updated : "-") + "#" + (sv ? sv.last_updated : "-")
          + "#" + (hw ? hw.last_updated : "-");
        if (!force && sig === this._sig) return;
        this._sig = sig;
        this._m = M.buildModel(this._hass, this._config, this._ui);
        const root = this.shadowRoot.getElementById("root");
        root.setAttribute("lang", this._m.lang);
        dcmPatch(root, R.render(this._m));
        this._diagInfo = { lang: this._m.lang, ids: this._m.ids };
        this._diagDraw();
        if (!this._setup && window.DcmSetup) {
          this._setup = window.DcmSetup.mount(this, { card: "planner", version: CARD_VERSION, host: this.shadowRoot.querySelector("ha-card"),
            root, diagBox: this._diagBox, info: () => this._diagInfo, entry: dcmDiagEntry });
        }
        if (this._setup) this._setup.draw();
      }

      _set(patch) {
        Object.assign(this._ui, patch);
        this._draw(true);
      }

      _onClick(ev) {
        const path = ev.composedPath ? ev.composedPath() : [ev.target];
        for (const el of path) {
          if (!el || !el.getAttribute) continue;
          const tab = el.getAttribute("data-tab");
          if (tab) { this._set({ tab, hour: null }); return; }
          const h = el.getAttribute("data-h");
          if (h !== null) {
            const i = parseInt(h, 10);
            this._set({ hour: this._ui.hour === i ? null : i });
            return;
          }
          if (el.getAttribute("data-act") === "close") { this._set({ hour: null }); return; }
        }
      }
    }

    const LABELS = { device_id: "Heat pump (when you have several)", title: "Title", language: "Language", default_tab: "Tab" };

    class DaikinPlannerCardEditor extends HTMLElement {
      setConfig(config) { this._config = Object.assign({}, config); this._render(); }

      set hass(hass) { this._hass = hass; this._render(); }

      _schema() {
        const T = P.i18n.en, opt = (v, l) => ({ value: v, label: l });
        return [
          { name: "device_id", selector: { device: { integration: M.DOMAIN } } },
          { name: "title", selector: { text: {} } },
          { name: "default_tab", selector: { select: { mode: "dropdown", options: M.TABS.map((t) => opt(t, T.tabs[t])) } } },
          { name: "language", selector: { select: { mode: "dropdown", options: [opt("", "Auto (Home Assistant)"), opt("en", "English"), opt("nl", "Nederlands"), opt("fr", "Français"), opt("it", "Italiano")] } } },
        ];
      }

      _render() {
        if (!this._config || !this._hass) return;
        if (!this._form) {
          this._form = document.createElement("ha-form");
          this._form.computeLabel = (s) => LABELS[s.name] || s.name;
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

    customElements.define(TAG, DaikinPlannerCard);
    if (!customElements.get(EDITOR_TAG)) customElements.define(EDITOR_TAG, DaikinPlannerCardEditor);
    window.DaikinPlannerCard = { version: CARD_VERSION, parts: P, Card: DaikinPlannerCard };
    if (!window.__dcmPlannerCardLogged) {
      window.__dcmPlannerCardLogged = true;
      console.info(`%c DAIKIN-PLANNER-CARD %c ${CARD_VERSION} `,
        "color:#fff;background:#0097E0;font-weight:700", "color:#0097E0;background:#fff;font-weight:700");
    }
  }

  window.customCards = window.customCards || [];
  if (!window.customCards.some((c) => c.type === TAG)) {
    window.customCards.push({
      type: TAG,
      name: "Daikin Cycle ML · Planner",
      description: "Today on one time axis: prices, sun, outside and tank temperature, runs and the plan (hot water at a cheaper hour, pre-heat and coast), with the saving of each action.",
      preview: true,
      documentationURL: "https://github.com/elRadix/daikin_cycle_ml/tree/main/dashboard/cards/daikin-planner-card",
    });
  }
  window.__dcmPlannerBoot = define;
  define();
})();
