// Commissioning and explicitly enrolled unattended operation. HA checks the current administrator on every command.
(() => {
  const name = "dcm-native-commission";
  const CARD_VERSION = "1.2.0";
  if (customElements.get(name)) return;
  class Commission extends HTMLElement {
    static get version() { return CARD_VERSION; }
    setConfig({entity, feedback}) {
      if (![entity, feedback].every(v => /^sensor\.[a-z0-9_]+$/.test(v)))
        throw new Error("Specify the cycle sensor as entity and the independent sensor as feedback.");
      this.config = {entity, feedback};
      this.session = null;
      this.render();
    }
    set hass(hass) {
      this.ha = hass;
      const id = hass.states[this.config?.entity]?.attributes.configured_entry_id ||
        hass.entities?.[this.config?.entity]?.config_entry_id;
      const key = hass.user?.is_admin && id ? id : null;
      if (key !== this.entry || this.user !== hass.user?.id) {
        this.entry = key;
        this.user = hass.user?.id;
        this.session = null;
        this.render();
        this.poll();
      }
    }
    connectedCallback() { this.poll(); }
    disconnectedCallback() { clearTimeout(this.timer); }
    poll() {
      clearTimeout(this.timer);
      const s = this.session;
      if (this.entry && this.isConnected && (!s || (s.autonomous && s.autonomous !== "off"))) {
        this.timer = setTimeout(() => this.run("status"), s ? 15000 : 1500);
      }
    }
    async run(action, extra = {}) {
      if (this.busy || !this.entry) return;
      clearTimeout(this.timer);
      this.busy = true;
      const {entry, user, config} = this;
      this.querySelectorAll("button").forEach(b => b.disabled = true);
      const send = (method, fields) => this.ha.callWS({
        type: "daikin_cycle_ml/native_commission", entry_id: entry, action: method, ...fields
      });
      try {
        const payload = action === "review" ? {feedback: config.feedback} :
          ["status", "stop_unattended"].includes(action) ? {} : {ticket: this.session.ticket, ...extra};
        let result = await send(action, payload);
        if (result.phase === "queued") {
          await new Promise(resolve => setTimeout(resolve, 600));
          result = await send("status", {});
        }
        if (entry !== this.entry || user !== this.user || config !== this.config) return;
        if (result.feedback && result.feedback !== config.feedback && !result.autonomous) throw new Error("Check the configured feedback sensor.");
        this.session = action === "cancel" && result.phase === "shadow" ? null : result;
        this.render();
      } catch (error) {
        this.render(String(error.message || "Check the current status before continuing.").replaceAll("_", " "));
      } finally {
        this.busy = false;
        if (this.session) this.poll();
      }
    }
    render(error) {
      this.replaceChildren();
      const card = document.createElement("ha-card");
      this.append(card);
      card.style.cssText = "padding:20px;display:grid;gap:12px";
      const add = (tag, text) => {
        const el = document.createElement(tag);
        el.textContent = text;
        card.append(el);
        return el;
      };
      add("strong", "Native control · Comfort Trim");
      if (!this.entry) {
        add("span", "An administrator and an available cycle sensor are required.");
        return;
      }
      const button = (label, fn) => {
        const b = add("button", label);
        b.style.cssText = "padding:12px;border:1px solid currentColor;border-radius:10px;background:transparent;color:var(--primary-color);cursor:pointer";
        b.onclick = fn;
        return b;
      };
      if (error) add("span", error).style.color = "var(--error-color)";
      const s = this.session;
      if (s?.autonomous && s.autonomous !== "off") {
        add("strong", "Unattended · " + s.autonomous);
        add("span", "Control phase · " + s.phase);
        add("span", "Feedback · " + s.feedback);
        if (s.reason) add("span", s.reason.replaceAll("_", " "));
        if (s.pending) add("span", "An adjustment or return remains open. Check the equipment if feedback stops.");
        if (s.autonomous !== "stopping")
          button("Stop unattended control", () => this.run("stop_unattended"));
        else {
          add("span", "New adjustments blocked. Check the original automation after the safe return.");
          if (s.pending) {
            button("Verify an already completed local return", () => {
              const value = window.prompt("Only after local recovery. Verify there are no outstanding device commands and enter the actual original reading from the equipment.");
              if (value?.trim() && Number.isFinite(Number(value)) &&
                  window.confirm("The local control is stable and all commands have finished. Verify the return and restore the original automation?"))
                this.run("reconcile_stopped", {verified_local_restore: true, measured: Number(value)});
            });
          }
        }
      } else if (s?.autonomous === "off" && s.pending) {
        add("span", "Recovery required. Check the physical setting and outstanding command.");
      } else if (!s || ["shadow", "restored"].includes(s.phase)) {
        if (s) add("span", s.phase === "restored" ? "Return confirmed. Original automation restored." : "Legacy control retained.");
        if (s?.phase === "restored" && s.repeated < 2)
          add("span", "Unattended control needs repeated sensor reports during both parts of an Act trial.");
        if (s?.can_enable) {
          add("span", "Optional unattended Act · The permission persists across restarts. One step at a time, with automatic return when comfort recovers or the cooldown period ends. A fault can leave the step in place.");
          const label = add("label", " I verified that this independent device sensor reports repeatedly without command echoes.");
          const verified = document.createElement("input");
          verified.type = "checkbox";
          label.prepend(verified);
          const enable = button("Enable unattended Act", () => {
            if (verified.checked && window.confirm("Allow repeated adjustments and returns without further approval on " + s.target + " using " + s.feedback + "?"))
              this.run("enable_unattended", {authorize_unattended: true, verified_independent_reports: true});
          });
          enable.disabled = true;
          verified.onchange = () => { enable.disabled = !verified.checked; };
        }
        add("span", "Review one adjustment and its return. Stay with the equipment until restoration is confirmed.");
        button("Review without writing", () => this.run("review"));
      } else {
        const unit = s.unit === "kelvin_delta" ? "K" : "°C";
        add("strong", [s.backend, s.phase.replaceAll("_", " ")].join(" · "));
        add("span", s.target + " · " + s.original + " → " + s.requested + " → " + s.original + " " + unit);
        add("span", "Independent sensor · " + s.feedback);
        const step = {
          review: ["approve_" + s.mode, "Approve one " + s.mode + " step and pause the automation"],
          sending: ["confirm_adjustment", "Confirm the adjusted value"],
          held: ["restore", "Return to the original value"],
          returning: ["confirm_return", "Confirm return and restore the automation"]
        }[s.phase];
        if (step) {
          if (["sending", "returning"].includes(s.phase))
            add("span", "For unattended qualification, wait for a second independent sensor report at least one second after the value changes, then confirm the physical reading.");
          if (s.phase === "review") {
            add("span", "Verify the device, main zone, independent readback, limits and exclusive control. ESPAltherma requires verified RAM-only operation. Approval expires in 90 seconds.");
          }
          const label = add("label", "Enter the current reading from the equipment in " + unit + " ");
          const field = document.createElement("input");
          field.type = "number";
          field.step = "any";
          field.required = true;
          field.autocomplete = "off";
          label.append(field);
          button(step[1], () => {
            if (!field.reportValidity()) return;
            const data = {measured: field.valueAsNumber};
            if (s.phase === "review") {
              if (!window.confirm("I verified the physical pairing, independent feedback, operating limits and exclusive control. Apply this one step now?")) return;
              data.verified_pairing_and_limits = true;
            }
            this.run(step[0], data);
          });
        }
        if (["review", "active", "disabled"].includes(s.phase))
          button("Cancel and restore legacy control", () => this.run("cancel"));
      }
      button("Refresh or resume this session", () => this.run("status"));
    }
  }
  customElements.define(name, Commission);
})();

