/*
 * Daikin Cycle ML — Planner card: the Plan and Savings tabs (#672, v2.0).
 * Part of custom:daikin-planner-card (see daikin-planner-card.js). Pure
 * functions, no DOM: tested under Node.
 *
 * Plan: every planned action in time order, with why, what it does to the
 * room, the modelled saving (or extra cost) and its details (the price,
 * outside temperature and sun of its hours). Nothing here says an action
 * was carried out: the card advises; a blueprint acts only when set up.
 *
 * Savings: four things kept apart, never summed: the measured electricity
 * cost of a period, the same kWh at the usual hours (a comparison), today's
 * modelled opportunities and the blueprint ledger.
 */
(function () {
  "use strict";

  const P = (window.DaikinPlannerCardParts = window.DaikinPlannerCardParts || {});
  const PERIODS = ["week", "month", "year"];
  const ICON = { preheat: "🔥", coast: "🌙", dhw_reheat: "💧", solar_boost: "☀" };

  const BLUEPRINTS = {
    timing: "cheap_hours_preheat", solar: "solar_boost", hotWater: "smart_hot_water",
  };
  const BPTEXT = {
    en: { timing: "Efficient Heating Timing", solar: "Solar Boost", hotWater: "Smart Hot Water",
      start: "Open Control to review this function.", fixed: "With a fixed tariff, timing can help if the heat pump runs more efficiently.",
      dynamic: "Timing uses the price per unit of heat (electricity price ÷ COP)." },
    pl: { timing: "Ogrzewanie w najlepszym czasie", solar: "Doładowanie słoneczne", hotWater: "Inteligentna CWU",
      start: "Otwórz Sterowanie, aby sprawdzić tę funkcję.", fixed: "Przy stałej taryfie zmiana pory pomaga, gdy pompa ciepła pracuje sprawniej.",
      dynamic: "Wybór pory opiera się na cenie jednostki ciepła (cena prądu ÷ COP)." },
    nl: { timing: "Efficiënt verwarmen op het juiste moment", solar: "Zonneboost", hotWater: "Slim warm water",
      start: "Bekijk deze functie in Regeling.", fixed: "Met een vast tarief kan de timing helpen als de warmtepomp efficiënter draait.",
      dynamic: "De timing gebruikt de prijs per eenheid warmte (stroomprijs ÷ COP)." },
    fr: { timing: "Chauffer efficacement au bon moment", solar: "Boost solaire", hotWater: "Eau chaude intelligente",
      start: "Consultez cette fonction dans Pilotage.", fixed: "Avec un tarif fixe, le choix de l’heure peut aider si la pompe à chaleur fonctionne plus efficacement.",
      dynamic: "Le choix de l’heure tient compte du coût de la chaleur (prix de l’électricité ÷ COP)." },
    it: { timing: "Riscaldare in modo efficiente al momento giusto", solar: "Boost solare", hotWater: "Acqua calda intelligente",
      start: "Controlla questa funzione in Controllo.", fixed: "Con una tariffa fissa, scegliere l’ora può aiutare se la pompa di calore è più efficiente.",
      dynamic: "La scelta dell’ora considera il costo del calore (prezzo dell’elettricità ÷ COP)." },
    de: { timing: "Zum richtigen Zeitpunkt effizient heizen", solar: "Solar-Boost", hotWater: "Intelligentes Warmwasser",
      start: "Prüfe diese Funktion unter Steuerung.", fixed: "Bei einem festen Tarif kann die Wahl der Uhrzeit helfen, wenn die Wärmepumpe dann effizienter ist.",
      dynamic: "Die Wahl der Uhrzeit berücksichtigt die Wärmekosten (Strompreis ÷ COP)." },
  };

  const PLANTEXT = {
    en: { quiet: "No changes recommended", keep: "Leave your settings as they are for the rest of today.",
      context: "Forecast context", mild: "Mild outdoors: the heat pump may cycle. This is not a recommendation.",
      timeline: "Timeline", upcoming: "Upcoming windows", scheduled: "Scheduled hot water", scheduleKept: "The heat pump’s usual hot-water schedule is unchanged." },
    pl: { quiet: "Nie zaleca się zmian", keep: "Do końca dnia pozostaw swoje ustawienia bez zmian.",
      context: "Kontekst prognozy", mild: "Łagodna pogoda: pompa ciepła może taktować. To nie jest zalecenie.",
      timeline: "Oś czasu", upcoming: "Nadchodzące okna", scheduled: "Zaplanowana ciepła woda", scheduleKept: "Zwykły harmonogram CWU pompy ciepła pozostaje bez zmian." },
    nl: { quiet: "Geen aanpassing aanbevolen", keep: "Laat je verwarming voor de rest van vandaag zoals ze staat.",
      context: "Verwachting bekijken", mild: "Zacht buiten. Je warmtepomp draait mogelijk in kortere cycli.",
      timeline: "Tijdlijn", upcoming: "Geplande momenten", scheduled: "Gepland warm water", scheduleKept: "Het normale warmwaterschema blijft ongewijzigd." },
    fr: { quiet: "Aucun changement conseillé", keep: "Gardez vos réglages actuels pour le reste de la journée.",
      context: "Voir les prévisions", mild: "Temps doux : la pompe à chaleur peut démarrer et s’arrêter plus souvent. Ce n’est pas un conseil.",
      timeline: "Chronologie", upcoming: "Créneaux à venir", scheduled: "Eau chaude programmée", scheduleKept: "Le programme habituel d’eau chaude reste inchangé." },
    it: { quiet: "Nessuna modifica consigliata", keep: "Lascia invariate le impostazioni per il resto della giornata.",
      context: "Vedi le previsioni", mild: "Clima mite: la pompa di calore potrebbe accendersi e spegnersi più spesso. Non è un consiglio.",
      timeline: "Cronologia", upcoming: "Fasce in arrivo", scheduled: "Acqua calda programmata", scheduleKept: "Il programma abituale dell’acqua calda rimane invariato." },
    de: { quiet: "Keine Änderung empfohlen", keep: "Lass die Einstellungen für den Rest des Tages unverändert.",
      context: "Vorhersage ansehen", mild: "Mildes Wetter: Die Wärmepumpe kann öfter ein- und ausschalten. Das ist keine Empfehlung.",
      timeline: "Verlauf", upcoming: "Kommende Zeitfenster", scheduled: "Geplantes Warmwasser", scheduleKept: "Der übliche Warmwasser-Zeitplan bleibt unverändert." },
  };

  const VIEW_TEXT = {
    en: { recorded: "Recorded activity", forecast: "Forecast or estimate", proposed: "Proposed · not scheduled",
      hourly: "Inspect an hour", scheduled: "Existing schedule", prior: "Earlier proposal", cannotConfirm: "An automation report is not equipment confirmation.",
      log: "Advice, actions and outcomes", missingActor: "Source not identified", reported: "Reported by automation", priced: "Priced days",
      energyMissing: "Not available", blocked: "Blocked", approved: "Approved · not confirmed", outcome: "Outcome" },
    pl: { recorded: "Zapisana praca", forecast: "Prognoza lub szacunek", proposed: "Proponowane · niezaplanowane",
      hourly: "Sprawdź godzinę", scheduled: "Istniejący harmonogram", prior: "Wcześniejsza propozycja", cannotConfirm: "Zgłoszenie automatyzacji nie jest potwierdzeniem z urządzenia.",
      log: "Zalecenia, działania i wyniki", missingActor: "Nie rozpoznano źródła", reported: "Zgłoszone przez automatyzację", priced: "Dni z ceną",
      energyMissing: "Niedostępne", blocked: "Zablokowane", approved: "Zatwierdzone · niepotwierdzone", outcome: "Wynik" },
    nl: { recorded: "Waargenomen activiteit", forecast: "Verwachting of schatting", proposed: "Voorstel · niet ingepland",
      hourly: "Bekijk een uur", scheduled: "Bestaand schema", prior: "Eerder voorstel", cannotConfirm: "Een melding van een automatisering bevestigt niet wat het toestel heeft gedaan.",
      log: "Adviezen, acties en uitkomsten", missingActor: "Bron niet bekend", reported: "Automation meldt opvolging", priced: "Dagen met tarief",
      energyMissing: "Niet beschikbaar", blocked: "Geblokkeerd", approved: "Goedgekeurd · niet bevestigd", outcome: "Uitkomst" },
    fr: { recorded: "Activité observée", forecast: "Prévision ou estimation", proposed: "Proposition · non programmée",
      hourly: "Consulter une heure", scheduled: "Programme existant", prior: "Proposition antérieure", cannotConfirm: "Le signalement d’une automatisation ne confirme pas l’action de l’équipement.",
      log: "Conseils, actions et résultats", missingActor: "Source non identifiée", reported: "Signalé par l’automatisation", priced: "Jours avec tarif",
      energyMissing: "Non disponible", blocked: "Bloqué", approved: "Approuvé · non confirmé", outcome: "Résultat" },
    it: { recorded: "Attività osservata", forecast: "Previsione o stima", proposed: "Proposta · non programmata",
      hourly: "Vedi un’ora", scheduled: "Programma esistente", prior: "Proposta precedente", cannotConfirm: "Una segnalazione dell’automazione non conferma l’azione dell’apparecchio.",
      log: "Consigli, azioni e risultati", missingActor: "Fonte non identificata", reported: "Segnalato dall’automazione", priced: "Giorni con tariffa",
      energyMissing: "Non disponibile", blocked: "Bloccato", approved: "Approvato · non confermato", outcome: "Esito" },
    de: { recorded: "Beobachtete Aktivität", forecast: "Vorhersage oder Schätzung", proposed: "Vorschlag · nicht geplant",
      hourly: "Eine Stunde ansehen", scheduled: "Bestehender Zeitplan", prior: "Früherer Vorschlag", cannotConfirm: "Eine Meldung der Automation bestätigt nicht die Aktion des Geräts.",
      log: "Empfehlungen, Aktionen und Ergebnisse", missingActor: "Unbekannte Quelle", reported: "Von der Automation gemeldet", priced: "Tage mit Tarif",
      energyMissing: "Nicht verfügbar", blocked: "Blockiert", approved: "Genehmigt · nicht bestätigt", outcome: "Ergebnis" },
  };
  const labelsFor = (m) => VIEW_TEXT[m.lang] || VIEW_TEXT.en;
  function planStatus(m, row, raw = row.raw) {
    if (row.kind !== "dhw_reheat" || raw?.moved !== false) return "proposal";
    // A reheat the optimizer did not move can come from learned usage.
    // Only the independently reported, fresh next Daikin reheat proves a schedule.
    return Number.isFinite(row.start) && m.waterComfort?.normal?.start === row.start ? "scheduled" : "forecast";
  }

  const JOINT_REASONS = [
    "telemetry_stale", "heating_protection_active", "reheat_in_progress", "tank_reserve_unverified",
    "disinfection_not_cleared", "native_schedule_unverified", "draw_profile_unverified", "joint_model_unverified",
  ];
  const JOINT_TEXT = {
    en: ["Solar for rooms and hot water", "Waiting for recent heat-pump data.", "Heat-pump protection takes priority.", "The tank is already reheating.", "The hot-water reserve isn’t known reliably.", "The disinfection cycle takes priority.", "The normal reheat time isn’t known.", "There isn’t enough hot-water usage history yet.", "Not enough evidence to compare the two uses of solar fairly. The normal schedule stays in place."],
    pl: ["Słońce dla pomieszczeń i ciepłej wody", "Oczekiwanie na nowe dane pompy ciepła.", "Pierwszeństwo ma ochrona pompy ciepła.", "Zasobnik jest już dogrzewany.", "Zapas CWU nie jest dokładnie znany.", "Pierwszeństwo ma cykl dezynfekcji.", "Zwykła pora dogrzewania nie jest znana.", "Historia zużycia ciepłej wody jest jeszcze za krótka.", "Za mało danych, aby uczciwie porównać oba sposoby wykorzystania słońca. Obowiązuje zwykły harmonogram."],
    nl: ["Zonnestroom voor verwarming en warm water", "Wacht op recente warmtepompgegevens.", "De beveiliging van de warmtepomp krijgt voorrang.", "Het vat wordt al opgewarmd.", "De warmwatervoorraad is niet betrouwbaar bekend.", "De desinfectiecyclus krijgt voorrang.", "De normale opwarmtijd is niet bekend.", "Er zijn nog te weinig gegevens over het warmwatergebruik.", "Te weinig gegevens om beide toepassingen eerlijk te vergelijken. Het normale schema blijft gelden."],
    fr: ["Solaire pour le chauffage et l’eau chaude", "En attente de données récentes de la pompe à chaleur.", "La protection de la pompe à chaleur est prioritaire.", "Le ballon est déjà en chauffe.", "La réserve d’eau chaude n’est pas connue de façon fiable.", "Le cycle de désinfection est prioritaire.", "L’heure habituelle de chauffe n’est pas connue.", "L’historique d’eau chaude est encore trop court.", "Données insuffisantes pour comparer les deux usages du solaire. La programmation habituelle reste en place."],
    it: ["Solare per riscaldamento e acqua calda", "In attesa di dati recenti della pompa di calore.", "La protezione della pompa di calore ha la priorità.", "Il serbatoio si sta già riscaldando.", "La riserva di acqua calda non è nota con certezza.", "Il ciclo di disinfezione ha la priorità.", "L’orario abituale di riscaldamento non è noto.", "Lo storico di utilizzo dell’acqua calda è ancora insufficiente.", "Dati insufficienti per confrontare i due usi del solare. Il programma abituale rimane invariato."],
    de: ["Solar für Heizung und Warmwasser", "Warte auf aktuelle Daten der Wärmepumpe.", "Der Schutz der Wärmepumpe hat Vorrang.", "Der Speicher heizt bereits.", "Die Warmwasserreserve ist nicht sicher bekannt.", "Die Desinfektion hat Vorrang.", "Die übliche Aufheizzeit ist nicht bekannt.", "Der Warmwasserverlauf reicht noch nicht aus.", "Zu wenige Daten, um die beiden Solarnutzungen zu vergleichen. Der übliche Zeitplan bleibt unverändert."],
  };

  function jointSolarStatus(report, lang) {
    if (!report || report.status !== "withheld" || report.mode !== "advice" || report.native_schedule_unchanged !== true) return null;
    const index = JOINT_REASONS.indexOf(report.reason);
    if (index < 0) return null;
    const text = JOINT_TEXT[lang] || JOINT_TEXT.en;
    return { title: text[0], reason: text[index + 1] };
  }

  function functionFor(raw, priceKind) {
    if (!raw) return null;
    if (raw.kind === "preheat" || raw.kind === "coast") return {
      key: "timing", context: priceKind === "fixed" ? "fixed" : priceKind === "dynamic" ? "dynamic" : null,
    };
    if (raw.kind === "solar_boost") return { key: "solar" };
    return raw.kind === "dhw_reheat" && raw.moved === true ? { key: "hotWater" } : null;
  }

  function nativeHint(m, recommendation) {
    if (!recommendation) return "";
    const text = BPTEXT[m.lang] || BPTEXT.en, esc = P.model.esc;
    const file = BLUEPRINTS[recommendation.key];
    const context = recommendation.context ? " " + esc(text[recommendation.context]) : "";
    return `<div class="aw plan-blueprint" data-plan-feature="${file}"><button type="button" data-tab="control">${esc(text[recommendation.key])}</button> ${esc(text.start)}${context}</div>`;
  }

  /* the hours an action covers: mean price, outside temperature and sun */
  function details(m, p) {
    const M = P.model, T = m.T.pl, tl = m.tl, lang = m.lang;
    const inside = (r) => r.ts !== null && r.ts < p.end && r.ts + 3600 > p.start;
    const mean = (xs) => (xs.length ? xs.reduce((s, v) => s + v, 0) / xs.length : null);
    const pr = tl.price.filter(inside).filter((r) => r.v !== null);
    const to = tl.t_out.filter(inside).filter((r) => r.v !== null);
    const sun = tl.solar.filter(inside).filter((r) => r.kw !== null);
    const out = [];
    const mp = mean(pr.map((r) => r.v));
    if (mp !== null) {
      const lv = pr.map((r) => r.level).filter(Boolean);
      out.push([T.d_price, m.cash(mp) + "/kWh" + (lv.length ? " · " + m.T.levels[lv[0]] : "")]);
    }
    for (const source of ["measured", "forecast"]) {
      const mt = mean(to.filter((r) => r.src === source).map((r) => r.v));
      if (mt !== null) out.push([T.d_out, M.fmt(mt, 1, lang) + " °C · " + m.T.src[source]]);
    }
    const ms = mean(sun.map((r) => r.kw));
    if (ms !== null && ms > 0) out.push([T.d_sun, M.fmt(ms, 1, lang) + " kW · " + m.T.src.forecast]);
    if (p.raw && p.raw.planned && p.raw.moved) out.push([T.d_usual, m.hhmm(p.raw.planned)]);
    if (p.basis) out.push([T.d_basis, p.basis]);
    return out;
  }

  function planModel(m, a) {
    const raws = Array.isArray(a.actions) ? a.actions : [];
    const now = Math.max(P.model.num(a.now) ?? m.waterClock, m.waterClock);
    return m.planned.filter((p) => p.start !== null && p.end !== null && p.start < p.end)
      .sort((x, y) => x.start - y.start || String(x.kind).localeCompare(y.kind)).map((p) => {
      const raw = raws.find((r) => r.kind === p.kind && P.model.num(r.start) === p.start) || null;
      const it = Object.assign({}, p, { raw, recommendation: functionFor(raw, a.price_kind), past: p.end <= now, when: m.hhmm(p.start) + "–" + m.hhmm(p.end),
        comfort: P.today ? P.today.comfort(p.kind, raw, a.house || {}, m.T, m.lang) : null });
      it.details = details(m, it);
      return it;
    });
  }

  function planTimeline(m, text, labels) {
    const { start, end } = m.tl, E = P.model.esc;
    if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) return "";
    const hours = m.hours || [], counts = new Map(), seen = new Map();
    for (const hour of hours) counts.set(hour.label, (counts.get(hour.label) || 0) + 1);
    const options = hours.map(({i, label}) => {
      const n = (seen.get(label) || 0) + 1;
      seen.set(label, n);
      return `<option value="${i}"${m.hour?.i === i ? " selected" : ""}>${E(label)}${counts.get(label) > 1 ? " (" + n + ")" : ""}</option>`;
    }).join("");
    const picker = options ? `<label class="hour-picker"><span>${E(labels.hourly)}</span><select data-plan-hour>
      <option value="">${E(m.T.none)}</option>${options}</select></label>` : "";
    const guide = [labels.recorded, labels.forecast, labels.proposed];
    if (m.plan?.some((p) => planStatus(m, p) === "scheduled")) guide.push(labels.scheduled);
    return `<section class="sect plan-overview-rail" aria-label="${E(text.timeline)}"><h4>${E(text.timeline)}</h4><div class="note">`
      + `<div class="chart">${P.render.timelineSvg(m)}</div>${P.render.legend(m)}`
      + `<div class="muted" data-plan-basis>${guide.map(E).join(" · ")}</div>${picker}${P.render.hourBox(m)}</div></section>`;
  }

  function renderPlan(m) {
    const M = P.model, T = m.T, esc = M.esc, labels = labelsFor(m);
    const items = m.plan || [];
    const stale = !!m.today?.stale;
    const expired = p => planStatus(m, p) !== "scheduled" && M.actionInputsExpired(m.tl, p, m.waterClock);
    const upcoming = stale ? [] : items.filter((p) => !p.past && !expired(p));
    const earlier = stale ? items : items.filter((p) => p.past || expired(p));
    const hasExpired = items.some(expired);
    const basisFor = (p) => ({scheduled: labels.scheduled, forecast: labels.forecast, proposal: labels.proposed})[planStatus(m, p)];
    const cards = (rows) => `<div class="acts">` + rows.map((p) => `<article class="act k-${esc(p.kind)}${p.past ? " past" : ""}" data-plan-kind="${planStatus(m, p)}">`
      + `<div class="ah"><b><span aria-hidden="true">${ICON[p.kind] || "•"}</span> ${esc(p.when)} · ${esc(T.td.kind[p.kind] || p.kind)}</b>`
      + `<span class="bs">${esc(stale || expired(p) ? T.td.previous_plan : p.past ? labels.prior : basisFor(p))}</span></div>`
      + (p.kind === "preheat" || p.kind === "coast" ? "" : `<div class="aw"><b>${esc(p.title)}</b></div>`)
      + (p.why && planStatus(m, p) !== "forecast" ? `<div class="aw">${esc(T.pl.why)} ${esc(p.why)}</div>` : "")
      + `<div class="hm2">` + (p.saving && !expired(p) ? `<span class="sv${p.cost !== null && p.cost < 0 ? " neg" : ""}">${esc(p.saving)}</span>` : "")
      + (p.comfort && !expired(p) ? `<span class="cf">${esc(p.comfort)}</span>` : "") + `</div>`
      + (!stale && !p.past && !expired(p) ? nativeHint(m, p.recommendation) : "")
      + (p.details.length && !expired(p) ? `<details><summary class="muted">${esc(T.pl.det)}</summary><div class="kvs">`
        + p.details.map((d) => `<div class="kv"><span>${esc(d[0])}</span><b>${esc(d[1])}</b></div>`).join("") + `</div></details>` : "")
      + `</article>`).join("") + `</div>`;
    const text = PLANTEXT[m.lang] || PLANTEXT.en;
    const uncertain = m.today && m.today.decision === "uncertain";
    const title = stale ? T.td.stale_title : uncertain ? T.td.unknown_title : text.quiet;
    const explain = stale ? T.td.stale_explain : uncertain ? T.td.unknown_explain : text.keep;
    const first = upcoming[0];
    const native = first && planStatus(m, first) === "scheduled";
    const heading = first ? `${first.when} · ${native ? text.scheduled : T.td.kind[first.kind] || first.kind}` : title;
    const sub = first ? native ? text.scheduleKept : planStatus(m, first) === "forecast" ? "" : first.why || first.title : explain;
    let h = `<section class="planner-overview plan-summary"><span class="bs">${esc(first ? basisFor(first) : T.tabs.plan)}</span>`
      + `<h3>${esc(heading)}</h3><p>${esc(sub)}</p></section>`
      + (stale || hasExpired ? "" : planTimeline(m, text, labels))
      + (upcoming.length ? `<section class="sect"><h4>${esc(T.pl.windows)}</h4>${cards(upcoming)}</section>` : "");
    if (!stale && m.jointSolar) {
      h += `<section class="sect" data-joint-solar-status><div class="sh"><h4>${esc(m.jointSolar.title)}</h4></div>`
        + `<p class="muted">${esc(m.jointSolar.reason)}</p></section>`;
    }
    const bands = stale ? [] : m.bands.filter((b) => !b.past && b.end > m.waterClock);
    if (bands.length) {
      h += `<details class="tlx plan-context"><summary>${esc(text.context)}</summary><ul>`
        + bands.map((b) => `<li><strong>${esc(b.title)}</strong>${b.kind === "mild" ? " · " + esc(text.mild) : ""}</li>`).join("")
        + `</ul></details>`;
    }
    if (earlier.length) h += `<details class="tlx" data-plan-history${m.planHistoryOpen ? " open" : ""}><summary>${esc(stale || hasExpired ? T.td.previous_plan : T.td.past_head)} (${earlier.length})</summary><div>${cards(earlier)}</div></details>`;
    return h + P.render.notes(m);
  }

  /* Only consume the tracker’s observed history and the explicit solar
     counterfactual. Estimates are never counted as realised savings. */
  function attrs(hass, id) {
    const st = id && hass?.states?.[id];
    return st && st.state !== "unavailable" ? st.attributes || {} : {};
  }

  function adviceModel(hass, ids, lang) {
    if (hass.states[ids.control]?.state === "unknown") return [];
    const rows = attrs(hass, ids.control).advice_log;
    if (!Array.isArray(rows)) return [];
    let date;
    const fmtOpts = { dateStyle: "medium", timeStyle: "short", hourCycle: "h23", timeZone: hass.config && hass.config.time_zone };
    try { date = new Intl.DateTimeFormat(lang, fmtOpts); }
    catch (e) { date = new Intl.DateTimeFormat(lang, { dateStyle: "medium", timeStyle: "short", hourCycle: "h23" }); }
    return rows.filter((r) => r && typeof r.action === "string" && r.action.trim()
      && typeof r.ts === "number" && Number.isFinite(r.ts) && Math.abs(r.ts) < 8.64e12)
      .sort((a, b) => b.ts - a.ts).slice(0, 30)
      .map((r) => ({ ...r, when: date.format(r.ts * 1000) }));
  }

  function potentialModel(hass, ids) {
    const row = attrs(hass, ids.solar).missed;
    if (!row || typeof row.day !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(row.day)
        || typeof row.could_kwh !== "number" || !Number.isFinite(row.could_kwh) || row.could_kwh <= 0) return null;
    const noon = new Date(row.day + "T12:00:00Z");
    if (!Number.isFinite(noon.getTime()) || noon.toISOString().slice(0, 10) !== row.day) return null;
    return { day: noon, kwh: row.could_kwh };
  }

  const SUMMARY = {
    en: ["Status", "All statuses", "Review proposal", "Awaiting approval", "Details", "See time in Plan", "Savings need independent comparable data."],
    pl: ["Stan", "Wszystkie stany", "Sprawdź propozycję", "Oczekuje na zgodę", "Szczegóły", "Zobacz porę w Planie", "Ustalenie oszczędności wymaga niezależnych, porównywalnych danych."],
    nl: ["Status", "Alle statussen", "Voorstel", "Toestemming nodig", "Details", "Bekijk tijdvak in Plan", "Besparing vraagt onafhankelijk vergelijkbare gegevens."],
    fr: ["État", "Tous les états", "Proposition", "En attente d’approbation", "Détails", "Voir le créneau dans le Plan", "Une économie exige des données comparables indépendantes."],
    it: ["Stato", "Tutti gli stati", "Proposta", "In attesa di approvazione", "Dettagli", "Vedi fascia nel Piano", "Il risparmio richiede dati comparabili indipendenti."],
    de: ["Status", "Alle Status", "Vorschlag", "Wartet auf Freigabe", "Details", "Zeitfenster im Plan ansehen", "Für eine Einsparung braucht es unabhängige, vergleichbare Daten."],
  };
  const STATUSES = ["open", "ask", "approved", "followed", "blocked", "expired", "dismissed", "superseded", "unknown"];
  const adviceStatus = (row) => row.status === "open" && row.ask === true ? "ask"
    : row.status !== "ask" && STATUSES.includes(row.status) ? row.status : "unknown";
  const statusLabel = (m, code) => {
    const labels = SUMMARY[m.lang] || SUMMARY.en, T = m.T.al;
    if (code === "open" || code === "ask") return labels[code === "open" ? 2 : 3];
    if (["blocked", "approved"].includes(code)) return labelsFor(m)[code];
    if (code === "followed") return labelsFor(m).reported;
    return Object.hasOwn(T.status, code) ? T.status[code] : T.status.unknown;
  };

  const ADVICE_PAGE_SIZE = 6;
  const adviceKind = (row) => row.blueprint || row.role || "other";

  function advicePage(rows, ui) {
    const kinds = [...new Set(rows.map(adviceKind))];
    const kind = kinds.includes(ui?.adviceKind) ? ui.adviceKind : "";
    const scoped = kind ? rows.filter((row) => adviceKind(row) === kind) : rows;
    const replaced = scoped.filter((row) => row.status === "superseded").length;
    const includeReplaced = !!ui?.adviceReplaced;
    const candidates = includeReplaced ? scoped : scoped.filter((row) => row.status !== "superseded");
    const statuses = STATUSES.filter((status) => candidates.some((row) => adviceStatus(row) === status));
    const status = statuses.includes(ui?.adviceStatus) ? ui.adviceStatus : "";
    const shown = status ? candidates.filter((row) => adviceStatus(row) === status) : candidates;
    const pages = Math.max(1, Math.ceil(shown.length / ADVICE_PAGE_SIZE));
    const page = Math.min(pages - 1, Math.max(0, Number.isInteger(ui?.advicePage) ? ui.advicePage : 0));
    return { kinds, kind, statuses, status, replaced, includeReplaced, pages, page,
      rows: shown.slice(page * ADVICE_PAGE_SIZE, (page + 1) * ADVICE_PAGE_SIZE) };
  }

  // Only render documented codes. The ledger may contain transport IDs or
  // diagnostic context in newer integrations; none of those are UI copy.
  const NOTICE_KEYS = {
    heading: ["history", "unknown", "window", "previous", "return", "deadline"],
    mode: ["off", "advise", "ask", "act", "plan"],
    feature: ["damped_lwt_comfort_trim", "smart_hot_water", "solar_boost", "cheap_hours_preheat",
      "room_temp_climate_start_stop", "mild_weather_turnover_guard", "learning_phase_guard", "p1p2_curve_sync", "quiet_hours"],
    status: ["new", "updated", "dismissed", "proposed", "scheduled", "rescheduled", "deferred", "cancelled",
      "not_scheduled", "pending", "approved", "declined", "expired", "superseded", "already_handled", "unauthorized",
      "blocked", "queued", "sent", "waiting_readback", "confirmed", "not_executed", "uncertain", "manual_takeover",
      "stopped", "return_due", "return_pending", "return_confirmed", "return_failed", "delivery_failed", "unavailable", "paused", "resumed", "repeated", "revised", "started", "not_started"],
    reason: ["missing_inputs", "price_unavailable", "hot_water_priority", "comfort_limit", "owner_conflict",
      "stale", "superseded", "unsupported", "timeout", "learning", "heating_schedule", "write_reserve", "protected", "solar_priority", "room_warm", "room_cold", "dhw_off"],
    command: ["not_sent", "sent", "uncertain", "confirmed"],
    delivery: ["sent", "failed", "unavailable", "pending"],
    source: ["daikin", "proposal", "approved"],
  };
  const NOTICE_WORDS = {
    en: {
      heading: ["Actions and messages", "Status unavailable", "Time window", "Previously", "Restore", "Reply before"],
      mode: ["Off", "Advice", "Ask", "Automatic", "Planning"],
      feature: ["Comfort correction", "Smart hot water", "Solar boost", "Efficient heating timing", "Room control",
        "Mild-weather guard", "Learning guard", "Heating-curve sync", "Quiet Hours"],
      status: ["New advice", "Updated", "Dismissed", "Proposed", "Scheduled", "Rescheduled", "Deferred", "Cancelled",
        "Not scheduled", "Awaiting a reply", "Approved", "Declined", "Expired", "Replaced", "Already handled", "Not authorized",
        "Blocked", "Queued", "Command sent", "Awaiting device confirmation", "Confirmed", "Not executed", "Outcome uncertain",
        "Manual takeover", "Stopped", "Restore scheduled", "Restore pending", "Restore confirmed", "Restore not confirmed", "Delivery failed", "Channel unavailable", "Paused at your request", "Continues at your request", "Same advice", "Other advice", "Started", "Not started"],
      reason: ["Required data is missing.", "Price data is unavailable.", "Hot water takes priority.", "A comfort limit applies.",
        "Another controller has priority.", "The readings are no longer current.", "The proposal has changed.",
        "This action is not supported on this installation.", "The device did not confirm in time.", "DCM first checks this advice against your measurements.", "Your heating schedule takes priority.", "Too few commands left today for the change and its return.", "A safety check withheld the action.", "Your own solar power takes priority.", "The room was warm enough.", "The room was colder than you want.", "Hot water is off on the heat pump."],
      command: ["No command was sent.", "Command sent, not yet confirmed.", "Command sent; outcome uncertain. Do not retry.",
        "The device confirmed the change."],
      delivery: ["Sent", "Failed", "Unavailable", "Pending"],
      source: ["Existing Daikin schedule", "DCM proposal", "Approved DCM action"],
    },
    pl: {
      heading: ["Działania i komunikaty", "Stan niedostępny", "Przedział czasu", "Poprzednio", "Przywróć", "Odpowiedz przed"],
      mode: ["Wyłączone", "Zalecenie", "Pytaj", "Automatycznie", "Planowanie"],
      feature: ["Korekta komfortu", "Inteligentna CWU", "Doładowanie słoneczne", "Ogrzewanie w najlepszym czasie", "Sterowanie pokojowe",
        "Ochrona przy łagodnej pogodzie", "Ochrona etapu uczenia", "Synchronizacja krzywej grzewczej", "Godziny ciszy"],
      status: ["Nowe zalecenie", "Zaktualizowano", "Odrzucone", "Zaproponowano", "Zaplanowano", "Zmieniono termin", "Odłożono", "Anulowano",
        "Niezaplanowane", "Oczekuje na odpowiedź", "Zatwierdzone", "Odrzucono", "Wygasłe", "Zastąpione", "Już obsłużono", "Brak zgody",
        "Zablokowane", "W kolejce", "Wysłano polecenie", "Oczekuje na potwierdzenie z urządzenia", "Potwierdzono", "Nie wykonano", "Wynik niepewny",
        "Przejęcie ręczne", "Zatrzymano", "Zaplanowano przywrócenie", "Oczekuje na przywrócenie", "Przywrócenie potwierdzone", "Przywrócenie niepotwierdzone", "Nie dostarczono", "Kanał niedostępny", "Wstrzymano na Twoją prośbę", "Wznowiono na Twoją prośbę", "To samo zalecenie", "Inne zalecenie", "Rozpoczęto", "Nie rozpoczęto"],
      reason: ["Brakuje wymaganych danych.", "Dane o cenach są niedostępne.", "Pierwszeństwo ma CWU.", "Obowiązuje granica komfortu.",
        "Pierwszeństwo ma inny kontroler.", "Odczyty nie są już aktualne.", "Propozycja się zmieniła.",
        "Ta instalacja nie obsługuje tego działania.", "Urządzenie nie potwierdziło na czas.", "DCM najpierw sprawdza to zalecenie na podstawie Twoich pomiarów.", "Pierwszeństwo ma Twój harmonogram ogrzewania.", "Na dziś zostało za mało poleceń na zmianę i jej cofnięcie.", "Działanie wstrzymała kontrola bezpieczeństwa.", "Pierwszeństwo ma Twoja energia słoneczna.", "W pomieszczeniu było wystarczająco ciepło.", "W pomieszczeniu było chłodniej, niż chcesz.", "CWU jest wyłączona w pompie ciepła."],
      command: ["Nie wysłano polecenia.", "Polecenie wysłane, jeszcze niepotwierdzone.", "Polecenie wysłane; wynik niepewny. Nie ponawiaj.",
        "Urządzenie potwierdziło zmianę."],
      delivery: ["Wysłano", "Niepowodzenie", "Niedostępna", "Oczekuje"],
      source: ["Istniejący harmonogram Daikin", "Propozycja DCM", "Zatwierdzone działanie DCM"],
    },
    nl: {
      heading: ["Acties en meldingen", "Status niet beschikbaar", "Tijdvak", "Eerder", "Terugzetten", "Antwoord vóór"],
      mode: ["Uit", "Advies", "Vragen", "Automatisch", "Planning"],
      feature: ["Comfortcorrectie", "Slim warm water", "Zonneboost", "Slim verwarmen op het juiste uur", "Kamerregeling",
        "Bewaking bij zacht weer", "Bewaking leerfase", "Stooklijn synchroniseren", "Stille uren"],
      status: ["Nieuw advies", "Bijgewerkt", "Genegeerd", "Voorgesteld", "Ingepland", "Verplaatst", "Uitgesteld", "Geannuleerd",
        "Niet ingepland", "Wacht op antwoord", "Goedgekeurd", "Geweigerd", "Verlopen", "Vervangen", "Al afgehandeld", "Geen toestemming",
        "Geblokkeerd", "In de wachtrij", "Opdracht verstuurd", "Wacht op bevestiging van het toestel", "Bevestigd", "Niet uitgevoerd",
        "Uitkomst onzeker", "Handmatig overgenomen", "Gestopt", "Terugzetten ingepland", "Wacht op terugzetten", "Terugzetten bevestigd",
        "Terugzetten niet bevestigd", "Bezorgen mislukt", "Kanaal niet beschikbaar", "Gepauzeerd op jouw verzoek", "Gaat verder op jouw verzoek", "Zelfde advies", "Ander advies", "Gestart", "Niet gestart"],
      reason: ["Er ontbreken gegevens.", "Prijsgegevens zijn niet beschikbaar.", "Warm water heeft voorrang.", "De comfortgrens is bereikt.",
        "Een andere regeling heeft voorrang.", "De metingen zijn niet meer actueel.", "Het voorstel is gewijzigd.",
        "Deze actie wordt op deze installatie niet ondersteund.", "Het toestel bevestigde niet op tijd.", "DCM toetst dit advies eerst aan je metingen.", "Je verwarmingsschema heeft voorrang.", "Vandaag zijn er te weinig opdrachten over voor de wijziging en het terugzetten.", "Een veiligheidscontrole hield de actie tegen.", "Je eigen zonnestroom heeft voorrang.", "De kamer was warm genoeg.", "De kamer was kouder dan je wilt.", "Warm water staat uit op de warmtepomp."],
      command: ["Er is geen opdracht verstuurd.", "Opdracht verstuurd, nog niet bevestigd.", "Opdracht verstuurd; uitkomst onzeker. Niet opnieuw versturen.",
        "Het toestel heeft de wijziging bevestigd."],
      delivery: ["Verzonden", "Mislukt", "Niet beschikbaar", "In afwachting"],
      source: ["Bestaand Daikin-schema", "DCM-voorstel", "Goedgekeurde DCM-actie"],
    },
    fr: {
      heading: ["Actions et notifications", "État indisponible", "Créneau", "Avant", "Rétablissement", "Répondre avant"],
      mode: ["Arrêt", "Conseil", "Demander", "Automatique", "Planification"],
      feature: ["Ajustement confort", "Eau chaude intelligente", "Boost solaire", "Chauffer au bon moment", "Régulation ambiante",
        "Protection par temps doux", "Protection de l’apprentissage", "Synchronisation de la courbe de chauffe", "Heures silencieuses"],
      status: ["Nouveau conseil", "Mis à jour", "Ignoré", "Proposé", "Programmé", "Déplacé", "Reporté", "Annulé", "Non programmé",
        "En attente de réponse", "Approuvé", "Refusé", "Expiré", "Remplacé", "Déjà traité", "Non autorisé", "Bloqué", "En file d’attente",
        "Commande envoyée", "En attente de confirmation de l’appareil", "Confirmé", "Non exécuté", "Résultat incertain", "Reprise manuelle",
        "Arrêté", "Rétablissement programmé", "Rétablissement en attente", "Rétablissement confirmé", "Rétablissement non confirmé", "Envoi échoué", "Canal indisponible", "En pause à votre demande", "Reprise à votre demande", "Même conseil", "Autre conseil", "Démarré", "Non démarré"],
      reason: ["Des données sont manquantes.", "Les tarifs sont indisponibles.", "L’eau chaude est prioritaire.", "Une limite de confort s’applique.",
        "Un autre contrôle est prioritaire.", "Les mesures ne sont plus à jour.", "La proposition a changé.", "Cette installation ne prend pas en charge cette action.",
        "L’appareil n’a pas confirmé à temps.", "DCM vérifie d’abord ce conseil avec vos mesures.", "Votre programme de chauffage est prioritaire.", "Trop peu de commandes restantes aujourd’hui pour la modification et le retour.", "Un contrôle de sécurité a retenu l’action.", "Votre propre énergie solaire est prioritaire.", "La pièce était assez chaude.", "La pièce était plus froide que souhaité.", "L’eau chaude est arrêtée sur la pompe à chaleur."],
      command: ["Aucune commande envoyée.", "Commande envoyée, pas encore confirmée.", "Commande envoyée ; résultat incertain. Ne pas renvoyer.",
        "L’appareil a confirmé la modification."],
      delivery: ["Envoyé", "Échec", "Indisponible", "En attente"],
      source: ["Programme Daikin existant", "Proposition DCM", "Action DCM approuvée"],
    },
    it: {
      heading: ["Azioni e notifiche", "Stato non disponibile", "Fascia oraria", "Prima", "Ripristino", "Rispondi entro"],
      mode: ["Disattivato", "Consiglio", "Chiedi", "Automatico", "Pianificazione"],
      feature: ["Correzione comfort", "Acqua calda intelligente", "Boost solare", "Riscaldare al momento giusto", "Controllo ambiente",
        "Protezione con clima mite", "Protezione fase di apprendimento", "Sincronizzazione curva climatica", "Ore silenziose"],
      status: ["Nuovo consiglio", "Aggiornato", "Ignorato", "Proposto", "Programmato", "Spostato", "Rinviato", "Annullato", "Non programmato",
        "In attesa di risposta", "Approvato", "Rifiutato", "Scaduto", "Sostituito", "Già gestito", "Non autorizzato", "Bloccato", "In coda",
        "Comando inviato", "In attesa di conferma dal dispositivo", "Confermato", "Non eseguito", "Esito incerto", "Controllo manuale",
        "Fermato", "Ripristino programmato", "Ripristino in attesa", "Ripristino confermato", "Ripristino non confermato", "Invio non riuscito", "Canale non disponibile", "In pausa su tua richiesta", "Riprende su tua richiesta", "Stesso consiglio", "Altro consiglio", "Avviato", "Non avviato"],
      reason: ["Mancano dei dati.", "Le tariffe non sono disponibili.", "L’acqua calda ha la priorità.", "Si applica un limite di comfort.",
        "Un altro controllo ha la priorità.", "Le misurazioni non sono più aggiornate.", "La proposta è cambiata.",
        "Questa installazione non supporta l’azione.", "Il dispositivo non ha confermato in tempo.", "DCM verifica prima questo consiglio con le tue misure.", "Il tuo programma di riscaldamento ha la priorità.", "Oggi restano troppo pochi comandi per la modifica e il ripristino.", "Un controllo di sicurezza ha trattenuto l’azione.", "La tua energia solare ha la priorità.", "La stanza era abbastanza calda.", "La stanza era più fredda del desiderato.", "L’acqua calda è spenta sulla pompa di calore."],
      command: ["Nessun comando inviato.", "Comando inviato, non ancora confermato.", "Comando inviato; esito incerto. Non riprovare.",
        "Il dispositivo ha confermato la modifica."],
      delivery: ["Inviato", "Non riuscito", "Non disponibile", "In attesa"],
      source: ["Programma Daikin esistente", "Proposta DCM", "Azione DCM approvata"],
    },
    de: {
      heading: ["Aktionen und Benachrichtigungen", "Status nicht verfügbar", "Zeitfenster", "Zuvor", "Wiederherstellung", "Antwort bis"],
      mode: ["Aus", "Beraten", "Fragen", "Automatisch", "Planung"],
      feature: ["Komfortkorrektur", "Intelligentes Warmwasser", "Solar-Boost", "Zum richtigen Zeitpunkt heizen", "Raumregelung",
        "Schutz bei mildem Wetter", "Schutz der Lernphase", "Abgleich der Heizkurve", "Ruhezeiten"],
      status: ["Neue Empfehlung", "Aktualisiert", "Ignoriert", "Vorgeschlagen", "Eingeplant", "Verschoben", "Zurückgestellt", "Abgebrochen", "Nicht eingeplant",
        "Wartet auf Antwort", "Freigegeben", "Abgelehnt", "Abgelaufen", "Ersetzt", "Bereits erledigt", "Nicht berechtigt", "Blockiert", "In Warteschlange",
        "Befehl gesendet", "Wartet auf Gerätebestätigung", "Bestätigt", "Nicht ausgeführt", "Ausgang unklar", "Manuell übernommen",
        "Gestoppt", "Wiederherstellung geplant", "Wiederherstellung ausstehend", "Wiederherstellung bestätigt",
        "Wiederherstellung nicht bestätigt", "Zustellung fehlgeschlagen", "Kanal nicht verfügbar", "Auf deinen Wunsch pausiert", "Läuft auf deinen Wunsch weiter", "Gleiche Empfehlung", "Andere Empfehlung", "Gestartet", "Nicht gestartet"],
      reason: ["Erforderliche Daten fehlen.", "Preisdaten sind nicht verfügbar.", "Warmwasser hat Vorrang.", "Eine Komfortgrenze ist erreicht.",
        "Eine andere Steuerung hat Vorrang.", "Die Messwerte sind nicht mehr aktuell.", "Der Vorschlag hat sich geändert.",
        "Diese Anlage unterstützt die Aktion nicht.", "Das Gerät hat nicht rechtzeitig bestätigt.", "DCM prüft diese Empfehlung zuerst an deinen Messwerten.", "Dein Heizprogramm hat Vorrang.", "Heute sind zu wenige Befehle für Änderung und Rückstellung übrig.", "Eine Sicherheitsprüfung hat die Aktion zurückgehalten.", "Dein eigener Solarstrom hat Vorrang.", "Der Raum war warm genug.", "Der Raum war kälter als gewünscht.", "Warmwasser ist an der Wärmepumpe ausgeschaltet."],
      command: ["Kein Befehl gesendet.", "Befehl gesendet, noch nicht bestätigt.", "Befehl gesendet; Ausgang unklar. Nicht erneut senden.",
        "Das Gerät hat die Änderung bestätigt."],
      delivery: ["Gesendet", "Fehlgeschlagen", "Nicht verfügbar", "Ausstehend"],
      source: ["Bestehender Daikin-Zeitplan", "DCM-Vorschlag", "Freigegebene DCM-Aktion"],
    },
  };
  const NOTICE_ALIASES = new Map([
    ["changed", "updated"], ["ignored", "dismissed"], ["planned", "scheduled"], ["moved", "rescheduled"],
    ["not_planned", "not_scheduled"], ["awaiting_confirmation", "waiting_readback"],
    ["channel_unavailable", "unavailable"], ["readiness_required", "learning"], ["incomplete_evidence", "learning"],
    ["unverified_prediction", "learning"], ["schedule", "heating_schedule"], ["curve_budget", "write_reserve"], ["return_reserve", "write_reserve"],
    ["competing_owner", "owner_conflict"], ["conflicting_owner", "owner_conflict"], ["existing_owner", "owner_conflict"], ["legacy_busy", "owner_conflict"],
    ["telemetry_stale", "stale"], ["plan_changed", "superseded"], ["profile_changed", "superseded"], ["forecast_conflict", "superseded"],
    ["unsupported_operation", "unsupported"], ["readback_timeout", "timeout"], ["handoff_unconfirmed", "timeout"],
  ]);
  const ACTION_KEYS = ["heating_off", "heating_on", "schedule_moved", "schedule_restored", "curve_restored", "setting_changed", "setting_restored", "switched_on", "switched_off", "reserve_on", "reserve_off"];
  const ACTION_WORDS = {
    en: ["Space heating switched off", "Space heating switched back on", "Hot-water schedule moved", "Your own hot-water schedule restored", "The unit's own hot-water curve restored", "Setting changed", "Original setting restored", "Switched on", "Switched off", "P1/P2 took over: the first connection did not answer for 10 minutes", "Back on the first connection: it answers again", "Through", "Confirmed by", "after {s} s", "Show all ({n})"],
    pl: ["Wyłączono ogrzewanie pomieszczeń", "Ponownie włączono ogrzewanie pomieszczeń", "Przesunięto harmonogram CWU", "Przywrócono Twój harmonogram CWU", "Przywrócono krzywą CWU urządzenia", "Zmieniono ustawienie", "Przywrócono pierwotne ustawienie", "Włączono", "Wyłączono", "P1/P2 przejęło sterowanie: pierwsze połączenie nie odpowiadało przez 10 minut", "Powrót do pierwszego połączenia: znów odpowiada", "Przez", "Potwierdzone przez", "po {s} s", "Pokaż wszystkie ({n})"],
    nl: ["Verwarming uitgeschakeld", "Verwarming weer ingeschakeld", "Warmwaterschema verplaatst", "Je eigen warmwaterschema teruggezet", "De eigen warmwatercurve van het toestel teruggezet", "Instelling gewijzigd", "Oorspronkelijke instelling teruggezet", "Ingeschakeld", "Uitgeschakeld", "P1/P2 nam het over: de eerste verbinding antwoordde 10 minuten niet", "Terug op de eerste verbinding: die antwoordt weer", "Via", "Bevestigd door", "na {s} s", "Toon alles ({n})"],
    fr: ["Chauffage arrêté", "Chauffage remis en marche", "Programme d’eau chaude déplacé", "Votre programme d’eau chaude rétabli", "Courbe d’eau chaude de l’appareil rétablie", "Réglage modifié", "Réglage d’origine rétabli", "Mis en marche", "Arrêté", "P1/P2 a pris le relais : la première connexion n’a pas répondu pendant 10 minutes", "Retour à la première connexion : elle répond de nouveau", "Via", "Confirmé par", "après {s} s", "Tout afficher ({n})"],
    it: ["Riscaldamento spento", "Riscaldamento riacceso", "Programma acqua calda spostato", "Il tuo programma acqua calda ripristinato", "Curva acqua calda dell’unità ripristinata", "Impostazione modificata", "Impostazione originale ripristinata", "Acceso", "Spento", "P1/P2 è subentrato: la prima connessione non ha risposto per 10 minuti", "Ritorno alla prima connessione: risponde di nuovo", "Tramite", "Confermato da", "dopo {s} s", "Mostra tutto ({n})"],
    de: ["Heizung ausgeschaltet", "Heizung wieder eingeschaltet", "Warmwasser-Zeitplan verschoben", "Eigener Warmwasser-Zeitplan wiederhergestellt", "Eigene Warmwasserkurve des Geräts wiederhergestellt", "Einstellung geändert", "Ursprüngliche Einstellung wiederhergestellt", "Eingeschaltet", "Ausgeschaltet", "P1/P2 hat übernommen: Die erste Verbindung hat 10 Minuten nicht geantwortet", "Zurück auf der ersten Verbindung: Sie antwortet wieder", "Über", "Bestätigt von", "nach {s} s", "Alle anzeigen ({n})"],
  };
  const CONTROLLERS = { onecta: "Onecta", p1p2: "P1/P2", espaltherma: "ESPAltherma", espaltherma_v2: "ESPAltherma" };
  // The same facts and words as engine/native_action_facts.py; a test compares them.
  const FACTS = {"room_c": ["°C", 1], "room_target_c": ["°C", 1], "comfort_low_c": ["°C", 1], "comfort_high_c": ["°C", 1], "outdoor_c": ["°C", 1], "flow_target_c": ["°C", 1], "flow_new_c": ["°C", 1], "off_min": ["min", 0], "ran_min": ["min", 0], "held_min": ["min", 0], "tank_c": ["°C", 1], "tank_target_c": ["°C", 0], "usual": ["", 0], "moved": ["", 0], "before_k": ["K", 1], "after_k": ["K", 1], "before_c": ["°C", 1], "after_c": ["°C", 1], "cop": ["", 1], "use_kwh": ["kWh", 1], "solar_kwh": ["kWh", 1], "saving_kwh": ["kWh", 1], "spare_kwh": ["kWh", 1], "battery_pct": ["%", 0], "window": ["", 0]};
  const FACT_WORDS = {
    en: "Room|Wanted room temperature|Comfortable from|Comfortable up to|Outdoors|Flow temperature target|Proposed flow temperature|Heating was off for|Heating had run for|Change lasted|Hot water in the tank|Hot-water target|Your own time|New time|Offset before|Offset now|Value before|Value now|Expected COP|Expected electricity use|Of which own solar power|Electricity saved|Spare solar power expected|Home battery|Planned for".split("|"),
    pl: "Pokój|Zadana temperatura pokojowa|Komfort od|Komfort do|Na zewnątrz|Zadana temperatura zasilania|Proponowana temperatura zasilania|Ogrzewanie było wyłączone przez|Ogrzewanie działało przez|Czas trwania zmiany|Ciepła woda w zasobniku|Zadana temperatura CWU|Twoja pora|Nowa pora|Poprzednie przesunięcie|Obecne przesunięcie|Poprzednia wartość|Obecna wartość|Oczekiwany COP|Oczekiwane zużycie prądu|W tym własna energia słoneczna|Zaoszczędzony prąd|Oczekiwana nadwyżka słoneczna|Bateria domowa|Zaplanowano na".split("|"),
    nl: "Kamer|Gewenste kamertemperatuur|Comfortabel vanaf|Comfortabel tot|Buiten|Doel aanvoertemperatuur|Voorgestelde aanvoertemperatuur|Verwarming stond uit|Verwarming draaide al|Wijziging duurde|Water in de boiler|Doel warm water|Je eigen tijd|Nieuwe tijd|Correctie ervoor|Correctie nu|Waarde ervoor|Waarde nu|Verwachte COP|Verwacht stroomverbruik|Waarvan eigen zonnestroom|Bespaarde stroom|Verwacht zonne-overschot|Thuisbatterij|Gepland voor".split("|"),
    fr: "Pièce|Température ambiante souhaitée|Confort à partir de|Confort jusqu’à|Extérieur|Consigne de départ|Température de départ proposée|Chauffage arrêté pendant|Chauffage en marche depuis|Durée du changement|Eau dans le ballon|Consigne d’eau chaude|Votre horaire|Nouvel horaire|Correction avant|Correction actuelle|Valeur avant|Valeur actuelle|COP attendu|Consommation électrique attendue|Dont solaire propre|Électricité économisée|Surplus solaire attendu|Batterie domestique|Prévu pour".split("|"),
    it: "Stanza|Temperatura ambiente desiderata|Comfort da|Comfort fino a|Esterno|Obiettivo di mandata|Temperatura di mandata proposta|Riscaldamento spento per|Riscaldamento attivo da|Durata della modifica|Acqua nel serbatoio|Obiettivo acqua calda|Il tuo orario|Nuovo orario|Correzione prima|Correzione ora|Valore prima|Valore ora|COP previsto|Consumo elettrico previsto|Di cui solare proprio|Elettricità risparmiata|Surplus solare previsto|Batteria domestica|Previsto per".split("|"),
    de: "Raum|Gewünschte Raumtemperatur|Komfort ab|Komfort bis|Außen|Vorlauf-Sollwert|Vorgeschlagene Vorlauftemperatur|Heizung war aus|Heizung lief seit|Dauer der Änderung|Wasser im Speicher|Warmwasser-Sollwert|Deine eigene Zeit|Neue Zeit|Korrektur vorher|Korrektur jetzt|Wert vorher|Wert jetzt|Erwartete COP|Erwarteter Stromverbrauch|Davon eigener Solarstrom|Gesparter Strom|Erwarteter Solarüberschuss|Hausbatterie|Geplant für".split("|"),
  };
  function factRows(row, m) {
    const words = FACT_WORDS[m.lang] || FACT_WORDS.en, esc = P.model.esc;
    const items = Object.entries(FACTS).map(([key, [unit, digits]], index) => {
      const value = row.facts?.[key], number = Number.isFinite(value);
      if (unit || digits ? !number : typeof value !== "string") return "";      // times have no unit and no decimals
      const whole = Math.round(value);
      const text = !number ? value : unit === "min" ? (whole >= 60 ? Math.floor(whole / 60) + " h " + String(whole % 60).padStart(2, "0") : whole) + " min"
        : (unit === "K" && value >= 0 ? "+" : "") + P.model.fmt(value, digits, m.lang) + (unit ? " " + unit : "");
      return `<div><dt>${esc(words[index])}</dt><dd>${esc(text)}</dd></div>`;
    }).join("");
    return items ? `<dl class="notice-facts">${items}</dl>` : "";
  }

  const NOTICE_CHANNELS = { mobile: "Home Assistant App", telegram: "Telegram", notify: "Telegram / App", home_assistant: "Home Assistant" };
  const noticeTime = (ts) => Number.isFinite(ts) && ts > 0 && ts < 8.64e12;

  function notificationRows(hass, ids, state) {
    const control = hass.entities?.[ids.control], plan = hass.entities?.[ids.plan];
    if (!control?.device_id || control.device_id !== plan?.device_id
      || control.platform !== "daikin_cycle_ml" || plan.platform !== "daikin_cycle_ml") return [];
    const device = hass.devices?.[plan.device_id];
    const fallback = device?.config_entry_id || (device?.config_entries?.length === 1 ? device.config_entries[0] : null);
    const entry = plan.config_entry_id || fallback;
    if (!entry || (control.config_entry_id || fallback) !== entry) return [];
    const data = state?.attributes?.notification_log;
    return Array.isArray(data)
      ? data.slice(0, 40).filter(row => row && noticeTime(row.ts)).sort((a, b) => b.ts - a.ts)
      : [];
  }

  /* One item per message or action; the title says what happened, the rest is folded (#1828). */
  function noticeItems(m) {
    const copy = NOTICE_WORDS[m.lang] || NOTICE_WORDS.en, esc = P.model.esc;
    const words = ACTION_WORDS[m.lang] || ACTION_WORDS.en;
    const label = (family, key) => copy[family][NOTICE_KEYS[family].indexOf(NOTICE_ALIASES.get(key) || key)] || "";
    const opts = {dateStyle: "medium", timeStyle: "short", hourCycle: "h23", timeZone: m.hass.config?.time_zone};
    let date;
    try { date = new Intl.DateTimeFormat(m.lang, opts); }
    catch (e) { date = new Intl.DateTimeFormat(m.lang, {...opts, timeZone: undefined}); }
    const when = ts => date.format(ts * 1000);
    const brief = ts => new Intl.DateTimeFormat(m.lang, { day: "numeric", month: "short", timeZone: date.resolvedOptions().timeZone }).format(ts * 1000) + " " + m.hhmm(ts);
    const timeTag = ts => `<time datetime="${new Date(ts * 1000).toISOString()}">${esc(when(ts))}</time>`;
    const L = P.words(m.lang), short = (n) => P.model.fmt(n, 1, m.lang) + "°";
    const reason = (row) => (row.action === "schedule_moved" && noticeTime(row.prior_start) && noticeTime(row.start) ? P.model.fill(L.moved, { a: m.hhmm(row.prior_start), b: m.hhmm(row.start) })
      : ["heating_off", "heating_on"].includes(row.action) && Number.isFinite(row.facts?.room_c) ? L.room + " " + short(row.facts.room_c) : "");
    return (m.notifications || []).map(row => {
      const status = label("status", row.status) || copy.heading[1];
      const from = label("source", row.source);
      const title = [label("mode", row.mode), label("feature", row.feature), row.stage === "return" ? copy.heading[4] : ""]
        .filter(Boolean).join(" · ") || status;
      const window = noticeTime(row.start) ? `<p>${esc(copy.heading[2])}: ${timeTag(row.start)}`
        + (noticeTime(row.end) && row.end > row.start ? ` – ${timeTag(row.end)}` : "") + "</p>" : "";
      const prior = noticeTime(row.prior_start) ? `<p>${esc(copy.heading[3])}: ${timeTag(row.prior_start)}</p>` : "";
      const deadline = row.status === "pending" && noticeTime(row.deadline)
        ? `<p>${esc(copy.heading[5])}: ${timeTag(row.deadline)}</p>` : "";
      const advise = row.mode === "advise", said = P.advice.sentence(m.lang, row), earlier = P.advice.before(m.lang, row, when);
      const proposal = said ? (advise ? "" : `<p class="notice-proposal"><b>${esc(P.advice.word(m.lang, "proposal"))}:</b> ${esc(said)}</p>`)
        + (earlier ? `<p>${esc(earlier)}</p>` : "") : "";   // advice is already the title of its line
      const why = said ? "" : label("reason", row.reason);
      const outcome = advise ? P.advice.word(m.lang, "unchanged") : label("command", row.command);
      const did = words[ACTION_KEYS.indexOf(row.action)] || "", by = CONTROLLERS[row.by], via = CONTROLLERS[row.via];
      const route = did ? [via ? `${words[11]} ${via}` : "", by && row.command === "confirmed" ? `${words[12]} ${by}`
        + (Number.isFinite(row.seconds) ? " " + P.model.fill(words[13], { s: Math.round(row.seconds) }) : "") : ""].filter(Boolean).join(" · ") : "";
      const channels = Object.entries(NOTICE_CHANNELS).map(([name, text]) => {
        const state = label("delivery", row.channels?.[name]);
        return state ? `<li>${esc(text)}: ${esc(state)}</li>` : "";
      }).filter(Boolean).join("");
      const done = row.command === "confirmed" ? did : "";   // a planned or refused change is not told as done
      return { ts: row.ts, key: "notice-" + [row.ts, label("feature", row.feature) && row.feature, label("status", row.status) && row.status].join("-"), type: advise || row.mode === "plan" ? "advice" : "action", plan: row.mode === "plan", same: Boolean(advise && said), feature: row.feature, action: done ? row.action : null, confirmed: row.status === "confirmed",
          title: done || (advise && said ? said : title), at: row.mode === "plan" ? brief(row.ts) : null,
          sub: row.mode === "plan" && noticeTime(row.start) ? copy.heading[2] + ": " + (when(row.ts).slice(0, -5) === when(row.start).slice(0, -5) ? m.hhmm(row.start) : brief(row.start)) : done && reason(row) || (done || (advise && said) ? label("feature", row.feature) : ""), status,
          tone: advise ? "b" : ["confirmed", "return_confirmed", "approved", "resumed", "started"].includes(row.status) ? "g" : "n",
          body: `<article class="summary-log-row notice-row"><p><b>${esc(title)}</b></p><p>${timeTag(row.ts)}${from ? " · " + esc(from) : ""}</p>`
            + (did ? `<p>${done ? "" : `<b>${esc(did)}</b>`}${route ? (done ? "" : "<br>") + esc(route) : ""}</p>` : "") + proposal + factRows(row, m) + prior + window + deadline + (why ? `<p>${esc(why)}</p>` : "") + (outcome && !(did && row.command === "confirmed") ? `<p><b>${esc(outcome)}</b></p>` : "")
            + (channels ? `<ul class="notice-channels">${channels}</ul>` : "") + "</article>" };
    });
  }

  function adviceItems(m) {
    const M = P.model, T = m.T.al, esc = M.esc, labels = labelsFor(m), uiText = SUMMARY[m.lang] || SUMMARY.en;
    const amount = (e) => {
      if (!e) return "";
      const kwh = M.num(e.kwh), cost = M.currencyMatches(e, m.hass) ? M.num(e.cost) : null;
      return [kwh === null ? "" : M.fmt(kwh, 1, m.lang) + " kWh", cost === null ? "" : m.cash(cost)].filter(Boolean).join(" · ");
    };
    const v = m.adviceView;
    const nameFor = (kind) => {
      const known = Object.keys(BLUEPRINTS).find((key) => BLUEPRINTS[key] === kind);
      if (known) return (BPTEXT[m.lang] || BPTEXT.en)[known];
      return Object.hasOwn(m.T.s2.blueprints, kind) ? m.T.s2.blueprints[kind] : T.other;
    };
    const filters = `<div class="advice-controls"><label>${esc(T.blueprint)} <select data-advice-kind>`
      + `<option value="">${esc(T.allKinds)}</option>`
      + v.kinds.map((kind) => `<option value="${esc(kind)}"${kind === v.kind ? " selected" : ""}>${esc(nameFor(kind))}</option>`).join("")
      + `</select></label><label>${esc(uiText[0])} <select data-advice-status>`
      + `<option value="">${esc(uiText[1])}</option>`
      + v.statuses.map((status) => `<option value="${status}"${status === v.status ? " selected" : ""}>${esc(statusLabel(m, status))}</option>`).join("")
      + `</select></label>`
      + (v.replaced ? `<button type="button" class="btn" data-advice-toggle aria-pressed="${v.includeReplaced}">`
        + `${esc(M.fill(v.includeReplaced ? T.hideReplaced : T.showReplaced, { n: v.replaced }))}</button>` : "")
      + `</div>`;
    const pages = v.pages > 1 ? `<div class="advice-controls advice-pages">`
      + `<button type="button" class="btn" data-advice-page="${v.page - 1}"${v.page === 0 ? " disabled" : ""}>${esc(T.previous)}</button>`
      + `<span aria-live="polite">${esc(M.fill(T.page, { n: v.page + 1, total: v.pages }))}</span>`
      + `<button type="button" class="btn" data-advice-page="${v.page + 1}"${v.page === v.pages - 1 ? " disabled" : ""}>${esc(T.next)}</button></div>` : "";
    const items = v.rows.map((r) => {
      const fn = typeof r.automation === "string" && Object.hasOwn(m.hass.states, r.automation)
        ? m.hass.states[r.automation]?.attributes?.friendly_name : null;
      const kind = adviceKind(r), feature = nameFor(kind);
      const name = typeof fn === "string" && fn.trim() && fn !== r.automation ? fn : feature === T.other ? labels.missingActor : feature;
      const actor = feature !== T.other && feature !== name ? name + " · " + feature : name;
      const expected = amount(r.expected), lost = amount(r.lost);
      const code = adviceStatus(r), status = statusLabel(m, code);
      const verification = code === "followed" || code === "approved";
      const right = r.outcome && r.outcome.right;
      const result = right === true ? T.yes : right === false ? T.no : r.outcome ? T.unscored : T.pending;
      const outcome = r.outcome || {};
      const observed = (key, label, unit) => typeof outcome[key] === "number" && Number.isFinite(outcome[key])
        ? M.fill(label, { v: M.fmt(outcome[key], 1, m.lang) + " " + unit }) : "";
      const readings = [observed("err_after_k", T.roomError, "K"), observed("gain_k", T.outdoorGain, "K"),
        observed("export_kwh", T.solarExport, "kWh")].filter(Boolean);
      if (M.currencyMatches(outcome, m.hass) && Number.isFinite(outcome.price_window)) {
        readings.push(M.fill(T.windowPrice, { v: m.cash(outcome.price_window) + "/kWh" }));
      }
      const parts = [result, expected ? M.fill(T.expected, { v: expected }) : "",
        lost ? M.fill(T.lost, { v: lost }) : ""].filter(Boolean);
      const key = String(r.id || (r.ts + ":" + code + ":" + r.action));
      const start = Number.isFinite(r.slot_ts) ? r.slot_ts : r.ts;
      const hour = m.today?.stale ? null : m.hours.find((h) => start >= h.ts && start < h.ts + 3600);
      return { ts: r.ts, key, type: "advice", feature: kind, title: r.action, sub: name, status, tone: "b",
          body: `<article class="summary-log-row"><small data-log-actor>${esc(actor)} · ${esc(r.when)}</small>`
            + (r.why ? `<div class="summary-log-reason">${esc(r.why)}</div>` : "")
            + `<div class="aw" aria-label="${esc(labels.outcome)}"${verification ? " data-log-verification" : ""}>${parts.map(esc).join(" · ")}</div>`
            + (readings.length ? `<div class="muted">${readings.map(esc).join(" · ")}</div>` : "")
            + (hour ? `<button class="btn" type="button" data-log-hour="${hour.i}">${esc(uiText[5])}</button>` : "") + "</article>" };
    });
    return { items, filters, pages, none: v.rows.length ? "" : `<div class="note">${esc(T.noneShown)}</div>`, caption: `<p class="summary-caption">${esc(T.help)} ${esc(labels.cannotConfirm)}</p>` };
  }

  function renderPotential(m) {
    if (!m.potential) return "";
    const M = P.model, T = m.T.al, esc = M.esc;
    const day = m.potential.day.toLocaleDateString(m.lang, { day: "numeric", month: "short", timeZone: "UTC" });
    const text = M.fill(T.solar, { day, kwh: M.fmt(m.potential.kwh, 1, m.lang) });
    return `<section class="sect"><h4>${esc(T.potential)}</h4><div class="note">${esc(text)}</div></section>`;
  }

  /* ---------- Savings ---------- */

  /* The kWh against the owner's own earlier days, always shown (#1885): all functions together, or the whole
     period when no function is listed. */
  function energySaving(m, sp) {
    const M = P.model, L = P.words(m.lang), a = attrs(m.hass, m.ids?.savings), row = a?.periods?.[sp === "year" ? "since_freeze" : sp];
    // "Since the start" is this year's figure only when the comparison started this year.
    const per = sp === "year" && String(a?.baseline?.freeze_day).slice(0, 4) !== String(a?.periods?.month?.key).slice(0, 4) ? null : row, days = M.num(per?.days);
    const fk = sp !== "year" ? sp : per ? "total" : null;   // the same days for the functions and the whole heat pump
    const listed = (fk ? m.savings.map((r) => r[fk]) : []).filter((r) => r.kwh !== null), sum = (key) => listed.reduce((t, r) => t + r[key], 0);
    const scoped = per && Object.hasOwn(per, "functions"), fn = scoped ? per.functions : null;
    // The headline adds up the functions listed below it. Only fully compared days can split the whole heat pump.
    const part = scoped ? M.num(fn?.kwh) : listed.length ? sum("kwh") : null, comparable = part !== null;
    const kwh = listed.length ? sum("kwh") : days ? M.num(per.saved_kwh) : null;
    if (kwh === null) return null;
    const paidPrice = M.num(M.measuredTariff(m.hass, m.ids)?.periods?.[sp]?.price_paid), same = scoped && M.currencyMatches(fn, m.hass);
    const cost = !listed.length ? (paidPrice === null ? null : kwh * paidPrice) : listed.every((r) => r.cost !== null) ? sum("cost") : null;
    const price = scoped ? (same ? M.num(fn?.price_paid) : null) : paidPrice;
    const partCost = !scoped ? cost : !comparable || !same ? null : Object.hasOwn(fn, "cost_delta") ? M.num(fn.cost_delta) : price === null ? null : part * price;
    const one = (v, f = 10) => Math.round(v * f) / f, all = comparable && days ? M.num(per.saved_kwh) : null;
    const line = (name, k, c) => [name, [c === null ? "" : m.cash(c), M.fmt(k, 1, m.lang) + " kWh"].filter(Boolean).join(" · ")];
    const mine = one(part), whole = one(all), paid = partCost === null || price === null ? null : [one(partCost, 100), one(whole * price, 100)];
    const split = all === null ? [] : [line(L.split_dcm, mine, paid && paid[0]), line(L.split_rest, one(whole - mine), paid && one(paid[1] - paid[0], 100)), line(L.split_all, whole, paid && paid[1])];
    const last = a?.days?.at(-1)?.day, until = last && new Date(last + "T12:00:00Z").toLocaleDateString(m.lang, { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" });
    return { fk, split, title: M.fill(kwh >= 0 ? L.saves_kwh : L.saves_kwh_more, { v: M.fmt(Math.abs(kwh), 1, m.lang) + " kWh" }) + (cost === null ? "" : " · " + m.cash(Math.abs(cost))),
      sub: [listed.length ? L.saves_listed : M.fill(L.saves_kwh_how, { n: days }), coolerHouse(m, listed.reduce((t, r) => t + (r.less || 0), 0)), until ? M.fill(L.saves_until, { d: until }) : "",
        split.length && mine !== one(kwh) ? M.fill(L.saves_part, { v: M.fmt(mine, 1, m.lang) + " kWh" }) : "", per?.shown === true ? "" : L.saves_unsure].filter(Boolean).join(" "), good: kwh >= 0 };
  }

  /* The part of a saving that comes from a cooler house: an estimate, and less comfort instead of a better run (#1918). */
  function coolerHouse(m, kwh) {
    const L = P.words(m.lang), v = P.model.fmt(Math.abs(kwh || 0), 1, m.lang) + " kWh";
    return Math.abs(kwh || 0) < 0.1 ? "" : P.model.fill(kwh > 0 ? L.saves_cooler : L.saves_warmer, { v });
  }

  /* What a function that is off, or only advises, could have done in the last 30 days (#1921). Estimates: never added to
     the savings, and without a total, because two functions can use the same heat or the same solar power. */
  function missedRows(m) {
    const M = P.model, L = P.words(m.lang), state = P.control.nativeStatus(m), control = attrs(m.hass, m.ids?.control);
    if (!state) return [];
    const price = M.num(M.measuredTariff(m.hass, m.ids)?.periods?.month?.price_paid), solar = attrs(m.hass, m.ids.solar).missed_30d;
    const water = attrs(m.hass, m.ids.dhw_usage).schedule?.move_log?.missed, found = {};
    ["room_temp_climate_start_stop", "damped_lwt_comfort_trim", "mild_weather_turnover_guard"].forEach((id) => {
      const r = control.backtest?.blueprints?.[id];
      if (r && !r.reason) found[id] = { kwh: r.kwh_saved, days: r.days };
    });
    if (water?.runs) found.smart_hot_water = { kwh: water.kwh, solar: water.solar_kwh, days: water.runs };
    if (solar?.days) found.solar_boost = { solar: solar.solar_kwh, days: solar.days };
    const older = (control.active || []).map((id) => control.controllers?.[id]?.blueprint);   // a blueprint already does it
    return Object.entries(found).filter(([id]) => !["ask", "act"].includes(state.functions[id]) && !state.unsuitable[id] && !older.includes(id)).map(([id, r]) => {
      const kwh = M.num(r.kwh), sun = M.num(r.solar), show = (v) => M.fmt(v, 0, m.lang) + " kWh";
      const parts = [kwh >= 1 ? show(kwh) + (price > 0 ? " · " + m.cash(kwh * price) : "") : "", sun >= 1 ? M.fill(L.more_sun, { v: show(sun) }) : ""].filter(Boolean);
      return [controllerLabel(m, id), (parts.join(" · ") || L.missed_little) + (r.days < 28 ? " (" + M.fill(L.missed_days, { n: r.days }) + ")" : "")];
    });
  }

  function savingsModel(m, a, ui) {
    const M = P.model, T = m.T.s2;
    const periods = M.measuredTariff(m.hass, m.ids)?.periods || {};
    const known = M.hasMeasuredPeriod;
    const hasSelection = ui && PERIODS.includes(ui.sp);
    const sp = hasSelection ? ui.sp : known(periods.month) ? "month" : PERIODS.find((k) => known(periods[k])) || "month";
    const per = periods[sp];
    let measured = null;
    if (known(per)) {
      const cost = M.num(per.cost), normal = M.num(per.normal_cost), saved = M.num(per.saved);
      measured = { cost, normal, saved, days: M.num(per.days), partial: M.num(per.days_partial) || 0,
        compared: M.num(per.days_saved) || 0, key: per.key || "", kwh: M.num(per.kwh), paid: M.num(per.price_paid),
        kwhAll: M.num(per.kwh_all), daysAll: M.num(per.days_all) };
    }
    const house = a.house || {};
    const hs = house.ok ? M.num(house.saving_cost) : null;
    const dhw = m.planned.filter((p) => p.kind === "dhw_reheat" && p.cost !== null).reduce((s, p) => s + p.cost, 0);
    const modelled = [];
    const stale = !!(m.today?.stale || m.today?.inputsExpired);
    // The house model can find a small saving that the plan does not use. Only planned hours count.
    const shifts = m.planned.some((p) => ["preheat", "coast"].includes(p.kind));
    if (!stale && hs !== null && (shifts || hs < 0) && Math.abs(hs) >= 0.005) modelled.push({ kind: "house", label: T.m_house, delta: hs });
    if (!stale && Math.abs(dhw) >= 0.005) modelled.push({ kind: "dhw", label: T.m_dhw, delta: dhw });
    return { periods: PERIODS, sp, measured, energy: energySaving(m, sp), modelled, stale, savingKnown: m.today?.savingKnown === true, currencyExcluded: M.num(per?.days_unpriced_currency) || 0, total: M.num(a.saving_cost) };
  }

  function controllerLabel(m, key) {
    const known = Object.keys(BLUEPRINTS).find((name) => BLUEPRINTS[name] === key);
    if (known) return (BPTEXT[m.lang] || BPTEXT.en)[known];
    const label = m.T.s2.blueprints[key];
    return typeof label === "string" ? label : String(key).split(".").pop().replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
  }

  /* The facts of the Savings page; dcm-planner-pages.js puts them in place (#1828). */
  function savingsParts(m) {
    const M = P.model, L = P.words(m.lang), T = m.T, S = T.s2, esc = M.esc, sv = m.sv, labels = labelsFor(m), ms = sv.measured;
    let how = "";
    if (ms) {
      const measured = (name, value, detail = "") => `<div class="summary-tile"><small>${esc(name)}</small><b>${esc(value)}</b>${detail ? `<small>${esc(detail)}</small>` : ""}</div>`;
      how = `<div class="summary-kpis savings-headline" data-savings="measured">`
        + measured(S.actual + " · " + S.per[sv.sp], m.cash(ms.cost), S.hp_cost + " · " + M.fill(S.coverage, { n: ms.days }))
        + measured(S.kwh, ms.kwh === null ? labels.energyMissing : M.fmt(ms.kwh, 1, m.lang) + " kWh")
        + measured(S.paid, ms.paid === null ? labels.energyMissing : m.cash(ms.paid) + "/kWh") + "</div>";
      if (ms.compared > 0 && ms.normal !== null && ms.saved !== null) {
        const actual = ms.compared >= ms.days ? ms.cost : ms.normal - ms.saved;
        how += `<div class="note savings-comparison"><strong>${esc(M.fill(ms.saved >= 0 ? S.diff_saved : S.diff_more, { v: m.cash(Math.abs(ms.saved)) }))}</strong>`
          + `<div class="muted">${esc(S.actual)} ${esc(m.cash(actual))} · ${esc(S.usual)} ${esc(m.cash(ms.normal))}</div>`
          + `<div class="muted">${esc(M.fill(S.days, { n: ms.days, d: ms.compared, key: ms.key }))} ${esc(S.basis)}</div></div>`;
      } else {
        how += `<div class="note savings-comparison"><strong>${esc(sv.energy?.title || S.not_established)}</strong><div class="muted">${esc(sv.energy?.sub || S.no_comparison)}</div></div>`;
      }
      if (ms.partial) how += `<div class="muted">${esc(M.fill(T.cost.partial_days, { n: ms.partial }))}</div>`;
    }
    if (sv.currencyExcluded > 0) how += `<div class="muted">${esc(M.fill(T.cost.currency_excluded, { n: sv.currencyExcluded }))}</div>`;
    how += `<section class="sect"><div class="sh"><h4>${esc(S.modelled_head)}</h4><span class="bs">${esc(T.basis.modelled)}</span></div>`;
    how += sv.stale ? `<div class="note">${esc(S.stale_plan)}</div>` : sv.modelled.length ? sv.modelled.map(({kind, label, delta}) =>
      `<div class="note savings-opportunity${delta < 0 ? " more" : ""}"><strong>${esc(delta < 0 && kind === "house" ? S.keep_heat : label)}</strong>`
      + `<div class="muted">${esc(M.fill(delta < 0 ? S.estimate_extra : S.estimate_less, { v: m.cash(Math.abs(delta)) }))}</div></div>`).join("")
      : `<div class="note">${esc(sv.savingKnown ? S.modelled_none : T.td.saving_unknown)}</div>`;
    how += `<div class="muted">${esc(S.modelled_basis)}</div><p class="summary-caption">${esc((SUMMARY[m.lang] || SUMMARY.en)[6])}</p></section>` + renderPotential(m);
    const fk = sv.sp === "year" ? sv.energy?.fk : sv.sp;
    const listed = fk ? m.savings.filter((row) => row[fk].cost !== null || row[fk].kwh !== null) : [];
    const ledger = listed.map((row) => {
      const current = row[fk];
      return [controllerLabel(m, row.name), [current.cost === null ? "" : m.cash(current.cost),
        current.kwh === null ? "" : M.fmt(current.kwh, 1, m.lang) + " kWh"].filter(Boolean).join(" · ")];
    });
    const table = fk ? ledger.flatMap((row, i) => { const less = coolerHouse(m, listed[i][fk].less); return less ? [row, [less, ""]] : [row]; }) : ledger;
    const sun = attrs(m.hass, m.ids?.dhw_usage).schedule?.move_log?.gained;
    if (sun?.solar_kwh >= 1) table.push([M.fill(L.sun_gained, { n: sun.runs }), M.fmt(sun.solar_kwh, 0, m.lang) + " kWh"]);
    const hot = attrs(m.hass, m.ids?.dhw_usage).tank_target?.follow?.sun;
    if (hot?.solar_kwh >= 1) table.push([M.fill(L.sun_tank, { n: hot.runs }), M.fmt(hot.solar_kwh, 0, m.lang) + " kWh"]);
    const other = m.savings.length ? `<details class="tlx" data-savings-history${m.savingsHistoryOpen ? " open" : ""}><summary>${esc(S.other_periods)}</summary>`
      + P.render.savingsTable(m, (row) => controllerLabel(m, row.name)) + `</details>` : "";
    return { how, ledger, functions: P.look.table(table) + (table.length ? "" : `<p>${esc(S.no_blueprint_period)}</p>`) + other };
  }

  function summaryCss() {
    return `
    .summary-panel{padding:.75rem;border:1px solid var(--divider-color,#dce8f1);border-radius:.8rem;margin-block:0 .7rem;min-width:0}
    .summary-panel h3{margin:0;font:inherit;font-weight:700;font-size:1.04rem}
    .summary-head,.summary-row{display:flex;align-items:center;justify-content:space-between;gap:.45rem;min-width:0}
    .summary-head{margin-bottom:.55rem}
    .summary-row small,.summary-head small,.summary-tile small{display:block;color:var(--secondary-text-color,#52677a);font-size:.77rem;line-height:1.35}
    .summary-row>div{min-width:0;overflow-wrap:anywhere}
    .summary-kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:.5rem}
    .summary-tile{padding:.55rem .65rem;background:var(--secondary-background-color,#f3f8fc);border:1px solid var(--divider-color,#dae7f0);border-radius:.65rem;overflow-wrap:anywhere}
    .summary-tile b{display:block;margin-block:.16rem;font-size:.98rem}
    .summary-badge{border-radius:1rem;padding:.24rem .47rem;background:var(--secondary-background-color,#eaf2f8);border:1px solid var(--divider-color,#dbe6ef);font-size:.76rem;font-weight:700;line-height:1.2}
    .summary-badge.status-ask,.summary-badge.status-blocked{color:var(--warning-color,#85580a);border-color:currentColor}
    .summary-badge.status-open,.summary-badge.status-approved{color:var(--primary-color,#147aa9);border-color:currentColor}
    .summary-log .summary-log-row{border:1px solid var(--divider-color,#e0eaf2);border-radius:.65rem;padding:.6rem .65rem;margin-block:.35rem}
    .summary-log .summary-log-row .summary-badge{max-width:45%;overflow-wrap:anywhere}
    .summary-log-reason,.summary-caption{font-size:.79rem;color:var(--secondary-text-color,#52677a);margin-block:.35rem}
    .notice-row .summary-row b{min-width:0;overflow-wrap:anywhere}
    .summary-log .notice-row .summary-badge{flex:none;overflow-wrap:normal}
    .notice-facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:4px 12px;margin:.4rem 0;font-size:.8rem}
    .notice-facts dt{color:var(--secondary-text-color)}.notice-facts dd{margin:0;font-weight:600;font-variant-numeric:tabular-nums}
    .notice-row p{font-size:.8rem;margin:.25rem 0;overflow-wrap:anywhere}
    .notice-channels{display:flex;flex-wrap:wrap;gap:.2rem .55rem;list-style:none;padding:0;margin:.35rem 0;font-size:.76rem}
    .summary-log .advice-controls{display:flex;flex-wrap:wrap;gap:.55rem;margin-block:.4rem}
    .summary-log .advice-controls label{display:flex;align-items:center;gap:.35rem}
    .summary-log summary{cursor:pointer;padding:.2rem 0;color:var(--secondary-text-color,#52677a);font-size:.78rem}
    .savings-headline{grid-template-columns:repeat(3,minmax(0,1fr));margin-block:.5rem}
    .today-summary .hk{margin-bottom:.3rem}
    .today-summary .today-next-heading{margin-bottom:.5rem}
    .today-weather .summary-row{padding-top:.45rem}
    @container (max-width:460px){
      .summary-kpis:not(.savings-headline){grid-template-columns:repeat(2,minmax(0,1fr))}
      .savings-headline{gap:.32rem}
      .savings-headline .summary-tile{padding:.45rem .38rem}
      .summary-tile small{font-size:.7rem}
    }
    `;
  }

  function featureName(lang, id) {
    return (NOTICE_WORDS[lang] || NOTICE_WORDS.en).feature[NOTICE_KEYS.feature.indexOf(id)] || id;
  }

  P.views = { controllerLabel, featureName, summaryCss, planModel, planStatus, labelsFor, renderPlan, jointSolarStatus, savingsModel, savingsParts, missedRows, adviceModel, advicePage, notificationRows, noticeItems, adviceItems, potentialModel, details, PERIODS };
  if (window.__dcmPlannerBoot) window.__dcmPlannerBoot();
})();
