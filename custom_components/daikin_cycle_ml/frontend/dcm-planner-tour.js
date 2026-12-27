/*
 * First-use Planner tour. All tour navigation is local to the card.
 * HA's authenticated frontend store keeps one presentation flag per user.
 */
(function () {
  "use strict";

  const P = (window.DaikinPlannerCardParts = window.DaikinPlannerCardParts || {});
  const KEY = "daikin_cycle_ml/planner_tour_seen";
  const sessions = new WeakMap(); // also prevents duplicates across cards on one dashboard
  const tabs = ["today", "plan", "water", "savings", "advice", "control", "settings"];
  const copy = {
    en: {
      badge: "Take a tour", title: "Get to know Planner & Control", start: "Start tour", skip: "Skip",
      prev: "Previous", next: "Next", stop: "Stop tour", finish: "Finish", progress: "Step {n} of {total}",
      intro: "Visit the available tabs to see what the Planner knows and suggests. The tour makes no changes to your heat pump.",
      steps: [
        "See what the heat pump is doing now and what the Planner suggests next. A suggestion is not an instruction.",
        "Select a time slot to see prices, available weather and the reason for a proposal.",
        "Check the measured tank temperature or temperatures. The Daikin schedule and observed tank heating are shown separately when available.",
        "Compare measured costs with estimates. A proposed or confirmed action does not by itself prove a saving.",
        "Check what was proposed, blocked or confirmed and who took the action.",
        "Check who controls each function. Open its settings to review connections, imported preferences and learning. Pairing never enables control.",
        "Find your data sources, settings and diagnostics. The tour does not change any settings.",
      ],
    },
    pl: {
      badge: "Rozpocznij prezentację", title: "Poznaj Planner i sterowanie", start: "Rozpocznij", skip: "Pomiń",
      prev: "Wstecz", next: "Dalej", stop: "Zakończ prezentację", finish: "Gotowe", progress: "Krok {n} z {total}",
      intro: "Przejdź przez dostępne karty i zobacz, co Planner wie i co sugeruje. Prezentacja niczego nie zmienia w pompie ciepła.",
      steps: [
        "Zobacz, co teraz robi pompa ciepła i co Planner sugeruje dalej. Sugestia nie jest poleceniem.",
        "Wybierz przedział czasu, aby zobaczyć ceny, dostępną pogodę i powód propozycji.",
        "Sprawdź zmierzone temperatury zasobnika. Harmonogram Daikin i zaobserwowane podgrzewanie są pokazane osobno, jeśli są dostępne.",
        "Porównaj zmierzone koszty z szacunkami. Proponowane lub potwierdzone działanie samo w sobie nie dowodzi oszczędności.",
        "Sprawdź, co zaproponowano, zablokowano lub potwierdzono i kto wykonał działanie.",
        "Sprawdź, kto steruje każdą funkcją. W jej ustawieniach zobaczysz połączenia, zaimportowane preferencje i postęp uczenia. Samo połączenie nigdy nie włącza sterowania.",
        "Znajdziesz tu źródła danych, ustawienia i diagnostykę. Prezentacja nie zmienia żadnych ustawień.",
      ],
    },
    nl: {
      badge: "Rondleiding", title: "Leer Planner & regeling kennen", start: "Start rondleiding", skip: "Overslaan",
      prev: "Vorige", next: "Volgende", stop: "Stoppen", finish: "Afronden", progress: "Stap {n} van {total}",
      intro: "Ontdek in de beschikbare tabbladen wat Planner weet en voorstelt. De rondleiding verandert niets aan je warmtepomp.",
      steps: [
        "Zie wat je warmtepomp nu doet en wat Planner hierna voorstelt. Een voorstel is geen opdracht.",
        "Kies een tijdvak voor het tarief, de beschikbare weersverwachting en de reden achter een voorstel.",
        "Bekijk de gemeten tanktemperatuur. Bij twee sensoren zie je beide waarden. Het Daikin-schema en de gemeten opwarming staan apart als die gegevens beschikbaar zijn.",
        "Vergelijk gemeten kosten met schattingen. Een voorstel of bevestigde actie bewijst op zichzelf geen besparing.",
        "Zie wat werd voorgesteld, geblokkeerd of bevestigd, en wie de actie uitvoerde.",
        "Controleer wie elke functie regelt. Open de instellingen voor verbindingen, overgenomen voorkeuren en leerstatus. Koppelen activeert geen regeling.",
        "Hier vind je bronnen, instellingen en diagnose. De rondleiding verandert geen instellingen.",
      ],
    },
    fr: {
      badge: "Visite guidée", title: "Découvrez Planification et régulation", start: "Démarrer la visite", skip: "Passer",
      prev: "Précédent", next: "Suivant", stop: "Arrêter la visite", finish: "Terminer", progress: "Étape {n} sur {total}",
      intro: "Découvrez dans les onglets disponibles les informations et les propositions du planificateur. La visite ne change rien à votre pompe à chaleur.",
      steps: [
        "Voyez ce que fait la pompe à chaleur et ce que le planificateur propose ensuite. Une proposition n’est pas une commande.",
        "Sélectionnez un créneau pour voir le tarif, la météo disponible et la raison d’une proposition.",
        "Consultez la ou les températures mesurées du ballon. Le programme Daikin et la chauffe observée sont distincts lorsque ces données sont disponibles.",
        "Comparez les coûts mesurés aux estimations. Une proposition ou une action confirmée ne prouve pas une économie.",
        "Voyez ce qui a été proposé, bloqué ou confirmé, et qui a effectué l’action.",
        "Vérifiez qui pilote chaque fonction. Consultez les connexions, les réglages importés et l’apprentissage. L’association n’active aucune commande.",
        "Retrouvez vos sources, vos réglages et les diagnostics. La visite ne change aucun réglage.",
      ],
    },
    it: {
      badge: "Tour guidato", title: "Scopri Pianificazione e controllo", start: "Avvia il tour", skip: "Salta",
      prev: "Indietro", next: "Avanti", stop: "Interrompi", finish: "Fine", progress: "Passaggio {n} di {total}",
      intro: "Scopri cosa sa e cosa propone il Planner nelle schede disponibili. Il tour non modifica la pompa di calore.",
      steps: [
        "Vedi cosa sta facendo la pompa di calore e cosa propone il Planner. Una proposta non è un comando.",
        "Seleziona una fascia oraria per vedere la tariffa, le previsioni meteo disponibili e il motivo della proposta.",
        "Controlla la temperatura o le temperature misurate dell’accumulo. Il programma Daikin e il riscaldamento osservato sono separati, se disponibili.",
        "Confronta i costi misurati con le stime. Una proposta o un’azione confermata non dimostra da sola un risparmio.",
        "Vedi cosa è stato proposto, bloccato o confermato e chi ha eseguito l’azione.",
        "Verifica chi controlla ogni funzione. Apri le impostazioni per collegamenti, preferenze importate e apprendimento. L’associazione non attiva il controllo.",
        "Trova le fonti, le impostazioni e la diagnostica. Il tour non modifica le impostazioni.",
      ],
    },
    de: {
      badge: "Geführte Tour", title: "Planung und Steuerung kennenlernen", start: "Tour starten", skip: "Überspringen",
      prev: "Zurück", next: "Weiter", stop: "Beenden", finish: "Fertig", progress: "Schritt {n} von {total}",
      intro: "Sieh in den verfügbaren Registerkarten, was der Planer weiß und was er vorschlägt. Die Tour ändert nichts an der Wärmepumpe.",
      steps: [
        "Sieh, was die Wärmepumpe gerade tut und was der Planer vorschlägt. Ein Vorschlag ist kein Befehl.",
        "Wähle ein Zeitfenster, um den Tarif, die verfügbare Wettervorhersage und den Grund des Vorschlags zu sehen.",
        "Prüfe die gemessene Speichertemperatur oder -temperaturen. Daikin-Zeitplan und beobachtetes Aufheizen werden getrennt gezeigt, sofern verfügbar.",
        "Vergleiche gemessene Kosten mit Schätzungen. Ein Vorschlag oder eine bestätigte Aktion beweist allein keine Einsparung.",
        "Sieh, was vorgeschlagen, blockiert oder bestätigt wurde und wer die Aktion ausgeführt hat.",
        "Prüfe, wer die Funktion steuert. Öffne die Einstellungen für Verbindungen, übernommene Werte und Lernstand. Koppeln aktiviert keine Steuerung.",
        "Finde Quellen, Einstellungen und die Diagnose. Die Tour ändert keine Einstellungen.",
      ],
    },
  };

  function identity(card) {
    return { user: card._hass?.user?.id, connection: card._hass?.connection ?? card };
  }

  function scope(card) {
    const hass = card._hass, owner = identity(card);
    if (!card.isConnected || card.preview || card._m?.status !== "ok"
        || hass?.connected === false || !owner.user || typeof hass?.callWS !== "function") return null;
    return { ...owner, hass };
  }

  function release(card) {
    const tour = card._tour, record = tour?.record;
    tour?.cancelOffer?.();
    if (record?.owner === card) {
      record.owner = null;
      if (record.phase === "offered") record.phase = "new";
    }
    card._tour = null;
  }

  function current(card, owner) {
    const now = scope(card);
    return now?.connection === owner.connection && now.user === owner.user;
  }

  async function load(card, owner, record, retry = true) {
    try {
      const result = await owner.hass.callWS({ type: "frontend/get_user_data", key: KEY });
      record.phase = result?.value === null || result?.value === false ? "new" : "closed";
    } catch {
      if (retry && current(card, owner)) {
        await new Promise((resolve) => setTimeout(resolve, 350));
        if (current(card, owner)) return load(card, owner, record, false);
      }
      record.phase = "closed";
    }
    if (current(card, owner)) card._draw(true);
  }

  async function persist(card, owner, record) {
    if (!current(card, owner) || !["new", "offered"].includes(record.phase)) return;
    record.phase = "closed";
    card._tour?.cancelOffer?.();
    // Closing the card after the invitation was visible does not wait on a network acknowledgement.
    try { await owner.hass.callWS({ type: "frontend/set_user_data", key: KEY, value: true }); }
    catch { /* Keep replay available, and do not reopen in this connection. */ }
  }

  function offer(card, owner, record) {
    record.phase = "offered";
    record.owner = card;
    // The draw is synchronous; observe the rendered invitation, not an off-screen card.
    queueMicrotask(() => {
      if (!current(card, owner) || record.owner !== card || record.phase !== "offered") return;
      const panel = card.shadowRoot?.querySelector(".dcm-planner-tour");
      if (!panel) return;
      const doc = panel.ownerDocument;
      let firstFrame, secondFrame, observer, visible = false;
      const afterPaint = () => {
        if (!visible || doc.visibilityState === "hidden" || firstFrame !== undefined || secondFrame !== undefined) return;
        firstFrame = requestAnimationFrame(() => {
          firstFrame = undefined;
          secondFrame = requestAnimationFrame(() => {
            secondFrame = undefined;
            if (visible && doc.visibilityState !== "hidden" && panel.isConnected && record.owner === card) {
              void persist(card, owner, record);
            }
          });
        });
      };
      card._tour.cancelOffer = () => {
        observer?.disconnect();
        doc.removeEventListener("visibilitychange", afterPaint);
        cancelAnimationFrame(firstFrame);
        cancelAnimationFrame(secondFrame);
      };
      doc.addEventListener("visibilitychange", afterPaint);
      if (typeof IntersectionObserver === "function") {
        observer = new IntersectionObserver(([entry]) => {
          visible = entry.isIntersecting && entry.intersectionRatio > 0;
          if (visible) afterPaint();
        });
        observer.observe(panel);
      } else {
        const rect = panel.getBoundingClientRect();
        visible = rect.bottom > 0 && rect.top < innerHeight && rect.right > 0 && rect.left < innerWidth;
        if (visible) afterPaint();
      }
    });
  }

  function route(m) { return tabs.filter((tab) => tab === "settings" || m.tabs.includes(tab)); }

  function sync(card) {
    const owner = scope(card);
    let tour = card._tour;
    const who = identity(card);
    if (tour?.owner && (who.user !== tour.owner.user || who.connection !== tour.owner.connection)) {
      release(card);
      tour = null;
    }
    if (tour?.step !== undefined && tour.step !== card._m.tab) leave(card);
    if (card.preview || card._m.status !== "ok") {
      release(card);
      return null;
    }
    if (!owner) return tour;
    if (!tour?.owner) {
      let users = sessions.get(owner.connection);
      if (!users) { users = new Map(); sessions.set(owner.connection, users); }
      let record = users.get(owner.user);
      if (!record) {
        record = { phase: "loading", owner: null };
        users.set(owner.user, record);
        void load(card, owner, record);
      }
      if (tour?.participated) record.participated = true;
      tour = card._tour = { ...tour, owner, record, invited: false };
    }
    if (tour.record.phase === "new") {
      if (tour.record.participated) void persist(card, owner, tour.record);
      else offer(card, owner, tour.record);
    }
    tour.invited = tour.record.owner === card;
    return tour;
  }

  function button(action, label, primary = false) {
    return `<button type="button" class="dcm-tour-btn${primary ? " dcm-tour-primary" : ""}" data-tour-action="${action}">${action === "replay" ? '<span aria-hidden="true">ⓘ </span>' : ""}${P.model.esc(label)}</button>`;
  }

  function render(m) {
    const state = m.tour, t = copy[m.lang] || copy.en, esc = P.model.esc;
    if (!state || (!state.invited && state.step === undefined)) return "";
    if (state.step === undefined) {
      return `<section class="dcm-planner-tour" aria-label="${esc(t.title)}"><h3>${esc(t.title)}</h3><p>${esc(t.intro)}</p>`
        + `<div class="dcm-tour-actions">${button("skip", t.skip)}${button("start", t.start, true)}</div></section>`;
    }
    const available = route(m), step = available.indexOf(state.step), title = m.T.tabs[state.step];
    const progress = t.progress.replace("{n}", String(step + 1)).replace("{total}", String(available.length));
    return `<section class="dcm-planner-tour" data-tour-step="${step}" aria-label="${esc(t.badge)}">`
      + `<h3 tabindex="-1" data-tour-focus><small>${esc(progress)} · </small>${esc(title)}</h3><p>${esc(t.steps[tabs.indexOf(state.step)])}</p>`
      + `<div class="dcm-tour-actions">${button("stop", t.stop)}${step ? button("prev", t.prev) : ""}`
      + `${step === available.length - 1 ? button("finish", t.finish, true) : button("next", t.next, true)}</div></section>`;
  }

  function footer(m) {
    return m.tourAvailable ? button("replay", (copy[m.lang] || copy.en).badge) : "";
  }

  function focus(card, selector) { card.shadowRoot?.querySelector(selector)?.focus(); }

  function dismiss(card) {
    if (card._tour) {
      const { owner, record } = card._tour;
      if (owner && record) void persist(card, owner, record);
      if (record?.owner === card) record.owner = null;
      card._tour.participated = true;
      card._tour.invited = false;
      if (card._tour.record) card._tour.record.participated = true;
    }
  }

  function leave(card) {
    const state = card._tour;
    if (state?.step === undefined) return;
    card._previousPlannerTab = state.origin.previousSettingsTab;
    state.step = state.origin = undefined;
  }

  function close(card) {
    const origin = card._tour?.origin;
    leave(card);
    if (origin) {
      card._set({ tab: origin.tab, hour: origin.hour });
      card._previousPlannerTab = origin.previousSettingsTab;
    } else card._draw(true);
    /* the replay button is in Settings -> Help; the gear that leads there is always visible */
    focus(card, card._m.tab === "settings" ? '[data-tour-action="replay"]' : "[data-planner-settings]");
  }

  function click(card, action) {
    if (!card._m?.tourAvailable) return;
    const available = route(card._m);
    if (action === "start" || action === "replay") {
      const state = card._tour ??= { invited: false };
      if (state.step !== undefined) return;
      dismiss(card);
      state.origin = { tab: card._m.tab, hour: card._ui.hour, previousSettingsTab: card._previousPlannerTab };
      state.step = available[0];
    } else if (action === "skip" && card._tour?.invited) {
      dismiss(card);
      close(card);
      return;
    } else if (card._tour?.step !== undefined) {
      const state = card._tour;
      const index = available.indexOf(state.step);
      if (action === "stop" || (action === "finish" && index === available.length - 1)) {
        close(card);
        return;
      }
      if (action === "next" && index >= 0 && index < available.length - 1) state.step = available[index + 1];
      else if (action === "prev" && index > 0) state.step = available[index - 1];
      else return;
    } else return;
    card._set({ tab: card._tour.step, hour: null });
    focus(card, "[data-tour-focus]");
  }

  function keydown(card, event) {
    if (event.key !== "Escape" || !event.target?.closest?.(".dcm-planner-tour")) return;
    if (card._tour?.step === undefined && !card._tour?.invited) return;
    event.preventDefault();
    event.stopPropagation();
    click(card, card._tour.step === undefined ? "skip" : "stop");
  }

  P.tour = { sync, render, footer, click, keydown, leave, release };
  if (window.__dcmPlannerBoot) window.__dcmPlannerBoot();
})();