// A separate read-only control surface needs only the installation's cycle sensor.
(() => {
  const name = "dcm-native-preferences";
  const CARD_VERSION = "1.2.0";
  if (customElements.get(name)) return;
  const labels = {
    en: ["Native advice", "Off", "Advise", "Save", "Undo last change", "Refresh",
      "These settings affect advice only. Equipment control and automations are unchanged.",
      "Settings saved", "Administrator access and a cycle sensor are required.", "Priority", "Settings verified", "Available for advice", "No native owner"],
    nl: ["Eigen advies", "Uit", "Advies", "Opslaan", "Laatste wijziging herstellen", "Vernieuwen",
      "Alleen het advies verandert. De bediening en automatiseringen blijven hetzelfde.",
      "Instellingen opgeslagen", "Beheerderstoegang en een cyclussensor zijn vereist.", "Prioriteit", "Instellingen gecontroleerd", "Beschikbaar voor advies", "Geen eigen bediening"],
    it: ["Consigli nativi", "Off", "Consiglia", "Salva", "Annulla modifica", "Aggiorna",
      "Queste impostazioni modificano solo i consigli. I comandi e le automazioni restano invariati.",
      "Impostazioni salvate", "Sono necessari un amministratore e un sensore di ciclo.", "Priorità",
      "Impostazioni verificate", "Disponibile per consigli", "Nessun controllo nativo"],
    fr: ["Conseils natifs", "Désactivé", "Conseiller", "Enregistrer", "Annuler la modification", "Actualiser",
      "Ces réglages concernent uniquement les conseils. La commande et les automatisations restent inchangées.",
      "Réglages enregistrés", "Un accès administrateur et un capteur de cycle sont requis.", "Priorité", "Réglages vérifiés", "Conseil disponible", "Commande native inactive"]
  };
  const display = text => String(text).replaceAll("_", " ");
  class Preferences extends HTMLElement {
    static get version() { return CARD_VERSION; }
    setConfig({entity}) {
      if (!/^sensor\.[a-z0-9_]+$/.test(entity)) throw new Error("Specify a cycle sensor.");
      this.entity = entity;
      this.reset();
    }
    set hass(ha) {
      this.ha = ha;
      const id = ha.user?.is_admin && (ha.states[this.entity]?.attributes.configured_entry_id ||
        ha.entities?.[this.entity]?.config_entry_id);
      const key = [id, ha.user?.id, ha.language].join("/");
      if (key !== this.key) {
        this.reset();
        this.key = key;
        this.entry = id;
        this.words = labels[ha.language] || labels.en;
        this.render();
        if (id) this.load();
      }
    }
    reset() {
      this.key = this.view = this.selected = this.entry = this.request = null;
      this.replaceChildren();
    }
    async load(action = "read_profiles", data = {}) {
      if (this.request || !this.entry) return;
      const token = this.request = {};
      this.querySelectorAll("button,select,input").forEach(el => { el.disabled = true; });
      try {
        const response = await this.ha.callWS({type:"daikin_cycle_ml/native_commission",
          entry_id:this.entry, action, ...data});
        if (this.request !== token) return;
        this.view = response;
        this.render(action === "read_profiles" ? "" : this.words[7]);
      } catch (e) {
        if (this.request !== token) return;
        this.view = null;
        this.render(display(e.message || "Refresh required"));
      } finally {
        if (this.request === token) this.request = null;
      }
    }
    render(note = "") {
      this.replaceChildren();
      const w = this.words;
      const add = (parent, tag, text = "") => {
        const el = document.createElement(tag);
        el.textContent = text;
        parent.append(el);
        return el;
      };
      const card = add(this, "ha-card");
      card.style.cssText = "display:grid;grid-template-columns:minmax(0,1fr);gap:12px;padding:18px;font:14px/1.45 var(--paper-font-body1_-_font-family,sans-serif);overflow-wrap:anywhere";
      const field = (tag, text, parent = card) => {
        const el = add(parent, tag, text);
        el.style.cssText = "box-sizing:border-box;min-width:0;padding:9px;border:1px solid var(--divider-color,#aaa);border-radius:8px;color:inherit;background:var(--card-background-color,white);font:inherit";
        return el;
      };
      add(card, "strong", w[0]).style.fontSize = "18px";
      if (!this.entry) { add(card, "span", w[8]); return; }
      add(card,"span",w[6]);
      if (note) add(card, "strong", note).setAttribute("role", "status");
      if (this.view) {
        const {profiles, revision, review} = this.view;
        const menu = field("select");
        menu.setAttribute("aria-label", w[0]);
        for (const key of Object.keys(profiles).sort()) add(menu,"option",display(key)).value = key;
        if (profiles[this.selected]) menu.value = this.selected;
        const feature = this.selected = menu.value;
        menu.onchange = () => { this.selected = menu.value; this.render(); };
        const row = profiles[feature];
        const summary = review.coordination || {};
        const words = window.DaikinPlannerCardParts?.control?.detailText;
        const l = words?.[this.ha.language] || words?.en;
        if (l) add(card, "span", this.entry + " · " + l[10] + " " + (row.mode === "advise" ? w[2] : w[1])
          + " · " + l[11] + " " + (row.effective === "advise" ? w[2] : w[1]));
        if (this.view.ownership) {
          const owner = this.view.ownership;
          add(card, "span", "Comfort Trim · " + (owner === "unclaimed" ? w[12] : display(owner)));
        }
        if (row.eligibility && !row.reason)
          add(card, "span", row.eligibility === "verified_settings" ? w[10] : w[11]);
        add(card, "span", [row.source, row.effective, "v" + revision, row.reason,
          summary.decisions?.[feature]].filter(Boolean).map(display).join(" · "));
        if (summary.priority) add(card, "span", w[9] + " · " + display(summary.priority));
        if (summary.forecast) {
          const f = summary.forecast;
          add(card, "span", f.low_c.toFixed(1) + "–" + f.high_c.toFixed(1) + " °C · " +
            new Date(f.through * 1000).toLocaleTimeString(this.ha.language));
        }
        const form = add(card, "form");
        form.style.cssText = "display:grid;grid-template-columns:minmax(0,1fr);gap:10px";
        const mode = field("select", "", form);
        mode.setAttribute("aria-label", "Mode");
        add(mode,"option",w[1]).value = "off";
        add(mode,"option",w[2]).value = "advise";
        mode.value = row.mode;
        const inputs = {};
        for (const [k,spec] of Object.entries(row.fields)) {
          const label = add(form, "label", display(k) + (spec.unit ? " (" + spec.unit + ")" : ""));
          label.style.cssText = "display:grid;align-items:center;gap:8px;grid-template-columns:1fr 40%";
          const control = inputs[k] = field(spec.choices.length ? "select" : "input", "", label);
          if (spec.choices.length) for (const v of spec.choices) add(control,"option",display(v)).value = v;
          else if (spec.grid) {
            control.type = "number";
            [control.min, control.max, control.step] = spec.grid;
          } else if (spec.group === "boolean") {
            control.type = "checkbox";
            control.checked = row.values[k];
          }
          control.value = row.values[k];
          control.required = control.type !== "checkbox";
        }
        const payload = {feature, revision, scope:row.scope};
        if (row.reason === "binding_changed") {
          const reset = field("button","Start fresh with current source · Off");
          reset.onclick = () => {
            if (window.confirm("Keep the old revision in history and start with the current source in Off mode?"))
              this.load("reset_profile",payload);
          };
        }
        const save = field("button",w[3],form);
        save.style.background = "var(--primary-color,#05689d)";
        save.style.color = "var(--text-primary-color,white)";
        form.onsubmit = e => {
          e.preventDefault();
          const values = {};
          for (const [k,el] of Object.entries(inputs)) values[k] = el.type === "checkbox" ?
            el.checked : el.type === "number" ? el.valueAsNumber : el.value;
          this.load("save_profile", {...payload, mode:mode.value, values});
        };
        if (row.undo) {
          const undo = field("button",w[4],form);
          undo.type = "button";
          undo.onclick = () => this.load("undo_profile",payload);
        }
        if (row.reason) form.querySelectorAll("button,select,input").forEach(el => { el.disabled = true; });
      }
      field("button",w[5]).onclick = () => this.load();
    }
  }
  customElements.define(name, Preferences);
})();
