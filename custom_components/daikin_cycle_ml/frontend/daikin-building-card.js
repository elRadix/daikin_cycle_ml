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
 *   default_tab: overview | battery | heat_loss | degree_days | profile
 *   language:    '' (auto) | en | nl | fr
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
   * integration_manifest, setup_times). Download, or copy to paste. */
  const DCM_DIAG_T = {
    en: { label: "Diagnostics for a bug report", save: "Download", copy: "Copy", busy: "Collecting…",
      saved: "Saved: daikin_cycle_ml_diagnostics.json", copied: "Copied: paste it into your issue",
      no_entry: "No Daikin Cycle ML entry found for this card.", failed: "Not available: {msg}" },
    nl: { label: "Diagnose voor een foutmelding", save: "Downloaden", copy: "Kopiëren", busy: "Verzamelen…",
      saved: "Opgeslagen: daikin_cycle_ml_diagnostics.json", copied: "Gekopieerd: plak het in je issue",
      no_entry: "Geen Daikin Cycle ML-installatie gevonden voor deze kaart.", failed: "Niet beschikbaar: {msg}" },
    fr: { label: "Diagnostic pour un rapport de bug", save: "Télécharger", copy: "Copier", busy: "Collecte…",
      saved: "Enregistré : daikin_cycle_ml_diagnostics.json", copied: "Copié : collez-le dans votre issue",
      no_entry: "Aucune installation Daikin Cycle ML trouvée pour cette carte.", failed: "Indisponible : {msg}" },
    it: { label: "Diagnostica per una segnalazione di bug", save: "Scarica", copy: "Copia", busy: "Raccolta…",
      saved: "Salvato: daikin_cycle_ml_diagnostics.json", copied: "Copiato: incollalo nella tua issue",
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
  function dcmDiagText(raw) {
    const out = Object.assign({}, raw);
    for (const k of DCM_DIAG_DROP) delete out[k];
    return JSON.stringify(out, null, 2);
  }
  async function dcmDiagRun(hass, entryId, how) {
    const text = dcmDiagText(await hass.callApi("GET", "diagnostics/config_entry/" + entryId));
    if (how === "copy") { await navigator.clipboard.writeText(text); return "copied"; }
    const url = URL.createObjectURL(new Blob([text], { type: "application/json" }));
    const a = document.createElement("a");
    a.href = url; a.download = "daikin_cycle_ml_diagnostics.json";
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    return "saved";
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
        msg = t[await dcmDiagRun(card._hass, entry, btn.getAttribute("data-diag"))];
      } catch (err) {
        msg = t.failed.replace("{msg}", (err && (err.message || (err.body && err.body.message))) || String(err));
      }
      draw();
    });
    return draw;
  }
  /* DCM-DIAG:END */

  const CARD_VERSION = "1.3.0";
  const TAG = "daikin-building-card";
  const EDITOR_TAG = "daikin-building-card-editor";
  const PARTS = ["model", "i18n", "render"];
  const P = (window.DaikinBuildingCardParts = window.DaikinBuildingCardParts || {});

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
    .badge { border-radius: 12px; padding: 3px 10px; font-weight: 800; color: #10151a; white-space: nowrap; }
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
    .pf { display: grid; gap: 3px; min-width: 0; }
    .pf > span { font-size: .72em; font-weight: 700; color: var(--secondary-text-color); text-transform: uppercase; letter-spacing: .05em; }
    .pf input, .pf select { width: 100%; box-sizing: border-box; min-width: 0; min-height: 36px; font: inherit; font-size: .9em; padding: 4px 8px; border-radius: 8px;
      border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); }
    .pfa { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; font-size: .86em; }
    .pfa .ok { color: #2E7D32; } .pfa .err { color: #C62828; }
    .btn { min-height: 36px; padding: 4px 16px; border-radius: 8px; border: 0; background: var(--dcm-accent, #0097E0); color: #fff; font: inherit; font-weight: 700; cursor: pointer; }
    .btn[disabled] { opacity: .5; cursor: default; }
    tr.ls td { color: var(--secondary-text-color); }
    .doc { font-size: .82em; text-align: right; }
    .doc a { color: var(--dcm-accent, #0097E0); text-decoration: none; font-weight: 600; }
    @container (max-width: 520px) {
      .pfs { grid-template-columns: minmax(0, 1fr); }
      .tiles { grid-template-columns: repeat(2, minmax(0, 1fr)); }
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

      set hass(hass) { this._hass = hass; this._draw(); }

      get hass() { return this._hass; }

      getCardSize() { return 7; }

      getGridOptions() { return { columns: 12, min_columns: 6, rows: "auto" }; }

      _sigOf() {
        /* redraw only when one of the card's own entities changed */
        const ids = M.resolveEntities(this._hass, this._config);
        const lang = (this._hass.locale && this._hass.locale.language) || this._hass.language || "";
        return JSON.stringify(this._ui) + "#" + lang + "#" + Object.values(ids)
          .map((id) => (id && this._hass.states[id] && this._hass.states[id].last_updated) || "-").join(",");
      }

      _draw() {
        if (!this._config || !this._hass) return;
        if (!this.shadowRoot) {
          this.attachShadow({ mode: "open" });
          this.shadowRoot.innerHTML = `<style>${STYLE}</style><ha-card><div id="root"></div></ha-card>`;
          const diagBox = document.createElement("div");
          this.shadowRoot.querySelector("ha-card").appendChild(diagBox);
          this._diagDraw = dcmDiag(this, diagBox, () => this._diagInfo || { lang: "en", ids: {} });
          this.shadowRoot.addEventListener("click", (ev) => this._onClick(ev));
        }
        const sig = this._sigOf();
        if (sig === this._sig) return;
        this._sig = sig;
        this._m = M.buildModel(this._hass, this._config, this._ui);
        const root = this.shadowRoot.getElementById("root");
        root.setAttribute("lang", this._m.lang);
        dcmPatch(root, R.render(this._m, this._config));
        this._diagInfo = { lang: this._m.lang, ids: this._m.ids };
        this._diagDraw();
      }

      async _saveProfile() {
        const T = (P.i18n[this._m.lang] || P.i18n.en).form;
        const values = {};
        for (const el of this.shadowRoot.querySelectorAll("[data-pf]")) values[el.getAttribute("data-pf")] = el.value;
        const req = M.profileRequest(values, this._m.entryId);
        if (req.error) {
          this._ui.form = { msg: M.fill(T.bad, { f: (P.i18n[this._m.lang] || P.i18n.en).p[req.error] }), err: true };
          this._draw();
          return;
        }
        this._ui.form = { busy: true };
        this._draw();
        try {
          await this._hass.callService(M.DOMAIN, "set_home_profile", req.data);
          this._ui.form = { msg: T.saved };
        } catch (err) {
          this._ui.form = { msg: M.fill(T.failed, { msg: (err && (err.message || (err.body && err.body.message))) || String(err) }), err: true };
        }
        this._draw();
      }

      _onClick(ev) {
        const path = ev.composedPath ? ev.composedPath() : [ev.target];
        for (const el of path) {
          if (el && el.getAttribute && el.getAttribute("data-act") === "save-profile") { this._saveProfile(); return; }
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

    const LABELS = { device_id: "Heat pump (when you have several)", title: "Title", default_tab: "Tab", language: "Language" };

    class DaikinBuildingCardEditor extends HTMLElement {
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
