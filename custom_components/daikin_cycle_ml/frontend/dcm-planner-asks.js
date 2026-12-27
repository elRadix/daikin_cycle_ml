/*
 * Daikin Cycle ML — Planner card: requests that wait for an answer (#1604).
 * Part of custom:daikin-planner-card, on top of the Today tab.
 *
 * A function in Ask mode sends nothing without an answer. The request itself (the
 * exact change, its ticket and its end time) is only given to an administrator.
 * Home Assistant checks everything again before a command goes out.
 */
(function () {
  "use strict";

  const P = (window.DaikinPlannerCardParts = window.DaikinPlannerCardParts || {});
  const COMMAND = "daikin_cycle_ml/native_commission", TRIM = "damped_lwt_comfort_trim";
  const SEEN_MS = 4000;
  const PLAN_KIND = { smart_hot_water: ["dhw_reheat"], solar_boost: ["solar_boost"], cheap_hours_preheat: ["preheat", "coast"] };
  const WORDS = {
    en: { boundedReturn: "For a bounded native hot-water boost, approval includes the safe return to your own setting, without another reply.", title: "Waiting for your answer", approve: "Approve", decline: "Decline", back: "Back to your own setting",
      until: "Answer by {u}", left: "{t} left", loading: "Loading the request…", admin: "Only an administrator can answer.",
      approved: "Approved. DCM checks everything once more and then sends the command.", declined: "Declined. Nothing changes.",
      failed: "The answer did not arrive. The request is being read again.", unavailable: "The request cannot be read right now.",
      on: "On", off: "Off", note: "Without an answer nothing changes." },
    nl: { boundedReturn: "Bij een begrensde native warmwaterboost omvat je goedkeuring ook de veilige terugkeer naar je eigen instelling, zonder nieuw antwoord.", title: "Wacht op je antwoord", approve: "Goedkeuren", decline: "Weigeren", back: "Terug naar je eigen instelling",
      until: "Antwoord vóór {u}", left: "Nog {t}", loading: "De vraag wordt geladen…", admin: "Alleen een beheerder kan antwoorden.",
      approved: "Goedgekeurd. DCM controleert alles nog een keer en stuurt dan de opdracht.", declined: "Geweigerd. Er verandert niets.",
      failed: "Het antwoord is niet aangekomen. De vraag wordt opnieuw gelezen.", unavailable: "De vraag is nu niet te lezen.",
      on: "Aan", off: "Uit", note: "Zonder antwoord verandert er niets." },
    fr: { boundedReturn: "Pour une relance native d’eau chaude limitée, votre accord comprend le retour sécurisé à votre réglage, sans autre réponse.", title: "En attente de votre réponse", approve: "Approuver", decline: "Refuser", back: "Retour à votre propre réglage",
      until: "Répondez avant {u}", left: "Encore {t}", loading: "Chargement de la demande…", admin: "Seul un administrateur peut répondre.",
      approved: "Approuvé. DCM vérifie tout une dernière fois, puis envoie la commande.", declined: "Refusé. Rien ne change.",
      failed: "La réponse n’est pas arrivée. La demande est relue.", unavailable: "La demande est illisible pour le moment.",
      on: "Marche", off: "Arrêt", note: "Sans réponse, rien ne change." },
    it: { boundedReturn: "Per un aumento nativo limitato dell’acqua calda, l’approvazione comprende il ripristino sicuro della tua impostazione, senza un’altra risposta.", title: "In attesa della tua risposta", approve: "Approva", decline: "Rifiuta", back: "Ritorno alla tua impostazione",
      until: "Rispondi entro {u}", left: "Ancora {t}", loading: "Caricamento della richiesta…", admin: "Solo un amministratore può rispondere.",
      approved: "Approvato. DCM ricontrolla tutto e poi invia il comando.", declined: "Rifiutato. Non cambia nulla.",
      failed: "La risposta non è arrivata. La richiesta viene riletta.", unavailable: "La richiesta non è leggibile in questo momento.",
      on: "Acceso", off: "Spento", note: "Senza risposta non cambia nulla." },
    de: { boundedReturn: "Bei einer zeitlich begrenzten nativen Warmwasseranhebung umfasst die Genehmigung auch die sichere Rückkehr zur eigenen Einstellung, ohne weitere Antwort.", title: "Wartet auf deine Antwort", approve: "Genehmigen", decline: "Ablehnen", back: "Zurück zu deiner eigenen Einstellung",
      until: "Antworte bis {u}", left: "Noch {t}", loading: "Anfrage wird geladen…", admin: "Nur ein Administrator kann antworten.",
      approved: "Genehmigt. DCM prüft alles noch einmal und sendet dann den Befehl.", declined: "Abgelehnt. Es ändert sich nichts.",
      failed: "Die Antwort ist nicht angekommen. Die Anfrage wird neu gelesen.", unavailable: "Die Anfrage ist gerade nicht lesbar.",
      on: "Ein", off: "Aus", note: "Ohne Antwort ändert sich nichts." },
    pl: { boundedReturn: "Przy ograniczonym czasowo natywnym dogrzaniu wody zgoda obejmuje również bezpieczny powrót do własnego ustawienia, bez kolejnej odpowiedzi.", title: "Czeka na Twoją odpowiedź", approve: "Zatwierdź", decline: "Odrzuć", back: "Powrót do własnego ustawienia",
      until: "Odpowiedz do {u}", left: "Pozostało {t}", loading: "Wczytywanie prośby…", admin: "Odpowiedzieć może tylko administrator.",
      approved: "Zatwierdzono. DCM sprawdzi wszystko jeszcze raz i wyśle polecenie.", declined: "Odrzucono. Nic się nie zmieni.",
      failed: "Odpowiedź nie dotarła. Prośba jest wczytywana ponownie.", unavailable: "Prośby nie można teraz odczytać.",
      on: "Włączone", off: "Wyłączone", note: "Bez odpowiedzi nic się nie zmieni." },
  };

  const native = (m) => m.control?.attributes?.native_control || {};

  /* Which functions wait. Comfort Trim keeps its request in its own review. */
  function waiting(m) {
    const raw = native(m), commission = raw.commissioning || {};
    const found = Object.keys(raw.functions || {}).filter((name) => raw.functions[name] === "ask_pending");
    if (commission.configured === "ask" && ["ready", "verified"].includes(commission.state)) found.push(TRIM);
    return found;
  }

  /* The review of Comfort Trim in the shape of the other requests. */
  function trimOffer(check) {
    if (check?.configured !== "ask" || !check.ticket || !Number.isFinite(check.baseline)) return null;
    const returning = check.enrolled === true;
    if (returning ? check.state !== "verified" : check.state !== "ready" || !Number.isFinite(check.requested)) return null;
    return { ticket: check.ticket, returning, expires: check.expires, unit: { kelvin_delta: "K", celsius: "°C" }[check.unit] || "",
      before: returning ? check.requested ?? check.adjustment?.wanted : check.baseline, after: returning ? check.baseline : check.requested,
      actions: [returning ? "ask_return" : "select_ask", "decline"] };
  }

  function stop(card) { clearInterval(card._askTimer); card._askTimer = null; }

  const clock = (seconds) => {
    const left = Math.max(0, Math.ceil(seconds));
    const two = (value) => String(value).padStart(2, "0"), minutes = Math.floor(left / 60);
    return (minutes < 60 ? minutes : Math.floor(minutes / 60) + ":" + two(minutes % 60)) + ":" + two(left % 60);
  };

  function tick(card) {
    const root = card.shadowRoot, m = card._m, L = WORDS[m?.lang] || WORDS.en, now = Date.now() / 1000;
    for (const node of root.querySelectorAll("[data-ask-until]")) {
      const left = Number(node.getAttribute("data-ask-until")) - now;
      if (left <= 0) { card._draw(true); return; }
      node.textContent = P.model.fill(L.left, { t: clock(left) });
    }
  }

  function sync(card, m) {
    const pc = m.pc, names = m.status === "ok" && m.tab === "today" ? waiting(m) : [];
    if (card._asks?.key !== pc?.key) card._asks = { key: pc?.key, rows: {} };
    const rows = card._asks.rows, stamp = m.control?.last_updated;
    for (const name of Object.keys(rows)) if (!names.includes(name)) delete rows[name];
    m.asks = { rows, names, admin: !!pc?.admin && !!pc?.entry };
    if (!m.asks.admin || !card.isConnected) names.length || stop(card);
    else for (const name of names) {
      const row = rows[name];
      if (row && (row.busy || row.stamp === stamp)) continue;
      // What was answered stays away; only another request (another ticket) shows again.
      const next = rows[name] = { offer: row?.offer, said: row?.said, answered: row?.answered, gone: row?.gone, failed: row?.failed, sending: row?.sending, busy: true, stamp };
      const trim = name === TRIM;
      Promise.resolve().then(() => card._hass.callWS({ type: COMMAND, entry_id: pc.entry,
        ...(trim ? { action: "planner_status" } : { action: "function_status", feature: name }) }))
        .then((data) => {
          const offer = trim ? trimOffer(data) : data;
          if (offer && offer.ticket === next.answered) return;
          const sending = next.sending && offer?.ticket === next.offer?.ticket;
          Object.assign(next, { offer, said: null, answered: null, gone: !offer, sending });
        }, () => { if (!next.answered) Object.assign(next, { offer: null, error: true }); })
        .finally(() => { next.busy = false; if (card._asks?.rows[name] === next) card._draw(true); });
    }
    const live = Object.values(rows).some((row) => row.offer?.expires > Date.now() / 1000 && !row.said);
    if (!live || !card.isConnected) stop(card);
    else card._askTimer ??= setInterval(() => tick(card), 1000);
  }

  function change(m, name, offer, L) {
    const payload = offer.payload || {}, entity = payload.entity_id, state = m.hass.states?.[entity];
    const operation = String(offer.service || "").split(".")[1] || "";
    const climate = String(entity).startsWith("climate.") && payload.temperature !== undefined;
    const unit = offer.unit ?? (climate ? "°C" : state?.attributes?.unit_of_measurement || "");
    const shown = (value) => {
      if (value === undefined || value === null || value === "") return null;
      if (["off", false].includes(value)) return L.off;
      if (["on", "heat", true].includes(value)) return L.on;
      return Number.isFinite(Number(value)) ? P.model.fmt(Number(value), Number.isInteger(Number(value)) ? 0 : 1, m.lang) + (unit ? " " + unit : "") : String(value);
    };
    const after = shown(offer.after ?? payload.value ?? payload.option ?? payload.hvac_mode ?? payload.temperature
      ?? payload.operation_mode ?? (operation === "turn_on" ? "on" : operation === "turn_off" ? "off" : null));
    const before = shown(offer.before ?? (climate ? state?.attributes?.temperature : state?.state));
    const label = state?.attributes?.friendly_name || "";
    const slot = (m.planAttributes?.actions || []).find((a) => (PLAN_KIND[name] || []).includes(a.kind) && a.end > Date.now() / 1000);
    return { label, before, after, when: !offer.returning && slot ? [m.hhmm(slot.start) + "–" + m.hhmm(slot.end), P.day.planEnds(m, slot)].filter(Boolean).join(" · ") : "" };
  }

  function row(m, name) {
    const L = WORDS[m.lang] || WORDS.en, E = P.model.esc, r = m.asks.rows[name], offer = r?.offer;
    const title = P.views.featureName(m.lang, name);
    const say = (text) => `<p class="ask-note" role="status">${E(text)}</p>`;
    const head = (extra = "") => `<div class="ask-head"><b>${E(title)}</b>${extra}</div>`;
    const wrap = (html) => `<article class="ask-row" data-ask="${E(name)}">${html}</article>`;
    if (!m.asks.admin) return wrap(head() + say(L.admin));
    if (r?.gone) return "";
    if (r?.said) return wrap(head() + say(L[r.said]));
    if (!offer) return wrap(head() + say(r?.error && !r.busy ? L.unavailable : L.loading));
    const left = offer.expires - Date.now() / 1000;
    if (!(left > 0)) return "";        // lapsed; a new request follows when it is still useful
    const c = change(m, name, offer, L);
    return wrap(head() + `<p class="ask-time">${E(P.model.fill(L.until, { u: m.hhmm(offer.expires) }))}<span class="ask-left" role="timer" data-ask-until="${offer.expires}">${E(P.model.fill(L.left, { t: clock(left) }))}</span></p>`
      + (offer.returning ? `<p>${E(L.back)}</p>` : "") + (c.label ? `<p class="ask-note">${E(c.label)}</p>` : "")
      + (c.after ? `<p class="ask-change">${c.before ? `${E(c.before)} <span aria-hidden="true">→</span> ` : ""}<b>${E(c.after)}</b></p>` : "")
      + (c.when ? `<p>${E(c.when)}</p>` : "")
      + (name === "smart_hot_water" && !offer.returning ? say(L.boundedReturn) : "")
      + `<div class="ask-buttons"><button type="button" class="btn pri" data-ask-answer="approve"${r.sending ? " disabled" : ""}>${E(L.approve)}</button>`
      + `<button type="button" class="btn" data-ask-answer="decline"${r.sending ? " disabled" : ""}>${E(L.decline)}</button></div>`
      + (r.failed ? say(L.failed) : ""));
  }

  function render(m) {
    const asks = m.asks;
    if (!asks) return "";
    const L = WORDS[m.lang] || WORDS.en, E = P.model.esc, html = asks.names.map((name) => row(m, name)).join("");
    if (!html) return "";
    return `<section class="summary-panel asks" data-asks aria-label="${E(L.title)}"><h3>${E(L.title)}</h3>${html}`
      + (html.includes("data-ask-answer") ? `<p class="muted">${E(L.note)}</p>` : "") + "</section>";
  }

  /* A click on Approve or Decline. The ticket names exactly the change on the screen. */
  function click(card, el) {
    const answer = el.getAttribute("data-ask-answer");
    if (!answer) return false;
    const context = card._asks, pc = card._pc;
    const name = el.closest("[data-ask]")?.getAttribute("data-ask"), r = context?.rows[name], offer = r?.offer;
    if (!offer || r.sending || r.said || !pc?.admin || !pc.entry) return true;
    if (offer.expires <= Date.now() / 1000) { card._draw(true); return true; }
    const current = () => card._asks === context && card._pc === pc && card.isConnected
      && card._hass?.connected !== false && card._hass?.user?.is_admin === true && card._hass.user.id === pc.user;
    const matching = () => current() && context.rows[name]?.offer?.ticket === offer.ticket ? context.rows[name] : null;
    const approve = answer === "approve";
    const action = offer.actions ? offer.actions[approve ? 0 : 1] : approve ? "function_approve" : "function_decline";
    r.sending = true; r.failed = false;
    card._draw(true);
    Promise.resolve().then(() => {
      if (!matching() || offer.expires <= Date.now() / 1000) return false;
      return Promise.resolve(card._hass.callWS({ type: COMMAND, entry_id: pc.entry, action, ticket: offer.ticket,
        ...(offer.actions ? {} : { feature: name }) })).then(() => true);
    }).then(sent => {
      const last = matching();
      if (!sent || !last) return;
      last.said = approve ? "approved" : "declined";
      last.answered = offer.ticket;
      setTimeout(() => {              // seen; then it leaves this ticket's list
        const same = matching();
        if (same?.answered === offer.ticket) { same.gone = true; card._draw(true); }
      }, SEEN_MS);
    }, () => {
      const last = matching();
      if (last) { last.failed = true; last.stamp = null; }
    }).finally(() => {
      r.sending = false;
      const last = matching();
      if (last) last.sending = false;
      if (current()) card._draw(true);
    });
    return true;
  }

  const style = `
    .asks{border:2px solid var(--warning-color,#E65100)}
    .ask-row{padding:.6rem 0;border-top:1px solid var(--divider-color)} .ask-row p{margin:.25rem 0}
    .ask-head{display:flex;flex-wrap:wrap;gap:.2rem .6rem;justify-content:space-between;align-items:baseline}
    .ask-row .ask-time{display:flex;flex-wrap:wrap;gap:.1rem .6rem;justify-content:space-between;align-items:baseline;margin:.4rem 0;padding:.4rem .6rem;border-radius:.6rem;background:var(--secondary-background-color,#f2f4f6)}
    .ask-left{font-size:1.15rem;font-variant-numeric:tabular-nums;font-weight:700;white-space:nowrap}
    .ask-note{color:var(--secondary-text-color);font-size:.86rem;overflow-wrap:anywhere} .ask-change{font-size:1.25rem}
    .ask-buttons{display:grid;grid-template-columns:1fr 1fr;gap:.5rem;margin-top:.5rem} .ask-buttons .btn:not(.pri){border-color:var(--secondary-text-color,#5f6b76)}`;

  P.asks = { sync, render, click, stop, style, WORDS };
  if (window.__dcmPlannerBoot) window.__dcmPlannerBoot();
})();
