// Commissioning and explicitly enrolled unattended operation. HA checks the current administrator on every command.
(() => {
  const name = "dcm-native-commission";
  const CARD_VERSION = "1.1.0";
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
