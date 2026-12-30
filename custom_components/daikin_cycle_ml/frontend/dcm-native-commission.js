// Commissioning and explicitly enrolled unattended operation. HA checks the current administrator on every command.
(() => {
  const name = "dcm-native-commission";
  const CARD_VERSION = "1.2.3";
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
            add("span", "Verify the device, main zone, independent readback, limits and exclusive control. ESPAltherma requires verified RAM-only operation. Approval expires in 30 minutes.");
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
  const CARD_VERSION = "1.9.1";
  if (customElements.get(name)) return;
  const labels = {
    en: ["Native advice", "Off", "Advise", "Save", "Undo last change", "Refresh",
      "These settings affect advice only. Equipment control and automations are unchanged.",
      "Settings saved", "Administrator access and a cycle sensor are required.", "Priority", "Settings verified", "Available for advice", "No native owner"],
    pl: ["Zalecenia wbudowane", "Wyłączone", "Zalecenia", "Zapisz", "Cofnij ostatnią zmianę", "Odśwież",
      "Te ustawienia wpływają tylko na zalecenia. Sterowanie urządzeniem i automatyzacje pozostają bez zmian.",
      "Ustawienia zapisane", "Wymagany jest dostęp administratora i czujnik cyklu.", "Priorytet", "Ustawienia sprawdzone", "Dostępne dla zaleceń", "Brak kontroli DCM"],
    nl: ["Eigen advies", "Uit", "Advies", "Opslaan", "Laatste wijziging herstellen", "Vernieuwen",
      "Alleen het advies verandert. De bediening en automatiseringen blijven hetzelfde.",
      "Instellingen opgeslagen", "Beheerderstoegang en een cyclussensor zijn vereist.", "Prioriteit", "Instellingen gecontroleerd", "Beschikbaar voor advies", "Geen eigen bediening"],
    it: ["Consigli nativi", "Off", "Consiglia", "Salva", "Annulla modifica", "Aggiorna",
      "Queste impostazioni modificano solo i consigli. I comandi e le automazioni restano invariati.",
      "Impostazioni salvate", "Sono necessari un amministratore e un sensore di ciclo.", "Priorità",
      "Impostazioni verificate", "Disponibile per consigli", "Nessun controllo nativo"],
    de: ["Native Empfehlungen", "Aus", "Beraten", "Speichern", "Änderung verwerfen", "Aktualisieren",
      "Diese Einstellungen ändern nur die Empfehlungen. Befehle und Automationen bleiben unverändert.",
      "Einstellungen gespeichert", "Ein Administrator und ein Taktsensor sind erforderlich.", "Priorität",
      "Einstellungen geprüft", "Für Empfehlungen verfügbar", "Keine native Steuerung"],
    fr: ["Conseils natifs", "Désactivé", "Conseiller", "Enregistrer", "Annuler la modification", "Actualiser",
      "Ces réglages concernent uniquement les conseils. La commande et les automatisations restent inchangées.",
      "Réglages enregistrés", "Un accès administrateur et un capteur de cycle sont requis.", "Priorité", "Réglages vérifiés", "Conseil disponible", "Commande native inactive"]
  };
  const lang = () => (document.documentElement.lang || "en").slice(0, 2);
  const display = (text, language = lang()) => window.DcmNativeWords?.code(language, String(text)) || String(text).replaceAll("_", " ");
  const option = (value, language) => window.DcmNativeWords?.option(language, value) || display(value, language);
  const trim = "damped_lwt_comfort_trim";
  const friendly = {
    en: ["Comfort trim", "Adjusts leaving water, not your room thermostat.", "Advice mode", "Room comfort",
      "Settings copied from your older automation", "Main room target", "Own target", "Current room target",
      "Comfort margin (deadband)", "Within this margin, no adjustment is needed.", "Advanced",
      "Water correction, temperature limits and wait time", "Minimum water correction", "Maximum water correction",
      "Minimum leaving-water temperature", "Maximum leaving-water temperature", "Wait between adjustments",
      "Example based on the displayed target and saved margin; safeguards may narrow the effective limits.",
      "Room target unavailable", "Save settings", "Effective status", "Nothing to import.",
      "Configured margin preview", "Default", "Saved preference", "Own room target",
      "You set the main room target once, in Settings → Devices & services → Daikin Cycle ML → Configure → Device.",
      "There is no main room target yet, so this function does nothing. Set it in Settings → Devices & services → Daikin Cycle ML → Configure → Device, or choose an own target.",
      "from your DCM settings", "from the Daikin controller"],
    pl: ["Korekta komfortu", "Zmienia temperaturę zasilania, a nie termostat pokojowy.", "Tryb zaleceń", "Komfort w pomieszczeniu",
      "Ustawienia skopiowane ze starszej automatyzacji", "Główna temperatura pokojowa", "Własna temperatura", "Obecna temperatura zadana",
      "Margines komfortu (strefa nieczułości)", "W tym zakresie korekta nie jest potrzebna.", "Zaawansowane",
      "Korekta wody, granice temperatury i czas oczekiwania", "Minimalna korekta wody", "Maksymalna korekta wody",
      "Minimalna temperatura zasilania", "Maksymalna temperatura zasilania", "Odstęp między zmianami",
      "Przykład na podstawie wyświetlanej temperatury zadanej i zapisanego marginesu; zabezpieczenia mogą zawęzić rzeczywiste granice.",
      "Temperatura zadana niedostępna", "Zapisz ustawienia", "Rzeczywisty stan", "Nie ma nic do zaimportowania.",
      "Podgląd ustawionego marginesu", "Domyślnie", "Zapisane ustawienie", "Własna temperatura pokojowa",
      "Główną temperaturę pokojową ustawiasz raz: Ustawienia → Urządzenia i usługi → Daikin Cycle ML → Konfiguruj → Urządzenie.",
      "Nie ma jeszcze głównej temperatury pokojowej, więc ta funkcja nic nie robi. Ustaw ją w: Ustawienia → Urządzenia i usługi → Daikin Cycle ML → Konfiguruj → Urządzenie albo wybierz własną temperaturę.",
      "z ustawień DCM", "ze sterownika Daikin"],
    nl: ["Comfortcorrectie", "Past het aanvoerwater bij, niet je kamerthermostaat.", "Adviesmodus", "Kamercomfort",
      "Instellingen overgenomen uit je oude automatisering", "Algemeen kamerdoel", "Eigen doel", "Huidig kamerdoel",
      "Comfortmarge (deadband)", "Binnen deze marge is bijsturen niet nodig.", "Geavanceerd",
      "Correctiegrenzen, aanvoerwater en wachttijd", "Minimale aanvoerwatercorrectie", "Maximale aanvoerwatercorrectie",
      "Ondergrens aanvoerwater", "Bovengrens aanvoerwater", "Wachttijd tussen aanpassingen",
      "Voorbeeld bij het getoonde doel en de ingestelde marge; veiligheidsgrenzen blijven leidend.",
      "Kamerdoel niet beschikbaar", "Instellingen opslaan", "Effectieve status", "Je hoeft niets te importeren.",
      "Voorbeeld van ingestelde marge", "Standaard", "Opgeslagen voorkeur", "Eigen kamerdoel",
      "Het algemene kamerdoel stel je één keer in: Instellingen → Apparaten & diensten → Daikin Cycle ML → Configureren → Apparaat.",
      "Er is nog geen algemeen kamerdoel, dus deze regeling doet niets. Stel het in bij Instellingen → Apparaten & diensten → Daikin Cycle ML → Configureren → Apparaat, of kies een eigen doel.",
      "uit je DCM-instellingen", "van de Daikin-regelaar"],
    fr: ["Ajustement confort", "Ajuste l’eau de départ, pas le thermostat d’ambiance.", "Mode de conseil", "Confort ambiant",
      "Réglages repris de votre ancienne automatisation", "Consigne principale", "Consigne propre", "Consigne d’ambiance actuelle",
      "Marge de confort (zone neutre)", "Aucun ajustement nécessaire dans cette marge.", "Avancé",
      "Correction, limites de température et délai", "Correction d’eau minimale", "Correction d’eau maximale",
      "Température de départ minimale", "Température de départ maximale", "Délai entre ajustements",
      "Exemple basé sur la consigne et la marge affichées ; les limites de sécurité restent prioritaires.",
      "Consigne indisponible", "Enregistrer les préférences", "État effectif", "Rien à importer.",
      "Aperçu de la marge configurée", "Par défaut", "Préférence enregistrée", "Consigne d’ambiance propre",
      "La consigne principale se règle une seule fois : Paramètres → Appareils et services → Daikin Cycle ML → Configurer → Appareil.",
      "Il n’y a pas encore de consigne principale, donc cette fonction ne fait rien. Réglez-la dans Paramètres → Appareils et services → Daikin Cycle ML → Configurer → Appareil, ou choisissez une consigne propre.",
      "de vos réglages DCM", "du régulateur Daikin"],
    it: ["Correzione comfort", "Regola l’acqua di mandata, non il termostato ambiente.", "Modalità consiglio", "Comfort ambiente",
      "Impostazioni copiate dalla vecchia automazione", "Obiettivo principale", "Obiettivo proprio", "Obiettivo ambiente attuale",
      "Margine di comfort (banda morta)", "In questo margine non serve correggere.", "Avanzate",
      "Correzione, limiti acqua e attesa", "Correzione acqua minima", "Correzione acqua massima",
      "Temperatura di mandata minima", "Temperatura di mandata massima", "Attesa fra correzioni",
      "Esempio basato su obiettivo e margine mostrati; i limiti di sicurezza hanno priorità.",
      "Obiettivo non disponibile", "Salva preferenze", "Stato effettivo", "Niente da importare.",
      "Anteprima margine configurato", "Predefinito", "Preferenza salvata", "Obiettivo ambiente proprio",
      "L’obiettivo principale si imposta una volta sola: Impostazioni → Dispositivi e servizi → Daikin Cycle ML → Configura → Dispositivo.",
      "Non c’è ancora un obiettivo principale, quindi questa funzione non fa nulla. Impostalo in Impostazioni → Dispositivi e servizi → Daikin Cycle ML → Configura → Dispositivo, oppure scegli un obiettivo proprio.",
      "dalle impostazioni DCM", "dal regolatore Daikin"],
    de: ["Komfortkorrektur", "Passt das Vorlaufwasser an, nicht den Raumthermostat.", "Empfehlungsmodus", "Raumkomfort",
      "Einstellungen aus deiner alten Automation übernommen", "Allgemeines Raumziel", "Eigenes Ziel", "Aktuelles Raumziel",
      "Komfortspanne (Totband)", "Innerhalb dieser Spanne ist keine Korrektur nötig.", "Erweitert",
      "Korrektur, Wassergrenzen und Wartezeit", "Minimale Wasserkorrektur", "Maximale Wasserkorrektur",
      "Minimale Vorlauftemperatur", "Maximale Vorlauftemperatur", "Wartezeit zwischen Korrekturen",
      "Beispiel anhand des gezeigten Ziels und der Spanne; Sicherheitsgrenzen haben Vorrang.",
      "Ziel nicht verfügbar", "Einstellungen speichern", "Tatsächlicher Status", "Nichts zu importieren.",
      "Vorschau der eingestellten Spanne", "Standard", "Einstellung gespeichert", "Eigenes Raumziel",
      "Das allgemeine Raumziel stellst du einmal ein: Einstellungen → Geräte & Dienste → Daikin Cycle ML → Konfigurieren → Gerät.",
      "Es gibt noch kein allgemeines Raumziel, darum macht diese Funktion nichts. Stelle es unter Einstellungen → Geräte & Dienste → Daikin Cycle ML → Konfigurieren → Gerät ein oder wähle ein eigenes Ziel.",
      "aus deinen DCM-Einstellungen", "vom Daikin-Regler"],
  };
  // The same names as the Control tab (tests/test_1576_planner_check.py).
  const names = {
    en: ["Room start / stop", "Mild-weather guard", "Smart hot water", "Solar boost", "Efficient Heating Timing", "Learning-phase guard", "Heating-curve sync", "Quiet Hours"],
    pl: ["Start / stop według pomieszczenia", "Ochrona przy łagodnej pogodzie", "Inteligentna CWU", "Doładowanie słoneczne", "Ogrzewanie w najlepszym czasie", "Ochrona etapu uczenia", "Synchronizacja krzywej grzewczej", "Godziny ciszy"],
    nl: ["Kamerregeling", "Bewaking bij zacht weer", "Slim warm water", "Zonneboost", "Slim verwarmen op het juiste uur", "Bewaking leerfase", "Stooklijn synchroniseren", "Stille uren"],
    fr: ["Démarrage / arrêt sur la température ambiante", "Protection par temps doux", "Eau chaude intelligente", "Boost solaire", "Chauffer au bon moment", "Protection de l’apprentissage", "Synchronisation de la courbe de chauffe", "Heures silencieuses"],
    it: ["Avvio / arresto su temperatura ambiente", "Protezione per clima mite", "Acqua calda intelligente", "Boost solare", "Riscaldamento al momento giusto", "Protezione fase di apprendimento", "Sincronizzazione curva climatica", "Ore silenziose"],
    de: ["Start / Stopp nach Raumtemperatur", "Schutz bei mildem Wetter", "Intelligentes Warmwasser", "Solar-Boost", "Zum richtigen Zeitpunkt heizen", "Schutz der Lernphase", "Abgleich der Heizkurve", "Ruhezeiten"],
  };
  const list = ["room_temp_climate_start_stop", "mild_weather_turnover_guard", "smart_hot_water", "solar_boost",
    "cheap_hours_preheat", "learning_phase_guard", "p1p2_curve_sync", "quiet_hours"];
  const everyday = ["setpoint", "hysteresis", "turnover_fallback", "min_hold_minutes", "strategy", "boost_k",
    "max_room_c", "offset_up_k", "battery_first_soc", "peak_limit_kw", "import_tolerance_kw", "room_up_k",
    "low_amb", "high_amb", "low_amb_lwt", "high_amb_lwt"];
  const everydayLabels = {
    en: ["Room target", "Switching margin", "Outdoor threshold", "Minimum hold", "Hot-water strategy", "Extra boost",
      "Maximum room temperature", "Water correction for solar", "Minimum battery charge", "Peak demand limit", "Grid import tolerance",
      "Room temperature boost", "Cold outdoor point", "Mild outdoor point", "Water target at cold point", "Water target at mild point"],
    pl: ["Temperatura zadana", "Margines przełączania", "Próg temperatury zewnętrznej", "Minimalny czas utrzymania", "Strategia CWU", "Dodatkowe dogrzewanie",
      "Maksymalna temperatura w pomieszczeniu", "Korekta wody przy nadwyżce słonecznej", "Minimalny poziom naładowania baterii", "Limit szczytowego poboru", "Dopuszczalny pobór z sieci",
      "Podniesienie temperatury pokojowej", "Zimny punkt zewnętrzny", "Łagodny punkt zewnętrzny", "Temperatura wody w punkcie zimnym", "Temperatura wody w punkcie łagodnym"],
    nl: ["Kamerdoel", "Schakelmarge", "Buitentemperatuurgrens", "Minimale wachttijd", "Warmwaterstrategie", "Extra opwarming",
      "Maximale kamertemperatuur", "Watercorrectie bij zon", "Minimale batterijlading", "Pieklimiet", "Toegelaten netafname",
      "Extra kamertemperatuur", "Koud buitenpunt", "Zacht buitenpunt", "Waterdoel bij koud buitenpunt", "Waterdoel bij zacht buitenpunt"],
    fr: ["Consigne d’ambiance", "Marge de commutation", "Seuil extérieur", "Temps de maintien minimal", "Stratégie eau chaude", "Boost supplémentaire",
      "Température ambiante maximale", "Correction eau avec surplus solaire", "Charge minimale de la batterie", "Limite de pointe", "Tolérance d’import réseau",
      "Hausse de température ambiante", "Point extérieur froid", "Point extérieur doux", "Consigne eau au point froid", "Consigne eau au point doux"],
    it: ["Obiettivo ambiente", "Margine di commutazione", "Soglia esterna", "Tempo minimo di mantenimento", "Strategia acqua calda", "Aumento extra",
      "Temperatura ambiente massima", "Correzione acqua con surplus solare", "Carica minima della batteria", "Limite di picco", "Tolleranza prelievo dalla rete",
      "Aumento temperatura ambiente", "Punto esterno freddo", "Punto esterno mite", "Obiettivo acqua al punto freddo", "Obiettivo acqua al punto mite"],
    de: ["Raumziel", "Schaltspanne", "Außenschwelle", "Minimale Haltezeit", "Warmwasserstrategie", "Zusätzliche Anhebung",
      "Maximale Raumtemperatur", "Wasserkorrektur bei Solarüberschuss", "Minimale Batterieladung", "Spitzenlimit", "Toleranz für Netzbezug",
      "Anhebung der Raumtemperatur", "Kalter Außenpunkt", "Milder Außenpunkt", "Wasserziel am kalten Punkt", "Wasserziel am milden Punkt"],
  };
  const permissions = {
    en: ["Ask", "Automatic", "Equipment permissions are managed separately in Control."],
    pl: ["Pytaj", "Automatycznie", "Uprawnienia do sterowania urządzeniem ustawisz osobno na karcie Sterowanie."],
    nl: ["Vragen", "Automatisch", "Toestemming voor bediening stel je apart in onder Regeling."],
    fr: ["Demander", "Automatique", "L’autorisation de commande se règle séparément dans Pilotage."],
    it: ["Chiedi", "Automatico", "I permessi di controllo si gestiscono separatamente in Controllo."],
    de: ["Fragen", "Automatisch", "Steuerungsberechtigungen werden separat unter Steuerung verwaltet."],
  };
  const detail = `[data-profile-form] input,[data-profile-form] button,[data-profile-form] select{max-width:100%}
    [data-profile-form] button{min-height:44px}
    [data-profile-form] .pf-panel{display:grid;grid-template-columns:minmax(0,1fr);gap:8px;min-width:0;padding:12px;border:1px solid var(--divider-color,#dce7ef);border-radius:11px}
    [data-profile-form] .pf-tint{background:var(--secondary-background-color,#eef5fb)}
    [data-profile-form] .pf-row{display:grid;grid-template-columns:minmax(0,1fr) minmax(72px,32%);gap:8px;align-items:center;padding-top:5px}
    [data-profile-form] .pf-choices,[data-profile-form] .pf-range{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:4px}
    [data-profile-form] .pf-modes{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(115px,100%),1fr));gap:4px;
      padding:3px;background:var(--card-background-color,#fff);border-radius:8px}
    [data-profile-form] .pf-modes button{border-color:var(--divider-color,#aaa)!important;min-height:44px;padding:5px;font-size:12px}
    [data-profile-form] .pf-modes button[aria-pressed=true]{border-color:var(--primary-color,#05689d)!important;
      background:var(--secondary-background-color,#e4f2fb);font-weight:700}
    [data-profile-form] .pf-modes button:disabled{opacity:.68}
    [data-profile-form] .pf-range{grid-template-columns:repeat(3,minmax(0,1fr));text-align:center;padding:5px;background:var(--secondary-background-color,#eef5fb);border-radius:6px}
    [data-profile-form] small{color:var(--secondary-text-color,#50677a)}
    [data-profile-form] h3,[data-profile-form] p{margin:0}
    [data-profile-form] details>:is(small,strong,span){display:block;margin-top:6px}
    [data-profile-form] summary{font-weight:700;cursor:pointer}
    .pf-toolbar{display:flex;flex-wrap:wrap;gap:6px;align-items:center;justify-content:space-between}
  `;
  // #1559: what Save and Refresh did, always next to the button that was pressed.
  const barText = {
    en: {peakLocked:"Stop this function and wait for its original setting to be independently confirmed before saving a peak limit. Then save in Advice mode.", peakUnsupported:"Per-function peak limits are not supported in Ask or Automatic. Advice stores the limit; it does not enforce it. Clear the limit before Ask or Automatic. For a planning constraint use Planner Settings → Grid peak; it is not a physical power limiter.", peakStop:"Stop to change peak limit", live:"This function stays on. New values apply as soon as you save.", locked:"Grey settings: tap “{stop}” first.",
      water:"An extra hot-water run is under way. Save again when it is finished.", back:"Back to Control", leave:"Leave without saving your changes?", dirty:"Not saved yet", saving:"Saving…", busy:"Checking…",
      fresh:"Refreshed at {t}", kept:"Refreshed at {t}. Your changes are not saved yet.", failed:"Not saved. Your changes are still here.",
      unread:"Could not refresh. Try again.", refused:"Not changed.", conflict:"These settings changed elsewhere. Tap Refresh; your changes stay.",
      offline:"Connection lost. Your changes stay here.", online:"Connected again", device:"Device and connection", more:"More info", now:"Now", chosen:"Chosen"},
    pl: {peakLocked:"Zatrzymaj tę funkcję i poczekaj na niezależne potwierdzenie przywrócenia pierwotnego ustawienia. Następnie zapisz limit w trybie zaleceń.", peakUnsupported:"Limity szczytowe dla funkcji nie są obsługiwane w trybie Pytaj ani Automatycznie. Tryb zaleceń zapisuje limit, ale go nie egzekwuje. Wyczyść limit przed włączeniem sterowania. Ograniczenia planowania: Ustawienia planera → Szczyt sieciowy; to nie fizyczny ogranicznik mocy.", peakStop:"Zatrzymaj, aby zmienić limit szczytowy", live:"Funkcja nadal działa. Nowe wartości obowiązują po zapisaniu.", locked:"Szare ustawienia: najpierw wybierz „{stop}”.",
      water:"Trwa dodatkowe podgrzewanie wody. Zapisz ponownie po jego zakończeniu.", back:"Wróć do sterowania", leave:"Wyjść bez zapisywania zmian?", dirty:"Jeszcze nie zapisano", saving:"Zapisywanie…", busy:"Sprawdzanie…",
      fresh:"Odświeżono o {t}", kept:"Odświeżono o {t}. Twoje zmiany nie są jeszcze zapisane.", failed:"Nie zapisano. Twoje zmiany są nadal tutaj.",
      unread:"Nie udało się odświeżyć. Spróbuj ponownie.", refused:"Bez zmian.", conflict:"Te ustawienia zmieniono w innym miejscu. Wybierz Odśwież; Twoje zmiany pozostaną.",
      offline:"Utracono połączenie. Twoje zmiany pozostają tutaj.", online:"Ponownie połączono", device:"Urządzenie i połączenie", more:"Więcej informacji", now:"Teraz", chosen:"Wybrane"},
    nl: {peakLocked:"Stop deze regeling en wacht tot de oorspronkelijke toestelinstelling onafhankelijk bevestigd is hersteld. Sla daarna de pieklimiet op in Advies.", peakUnsupported:"Pieklimieten per regeling worden niet ondersteund in Vragen of Automatisch. Advies slaat de limiet op, maar handhaaft die niet. Wis de limiet voor Vragen of Automatisch. Gebruik Planner Instellingen → Netpiek voor een planningslimiet; dit is geen fysieke vermogensbegrenzer.", peakStop:"Stop om de pieklimiet te wijzigen", live:"De regeling blijft aan. Nieuwe waarden gelden zodra je opslaat.", locked:"Grijze instellingen: tik eerst op ‘{stop}’.",
      water:"Er loopt een extra warmwaterbeurt. Sla opnieuw op als die klaar is.", back:"Terug naar Regeling", leave:"Teruggaan zonder je wijzigingen op te slaan?", dirty:"Nog niet opgeslagen", saving:"Opslaan…", busy:"Controleren…",
      fresh:"Vernieuwd om {t}", kept:"Vernieuwd om {t}. Je wijzigingen zijn nog niet opgeslagen.", failed:"Niet opgeslagen. Je wijzigingen staan er nog.",
      unread:"Vernieuwen is niet gelukt. Probeer opnieuw.", refused:"Niet gewijzigd.", conflict:"Deze instellingen zijn elders gewijzigd. Tik op Vernieuwen; je wijzigingen blijven staan.",
      offline:"Verbinding kwijt. Je wijzigingen blijven staan.", online:"Weer verbonden", device:"Toestel en verbinding", more:"Meer info", now:"Nu", chosen:"Gekozen"},
    fr: {peakLocked:"Arrêtez cette fonction et attendez la confirmation indépendante du rétablissement du réglage initial. Enregistrez ensuite la limite en mode Conseil.", peakUnsupported:"Les limites de pointe par fonction ne sont pas prises en charge en mode Demander ou Automatique. Le mode Conseil enregistre la limite sans l’appliquer. Effacez la limite avant de commander. Pour une contrainte de planification, utilisez les paramètres du planificateur → Pointe réseau ; ce n’est pas un limiteur de puissance physique.", peakStop:"Arrêter pour modifier la limite de pointe", live:"La fonction reste active. Les nouvelles valeurs s’appliquent dès l’enregistrement.", locked:"Réglages grisés : touchez d’abord « {stop} ».",
      water:"Une chauffe d’eau supplémentaire est en cours. Enregistrez à nouveau quand elle est terminée.", back:"Retour au pilotage", leave:"Quitter sans enregistrer vos modifications ?", dirty:"Pas encore enregistré", saving:"Enregistrement…", busy:"Vérification…",
      fresh:"Actualisé à {t}", kept:"Actualisé à {t}. Vos modifications ne sont pas encore enregistrées.", failed:"Non enregistré. Vos modifications sont conservées.",
      unread:"Actualisation impossible. Réessayez.", refused:"Non modifié.", conflict:"Ces réglages ont changé ailleurs. Touchez Actualiser ; vos modifications restent.",
      offline:"Connexion perdue. Vos modifications restent ici.", online:"Connexion rétablie", device:"Appareil et liaison", more:"Plus d’infos", now:"Actuel", chosen:"Choisi"},
    it: {peakLocked:"Ferma la funzione e attendi una conferma indipendente del ripristino dell’impostazione originale. Salva quindi il limite in modalità Consiglio.", peakUnsupported:"I limiti di picco per funzione non sono supportati in Chiedi o Automatico. La modalità Consiglio salva il limite senza applicarlo. Cancella il limite prima di abilitare il controllo. Per un vincolo di pianificazione usa Impostazioni del planner → Picco di rete; non è un limitatore fisico della potenza.", peakStop:"Ferma per modificare il limite di picco", live:"La funzione resta attiva. I nuovi valori valgono appena salvi.", locked:"Impostazioni in grigio: tocca prima «{stop}».",
      water:"È in corso un riscaldamento extra dell’acqua. Salva di nuovo quando è finito.", back:"Torna a Controllo", leave:"Uscire senza salvare le modifiche?", dirty:"Non ancora salvato", saving:"Salvataggio…", busy:"Verifica…",
      fresh:"Aggiornato alle {t}", kept:"Aggiornato alle {t}. Le modifiche non sono ancora salvate.", failed:"Non salvato. Le modifiche sono ancora qui.",
      unread:"Aggiornamento non riuscito. Riprova.", refused:"Non modificato.", conflict:"Impostazioni cambiate altrove. Tocca Aggiorna; le tue modifiche restano.",
      offline:"Connessione persa. Le modifiche restano qui.", online:"Di nuovo connesso", device:"Dispositivo e collegamento", more:"Altre informazioni", now:"Ora", chosen:"Scelto"},
    de: {peakLocked:"Stoppe die Funktion und warte auf die unabhängige Bestätigung der ursprünglichen Einstellung. Speichere das Spitzenlimit danach im Beratungsmodus.", peakUnsupported:"Funktionsbezogene Spitzenlimits werden in Fragen oder Automatisch nicht unterstützt. Beratung speichert das Limit, setzt es aber nicht durch. Lösche das Limit vor der Steuerung. Für eine Planungsgrenze nutze Planner-Einstellungen → Netzspitze; das ist kein physischer Leistungsbegrenzer.", peakStop:"Stoppen, um das Spitzenlimit zu ändern", live:"Die Funktion läuft weiter. Neue Werte gelten, sobald du speicherst.", locked:"Graue Einstellungen: Tippe zuerst auf „{stop}“.",
      water:"Eine zusätzliche Warmwasserladung läuft. Speichere erneut, wenn sie fertig ist.", back:"Zurück zu Steuerung", leave:"Ohne Speichern zurückgehen?", dirty:"Noch nicht gespeichert", saving:"Wird gespeichert…", busy:"Wird geprüft…",
      fresh:"Aktualisiert um {t}", kept:"Aktualisiert um {t}. Deine Änderungen sind noch nicht gespeichert.", failed:"Nicht gespeichert. Deine Änderungen sind noch da.",
      unread:"Aktualisieren fehlgeschlagen. Versuche es erneut.", refused:"Nicht geändert.", conflict:"Diese Einstellungen wurden anderswo geändert. Tippe auf Aktualisieren; deine Änderungen bleiben.",
      offline:"Verbindung verloren. Deine Änderungen bleiben hier.", online:"Wieder verbunden", device:"Gerät und Verbindung", more:"Mehr Infos", now:"Aktuell", chosen:"Gewählt"},
  };
  const barStyle = `
    dcm-native-preferences{display:block;scroll-margin-top:64px}
    dcm-native-preferences .pf-top{position:sticky;top:var(--header-height,0px);z-index:3;display:flex;align-items:center;margin:0 -20px;padding:0 20px;background:var(--ha-card-background,var(--card-background-color,#fff));cursor:pointer}
    dcm-native-preferences .pf-top h2{flex:1;min-width:0;line-height:1.4}
    dcm-native-preferences .pf-back{width:34px;height:44px;margin:0 0 0 -10px;padding:0;border:0;background:none;color:var(--dp-link,var(--primary-color,#05689d));font-family:inherit;font-weight:400;font-size:26px;line-height:1;cursor:pointer}
    dcm-native-preferences h2:focus{outline:none}
    #root:has(~dcm-native-preferences){padding-bottom:0!important}
    .pf-back:focus-visible,.pf-bar button:focus-visible{outline:2px solid var(--primary-color,#05689d);outline-offset:-2px}
    .pf-bar{position:sticky;bottom:0;z-index:3;display:grid;gap:8px;margin:0 -20px -20px;padding:10px 20px calc(12px + env(safe-area-inset-bottom,0px));
      border-top:1px solid var(--dp-mid,var(--divider-color,#dce7ef));background:var(--ha-card-background,var(--card-background-color,#fff))}
    .pf-bar [data-profile-status]:empty{display:none}
    .pf-bar [data-profile-status]{padding:8px 10px;border-radius:8px;font-weight:600;background:var(--secondary-background-color,#eef5fb)}
    .pf-bar [data-kind=ok]{background:color-mix(in srgb,#20975f 17%,var(--card-background-color,#fff))}
    .pf-bar [data-kind=bad]{background:color-mix(in srgb,#c62828 15%,var(--card-background-color,#fff))}
    .pf-bar [data-kind=dirty]{background:color-mix(in srgb,#df9116 17%,var(--card-background-color,#fff))}
    .pf-buttons{display:flex;gap:8px}
    .pf-buttons button{flex:1 1 auto;min-height:44px;cursor:pointer}
    .pf-buttons button[data-act=save]{flex:3 1 auto;font-weight:700!important}
    dcm-native-preferences ha-card.pf-calm{padding:0 20px 20px!important;gap:10px!important;border:0;border-radius:0;box-shadow:none;background:none;font-size:15px!important;line-height:1.4}
    .pf-calm button:not(.pf-back,.pf-modes button,.dp-btn){border-radius:22px!important}
    .pf-calm input,.pf-calm select{border-radius:10px!important}
    .pf-calm [data-profile-form]{gap:0!important}
    .pf-calm [data-profile-form] .pf-panel{gap:8px;padding:0;border:0;border-radius:0;background:none}
    .pf-calm [data-profile-form] details.pf-panel,.pf-calm>details.pf-panel{border-top:1px solid var(--dp-mid,#eef1f4)}
    .pf-calm [data-profile-form] section.pf-panel{padding-bottom:14px}
    .pf-calm h3{margin:8px 0 0!important;font-size:16px}
    .pf-calm [data-profile-form] .pf-modes{display:grid;grid-template-columns:repeat(4,minmax(0,auto));gap:0;padding:3px;border-radius:24px;background:var(--dp-mid,#eef1f4)}
    .pf-calm [data-profile-form] .pf-modes button{min-height:44px;padding:10px 4px;border:0!important;border-radius:22px!important;background:none!important;color:inherit;font-size:13.5px;cursor:pointer;overflow-wrap:normal}
    .pf-calm [data-profile-form] .pf-modes button[aria-pressed=true]{background:var(--dp-on,#0a5a1c)!important;color:#fff!important;font-weight:700}
    .pf-calm details.pf-panel>summary{display:flex;align-items:center;gap:12px;min-height:44px;box-sizing:border-box;padding:12px 0;list-style:none;font-weight:700;font-size:15px;cursor:pointer}
    .pf-calm details.pf-panel>summary::-webkit-details-marker{display:none}
    .pf-calm details.pf-panel>summary>span{flex:1;min-width:0;overflow-wrap:anywhere}
    .pf-calm details.pf-panel>summary small{display:block;color:var(--dp-mut,#5f6670);font-size:13px;font-weight:400}
    .pf-calm details.pf-panel>summary small:empty{display:none}
    .pf-calm details.pf-panel>summary::after{content:"›";margin-left:auto;font-size:20px;font-weight:400;color:var(--dp-mut,#5f6670)}
    .pf-calm details.pf-panel[open]>summary::after{transform:rotate(90deg)}
    .pf-calm details.pf-panel[open]{padding-bottom:14px!important}
    .pf-calm [data-profile-form] .pf-row{grid-template-columns:minmax(0,1fr) minmax(72px,130px)}.pf-calm .pf-row input[type=checkbox]{justify-self:end;width:22px;height:22px}
    .pf-calm .dp-db small{display:block;margin-top:6px;color:var(--dp-body);font-size:14px}
    .pf-calm [data-pf-hero]>.dp-fold{margin-top:12px}
    .pf-calm .dp-big+div h2{margin:0;font-size:21px;line-height:1.25}
  `;
  class Preferences extends HTMLElement {
    static get version() { return CARD_VERSION; }
    setConfig({entity, feature, fixedFeature, title}) {
      if (!/^sensor\.[a-z0-9_]+$/.test(entity)) throw new Error("Specify a cycle sensor.");
      this.entity = entity;
      this.initialFeature = feature;
      this.fixedFeature = fixedFeature;
      this.heading = title;
      this.reset();
    }
    set hass(ha) {
      this.ha = ha;
      const id = ha.user?.is_admin && (ha.states[this.entity]?.attributes.configured_entry_id ||
        ha.entities?.[this.entity]?.config_entry_id);
      const user = ha.user?.id ?? null, language = ha.language;
      // Do not preserve an unidentifiable actor's draft across context changes.
      const key = JSON.stringify([id, user, ha.user?.is_admin === true, user === null ? language : null]);
      if (key !== this.key) {
        this.reset();
        this.key = key;
        this.entry = id;
        this.language = language;
        this.words = labels[language] || labels.en;
        this.render();
        if (id) this.load();
      } else if (language !== this.language) {
        this.language = language;
        this.words = labels[language] || labels.en;
        // A locale change does not establish a new user, entry or revision.
        // Leave an in-flight edit disabled; its eventual response renders afresh.
        if (this.request) this.pendingLanguage = true;
        else this.relocalize();
      } else this.refreshComfortTarget?.();
    }
    relocalize() {
      const focus = this.focusKey, draft = this.edited?.(), at = this.getRootNode()?.activeElement;
      const selection = focus && typeof at?.selectionStart === "number" ? [at.selectionStart, at.selectionEnd, at.selectionDirection] : null;
      this.render(focus, draft, selection);
      if (this.dirty) this.tell("dirty", this.say.dirty);
    }
    keepFocusedFieldVisible(field = this.getRootNode()?.activeElement) {
      // The sticky profile toolbar can cover a focused field even though it is
      // inside the browser viewport. Reposition only when the field overlaps it.
      if (!field?.closest("[data-profile-form]") || !this.contains(field) || field.closest(".pf-bar")) return;
      requestAnimationFrame(() => {
        if (this.getRootNode()?.activeElement !== field || !this.contains(field)) return;
        const target = field.getBoundingClientRect(), footer = this.querySelector(".pf-bar")?.getBoundingClientRect(),
          header = this.querySelector(".pf-top")?.getBoundingClientRect();
        if ((footer && target.bottom > footer.top && target.top < footer.bottom)
          || (header && target.top < header.bottom && target.bottom > header.top))
          field.scrollIntoView({block:"center",inline:"nearest",behavior:"instant"});
      });
    }
    constructor() {
      super();
      this.addEventListener("focusin", event => this.keepFocusedFieldVisible(event.target));
    }
    disconnectedCallback() { clearTimeout(this.proposalTimer); }
    reset() {
      clearTimeout(this.proposalTimer);
      this.key = this.view = this.entry = this.request = null;
      this.pendingLanguage = false;
      this.refreshComfortTarget = this.edited = null;
      this.shut = [];
      this.selected = this.initialFeature;
      this.replaceChildren();
    }
    clock(ts, language) {
      // Home Assistant's clock, like the rest of Planner, not the browser's.
      const opts = {hour: "2-digit", minute: "2-digit", hourCycle: "h23"};
      try { return new Intl.DateTimeFormat(language, {...opts, timeZone: this.ha?.config?.time_zone || undefined}).format(ts * 1000); }
      catch { return new Intl.DateTimeFormat(language, opts).format(ts * 1000); }
    }
    friendly(entity) {
      // Show the device name a user knows; keep the entity id for the tooltip and details.
      const state = this.ha?.states?.[entity];
      return state?.attributes?.friendly_name || entity;
    }
    async proposal(parent, feature, language) {
      // Native Ask: show the proposed change in plain words before it runs.
      // Nothing is sent without Approve; the exact service call stays under Details.
      const table = {
        en: ["Proposed change", "Approve", "Decline", "Back to the original value", "Now", "New", "Answer before", "More info", "On", "Off"],
        pl: ["Proponowana zmiana", "Zatwierdź", "Odrzuć", "Powrót do pierwotnej wartości", "Teraz", "Nowe", "Odpowiedz przed", "Więcej informacji", "Włączone", "Wyłączone"],
        nl: ["Voorgestelde ingreep", "Goedkeuren", "Weigeren", "Terug naar de oorspronkelijke waarde", "Nu", "Nieuw", "Antwoord vóór", "Meer info", "Aan", "Uit"],
        fr: ["Changement proposé", "Approuver", "Refuser", "Retour à la valeur d’origine", "Actuel", "Nouveau", "Répondre avant", "Plus d’infos", "Marche", "Arrêt"],
        it: ["Modifica proposta", "Approva", "Rifiuta", "Ritorno al valore originale", "Ora", "Nuovo", "Rispondi entro", "Altre informazioni", "Acceso", "Spento"]
      ,
        de: ["Vorgeschlagene Änderung", "Genehmigen", "Ablehnen", "Rückkehr zum ursprünglichen Wert", "Jetzt", "Neu", "Antworten bis", "Mehr Infos", "Ein", "Aus"]
      };
      const words = table[language] || table.en;
      const make = (tag, text, css, parent = box) => {
        const el = document.createElement(tag);
        if (text !== undefined) el.textContent = text;
        if (css) el.style.cssText = css;
        parent.append(el);
        return el;
      };
      const box = document.createElement("div");
      box.dataset.functionProposal = feature;
      box.style.cssText = "display:grid;grid-template-columns:1fr 1fr;gap:10px;min-width:0;padding:12px;"
        + "border:1px solid var(--primary-color,#05689d);border-radius:12px;background:var(--card-background-color,white)";
      parent.append(box);
      let offer;
      try {
        offer = await this.ha.callWS({type:"daikin_cycle_ml/native_commission", entry_id:this.entry,
          action:"function_status", feature});
      } catch (e) {
        box.textContent = display(e.message || "no_current_proposal", language);
        return;
      }
      if (!this.contains(box)) return;
      const notices = ({
        en: ["Request expired. Review the current proposal.", "Answer not confirmed. Check the current status.", "Refresh"],
        pl: ["Prośba wygasła. Sprawdź aktualną propozycję.", "Nie potwierdzono odpowiedzi. Sprawdź aktualny stan.", "Odśwież"],
        nl: ["Aanvraag verlopen. Bekijk het huidige voorstel.", "Antwoord niet bevestigd. Controleer de huidige status.", "Vernieuwen"],
        fr: ["Demande expirée. Vérifiez la proposition actuelle.", "Réponse non confirmée. Vérifiez l’état actuel.", "Actualiser"],
        it: ["Richiesta scaduta. Verifica la proposta attuale.", "Risposta non confermata. Verifica lo stato attuale.", "Aggiorna"]
      ,
        de: ["Anfrage abgelaufen. Prüfe den aktuellen Vorschlag.", "Antwort nicht bestätigt. Prüfe den aktuellen Status.", "Aktualisieren"]
      })[language] || ["Request expired.", "Answer not confirmed.", "Refresh"];
      const unavailable = index => {
        if (!this.contains(box)) return;
        const moveFocus = box.contains(box.getRootNode().activeElement);
        box.replaceChildren();
        const notice = make("span", notices[index], "grid-column:1/-1");
        notice.setAttribute("role", "status");
        const refresh = make("button", notices[2], "grid-column:1/-1;padding:10px");
        refresh.type = "button";
        refresh.onclick = () => this.load();
        if (moveFocus) refresh.focus({preventScroll:true});
      };
      const remaining = () => offer.expires * 1000 - Date.now();
      if (!Number.isFinite(offer.expires) || remaining() <= 0) return unavailable(0);
      clearTimeout(this.proposalTimer);
      this.proposalTimer = setTimeout(() => unavailable(0), remaining());
      const payload = offer.payload || {}, entity = payload.entity_id;
      const state = this.ha?.states?.[entity];
      const unit = state?.attributes?.unit_of_measurement || "";
      const operation = String(offer.service || "").split(".")[1] || "";
      const shown = value => {
        if (value === undefined || value === null || value === "") return "–";
        if (value === "on" || value === true) return words[8];
        if (value === "off" || value === false) return words[9];
        if (typeof value === "number" || /^-?\d+(\.\d+)?$/.test(String(value)))
          return new Intl.NumberFormat(language, {maximumFractionDigits: 1}).format(Number(value)) + (unit ? " " + unit : "");
        return display(String(value), language);
      };
      const after = payload.value ?? payload.option ?? payload.hvac_mode ?? payload.temperature
        ?? payload.operation_mode ?? (operation === "turn_on" ? "on" : operation === "turn_off" ? "off" : undefined);
      const span = "grid-column:1/-1;min-width:0;overflow-wrap:anywhere";
      make("strong", words[0] + (offer.returning ? " · " + words[3] : ""), span);
      const device = make("div", entity ? this.friendly(entity) : option(operation, language), span + ";font-size:15px");
      if (entity) device.title = entity;
      const change = make("div", undefined, span + ";display:flex;align-items:center;gap:12px;flex-wrap:wrap");
      const value = (label, text, strong) => {
        const cell = make("div", undefined, "display:grid;gap:2px", change);
        make("small", label, "color:var(--secondary-text-color,#5f6b76)", cell);
        make("span", text, "font-size:22px;font-weight:" + (strong ? "700" : "400"), cell);
      };
      value(words[4], shown(state?.state));
      make("span", "→", "font-size:22px;color:var(--secondary-text-color,#5f6b76)", change);
      value(words[5], shown(after), true);
      if (Number.isFinite(offer.expires))
        make("small", words[6] + " " + this.clock(offer.expires, language),
             span + ";color:var(--secondary-text-color,#5f6b76)");
      if (feature === "smart_hot_water" && !offer.returning) {
        const boundedReturn = {
          "en": "For a bounded native hot-water boost, approval includes the safe return to your own setting, without another reply.",
          "nl": "Bij een begrensde native warmwaterboost omvat je goedkeuring ook de veilige terugkeer naar je eigen instelling, zonder nieuw antwoord.",
          "fr": "Pour une relance native d’eau chaude limitée, votre accord comprend le retour sécurisé à votre réglage, sans autre réponse.",
          "it": "Per un aumento nativo limitato dell’acqua calda, l’approvazione comprende il ripristino sicuro della tua impostazione, senza un’altra risposta.",
          "de": "Bei einer zeitlich begrenzten nativen Warmwasseranhebung umfasst die Genehmigung auch die sichere Rückkehr zur eigenen Einstellung, ohne weitere Antwort.",
          "pl": "Przy ograniczonym czasowo natywnym dogrzaniu wody zgoda obejmuje również bezpieczny powrót do własnego ustawienia, bez kolejnej odpowiedzi."
        };
        make("small", boundedReturn[language] || boundedReturn.en, span);
      }
      for (const [index, action] of [[1, "function_approve"], [2, "function_decline"]]) {
        const b = make("button", words[index], "box-sizing:border-box;min-width:0;padding:10px;border:1px solid var(--divider-color,#aaa);"
          + "border-radius:8px;font:inherit;font-weight:600;cursor:pointer;"
          + (index === 1 ? "background:var(--primary-color,#05689d);color:var(--text-primary-color,white);border-color:transparent"
            : "background:var(--card-background-color,white);color:inherit"));
        b.type = "button";
        b.dataset.answer = action;
        b.onclick = async () => {
          if (!this.contains(box) || !this.isConnected || b.disabled) return;
          clearTimeout(this.proposalTimer);
          if (remaining() <= 0) return unavailable(0);
          box.querySelectorAll("button").forEach(el => { el.disabled = true; });
          try {
            await this.ha.callWS({type:"daikin_cycle_ml/native_commission", entry_id:this.entry,
              action, feature, ticket:offer.ticket});
          } catch {
            unavailable(1);
            return;
          }
          if (this.contains(box)) this.load();
        };
      }
      const more = make("details", undefined, span + ";color:var(--secondary-text-color,#5f6b76)");
      make("summary", words[7], "cursor:pointer", more);
      make("code", offer.service + " " + JSON.stringify(payload), "display:block;margin-top:6px;font-size:12px;overflow-wrap:anywhere", more);
    }
    get say() { return barText[this.ha?.language] || barText.en; }
    tell(kind, text, code) {
      const line = this.querySelector("[data-profile-status]");
      if (!line) return;
      line.dataset.kind = kind;
      line.textContent = text;
      if (code) line.title = code; else line.removeAttribute("title");
      this.keepFocusedFieldVisible();
    }
    // The connection dropped or Home Assistant restarts: keep what was typed.
    offline(lost) {
      if (this.inert === lost) return;
      this.inert = lost;
      this.tell(lost ? "bad" : "ok", lost ? this.say.offline : this.say.online);
    }
    get dirty() { return !!this.edited && Object.keys(this.edited()).length > 0; }
    get focusKey() {
      const at = this.getRootNode()?.activeElement;
      if (!at || !this.contains(at)) return null;
      return at.dataset.clockFocus ? `[data-clock-focus="${at.dataset.clockFocus}"]`
        : at.dataset.preference ? `[data-preference="${at.dataset.preference}"]`
        : at.dataset.act ? `[data-act="${at.dataset.act}"]` : "[data-profile-heading]";
    }
    focusField(focus, selection) {
      if (!focus) return;
      const field = this.querySelector(focus + ":not(:disabled)") || this.querySelector("[data-profile-heading]");
      field?.focus({preventScroll:true});
      if (selection && typeof field?.selectionStart === "number") field.setSelectionRange(...selection);
    }
    async load(action = "read_profiles", data = {}) {
      if (this.request || !this.entry) return;
      const token = this.request = {}, first = !this.view, reading = action === "read_profiles", t = this.say;
      const focus = this.focusKey, draft = reading && this.edited ? this.edited() : null;
      const at = this.getRootNode()?.activeElement;
      const selection = focus && typeof at?.selectionStart === "number" ? [at.selectionStart, at.selectionEnd, at.selectionDirection] : null;
      const held = [...this.querySelectorAll("button,select,input")].filter(el => !el.disabled && !el.hasAttribute("data-pc-profile"));
      held.forEach(el => { el.disabled = true; });
      if (!first) this.tell("busy", action === "save_profile" ? t.saving : t.busy);
      try {
        const response = await this.ha.callWS({type:"daikin_cycle_ml/native_commission",
          entry_id:this.entry, action, ...data});
        if (this.request !== token) return;
        this.view = response;
        const changed = draft && Object.keys(draft).length > 0;
        this.render(focus || this.focusKey, draft, selection);
        const time = this.clock(Date.now()/1000, this.ha.language), current = this.say;
        if (["save_profile","undo_profile","reset_profile"].includes(action)) this.tell("ok", this.words[7]);
        else if (!first) this.tell(changed ? "dirty" : "ok", (changed ? current.kept : current.fresh).replace("{t}", time));
      } catch (e) {
        if (this.request !== token) return;
        const code = String(e?.message || ""), current = this.say;
        if (first || this.pendingLanguage) this.render(focus || this.focusKey, this.edited?.(), selection);
        held.forEach(el => { el.disabled = false; });
        this.focusField(focus, selection);
        const next = code === "hot_water_pending" ? current.water
          : code === "peak_limit_stop_first" ? current.peakLocked
          : code === "peak_limit_advice_only" ? current.peakUnsupported
          : window.DaikinPlannerCardParts?.control?.functionHelp?.(this.ha.language, this.selected, code)?.next || "";
        this.tell("bad", /changed|revision|stale/.test(code) && !reading && !next ? current.conflict
          : [reading ? current.unread : action === "save_profile" ? current.failed : current.refused, next].filter(Boolean).join(" "), code);
      } finally {
        if (this.request === token) { this.request = null; this.pendingLanguage = false; }
      }
    }
    render(focus = this.focusKey, draft = null, selection = null) {
      // Rebuild in one go. Focus moves last: focusing a half-built form makes
      // the browser scroll, and the whole card seemed to jump (#1559).
      const key = el => el.dataset.fold || el.textContent, was = new Map([...this.querySelectorAll("details > summary")].map(el => [key(el), el.parentElement.open]));
      this.build();
      for (const el of this.querySelectorAll("details > summary")) if (was.has(key(el))) el.parentElement.open = was.get(key(el));
      if (draft) this.apply?.(draft);
      this.focusField(focus, selection);
    }
    // P1/P2 as a reserve for heating on/off (#1823). Its own permission, off by default.
    reserve(parent, info, payload, language) {
      const T = {
        en: ["P1/P2 as reserve", "Off. If the first connection stays silent, this function waits and heating comes back on when that connection returns.", "On. P1/P2 takes over when the first connection does not answer for 10 minutes. DCM goes back after 30 stable minutes, never during a change.", "In use now: the first connection stopped answering.", "Both connections control the same heat pump", "Allow P1/P2 as reserve", "Stop the reserve", "Not possible now"],
        pl: ["P1/P2 jako rezerwa", "Wyłączone. Gdy pierwsze połączenie milczy, funkcja czeka, a ogrzewanie włączy się po jego powrocie.", "Włączone. P1/P2 przejmuje sterowanie, gdy pierwsze połączenie nie odpowiada przez 10 minut. DCM wraca po 30 stabilnych minutach, nigdy w trakcie zmiany.", "Teraz w użyciu: pierwsze połączenie przestało odpowiadać.", "Oba połączenia sterują tą samą pompą ciepła", "Zezwól na P1/P2 jako rezerwę", "Wyłącz rezerwę", "Teraz niemożliwe"],
        nl: ["P1/P2 als reserve", "Uit. Zwijgt de eerste verbinding, dan wacht deze functie en gaat de verwarming pas weer aan als die verbinding terug is.", "Aan. P1/P2 neemt over als de eerste verbinding 10 minuten niet antwoordt. DCM gaat terug na 30 stabiele minuten, nooit tijdens een wijziging.", "Nu in gebruik: de eerste verbinding viel weg.", "Beide verbindingen bedienen dezelfde warmtepomp", "P1/P2 als reserve toestaan", "Reserve stoppen", "Nu niet mogelijk"],
        fr: ["P1/P2 en réserve", "Désactivé. Si la première connexion ne répond plus, la fonction attend et le chauffage ne revient qu’avec cette connexion.", "Activé. P1/P2 prend le relais si la première connexion ne répond pas pendant 10 minutes. DCM y revient après 30 minutes stables, jamais pendant un changement.", "Utilisé maintenant : la première connexion ne répondait plus.", "Les deux connexions commandent la même pompe à chaleur", "Autoriser P1/P2 en réserve", "Arrêter la réserve", "Impossible pour l’instant"],
        it: ["P1/P2 come riserva", "Disattivato. Se la prima connessione tace, la funzione attende e il riscaldamento si riaccende solo quando torna.", "Attivo. P1/P2 subentra se la prima connessione non risponde per 10 minuti. DCM torna dopo 30 minuti stabili, mai durante una modifica.", "In uso ora: la prima connessione non rispondeva più.", "Entrambe le connessioni comandano la stessa pompa di calore", "Consenti P1/P2 come riserva", "Ferma la riserva", "Ora non possibile"],
        de: ["P1/P2 als Reserve", "Aus. Schweigt die erste Verbindung, wartet die Funktion und die Heizung geht erst mit deren Rückkehr wieder an.", "Ein. P1/P2 übernimmt, wenn die erste Verbindung 10 Minuten nicht antwortet. DCM kehrt nach 30 stabilen Minuten zurück, nie während einer Änderung.", "Jetzt in Gebrauch: Die erste Verbindung ist ausgefallen.", "Beide Verbindungen steuern dieselbe Wärmepumpe", "P1/P2 als Reserve erlauben", "Reserve beenden", "Jetzt nicht möglich"],
      };
      const t = T[language] || T.en, on = info.state !== "off";
      const add = (to, tag, text) => { const el = document.createElement(tag); el.textContent = text; to.append(el); return el; };
      const box = add(parent, "div", "");
      box.dataset.reserve = info.state;
      box.style.cssText = "display:grid;gap:8px;justify-items:start;margin-top:8px";
      add(box, "strong", t[0]);
      add(box, "p", on ? t[2] : t[1]);
      if (info.state === "active") add(box, "p", t[3]);
      if (!on && !info.ticket) { add(box, "small", t[7] + " · " + display(info.reason, language)); return; }
      const button = document.createElement("button");
      button.type = "button"; button.className = "btn"; button.textContent = on ? t[6] : t[5];
      if (!on) {
        const line = add(box, "label", ""), tick = document.createElement("input");
        tick.type = "checkbox"; button.disabled = true;
        tick.onchange = () => { button.disabled = !tick.checked; };
        line.append(tick, " " + t[4]);
      }
      box.append(button);
      button.onclick = () => this.load(on ? "stop_reserve" : "authorize_reserve",
        on ? payload : {...payload, ticket: info.ticket, same_physical_pump: true});
    }
    // A fold line: what it is, and in small what it says now.
    title(summary, text, sub, key) {
      const span = document.createElement("span"), b = document.createElement("b"), small = document.createElement("small");
      b.textContent = text;
      small.textContent = sub || "";
      span.append(b, small);
      summary.append(span);
      summary.dataset.fold = key;
    }
    // Planner tells what this function does now (#1828); without Planner the line below says it.
    showHero() {
      const slot = this.querySelector("[data-pf-hero]"), html = this.hero?.() || "";
      if (!slot || slot.dataset.shown === html) return;
      const open = slot.querySelector("details")?.open;
      slot.innerHTML = html;
      slot.dataset.shown = html;
      if (open) slot.querySelector("details").open = true;
    }
    // Always the same last block: what happened, then the buttons.
    bar(parent, field) {
      const box = document.createElement("div");
      box.className = "pf-bar";
      const line = document.createElement("div"), buttons = document.createElement("div");
      line.dataset.profileStatus = "";
      line.setAttribute("role", "status");
      buttons.className = "pf-buttons";
      box.append(line, buttons);
      parent.append(box);
      return (act, text, run) => {
        const b = field("button", text, buttons);
        b.dataset.act = act;
        if (run) { b.type = "button"; b.onclick = run; }
        return b;
      };
    }
    build() {
      clearTimeout(this.proposalTimer);
      this.refreshComfortTarget = this.edited = this.apply = null;
      this.replaceChildren();
      const w = this.words;
      const add = (parent, tag, text = "") => {
        const el = document.createElement(tag);
        el.textContent = text;
        parent.append(el);
        return el;
      };
      add(this, "style", barStyle);
      const card = add(this, "ha-card");
      card.classList.toggle("pf-calm", !!this.fixedFeature);
      card.style.cssText = "display:grid;grid-template-columns:minmax(0,1fr);gap:12px;padding:18px;font:14px/1.45 var(--paper-font-body1_-_font-family,sans-serif);overflow-wrap:anywhere;overflow:visible";
      if (this.fixedFeature) {
        const top = add(card, "div"), back = add(top, "button", "‹");
        top.className = "pf-top";
        back.type = "button";
        back.className = "pf-back pc-setup-back";
        back.title = this.say.back;
        back.setAttribute("aria-label", this.say.back);
        top.setAttribute("data-pc-profile", "");      // the name beside the arrow goes back too
        back.setAttribute("data-pc-profile", "");
      }
      const field = (tag, text, parent = card) => {
        const el = add(parent, tag, text);
        el.style.cssText = "box-sizing:border-box;min-width:0;padding:9px;border:1px solid var(--divider-color,#aaa);border-radius:8px;color:inherit;background:var(--card-background-color,white);font:inherit";
        return el;
      };
      const heading = add(card.querySelector(".pf-top") || card, "h2", w[0]);
      heading.dataset.profileHeading = "";
      heading.tabIndex = -1;
      heading.style.cssText = "font-size:18px;margin:0";
      if (this.fixedFeature) add(card, "div").dataset.pfHero = "";
      this.showHero();
      if (!this.entry) { add(card, "span", w[8]); return; }
      if (!this.view) add(card,"span",w[6]);
      if (this.view) {
        const {profiles, revision, review} = this.view;
        const language = this.ha.language, text = friendly[language] || friendly.en;
        const name = key => this.heading && key === this.initialFeature ? this.heading : key === trim ? text[0] : (names[language] || names.en)[list.indexOf(key)] || display(key, language);
        const feature = this.selected = Object.hasOwn(profiles, this.selected) ? this.selected : Object.keys(profiles).sort()[0];
        const focused = this.querySelector("[data-profile-heading]");
        if (focused && feature) focused.textContent = this.fixedFeature ? name(feature) : w[0];
        if (!this.fixedFeature) {
          const menu = field("select");
          menu.setAttribute("aria-label", w[0]);
          for (const key of Object.keys(profiles).sort()) add(menu,"option",name(key)).value = key;
          menu.value = feature;
          menu.onchange = () => {
            if (this.dirty && !window.confirm(this.say.leave)) { menu.value = feature; return; }
            this.selected = menu.value;
            this.render();
          };
        }
        const row = profiles[feature];
        if (!row) { this.bar(card, field)("refresh", w[5], () => this.load()); return; }
        const isTrim = feature === trim, summary = review?.coordination || {};
        const policy = permissions[language] || permissions.en;
        const canRequest = row.source === "native" && !row.reason && (isTrim || this.view.functionAct === 1);
        const guard = feature === "learning_phase_guard";
        // Native Ask: the same enrollment as Act, but every new change waits for an answer.
        const canAsk = canRequest && !guard;
        const modeName = value => value === "act" ? policy[1] : value === "ask" ? policy[0] : value === "advise" ? w[2] : w[1];
        const words = window.DaikinPlannerCardParts?.control?.detailText;
        const L = window.DaikinPlannerCardParts?.words?.(language), wfill = window.DaikinPlannerCardParts?.model?.fill;
        const l = words?.[language] || words?.en;
        if (isTrim) add(card, "span", text[1]);
        const status = add(card, "div");
        status.hidden = this.fixedFeature && row.mode === row.effective;      // the panel above already says it
        status.className = "pf-toolbar";
        add(status, "strong", (row.mode === row.effective ? "" : this.say.chosen + ": " + modeName(row.mode) + " · ")
          + this.say.now + ": " + modeName(row.effective));
        const origin = add(card, "small", row.source === "imported" ? text[4] : row.eligibility === "verified_settings" ? text[24] : text[23]);
        const devices = {en:["Device","No device selected"],
        pl:["Urządzenie","Nie wybrano urządzenia"],nl:["Apparaat","Geen apparaat geselecteerd"],
          fr:["Appareil","Aucun appareil sélectionné"],it:["Dispositivo","Nessun dispositivo selezionato"],
          de:["Gerät","Kein Gerät ausgewählt"]};
        const [deviceLabel,missingDevice] = devices[language] || devices.en;
        const selected = row.device || row.function;
        const scheduledTank = feature === "smart_hot_water" && ["move","learned_timing"].includes(row.values?.strategy);
        const adapterName = {p1p2:"P1/P2",onecta:"Onecta",espaltherma_v2:"ESPAltherma v2",ha:"Home Assistant"}[selected?.backend || (scheduledTank ? "onecta" : "")];
        const targets = (selected?.targets || []).map(id => this.friendly(id));
        if (row.source !== "imported")
          add(card,"strong",deviceLabel+" · "+(adapterName ?
            adapterName+" · "+(targets.join(", ") || missingDevice) : missingDevice)).dataset.controlDevice = feature;
        const checked = row.eligibility && !row.reason
          ? add(card, "small", row.eligibility === "verified_settings" ? w[10] : w[11]) : null;
        if (row.reason) add(card, "span", display(row.reason, language));
        // The inventory is returned only by the authenticated administrative profile read.
        const labels = window.DaikinPlannerCardParts?.control?.routes;
        const guide = labels?.[language] || labels?.en;
        const schedule = feature === "quiet_hours";
        const tips = window.DaikinPlannerCardParts?.control?.functionHelp?.(
          language,feature,row.function?.state || row.reason,this.view.phases?.[feature],row.stopping,row.function,this.ha.config?.time_zone);
        if (tips && guide) {
          const note = add(card,"div");
          note.dataset.functionGuide = feature;
          add(note,"div",tips.hint);
          if (tips.next) add(note,"div",tips.next).setAttribute("role","status");
          if (tips.learning.length) {
            const progress = add(note,"details");
            add(progress,"summary",tips.learning[0]);
            for (const line of tips.learning.slice(1)) add(progress,"div",line);
          }
          const adjustment = this.view.adjustments?.[feature];
          if (adjustment?.steps?.length && this.ha.user?.is_admin) {
            const pending = add(note,"div");
            pending.dataset.functionReturn = feature;
            pending.setAttribute("role","status");
            for (const step of adjustment.steps) {
              add(pending,"strong",this.friendly(step.entity));
              add(pending,"div",guide.before+" · "+(step.before ?? "—")+" / "+guide.wanted+" · "+(step.wanted ?? "—"));
              add(pending,"div",guide.confirmed+" · "+(step.confirmed ? (step.wanted ?? guide.ok) : guide.pending));
              const time = adjustment.until > 0 && !adjustment.returning ? " · "+this.clock(adjustment.until,language) : "";
              add(pending,"div",guide.restore+" · "+(step.before ?? "—")+time);
            }
          }
        }
        let links = null, review2 = null;
        if (guide && this.view.connections && this.ha.user?.is_admin) {
          links = add(card,"details");
          links.className = "pf-panel";
          links.dataset.connectionReview = "";
          const head = add(links,"summary",this.fixedFeature && L ? "" : guide.routes);
          if (this.fixedFeature && L) this.title(head, L.f_link, [adapterName, targets.join(", ")].filter(Boolean).join(" · ") || missingDevice, "link");
          add(links,"p",guide.caution);
          const ops = {
            "p1p2-heating_offset":["P1/P2",guide.offset], "onecta-heating_offset":["Onecta",guide.offset],
            "onecta-space_heating":["Onecta",guide.space], "p1p2-space_heating":["P1/P2",guide.space],
            "p1p2-hot_water_boost":["P1/P2",guide.water+" · Boost"],
            "p1p2-hot_water_target":["P1/P2",guide.water+" · °C"],
            "onecta-hot_water_schedule":["Onecta",guide.schedule],
            "onecta-hot_water_boost":["Onecta",guide.water], "espaltherma_v2-heating_target":["ESPAltherma v2",guide.heat],
            "espaltherma_v2-hot_water_target":["ESPAltherma v2",guide.water]
          };
          const boost = feature === "solar_boost" || feature === "cheap_hours_preheat";
          const curve = feature === "p1p2_curve_sync";
          const hot = feature === "smart_hot_water";
          const move = hot && ["move","learned_timing"].includes(row.values?.strategy);
          let count = 0;
          for (const [key,[adapter,operation]] of Object.entries(ops)) {
            // A RAM target and an offset are different operations. Only
            // Comfort Trim can use a separate ESPAltherma heating target.
            const space = key.endsWith("space_heating"), room = feature === "room_temp_climate_start_stop";
            if (space !== room) continue;
            if (!space && (key.includes("hot_water") ? !hot || move !== key.endsWith("_schedule")
                : key.endsWith("heating_target") ? !isTrim : !isTrim && !boost)) continue;
            for (const candidate of this.view.connections[key] || []) {
              count++;
              const section = add(links,"p");
              add(section,"strong",adapter+" · "+operation);
              add(section,"div",this.friendly(candidate.target));
              if (candidate.feedback) {
                const state = this.ha.states[candidate.feedback];
                const value = state && Number.isFinite(Number(state.state)) ? state.state+" "+(state.attributes?.unit_of_measurement || "") : "—";
                const age = Number.isFinite(candidate.age) ? " · "+candidate.age.toFixed(1)+" s" : "";
                add(section,"div",this.friendly(candidate.feedback)+" · "+value+age);
              }
              add(section,"small",guide[candidate.reason] || guide.unknown);
            }
          }
          for (const [adapter,roles] of Object.entries(this.view.controls || {})) {
            const scope = {"onecta":"Onecta","p1p2":"P1/P2","espaltherma_v2":"ESPAltherma v2"}[adapter];
            if (!scope) continue;
            const relevant = feature === "mild_weather_turnover_guard" || schedule ? (adapter === "p1p2" ? ["quiet_mode"] : [])
              : feature === "room_temp_climate_start_stop" ? ["room_climate"]
              : boost ? ["lwt_offset",...(adapter === "onecta" ? ["room_climate"] : [])]
              : isTrim ? ["lwt_offset","lwt_target"]
              : hot && !move ? ["dhw","dhw_boost","dhw_target"]
              : curve && adapter === "p1p2" ? ["curve_1_00","curve_1_01","curve_1_02","curve_1_03"] : [];
            const shown = Object.entries(this.view.connections)
              .filter(([id]) => id.startsWith(adapter+"-"))
              .flatMap(([,items]) => items.map(item => item.target));
            for (const key of relevant) {
              if (typeof roles?.[key] !== "string" || !roles[key] || shown.includes(roles[key])) continue;
              const title = key === "quiet_mode" ? guide.quiet : hot ? guide.water : curve ? name(feature)
                : key === "lwt_offset" ? guide.offset : key === "lwt_target" ? guide.heat : guide.room;
              add(links,"p",scope+" · "+title+" · "+this.friendly(roles[key])+" · "+guide.unverified);
              count++;
            }
          }
          if (!count && !guard) add(links,"p",move ? guide.schedule : guide.no_control);
          const link = add(links,"a",guide.open);
          link.style.color = "var(--primary-color,#057bac)";
          link.href = "/config/integrations/integration/daikin_cycle_ml";
          if (isTrim && this.view.versions?.[feature] === "1.5.3") add(card,"p",guide.legacy);
        }
        const form = add(card, "form");
        form.dataset.profileForm = "";
        form.style.cssText = "display:grid;grid-template-columns:minmax(0,1fr);gap:10px";
        add(form, "style", detail.replaceAll("[data-profile-form] ", "[data-native-form] "));
        card.dataset.nativeForm = "";
        const panel = (title, parent = form, tint = false) => {
          const section = add(parent, "section");
          section.className = "pf-panel" + (tint ? " pf-tint" : "");
          add(section, "h3", title);
          return section;
        };
        const calm = this.fixedFeature && L, room = feature === "room_temp_climate_start_stop";
        const modeTitle = canRequest ? ({nl:"Regelmodus",fr:"Mode de commande",it:"Modalità di controllo",
        de:"Steuerungsmodus"}[language] || "Control mode") : text[2];
        const modem = panel(this.fixedFeature && L ? L.may : modeTitle, form, true);
        const mode = field("select", "", modem);
        mode.setAttribute("aria-label", "Mode");
        add(mode,"option",w[1]).value = "off";
        add(mode,"option",w[2]).value = "advise";
        if (canAsk) add(mode,"option",policy[0]).value = "ask";
        if (canRequest) add(mode,"option",policy[1]).value = "act";
        mode.value = row.mode;
        if (this.fixedFeature) {
          const modes = ["off", "advise", canAsk ? "ask" : null, canRequest ? "act" : null];
          mode.hidden = true;
          const choices = add(modem, "div");
          choices.className = "pf-modes";
          choices.setAttribute("role", "group");
          choices.setAttribute("aria-label", modeTitle);
          const labels = [w[1], w[2], policy[0], policy[1]];
          const buttons = labels.map((label, index) => {
            const b = field("button", label, choices);
            b.type = "button";
            for (const prop of ["background", "font", "padding", "border-color"]) b.style.removeProperty(prop);
            b.disabled = !modes[index];
            if (modes[index]) b.onclick = () => {
              mode.value = modes[index];
              updateMode();
            };
            return b;
          });
          function updateMode() {
            // How to give permission only matters once another choice is made.
            const hint = modem.querySelector("[data-mode-hint]");
            if (hint) hint.hidden = mode.value === row.mode;
            buttons.forEach((b, i) => b.setAttribute("aria-pressed", String(mode.value === modes[i])));
          }
          updateMode();
          this.redraw = updateMode;
          if (!canRequest) add(modem, "small", policy[2]);
        }
        if (canRequest) {
          const note = {
            en: "Choose Ask to approve the adjustment and return separately, or Automatic. Confirm separately in Control after 14 days of advice and verified device feedback.",
            pl: "Wybierz Pytaj, aby osobno zatwierdzać korektę i powrót, albo Automatycznie. Po 14 dniach zaleceń i sprawdzeniu odpowiedzi urządzenia potwierdź to osobno na karcie Sterowanie.",
            nl: "Kies Vragen om de wijziging en het herstel apart goed te keuren, of kies Automatisch. Bevestig apart in Regeling na 14 dagen advies en geverifieerde terugmelding.",
            fr: "Choisissez Demander pour approuver séparément le réglage et le retour, ou Automatique, puis confirmez dans Pilotage après 14 jours de conseils et vérification du retour de l’appareil.",
            it: "Scegli Chiedi per approvare separatamente la modifica e il ripristino, oppure Automatico. Conferma in Controllo dopo 14 giorni di consigli e verifica del riscontro del dispositivo."
          ,
            de: "Wähle Fragen, um Änderung und Rücksetzung einzeln zu genehmigen, oder Automatisch. Bestätige unter Steuerung nach 14 Tagen Beraten und der Prüfung der Rückmeldung des Geräts."
          };
          const guide = {
            en: ["Save Ask or Automatic, then refresh to review the paired device and authorize this function. Ask shows each change for your approval.", "Pause new adjustments during learning. Two fresh clear readings allow them to resume."],
            pl: ["Zapisz tryb Pytaj lub Automatycznie, a potem odśwież, aby sprawdzić połączone urządzenie i zezwolić na tę funkcję. W trybie Pytaj zatwierdzasz każdą zmianę.", "Wstrzymuje nowe zmiany podczas uczenia. Wznowienie następuje po dwóch nowych, jednoznacznych odczytach."],
            nl: ["Sla Vragen of Automatisch op en vernieuw. Controleer het gekoppelde toestel en geef deze functie toestemming. Bij Vragen keurt u elke ingreep zelf goed.", "Pauzeer nieuwe ingrepen tijdens het leren. Na twee actuele metingen zonder leerfase mag de regeling hervatten."],
            fr: ["Enregistrez Demander ou Automatique et actualisez. Vérifiez l’appareil et autorisez cette fonction. Avec Demander, vous approuvez chaque changement.", "Suspendre les réglages pendant l’apprentissage. Deux relevés hors apprentissage autorisent la reprise."],
            it: ["Salva Chiedi o Automatico e aggiorna. Verifica il dispositivo e autorizza la funzione. Con Chiedi approvi ogni modifica.", "Pausa durante l’apprendimento. Due letture recenti fuori dalla fase di apprendimento consentono la ripresa."]
          ,
            de: ["Speichere Fragen oder Automatisch und aktualisiere. Prüfe das Gerät und gib die Funktion frei. Mit Fragen genehmigst du jede Änderung.", "Pause während des Lernens. Zwei aktuelle Messwerte außerhalb der Lernphase erlauben die Fortsetzung."]
          };
          add(modem, "small", isTrim ? note[language] || note.en : (guide[language] || guide.en)[guard ? 1 : 0]).dataset.modeHint = "";
          this.redraw?.();
        } else add(modem, "small", w[6]);
        const group = (title, sub, key) => {
          const box = add(form, "details");
          box.className = "pf-panel";
          this.title(add(box, "summary"), title, sub, key);
          return box;
        };
        const degrees = value => Number(value).toLocaleString(language, {minimumFractionDigits:1, maximumFractionDigits:1}) + "°";
        const basics = calm ? group(room ? L.f_temp : isTrim ? text[3] : L.f_set, "", "basics") : panel(isTrim ? text[3] : name(feature));
        if (calm) basics.open = true;
        const timing = {min_on_minutes:"on", min_off_minutes:"off"}, pace = calm && room && row.values.min_on_minutes && row.values.min_off_minutes
          ? group(L.f_run, wfill(L.f_run_s, {on:row.values.min_on_minutes, off:row.values.min_off_minutes}), "pace") : null;
        const more = add(form, "details");
        more.className = "pf-panel";
        add(more, "summary", text[10]);
        if (isTrim) add(more, "p", text[11]);
        const inputs = {}, entries = Object.entries(row.fields || {});
        if (schedule) entries.sort(([a],[b]) => Number(b === "quiet_hours") - Number(a === "quiet_hours"));
        const trimLabels = {target_temp: text[25], deadband: text[8], min_offset: text[12],
          max_offset: text[13], min_lwt: text[14], max_lwt: text[15], cooldown_hours: text[16]};
        const comfort = new Set(["target_temp", "follow_room_setpoint", "deadband"]);
        const primary = new Set([...everyday, "quiet_hours", "day_targets", "follow_day_plan", "night_hours", "night_setpoint", "night_ready", "target_temp", "room_hysteresis", "min_room_c", "target_c",
          "dhw_target_c", "min_surplus_w", "price_threshold"]);
        const wrappers = {}, clockDrafts = {};
        for (const [k,spec] of entries) {
          const home = pace && Object.hasOwn(timing, k) ? pace : (isTrim ? comfort.has(k) : primary.has(k) || k === "follow_room_setpoint") ? basics : more;
          const unit = isTrim && k === "deadband" ? "°C" : spec.unit;
          const label = add(home, "label");
          label.className = "pf-row";
          wrappers[k] = label;
          if (schedule && (["method","power_normal","power_cutoff"].includes(k)
            || (["forecast_hold","house_settings"].includes(k) && !row.values[k]))) label.style.display = "none";
          const quiet = {en:"Quiet hours",
          pl:"Godziny ciszy",nl:"Stille uren",fr:"Heures silencieuses",it:"Ore silenziose",
          de:"Ruhezeiten"};
          const orderLabel = {en:"Adapter priority",
          pl:"Kolejność połączeń",nl:"Adaptervolgorde",fr:"Priorité des adaptateurs",
            it:"Priorità degli adattatori",de:"Adapterreihenfolge"};
          const fieldName = k === "backend_order" ? orderLabel[language] || orderLabel.en : k === "quiet_hours" ? (quiet[language] || quiet.en) + (schedule ? " · HH:MM-HH:MM" : " · 22:00-06:00 / off") : !isTrim && k === "follow_room_setpoint" ? text[5] : trimLabels[k] || window.DcmNativeWords?.field(language, k) || (everydayLabels[language] || everydayLabels.en)[everyday.indexOf(k)] || display(k, language);
          const title = add(label, "span", fieldName + (unit ? " (" + unit + ")" : ""));
          if (isTrim && k === "deadband") add(title, "small", text[9]).style.display = "block";
          const control = inputs[k] = field(spec.choices.length ? "select" : "input", "", label);
          control.dataset.preference = k;
          if (k === "quiet_hours") {
            control.pattern = (schedule ? "" : "off|") + "([01][0-9]|2[0-3]):[0-5][0-9]-([01][0-9]|2[0-3]):[0-5][0-9]";
            control.placeholder = "22:00-06:00";
            if (schedule) control.pattern = "(?!([0-9]{2}:[0-9]{2})-\\1$)" + control.pattern;
          }
          const learnedTiming = {
            en: "Learned timing · move Onecta block later",
            pl: "Wyuczona pora · przesunięcie bloku Onecta na później",
            nl: "Aangeleerd tijdstip · Onecta later starten",
            fr: "Horaire appris · décaler la plage Onecta",
            it: "Orario appreso · posticipa il ciclo Onecta",
            de: "Gelernte Zeit · Onecta später starten"
          };
          const learned = {
            en: "Learned · temporary target up or down",
            pl: "Wyuczone · tymczasowe podniesienie lub obniżenie temperatury",
            nl: "Aangeleerd · tijdelijk hoger of lager",
            fr: "Apprentissage · hausse ou baisse temporaire",
            it: "Appreso · aumento o riduzione temporanea",
            de: "Gelernt · vorübergehend höher oder niedriger"
          };
          const automatic = {
            en: "Automatic: the best one for this function",
            nl: "Automatisch: de beste voor deze functie",
            de: "Automatisch: der beste für diese Funktion",
            fr: "Automatique : le meilleur pour cette fonction",
            it: "Automatico: il migliore per questa funzione",
            pl: "Automatycznie: najlepszy dla tej funkcji"
          };
          if (spec.choices.length) for (const v of spec.choices)
            add(control, "option", k === "backend_order" && v === spec.default ? automatic[language] || automatic.en :
              k === "backend_order" ? (v === "p1p2,onecta" ? v + ",espaltherma_v2" : v).split(",").map(key =>
              ({p1p2:"P1/P2",onecta:"Onecta",espaltherma_v2:"ESPAltherma v2"})[key]).join(" → ") : v === "learned" ? learned[language] || learned.en :
              v === "learned_timing" ? learnedTiming[language] || learnedTiming.en : option(v, language)).value = v;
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
        // The browser's own time field can show 10:00 PM. This one always shows 24 hours and also takes 2200 or 6.
        const clockPattern = /^([01]?\d|2[0-3])(?:[:.h]?([0-5]\d))?$/;
        const clockValue = value => {
          const m = clockPattern.exec(value.trim());
          return m ? m[1].padStart(2, "0") + ":" + (m[2] || "00") : "";
        };
        const clockError = value => value && !clockValue(value) ? (window.DcmNativeWords?.field(language, "clock_invalid") || "Enter a valid time from 00:00 to 23:59.") : "";
        const clock24 = el => {
          Object.assign(el, {type: "text", inputMode: "numeric", maxLength: 5, placeholder: "--:--"});
          const validate = () => el.setCustomValidity(clockError(el.value));
          el.addEventListener("input", validate);
          const normalize = () => {
            if (clockValue(el.value)) el.value = clockValue(el.value);
            validate();    // keep the invalid text so an optional row is not silently discarded
          };
          el.addEventListener("change", normalize);
          el.addEventListener("blur", normalize);  // a restored draft can blur without another change event
          return el;
        };
        if (inputs.night_hours && inputs.night_setpoint) {
          // #1642: the saved value stays one text, "off" or "22:00-06:00". The form shows a switch and two times.
          const saved = inputs.night_hours, word = key => window.DcmNativeWords?.field(language, key) || key;
          const line = (key, type) => {
            const label = add(basics, "label");
            label.className = "pf-row";
            add(label, "span", word(key));
            const el = field("input", "", label);
            el.type = type;
            el.dataset.night = key;
            return el;
          };
          const on = line("night_hours", "checkbox"), from = clock24(line("night_from", "text")), until = clock24(line("night_until", "text"));
          from.dataset.clockFocus = "night-from"; until.dataset.clockFocus = "night-until";
          basics.append(wrappers.night_setpoint);
          const help = add(basics, "small", word("night_help")), late = [];
          if (wrappers.night_ready) {      // #1923
            basics.append(wrappers.night_ready);
            late.push(wrappers.night_ready, add(basics, "small", word("ready_help")));
          }
          wrappers.night_hours.hidden = true;
          wrappers.night_hours.style.display = "none";
          saved.type = "hidden";
          const show = () => {
            for (const el of [from.parentElement, until.parentElement, wrappers.night_setpoint, help, ...late]) el.style.display = on.checked ? "" : "none";
            from.required = until.required = on.checked;
            from.disabled = until.disabled = !on.checked;
            from.setCustomValidity(on.checked ? clockError(from.value) : "");
            until.setCustomValidity(on.checked ? clockError(until.value) || (clockValue(from.value) && clockValue(from.value) === clockValue(until.value) ? word("day_twice") : "") : "");
          };
          const pull = () => {
            on.checked = saved.value !== "off";
            [from.value, until.value] = on.checked ? saved.value.split("-") : [from.value || "22:00", until.value || "06:00"];
            show();
          };
          const push = event => {
            // Equal times are no night. Do not erase the end while the user is still typing.
            if (event?.type !== "input" && on.checked && clockValue(from.value) && clockValue(from.value) === clockValue(until.value)) until.value = "";
            saved.value = on.checked ? clockValue(from.value) + "-" + clockValue(until.value) : "off";
            show();
          };
          on.onchange = from.onchange = until.onchange = push;
          from.oninput = until.oninput = push;
          saved.oninput = pull;
          pull();
          clockDrafts.night = {read:() => [on.checked, from.value, until.value], restore:([checked, a, b]) => {
            on.checked = checked; from.value = a; until.value = b; push({type:"input"});
          }};
        }
        if (inputs.day_targets) {
          // #1912: the saved value stays one text, "off" or "06:00=19,17:00=22". The form shows a switch and up to four lines.
          const saved = inputs.day_targets, word = key => window.DcmNativeWords?.field(language, key) || key;
          const box = add(basics, "div"), head = add(box, "label");
          box.dataset.dayTargetsList = "";
          head.className = "pf-row";
          add(head, "span", word("day_targets"));
          const on = field("input", "", head);
          on.type = "checkbox";
          on.dataset.dayTargets = "";
          const lines = [0, 1, 2, 3].map(i => {
            const row = add(box, "div");
            row.className = "pf-row";
            add(row, "span", word("day_from") + " " + (i + 1));
            const pair = add(row, "span"), time = field("input", "", pair), temp = field("input", "", pair);
            clock24(time);
            time.dataset.clockFocus = "day-time-" + i; temp.dataset.clockFocus = "day-temp-" + i;
            time.setAttribute("aria-label", word("day_from") + " " + (i + 1));
            temp.type = "number";
            [temp.min, temp.max, temp.step] = [15, 26, 0.5];
            temp.setAttribute("aria-label", word("day_temp") + " " + (i + 1));
            row.style.gridTemplateColumns = "minmax(0,1fr) auto";
            pair.style.cssText = "display:flex;gap:6px";
            time.style.width = "72px";
            temp.style.width = "72px";
            temp.placeholder = "°C";
            return {row, time, temp};
          });
          const help = add(box, "small", word("day_help"));
          wrappers.day_targets.after(box);
          wrappers.day_targets.hidden = true;
          wrappers.day_targets.style.display = "none";
          saved.type = "hidden";
          const push = () => {
            const used = lines.filter(l => clockValue(l.time.value) && l.temp.value);
            saved.value = on.checked ? used.map(l => clockValue(l.time.value) + "=" + Number(l.temp.value)).sort().join(",") : "off";
            lines.forEach(({row, time, temp}, i) => {
              row.style.display = on.checked ? "" : "none";
              // A half line, a time that is used twice or no line at all: the browser asks for it.
              time.required = on.checked && (i === 0 || !!temp.value);
              temp.required = on.checked && (i === 0 || !!time.value);
              time.disabled = temp.disabled = !on.checked;
              time.setCustomValidity(on.checked ? clockError(time.value) || (time.value && lines.some((l, k) => k < i && clockValue(l.time.value) === clockValue(time.value)) ? word("day_twice") : "") : "");
            });
            help.style.display = on.checked ? "" : "none";
            this.refreshComfortTarget?.();
          };
          const pull = () => {
            on.checked = saved.value !== "off";
            const known = on.checked ? saved.value.split(",").map(x => x.split("=")) : [];
            lines.forEach((l, i) => { [l.time.value, l.temp.value] = known[i] || ["", ""]; });
            push();
          };
          on.onchange = push;
          for (const l of lines) l.time.oninput = l.temp.oninput = l.time.onchange = l.temp.onchange = push;
          saved.oninput = pull;
          pull();
          clockDrafts.day = {read:() => [on.checked, ...lines.map(l => [l.time.value, l.temp.value])], restore:([checked, ...raw]) => {
            on.checked = checked;
            lines.forEach((l,i) => { [l.time.value, l.temp.value] = raw[i]; });
            push();
          }};
          const plan = wrappers.follow_day_plan;
          if (plan) {
            const about = add(basics, "small", word("plan_help"));
            plan.after(about);
          }
        }
        const ownTarget = isTrim ? "target_temp" : "setpoint";
        if (inputs.follow_room_setpoint && inputs[ownTarget]) {
          // #1662: one main room target. An own target only shows after choosing it.
          const follow = inputs.follow_room_setpoint, fixed = inputs[ownTarget], own = wrappers[ownTarget];
          // Keep the existing Boolean value in the form payload while exposing a clear two-way choice.
          wrappers.follow_room_setpoint.hidden = true;
          wrappers.follow_room_setpoint.style.display = "none";
          const choices = add(basics, "div");
          choices.className = "pf-choices";
          basics.insertBefore(choices, own);
          const choosing = [text[5], text[6]].map((label, index) => {
            const b = field("button", label, choices);
            b.type = "button";
            b.onclick = () => { follow.checked = index === 0; update(); };
            return b;
          });
          const target = add(basics, "div");
          basics.insertBefore(target, own);
          const where = add(basics, "small");
          where.dataset.roomTarget = "";
          basics.insertBefore(where, own);
          const range = add(basics, "div");
          range.className = "pf-range";
          range.dataset.comfortRange = "";
          range.setAttribute("aria-label", text[22]);
          const values = [add(range, "span"), add(range, "b"), add(range, "span")];
          if (isTrim) add(basics, "small", text[17]);
          const fmt = new Intl.NumberFormat(language, {minimumFractionDigits: 1, maximumFractionDigits: 1});
          const temp = value => fmt.format(value) + " °C";
          const update = () => {
            choosing.forEach((b, i) => {
              const chosen = follow.checked === (i === 0);
              b.setAttribute("aria-pressed", String(chosen));
              b.style.background = chosen ? "var(--secondary-background-color,#e1f1fb)" : "var(--card-background-color,white)";
              b.style.fontWeight = chosen ? "700" : "400";
              b.style.borderColor = chosen ? "var(--primary-color,#05689d)" : "var(--divider-color,#aaa)";
            });
            const daily = (inputs.day_targets?.value || "off") !== "off";    // #1912: these replace the one target
            choices.style.display = daily ? "none" : "";
            own.hidden = daily || follow.checked;
            own.style.display = own.hidden ? "none" : "grid";
            target.hidden = where.hidden = daily || !follow.checked;
            const state = this.ha.states[this.entity], auto = state?.attributes?.automation;
            const sourceStale = this.ha.states[state?.attributes?.entity_map?.binary_sensor?.source_stale]?.state;
            const live = this.ha.connected !== false && state && sourceStale !== "on"
              && ["entity","controller"].includes(auto?.room_setpoint_source) && !["unknown","unavailable"].includes(state.state)
              ? auto.room_setpoint_c : null;
            const known = Number.isFinite(live), source = auto?.room_setpoint_source;
            if (calm && room) {
              const by = follow.checked ? (known ? live : null) : fixed.valueAsNumber, night = inputs.night_hours?.value !== "off" && inputs.night_setpoint?.valueAsNumber;
              basics.querySelector("summary small").textContent = daily ? inputs.day_targets.value.split(",").map(x => degrees(Number(x.split("=")[1]))).join(" · ") : !Number.isFinite(by) ? "" : Number.isFinite(night) ? wfill(L.f_temp_s, {d:degrees(by), n:degrees(night)}) : degrees(by);
            }
            target.textContent = text[7] + " · " + (known ? temp(live) + " · " + text[source === "entity" ? 28 : 29] : text[18]);
            // Offline or a stale source says nothing about the setting itself.
            where.textContent = !known && state && ["profile", null, undefined].includes(source) ? text[27] : text[26];
            const c = follow.checked ? live : fixed.valueAsNumber, band = isTrim ? inputs.deadband.valueAsNumber : NaN;
            range.hidden = !(Number.isFinite(c) && Number.isFinite(band) && band > 0);
            range.style.display = range.hidden ? "none" : "grid";
            if (!range.hidden) {
              values[0].textContent = "< " + temp(c-band);
              values[1].textContent = temp(c-band) + " – " + temp(c+band);
              values[2].textContent = "> " + temp(c+band);
            }
          };
          this.refreshComfortTarget = fixed.oninput = update;
          if (isTrim) inputs.deadband.oninput = update;
          update();
        }
        if (more.children.length === (isTrim ? 2 : 1)) more.remove();
        if (l || summary.priority || summary.forecast) {
          const read = add(calm && more.isConnected ? more : form, calm && more.isConnected ? "section" : "details");
          read.className = "pf-panel";
          add(read, calm && more.isConnected ? "h3" : "summary", w[9]);
          if (l) add(read,"span",l[10] + " " + (modeName(row.mode))
            + " · " + l[11] + " " + (modeName(row.effective)));
          const decision = summary.decisions?.[feature];
          if (decision) add(read, "span", display(decision, language));
          if (summary.priority === trim || list.includes(summary.priority)) add(read, "span", w[9] + " · " + name(summary.priority));
          if (summary.forecast) {
            const f = summary.forecast;
            add(read, "span", f.low_c.toFixed(1) + "–" + f.high_c.toFixed(1) + " °C · " +
              this.clock(f.through, language));
          }
        }
        const payload = {feature, revision, scope:row.scope};
        if (wrappers.peak_limit_kw && row.source === "native") {
          const note = document.createElement("section");
          note.className = "pf-panel";
          note.dataset.peakLimitGuidance = row.stopping ? "returning" : row.enrolled ? "locked" : "advice";
          add(note, "small", this.say.peakUnsupported);
          if (row.enrolled || row.stopping) {
            add(note, "small", this.say.peakLocked);
            if (row.enrolled && !row.stopping && !row.reason) {
              // This is the existing explicit Stop action, not an implicit
              // side effect of Save. The old settings remain during return.
              const stopPeak = field("button", this.say.peakStop, note);
              stopPeak.type = "button";
              stopPeak.dataset.act = "stop-peak";
              stopPeak.onclick = () => {
                if (!this.dirty || window.confirm(this.say.leave)) this.load("stop_function", payload);
              };
            }
          }
          wrappers.peak_limit_kw.after(note);
        }
        if (!isTrim && (row.mode === "act" || row.mode === "ask") && row.source === "native") {
          const actions = {
            en: ["Authorize automatic control", "Stop automatic control", "Stopping · waiting for verified return", "Advice days", "Refresh to check readiness", "Target", "Feedback"],
            pl: ["Zezwól na sterowanie automatyczne", "Zatrzymaj sterowanie automatyczne", "Zatrzymywanie · oczekiwanie na potwierdzony powrót", "Dni zaleceń", "Odśwież, aby sprawdzić gotowość", "Wartość docelowa", "Potwierdzenie"],
            nl: ["Automatische regeling toestaan", "Automatische regeling stoppen", "Stop aangevraagd · wacht op bevestigd herstel", "Adviesdagen", "Vernieuw om de controles te bekijken", "Doel", "Terugmelding"],
            fr: ["Autoriser le contrôle automatique", "Arrêter le contrôle automatique", "Arrêt demandé · retour à confirmer", "Jours de conseil", "Actualisez pour vérifier", "Cible", "Retour"],
            it: ["Autorizza il controllo automatico", "Ferma il controllo automatico", "Arresto richiesto · attesa del ripristino", "Giorni di consiglio", "Aggiorna per verificare", "Destinazione", "Riscontro"]
          ,
            de: ["Automatische Steuerung freigeben", "Automatische Steuerung stoppen", "Stopp angefordert · warte auf Rücksetzung", "Tage Beraten", "Zum Prüfen aktualisieren", "Ziel", "Rückmeldung"]
          };
          const a = actions[language] || actions.en, info = row.function || {};
          const review = panel(name(feature), form, true);
          form.insertBefore(review, modem);
          for (const [label, list] of [[a[5], info.targets], [a[6], info.sensors]]) {
            if (!list) continue;
            const line = add(review,"small",label+" · "+list.map(e => this.friendly(e)).join(", "));
            line.title = list.join(", ");
          }
          const help = {
            en: ["Device report age at refresh", "Reported write budget", "Check the device and the sensor that confirms it, then wait for two new readings.", "Check feedback, return budget and the original value before restoring locally.", "Fixed price · efficiency only", "Use a fresh forecast, measured COP and a plan within your comfort limits."],
            pl: ["Wiek odczytu z urządzenia przy odświeżeniu", "Zgłoszony limit zapisów", "Sprawdź urządzenie i czujnik, który je potwierdza, a następnie poczekaj na dwa nowe odczyty.", "Przed ręcznym przywróceniem sprawdź odczyt, limit zapisów na powrót i pierwotną wartość.", "Stała cena · liczy się tylko sprawność", "Potrzebne są aktualna prognoza, zmierzony COP i plan mieszczący się w granicach komfortu."],
            nl: ["Leeftijd toestelmeting bij vernieuwen", "Gemeld schrijfbudget", "Controleer het toestel en de onafhankelijke sensor. Wacht daarna op twee nieuwe metingen.", "Controleer de terugmelding, het herstelbudget en de oorspronkelijke waarde vóór lokaal herstel.", "Vast tarief · alleen efficiëntie", "Gebruik een actuele voorspelling, gemeten COP en een plan binnen je comfortgrenzen."],
            fr: ["Âge du relevé à l’actualisation", "Budget d’écriture signalé", "Vérifiez l’appareil et le capteur indépendant. Attendez ensuite deux nouveaux relevés.", "Vérifiez le retour, le budget et la valeur initiale avant la remise en état locale.", "Tarif fixe · efficacité uniquement", "Vérifiez les prévisions, le COP mesuré et les limites de confort."],
            it: ["Età della misura all’aggiornamento", "Scritture disponibili segnalate", "Verifica dispositivo e sensore indipendente. Poi attendi due nuove letture.", "Prima del ripristino locale verifica il riscontro, il budget e il valore iniziale.", "Tariffa fissa · solo efficienza", "Verifica previsioni aggiornate, COP misurato e limiti di comfort."]
          ,
            de: ["Alter der Messung bei der Aktualisierung", "Gemeldete verfügbare Schreibvorgänge", "Prüfe Gerät und unabhängigen Sensor. Warte danach auf zwei neue Messwerte.", "Prüfe vor der lokalen Rücksetzung Rückmeldung, Budget und Ausgangswert.", "Fester Tarif · nur Effizienz", "Prüfe aktuelle Vorhersagen, gemessenen COP und Komfortgrenzen."]
          };
          const h = help[language] || help.en;
          const adapters = {p1p2:"P1/P2 MQTT", espaltherma_v2:"ESPAltherma v2", onecta:"Onecta", ha:"Home Assistant"};
          const routeWords = {
            en:["Preferred adapter", "Selected adapter", "Automatic", "Operation", "Route candidates (not authorization)", "Ready for review"],
            pl:["Preferowane połączenie", "Wybrane połączenie", "Automatycznie", "Działanie", "Możliwe połączenia (bez zezwolenia)", "Gotowe do sprawdzenia"],
            nl:["Voorkeursadapter", "Geselecteerde adapter", "Automatisch", "Bewerking", "Mogelijke routes (geen toestemming)", "Klaar voor controle"],
            fr:["Adaptateur préféré", "Adaptateur sélectionné", "Automatique", "Opération", "Routes possibles (sans autorisation)", "Prêt pour vérification"],
            it:["Adattatore preferito", "Adattatore selezionato", "Automatico", "Operazione", "Percorsi possibili (senza autorizzazione)", "Pronto per verifica"],
            de:["Bevorzugter Adapter", "Ausgewählter Adapter", "Automatisch", "Vorgang", "Mögliche Routen (keine Freigabe)", "Bereit zur Prüfung"]
          };
          const rw = routeWords[language] || routeWords.en;
          const backend = adapters[info.backend];
          if (info.preferred_backend) add(review,"small",rw[0]+" · "+(adapters[info.preferred_backend] || (info.preferred_backend === "auto" ? rw[2] : display(info.preferred_backend, language))));
          if (backend) add(review,"small",rw[1]+" · "+backend);
          if (info.operation) add(review,"small",rw[3]+" · "+option(info.operation, language));
          if (Array.isArray(info.route_options) && info.route_options.length) {
            add(review,"strong",rw[4]);
            for (const route of info.route_options) {
              const adapter = adapters[route.backend] || (route.backend === "auto" ? rw[2] : display(route.backend, language));
              add(review,"small",adapter+" · "+option(route.operation, language)+" · "+(route.reason ? display(route.reason, language) : rw[5]));
            }
          }
          if (Number.isInteger(info.sample_age) && info.sample_age >= 0)
            add(review,"small",h[0]+" · "+info.sample_age+" s");
          if (Number.isInteger(info.report_budget)) add(review,"small",h[1]+" · "+info.report_budget);
          if (["qualification_required","fresh_reports_required","waiting_for_independent_report",
              "missing_or_ambiguous_feedback","untrusted_feedback","feedback_disagrees"].includes(info.state))
            add(review,"small",h[2]);
          if (["recovery","recovery_required","readback_timeout","return_reserve","manual_takeover"].includes(info.state))
            add(review,"small",h[3]);
          if (info.basis === "fixed") add(review,"small",h[4]+" · "+h[5]);
          if (Number.isInteger(info.advise_days)) add(review,"small",a[3]+" · "+info.advise_days+"/"+info.need_days);
          const states = {
            en: ["Review and confirm this function", "Waiting for independent device reports", "Check readiness and advice history", "Another controller owns this target", "Monitoring", "Learning in progress", "Verify the target and feedback sensor", "A change waits for your answer", "Change declined"],
            pl: ["Sprawdź i potwierdź tę funkcję", "Oczekiwanie na niezależne odczyty z urządzenia", "Sprawdź gotowość i historię zaleceń", "Tą wartością steruje inny kontroler", "Monitorowanie", "Trwa uczenie", "Sprawdź sterowaną wartość i czujnik potwierdzający", "Zmiana czeka na Twoją odpowiedź", "Zmiana odrzucona"],
            nl: ["Controleer en bevestig deze functie", "Wacht op onafhankelijke toestelmetingen", "Controleer de voorwaarden en adviesdagen", "Een andere regeling gebruikt dit doel", "Actief toezicht", "Leerfase bezig", "Controleer het doel en de terugmeldsensor", "Een ingreep wacht op je antwoord", "Ingreep geweigerd"],
            fr: ["Vérifiez et confirmez cette fonction", "Relevés indépendants attendus", "Vérifiez les conditions et les jours de conseil", "Une autre commande utilise cette cible", "Surveillance", "Apprentissage en cours", "Vérifiez la cible et le capteur", "Un changement attend votre réponse", "Changement refusé"],
            it: ["Verifica e conferma la funzione", "In attesa di misure indipendenti", "Controlla i requisiti e i giorni di consiglio", "Un altro controllo usa questa destinazione", "Monitoraggio", "Apprendimento in corso", "Controlla la destinazione e il sensore", "Una modifica attende la tua risposta", "Modifica rifiutata"]
          ,
            de: ["Funktion prüfen und bestätigen", "Warte auf unabhängige Messungen", "Prüfe die Voraussetzungen und die Tage Beraten", "Eine andere Steuerung nutzt dieses Ziel", "Überwachung", "Lernphase läuft", "Prüfe Ziel und Sensor", "Eine Änderung wartet auf deine Antwort", "Änderung abgelehnt"]
          };
          const pos = {awaiting_consent:0, qualification_required:1, fresh_reports_required:1,
            waiting_for_independent_report:1, readiness_required:2, competing_owner:3, resource_in_use:3,
            monitoring:4, idle:4, learning_paused:5, ambiguous_target:6, missing_target:6, missing_or_ambiguous_feedback:6,
            ask_pending:7, declined:8}[info.state];
          review2 = review;
          // Names, routes and report ages are for checking the connection: fold them.
          const facts = add(review, "details");
          add(facts, "summary", this.say.more);
          facts.append(...[...review.children].filter(el => el !== facts && el.localName !== "h3"));
          add(review,"span",row.stopping ? a[2] : (states[language] || states.en)[pos] || (info.state ? display(info.state, language) : a[4]));
          // The proposal comes first; it is placed synchronously and filled once read.
          if (row.enrolled && info.state === "ask_pending") this.proposal(review, feature, language);
          if (row.enrolled || info.ticket) {
            const action = field("button",row.enrolled ? a[1] : a[0],review);
            action.type = "button";
            action.disabled = !!row.stopping;
            action.onclick = () => row.enrolled ? this.load("stop_function",payload)
              : this.load("authorize_function",{...payload,ticket:info.ticket});
          }
          if (row.enrolled && info.reserve) this.reserve(review, info.reserve, payload, language);
          const live = row.enrolled && !row.stopping ? row.live || [] : [];
          if (row.enrolled && !row.stopping) {
            // #1915: ordinary values change while the function runs. What chooses the connection does not.
            const note = document.createElement("small");
            note.dataset.liveSettings = String(live.length > 0);
            note.textContent = [live.length ? this.say.live : "", this.say.locked.replace("{stop}", a[1])].join(" ").trim();
            form.prepend(note);
            for (const box of [modem, ...Object.keys(inputs).filter(k => !live.includes(k)).map(k => wrappers[k])])
              for (const el of box.querySelectorAll("input,select,button")) el.disabled = true;
          }
          if (row.enrolled && !live.length) {
            for (const control of form.querySelectorAll("input,select,button"))
              if (!review.contains(control)) control.disabled = true;
            this.tidy(form, {origin, checked, links, review: null});
            this.bar(form, field)("refresh", w[5], () => this.load());
            return;
          }
        }
        if (row.reason === "binding_changed") {
          const reset = field("button","Start fresh with current source · Off");
          reset.onclick = () => {
            if (window.confirm("Keep the old revision in history and start with the current source in Off mode?"))
              this.load("reset_profile",payload);
          };
        }
        const read = () => {
          const values = {};
          for (const [k,el] of Object.entries(inputs)) values[k] = el.type === "checkbox" ?
            el.checked : el.type === "number" ? el.valueAsNumber : el.value;
          return values;
        };
        // What differs from the saved settings; also restores it after a refresh.
        const saved = {...read(), "": mode.value}, savedClocks = Object.fromEntries(Object.entries(clockDrafts).map(([k,d]) => [k,JSON.stringify(d.read())]));
        this.edited = () => {
          const now = {...read(), "": mode.value};
          const draft = Object.fromEntries(Object.entries(now).filter(([k,v]) => !Object.is(v, saved[k])));
          const clocks = Object.fromEntries(Object.entries(clockDrafts).map(([k,d]) => [k,d.read()]).filter(([k,raw]) => JSON.stringify(raw) !== savedClocks[k]));
          if (Object.keys(clocks).length) draft.__clockDrafts = clocks;  // UI-only: partial or invalid time rows are not in read().
          return draft;
        };
        this.apply = draft => {
          for (const [k,v] of Object.entries(draft)) {
            const el = k ? inputs[k] : mode;
            if (!el) continue;
            const before = el.value;
            if (el.type === "checkbox") el.checked = v;
            else el.value = Number.isNaN(v) ? "" : v;
            if (el.localName === "select" && el.selectedIndex < 0) el.value = before;
            el.oninput?.();
            el.onchange?.();
          }
          for (const [k,raw] of Object.entries(draft.__clockDrafts || {})) clockDrafts[k]?.restore(raw);
          this.redraw?.();
        };
        const mark = () => { if (!this.request && !this.inert) this.dirty ? this.tell("dirty", this.say.dirty) : this.tell("", ""); };
        form.addEventListener("input", mark);
        form.addEventListener("change", mark);
        form.addEventListener("click", e => { if (!e.target.closest?.(".pf-bar")) mark(); });
        if (row.undo) {
          const undo = field("button", w[4], form);
          undo.type = "button";
          undo.dataset.act = "undo";
          undo.onclick = () => this.load("undo_profile", payload);
        }
        this.tidy(form, {origin, checked, links, review: row.enrolled || row.function?.ticket ? null : review2});
        const button = this.bar(form, field);
        const save = button("save", this.fixedFeature ? text[19] : w[3]);
        save.style.background = "var(--primary-color,#05689d)";
        save.style.color = "var(--text-primary-color,white)";
        form.onsubmit = e => {
          e.preventDefault();
          this.load("save_profile", {...payload, mode:mode.value, values:read()});
        };
        if (row.reason) form.querySelectorAll("button,select,input").forEach(el => { el.disabled = true; });
        button("refresh", w[5], () => this.load());
        return;
      }
      this.bar(card, field)("refresh", w[5], () => this.load());
    }
    // Settings first; everything about the connection comes after them, folded.
    tidy(form, {origin, checked, links, review}) {
      const make = tag => document.createElement(tag);
      const about = this.fixedFeature && links ? this.querySelectorAll("[data-control-device],[data-function-guide]") : [];
      for (const el of about) if (!el.querySelector("[data-function-return]")) links.append(el);
      if (review && about.length) {
        const facts = review.querySelector("details");
        review.querySelector("h3")?.remove();
        if (facts) { facts.querySelector("summary").remove(); facts.replaceWith(...facts.childNodes); }
        links.append(...review.childNodes);
        review.remove();
      } else if (review) {
        const fold = make("details"), title = make("summary");
        fold.className = "pf-panel";
        title.textContent = this.say.device;
        review.querySelector("h3")?.remove();
        const facts = review.querySelector("details");
        if (facts) { facts.querySelector("summary").remove(); facts.replaceWith(...facts.childNodes); }
        fold.append(title, ...review.childNodes);
        review.remove();
        form.append(fold);
      }
      if (links) form.append(links);
      form.append(...[origin, checked, form.querySelector('[data-act="undo"]')].filter(Boolean));
    }
  }
  customElements.define(name, Preferences);
})();
