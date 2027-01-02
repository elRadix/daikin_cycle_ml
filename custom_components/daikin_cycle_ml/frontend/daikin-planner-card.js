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
 *   default_tab: today | plan | water | savings | advice | emhass | control | settings (1.x "actions" = plan)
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

  const CARD_VERSION = "2.75.0";
  const TAG = "daikin-planner-card";
  const EDITOR_TAG = "daikin-planner-card-editor";
  const PARTS = ["model", "i18n", "render", "water", "styles", "today", "views", "settings", "control", "tour", "plan", "besttime", "advice", "target", "week", "asks", "health", "batteryAdvice", "words", "look", "day", "pages"];
  const NARROW_PX = 600;                                   /* #672: phone layout below 600 px of card width */
  const P = (window.DaikinPlannerCardParts = window.DaikinPlannerCardParts || {});


  function define() {
    if (!PARTS.every((k) => P[k]) || customElements.get(TAG)) return;
    const M = P.model, R = P.render;

    class DaikinPlannerCard extends HTMLElement {
      static getConfigElement() { return document.createElement(EDITOR_TAG); }

      static getStubConfig() { return {}; }

      setConfig(config) {
        if (!config || typeof config !== "object") throw new Error("Invalid configuration");
        if (config.default_tab && !M.TABS.includes(M.tabOf(config.default_tab))) throw new Error("default_tab must be one of: " + M.TABS.join(", "));
        this._config = Object.assign({}, config);
        this._boostFeedback = null;
        this._boostResult = null;
        this._boostMutation = null;
        this._ui = { narrow: this.clientWidth > 0 && this.clientWidth < NARROW_PX };
        this._sig = null;
        this._draw();
      }

      set hass(hass) { this._hass = hass; this._draw(); this._diagDraw?.refreshScope(); }

      get hass() { return this._hass; }

      getCardSize() { return 8; }

      getGridOptions() { return { columns: 12, min_columns: 6, rows: "auto" }; }

      /* a phone-wide card draws the timeline narrower (larger labels) */
      connectedCallback() {
        this._plannerControlRoute ??= (event) => {
          if (event.defaultPrevented || !this._m?.ids.cycle_state || event.detail?.entry !== this._m.ids.cycle_state
              || this._m.status !== "ok") return;
          event.preventDefault();
          this._set({ tab: "control", hour: null });
          const panel = this.shadowRoot?.querySelector("[data-control-panel]");
          panel?.scrollIntoView?.({ block: "nearest" });
          panel?.focus?.({preventScroll: true});
        };
        window.addEventListener?.("dcm-open-planner-control", this._plannerControlRoute);
        this._plannerLink ??= () => this._draw(true);
        window.addEventListener?.("location-changed", this._plannerLink);
        this._draw(true);
        if (typeof ResizeObserver === "undefined" || this._ro) return;
        this._ro = new ResizeObserver(() => {
          const narrow = this.clientWidth > 0 && this.clientWidth < NARROW_PX;
          if (this._ui && narrow !== !!this._ui.narrow) this._set({ narrow });
        });
        this._ro.observe(this);
      }

      disconnectedCallback() {
        this._finishSettingsSaveGesture(false);
        P.tour.leave(this);
        P.tour.release(this);
        P.plan.release(this);
        P.asks.stop(this);
        P.target.hush(this);
        P.control.resetPanel(this);
        window.removeEventListener?.("dcm-open-planner-control", this._plannerControlRoute);
        window.removeEventListener?.("location-changed", this._plannerLink);
        clearTimeout(this._hwExpiry);
        clearTimeout(this._displayExpiry);
        clearTimeout(this._emhassExpiry);
        if (this._ro) { this._ro.disconnect(); this._ro = null; }
      }

      _finishSettingsSaveGesture(redraw) {
        clearTimeout(this._settingsGestureTimer);
        const deferred = this._settingsSaveGesture?.deferred;
        this._settingsSaveGesture = null;
        if (redraw && deferred && this.isConnected) this._draw(true);
      }

      _draw(force) {
        if (!this._config || !this._hass) return;
        if (!this.shadowRoot) {
          this.attachShadow({ mode: "open" });
          this.shadowRoot.innerHTML = `<style>${P.styles}${P.views?.summaryCss?.() || ""}${P.plan.style}${P.asks.style}${P.target.style}${P.week.style}${P.look.style}</style><ha-card><div id="root"></div></ha-card>`;
          const diagBox = document.createElement("div");
          diagBox.hidden = true; // Settings owns the export controls, including during lazy setup.
          this.shadowRoot.querySelector("ha-card").appendChild(diagBox);
          this.shadowRoot.querySelector("#root").addEventListener("toggle", () => this._helpFold(), true);
          this._diagDraw = dcmDiag(this, diagBox, () => this._diagInfo || { lang: "en", ids: {} });
          this._diagBox = diagBox;
          /* #588: the Setup tab (dcm-setup.js) mounts on the next redraw once loaded */
          if (window.addEventListener) window.addEventListener("dcm-setup-ready", () => { this._sig = null; this._draw(); }, { once: true });
          const saveTarget = ev => (ev.composedPath?.() || [ev.target]).some(node => node?.getAttribute?.("data-st") === "save" && !node.disabled);
          this.shadowRoot.addEventListener("pointerdown", ev => {
            this._finishSettingsSaveGesture(true);
            if (ev.button !== 0 || !saveTarget(ev)) return;
            // Mouse focus can scroll back to the distant edited input while
            // blurring it, moving Save out from under the pointer. Keep focus
            // until the click has been dispatched; keyboard and touch keep
            // their native activation behavior.
            if (ev.pointerType === "mouse") ev.preventDefault();
            this._settingsSaveGesture = { deferred: false };
            this._settingsGestureTimer = setTimeout(() => this._finishSettingsSaveGesture(true), 5000);
          });
          this.shadowRoot.addEventListener("pointerup", () => {
            if (!this._settingsSaveGesture) return;
            clearTimeout(this._settingsGestureTimer);
            // Touch can dispatch click after pointerup. If no activation occurs,
            // release the deferred redraw without synthesizing a save.
            this._settingsGestureTimer = setTimeout(() => this._finishSettingsSaveGesture(true), 500);
          });
          this.shadowRoot.addEventListener("pointercancel", () => this._finishSettingsSaveGesture(true));
          this.shadowRoot.addEventListener("click", ev => {
            const save = saveTarget(ev);
            this._finishSettingsSaveGesture(!save);
            this._onClick(ev);
          });
          this.shadowRoot.addEventListener("keydown", (ev) => {
            P.tour.keydown(this, ev);
            if (!ev.defaultPrevented) this._tabKey(ev);
          });
          /* #672: the Settings draft follows typing; a change redraws (dirty mark, band preview) */
          const typed = (ev, redraw) => { const t = ev.composedPath ? ev.composedPath()[0] : ev.target; if (t && t.getAttribute) P.settings.input(this, t, redraw); };
          this.shadowRoot.addEventListener("input", (ev) => typed(ev, false));
          this.shadowRoot.addEventListener("change", (ev) => {
            const t = ev.composedPath ? ev.composedPath()[0] : ev.target;
            if (t && t.hasAttribute && t.hasAttribute("data-plan-hour")) {
              this._set({ hour: t.value === "" ? null : Number(t.value) });
            } else if (t && t.hasAttribute && t.hasAttribute("data-advice-kind")) {
              this._set({ adviceKind: t.value, adviceStatus: "", advicePage: 0 });
            } else if (t && t.hasAttribute && t.hasAttribute("data-advice-status")) {
              this._set({ adviceStatus: t.value, advicePage: 0 });
            } else typed(ev, true);
          });
        }
        const ids = M.resolveEntities(this._hass, this._config);
        if (this._adviceEntry !== ids.control) {
          this._adviceEntry = ids.control;
          Object.assign(this._ui, { adviceKind: "", adviceStatus: "", advicePage: 0, adviceReplaced: false });
        }
        const entry = dcmDiagEntry(this._hass, ids);
        P.settings.syncEntry(this, entry);
        const st = ids.plan && this._hass.states[ids.plan];
        const weather = this._hass.states[st?.attributes?.weather_entity];
        const sv = ids.savings && this._hass.states[ids.savings];
        const hw = ids.dhw_usage && this._hass.states[ids.dhw_usage];
        const hc = ids.heat_cost_total && this._hass.states[ids.heat_cost_total];      /* #672: the cost lines refresh too */
        const ctl = ids.control && this._hass.states[ids.control];
        const capId = ctl?.attributes?.espaltherma_power_limit?.entity;
        const cap = capId && this._hass.states[capId];
        const solar = ids.solar && this._hass.states[ids.solar];
        const lang = (this._hass.locale && this._hass.locale.language) || this._hass.language || "";
        const user = this._hass.user;
        const hwReg = ids.dhw_usage && this._hass.entities && this._hass.entities[ids.dhw_usage];
        const hwEntry = hwReg && (hwReg.config_entry_id || dcmDiagEntry(this._hass, { dhw_usage: ids.dhw_usage }));
        const boostEntry = this._hass.connected !== false && user && user.is_admin === true && typeof hwEntry === "string" && hwEntry ? hwEntry : null;
        const cycle = ids.cycle_state && this._hass.states[ids.cycle_state];
        const liveFlags = ["source_stale", "defrost_active", "dhw_active"]
          .map((key) => this._hass.states[cycle?.attributes?.entity_map?.binary_sensor?.[key]]?.state);
        const emhass = M.emhassBridge(this._hass, ids);
        const emhassReg = this._hass.entities?.[ids.emhass];
        const emhassState = this._hass.states[ids.emhass];
        const emhassMapping = emhassState?.attributes?.bridge?.mapping;
        const emhassScope = ids.emhass ? JSON.stringify([ids.emhass, emhassReg?.device_id,
          emhassReg?.config_entry_id, emhassMapping?.entry_id, emhassMapping?.revision]) : null;
        const zone = this._hass.config?.time_zone;
        const currency = this._hass.config?.currency;
        // A selected room or helper can become invalid before DCM publishes
        // its next plan. Only these two bounded health inputs affect redraw;
        // unrelated HA state updates must not invalidate the entire card.
        const healthInputs = ["room", "target"].map(kind => {
          const id = st?.attributes?.planner_health?.[kind]?.entity;
          const source = id && this._hass.states[id];
          const reg = id && this._hass.entities?.[id];
          return [id, source?.state, source?.attributes?.unit_of_measurement, source?.attributes?.temperature,
            source?.attributes?.temperature_unit, source?.attributes?.restored, reg?.platform, reg?.id, reg?.disabled_by];
        });
        const sig = JSON.stringify([this._hass.connected, zone, currency, this._hass.config?.unit_system?.temperature, healthInputs, emhassScope, emhass?.status, emhass?.api_connected, emhassState?.last_updated, ids.cycle_state, ids.control, cycle?.state, cycle?.last_updated,
          cycle?.last_reported, cycle?.attributes?.restored, liveFlags, this._hass.entities?.[ids.control]?.config_entry_id]) + JSON.stringify(this._ui) + "#" + (entry || "-") + "#" + (boostEntry || "-") + "#" + lang + "#" + (user?.id || "-") + "#" + (user?.is_admin === true) + "#" + (st ? st.last_updated : "-") + "#" + (sv ? sv.last_updated : "-")
          + "#" + (weather?.last_updated || "-") + "#" + (hw ? hw.last_updated : "-") + "#" + (hc ? hc.last_updated : "-")
          + "#" + (ctl ? ctl.last_updated : "-") + "#" + (cap ? cap.last_updated : "-") + "#" + (solar ? solar.last_updated : "-");
        if (!force && sig === this._sig) return;
        this._sig = sig;
        // A service response can arrive before HA publishes the entity change.
        // Never let local feedback overwrite newer sensor data.
        const caps = hw?.attributes?.extra_boost;
        const scope = JSON.stringify(caps ?? null);
        const preview = this._boostResult;
        if (preview && (preview.entry !== boostEntry || preview.entity !== ids.dhw_usage || preview.scope !== scope)) {
          this._boostResult = null;
        }
        const mutation = this._boostMutation;
        if (mutation && (mutation.entry !== boostEntry || mutation.entity !== ids.dhw_usage ||
            mutation.scope !== scope || mutation.until <= Date.now() || ["unknown", "unavailable"].includes(hw?.state))) {
          this._boostMutation = null;
        }
        this._m = M.buildModel(this._hass, this._config, {...this._ui, boostPreview: this._boostResult?.answer,
          boostMutation: this._boostMutation?.answer});
        this._m.extraBoostScope = scope;
        this._m.extraBoostEntity = ids.dhw_usage;
        this.classList.toggle("hw-wide", !this._m.narrow && this.clientWidth >= NARROW_PX);
        this._m.extraBoostEntry = boostEntry;
        this._m.hwEntry = typeof hwEntry === "string" ? hwEntry : null;
        if (this._boostFeedback && (this._boostFeedback.entry !== boostEntry || this._boostFeedback.entity !== ids.dhw_usage)) this._boostFeedback = null;
        this._m.extraBoostFeedback = this._boostFeedback?.state;
        clearTimeout(this._hwExpiry);
        const waterExpiry = this._m.tab === "today" ? this._m.waterComfort?.expires ?? Infinity
          : Math.min(this._m.waterComfort?.expires ?? Infinity, this._m.extraBoost?.expires ?? Infinity,
            this._boostMutation ? this._boostMutation.until / 1000 : Infinity);
        if (this.isConnected && ["water", "today"].includes(this._m.tab) && Number.isFinite(waterExpiry)) {
          this._hwExpiry = setTimeout(() => this._draw(true), Math.max(50, waterExpiry * 1000 - Date.now() + 50));
        }
        clearTimeout(this._emhassExpiry);
        const emhassExpiry = Math.min(this._m.emhassPlan?.[0]?.end_utc ?? Infinity,
          this._m.emhassFeedbackExpiry ?? Infinity);
        if (this.isConnected && this._m.tab === "emhass" && Number.isFinite(emhassExpiry)) {
          // A disconnected or quiet HA stream must not leave expired plan slots or feedback on screen.
          const delay = Math.min(2147483647, Math.max(50, emhassExpiry * 1000 - Date.now() + 50));
          this._emhassExpiry = setTimeout(() => this._draw(true), delay);
        }
        this._m.stg = this._stg;
        this.classList.toggle("dp-dark", this._hass.themes?.darkMode === true);
        this._m.waterPage = this._ui.page;
        this._m.logKind = this._ui.logKind;
        const root = this.shadowRoot.getElementById("root");
        root.setAttribute("lang", this._m.lang);
        // Keep native disclosure state across a normal HA sensor refresh.
        this._m.folds = new Map(Array.from(root.querySelectorAll("details[data-dp-fold]"), (node) => [node.getAttribute("data-dp-fold"), node.open]));
        this._m.hwOpen = new Set(Array.from(root.querySelectorAll("details[data-hw-disclosure][open]"),
          (node) => node.getAttribute("data-hw-disclosure")));
        this._m.emhassOpen = new Set(emhassScope && this._emhassScope === emhassScope
          ? Array.from(root.querySelectorAll("details[data-emhass-disclosure][open]"),
            (node) => node.getAttribute("data-emhass-disclosure")) : []);
        this._emhassScope = emhassScope;
        this._m.settingsOpen = new Set(Array.from(root.querySelectorAll("details[data-settings-disclosure][open]"),
          (node) => node.getAttribute("data-settings-disclosure")));
        this._m.plannerContextOpen = !!root.querySelector("[data-planner-context][open]");
        this._m.healthOpen = root.querySelector("[data-planner-health-disclosure]")?.open;
        this._m.planHistoryOpen = !!root.querySelector("[data-plan-history][open]");
        this._m.planMoreOpen = !!root.querySelector("[data-plan-more][open]");
        this._m.costDetailsOpen = !!root.querySelector("[data-plan-cost][open]");
        this._m.savingsHistoryOpen = !!root.querySelector("[data-savings-history][open]");
        this._m.adviceDetailsOpen = new Set(Array.from(root.querySelectorAll("details[data-advice-details][open]"),
          (node) => node.getAttribute("data-advice-details")));
        this._m.controlOpen = new Set(Array.from(root.querySelectorAll("details[data-pc-disclosure][open]"),
          (node) => node.getAttribute("data-pc-disclosure")));
        this._m.controlClosed = new Set(Array.from(root.querySelectorAll("details[data-pc-disclosure]:not([open])"),
          (node) => node.getAttribute("data-pc-disclosure")));
        const ctlReg = this._hass.entities?.[ids.cycle_state];
        P.control.sync(this, this._m, ctlReg?.config_entry_id || dcmDiagEntry(this._hass, { cycle_state: ids.cycle_state }));
        P.asks.sync(this, this._m);
        this._m.tourAvailable = !this.preview && this._m.status === "ok";
        this._m.tour = P.tour.sync(this);
        if (this._m.status === "ok") {
          P.plan.prepare(this._m, this._m.planAttributes, this._ui);
          if (this._ui.planDay === "rolling" && !this._m.canRoll) {
            // A recovered rolling forecast has a different time axis.
            this._ui = { ...this._ui, planDay: "today", hour: null };
          }
          this._m.planWeather = P.plan.sync(this, this._m, st?.attributes || {});
        } else P.plan.release(this);
        clearTimeout(this._displayExpiry);
        const displayNow = Date.now() / 1000;
        const rollingStart = M.num(st?.attributes?.rolling?.start);
        const displayDeadlines = this._m.tab === "today"
          ? [this._m.today?.live?.expires, this._m.today?.scalarExpiry, this._m.today?.auto?.rate ? this._m.today?.tariff?.expires : null]
          : this._m.tab === "plan" && this._m.canRoll && rollingStart !== null ? [rollingStart + 1800] : [];
        if (this._m.status === "ok" && ["today", "plan"].includes(this._m.tab)) {
          const attrs = this._m.planAttributes || {};
          const made = M.num(attrs.ts) ?? M.num(attrs.now);
          // Ordinary plans, not only rolling plans, become stale without
          // an HA event. The active price hour can also change in-place.
          if (made !== null) displayDeadlines.push(made + P.today.STALE_S);
          displayDeadlines.push(M.num(attrs.end), M.num(attrs.battery_advice?.valid_until), M.num(attrs.house_demand?.end),
            M.num(attrs.rolling?.price_evidence?.current_valid_until));
          if (this._m.tab === "today") displayDeadlines.push(P.health?.model(this._m)?.nextExpiry);
          for (const input of Object.values(attrs.input_freshness || {})) {
            if (["cached", "partial"].includes(input?.status)) displayDeadlines.push(M.num(input.covered_until_ts));
          }
          const current = this._m.tl?.price?.find(r => r.ts <= displayNow && r.ts + 3600 > displayNow);
          if (current) displayDeadlines.push(current.ts + 3600);
        }
        if (this._m.tab === "control") {
          const roomStop = P.control.nativeStatus(this._m)?.roomStop;
          if (roomStop?.own_plan === true) displayDeadlines.push(M.num(roomStop.until));
        }
        // Redraw even when HA sends no new events. Wait beyond inclusive
        // boundaries and never schedule a loop for already expired data.
        const upcoming = displayDeadlines.filter((at) => Number.isFinite(at) && at >= displayNow);
        if (this.isConnected && upcoming.length) {
          const delay = Math.min(2147483647, Math.max(50, (Math.min(...upcoming) - displayNow) * 1000 + 50));
          this._displayExpiry = setTimeout(() => this._draw(true), delay);
        }
        dcmPatch(root, R.render(this._m));
        P.control.mount(this);
        for (const hourPicker of root.querySelectorAll("[data-plan-hour]")) {
          const index = this._m.tab === "plan" && hourPicker.closest(".plan-page")
            ? this._m.planHour?.i : this._ui.hour;
          hourPicker.value = index == null ? "" : String(index);
        }
        this._diagInfo = { lang: this._m.lang, ids: this._m.ids };
        this._diagDraw();
        if (!this._setup && window.DcmSetup) {
          this._setup = window.DcmSetup.mount(this, { card: "planner", version: CARD_VERSION, host: this.shadowRoot.querySelector("ha-card"),
            root, diagBox: this._diagBox, headerSettings: true, inlineSettings: () => this._m?.tab === "settings",
            info: () => this._diagInfo, entry: dcmDiagEntry,
            onSettings: () => this._set({ tab: "settings" }), onControl: () => this._set({ tab: "control" }) });      /* #672: the panel links to the Settings tab */
        }
        if (this._setup) this._setup.draw();
        const bar = root.querySelector(".dp-tabs"), on = bar?.querySelector("[aria-selected=true]");
        if (on && bar.scrollWidth > bar.clientWidth) bar.scrollLeft = on.offsetLeft - (bar.clientWidth - on.offsetWidth) / 2;
        this._helpFold();
        /* after the Setup panel: the tab reuses its get_card_setup response */
        if (this._m.tab === "settings") P.settings.ensure(this, entry);
        if (this.isConnected && this._m.status === "ok") P.advice.follow(this, entry);
      }

      /* The checks, documents and diagnostics below the card belong to the Help fold of Settings (#1828). */
      _helpFold() {
        const root = this.shadowRoot, fold = root.querySelector('[data-dp-fold="s-help"]');
        root.querySelector("ha-card").classList.toggle("dp-shut", !!fold && !fold.open);
      }

      /* keyboard: the selected tab keeps the focus after the redraw */
      _focusTab(tab) {
        const b = this.shadowRoot?.querySelector(`.tab[data-tab="${tab === "plan" ? "today" : tab}"]`);   /* the plan is a page of Today */
        if (b && b.focus) b.focus({ preventScroll: true });
      }

      _tabKey(event) {
        const tab = event.target?.closest?.(".tab[data-tab]");
        if (!tab || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
        const tabs = R.visibleTabs(this._m);
        const index = tabs.indexOf(tab.dataset.tab);
        if (index < 0) return;
        let next;
        if (event.key === "Home") next = 0;
        else if (event.key === "End") next = tabs.length - 1;
        else if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
          const rtl = getComputedStyle(tab).direction === "rtl";
          const offset = (event.key === "ArrowRight") !== rtl ? 1 : -1;
          next = (index + offset + tabs.length) % tabs.length;
        } else return;
        event.preventDefault();
        this._set({ tab: tabs[next], hour: null });
        this._focusTab(tabs[next]);
      }

      _set(patch) {
        if (patch.tab && this._tour?.step !== patch.tab) P.tour.leave(this);
        if (patch.tab === "settings" && this._m?.tab !== "settings") {
          this._previousPlannerTab = this._m?.tab;
          if (this._stg?.unconfirmedSettings) this._stg.refreshUnconfirmed = true;
        }
        if (patch.tab) this._ui.page = "";
        Object.assign(this._ui, patch);
        this._draw(true);
      }

      async _extraHotWater(action) {
        const boost = this._m?.extraBoost, entry = this._m?.extraBoostEntry;
        if (this._hass?.connected === false || !entry || !boost || this._m.tab !== "water" || this._boostFeedback?.state === "busy") return;
        const allowed = {preview: boost.canPreview, request: boost.canRequest, cancel: boost.canCancel};
        if (!Object.hasOwn(allowed, action) || allowed[action] !== true ||
            (action === "cancel" && !boost.requestId)) return;
        const entity = this._m.extraBoostEntity, scope = this._m.extraBoostScope;
        const pending = {entry, entity, state: "busy"};
        this._boostFeedback = pending;
        this._boostResult = null;
        this._draw(true);
        try {
          const result = await this._hass.callWS({type: "call_service", domain: "daikin_cycle_ml",
            service: action === "cancel" ? "cancel_dhw_boost" : "request_dhw_boost",
            service_data: action === "request" ? {entry_id: entry, mode: "queue"} :
              action === "cancel" ? {entry_id: entry, request_id: boost.requestId} : {entry_id: entry}, return_response: true});
          const answer = result?.response;
          const states = action === "preview" ? ["preview", "unavailable", "satisfied"]
            : ["scheduled", "ask_pending", "waiting_readback", "active", "return_pending", "recovery",
              "satisfied", "cancelled", "expired", "unavailable", "idle"];
          if (!states.includes(answer?.state)) throw new Error("Missing hot-water request status");
          if (this._boostFeedback === pending) {
            if (action === "preview") this._boostResult = {entry, entity, scope, answer};
            else this._boostMutation = {entry, entity, scope, answer, until: Date.now() + 15000};
            this._boostFeedback = null;
          }
        } catch {
          if (this._boostFeedback === pending) this._boostFeedback = {entry, entity, state: "error"};
        }
        this._draw(true);
      }

      _onClick(ev) {
        const path = ev.composedPath ? ev.composedPath() : [ev.target];
        for (const el of path) {
          if (!el || !el.getAttribute) continue;
          const day = el.getAttribute("data-plan-day");
          if (day === "today" || day === "tomorrow" || day === "rolling") {
            this._set({planDay: day, hour: null, ...(el.getAttribute("data-tab") === "plan" ? {tab:"plan"} : {})});
            this.shadowRoot.querySelector(`[data-plan-day="${day}"]`)?.focus?.({preventScroll: true});
            return;
          }
          const slot = el.getAttribute("data-plan-slot");
          if (slot !== null) {
            this._set({hour: Number(slot)});
            this.shadowRoot.querySelector(".plan-hour")?.scrollIntoView?.({block: "nearest"});
            return;
          }
          const tourAction = el.getAttribute("data-tour-action");
          if (tourAction) { P.tour.click(this, tourAction); return; }
          if ((el.getAttribute("data-st") !== null || el.getAttribute("data-stp") !== null) && P.settings.click(this, el)) return;
          if (el.hasAttribute("data-planner-settings") && !el.hasAttribute("data-tab")) {
            this._set({ tab: this._m.tab === "settings" ? this._previousPlannerTab || "today" : "settings" });
            if (this._m.tab !== "settings") this._focusTab(this._m.tab);
            return;
          }
          if (P.asks.click(this, el) || P.target.click(this, el) || P.week.click(this, el) || P.control.click(this, el)) return;
          const boost = el.getAttribute("data-hw-boost");
          if (boost) { if (!el.disabled) this._extraHotWater(boost); return; }
          const tab = el.getAttribute("data-tab");
          if (tab) {
            // The Control tab also leaves the function being edited, like Back.
            if (this._pc?.profile) {
              if (this._nativePanel?.dirty && !window.confirm(this._nativePanel.say.leave)) return;
              this._pc.profile = null;
            }
            const kb = this.shadowRoot.activeElement === el;   /* keyboard (or a focused tab): keep the focus on it */
            this._set({ tab, hour: null });
            if (kb) this._focusTab(tab);
            return;
          }
          const advicePage = el.getAttribute("data-advice-page");
          if (advicePage !== null) {
            if (!el.disabled) this._set({ advicePage: Number(advicePage) });
            return;
          }
          if (el.hasAttribute("data-advice-toggle")) {
            this._set({ adviceReplaced: !this._ui.adviceReplaced, adviceStatus: "", advicePage: 0 });
            return;
          }
          const logHour = el.getAttribute("data-log-hour");
          if (logHour !== null && this._m?.tab === "advice") {
            this._set({ tab: "plan", planDay: "today", hour: Number(logHour) });
            this._focusTab("plan");
            return;
          }
          const page = el.getAttribute("data-dp-page"), logKind = el.getAttribute("data-log-kind");      /* #1828 */
          if (page !== null) { this._set({ page }); this.shadowRoot.querySelector("[data-dp-page]")?.focus?.({ preventScroll: true }); return; }
          if (logKind) { this._set({ logKind, advicePage: 0 }); return; }
          const sp = el.getAttribute("data-sp");                 /* #672: the Savings period */
          if (sp) { this._set({ sp }); return; }
          if (el.getAttribute("data-act") === "tl") {            /* the timeline folds; the state survives redraws */
            ev.preventDefault();
            this._set({ tl: !(this._m && this._m.today && this._m.today.tlOpen) });
            return;
          }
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

      _schema(configured) {
        const tabs = M.TABS.filter((tab) => tab !== "emhass" || configured);
        const T = P.i18n.en, opt = (v, l) => ({ value: v, label: l });
        return [
          { name: "device_id", selector: { device: { integration: M.DOMAIN } } },
          { name: "title", selector: { text: {} } },
          { name: "default_tab", selector: { select: { mode: "dropdown", options: tabs.map((t) => opt(t, T.tabs[t])) } } },
          { name: "language", selector: { select: { mode: "dropdown", options: [opt("", "Auto (Home Assistant)"), opt("en", "English"), opt("nl", "Nederlands"), opt("fr", "Français"), opt("it", "Italiano"), opt("de", "Deutsch"), opt("pl", "Polski")] } } },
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
            const deviceChanged = this._config.device_id !== cfg.device_id;
            this._config = cfg;
            if (deviceChanged) this._render();
            this.dispatchEvent(new CustomEvent("config-changed", { detail: { config: cfg }, bubbles: true, composed: true }));
          });
          this.appendChild(this._form);
        }
        this._form.hass = this._hass;
        const configured = M.emhassBridge(this._hass, M.resolveEntities(this._hass, this._config));
        this._form.schema = this._schema(configured);
        const data = Object.assign({}, this._config);
        if (data.default_tab === "emhass" && !configured) {
          data.default_tab = "today";
        }
        this._form.data = data;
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
      name: "Daikin Cycle ML · Planner & Control",
      description: "Today on one time axis: prices, sun, outside and tank temperature, runs and the plan (hot water at a cheaper hour, pre-heat and coast), with the saving of each action.",
      preview: true,
      documentationURL: "https://github.com/elRadix/daikin_cycle_ml/tree/main/dashboard/cards/daikin-planner-card",
    });
  }
  window.__dcmPlannerBoot = define;
  define();
})();
