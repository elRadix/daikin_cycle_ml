// Supervised commissioning. HA checks the current administrator on every command.
(() => {
  const name = "dcm-native-commission";
  if (customElements.get(name)) return;
  class Commission extends HTMLElement {
    setConfig({entity, feedback}) {
      if (![entity, feedback].every(v => /^sensor\.[a-z0-9_]+$/.test(v)))
        throw new Error("Specify the cycle sensor as entity and the independent sensor as feedback.");
      this.config = {entity, feedback};
      this.session = null;
      this.render();
    }
    set hass(hass) {
      this.ha = hass;
      const id = hass.states[this.config?.entity]?.attributes.configured_entry_id;
      const key = hass.user?.is_admin && id ? id : null;
      if (key !== this.entry || this.user !== hass.user?.id) {
        this.entry = key;
        this.user = hass.user?.id;
        this.session = null;
        this.render();
      }
    }
    async run(action, extra = {}) {
      if (this.busy || !this.entry) return;
      this.busy = true;
      const {entry, user, config} = this;
      this.querySelectorAll("button").forEach(b => b.disabled = true);
      const send = (method, fields) => this.ha.callWS({
        type: "daikin_cycle_ml/native_commission", entry_id: entry, action: method, ...fields
      });
      try {
        const payload = action === "review" ? {feedback: config.feedback} :
          action === "status" ? {} : {ticket: this.session.ticket, ...extra};
        let result = await send(action, payload);
        if (result.phase === "queued") {
          await new Promise(resolve => setTimeout(resolve, 600));
          result = await send("status", {});
        }
        if (entry !== this.entry || user !== this.user || config !== this.config) return;
        if (result.feedback !== config.feedback) throw new Error("Check the configured feedback sensor.");
        this.session = action === "cancel" && result.phase === "shadow" ? null : result;
        this.render();
      } catch (error) {
        this.render(String(error.message || "Check the current status before continuing.").replaceAll("_", " "));
      } finally {
        this.busy = false;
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
      };
      if (error) add("span", error).style.color = "var(--error-color)";
      const s = this.session;
      if (!s || ["shadow", "restored"].includes(s.phase)) {
        if (s) add("span", s.phase === "restored" ? "Return confirmed. Original automation restored." : "Legacy control retained.");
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
